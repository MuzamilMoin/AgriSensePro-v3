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


def admin_username():
    return (
        os.environ.get("ADMIN_USERNAME", "").strip()
        or _load_file().get("username")
        or "admin"
    )


def is_admin_username(username):
    """Customers may not use the admin's name."""
    return username.strip().lower() == admin_username().lower()


def check_login(username, password):
    stored = _load_file()
    # Capital letters and stray spaces do not matter in the username.
    user_ok = secrets.compare_digest(
        username.strip().lower().encode(), admin_username().lower().encode()
    )

    # A space or new line pasted into the hosting settings is ignored.
    env_password = os.environ.get("ADMIN_PASSWORD", "").strip()
    if env_password:
        password_ok = secrets.compare_digest(
            password.strip().encode(), env_password.encode()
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


def is_owner():
    """The system owner: sees their own farm, camera and history.

    This alone does not open the admin panel.
    """
    return session.get("owner") is True or is_admin()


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
    """Ask for the admin username and password first."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not is_admin():
            return redirect(url_for("admin_login"))
        return view(*args, **kwargs)

    return wrapper


def owner_page(view):
    """Pages showing the owner's farm."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not is_owner():
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapper


def owner_api(view):
    """Data from the owner's farm."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        if not is_owner():
            return jsonify({
                "success": False,
                "message": "Please log in."
            }), 401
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
