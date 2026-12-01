"""
JARVIS's log file, so problems can be traced after the fact - on your PC or,
later, on someone else's.

    <data folder>/logs/jarvis.log    (e.g. C:\\Users\\<you>\\.jarvis\\logs\\jarvis.log)

It records startups, errors with full details, brain fallbacks, failed actions,
setting changes and crashes (including in background threads). It is capped at
about 1 MB, keeping the last 3 files.

Privacy: what you say is NOT written to the log unless the log_conversations
setting is on (handy when tracking down a misunderstanding); otherwise only the
fact that you said something, and its length. Passwords, API keys and tokens
are hidden from every line (redact.py).
"""

import logging
import logging.handlers
import os
import platform
import sys
import threading

from .profile import DATA_DIR

LOG_FILE = os.path.join(DATA_DIR, "logs", "jarvis.log")
LOG_CONVERSATIONS = False

log = logging.getLogger("jarvis")
_ready = False


def setup():
    """Start logging to the file and catch any crash. Safe to call twice."""
    global _ready
    if _ready:
        return
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    from .redact import LogFormatter      # hides passwords, keys and tokens
    handler.setFormatter(LogFormatter("%(asctime)s %(levelname)-7s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False

    def crash(kind, value, tb):
        if not issubclass(kind, KeyboardInterrupt):
            log.critical("JARVIS crashed", exc_info=(kind, value, tb))
        sys.__excepthook__(kind, value, tb)

    def thread_crash(args):
        if args.exc_type is not SystemExit:
            log.error("Crash in background thread %s", args.thread.name if args.thread
                      else "?", exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
        threading.__excepthook__(args)

    sys.excepthook = crash
    threading.excepthook = thread_crash
    _ready = True
    from . import __version__
    log.info("===== JARVIS %s starting: Python %s on %s =====", __version__,
             platform.python_version(), platform.platform())


def heard(text, how="spoken"):
    """Note something the user said (its words only if log_conversations is on)."""
    if LOG_CONVERSATIONS:
        log.info("User (%s): %s", how, text)
    else:
        log.info("User (%s): %d characters", how, len(text))


def replied(text):
    if LOG_CONVERSATIONS:
        log.info("JARVIS: %s", text)
