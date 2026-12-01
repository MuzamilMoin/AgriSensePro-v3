import functools
import random
import os
import socket
import threading
import secrets
import time
import urllib.error
import urllib.request
from datetime import datetime

import firebase_admin
from firebase_admin import credentials, firestore
from flask import Flask, Response, jsonify, redirect, render_template, request, session, stream_with_context, url_for

import gspread
from werkzeug.middleware.proxy_fix import ProxyFix
from google.oauth2.service_account import Credentials

import auth
import customers
import firebase_login
import irrigation_settings
from camera_feed import CameraFeed

# ============================================================
# FIREBASE / FIRESTORE
# ============================================================

FIREBASE_CREDENTIALS = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "firebase-service-account.json"
)

try:
    if not firebase_admin._apps:
        cred = credentials.Certificate(FIREBASE_CREDENTIALS)
        firebase_admin.initialize_app(cred)

    db = firestore.client()

    print("Firebase Firestore connected successfully.")

except Exception as e:
    db = None

    print("Firebase connection failed:")
    print(e)

# Connect Google Sheets
worksheet = None
spreadsheet = None

try:
    sheets_credentials = Credentials.from_service_account_file(
        FIREBASE_CREDENTIALS,
        scopes=[
            "https://www.googleapis.com/auth/spreadsheets"
        ]
    )

    sheets_client = gspread.authorize(sheets_credentials)

    spreadsheet = sheets_client.open_by_key(
        "1hl1-Sy0m-o0vSNfJZSnQ--kK11lmVqR4qzR4kzBPKno"
    )

    worksheet = spreadsheet.worksheet("Sheet1")

    print("Google Sheets connected successfully.")

except Exception as e:
    print("Google Sheets connection failed:")
    print(e)

def save_sensor_data_to_google_sheets():

    if worksheet is None:
        print("Google Sheets is not connected.")
        return

    try:
        row = [
            reading_counter,
            sensor_data["soil_moisture1"],
            sensor_data["soil_moisture2"],
            sensor_data["soil_moisture3"],
            sensor_data["soil_moisture4"],
            sensor_data["average_soil_moisture"],
            sensor_data["temperature"],
            sensor_data["humidity"],
            "Yes" if sensor_data["rain"] else "No",
            sensor_data["light"],
            "ON" if sensor_data["pump"] else "OFF",
            sensor_data["mode"],
            sensor_data["soil_status"],
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ]

        worksheet.append_row(row)

        print("Sensor data saved to Google Sheets successfully.")

    except Exception as e:
        print("Google Sheets save failed:")
        print(e)

# ============================================================
# FLASK APP
# ============================================================

app = Flask(__name__)
app.secret_key = auth.secret_key()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Render serves HTTPS; keep the cookie off plain HTTP there.
    SESSION_COOKIE_SECURE=bool(os.environ.get("RENDER"))
)

# Pump levels used in automatic mode by the original farm.
settings = irrigation_settings.load(db)

# Render sits in front of the app; this restores the visitor's address.
if os.environ.get("RENDER"):
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

# Customer accounts need Firebase.
customer_service = (
    customers.CustomerService(customers.FirestoreStore(db), spreadsheet)
    if db is not None else None
)
app.register_blueprint(customers.create_blueprint(customer_service))


@app.after_request
def security_headers(response):
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    # Keep private pages out of the browser cache after logout.
    if request.endpoint not in ("static", "proxy_camera_stream"):
        response.headers["Cache-Control"] = "no-store"
    return response


def camera_allowed():
    if auth.is_owner():
        return True
    record = customers.current_customer(customer_service)
    return bool(record and record.get("camera"))


def camera_only(view):
    """The owner, or a customer the admin gave camera access."""

    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if not camera_allowed():
            if customers.current_customer(customer_service):
                return redirect(url_for("customers.my_dashboard"))
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapper

