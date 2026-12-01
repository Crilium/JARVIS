"""
Talk to JARVIS from your phone, through a private Telegram bot.

Message the bot and JARVIS answers by message, using the same brain, tools and
safety rules as at the PC. When he needs your OK ("May I delete the old backup
folder, sir?") he asks by message too: reply yes or no. With the setting
phone_alerts on, his routines (morning briefing, email checks) and alerts
(timers) are also sent to your phone.

Setting it up (once):  .venv\\Scripts\\python extras\\set_telegram.py
It asks for the bot's token (from @BotFather in Telegram), then for one message
from your phone, which pairs JARVIS with your chat.

Safety:
- The bot token and your chat's number are kept in Windows Credential Manager,
  never in a file, and can't be changed by talking to JARVIS (so planted
  instructions can't send your messages to someone else's chat).
- Only messages from your paired chat are read; anyone else who finds the bot is
  ignored (and noted in the log).
- Messages older than STALE_SECONDS (sent while JARVIS was off) are skipped, so
  an old request never runs by surprise hours later.
- Nothing is sent or read while private mode is on.
- Passwords, keys and tokens are hidden from what's sent (redact.py).
- Messages pass through Telegram's servers, like any chat app.
"""

import queue
import threading
import time

import requests

from . import redact
from .log import log

ENABLED = True             # setting phone_messages (works once set up)
ALERTS = False             # setting phone_alerts: routines and alerts go to the phone too
ANSWER_SECONDS = 600       # how long a question by message waits for your reply
STALE_SECONDS = 600        # older messages are skipped
POLL_SECONDS = 50          # Telegram holds each check open this long (long polling)
MAX_MESSAGE = 4000         # Telegram's limit is 4096 characters

KEYRING_SERVICE = "JARVIS"
TOKEN_KEY = "telegram-bot-token"
CHAT_KEY = "telegram-chat-id"
API = "https://api.telegram.org/bot{token}/{method}"

_answers = queue.Queue()   # replies to a question JARVIS asked by message
_waiting = threading.Event()
_thread = None
_events = None


# ==========================================
# SET-UP (token and paired chat in Windows Credential Manager)
# ==========================================

def _secret(name):
    try:
        import keyring
        return keyring.get_password(KEYRING_SERVICE, name) or ""
    except Exception:
        return ""


def token():
    return _secret(TOKEN_KEY)


def chat_id():
    return _secret(CHAT_KEY)


def save(bot_token, chat):
    import keyring
    keyring.set_password(KEYRING_SERVICE, TOKEN_KEY, bot_token.strip())
    keyring.set_password(KEYRING_SERVICE, CHAT_KEY, str(chat).strip())


def forget():
    import keyring
    for name in (TOKEN_KEY, CHAT_KEY):
        try:
            keyring.delete_password(KEYRING_SERVICE, name)
        except keyring.errors.PasswordDeleteError:
            pass


def is_set_up():
    return bool(token() and chat_id())


def ready():
    """Set up, switched on, and not in private mode."""
    from . import cloud
    return ENABLED and not cloud.PRIVATE_MODE and is_set_up()


def call(method, params=None, timeout=15, bot_token=None):
    """One Telegram Bot API call. Returns its result, or raises RuntimeError."""
    bot_token = bot_token or token()
    try:
        response = requests.post(API.format(token=bot_token, method=method),
                                 json=params or {}, timeout=timeout)
        data = response.json()
    except (requests.exceptions.RequestException, ValueError) as error:
        # The address holds the token: never let it reach the log
        raise RuntimeError(redact.strip(str(error).replace(bot_token, "[token]")))
    if not data.get("ok"):
        raise RuntimeError(data.get("description") or "Telegram refused the request")
    return data.get("result")


# ==========================================
# SENDING AND ASKING
# ==========================================

def send(text):
    """Send a message to the paired chat. True if it went."""
    from . import profile, voice
    text = redact.strip(voice.strip_emotions(profile.personalize(str(text)))).strip()
    if not text or not ready():
        return False
    try:
        for start in range(0, len(text), MAX_MESSAGE):
            call("sendMessage", {"chat_id": chat_id(),
                                 "text": text[start:start + MAX_MESSAGE]})
        return True
    except RuntimeError as error:
        log.warning("Couldn't send a phone message: %s", error)
        return False


def ask(question, timeout=ANSWER_SECONDS):
    """Ask something by message and wait for the reply ("" if none in time)."""
    while not _answers.empty():
        _answers.get_nowait()          # an old, unanswered reply doesn't count
    _waiting.set()
    try:
        if not send(question):
            return ""
        try:
            return _answers.get(timeout=timeout)
        except queue.Empty:
            send("(No answer, so I took that as a no.)")
            return ""
    finally:
        _waiting.clear()


# ==========================================
# RECEIVING (a background thread)
# ==========================================

def start(events):
    """Start reading messages from the phone; each one is put on JARVIS's events
    queue as ("phone", text). Safe to call again (e.g. when the setting is
    switched on)."""
    global _thread, _events
    _events = events
    if _thread and _thread.is_alive():
        return
    if not is_set_up():
        return
    _thread = threading.Thread(target=_poll, name="telegram", daemon=True)
    _thread.start()
    log.info("Phone messages: listening")


def _poll():
    offset, failures, strangers = None, 0, set()
    while True:
        if not ready():
            time.sleep(10)
            continue
        params = {"timeout": POLL_SECONDS, "allowed_updates": ["message"]}
        if offset is not None:
            params["offset"] = offset
        try:
            updates = call("getUpdates", params, timeout=POLL_SECONDS + 15)
            failures = 0
        except RuntimeError as error:
            failures += 1
            if failures in (1, 10):
                log.warning("Phone messages: can't reach Telegram (%s)", error)
            time.sleep(min(60, 5 * failures))
            continue
        for update in updates or []:
            offset = update["update_id"] + 1
            try:
                handle_update(update, strangers)
            except Exception:
                log.exception("Phone messages: problem with one message")


def handle_update(update, strangers=None, now=None):
    """One incoming message: an answer to a question, a new request, or ignored.
    Returns what happened ("answer", "request", "ignored", "stale", "stranger")."""
    message = update.get("message") or {}
    chat = str((message.get("chat") or {}).get("id", ""))
    if not chat:
        return "ignored"
    if chat != chat_id():
        if strangers is not None and chat not in strangers:
            strangers.add(chat)
            log.warning("Phone messages: ignored a message from an unknown chat")
        return "stranger"
    if (now or time.time()) - message.get("date", 0) > STALE_SECONDS:
        return "stale"
    text = (message.get("text") or "").strip()
    if not text:
        send("I can only read text messages for now, sir.")
        return "ignored"
    if _waiting.is_set():
        _answers.put(text)
        return "answer"
    if text.lower() in ("/start", "/help"):
        send("JARVIS here. Message me anything you'd ask me at the PC.")
        return "ignored"
    if _events is not None:
        _events.put(("phone", text))
    return "request"
