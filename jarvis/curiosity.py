"""
Curiosity: questions JARVIS wonders about and asks later, at a good moment.

When the user mentions something with an outcome still to come (an interview on
Friday, a trip, a project milestone, feeling unwell), the brain saves an OPEN
QUESTION with `wonder`: what to ask, how much it matters, and when it's ripe.
Later, at a natural opening, JARVIS asks one softly ("Sir, if I may: how did the
interview go?"). The user can answer, say "not now" (asked again another day)
or "drop it" (never again, and he remembers not to ask about that sort of thing).

Openings: right after a finished conversation, and inside the morning briefing.
Never when (see may_ask_now): JARVIS is busy, a routine is waiting, another app
is using the microphone (a call), a game or presentation is fullscreen, Focus or
Do Not Disturb is on, the user is away or the PC is locked, private mode is on,
it's quiet hours, he asked less than SPACING_HOURS ago, or today's limit is used.
"""

import ctypes
import datetime
import winreg

from . import memory
from .log import log

PER_DAY = 1               # setting curiosity: questions a day (0 = never ask)
QUIET_HOURS = "21:30-09:00"   # setting curiosity_quiet_hours ("" = none)
SPACING_HOURS = 3         # at least this long between two questions
MAX_OPEN = 30             # oldest, least important open questions drop off beyond this
SNOOZE_DAYS = 2           # "not now" (or no answer) asks again this much later
MAX_TRIES = 3             # asked this often without an answer: let it go

_ready = False


