"""
JARVIS app operator: do a task in ANY application, step by step, the way a person
would: look at the window, do one thing, look again.

Each step, the "operator" (Claude, or the local model in private mode) gets:
  - a picture of the app window (taken even if it's behind other windows),
  - the app's named buttons/menus/boxes, numbered,
  - the task and what has been done so far,
and replies with ONE action as JSON. JARVIS performs it and the loop repeats
until the operator says the task is done or that it's stuck.

Actions work in the background where possible (your pointer stays put). When an
app ignores background input, the operator can ask for the real mouse/keyboard,
and JARVIS asks you first (the real_mouse setting), then puts everything back.
"""

import base64
import io
import json
import re
import time

from . import desktop

def _say(text):
    """Print progress without crashing on characters the Windows console can't show."""
    try:
        print(text)
    except UnicodeEncodeError:
        print(str(text).encode("ascii", "replace").decode("ascii"))


MAX_STEPS = 25          # give up after this many actions
PICTURE_WIDTH = 1366    # screenshots are shrunk to this width for the operator

ACTIONS_HELP = """Reply with ONLY one JSON object, one action:
{"action": "click_control", "index": N}            press numbered control N (best when available)
{"action": "click", "x": X, "y": Y}                click a point in the picture
{"action": "double_click", "x": X, "y": Y}
{"action": "right_click", "x": X, "y": Y}
{"action": "drag", "x": X, "y": Y, "to_x": X2, "to_y": Y2}   press, move, release (drawing, dragging, orbiting)
{"action": "type", "text": "..."}                   type into whatever has focus (click the box first)
{"action": "set_text", "index": N, "text": "..."}  replace the text of numbered box N directly
{"action": "key", "keys": "enter"}                  a key or shortcut: enter, esc, tab, delete, ctrl+s, ctrl+z...
{"action": "scroll", "direction": "down", "x": X, "y": Y}
{"action": "wait", "seconds": 2}                    let the app catch up
{"action": "done", "summary": "what was achieved"}
{"action": "stuck", "reason": "why it can't be done"}
Optional on any action: "real_mouse": true to use the user's REAL mouse/keyboard for it,
when the background version visibly had no effect (the user is asked first).
Optional on any action: "risky": true if it sends, posts, buys, pays, deletes or
publishes anything (the user is asked first).
Coordinates are pixels in the picture you were given (top-left is 0,0)."""

SYSTEM = f"""You operate a Windows application for the user, one action at a time.
You see a screenshot of the app window, its numbered controls, the task, and the
actions taken so far with their results. Choose the single best next action.
- Look at the picture carefully; check whether the previous action worked before
  moving on. If something had no effect, try another way (a different control, a
  click instead of click_control, a menu, a shortcut, or real_mouse).
- Prefer click_control / set_text when the control is listed; otherwise click by
  coordinates. Typing goes to the focused box, so click the box first.
- Be efficient. Don't wander, and don't change anything the task didn't ask for.
- Never send, post, buy, pay, delete or publish anything the task didn't clearly
  ask for; mark such actions "risky": true.
- When the task is complete, reply done with a one-sentence summary. If it can't
  be done, reply stuck with the reason.
{ACTIONS_HELP}"""


def _picture(win):
    image, rect = desktop._capture(win.NativeWindowHandle)
    scale = min(1.0, PICTURE_WIDTH / image.width)
    small = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))))
    buffer = io.BytesIO()
    small.convert("RGB").save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode(), rect, scale, small.size


def _numbered_controls(win, limit=90):
    controls = desktop._controls(win, limit=limit)
    lines = [f"[{i}] {c.ControlTypeName.removesuffix('Control').lower()} \"{c.Name.strip()[:50]}\""
             for i, c in enumerate(controls)]
    return controls, lines


def _ask_operator(picture, prompt):
    from . import cloud
    from . import tools

    if cloud.available():
        return cloud.look([picture], prompt, SYSTEM, media_type="image/png")
    return tools._look_local([picture], SYSTEM + "\n\n" + prompt)


def _parse(answer):
    match = re.search(r"\{.*\}", answer, re.S)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except ValueError:
        return None


