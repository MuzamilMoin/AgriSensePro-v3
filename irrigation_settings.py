"""Pump thresholds used in automatic mode.

Saved to irrigation_settings.json and, when Firebase is connected, to
Firestore so they survive a restart of a free hosting service.
"""

import json
import os

SETTINGS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "irrigation_settings.json"
)

DEFAULTS = {"pump_on_below": 40.0, "pump_off_at": 55.0}


def validate(data):
    """Return clean settings, or raise ValueError."""
    try:
        on_below = float(data["pump_on_below"])
        off_at = float(data["pump_off_at"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("Enter a number in both boxes.")

    if not 0 <= on_below < off_at <= 100:
        raise ValueError(
            "Use values from 0 to 100, with the ON level lower "
            "than the OFF level."
        )

    return {"pump_on_below": on_below, "pump_off_at": off_at}


def load(db):
    if db is not None:
        try:
            document = db.collection("settings").document("irrigation").get(
                timeout=10
            )
            if document.exists:
                return validate(document.to_dict())
        except Exception as error:
            print("Could not read settings from Firebase:", error)

    try:
        with open(SETTINGS_FILE, encoding="utf-8") as handle:
            return validate(json.load(handle))
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save(db, settings):
    """Save the settings. Returns True if Firebase also has them."""
    with open(SETTINGS_FILE, "w", encoding="utf-8") as handle:
        json.dump(settings, handle)

    if db is None:
        return False

    try:
        db.collection("settings").document("irrigation").set(
            settings, timeout=10
        )
        return True
    except Exception as error:
        print("Could not save settings to Firebase:", error)
        return False
