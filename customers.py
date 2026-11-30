"""Customer accounts and their hardware data.

Only the admin creates accounts; there is no signup. Each customer has:

    customers/<username>              account, settings and latest reading
    customers/<username>/readings     that customer's sensor history

Their ESP32 identifies itself with a secret device key sent in the
X-Device-Key header. Passwords and device keys are stored only as hashes.

Customer records are cached in memory, so run the app with one worker.
"""

import hashlib
import math
import re
import secrets
import threading
from datetime import datetime, timezone
from functools import wraps

from flask import (
    Blueprint, abort, jsonify, redirect, render_template, request, session,
    url_for
)
from werkzeug.security import check_password_hash, generate_password_hash

import auth
import irrigation_settings

USERNAME_PATTERN = re.compile(r"^[a-z0-9_-]{3,30}$")
MIN_PASSWORD = 8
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

    def _document(self, username):
        return self.db.collection("customers").document(username)

    def get(self, username):
        snapshot = self._document(username).get(timeout=15)
        return snapshot.to_dict() if snapshot.exists else None

    def create(self, username, data):
        self._document(username).create(data, timeout=15)

    def update(self, username, data):
        self._document(username).update(data, timeout=15)

    def all(self):
        return [
            item.to_dict()
            for item in self.db.collection("customers").stream(timeout=15)
        ]

    def find_by_device(self, key_hash):
        from google.cloud.firestore_v1.base_query import FieldFilter

        query = (
            self.db.collection("customers")
            .where(filter=FieldFilter("device_key_hash", "==", key_hash))
            .limit(1)
        )
        for item in query.stream(timeout=15):
            return item.to_dict()
        return None

    def add_reading(self, username, reading):
        self._document(username).collection("readings").add(
            reading, timeout=15
        )

    def readings(self, username, limit):
        from google.cloud import firestore

        query = (
            self._document(username).collection("readings")
            .order_by("created", direction=firestore.Query.DESCENDING)
            .limit(limit)
        )
        return [item.to_dict() for item in query.stream(timeout=15)]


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
        "light": number(data, "lightPercentage"),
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