def _db():
    global _ready
    conn = memory._db()
    if not _ready:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, about TEXT,
                importance INTEGER DEFAULT 3, ripe TEXT, status TEXT DEFAULT 'open',
                created TEXT, asked_at TEXT, tries INTEGER DEFAULT 0)""")
        conn.commit()
        _ready = True
    return conn


def _stamp(when):
    return when.strftime("%Y-%m-%d %H:%M")


# ==========================================
# TOOLS THE BRAINS CAN CALL
# ==========================================

def wonder(question, ripe_in_days=1, importance=3, about=""):
    """Save an open question to ask the user later."""
    question = " ".join(str(question).split())
    if not question:
        return "Error: no question."
    try:
        importance = max(1, min(5, int(importance)))
        days = max(0.0, float(ripe_in_days))
    except (TypeError, ValueError):
        importance, days = 3, 1.0
    now = datetime.datetime.now()
    conn = _db()
    with conn:
        cur = conn.execute(
            "INSERT INTO questions (text, about, importance, ripe, created) "
            "VALUES (?, ?, ?, ?, ?)",
            (question, str(about or ""), importance,
             _stamp(now + datetime.timedelta(days=days)), _stamp(now)))
        # Keep the list short: drop the least important, oldest beyond MAX_OPEN
        conn.execute("""UPDATE questions SET status = 'dropped' WHERE id IN (
            SELECT id FROM questions WHERE status IN ('open', 'asked')
            ORDER BY importance DESC, created DESC LIMIT -1 OFFSET ?)""", (MAX_OPEN,))
    when = "now" if days == 0 else f"in {days:g} day" + ("" if days == 1 else "s")
    return f"I'll wonder about that (question #{cur.lastrowid}, ripe {when})."


def settle_question(question, outcome):
    """After asking: answered, not_now (ask another day) or drop (never again)."""
    conn = _db()
    row = _find(conn, question)
    if not row:
        return "No such open question."
    with conn:
        if outcome == "not_now":
            ripe = datetime.datetime.now() + datetime.timedelta(days=SNOOZE_DAYS)
            conn.execute("UPDATE questions SET status = 'open', ripe = ? WHERE id = ?",
                         (_stamp(ripe), row["id"]))
            return f"Snoozed; I'll ask again in {SNOOZE_DAYS} days or so."
        status = "dropped" if outcome == "drop" else "answered"
        conn.execute("UPDATE questions SET status = ? WHERE id = ?", (status, row["id"]))
    if outcome == "drop":
        topic = row["about"] or row["text"]
        memory.remember(f"The user doesn't want to be asked about {topic.rstrip('?.')}",
                        category="preference", importance=4,
                        tags=["questions", "asking", "curiosity"] + topic.lower().split()[:6])
        return "Dropped, and saved as a preference so I don't ask about it again."
    return "Marked answered. Save anything worth keeping with remember."


def list_questions():
    rows = _db().execute("SELECT * FROM questions WHERE status IN ('open', 'asked') "
                         "ORDER BY ripe").fetchall()
    if not rows:
        return "No open questions."
    return "\n".join(f"#{r['id']} (ripe {r['ripe']}, importance {r['importance']}): "
                     f"{r['text']}" for r in rows)


def _find(conn, ref):
    ref = str(ref).strip().lstrip("#")
    if ref.isdigit():
        return conn.execute("SELECT * FROM questions WHERE id = ?", (int(ref),)).fetchone()
    for row in conn.execute("SELECT * FROM questions WHERE status IN ('open', 'asked') "
                            "ORDER BY asked_at DESC"):
        if ref.lower() in row["text"].lower() or row["text"].lower() in ref.lower():
            return row
    return None


# ==========================================
# CHOOSING A QUESTION
# ==========================================

def ripe_question(now=None):
    """The question to ask now, if any: ripe, most important first."""
    now = now or datetime.datetime.now()
    conn = _db()
    with conn:
        # Asked but never settled (the user didn't answer): ask again later, a few times
        conn.execute("UPDATE questions SET status = 'dropped' WHERE status = 'asked' "
                     "AND tries >= ?", (MAX_TRIES,))
        conn.execute("UPDATE questions SET status = 'open', ripe = ? WHERE status = 'asked' "
                     "AND asked_at <= ?",
                     (_stamp(now + datetime.timedelta(days=SNOOZE_DAYS)),
                      _stamp(now - datetime.timedelta(hours=1))))
    return conn.execute("SELECT * FROM questions WHERE status = 'open' AND ripe <= ? "
                        "ORDER BY importance DESC, ripe LIMIT 1", (_stamp(now),)).fetchone()


def mark_asked(row, now=None):
    now = now or datetime.datetime.now()
    conn = _db()
    with conn:
        conn.execute("UPDATE questions SET status = 'asked', asked_at = ?, "
                     "tries = tries + 1 WHERE id = ?", (_stamp(now), row["id"]))


def _asked_since(since):
    return _db().execute("SELECT COUNT(*) FROM questions WHERE asked_at >= ?",
                         (_stamp(since),)).fetchone()[0]


def in_quiet_hours(now=None):
    now = now or datetime.datetime.now()
    try:
        start, end = (datetime.time.fromisoformat(t.strip()) for t in QUIET_HOURS.split("-"))
    except ValueError:
        return False
    t = now.time()
    return start <= t < end if start <= end else t >= start or t < end


# ==========================================
# IS NOW A GOOD MOMENT? (the "never" rules)
# ==========================================

def mic_in_use_by_another_app():
    """True while another app (a call, a recording) is using the microphone, from
    Windows' privacy records. JARVIS's own Python is left out, and so are records
    left behind by apps that crashed (no longer running)."""
    import psutil
    base = (r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager"
            r"\ConsentStore\microphone")
    in_use = []

    def collect(path, packaged):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    name = winreg.EnumKey(key, i)
                    if name == "NonPackaged":
                        collect(path + r"\NonPackaged", False)
                        continue
                    try:
                        with winreg.OpenKey(key, name) as app:
                            stop, _ = winreg.QueryValueEx(app, "LastUsedTimeStop")
                            start, _ = winreg.QueryValueEx(app, "LastUsedTimeStart")
                    except OSError:
                        continue
                    if stop == 0 and start and "python" not in name.lower():
                        in_use.append((name, packaged))
        except OSError:
            pass
    collect(base, True)
    if not in_use:
        return False
    running = {(p.info["exe"] or "").lower() for p in psutil.process_iter(["exe"])}
    for name, packaged in in_use:
        if packaged or name.replace("#", "\\").lower() in running:
            return True
    return False


def screen_is_busy():
    """Fullscreen game or video, presentation, Focus or Do Not Disturb, or a
    locked PC: Windows says notifications shouldn't interrupt now."""
    state = ctypes.c_int(0)
    try:
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0 \
                and state.value != 5:          # 5 = accepts notifications
            return True
    except (AttributeError, OSError):
        pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings") as key:
            if winreg.QueryValueEx(key, "NOC_GLOBAL_SETTING_TOASTS_ENABLED")[0] == 0:
                return True                    # Do Not Disturb
    except OSError:
        pass
    return _locked()


