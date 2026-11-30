"""
Save (or remove) the Claude API key JARVIS uses when claude_connection is api_key.

    python extras/set_api_key.py           -> paste a key (hidden as you type)
    python extras/set_api_key.py --remove  -> forget the saved key

Get a key at https://console.anthropic.com (and set a monthly spend limit there).
The key is stored in Windows Credential Manager, never in a file.
"""
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis import cloud  # noqa: E402

if "--remove" in sys.argv:
    cloud.forget_api_key()
    print("Saved API key removed.")
else:
    key = getpass.getpass("Paste your Claude API key (it won't show as you type): ").strip()
    if not key:
        print("Nothing entered; no changes made.")
    elif not key.startswith("sk-ant-"):
        print("That doesn't look like a Claude API key (they start with sk-ant-). Not saved.")
    else:
        cloud.save_api_key(key)
        print("Saved. Set JARVIS's claude_connection to api_key to use it "
              "(or just tell him: 'use my API key for Claude').")
