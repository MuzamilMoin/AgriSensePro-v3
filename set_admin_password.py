"""Set the admin username and password for this computer.

Run:  python set_admin_password.py
"""

import getpass
import json
import secrets

from werkzeug.security import generate_password_hash

from auth import CREDENTIALS_FILE


def main():
    username = input("Admin username [admin]: ").strip() or "admin"
    password = getpass.getpass("New password (nothing shows while typing): ")

    if len(password) < 8:
        print("Use at least 8 characters. Nothing was changed.")
        return

    if password != getpass.getpass("Type it again: "):
        print("The passwords do not match. Nothing was changed.")
        return

    with open(CREDENTIALS_FILE, "w", encoding="utf-8") as handle:
        json.dump({
            "username": username,
            "password_hash": generate_password_hash(password),
            "secret_key": secrets.token_hex(32)
        }, handle)

    print("Saved. Restart the app, then open /login.")


if __name__ == "__main__":
    main()
