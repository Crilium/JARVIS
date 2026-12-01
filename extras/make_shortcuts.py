"""
Put a JARVIS icon on the Desktop and in the Start menu. Double-click it to start
him in his own window, with no terminal.

    .venv\\Scripts\\python extras\\make_shortcuts.py

Run it again any time (for example after moving the JARVIS folder): it replaces
the old shortcuts.
"""

import math
import os
import subprocess

from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON = os.path.join(HERE, "app", "jarvis.ico")
PYTHONW = os.path.join(HERE, ".venv", "Scripts", "pythonw.exe")


def draw_icon():
    """A glowing blue core with a ring of stars, like his face in the app."""
    size = 512
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    c = size / 2
    draw.ellipse((8, 8, size - 8, size - 8), fill=(5, 5, 8, 255))
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    g.ellipse((c - 120, c - 120, c + 120, c + 120), fill=(76, 168, 232, 150))
    glow = glow.filter(ImageFilter.GaussianBlur(40))
    image.alpha_composite(glow)
    draw = ImageDraw.Draw(image)
    draw.ellipse((c - 150, c - 150, c + 150, c + 150), outline=(124, 196, 245, 255), width=14)
    for i in range(10):                       # stars on the ring
        a = i * math.tau / 10 + 0.3
        x, y, r = c + 150 * math.cos(a), c + 150 * math.sin(a), 16 if i % 3 == 0 else 10
        draw.ellipse((x - r, y - r, x + r, y + r), fill=(217, 236, 250, 255))
    draw.ellipse((c - 52, c - 52, c + 52, c + 52), fill=(217, 236, 250, 255))
    image.save(ICON, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def make_shortcut(folder):
    path = os.path.join(folder, "JARVIS.lnk")
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:J_LINK);"
        "$s.TargetPath = $env:J_PYTHONW; $s.Arguments = '\"' + $env:J_APP + '\"';"
        "$s.WorkingDirectory = $env:J_HERE; $s.IconLocation = $env:J_ICON;"
        "$s.Description = 'Start JARVIS'; $s.Save()")
    env = {**os.environ, "J_LINK": path, "J_PYTHONW": PYTHONW, "J_HERE": HERE,
           "J_APP": os.path.join(HERE, "app.py"), "J_ICON": ICON}
    subprocess.run(["powershell", "-NoProfile", "-Command", script], env=env, check=True)
    return path


def special_folder(name):
    return subprocess.run(
        ["powershell", "-NoProfile", "-Command", f"[Environment]::GetFolderPath('{name}')"],
        capture_output=True, text=True, check=True).stdout.strip()


if __name__ == "__main__":
    if not os.path.exists(PYTHONW):
        raise SystemExit(f"JARVIS's Python isn't set up yet ({PYTHONW} is missing).")
    draw_icon()
    for name in ("Desktop", "Programs"):
        print("Made", make_shortcut(special_folder(name)))