def valid_control_token():
    expected_token = os.environ.get("PUMP_CONTROL_TOKEN")
    supplied_token = request.headers.get("X-Control-Token")

    return bool(
        expected_token
        and supplied_token
        and secrets.compare_digest(supplied_token, expected_token)
    )

# ESP32-CAM stays on the local LAN. Browsers on other Wi-Fi cannot open this IP,
# and HTTPS sites also block mixed-content http:// LAN streams.
# The website therefore proxies the camera so Cloudflare (or any public URL)
# only talks to this Flask app, which must run on the same network as the ESP32.
CAMERA_HOST = os.environ.get("CAMERA_HOST", "172.20.10.3")
CAMERA_STREAM_URL = os.environ.get(
    "CAMERA_STREAM_URL",
    f"http://{CAMERA_HOST}:81/stream"
)
CAMERA_CAPTURE_URL = os.environ.get(
    "CAMERA_CAPTURE_URL",
    f"http://{CAMERA_HOST}/capture"
)


def _open_camera(url, timeout=15):
    print("CAMERA OPEN:", url)
    request_obj = urllib.request.Request(
        url,
        headers={"User-Agent": "AgriSensePro-CameraProxy"}
    )
    return urllib.request.urlopen(request_obj, timeout=timeout)


# One shared camera connection for every viewer.
camera_feed = CameraFeed(lambda: _open_camera(CAMERA_STREAM_URL))


def _log_camera_headers(label, upstream):
    print(f"CAMERA {label} status:", getattr(upstream, "status", "?"))
    print(f"CAMERA {label} headers:")
    for key, value in upstream.headers.items():
        print(f"  {key}: {value}")


def _camera_error_response(action, url, error, extra=None):
    detail = str(error)
    print(f"CAMERA {action} FAILED")
    print("  url:", url)
    print("  error type:", type(error).__name__)
    print("  error:", detail)
    if extra:
        print("  extra:", extra)

    payload = {
        "success": False,
        "message": f"Camera {action} is not reachable from the server.",
        "camera_url": url,
        "error": detail
    }
    if extra:
        payload["camera_response"] = extra
    return jsonify(payload), 502


# ============================================================
# SIMULATED SENSOR STATE
# ============================================================

sensor_data = {

    "soil_moisture1": 0,
    "soil_moisture2": 0,
    "soil_moisture3": 0,
    "soil_moisture4": 0,
    "average_soil_moisture": 0,
    "soil_moisture": 0,
    "temperature": 28.4,
    "humidity": 67,
    "rain": False,
    "light": 74,
    "pump": False,
    "mode": "automatic",
    "soil_status": "GOOD",
    "last_updated": datetime.now().strftime("%H:%M:%S"),
}

# ============================================================
# SENSOR HISTORY
# ============================================================

history = {
    "labels": [],
    "soil": [],
    "temperature": [],
    "humidity": [],
}

MAX_HISTORY = 30

reading_counter = 0

# ============================================================
# HELPER FUNCTIONS
# ============================================================

def calculate_soil_status(value):
    if value < 40:
        return "DRY"

    elif value < 68:
        return "GOOD"

    return "WET"


def add_history():
    now = datetime.now().strftime("%H:%M:%S")

    history["labels"].append(now)
    history["soil"].append(sensor_data["soil_moisture"])
    history["temperature"].append(sensor_data["temperature"])
    history["humidity"].append(sensor_data["humidity"])

    for key in history:
        if len(history[key]) > MAX_HISTORY:
            history[key].pop(0)

