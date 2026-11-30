"""Check a customer's email and password with Firebase Authentication.

Needs the project's Web API Key (Firebase console > Project settings >
General), from the FIREBASE_WEB_API_KEY environment variable or a .env file.
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request

ENV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
URL = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword"


class LoginUnavailable(Exception):
    """The password could not be checked at all."""


def web_api_key():
    value = os.environ.get("FIREBASE_WEB_API_KEY", "").strip()
    if value:
        return value

    try:
        with open(ENV_FILE, "rb") as handle:
            raw = handle.read()
        # PowerShell's ">" writes UTF-16; Notepad and VS Code write UTF-8.
        utf16 = raw.startswith((b"\xff\xfe", b"\xfe\xff"))
        text = raw.decode("utf-16" if utf16 else "utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return ""

    for line in text.splitlines():
        name, separator, rest = line.partition("=")
        if separator and name.strip() == "FIREBASE_WEB_API_KEY":
            return rest.strip().strip("\"',")

    return ""


def verify(email, password):
    """Return the account's UID, or None if the details are wrong."""
    key = web_api_key()
    if not key:
        raise LoginUnavailable("FIREBASE_WEB_API_KEY is not set.")

    request = urllib.request.Request(
        f"{URL}?key={urllib.parse.quote(key)}",
        data=json.dumps({
            "email": email,
            "password": password,
            "returnSecureToken": True
        }).encode(),
        headers={"Content-Type": "application/json"}
    )

    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)["localId"]

    except urllib.error.HTTPError as error:
        try:
            reason = json.load(error)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            reason = f"HTTP {error.code}"

        if reason.split()[0] in (
            "EMAIL_NOT_FOUND", "INVALID_PASSWORD",
            "INVALID_LOGIN_CREDENTIALS", "INVALID_EMAIL", "USER_DISABLED",
            "MISSING_PASSWORD", "TOO_MANY_ATTEMPTS_TRY_LATER"
        ):
            return None

        raise LoginUnavailable(reason)

    except (urllib.error.URLError, OSError, ValueError, KeyError) as error:
        raise LoginUnavailable(str(error))
