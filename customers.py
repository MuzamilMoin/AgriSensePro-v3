"""Customers, farms and their hardware data.

Sign-in accounts are created in Firebase Authentication. An account can use
the app only if the admin also adds it to the database:

    users/<Authentication UID>      name, camera permission, active
    farms/<farm id>                 owner, settings, latest reading
    farms/<farm id>/readings        that farm's sensor history

The admin creates farms and assigns each to one user (a user may have
several). Each farm's ESP32 identifies itself with a secret device key sent
in the X-Device-Key header, stored only as a hash. There is no signup.

Records are cached for a minute, so run the app with one worker.
"""

import hashlib
import math
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from functools import wraps

from flask import (
    Blueprint, abort, jsonify, redirect, render_template, request, session,
    url_for
)

import auth
import firebase_login
import irrigation_settings

COLLECTION = "users"
# Ids starting with "_" are notes, not accounts.
ID_PATTERN = re.compile(r"^(?!_)[A-Za-z0-9_-]{3,128}$")
CACHE_SECONDS = 60
MIN_PASSWORD = 8
# Hardware reports every few seconds; keep one history record per this period
# (and on every pump change) to stay inside Firebase's free plan.
SAVE_EVERY_SECONDS = 60
# A device is offline after this long without a reading.
OFFLINE_AFTER_SECONDS = int(os.environ.get("DEVICE_OFFLINE_SECONDS", "180"))
READING_FIELDS = (
    "soil_moisture1", "soil_moisture2", "soil_moisture3", "soil_moisture4",
    "average_soil_moisture", "temperature", "humidity", "rain", "light",
    "pump", "mode", "soil_status", "time"
)


# ------------------------------------------------------------
# Storage
# ------------------------------------------------------------

class FirestoreStore:

    def __init__(self, db):
        self.db = db

    @staticmethod
    def _record(snapshot):
        return {**snapshot.to_dict(), "id": snapshot.id}

    def get(self, kind, item_id):
        snapshot = self.db.collection(kind).document(item_id).get(timeout=15)
        return self._record(snapshot) if snapshot.exists else None

    def create(self, kind, data):
        reference = self.db.collection(kind).document()
        reference.create(data, timeout=15)
        return reference.id

    def update(self, kind, item_id, data):
        self.db.collection(kind).document(item_id).update(data, timeout=15)

    def all(self, kind):
        return [
            self._record(item)
            for item in self.db.collection(kind).stream(timeout=15)
            if ID_PATTERN.match(item.id)
        ]

    def where(self, kind, field, value):
        from google.cloud.firestore_v1.base_query import FieldFilter

        query = self.db.collection(kind).where(
            filter=FieldFilter(field, "==", value)
        )
        return [self._record(item) for item in query.stream(timeout=15)]

    def add_reading(self, farm_id, reading):
        self.db.collection("farms").document(farm_id).collection(
            "readings"
        ).add(reading, timeout=15)

    def readings(self, farm_id, limit):
        from google.cloud import firestore

        query = (
            self.db.collection("farms").document(farm_id)
            .collection("readings")
            .order_by("created", direction=firestore.Query.DESCENDING)
            .limit(limit)
        )
        return [item.to_dict() for item in query.stream(timeout=15)]


def set_firebase_password(uid, password):
    from firebase_admin import auth as firebase_auth

    try:
        firebase_auth.update_user(uid, password=password)
    except Exception as error:
        print("Password change failed:", error)
        raise ValueError("Firebase could not change the password.")


# ------------------------------------------------------------
# Rules
# ------------------------------------------------------------

def hash_key(device_key):
    return hashlib.sha256(device_key.encode()).hexdigest()


def number(data, name):
    value = float(data.get(name) or 0)
    if not math.isfinite(value):
        raise ValueError(f"{name} is not a number")
    return value


