"""
JARVIS + SolidCraft: build 3D models with SolidCraft's own scripting engine
instead of clicking around the app.

JARVIS describes the shapes, solidcraft-cli builds them into a design file
(saved in Documents\\JARVIS Designs), and the file opens in SolidCraft.

Shapes sit on the ground (Z = 0), centred on the x/y position you give, so
combining them is intuitive: a cylinder at the same spot as a cube goes
straight through its middle.
"""

import datetime
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

CLI = r"C:\Program Files\SolidCraft\solidcraft-cli.exe"
DESIGNS_FOLDER = Path.home() / "Documents" / "JARVIS Designs"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _num(value, default=None):
    if value in (None, ""):
        return default
    return float(value)


def _command(spec, first):
    """One shape description -> one SolidCraft command."""
    shape = str(spec.get("shape", "box")).lower().strip()
    x, y, z = _num(spec.get("x"), 0), _num(spec.get("y"), 0), _num(spec.get("z"), 0)
    operation = "new" if first else str(spec.get("operation") or "join").lower()
    if operation in ("add", "union", "combine"):
        operation = "join"
    if operation in ("subtract", "remove", "hole", "difference"):
        operation = "cut"
    radius = _num(spec.get("radius"))
    if radius is None and spec.get("diameter") not in (None, ""):
        radius = _num(spec.get("diameter")) / 2

    if shape in ("box", "cube", "cuboid", "block", "rectangle"):
        size = _num(spec.get("size"), 20)
        length = _num(spec.get("length"), size)
        width = _num(spec.get("width"), size if shape == "cube" else length)
        height = _num(spec.get("height"), size if shape == "cube" else width)
        return "solid.box", {"length": length, "width": width, "height": height,
                             "center": [x, y, z + height / 2], "operation": operation}
    if shape in ("cylinder", "rod", "disc", "disk"):
        r = radius if radius is not None else _num(spec.get("size"), 20) / 2
        height = _num(spec.get("height"), _num(spec.get("length"), 2 * r))
        return "solid.cylinder", {"radius": r, "height": height, "base": [x, y, z],
                                  "axis": "Z", "operation": operation}
    if shape in ("sphere", "ball"):
        r = radius if radius is not None else _num(spec.get("size"), 20) / 2
        return "solid.sphere", {"radius": r, "center": [x, y, z + r], "operation": operation}
    if shape in ("cone", "pyramid"):
        r = radius if radius is not None else _num(spec.get("size"), 20) / 2
        height = _num(spec.get("height"), 2 * r)
        return "solid.cone", {"radius": r, "top_radius": _num(spec.get("top_radius"), 0),
                              "height": height, "base": [x, y, z], "axis": "Z",
                              "operation": operation}
    if shape in ("torus", "ring", "donut", "doughnut"):
        major = _num(spec.get("major"), _num(spec.get("size"), 30) / 2)
        minor = _num(spec.get("minor"), major / 4)
        return "solid.torus", {"major": major, "minor": minor, "center": [x, y, z + minor],
                               "operation": operation}
    raise ValueError(f"unknown shape '{shape}' (box, cube, cylinder, sphere, cone, torus)")


def solidcraft_make(shapes, name=None, open_it=True):
    """Build shapes into a new SolidCraft design, save it, and open it."""
    if not os.path.exists(CLI):
        return "Error: SolidCraft's command-line tool isn't installed."
    if isinstance(shapes, str):
        try:
            shapes = json.loads(shapes)
        except ValueError:
            shapes = [{"shape": shapes}]
    if isinstance(shapes, dict):
        shapes = [shapes]
    if not shapes:
        return "Error: no shapes given."
    try:
        script = [{"command": c, "params": p}
                  for c, p in (_command(s, i == 0) for i, s in enumerate(shapes))]
    except (ValueError, TypeError) as error:
        return f"Error: {error}."

    DESIGNS_FOLDER.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w\- ]", "", name or shapes[0].get("shape", "design")).strip() or "design"
    path = DESIGNS_FOLDER / f"{stem} {datetime.datetime.now():%Y-%m-%d %H-%M-%S}.sc"
    script_file = Path(tempfile.gettempdir()) / "jarvis_solidcraft_script.json"
    script_file.write_text(json.dumps(script), encoding="utf-8")

    done = subprocess.run([CLI, "run", str(script_file), "--save", str(path), "--quiet"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=180, creationflags=_NO_WINDOW)
    if done.returncode != 0 or not path.exists():
        problem = (done.stderr or done.stdout).strip().splitlines()
        return f"Error: SolidCraft couldn't build it: {' '.join(problem[-3:])[:300]}"

    summary = ", ".join(f"{c.split('.')[-1]} ({p['operation']})" for c, p in
                        ((s["command"], s["params"]) for s in script))
    if open_it:
        os.startfile(path)
        return f"Built {summary} in SolidCraft and opened it. Saved as {path}."
    return f"Built {summary}. Saved as {path}."


TOOL = {
    "type": "function",
    "function": {
        "name": "solidcraft_make",
        "description": (
            "Make a 3D model in SolidCraft (CAD app) from basic shapes, and open it. ALWAYS "
            "use this for modelling requests in SolidCraft ('make a cube', 'a 50mm cylinder', "
            "'a box with a hole through it') instead of clicking in the app. Sizes are in mm. "
            "Shapes sit on the ground centred at x,y. The first shape starts the design; "
            "each later shape is joined to it, or cut out of it with operation 'cut' (holes)."),
        "parameters": {
            "type": "object",
            "required": ["shapes"],
            "properties": {
                "shapes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "shape": {"type": "string",
                                      "enum": ["cube", "box", "cylinder", "sphere", "cone", "torus"]},
                            "size": {"type": "number", "description": "Cube side / overall size, mm"},
                            "length": {"type": "number", "description": "Box size along X"},
                            "width": {"type": "number", "description": "Box size along Y"},
                            "height": {"type": "number"},
                            "radius": {"type": "number"},
                            "diameter": {"type": "number"},
                            "top_radius": {"type": "number", "description": "Cone top (0 = point)"},
                            "major": {"type": "number", "description": "Torus ring radius"},
                            "minor": {"type": "number", "description": "Torus tube radius"},
                            "x": {"type": "number"}, "y": {"type": "number"},
                            "z": {"type": "number", "description": "Raise it off the ground"},
                            "operation": {"type": "string", "enum": ["join", "cut"],
                                          "description": "For shapes after the first"},
                        },
                        "required": ["shape"],
                    },
                },
                "name": {"type": "string", "description": "A short name for the design"},
            },
        },
    },
}
