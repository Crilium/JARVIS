"""
JARVIS settings you can change by talking to him ("JARVIS, I have something
private, don't use Claude" / "talk a bit faster" / "stop confirming everything").

main.py registers each setting here with a plain-English description. The AI
reads those descriptions, so it can map loose requests to the right setting.
Changes are saved to settings.json and loaded again next time JARVIS starts.
"""

import json
import os

from .profile import data_file

SETTINGS_FILE = data_file("settings.json")

_registry = {}

_TRUE = {"on", "true", "yes", "enable", "enabled", "1", "activate", "start"}
_FALSE = {"off", "false", "no", "disable", "disabled", "0", "deactivate", "stop"}


def register(name, description, kind, get, set, choices=None, low=None, high=None, step=None):
    """kind is 'bool', 'number', 'choice' or 'text'. For numbers, step is how far
    one notch of the settings slider moves (whole numbers, quarters...)."""
    _registry[name] = dict(description=description, kind=kind, get=get, set=set,
                           choices=choices, low=low, high=high, step=step)


def _parse(spec, value):
    text = str(value).strip().lower()
    if spec["kind"] == "bool":
        if isinstance(value, bool):
            return value
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
        raise ValueError("expected on or off")
    if spec["kind"] == "text":
        return " ".join(str(value).split())
    if spec["kind"] == "number":
        number = float(text.rstrip("%x"))
        if spec["low"] is not None and not spec["low"] <= number <= spec["high"]:
            raise ValueError(f"must be between {spec['low']:g} and {spec['high']:g}")
        return number
    if text not in spec["choices"]:
        raise ValueError(f"must be one of: {', '.join(spec['choices'])}")
    return text


def _show(value):
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


# ==========================================
# TOOLS THE AI CAN CALL
# ==========================================

def change_setting(setting, value):
    spec = _registry.get(setting)
    if spec is None:
        return f"Error: there's no setting called {setting}."
    try:
        new = _parse(spec, value)
    except ValueError as error:
        return f"Error: {setting} {error}."
    old = spec["get"]()
    spec["set"](new)
    save()
    from .log import log
    log.info("Setting changed: %s = %s (was %s)", setting,
             "(hidden)" if setting == "user_name" else _show(new), _show(old))
    return f"Setting changed: {setting} is now {_show(new)} (was {_show(old)}). Saved."


def describe_all():
    """Every setting, for a settings screen: name, description, kind, value and
    its allowed choices or range."""
    return [{"name": name, "description": spec["description"], "kind": spec["kind"],
             "value": spec["get"](), "choices": spec["choices"],
             "low": spec["low"], "high": spec["high"], "step": spec["step"]}
            for name, spec in _registry.items()]


def list_settings():
    return "Current settings: " + "; ".join(
        f"{name} = {_show(spec['get']())}" for name, spec in _registry.items()) + "."


def tool_definitions():
    lines = [f"- {name}: {spec['description']}" for name, spec in _registry.items()]
    return [
        {"type": "function", "function": {
            "name": "change_setting",
            "description": "Change one of JARVIS's own settings when the user asks, even "
                           "indirectly (e.g. 'I've got something private, don't use Claude' "
                           "-> private_mode on). Call it once per setting. Settings:\n"
                           + "\n".join(lines),
            "parameters": {"type": "object", "required": ["setting", "value"], "properties": {
                "setting": {"type": "string", "enum": list(_registry)},
                "value": {"type": "string",
                          "description": "'on'/'off' for switches, a number, or a choice"},
            }},
        }},
        {"type": "function", "function": {
            "name": "list_settings",
            "description": "Report JARVIS's current settings.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        }},
    ]


# ==========================================
# SAVE / LOAD
# ==========================================

def save():
    data = {name: spec["get"]() for name, spec in _registry.items()}
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load():
    """Apply saved settings (ignores anything unknown or invalid)."""
    if not os.path.exists(SETTINGS_FILE):
        return
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return
    for name, value in data.items():
        spec = _registry.get(name)
        if spec:
            try:
                spec["set"](_parse(spec, value))
            except ValueError:
                pass
