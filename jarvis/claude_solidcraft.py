"""
JARVIS -> Claude -> SolidCraft.

JARVIS hands a design request to Claude (through Claude Code, on your Claude
subscription). Claude drives the RUNNING SolidCraft app through SolidCraft's own
MCP server, so you watch the model appear in your SolidCraft window, built with
real CAD features (boxes, sketches, fillets, holes, shells, patterns...) and
checked with measurements.

Claude gets ONLY the SolidCraft tools: no access to your files, commands or
anything else on the PC.

Needs: SolidCraft open with its control port on (127.0.0.1:27878). If SolidCraft
isn't running, JARVIS starts it with the port on.
"""

import json
import os
import socket
import subprocess
import tempfile
import time

from . import cloud

CLI = r"C:\Program Files\SolidCraft\solidcraft-cli.exe"
APP = r"C:\Program Files\SolidCraft\solidcraft.exe"
CONTROL_PORT = 27878
TIME_LIMIT = 900          # seconds Claude may spend on one design request

SYSTEM = """You are the CAD engineer working for JARVIS, the user's personal AI
assistant. JARVIS has passed you the user's request (it may come from speech, so
read it sensibly). Build it in SolidCraft with the solidcraft tools, following
the SolidCraft server's instructions: read the modelling skill reference first for
anything beyond one primitive, plan the numbers, build in a few batches, name the
features, and verify with measure.

- Unless the request clearly says to change the design that's already open
  ("this", "the open design", "add to it", "edit it"), start a NEW design in its
  own tab first (file.new with new_tab true), so the user's open work is never
  touched.
- Sizes are millimetres unless the user says otherwise. If a size isn't given,
  choose a sensible one.
- Don't save to disk, export, or delete anything unless asked.
- Finish with a reply of one or two short spoken sentences for JARVIS to say:
  what you built and its key sizes. No markdown, no lists."""


def _port_open():
    try:
        with socket.create_connection(("127.0.0.1", CONTROL_PORT), timeout=1):
            return True
    except OSError:
        return False


def _app_running():
    import psutil
    return any((p.info["name"] or "").lower() == "solidcraft.exe"
               for p in psutil.process_iter(["name"]))


def _ensure_solidcraft():
    """Make sure SolidCraft is running and accepting control. Returns an error or None."""
    if _port_open():
        return None
    if _app_running():
        return ("SolidCraft is open but not accepting connections. Close it and ask again "
                "(JARVIS will reopen it ready), or turn on its control port in Preferences.")
    subprocess.Popen([APP, "--control", str(CONTROL_PORT)])
    for _ in range(60):
        time.sleep(1)
        if _port_open():
            time.sleep(2)
            return None
    return "SolidCraft didn't start in time."


def ask_claude_solidcraft(request):
    """Have Claude build or edit something in the running SolidCraft."""
    if cloud.PRIVATE_MODE:
        return ("Error: private mode is on, so Claude can't be used. Use solidcraft_make for "
                "simple shapes instead, or turn private mode off.")
    claude = cloud.find_claude_code()
    if not claude:
        return "Error: Claude Code isn't installed, so I can't reach Claude."
    problem = _ensure_solidcraft()
    if problem:
        return f"Error: {problem}"

    config = os.path.join(tempfile.gettempdir(), "jarvis_solidcraft_mcp.json")
    with open(config, "w", encoding="utf-8") as f:
        json.dump({"mcpServers": {"solidcraft": {"type": "stdio", "command": CLI,
                                                 "args": ["mcp"]}}}, f)
    command = [
        claude, "-p",
        "--output-format", "stream-json", "--verbose",
        "--mcp-config", config, "--strict-mcp-config",   # ONLY the SolidCraft server
        "--tools", "",                                   # no files, no commands
        "--allowedTools", "mcp__solidcraft__*",          # SolidCraft tools run without prompts
        "--no-session-persistence",
        "--effort", "medium",
        "--system-prompt", SYSTEM,
    ]
    if cloud.CODE_MODEL:
        command += ["--model", cloud.CODE_MODEL]
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}

    from . import tools
    tools.NOTIFY("[warm] Right away, sir. I'm having that built in SolidCraft now.")
    print("   [Claude is working in SolidCraft...]")
    started = time.time()
    try:
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", env=env,
            cwd=tempfile.gettempdir(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as error:
        return f"Error: couldn't start Claude Code: {error}"

    final, steps = None, 0
    try:
        process.stdin.write(request)
        process.stdin.close()
        for line in process.stdout:
            if time.time() - started > TIME_LIMIT:
                return "Error: Claude ran out of time on that design."
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") == "assistant":
                for block in event.get("message", {}).get("content", []):
                    if block.get("type") == "tool_use":
                        steps += 1
                        tool = block.get("name", "").replace("mcp__solidcraft__", "")
                        detail = block.get("input") or {}
                        what = (detail.get("id") or detail.get("skill") or detail.get("query")
                                or (f"{len(detail['steps'])} steps" if detail.get("steps") else ""))
                        print(f"   [Claude -> SolidCraft] {tool} {what}".rstrip())
            elif event.get("type") == "rate_limit_event" and \
                    event.get("rate_limit_info", {}).get("status") == "rejected":
                return "Error: your Claude plan's usage limit has been reached for now."
            elif event.get("type") == "result":
                if event.get("is_error"):
                    return f"Error: Claude reported a problem: {str(event.get('result'))[:200]}"
                final = str(event.get("result", "")).strip()
        process.wait()
    finally:
        if process.poll() is None:
            process.kill()

    if not final:
        err = process.stderr.read().strip()[:200] if process.stderr else ""
        return f"Error: Claude didn't finish. {err}".strip()
    minutes = (time.time() - started) / 60
    return f"Claude built it in SolidCraft ({steps} tool calls, {minutes:.1f} min): {final}"


TOOL = {
    "type": "function",
    "function": {
        "name": "ask_claude_solidcraft",
        "description": (
            "Have Claude design or edit a 3D part in SolidCraft (the CAD app). Claude drives the "
            "open SolidCraft directly with real CAD features and checks the measurements, and "
            "the user watches it appear. Use this for ANY SolidCraft modelling request: a cube, "
            "a phone stand, a box with a lid, rounded edges, holes, threads, 'make it taller'. "
            "Pass the user's request in full, with every size and detail they gave. Takes from "
            "under a minute to a few minutes."),
        "parameters": {
            "type": "object",
            "required": ["request"],
            "properties": {
                "request": {"type": "string",
                            "description": "The full design request in the user's words"},
            },
        },
    },
}
