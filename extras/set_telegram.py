"""
Set up (or remove) messaging JARVIS from your phone through Telegram.

    python extras/set_telegram.py           -> set up the bot and pair your phone
    python extras/set_telegram.py --remove  -> forget the bot and the paired chat

Before running it:
  1. In Telegram, message @BotFather, send /newbot and follow the steps.
  2. It gives you a token like 123456789:AA... - keep it private.

This script saves the token in Windows Credential Manager (never a file), then
waits for one message from your phone to your new bot, so JARVIS knows which
chat is yours. Messages from anyone else are ignored.
"""
import getpass
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis import telegram  # noqa: E402

if "--remove" in sys.argv:
    telegram.forget()
    print("Phone messaging removed: the bot token and paired chat are forgotten.")
    sys.exit()

token = getpass.getpass("Paste your bot's token from @BotFather (it won't show as you type): ").strip()
if not token:
    sys.exit("Nothing entered; no changes made.")
try:
    bot = telegram.call("getMe", bot_token=token)
except RuntimeError as error:
    sys.exit(f"Telegram didn't accept that token ({error}). Nothing saved.")

name = bot.get("username", "your bot")
print(f"\nToken works: the bot is @{name}.")
print(f"Now, on your phone, open Telegram, find @{name} and send it any message "
      "(e.g. hello). Waiting up to 3 minutes...")

# Skip anything sent to the bot before now
offset = None
try:
    old = telegram.call("getUpdates", {"timeout": 0}, bot_token=token)
    if old:
        offset = old[-1]["update_id"] + 1
except RuntimeError:
    pass

deadline = time.time() + 180
chat = None
while time.time() < deadline and not chat:
    params = {"timeout": 30, "allowed_updates": ["message"]}
    if offset is not None:
        params["offset"] = offset
    try:
        updates = telegram.call("getUpdates", params, timeout=45, bot_token=token)
    except RuntimeError as error:
        print(f"(Trouble reaching Telegram: {error}; trying again)")
        time.sleep(5)
        continue
    for update in updates:
        offset = update["update_id"] + 1
        message = update.get("message") or {}
        if (message.get("chat") or {}).get("type") != "private":
            continue
        sender = message.get("from") or {}
        who = " ".join(filter(None, [sender.get("first_name"), sender.get("last_name")]))
        who += f" (@{sender['username']})" if sender.get("username") else ""
        answer = input(f"\nGot a message from {who or 'someone'}. Is that you? (y/n): ")
        if answer.strip().lower().startswith("y"):
            chat = message["chat"]["id"]
            break

if not chat:
    sys.exit("\nNo message from you arrived, so nothing was saved. Run this again to retry.")

# Mark the pairing message as read, so JARVIS doesn't answer it
try:
    telegram.call("getUpdates", {"timeout": 0, "offset": offset}, bot_token=token)
except RuntimeError:
    pass
telegram.save(token, chat)
telegram.call("sendMessage", {"chat_id": chat, "text": "Paired with JARVIS. Message me "
              "anything you'd ask at the PC."}, bot_token=token)
print("\nPaired! Restart JARVIS, then message the bot from your phone. Ask JARVIS to "
      "turn on phone_alerts if you'd like his routines and timers sent there too.")
