"""
How JARVIS connects to Claude. Used by the agent brain (agent.py), "cloud eyes"
(Claude reading screenshots) and SolidCraft designs.

CONNECTION (setting claude_connection, chosen on first run):

  "api_key"       The user's own Claude API key, pay-per-use on their Anthropic
                  account (https://console.anthropic.com - set a monthly spend
                  limit there). The key is stored in Windows Credential Manager,
                  never in a file. Set or change it with:  python extras/set_api_key.py

  "subscription"  The user's Claude subscription, through Claude Code installed and
                  signed in on this PC. For personal use: Anthropic doesn't allow apps
                  to offer Claude.ai login to their users unless Anthropic approves it,
                  so ask them before releasing JARVIS with this option.

  "none"          Claude is never used; Gemma (on this PC) does all the thinking.

Either Claude option runs Claude Code, so it must be installed. Private mode
(PRIVATE_MODE) also stops everything going to Claude, temporarily.
"""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

CONNECTION = "subscription"
CODE_MODEL = None              # None = the default Claude model
PRIVATE_MODE = False           # when True, nothing at all is sent to Claude

KEYRING_SERVICE = "JARVIS"
KEYRING_USER = "anthropic-api-key"


class CloudError(Exception):
    """A friendly, speakable error message."""


# ==========================================
# THE USER'S API KEY (Windows Credential Manager)
# ==========================================

def get_api_key():
    try:
        import keyring
        key = keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
    except Exception:
        key = None
    return key or os.environ.get("ANTHROPIC_API_KEY")


def save_api_key(key):
    import keyring
    keyring.set_password(KEYRING_SERVICE, KEYRING_USER, key.strip())


def forget_api_key():
    import keyring
    try:
        keyring.delete_password(KEYRING_SERVICE, KEYRING_USER)
    except keyring.errors.PasswordDeleteError:
        pass


# ==========================================
# CONNECTING
# ==========================================

def find_claude_code():
    """Path to the Claude Code program, or None if it isn't installed."""
    found = shutil.which("claude")
    if found:
        return found
    candidates = [Path.home() / ".local" / "bin" / "claude.exe"]
    candidates += sorted((Path.home() / ".vscode" / "extensions").glob(
        "anthropic.claude-code-*/resources/native-binary/claude.exe"), reverse=True)
    for path in candidates:
        if path.exists():
            return str(path)
    return None


def available():
    """True if Claude can be used right now."""
    if PRIVATE_MODE or CONNECTION == "none" or not find_claude_code():
        return False
    return CONNECTION != "api_key" or bool(get_api_key())


def why_unavailable():
    """A short reason Claude can't be used, for the startup screen."""
    if PRIVATE_MODE:
        return "private mode is on"
    if CONNECTION == "none":
        return "set to Gemma only"
    if not find_claude_code():
        return "Claude Code isn't installed"
    if CONNECTION == "api_key" and not get_api_key():
        return "no API key yet (run: python extras/set_api_key.py)"
    return ""


def describe():
    return {"api_key": "your API key", "subscription": "your Claude subscription"}.get(
        CONNECTION, "nothing")


def claude_env():
    """Environment for running Claude Code: the user's API key in api_key mode;
    otherwise no key at all, so Claude Code uses the signed-in subscription."""
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    if CONNECTION == "api_key":
        key = get_api_key()
        if key:
            env["ANTHROPIC_API_KEY"] = key
        # Claude Code prefers a saved Claude.ai login over a key. Give it a config
        # folder of its own with no login, so the key is the ONLY way in and usage
        # is billed where the user expects.
        from .profile import data_file
        env["CLAUDE_CONFIG_DIR"] = data_file("claude-api-mode")
    return env


def login_problem(detail):
    """A speakable message for a sign-in / key failure, or None."""
    text = str(detail).lower()
    if CONNECTION == "api_key" and any(w in text for w in ("api key", "x-api-key", "401",
                                                           "authentication", "invalid")):
        return ("Claude rejected the API key. Check it, or save a new one with the "
                "set_api_key script in the extras folder.")
    if "credit" in text or "billing" in text:
        return "The Claude account is out of credit."
    if any(w in text for w in ("login", "log in", "not logged", "auth")):
        return "Claude Code isn't signed in. Open it once and log in."
    return None


# ==========================================
# VISION ("cloud eyes" for hard screen questions)
# ==========================================

def look(images_b64, prompt, system, media_type="image/jpeg"):
    """Have Claude look at screenshots. Returns its description. Raises CloudError."""
    if not available():
        raise CloudError(f"Claude isn't available: {why_unavailable()}.")
    content = [{"type": "image", "source": {"type": "base64", "media_type": media_type,
                                            "data": data}} for data in images_b64]
    content.append({"type": "text", "text": prompt})
    message = {"type": "user", "message": {"role": "user", "content": content}}
    command = [
        find_claude_code(), "-p", "--input-format", "stream-json",
        "--output-format", "stream-json", "--verbose",
        "--tools", "", "--strict-mcp-config", "--setting-sources", "",
        "--no-session-persistence", "--effort", "low", "--system-prompt", system,
    ]
    if CODE_MODEL:
        command += ["--model", CODE_MODEL]
    try:
        done = subprocess.run(
            command, input=json.dumps(message) + "\n", capture_output=True, text=True,
            encoding="utf-8", errors="replace", env=claude_env(),
            cwd=tempfile.gettempdir(), timeout=120,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CloudError(f"Claude couldn't look at the screen: {error}")
    for line in done.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "rate_limit_event" and \
                event.get("rate_limit_info", {}).get("status") == "rejected":
            raise CloudError("I've reached the Claude usage limit for now.")
        if event.get("type") == "result":
            if event.get("is_error"):
                result = str(event.get("result"))
                raise CloudError(login_problem(result) or f"Claude reported a problem: "
                                                          f"{result[:120]}")
            return str(event.get("result", "")).strip()
    raise CloudError("Claude didn't answer.")