class CustomerService:

    def __init__(self, store, spreadsheet=None):
        self.store = store
        self.spreadsheet = spreadsheet
        self.lock = threading.RLock()
        self.cache = {}
        self.devices = {}
        self.tabs = {}

    # accounts ------------------------------------------------

    def get(self, username):
        with self.lock:
            if username not in self.cache:
                if not USERNAME_PATTERN.match(username or ""):
                    return None
                record = self.store.get(username)
                if record is None:
                    return None
                self.cache[username] = record
            return self.cache[username]

    def change(self, username, data):
        with self.lock:
            record = self.get(username)
            self.store.update(username, data)
            record.update(data)
            return record

    def create(self, username, name, password):
        """Create an account and return its device key (shown once)."""
        if not USERNAME_PATTERN.match(username):
            raise ValueError(
                "Username: 3 to 30 characters, using small letters, "
                "numbers, - or _."
            )
        if len(password) < MIN_PASSWORD:
            raise ValueError(
                f"Password must have at least {MIN_PASSWORD} characters."
            )

        with self.lock:
            if self.get(username):
                raise ValueError("That username is already used.")

            device_key = secrets.token_urlsafe(32)
            record = {
                "username": username,
                "name": name.strip()[:80] or username,
                "password_hash": generate_password_hash(password),
                "device_key_hash": hash_key(device_key),
                "session_version": 1,
                "active": True,
                "mode": "automatic",
                "pump": False,
                "latest": None,
                **irrigation_settings.DEFAULTS
            }
            self.store.create(username, record)
            self.cache[username] = record
            return device_key

    def authenticate(self, username, password):
        record = self.get(username.strip().lower())
        if not record or not record.get("active"):
            return None
        if not check_password_hash(record["password_hash"], password):
            return None
        return record

    def reset_password(self, username, password):
        if len(password) < MIN_PASSWORD:
            raise ValueError(
                f"Password must have at least {MIN_PASSWORD} characters."
            )
        self.change(username, {
            "password_hash": generate_password_hash(password),
            # Signs out anyone using the old password.
            "session_version": self.get(username)["session_version"] + 1
        })

    def set_active(self, username, active):
        self.change(username, {"active": bool(active)})

    def new_device_key(self, username):
        device_key = secrets.token_urlsafe(32)
        with self.lock:
            self.devices.pop(self.get(username)["device_key_hash"], None)
            self.change(username, {"device_key_hash": hash_key(device_key)})
        return device_key

    def all(self):
        return sorted(self.store.all(), key=lambda item: item["username"])

    # hardware ------------------------------------------------

    def by_device_key(self, device_key):
        key_hash = hash_key(device_key)
        with self.lock:
            username = self.devices.get(key_hash)
            if username is None:
                found = self.store.find_by_device(key_hash)
                if not found:
                    return None
                username = found["username"]
                self.devices[key_hash] = username
            record = self.get(username)

        if not record or not record.get("active"):
            return None
        return record

    def record_reading(self, username, data):
        reading = parse_reading(data)

        with self.lock:
            record = self.get(username)
            pump = record["pump"]
            if record["mode"] == "automatic":
                pump = automatic_pump(
                    pump, reading["average_soil_moisture"],
                    reading["rain"], record
                )
            reading.update({
                "pump": pump,
                "mode": record["mode"],
                "time": datetime.now(timezone.utc).strftime(
                    "%Y-%m-%d %H:%M:%S UTC"
                )
            })
            self.change(username, {"pump": pump, "latest": reading})

        self.store.add_reading(
            username, {**reading, "created": datetime.now(timezone.utc)}
        )
        self._save_to_sheet(username, reading)
        return record

    def _save_to_sheet(self, username, reading):
        """Optional copy: one Google Sheets tab per customer."""
        if self.spreadsheet is None:
            return
        try:
            tab = self.tabs.get(username)
            if tab is None:
                title = f"customer-{username}"
                existing = {w.title: w for w in self.spreadsheet.worksheets()}
                tab = existing.get(title)
                if tab is None:
                    tab = self.spreadsheet.add_worksheet(
                        title=title, rows=1000, cols=len(READING_FIELDS)
                    )
                    tab.append_row(list(READING_FIELDS))
                self.tabs[username] = tab
            tab.append_row([reading[field] for field in READING_FIELDS])
        except Exception as error:
            print("Google Sheets save failed for", username, ":", error)

    # control -------------------------------------------------

    def set_mode(self, username, mode):
        if mode not in ("automatic", "manual"):
            raise ValueError("Invalid mode.")
        self.change(username, {"mode": mode, "pump": False})

    def set_pump(self, username, action):
        if action not in ("on", "off"):
            raise ValueError("Invalid pump action.")
        with self.lock:
            if self.get(username)["mode"] != "manual":
                raise ValueError(
                    "Switch to Manual mode before controlling the pump."
                )
            self.change(username, {"pump": action == "on"})

    def set_levels(self, username, data):
        self.change(username, irrigation_settings.validate(data))

    def state(self, username):
        record = self.get(username)
        return {
            key: record[key]
            for key in ("name", "mode", "pump", "latest",
                        "pump_on_below", "pump_off_at")
        }

    def history(self, username, limit=20):
        return [
            {field: item.get(field) for field in READING_FIELDS}
            for item in self.store.readings(username, limit)
        ]


# ------------------------------------------------------------
# Web pages and API
# ------------------------------------------------------------

def current_customer(service):
    """The logged-in customer's record, or None."""
    username = session.get("customer")
    if not username or service is None:
        return None

    record = service.get(username)
    if (
        not record
        or not record.get("active")
        or record["session_version"] != session.get("version")
    ):
        session.clear()
        return None
    return record