def _locked():
    user32 = ctypes.windll.user32
    desktop = user32.OpenInputDesktop(0, False, 0x0100)   # DESKTOP_SWITCHDESKTOP
    if not desktop:
        return True
    try:
        name = ctypes.create_unicode_buffer(64)
        user32.GetUserObjectInformationW(desktop, 2, name, ctypes.sizeof(name), None)
        return name.value.lower() != "default"
    finally:
        user32.CloseDesktop(desktop)


def may_ask_now(busy=False, events_waiting=False, now=None):
    """(True, "") when it's a good moment to ask a question, else (False, why)."""
    from . import cloud, routines, voice
    now = now or datetime.datetime.now()
    checks = [
        (PER_DAY <= 0, "curiosity is off"),
        (busy, "busy"),
        (events_waiting, "a routine or reminder is waiting"),
        (cloud.PRIVATE_MODE, "private mode"),
        (voice.MUTED, "muted"),
        (in_quiet_hours(now), "quiet hours"),
        (_asked_since(now - datetime.timedelta(hours=SPACING_HOURS)) > 0, "asked recently"),
        (_asked_since(now.replace(hour=0, minute=0, second=0)) >= PER_DAY,
         "today's questions are used"),
    ]
    for failed, why in checks:
        if failed:
            return False, why
    # The slower checks last
    for check, why in ((lambda: not routines.user_is_here(), "away"),
                       (screen_is_busy, "fullscreen, Focus, Do Not Disturb or locked"),
                       (mic_in_use_by_another_app, "the microphone is in use (a call?)")):
        try:
            if check():
                return False, why
        except Exception:
            log.exception("Curiosity check failed")
            return False, "couldn't check"
    return True, ""


# ==========================================
# TOOL DEFINITIONS
# ==========================================

def _tool(tool_name, description, required, **properties):
    return {"type": "function", "function": {
        "name": tool_name, "description": description,
        "parameters": {"type": "object", "required": required, "properties": properties}}}


TOOLS = [
    _tool("wonder",
          "Save a question to ask the user LATER, at a quiet moment, when they mention "
          "something whose outcome is still to come and a good friend would follow up: "
          "an interview, exam, trip, doctor's visit, a project deadline, a new hobby, "
          "feeling unwell. Not for things you need to know now (ask those directly), "
          "and not for trivia.", ["question", "ripe_in_days"],
          question={"type": "string", "description": "What to ask, as you'd say it, "
                    "e.g. 'How did the interview at Acme go?'"},
          ripe_in_days={"type": "number", "description": "When it makes sense to ask "
                        "(e.g. 1 for the day after the interview)"},
          importance={"type": "integer", "description": "5 = matters a lot to them, "
                      "3 = normal, 1 = idle curiosity"},
          about={"type": "string", "description": "The topic in a few words, e.g. "
                 "'the Acme interview'"}),
    _tool("settle_question",
          "After you asked one of your saved questions: answered (save what you learned "
          "with remember too), not_now (the user is busy: ask another day) or drop "
          "(they don't want to be asked about it).", ["question", "outcome"],
          question={"type": "string", "description": "#id or the question"},
          outcome={"type": "string", "enum": ["answered", "not_now", "drop"]}),
    _tool("list_questions", "List the questions you're saving to ask the user.", []),
]
FUNCTIONS = {"wonder": wonder, "settle_question": settle_question,
             "list_questions": list_questions}
