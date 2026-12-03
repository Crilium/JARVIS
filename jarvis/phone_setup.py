"""
Helpers for setting up the phone app (used by extras/set_phone_app.py).

They look after the fiddly parts so nobody has to type them by hand: finding
Tailscale, checking it is signed in, publishing the app to your tailnet with
`tailscale serve`, checking that the public-internet option (Funnel) is off,
testing the whole route from this PC, and drawing a QR code of the address.

Each check says what is wrong and how to fix it in plain words, and `all_checks()`
runs them all (`extras/set_phone_app.py --check`).

Nothing here ever turns Funnel on, and nothing here handles the password.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass

import requests

from . import mobile, profile

INSTALL_PAGE = "https://tailscale.com/download/windows"
DNS_PAGE = "https://login.tailscale.com/admin/dns"
HTTPS_HINT = (f"Tailscale says HTTPS isn't switched on for your tailnet yet. Open {DNS_PAGE}, "
              "make sure MagicDNS is on, then click 'Enable HTTPS' under HTTPS Certificates.")
STANDARD_HTTPS_PORT = 443
SPARE_HTTPS_PORT = 8443          # used if something else already owns port 443 on the tailnet name
SETTINGS_FILE = "settings.json"


# ==========================================
# TAILSCALE
# ==========================================

def find_tailscale():
    """Where tailscale.exe is: on the path, or in its usual Windows folders."""
    found = shutil.which("tailscale")
    if found:
        return found
    for folder in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                   r"C:\Program Files", r"C:\Program Files (x86)"):
        if folder:
            path = os.path.join(folder, "Tailscale", "tailscale.exe")
            if os.path.isfile(path):
                return path
    return ""


def run(args, timeout=30):
    """Run one tailscale command. Returns (exit code, what it printed, what it complained
    about). Never raises."""
    exe = find_tailscale()
    if not exe:
        return 127, "", "Tailscale isn't installed on this PC."
    try:
        done = subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout)
        return done.returncode, done.stdout.strip(), done.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", "Tailscale didn't answer in time."
    except OSError as error:
        return 1, "", str(error)


def tailnet():
    """{"state": "Running"/"NeedsLogin"/..., "name": "pc.tailnet.ts.net"} or None if
    Tailscale can't be asked."""
    code, out, _ = run(["status", "--json"], timeout=15)
    try:
        data = json.loads(out)
        return {"state": data.get("BackendState", ""),
                "name": (data.get("Self") or {}).get("DNSName", "").rstrip(".")}
    except ValueError:
        return None


def serve_info(port):
    """What `tailscale serve` is doing now:
    {"published": the app is published, "address": its https address or "",
     "funnel": it is open to the public internet, "taken": what else is served at the
     root of port 443 (a web address), or "" }"""
    info = {"published": False, "address": "", "funnel": False, "taken": ""}
    code, out, _ = run(["serve", "status", "--json"], timeout=15)
    try:
        data = json.loads(out) if out else {}
    except ValueError:
        return info
    for host, web in (data.get("Web") or {}).items():
        for path, handler in (web.get("Handlers") or {}).items():
            target = str(handler.get("Proxy") or handler.get("Path") or handler.get("Text") or "")
            ours = path == "/" and target.rstrip("/").endswith(f":{port}")
            if ours:
                info["published"] = True
                info["address"] = "https://" + (host[:-4] if host.endswith(":443") else host)
                info["funnel"] = bool((data.get("AllowFunnel") or {}).get(host))
            elif path == "/" and host.endswith(":443"):
                info["taken"] = target or "something else"
    return info


def publish(port, https_port=STANDARD_HTTPS_PORT):
    """Publish the app inside the tailnet (never with Funnel). Returns (ok, message)."""
    code, out, err = run(["serve", "--bg", f"--https={https_port}", f"http://127.0.0.1:{port}"],
                         timeout=45)
    text = "\n".join(part for part in (out, err) if part)
    if code == 0:
        return True, text
    lowered = text.lower()
    if "https" in lowered and ("enable" in lowered or "cert" in lowered):
        text += "\n" + HTTPS_HINT
    return False, text or "tailscale serve failed."


def turn_off_funnel(https_port=STANDARD_HTTPS_PORT):
    code, out, err = run(["funnel", f"--https={https_port}", "off"])
    return code == 0