def create_blueprint(service):
    pages = Blueprint("customers", __name__)

    def unavailable():
        return jsonify({
            "success": False,
            "message": "Firebase is not connected."
        }), 503

    # customer ------------------------------------------------

    @pages.route("/my")
    def my_dashboard():
        record = current_customer(service)
        if not record:
            return redirect(url_for("login"))
        return render_template(
            "customer.html",
            record=record,
            api_base="/api/my",
            admin_view=False,
            csrf=auth.csrf_token()
        )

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
            if "username" in kwargs and not service.get(kwargs["username"]):
                abort(404)
            return view(*args, **kwargs)

        return wrapper

    def customer_list(message=None, error=None, device_key=None,
                      key_for=None, status=200):
        return render_template(
            "admin_customers.html",
            customers=service.all(),
            message=message,
            error=error,
            device_key=device_key,
            key_for=key_for,
            csrf=auth.csrf_token()
        ), status, {"Cache-Control": "no-store"}

    @pages.route("/admin/customers", methods=["GET", "POST"])
    @admin_form
    def manage():
        if request.method == "GET":
            return customer_list()

        username = request.form.get("username", "").strip().lower()
        try:
            if auth.is_admin_username(username):
                raise ValueError("That username is already used.")
            key = service.create(
                username,
                request.form.get("name", ""),
                request.form.get("password", "")
            )
        except ValueError as error:
            return customer_list(error=str(error), status=400)

        return customer_list(
            message=f"Account '{username}' created.",
            device_key=key, key_for=username
        )

    @pages.route("/admin/customers/<username>")
    @admin_form
    def view_customer(username):
        return render_template(
            "customer.html",
            record=service.get(username),
            api_base=f"/api/admin/customers/{username}",
            admin_view=True,
            csrf=auth.csrf_token()
        )

    @pages.route("/admin/customers/<username>/password", methods=["POST"])
    @admin_form
    def password(username):
        try:
            service.reset_password(username, request.form.get("password", ""))
        except ValueError as error:
            return customer_list(error=str(error), status=400)
        return customer_list(message=f"Password changed for '{username}'.")

    @pages.route("/admin/customers/<username>/active", methods=["POST"])
    @admin_form
    def active(username):
        enabled = request.form.get("active") == "1"
        service.set_active(username, enabled)
        return customer_list(
            message=f"'{username}' {'enabled' if enabled else 'disabled'}."
        )

    @pages.route("/admin/customers/<username>/device-key", methods=["POST"])
    @admin_form
    def device_key(username):
        return customer_list(
            message=f"New device key for '{username}'. The old one stopped working.",
            device_key=service.new_device_key(username),
            key_for=username
        )

    # data and control, shared by customer and admin ----------

    def for_account(view):
        """Give the view the account it may act on, and no other."""

        @wraps(view)
        def wrapper(username=None):
            if service is None:
                return unavailable()

            if username is None:
                record = current_customer(service)
                if not record:
                    return jsonify({
                        "success": False, "message": "Please log in."
                    }), 401
                account = record["username"]
            else:
                if not auth.is_admin():
                    return jsonify({
                        "success": False, "message": "Please log in as admin."
                    }), 401
                if not service.get(username):
                    abort(404)
                account = username

            if request.method == "POST" and not auth.valid_csrf(
                request.headers.get("X-CSRF-Token")
            ):
                return jsonify({
                    "success": False,
                    "message": "Session expired. Reload the page."
                }), 403

            try:
                return view(account)
            except ValueError as error:
                return jsonify({"success": False, "message": str(error)}), 400

        return wrapper

    def state(account):
        return jsonify(service.state(account))

    def readings(account):
        return jsonify(service.history(account))

    def mode(account):
        data = request.get_json(silent=True) or {}
        service.set_mode(account, data.get("mode"))
        return jsonify({"success": True})

    def pump(account):
        data = request.get_json(silent=True) or {}
        service.set_pump(account, data.get("action"))
        return jsonify({"success": True})

    def levels(account):
        service.set_levels(account, request.get_json(silent=True) or {})
        return jsonify({
            "success": True,
            "message": "Saved. Applies from the next sensor reading."
        })

    for name, view, method in (
        ("state", state, "GET"), ("readings", readings, "GET"),
        ("mode", mode, "POST"), ("pump", pump, "POST"),
        ("levels", levels, "POST")
    ):
        handler = for_account(view)
        pages.add_url_rule(
            f"/api/my/{name}", f"my_{name}", handler, methods=[method]
        )
        pages.add_url_rule(
            f"/api/admin/customers/<username>/{name}", f"admin_{name}",
            handler, methods=[method]
        )

    return pages