def save_sensor_data_to_firebase():

    global reading_counter

    if db is None:
        print("Firebase is not connected.")
        return

    try:
        reading_counter += 1

        db.collection("sensor_readings").add({
            "reading_id": reading_counter,

            # Four individual soil moisture readings
            "soil_moisture1": round(
                sensor_data["soil_moisture1"], 2
            ),
            "soil_moisture2": round(
                sensor_data["soil_moisture2"], 2
            ),
            "soil_moisture3": round(
                sensor_data["soil_moisture3"], 2
            ),
            "soil_moisture4": round(
                sensor_data["soil_moisture4"], 2
            ),

            # Average soil moisture
            "average_soil_moisture": round(
                sensor_data["average_soil_moisture"], 2
            ),

            # Existing sensor values
            "soil_moisture": round(
                sensor_data["soil_moisture"], 2
            ),
            "temperature": round(
                sensor_data["temperature"], 2
            ),
            "humidity": round(
                sensor_data["humidity"], 2
            ),
            "rain": sensor_data["rain"],
            "light": round(
                sensor_data["light"], 2
            ),
            "pump": sensor_data["pump"],
            "mode": sensor_data["mode"],
            "soil_status": sensor_data["soil_status"],
            "timestamp": firestore.SERVER_TIMESTAMP
        })

        print("Sensor data saved to Firebase successfully.")

        save_sensor_data_to_google_sheets()

    except Exception as e:
        print("Firebase sensor save failed:")
        print(e)

def initialize_reading_counter():

    global reading_counter

    if db is None:
        reading_counter = 0
        return

    try:
        docs = (
            db.collection("sensor_readings")
            .order_by(
                "reading_id",
                direction=firestore.Query.DESCENDING
            )
            .limit(1)
            .stream()
        )

        for doc in docs:
            data = doc.to_dict()
            reading_counter = int(data.get("reading_id", 0))
            print(
                f"Firebase reading counter initialized at: {reading_counter}"
            )
            return

        reading_counter = 0
        print("No previous reading IDs found. Starting from 0.")

    except Exception as e:
        reading_counter = 0
        print("Could not initialize reading counter:")
        print(e)

# ============================================================
# SIMULATED SENSOR ENGINE
# ============================================================

def simulate_sensors():

    while True:

        # ----------------------------------------------------
        # Soil moisture
        # ----------------------------------------------------

        sensor_data["soil_moisture"] += random.uniform(-1.2, 0.8)

        sensor_data["soil_moisture"] = max(
            10,
            min(95, sensor_data["soil_moisture"])
        )


        # ----------------------------------------------------
        # Temperature
        # ----------------------------------------------------

        sensor_data["temperature"] += random.uniform(-0.25, 0.25)

        sensor_data["temperature"] = max(
            15,
            min(45, sensor_data["temperature"])
        )


        # ----------------------------------------------------
        # Humidity
        # ----------------------------------------------------

        sensor_data["humidity"] += random.uniform(-1.0, 1.0)

        sensor_data["humidity"] = max(
            30,
            min(95, sensor_data["humidity"])
        )


        # ----------------------------------------------------
        # Light
        # ----------------------------------------------------

        sensor_data["light"] += random.uniform(-2.5, 2.5)

        sensor_data["light"] = max(
            0,
            min(100, sensor_data["light"])
        )


        # ----------------------------------------------------
        # Random rain changes
        # ----------------------------------------------------

        if random.random() < 0.04:
            sensor_data["rain"] = not sensor_data["rain"]


        # ----------------------------------------------------
        # Automatic irrigation logic
        # ----------------------------------------------------

        if sensor_data["mode"] == "automatic":

            # Start irrigation if soil is dry
            # and there is no rain.

            if (
                sensor_data["soil_moisture"] < settings["pump_on_below"]
                and not sensor_data["rain"]
            ):
                sensor_data["pump"] = True


            # Stop irrigation once soil reaches
            # a sufficient moisture level.

            elif sensor_data["soil_moisture"] >= settings["pump_off_at"]:
                sensor_data["pump"] = False


            # Never irrigate while raining.

            if sensor_data["rain"]:
                sensor_data["pump"] = False


        # ----------------------------------------------------
        # Update soil status
        # ----------------------------------------------------

        sensor_data["soil_status"] = calculate_soil_status(
            sensor_data["soil_moisture"]
        )


        # ----------------------------------------------------
        # Update timestamp
        # ----------------------------------------------------

        sensor_data["last_updated"] = datetime.now().strftime(
            "%H:%M:%S"
        )

        add_history()

        save_sensor_data_to_firebase()

        time.sleep(2)