def parse_reading(data):
    """Turn the ESP32 JSON into the stored field names."""
    average = number(data, "soilAverage")
    rain_digital = data.get("rainDigital", 1)

    return {
        "soil_moisture1": number(data, "soil1"),
        "soil_moisture2": number(data, "soil2"),
        "soil_moisture3": number(data, "soil3"),
        "soil_moisture4": number(data, "soil4"),
        "average_soil_moisture": average,
        "temperature": number(data, "temperature"),
        "humidity": number(data, "humidity"),
        # The rain sensor output is LOW when it detects rain.
        "rain": int(rain_digital) == 0,
        # Some boards only report dark or bright.
        "light": (
            (0.0 if data["isDark"] else 100.0)
            if "lightPercentage" not in data and "isDark" in data
            else number(data, "lightPercentage")
        ),
        "soil_status": (
            "DRY" if average < 40 else "GOOD" if average < 68 else "WET"
        )
    }


def automatic_pump(current, soil, rain, levels):
    if rain:
        return False
    if soil < levels["pump_on_below"]:
        return True
    if soil >= levels["pump_off_at"]:
        return False
    return current


def complete_user(record):
    """Fill in what a hand-made database entry leaves out."""
    filled = {"session_version": 1, **record}
    filled["name"] = record.get("name") or record.get("email") or record["id"]
    # Access is on unless "active" is set to something other than true.
    filled["active"] = record.get("active", True) is True
    filled["camera"] = record.get("camera") is True
    return filled


def complete_farm(record):
    try:
        levels = irrigation_settings.validate(record)
    except ValueError:
        levels = dict(irrigation_settings.DEFAULTS)

    return {
        "owner": "",
        "device_key_hash": "",
        "mode": "automatic",
        "pump": False,
        "latest": None,
        **record,
        **levels,
        "name": record.get("name") or record["id"]
    }


COMPLETE = {"users": complete_user, "farms": complete_farm}


def is_online(farm):
    return time.time() - farm.get("last_seen", 0) < OFFLINE_AFTER_SECONDS


def check_new_password(password):
    if len(password) < MIN_PASSWORD:
        raise ValueError(
            f"The new password needs at least {MIN_PASSWORD} characters."
        )


