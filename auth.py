"""Admin login for AgriSense.

The password comes from the ADMIN_PASSWORD environment variable (for Render)
or from admin_credentials.json, created by running set_admin_password.py.
There is no default password: until one is set, nobody can log in.
"""

import json
import os
import secrets
import time
from functools import wraps

from flask import jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash

CREDENTIALS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "admin_credentials.json"
)

MAX_FAILURES = 5
LOCK_SECONDS = 60

_failures = {}


def _load_file():
    try:
        with open(CREDENTIALS_FILE, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def secret_key():
    """Key that signs the login cookie."""
    return (
        os.environ.get("SECRET_KEY")
        or _load_file().get("secret_key")
        or secrets.token_hex(32)
    )


def is_configured():
    return bool(
        os.environ.get("ADMIN_PASSWORD") or _load_file().get("password_hash")
    )


def check_login(username, password):
    stored = _load_file()
    expected_user = (
        os.environ.get("ADMIN_USERNAME") or stored.get("username") or "admin"
    )
    user_ok = secrets.compare_digest(username.encode(), expected_user.encode())

    env_password = os.environ.get("ADMIN_PASSWORD")
    if env_password:
        password_ok = secrets.compare_digest(
            password.encode(), env_password.encode()
        )
    elif stored.get("password_hash"):
        password_ok = check_password_hash(stored["password_hash"], password)
    else:
        password_ok = False

    return user_ok and password_ok


# Slow down password guessing.
def is_locked(address):
    count, last = _failures.get(address, (0, 0))
    if count < MAX_FAILURES:
        return False
    if time.time() - last > LOCK_SECONDS:
        _failures.pop(address, None)
        return False
    return True


def record_failure(address):
    count, _ = _failures.get(address, (0, 0))
    _failures[address] = (count + 1, time.time())


def clear_failures(address):
    _failures.pop(address, None)


def is_admin():
    return session.get("admin") is True


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def valid_csrf(supplied):
    expected = session.get("csrf")
    return bool(
        expected
        and supplied
        and secrets.compare_digest(supplied.encode(), expected.encode())
    )


def admin_page(view):
    """Send visitors who are not logged in to the login page."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not is_admin():
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapper


def admin_api(view):
    """Reject API calls that do not come from a logged-in admin page."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not is_admin():
            return jsonify({
                "success": False,
                "message": "Please log in as admin."
            }), 401

        if not valid_csrf(request.headers.get("X-CSRF-Token")):
            return jsonify({
                "success": False,
                "message": "Session expired. Reload the page."
            }), 403

        return view(*args, **kwargs)

    return wrapper