# ============================================================
# MAIN DASHBOARD
# ============================================================

@app.route("/")
def index():
    if auth.is_owner():
        return render_template("index.html", csrf=auth.csrf_token())
    if customers.current_customer(customer_service):
        return redirect(url_for("customers.my_dashboard"))
    return redirect(url_for("login"))



@app.route("/camera")
@camera_only
def camera():
    return render_template(
        "camera.html",
        owner=auth.is_owner(),
        camera_stream_url=url_for("proxy_camera_stream"),
        camera_capture_url=url_for("proxy_camera_capture"),
        viewer_token=os.environ.get("CAMERA_VIEWER_TOKEN", "")
    )

@app.route("/camera/stream")
@camera_only
def proxy_camera_stream():
    print("CAMERA STREAM requested by", request.remote_addr)
    try:
        camera_feed.subscribe()
    except Exception as error:
        return _camera_error_response("stream", CAMERA_STREAM_URL, error)

    def generate():
        for frame in camera_feed.frames():
            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n"
                b"Content-Length: " + str(len(frame)).encode() + b"\r\n\r\n"
                + frame + b"\r\n"
            )

    response = Response(
        generate(),
        content_type="multipart/x-mixed-replace; boundary=frame",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "X-Accel-Buffering": "no"
        }
    )
    response.call_on_close(camera_feed.unsubscribe)
    return response


@app.route("/camera/capture")
@camera_only
def proxy_camera_capture():
    print("CAMERA CAPTURE requested by", request.remote_addr)
    try:
        with _open_camera(CAMERA_CAPTURE_URL, timeout=20) as upstream:
            _log_camera_headers("CAPTURE", upstream)
            image_bytes = upstream.read()
            content_type = upstream.headers.get("Content-Type", "image/jpeg")
    except urllib.error.HTTPError as error:
        body = error.read(500)
        preview = body[:200]
        return _camera_error_response(
            "capture",
            CAMERA_CAPTURE_URL,
            error,
            extra={
                "http_status": error.code,
                "body_preview": preview.decode("utf-8", errors="replace")
            }
        )
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as error:
        return _camera_error_response("capture", CAMERA_CAPTURE_URL, error)

    print("CAMERA CAPTURE bytes:", len(image_bytes))
    print("CAMERA CAPTURE content-type:", content_type)
    print("CAMERA CAPTURE first bytes:", image_bytes[:32])

    if image_bytes.startswith(b"\xff\xd8"):
        content_type = "image/jpeg"
        print("CAMERA CAPTURE detected JPEG magic bytes")
    elif not content_type.lower().startswith("image/"):
        preview = image_bytes[:200].decode("utf-8", errors="replace")
        print("CAMERA CAPTURE not an image. Preview:", preview)
        return jsonify({
            "success": False,
            "message": "Camera capture did not return an image.",
            "camera_url": CAMERA_CAPTURE_URL,
            "content_type": content_type,
            "byte_length": len(image_bytes),
            "body_preview": preview
        }), 502

    return Response(
        image_bytes,
        content_type=content_type,
        headers={"Cache-Control": "no-store"}
    )

# ============================================================
# ANALYTICS PAGE
# ============================================================

@app.route("/analytics")
@auth.owner_page
def analytics():
    return render_template("analytics.html")

@app.route("/sensor-data")
@auth.owner_page
def sensor_data_page():
    return render_template("sensor_data.html")

# ============================================================
# ADMIN
# ============================================================

def login_form(admin_panel, error=None, status=200):
    return render_template(
        "login.html",
        admin_panel=admin_panel,
        error=error,
        configured=auth.is_configured(),
        csrf=auth.csrf_token()
    ), status