class CustomerService:

    def __init__(self, store, spreadsheet=None, verify=firebase_login.verify,
                 set_password=set_firebase_password):
        self.store = store
        self.spreadsheet = spreadsheet
        self.verify = verify
        self.set_password = set_password
        self.lock = threading.RLock()
        self.cache = {}
        self.devices = {}
        self.tabs = {}
        self.recent = {}
        self.saved = {}

    # records -------------------------------------------------

    def _get(self, kind, item_id):
        if not ID_PATTERN.match(item_id or ""):
            return None

        with self.lock:
            record, loaded = self.cache.get((kind, item_id), (None, 0))
            # Re-read now and then so edits made in Firebase take effect.
            if record is None or time.monotonic() - loaded > CACHE_SECONDS:
                stored = self.store.get(kind, item_id)
                if stored is None:
                    self.cache.pop((kind, item_id), None)
                    return None
                record = COMPLETE[kind](stored)
                self.cache[(kind, item_id)] = (record, time.monotonic())
            return record

    def _change(self, kind, item_id, data):
        with self.lock:
            record = self._get(kind, item_id)
            if record is None:
                raise ValueError("That record no longer exists.")
            self.store.update(kind, item_id, data)
            record.update(data)
            return record

    def _list(self, records):
        return sorted(records, key=lambda item: item["name"].lower())

    # users ---------------------------------------------------

    def user(self, uid):
        return self._get("users", uid)

    def users(self):
        return self._list(map(complete_user, self.store.all("users")))

    def authenticate(self, email, password):
        """The user for a correct Firebase login that is in the database."""
        email = email.strip().lower()
        if "@" not in email:
            return None

        uid = self.verify(email, password)
        record = self.user(uid) if uid else None

        # A Firebase account alone is not enough: it must be in "users".
        if not record or not record["active"]:
            return None

        if record.get("email") != email:
            record = self._change("users", uid, {"email": email})
        return record

    def set_active(self, uid, active):
        self._change("users", uid, {"active": bool(active)})
        if not active:
            # Nobody could switch off a pump left on by hand.
            for farm in self.farms_of(uid):
                self.set_mode(farm["id"], "automatic")

    def set_camera(self, uid, allowed):
        self._change("users", uid, {"camera": bool(allowed)})

    def reset_password(self, uid, new_password):
        """Set a new password and sign out that user's open sessions."""
        check_new_password(new_password)
        record = self.user(uid)
        self.set_password(uid, new_password)
        self._change("users", uid, {
            "session_version": record["session_version"] + 1
        })

    def change_own_password(self, uid, current, new_password):
        record = self.user(uid)
        if self.verify(record.get("email", ""), current) != uid:
            raise ValueError("Your current password is not correct.")
        self.reset_password(uid, new_password)

    # farms ---------------------------------------------------

    def farm(self, farm_id):
        return self._get("farms", farm_id)

    def farms(self):
        return self._list(map(complete_farm, self.store.all("farms")))

    def farms_of(self, uid):
        found = self.store.where("farms", "owner", uid)
        # Use the cached copy, which has the latest changes.
        return self._list(
            farm for farm in (self.farm(item["id"]) for item in found)
            if farm and farm["owner"] == uid
        )

    def create_farm(self, name):
        name = name.strip()[:60]
        if not name:
            raise ValueError("Enter a farm name.")
        return self.store.create("farms", {
            "name": name,
            "owner": "",
            "device_key_hash": "",
            "mode": "automatic",
            "pump": False,
            "latest": None,
            **irrigation_settings.DEFAULTS
        })

    def assign(self, farm_id, uid):
        """Give the farm to a user, or take it away with uid ""."""
        if uid and not self.user(uid):
            raise ValueError("Choose a user from the list.")
        # A new or removed user must not leave the pump on by hand.
        self._change("farms", farm_id, {
            "owner": uid, "mode": "automatic", "pump": False
        })

    def new_device_key(self, farm_id):
        device_key = secrets.token_urlsafe(32)
        with self.lock:
            self.devices.pop(self.farm(farm_id)["device_key_hash"], None)
            self._change("farms", farm_id, {
                "device_key_hash": hash_key(device_key)
            })
        return device_key

    # hardware ------------------------------------------------

    def by_device_key(self, device_key):
        key_hash = hash_key(device_key)
        with self.lock:
            farm_id = self.devices.get(key_hash)
            if farm_id is None:
                found = self.store.where("farms", "device_key_hash", key_hash)
                if not found:
                    return None
                farm_id = found[0]["id"]
                self.devices[key_hash] = farm_id
            farm = self.farm(farm_id)

        # The key may have been changed since it was remembered.
        if not farm or farm["device_key_hash"] != key_hash:
            return None
        return farm

    def record_reading(self, farm_id, data):
        reading = parse_reading(data)

        with self.lock:
            farm = self.farm(farm_id)
            pump = farm["pump"]
            if farm["mode"] == "automatic":
                if "pumpOn" in data:
                    # The board runs its own schedule: show what it did.
                    pump = data["pumpOn"] is True
                else:
                    pump = automatic_pump(
                        pump, reading["average_soil_moisture"],
                        reading["rain"], farm
                    )
            reading.update({
                "pump": pump,
                "mode": farm["mode"],
                "time": datetime.now(timezone.utc).strftime(
                    "%Y-%m-%d %H:%M:%S UTC"
                )
            })
            now = time.time()
            live = {"pump": pump, "latest": reading, "last_seen": now}
            save = (
                pump != farm["pump"]
                or now - self.saved.get(farm_id, 0) >= SAVE_EVERY_SECONDS
            )
            if not save:
                farm.update(live)
                return farm
            self._change("farms", farm_id, live)
            self.saved[farm_id] = now

        self.store.add_reading(
            farm_id, {**reading, "created": datetime.now(timezone.utc)}
        )
        self.recent.pop(farm_id, None)
        self._save_to_sheet(farm, reading)
        return farm

    def _save_to_sheet(self, farm, reading):
        """Optional copy: one Google Sheets tab per farm."""
        if self.spreadsheet is None:
            return
        try:
            tab = self.tabs.get(farm["id"])
            if tab is None:
                name = re.sub(r"[^A-Za-z0-9 _-]", "", farm["name"])[:40]
                title = f"{name} {farm['id'][:6]}"
                existing = {w.title: w for w in self.spreadsheet.worksheets()}
                tab = existing.get(title)
                if tab is None:
                    tab = self.spreadsheet.add_worksheet(
                        title=title, rows=1000, cols=len(READING_FIELDS)
                    )
                    tab.append_row(list(READING_FIELDS))
                self.tabs[farm["id"]] = tab
            tab.append_row([reading[field] for field in READING_FIELDS])
        except Exception as error:
            print("Google Sheets save failed for", farm["name"], ":", error)

    # control -------------------------------------------------

    def set_mode(self, farm_id, mode):
        if mode not in ("automatic", "manual"):
            raise ValueError("Invalid mode.")
        self._change("farms", farm_id, {"mode": mode, "pump": False})

    def set_pump(self, farm_id, action):
        if action not in ("on", "off"):
            raise ValueError("Invalid pump action.")
        with self.lock:
            if self.farm(farm_id)["mode"] != "manual":
                raise ValueError(
                    "Switch to Manual mode before controlling the pump."
                )
            self._change("farms", farm_id, {"pump": action == "on"})

    def set_levels(self, farm_id, data):
        self._change("farms", farm_id, irrigation_settings.validate(data))

    def state(self, farm_id):
        farm = self.farm(farm_id)
        return {
            key: farm[key]
            for key in ("name", "mode", "pump", "latest",
                        "pump_on_below", "pump_off_at")
        }

    def latest(self, farm_id):
        """The shape the dashboard scripts expect."""
        farm = self.farm(farm_id)
        reading = farm["latest"] or {}
        numbers = (
            "soil_moisture1", "soil_moisture2", "soil_moisture3",
            "soil_moisture4", "average_soil_moisture", "temperature",
            "humidity", "light"
        )
        average = reading.get("average_soil_moisture", 0)
        return {
            **{name: reading.get(name, 0) for name in numbers},
            "soil_moisture": average,
            "rain": reading.get("rain", False),
            "soil_status": reading.get("soil_status", "NO DATA"),
            # Mode and pump are the current commands, not the last reading's.
            "pump": farm["pump"],
            "mode": farm["mode"],
            "last_updated": reading.get("time", "No readings yet"),
            "online": is_online(farm)
        }

    def _recent(self, farm_id):
        """Newest 30 readings. Pages ask every few seconds, so Firebase is
        only read again after a new reading, to stay inside the free plan."""
        with self.lock:
            rows = self.recent.get(farm_id)
            if rows is None:
                rows = self.store.readings(farm_id, 30)
                self.recent[farm_id] = rows
            return rows

    def chart(self, farm_id):
        rows = list(reversed(self._recent(farm_id)))
        return {
            "labels": [str(r.get("time", ""))[11:19] for r in rows],
            "soil": [r.get("average_soil_moisture") for r in rows],
            "temperature": [r.get("temperature") for r in rows],
            "humidity": [r.get("humidity") for r in rows]
        }

    def history(self, farm_id, limit=20):
        return [
            {field: item.get(field) for field in READING_FIELDS}
            for item in self._recent(farm_id)[:limit]
        ]


