"""
JARVIS's connection to Claude, for things outside the agent brain:
- finding Claude Code (agent.py uses it),
- "cloud eyes": Claude reading screenshots for hard screen questions,
- private mode (nothing goes to Claude at all).

Two ways to reach Claude:

  CLAUDE CODE  Uses your Claude subscription (no extra cost, counts toward your
               plan's usage limits). Needs Claude Code installed and signed in.

  API          Pay-per-use. Needs an API key:
                 1. Create a key at https://console.anthropic.com and SET A
                    MONTHLY SPEND LIMIT there.
                 2. In a terminal:  setx ANTHROPIC_API_KEY "your-key-here"
                 3. Close and reopen VS Code.
               Never paste the key into this file or share it.
"""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

# ==========================================
# CLOUD SETTINGS
# ==========================================

# "auto" = API if a key is set, otherwise Claude Code (subscription)
# "api"  = API only            "code" = Claude Code / subscription only
CLOUD_BACKEND = "code"

CLOUD_MODEL = "claude-opus-5-5"     # model for the API
CODE_MODEL = None                   # model for Claude Code; None = your plan's default

class CloudError(Exception):
    """A friendly, speakable error message."""


_client = None


def api_available():
    """True if the SDK is installed and an API key is configured."""
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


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


def backend():
    """Which backend will be used: 'api', 'code', or None."""
    if CLOUD_BACKEND in ("auto", "api") and api_available():
        return "api"
    if CLOUD_BACKEND in ("auto", "code") and find_claude_code():
        return "code"
    return None


# Privacy mode: when True nothing is sent to Claude at all (thinking or screen).
PRIVATE_MODE = False


def available():
    return not PRIVATE_MODE and backend() is not None


# ==========================================
# VISION ("cloud eyes" for hard screen questions)
# ==========================================

def look(images_b64, prompt, system, media_type="image/jpeg"):
    """Have Claude look at screenshots. Returns its description. Raises CloudError."""
    content = [{"type": "image", "source": {"type": "base64", "media_type": media_type,
                                            "data": data}} for data in images_b64]
    content.append({"type": "text", "text": prompt})
    which = backend()
    if which == "code":
        return _look_code(content, system)
    if which == "api":
        return _look_api(content, system)
    raise CloudError("My cloud connection isn't configured.")


def _look_code(content, system):
    message = {"type": "user", "message": {"role": "user", "content": content}}
    command = [
        find_claude_code(), "-p", "--input-format", "stream-json",
        "--output-format", "stream-json", "--verbose",
        "--tools", "", "--strict-mcp-config", "--no-session-persistence",
        "--effort", "low", "--system-prompt", system,
    ]
    if CODE_MODEL:
        command += ["--model", CODE_MODEL]
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    try:
        done = subprocess.run(
            command, input=json.dumps(message) + "\n", capture_output=True, text=True,
            encoding="utf-8", errors="replace", env=env, cwd=tempfile.gettempdir(),
            timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CloudError(f"Claude Code couldn't look at the screen: {error}")
    for line in done.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "rate_limit_event" and \
                event.get("rate_limit_info", {}).get("status") == "rejected":
            raise CloudError("I've reached your Claude plan's usage limit for now.")
        if event.get("type") == "result":
            if event.get("is_error"):
                raise CloudError(f"Claude Code reported a problem: {str(event.get('result'))[:120]}")
            return str(event.get("result", "")).strip()
    raise CloudError("Claude Code didn't answer.")


def _look_api(content, system):
    import anthropic
    try:
        reply = _get_client().messages.create(
            model=CLOUD_MODEL, max_tokens=2000, system=system,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": content}])
    except anthropic.APIError as error:
        raise CloudError(f"The cloud couldn't look at the screen: {error}")
    return "".join(b.text for b in reply.content if b.type == "text").strip()


# ==========================================
# API (pay-per-use)
# ==========================================

def _get_client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic()
    return _client