def login_problem():
    """Checks shared by both login forms."""
    if not auth.valid_csrf(request.form.get("csrf")):
        return "The page expired. Please try again.", 400
    if auth.is_locked(request.remote_addr):
        return "Too many attempts. Wait one minute.", 429
    return None


@app.route("/login", methods=["GET", "POST"])
def login():
    """Customer login. The admin has a separate form."""

    if auth.is_owner():
        return redirect(url_for("index"))

    if customers.current_customer(customer_service):
        return redirect(url_for("customers.my_dashboard"))

    if request.method != "POST":
        return login_form(False)

    problem = login_problem()
    if problem:
        return login_form(False, *problem)

    address = request.remote_addr
    username = request.form.get("username", "")
    password = request.form.get("password", "")

    record = None
    if customer_service:
        try:
            record = customer_service.authenticate(username, password)
        except firebase_login.LoginUnavailable as error:
            print("Customer login unavailable:", error)
            return login_form(
                False, "Customer login is not available right now.", 503
            )

    if record:
        auth.clear_failures(address)
        session.clear()
        session["customer"] = record["id"]
        session["version"] = record["session_version"]
        return redirect(url_for("customers.my_dashboard"))

    auth.record_failure(address)
    return login_form(False, "Wrong username or password.", 401)


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    """Admin login, reached from the login page."""

    if auth.is_admin():
        return redirect(url_for("admin"))

    if request.method != "POST":
        return login_form(True)

    problem = login_problem()
    if problem:
        return login_form(True, *problem)

    address = request.remote_addr
    if auth.check_login(
        request.form.get("username", ""),
        request.form.get("password", "")
    ):
        auth.clear_failures(address)
        session.clear()
        session["owner"] = True
        session["admin"] = True
        return redirect(url_for("admin"))

    auth.record_failure(address)
    return login_form(True, "Wrong admin username or password.", 401)


@app.route("/logout", methods=["POST"])
def logout():
    if auth.valid_csrf(request.form.get("csrf")):
        session.clear()
    return redirect(url_for("login"))


@app.route("/admin")
@auth.admin_page
def admin():
    return render_template(
        "admin.html",
        csrf=auth.csrf_token(),
        firebase_loaded=db is not None,
        sheets_loaded=worksheet is not None,
        camera_stream_url=url_for("proxy_camera_stream"),
        camera_capture_url=url_for("proxy_camera_capture"),
        viewer_token=os.environ.get("CAMERA_VIEWER_TOKEN", "")
    )


# ============================================================
# SENSOR API
# ============================================================

# When the original farm's hardware last sent a reading.
last_reading_at = 0


@app.route("/api/sensors")
@auth.owner_api
def get_sensors():
    online = time.time() - last_reading_at < customers.OFFLINE_AFTER_SECONDS
    return jsonify({**sensor_data, "online": online})

@app.route("/api/firebase/latest")
@auth.owner_api
def get_latest_firebase_data():

    if db is None:
        return jsonify({
            "success": False,
            "message": "Firebase is not connected."
        }), 500

    try:
        docs = (
            db.collection("sensor_readings")
            .order_by("timestamp", direction=firestore.Query.DESCENDING)
            .limit(1)
            .stream()
        )

        for doc in docs:
            data = doc.to_dict()

            # Convert Firestore timestamp to readable string
            if "timestamp" in data and data["timestamp"]:
                data["timestamp"] = data["timestamp"].strftime(
                    "%H:%M:%S"
                )

            data["success"] = True

            return jsonify(data)

        return jsonify({
            "success": False,
            "message": "No sensor readings found."
        }), 404

    except Exception as e:

        return jsonify({
            "success": False,
            "message": str(e)
        }), 500

