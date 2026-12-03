"""
Set up (or check, or remove) the JARVIS phone app: chat, push-to-talk, spoken
replies and notes from your Android phone, through Tailscale.

    python extras/set_phone_app.py                 -> guided setup (safe to run again)
    python extras/set_phone_app.py --generate      -> same, but make a strong password for you
    python extras/set_phone_app.py --check         -> test every step and say what to fix
    python extras/set_phone_app.py --status        -> is it on, which phones are signed in
    python extras/set_phone_app.py --sign-out-all  -> sign every phone out (lost phone?)
    python extras/set_phone_app.py --remove        -> forget the password, sign out, switch off
    add --yes to accept every "Y/n" question, --no-qr to skip the QR code

The guided setup: chooses the password (kept only as a salted hash in Windows
Credential Manager), finds or installs Tailscale, publishes the app inside YOUR
tailnet only (never the public internet), tests the whole route and shows the
address as text and as a QR code to scan with your phone.
"""
import getpass
import os
import secrets
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis import mobile, phone_setup as ps  # noqa: E402

YES = "--yes" in sys.argv


def say(text=""):
    print(text)


def ask_yes(question, default=True):
    """A Y/n question (always yes with --yes)."""
    if YES:
        return True
    answer = input(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    return default if not answer else answer.startswith("y")


def step(number, title):
    say(f"\n=== {number}. {title} ===")


def stop(message):
    sys.exit(f"\n{message}\nRun this script again when that's done; it picks up where it left off.")


# ---------- the small commands ----------

def show_status():
    say(f"Password set:       {'yes' if mobile.is_set_up() else 'no'}")
    say(f"Phone app setting:  {'on' if ps.setting_on() else 'off'}")
    say(f"Port:               {mobile.port()}")
    phones = mobile.devices()
    say(f"Signed-in phones:   {len(phones)}")
    for phone in phones:
        say(f"  - {phone['device']} (signed in "
            f"{time.strftime('%Y-%m-%d', time.localtime(phone['created']))})")


def run_check():
    say("Checking every step of the phone app...\n")
    checks = ps.all_checks()
    for check in checks:
        say(f"  [{'ok' if check.ok else 'FIX'}] {check.name}" +
            (f" ({check.detail})" if check.detail and check.ok else ""))
        if not check.ok:
            say(f"        -> {check.fix}")
    broken = [check for check in checks if not check.ok]
    say("\nEverything is working." if not broken else
        f"\n{len(broken)} thing(s) to fix. Fix the first one, then run --check again.")
    return 1 if broken else 0


def remove():
    import keyring
    try:
        keyring.delete_password(mobile.KEYRING_SERVICE, mobile.PASSWORD_KEY)
    except keyring.errors.PasswordDeleteError:
        pass
    mobile.revoke_all()
    ps.set_setting(False)
    say("Phone app removed: password forgotten, phones signed out, setting off.")
    code, _, _ = ps.run(["serve", "status"], timeout=10)
    if code == 0 and ask_yes("Also stop publishing it on Tailscale (tailscale serve reset)?"):
        ps.run(["serve", "reset"])
        say("Done.")


if "--status" in sys.argv:
    show_status()
    sys.exit()
if "--check" in sys.argv:
    sys.exit(run_check())
if "--sign-out-all" in sys.argv:
    mobile.revoke_all()
    sys.exit("Every phone is signed out. They need the password again.")
if "--remove" in sys.argv:
    remove()
    sys.exit()


# ---------- the guided setup ----------

def choose_password():
    if mobile.is_set_up() and "--generate" not in sys.argv and \
            ask_yes("A password is already set. Keep it?"):
        say("Keeping the existing password.")
        return
    if "--generate" in sys.argv:
        password = secrets.token_urlsafe(15)
        say(f"Your password (write it down; it won't be shown again):\n\n    {password}\n")
    else:
        password = getpass.getpass(f"Choose a password for the phone app (at least "
                                   f"{mobile.MIN_PASSWORD} characters; it won't show as you "
                                   "type): ")
        if password != getpass.getpass("Type it again: "):
            sys.exit("The two didn't match. Nothing changed.")
    try:
        mobile.set_password(password)
    except ValueError as error:
        sys.exit(f"{error} Nothing changed.")
    mobile.revoke_all()          # a new password signs out any phone that used the old one
    say("Password saved.")


def get_tailscale():
    """Make sure Tailscale is installed and signed in. Returns {"state", "name"}."""
    if not ps.find_tailscale():
        say("Tailscale isn't installed on this PC.")
        if ask_yes("Install it now with winget?") and subprocess.run(
                ["winget", "install", "-e", "--id", "Tailscale.Tailscale"]).returncode == 0:
            say("Installed.")
        if not ps.find_tailscale():
            stop(f"Install Tailscale from {ps.INSTALL_PAGE}, then click its icon by the clock "
                 "and sign in.")
    net = ps.tailnet()
    if not net or net["state"] != "Running":
        say("Tailscale isn't signed in or connected.")
        if ask_yes("Open the sign-in now (a browser window opens)?"):
            try:                  # shown live: it prints the sign-in link
                subprocess.run([ps.find_tailscale(), "up"], timeout=300)
            except (OSError, subprocess.TimeoutExpired):
                pass
            net = ps.tailnet()
        if not net or net["state"] != "Running" or not net["name"]:
            stop("Click the Tailscale icon by the clock and sign in, then try again.")
    return net


def publish_app(port, name):
    """Publish the app inside the tailnet. Returns its https address."""
    info = ps.serve_info(port)
    if info["published"]:
        say(f"Already published at {info['address']}")
        address = info["address"]
        tail = address.rsplit(":", 1)[-1]
        https_port = int(tail) if tail.isdigit() else ps.STANDARD_HTTPS_PORT
    else:
        https_port = ps.STANDARD_HTTPS_PORT
        if info["taken"]:
            say(f"Something else ({info['taken']}) is already served at https://{name}/.\n"
                f"I won't replace it; JARVIS will use port {ps.SPARE_HTTPS_PORT} instead.")
            https_port = ps.SPARE_HTTPS_PORT
        address = ps.address_for(name, https_port)
        if not ask_yes(f"Publish the app at {address} (your own devices only, not the public "
                       "internet)?"):
            stop("Nothing was published.")
        for attempt in range(1, 4):
            ok, message = ps.publish(port, https_port)
            say(message)
            if ok:
                break
            if attempt == 3 or not ask_yes("Fixed it? Try again?"):
                stop("The app couldn't be published.")
    info = ps.serve_info(port)
    if info["funnel"]:
        say("Warning: this address is open to the public internet (Funnel). Switching that off.")
        if not ps.turn_off_funnel(https_port):
            stop("Couldn't switch Funnel off. Run: tailscale funnel --https=443 off")
    return address


def main():
    step(1, "Password")
    choose_password()

    step(2, "Switch the phone app on")
    ps.set_setting(True)
    port = ps.choose_port()
    say(f"On, using port {port} on this PC.")

    step(3, "Tailscale")
    net = get_tailscale()
    say(f"Connected as {net['name']}")

    step(4, "Publish the app inside your tailnet")
    address = publish_app(port, net["name"])

    step(5, "Test the route")
    if ps.health(f"http://127.0.0.1:{port}"):
        say("JARVIS is serving the app on this PC: ok")
        if ps.health(address, timeout=15):
            say(f"Reachable through {address}: ok")
        else:
            say(f"Couldn't reach {address} from this PC yet. Check HTTPS Certificates are on at "
                f"{ps.DNS_PAGE}, then run: extras\\set_phone_app.py --check")
    else:
        say("JARVIS isn't running (or hasn't started the phone app yet). That's fine: "
            "restart JARVIS, then run:  extras\\set_phone_app.py --check")

    step(6, "On your Android phone")
    say(f"1. Install Tailscale from the Play Store and sign in to the same account.\n"
        f"2. Open  {address}/  in Chrome (or scan the code below).\n"
        "3. Sign in with your password, then Chrome's menu -> Add to Home screen.\n"
        "4. Allow the microphone when asked, and try 'Hold to talk'.\n")
    if "--no-qr" not in sys.argv:
        lines = ps.qr_lines(address + "/")
        if not lines:
            try:
                installed = ask_yes("Install the small 'qrcode' package to show a QR code?") and \
                    subprocess.run([sys.executable, "-m", "pip", "install", "qrcode"]).returncode == 0
            except OSError:
                installed = False
            lines = ps.qr_lines(address + "/") if installed else []
        if lines:
            say("\n".join(lines))
            say("(Drawn for a dark window; if it won't scan, type the address instead.)")
    say("\nAll done. If something doesn't work, run:  extras\\set_phone_app.py --check")


main()