def _perform(step, win, controls, rect, scale):
    """Carry out one action. Returns a short result for the history."""
    kind = str(step.get("action", "")).lower()
    left, top = rect[0], rect[1]
    hwnd = win.NativeWindowHandle

    def screen(xk="x", yk="y"):
        return left + float(step[xk]) / scale, top + float(step[yk]) / scale

    wants_real = bool(step.get("real_mouse"))
    needs_real = kind in ("key",) and "+" in str(step.get("keys", ""))
    real = False
    if wants_real or needs_real:
        if not desktop._may_borrow("This app needs the real mouse or keyboard for this step."):
            return "not allowed: the real mouse/keyboard isn't available (user said no or setting is off)"
        desktop._bring_to_front(win)
        real = True
    elif desktop.real_active():
        desktop._bring_to_front(win)
        real = True

    if kind == "click_control":
        index = int(step["index"])
        if not 0 <= index < len(controls):
            return f"no control number {index}"
        control = controls[index]
        if real:
            r = control.BoundingRectangle
            desktop._real_click(r.xcenter(), r.ycenter())
        elif not desktop._press_in_background(control):
            r = control.BoundingRectangle
            desktop._post_click(hwnd, r.xcenter(), r.ycenter())
        return f"pressed '{control.Name.strip()[:40]}'"

    if kind in ("click", "double_click", "right_click"):
        x, y = screen()
        button = {"click": "left", "double_click": "double", "right_click": "right"}[kind]
        if real:
            desktop._real_click(x, y, button)
        else:
            desktop._post_click(hwnd, x, y, button)
        return f"{kind} at ({step['x']}, {step['y']})" + (" with the real mouse" if real else "")

    if kind == "drag":
        x1, y1 = screen()
        x2, y2 = screen("to_x", "to_y")
        if real:
            desktop._real_drag(x1, y1, x2, y2)
        else:
            desktop._post_drag(hwnd, x1, y1, x2, y2)
        return f"dragged ({step['x']},{step['y']}) to ({step['to_x']},{step['to_y']})" + \
            (" with the real mouse" if real else "")

    if kind == "type":
        text = str(step.get("text", ""))
        if real:
            desktop._real_type(text)
        else:
            desktop._bg_type(hwnd, text)
        return f"typed '{text[:40]}'"

    if kind == "set_text":
        index = int(step["index"])
        if not 0 <= index < len(controls):
            return f"no control number {index}"
        try:
            controls[index].GetValuePattern().SetValue(str(step.get("text", "")))
            return f"set text of '{controls[index].Name.strip()[:30]}'"
        except Exception as error:
            return f"couldn't set that text ({error}); try clicking the box and typing"

    if kind == "key":
        keys = str(step.get("keys", "enter"))
        if real:
            desktop._real_keys([p for p in re.split(r"\s*\+\s*", keys) if p])
        else:
            desktop._bg_key(hwnd, keys)
        return f"pressed {keys}"

    if kind == "scroll":
        x, y = screen() if "x" in step else (None, None)
        if real and x is not None:
            desktop.user32.SetCursorPos(int(x), int(y))
            notches = -3 if str(step.get("direction", "down")).lower() == "down" else 3
            desktop.user32.mouse_event(0x0800, 0, 0, notches * 120, 0)
            return "scrolled"
        return desktop.scroll(str(step.get("direction", "down")))

    if kind == "wait":
        time.sleep(min(10.0, float(step.get("seconds", 1))))
        return "waited"

    return f"unknown action '{kind}'"


def operate_app(task, window=None):
    """Do a task in an app, step by step, looking after every action."""
    try:
        win = desktop._window(window)
    except LookupError as error:
        return f"Error: {error}. Open the app first with open_app."
    title = (win.Name or "the app")[:50]
    history = []
    risky_check = desktop.RISKY_WORDS

    for number in range(1, MAX_STEPS + 1):
        picture, rect, scale, size = _picture(win)
        controls, lines = _numbered_controls(win)
        prompt = (f"TASK: {task}\nAPP WINDOW: {win.Name}\nPICTURE SIZE: {size[0]}x{size[1]}\n"
                  f"STEP {number} of at most {MAX_STEPS}.\n\n"
                  f"ACTIONS SO FAR:\n" + ("\n".join(history) or "(none yet)") +
                  "\n\nNAMED CONTROLS:\n" + ("\n".join(lines) or "(this app lists none; use coordinates)"))
        try:
            step = _parse(_ask_operator(picture, prompt))
        except Exception as error:
            return f"Error: the operator couldn't look at the app: {error}"
        if not step:
            history.append(f"{number}. (unreadable reply, asked again)")
            continue

        kind = str(step.get("action", "")).lower()
        if kind == "done":
            _say(f"   [operator] done: {step.get('summary', '')}")
            return f"Done in {title} ({number - 1} actions): {step.get('summary', 'task complete')}"
        if kind == "stuck":
            _say(f"   [operator] stuck: {step.get('reason', '')}")
            return f"Error: couldn't finish in {title}: {step.get('reason', 'unknown reason')}"

        label = ""
        if kind == "click_control" and str(step.get("index", "")).isdigit() and \
                int(step["index"]) < len(controls):
            label = controls[int(step["index"])].Name
        is_risky = step.get("risky") or risky_check.search(label or "") or (
            kind == "key" and str(step.get("keys", "")).lower() == "enter"
            and desktop.CHAT_APPS.search(win.Name or ""))
        if is_risky and not desktop.CONFIRM(
                f"In {title}, I'm about to {kind.replace('_', ' ')} "
                f"{label or step.get('text') or step.get('keys') or ''}. Shall I, sir?".replace("  ", " ")):
            return f"Stopped: the user said no to a risky step in {title}. Nothing more was done."

        result = _perform(step, win, controls, rect, scale)
        _say(f"   [operator] step {number}: {json.dumps(step)[:120]} -> {result}")
        history.append(f"{number}. {json.dumps(step)} -> {result}")
        time.sleep(0.6)   # let the app redraw before the next look

    return f"Error: stopped after {MAX_STEPS} actions in {title} without finishing."


TOOL = {
    "type": "function",
    "function": {
        "name": "operate_app",
        "description": (
            "Do a task inside ANY open application, step by step, like a person using it: an "
            "operator looks at the window, clicks, drags, types and checks the result after "
            "each action. Use for anything multi-step in an app: making/drawing something "
            "in a design or drawing app, changing an app's settings, filling in a form, "
            "using a game's menus, editing in an editor. Open the app first (open_app). Give "
            "the full task in plain words, including any sizes, names or values."),
        "parameters": {
            "type": "object",
            "required": ["task", "window"],
            "properties": {
                "task": {"type": "string", "description": "The full task, e.g. 'draw a red circle "
                                                          "in the middle of the canvas'"},
                "window": {"type": "string", "description": "The app window, by part of its title"},
            },
        },
    },
}