def address_for(name, https_port=STANDARD_HTTPS_PORT):
    suffix = "" if https_port == STANDARD_HTTPS_PORT else f":{https_port}"
    return f"https://{name}{suffix}"


# ==========================================
# THIS PC
# ==========================================

def health(url, timeout=8):
    """True if JARVIS's phone app answers at this address."""
    try:
        reply = requests.get(url.rstrip("/") + "/api/v1/health", timeout=timeout)
        return reply.ok and reply.json().get("service") == "jarvis"
    except (requests.exceptions.RequestException, ValueError):
        return False


def port_in_use(port):
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def choose_port():
    """The port the app should use: the saved one, else 8787, else the next free one if
    something that isn't JARVIS is using it. Saved for next time."""
    wanted = mobile.port()
    for candidate in range(wanted, wanted + 20):
        if not port_in_use(candidate) or health(f"http://127.0.0.1:{candidate}"):
            if candidate != mobile.port():
                mobile.set_port(candidate)
            return candidate
    raise RuntimeError("No free port was found near 8787.")


def setting_on():
    try:
        with open(profile.data_file(SETTINGS_FILE), encoding="utf-8") as f:
            return bool(json.load(f).get("phone_app"))
    except (OSError, ValueError):
        return False


def set_setting(on):
    """Switch the phone_app setting in settings.json (JARVIS reads it when it starts)."""
    path = profile.data_file(SETTINGS_FILE)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data["phone_app"] = bool(on)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


# ==========================================
# THE CHECK-UP
# ==========================================

@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    fix: str = ""


def all_checks():
    """Every link of the chain, each with what to do if it's broken."""
    port = mobile.port()
    checks = [
        Check("Password set", mobile.is_set_up(), fix="Run: extras\\set_phone_app.py"),
        Check("Phone app switched on", setting_on(), fix="Run: extras\\set_phone_app.py"),
    ]
    local = health(f"http://127.0.0.1:{port}")
    checks.append(Check("JARVIS is serving the app on this PC", local, f"port {port}",
                        "Restart JARVIS (the app starts with it)."))
    if not find_tailscale():
        checks.append(Check("Tailscale installed", False, fix=f"Install it from {INSTALL_PAGE}"))
        return checks
    checks.append(Check("Tailscale installed", True, find_tailscale()))
    net = tailnet()
    connected = bool(net) and net["state"] == "Running" and bool(net["name"])
    checks.append(Check("Tailscale signed in and connected", connected,
                        (net or {}).get("name", ""),
                        "Click the Tailscale icon by the clock and sign in / connect."))
    if not connected:
        return checks
    serving = serve_info(port)
    checks.append(Check("App published to your tailnet", serving["published"], serving["address"],
                        f"Run: tailscale serve --bg --https=443 http://127.0.0.1:{port}"
                        + (f"  (note: {serving['taken']} is already served on port 443)"
                           if serving["taken"] else "")))
    if serving["published"]:
        checks.append(Check("Not open to the public internet", not serving["funnel"],
                            fix="Run: tailscale funnel --https=443 off"))
        reachable = health(serving["address"], timeout=12)
        checks.append(Check("Reachable through its Tailscale address", reachable,
                            serving["address"],
                            "If JARVIS is running, check HTTPS Certificates are on at "
                            f"{DNS_PAGE}."))
    return checks


# ==========================================
# A QR CODE OF THE ADDRESS
# ==========================================

def qr_lines(text):
    """The address as a QR code drawn with text blocks (for a dark terminal), or [] if
    the small 'qrcode' package isn't installed."""
    try:
        import qrcode
    except ImportError:
        return []
    code = qrcode.QRCode(border=2)
    code.add_data(text)
    code.make(fit=True)
    grid = code.get_matrix()                       # True = dark square
    try:
        "█▀▄".encode(sys.stdout.encoding or "ascii")
    except (UnicodeEncodeError, LookupError):
        # A console that can't draw blocks: one line per row, two characters per square
        return ["".join("  " if dark else "##" for dark in row) for row in grid]
    blocks = {(True, True): "█", (True, False): "▀", (False, True): "▄", (False, False): " "}
    lines = []
    for row in range(0, len(grid), 2):
        below = grid[row + 1] if row + 1 < len(grid) else [False] * len(grid[row])
        # The light squares are drawn, so the dark ones are the terminal's dark background
        lines.append("".join(blocks[(not top, not bottom)] for top, bottom in zip(grid[row], below)))
    return lines