@app.route("/api/firebase/history")
@auth.owner_api
def get_firebase_history():

    if db is None:
        return jsonify({
            "success": False,
            "message": "Firebase is not connected."
        }), 500

    try:
        docs = (
            db.collection("sensor_readings")
            .order_by(
                "timestamp",
                direction=firestore.Query.DESCENDING
            )
            .limit(30)
            .stream()
        )

        readings = []

        for doc in docs:
            data = doc.to_dict()

            timestamp = data.get("timestamp")

            if timestamp:
                data["timestamp"] = timestamp.strftime("%H:%M:%S")

            readings.append(data)

        # Reverse so oldest → newest
        readings.reverse()

        return jsonify({
            "success": True,
            "readings": readings
        })

    except Exception as e:

        return jsonify({
            "success": False,
            "message": str(e)
        }), 500

# ============================================================
# HISTORY API
# ============================================================

@app.route("/api/history")
@auth.owner_api
def get_history():
    return jsonify(history)


# ============================================================
# ESP32 PUMP COMMAND API
# ============================================================

@app.route("/api/control-state", methods=["GET"])
def get_control_state():

    if request.headers.get("X-Device-Key") is not None:
        record = customer_for_device()
        if not record:
            return jsonify({
                "success": False, "message": "Unknown device."
            }), 401
        return jsonify({
            "success": True,
            "mode": record["mode"],
            "pump": record["pump"]
        })

    if not valid_control_token():
        return jsonify({
            "success": False,
            "message": "Unauthorized"
        }), 401

    return jsonify({
        "success": True,
        "mode": sensor_data["mode"],
        "pump": sensor_data["pump"]
    })


# ============================================================
# FIREBASE TEST
# ============================================================

@app.route("/firebase-test")
@auth.admin_page
def firebase_test():

    if db is None:

        return jsonify({
            "success": False,
            "error": "Firebase is not connected."
        }), 500


    try:

        db.collection("test").document("connection").set({
            "message": "AgriSense Firebase connection successful",
            "timestamp": datetime.now()
        })


        return jsonify({
            "success": True,
            "message": "Firebase Firestore is working!"
        })


    except Exception as e:

        return jsonify({
            "success": False,
            "error": str(e)
        }), 500

def customer_for_device():
    if customer_service is None:
        return None
    return customer_service.by_device_key(
        request.headers.get("X-Device-Key", "")
    )


def receive_customer_reading():
    """Readings from a customer's ESP32; kept apart from every other farm."""
    record = customer_for_device()
    if not record:
        return jsonify({"success": False, "message": "Unknown device."}), 401

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        return jsonify({
            "success": False, "message": "No JSON data received."
        }), 400

    try:
        record = customer_service.record_reading(record["id"], data)
    except (TypeError, ValueError) as error:
        return jsonify({"success": False, "message": str(error)}), 400

    return jsonify({
        "success": True,
        "message": "Sensor data received successfully.",
        "pump": record["pump"],
        "mode": record["mode"],
        "soil_status": record["latest"]["soil_status"]
    })


