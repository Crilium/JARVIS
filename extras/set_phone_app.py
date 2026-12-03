"""
Set up (or remove) the JARVIS phone app: chat, push-to-talk, spoken replies and
notes from your Android phone, through Tailscale.

    python extras/set_phone_app.py                 -> choose the password, switch the app on
    python extras/set_phone_app.py --generate      -> same, but make a strong password for you
    python extras/set_phone_app.py --status        -> is it on, which phones are signed in
    python extras/set_phone_app.py --sign-out-all  -> sign every phone out (lost phone?)
    python extras/set_phone_app.py --remove        -> forget the password, sign out, switch off

The password is saved only as a salted hash in Windows Credential Manager. After
running this you still do two things once (the script prints them): publish the
app to your tailnet with `tailscale serve`, then open the address on your phone.
"""
import getpass
import json
import os
import secrets
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis import mobile, profile  # noqa: E402

SETTINGS = profile.data_file("settings.json")


def set_setting(on):
    """Switch the phone_app setting in settings.json (JARVIS reads it when it starts)."""
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data["phone_app"] = on
    with open(SETTINGS, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def tailscale_name():
    """This PC's name on your tailnet (like pc.tail1234.ts.net), or "" if unknown."""
    try:
        status = subprocess.run(["tailscale", "status", "--json"], capture_output=True,
                                text=True, timeout=10)
        return json.loads(status.stdout)["Self"]["DNSName"].rstrip(".")
    except Exception:
        return ""


def show_next_steps():
    name = tailscale_name()
    print(f"""
Now, once, in a normal terminal on this PC:

  1. In the Tailscale admin page (https://login.tailscale.com/admin/dns) make sure
     MagicDNS and "HTTPS Certificates" are switched on.
  2. Publish the app inside your tailnet (NOT with "funnel", which is the public internet):

       tailscale serve --bg --https=443 http://127.0.0.1:{mobile.PORT}

     Check it with:  tailscale serve status      (undo with:  tailscale serve reset)
  3. Restart JARVIS (or say "turn on the phone app" if it's running).
  4. On your Android phone: install Tailscale, sign in to the same account, then open
       https://{name or '<this-pc>.<your-tailnet>.ts.net'}/
     in Chrome, sign in, and use Chrome's menu -> "Add to Home screen" / "Install app".
""")


def status():
    print("Password set:      ", "yes" if mobile.is_set_up() else "no")
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            on = json.load(f).get("phone_app", False)
    except (OSError, ValueError):
        on = False
    print("Phone app setting: ", "on" if on else "off")
    phones = mobile.devices()
    print(f"Signed-in phones:   {len(phones)}")
    for phone in phones:
        print("  -", phone["device"], "(signed in", time.strftime("%Y-%m-%d", time.localtime(phone["created"])) + ")")


if "--status" in sys.argv:
    status()
    sys.exit()
if "--sign-out-all" in sys.argv:
    mobile.revoke_all()
    sys.exit("Every phone is signed out. They need the password again.")
if "--remove" in sys.argv:
    import keyring
    try:
        keyring.delete_password(mobile.KEYRING_SERVICE, mobile.PASSWORD_KEY)
    except keyring.errors.PasswordDeleteError:
        pass
    mobile.revoke_all()
    set_setting(False)
    sys.exit("Phone app removed: password forgotten, phones signed out, setting off.\n"
             "(Also run: tailscale serve reset)")

if "--generate" in sys.argv:
    password = secrets.token_urlsafe(15)
    print("Your password (write it down; it won't be shown again):\n\n   ", password, "\n")
else:
    password = getpass.getpass(f"Choose a password for the phone app (at least "
                               f"{mobile.MIN_PASSWORD} characters; it won't show as you type): ")
    if password != getpass.getpass("Type it again: "):
        sys.exit("The two didn't match. Nothing changed.")
try:
    mobile.set_password(password)
except ValueError as error:
    sys.exit(f"{error} Nothing changed.")
mobile.revoke_all()          # a new password signs out any phone that used the old one
set_setting(True)
print("Password saved and the phone app switched on.")
show_next_steps()