# ------------------------------------------------------------
# Web pages and API
# ------------------------------------------------------------

def current_customer(service):
    """The logged-in customer's record, or None."""
    uid = session.get("customer")
    if not uid or service is None:
        return None

    record = service.user(uid)
    if (
        not record
        or not record["active"]
        or record["session_version"] != session.get("version")
    ):
        session.clear()
        return None
    return record


def create_blueprint(service):
    pages = Blueprint("customers", __name__)

    # customer ------------------------------------------------

    def customer_page(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            user = current_customer(service)
            if not user:
                return redirect(url_for("login"))
            return view(user, *args, **kwargs)

        return wrapper

    @pages.route("/my")
    @customer_page
    def my_dashboard(user):
        farms = service.farms_of(user["id"])
        if len(farms) == 1:
            return redirect(url_for("customers.my_farm", farm_id=farms[0]["id"]))
        return render_template(
            "my_farms.html",
            user=user,
            farms=farms,
            csrf=auth.csrf_token()
        )

    def farm_page(template, user, farm_id, **extra):
        farm = service.farm(farm_id)
        if not farm or farm["owner"] != user["id"]:
            abort(404)
        return render_template(
            template,
            farm=farm,
            api=f"/api/my/farms/{farm_id}",
            camera=user["camera"],
            many_farms=len(service.farms_of(user["id"])) > 1,
            csrf=auth.csrf_token(),
            **extra
        )

    @pages.route("/my/farms/<farm_id>")
    @customer_page
    def my_farm(user, farm_id):
        return farm_page("index.html", user, farm_id)

    @pages.route("/my/farms/<farm_id>/sensors")
    @customer_page
    def my_sensors(user, farm_id):
        return farm_page("my_sensors.html", user, farm_id)

    @pages.route("/my/farms/<farm_id>/camera")
    @customer_page
    def my_camera(user, farm_id):
        # The viewer token is only sent to users the admin allowed.
        return farm_page(
            "my_camera.html", user, farm_id,
            viewer_token=(
                os.environ.get("CAMERA_VIEWER_TOKEN", "")
                if user["camera"] else ""
            ),
            stream_url=url_for("proxy_camera_stream"),
            capture_url=url_for("proxy_camera_capture")
        )

    @pages.route("/my/farms/<farm_id>/analytics")
    @customer_page
    def my_analytics(user, farm_id):
        return farm_page("analytics.html", user, farm_id)

    @pages.route("/my/password", methods=["GET", "POST"])
    @customer_page
    def my_password(user):
        error, status = None, 200

        if request.method == "POST":
            address = request.remote_addr
            new = request.form.get("new", "")

            if not auth.valid_csrf(request.form.get("csrf")):
                error, status = "The page expired. Please try again.", 400
            elif auth.is_locked(address):
                error, status = "Too many attempts. Wait one minute.", 429
            elif new != request.form.get("repeat", ""):
                error, status = "The two new passwords do not match.", 400
            else:
                try:
                    service.change_own_password(
                        user["id"], request.form.get("current", ""), new
                    )
                except ValueError as problem:
                    auth.record_failure(address)
                    error, status = str(problem), 400
                except firebase_login.LoginUnavailable:
                    error, status = "Passwords cannot be changed right now.", 503
                else:
                    auth.clear_failures(address)
                    # Keep this browser signed in; other sessions end.
                    session["version"] = service.user(user["id"])["session_version"]
                    return render_template(
                        "password.html", done=True, csrf=auth.csrf_token()
                    )

        return render_template(
            "password.html", error=error, csrf=auth.csrf_token()
        ), status

    # admin ---------------------------------------------------

    def admin_form(view):
        """Admin-only page; POSTs need the page's CSRF token."""

        @wraps(view)
        @auth.admin_page
        def wrapper(*args, **kwargs):
            if service is None:
                return "Firebase is not connected.", 503
            if request.method == "POST" and not auth.valid_csrf(
                request.form.get("csrf")
            ):
                abort(400)
            if "uid" in kwargs and not service.user(kwargs["uid"]):
                abort(404)
            if "farm_id" in kwargs and not service.farm(kwargs["farm_id"]):
                abort(404)
            return view(*args, **kwargs)

        return wrapper

    def farm_list(message=None, error=None, device_key=None, key_for=None,
                  status=200):
        users = service.users()
        farms = service.farms()
        return render_template(
            "admin_farms.html",
            farms=farms,
            online={farm["id"] for farm in farms if is_online(farm)},
            users=users,
            names={u["id"]: u["name"] for u in users},
            message=message,
            error=error,
            device_key=device_key,
            key_for=key_for,
            csrf=auth.csrf_token()
        ), status

    def user_list(message=None, error=None, status=200):
        farms = service.farms()
        return render_template(
            "admin_customers.html",
            customers=service.users(),
            owned={
                farm["owner"]: [f for f in farms if f["owner"] == farm["owner"]]
                for farm in farms if farm["owner"]
            },
            message=message,
            error=error,
            csrf=auth.csrf_token()
        ), status

    @pages.route("/admin/farms", methods=["GET", "POST"])
    @admin_form
    def manage_farms():
        if request.method == "GET":
            return farm_list()
        try:
            service.create_farm(request.form.get("name", ""))
        except ValueError as error:
            return farm_list(error=str(error), status=400)
        return farm_list(message="Farm created.")

    @pages.route("/admin/farms/<farm_id>")
    @admin_form
    def view_farm(farm_id):
        return render_template(
            "customer.html",
            record=service.farm(farm_id),
            api_base=f"/api/admin/farms/{farm_id}",
            admin_view=True,
            csrf=auth.csrf_token()
        )

    @pages.route("/admin/farms/<farm_id>/assign", methods=["POST"])
    @admin_form
    def assign(farm_id):
        uid = request.form.get("uid", "")
        try:
            service.assign(farm_id, uid)
        except ValueError as error:
            return farm_list(error=str(error), status=400)
        name = service.farm(farm_id)["name"]
        return farm_list(message=(
            f"{name} given to {service.user(uid)['name']}." if uid
            else f"User removed from {name}."
        ))

    @pages.route("/admin/farms/<farm_id>/device-key", methods=["POST"])
    @admin_form
    def device_key(farm_id):
        name = service.farm(farm_id)["name"]
        return farm_list(
            message=f"New device key for {name}. Any old key stopped working.",
            device_key=service.new_device_key(farm_id),
            key_for=name
        )

    @pages.route("/admin/customers")
    @admin_form
    def manage():
        return user_list()

    @pages.route("/admin/customers/<uid>/password", methods=["POST"])
    @admin_form
    def password(uid):
        try:
            service.reset_password(uid, request.form.get("password", ""))
        except ValueError as error:
            return user_list(error=str(error), status=400)
        return user_list(
            message=f"Password changed for {service.user(uid)['name']}."
        )

    @pages.route("/admin/customers/<uid>/active", methods=["POST"])
    @admin_form
    def active(uid):
        enabled = request.form.get("active") == "1"
        service.set_active(uid, enabled)
        return user_list(
            message=f"{service.user(uid)['name']}: {'enabled' if enabled else 'disabled'}."
        )

    @pages.route("/admin/customers/<uid>/camera", methods=["POST"])
    @admin_form
    def camera_access(uid):
        allowed = request.form.get("camera") == "1"
        service.set_camera(uid, allowed)
        return user_list(
            message=f"{service.user(uid)['name']}: camera access {'on' if allowed else 'off'}."
        )

    # data (owner and admin) and control (owner only) --------

    def for_farm(view, admin_route):
        """Give the view only a farm the caller may see."""

        @wraps(view)
        def wrapper(farm_id):
            if service is None:
                return jsonify({
                    "success": False, "message": "Firebase is not connected."
                }), 503

            if admin_route:
                if not auth.is_admin():
                    return jsonify({
                        "success": False, "message": "Please log in as admin."
                    }), 401
                if not service.farm(farm_id):
                    abort(404)
            else:
                user = current_customer(service)
                if not user:
                    return jsonify({
                        "success": False, "message": "Please log in."
                    }), 401
                farm = service.farm(farm_id)
                if not farm or farm["owner"] != user["id"]:
                    abort(404)

            if request.method == "POST" and not auth.valid_csrf(
                request.headers.get("X-CSRF-Token")
            ):
                return jsonify({
                    "success": False,
                    "message": "Session expired. Reload the page."
                }), 403

            try:
                return view(farm_id)
            except ValueError as error:
                return jsonify({"success": False, "message": str(error)}), 400

        return wrapper

    def state(farm_id):
        return jsonify(service.state(farm_id))

    def readings(farm_id):
        return jsonify(service.history(farm_id))

    def latest(farm_id):
        return jsonify(service.latest(farm_id))

    def chart(farm_id):
        return jsonify(service.chart(farm_id))

    def mode(farm_id):
        data = request.get_json(silent=True) or {}
        service.set_mode(farm_id, data.get("mode"))
        return jsonify({"success": True})

    def pump(farm_id):
        data = request.get_json(silent=True) or {}
        service.set_pump(farm_id, data.get("action"))
        return jsonify({"success": True})

    def levels(farm_id):
        service.set_levels(farm_id, request.get_json(silent=True) or {})
        return jsonify({
            "success": True,
            "message": "Saved. Applies from the next sensor reading."
        })

    # Only the farm's user controls irrigation; the admin can look.
    for name, view, method, admin_may in (
        ("state", state, "GET", True), ("readings", readings, "GET", True),
        ("mode", mode, "POST", False), ("pump", pump, "POST", False),
        ("levels", levels, "POST", False),
        ("latest", latest, "GET", False), ("history", chart, "GET", False)
    ):
        pages.add_url_rule(
            f"/api/my/farms/<farm_id>/{name}", f"my_{name}",
            for_farm(view, False), methods=[method]
        )
        if admin_may:
            pages.add_url_rule(
                f"/api/admin/farms/<farm_id>/{name}", f"admin_{name}",
                for_farm(view, True), methods=[method]
            )

    return pages