@app.route("/api/sensor-data", methods=["POST"])
@app.route("/api/telemetry", methods=["POST"])
def receive_sensor_data():

    global sensor_data, last_reading_at

    if request.headers.get("X-Device-Key") is not None:
        return receive_customer_reading()

    try:
        data = request.get_json()

        if not data:
            return jsonify({
                "success": False,
                "message": "No JSON data received."
            }), 400

        # =====================================================
        # RECEIVE ESP32 SENSOR VALUES
        # =====================================================

        # Receive four individual soil moisture readings
        soil_moisture1 = float(data.get("soil1") or 0)
        soil_moisture2 = float(data.get("soil2") or 0)
        soil_moisture3 = float(data.get("soil3") or 0)
        soil_moisture4 = float(data.get("soil4") or 0)

        # Receive the average calculated by the ESP32
        average_soil_moisture = float(data.get("soilAverage") or 0)

        # Keep the existing soil moisture variable for irrigation logic
        soil_moisture = average_soil_moisture

        # Receive the existing raw soil value
        soil_raw = int(data.get("soilRaw", 0))

        rain_raw = int(data.get("rainRaw", 0))
        rain_digital = int(data.get("rainDigital", 1))

        temperature = data.get("temperature")
        humidity = data.get("humidity")

        ldr_raw = int(data.get("ldrRaw", 0))
        light_percentage = int(data.get("lightPercentage", 0))

        # =====================================================
        # UPDATE SENSOR DATA
        # =====================================================

        # Store the four individual readings
        sensor_data["soil_moisture1"] = soil_moisture1
        sensor_data["soil_moisture2"] = soil_moisture2
        sensor_data["soil_moisture3"] = soil_moisture3
        sensor_data["soil_moisture4"] = soil_moisture4

        # Store the average sent by the ESP32
        sensor_data["average_soil_moisture"] = average_soil_moisture

        # Use the average for existing irrigation logic
        sensor_data["soil_moisture"] = average_soil_moisture    

        sensor_data["temperature"] = (
            float(temperature)
            if temperature is not None
            else 0
        )

        sensor_data["humidity"] = (
            float(humidity)
            if humidity is not None
            else 0
        )

        # Rain sensor digital output is LOW when rain is detected
        sensor_data["rain"] = (rain_digital == 0)

        sensor_data["light"] = light_percentage

        # =====================================================
        # SOIL STATUS
        # =====================================================

        sensor_data["soil_status"] = calculate_soil_status(
            soil_moisture
        )

        # =====================================================
        # AUTOMATIC IRRIGATION
        # =====================================================

        if sensor_data["mode"] == "automatic":

            if sensor_data["rain"]:
                sensor_data["pump"] = False

            elif soil_moisture < settings["pump_on_below"]:
                sensor_data["pump"] = True

            elif soil_moisture >= settings["pump_off_at"]:
                sensor_data["pump"] = False

        # =====================================================
        # UPDATE TIME
        # =====================================================

        sensor_data["last_updated"] = datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        # =====================================================
        # UPDATE LOCAL HISTORY
        # =====================================================

        add_history()

        last_reading_at = time.time()

        # =====================================================
        # SAVE TO FIREBASE
        # =====================================================

        save_sensor_data_to_firebase()

        # =====================================================
        # TERMINAL LOG
        # =====================================================

        print()
        print("==============================")
        print("ESP32 SENSOR DATA RECEIVED")
        print("==============================")

        print("Soil Raw:", soil_raw)
        print("Soil Moisture:", soil_moisture, "%")

        print("Rain Raw:", rain_raw)
        print("Rain Digital:", rain_digital)
        print("Rain Detected:", sensor_data["rain"])

        print("Temperature:", temperature, "°C")
        print("Humidity:", humidity, "%")

        print("LDR Raw:", ldr_raw)
        print("Light:", light_percentage, "%")

        print("Soil Status:", sensor_data["soil_status"])
        print("Pump:", sensor_data["pump"])
        print("Mode:", sensor_data["mode"])

        print("==============================")
        print()

        # =====================================================
        # RESPONSE TO ESP32
        # =====================================================

        return jsonify({
            "success": True,
            "message": "Sensor data received successfully.",
            "pump": sensor_data["pump"],
            "mode": sensor_data["mode"],
            "soil_status": sensor_data["soil_status"]
        })

    except Exception as e:

        print("ESP32 sensor data error:")
        print(e)

        return jsonify({
            "success": False,
            "message": str(e)
        }), 500

# ============================================================
# STARTUP
# ============================================================

if __name__ == "__main__":

    initialize_reading_counter()

    print("AgriSense started.")
    print("Waiting for ESP32 sensor data...")
    print("Camera host:", CAMERA_HOST)
    print("Camera stream URL:", CAMERA_STREAM_URL)
    print("Camera capture URL:", CAMERA_CAPTURE_URL)

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=os.environ.get("FLASK_DEBUG") == "1",
        use_reloader=False
    )