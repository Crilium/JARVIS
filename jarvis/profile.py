"""
Who JARVIS is working for, and where that person's data lives.

Everything personal is kept OUT of the code folder, in the user's data folder:
  settings.json  settings changed by voice      mic.json           chosen microphone
  memory.db      his memories                   google_client.json Google sign-in app
The folder is ~/.jarvis (C:\\Users\\<you>\\.jarvis) unless the JARVIS_DATA
environment variable points somewhere else. Each Windows user gets their own.

The user's name, what JARVIS calls them ("sir" by default) and extra words for
speech recognition are settings (main.py registers them), asked for on first run.
"""

import os
import re
import shutil

CODE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("JARVIS_DATA") or os.path.join(os.path.expanduser("~"), ".jarvis")
PERSONAL_FILES = ["settings.json", "mic.json", "memory.db", "google_client.json"]

# Filled in from settings (main.py)
NAME = ""                 # the user's name
CALL_ME = "sir"           # how JARVIS addresses them: "sir", "ma'am", their name, or ""
SPEECH_HINTS = ""         # extra words for speech recognition: their apps, games, people


def data_file(name):
    """Path of a personal file in the user's data folder (created if needed)."""
    os.makedirs(DATA_DIR, exist_ok=True)
    return os.path.join(DATA_DIR, name)


def move_old_files():
    """Earlier versions kept personal files in the code folder: move them once.
    Returns the names moved."""
    moved = []
    for name in PERSONAL_FILES:
        old, new = os.path.join(CODE_DIR, name), data_file(name)
        if os.path.exists(old) and not os.path.exists(new):
            shutil.move(old, new)
            moved.append(name)
    return moved


def personalize(text):
    """Swap the default "sir" in JARVIS's lines for what the user wants to be
    called ("Yes, sir?" -> "Yes, Aaron?"), or drop it if they prefer nothing."""
    if CALL_ME.strip().lower() == "sir":
        return text
    if not CALL_ME.strip():
        text = re.sub(r",\s*sir\b", "", text, flags=re.I)      # "Yes, sir?" -> "Yes?"
        text = re.sub(r"\bsir,\s*", "", text, flags=re.I)      # "Sir, your..." -> "your..."
        text = re.sub(r"\s*\bsir\b", "", text, flags=re.I)
        # Capitalize sentence starts again (after any [mood] tag)
        return re.sub(r"(^|[.!?]\s+)(\s*(?:\[[^\]]*\]\s*)*)([a-z])",
                      lambda m: m.group(1) + m.group(2) + m.group(3).upper(), text)

    def swap(match):
        word = CALL_ME.strip()
        return word[:1].upper() + word[1:] if match.group(0)[0].isupper() else word
    return re.sub(r"\bsir\b", swap, text, flags=re.I)
