"""
J.A.R.V.I.S as a desktop app: run this to start him in his own window.

    .venv\\Scripts\\python app.py

The window shows his face, a live transcript and a box to type to him, plus the
first-run setup wizard and the settings screen (app/ui). JARVIS himself runs
behind it exactly as in a terminal (main.py), listening for his name. Closing the
window shuts him down; telling him to power down closes the window.

    --browser   open the window's page in your normal browser instead (for testing)
"""

import os
import sys
import webbrowser

import main
from app.server import AppServer
from jarvis.log import log

WINDOW_SIZE = (1000, 780)


def run():
    main.boot()
    server = AppServer(main)
    url = server.start()
    log.info("App window page at %s", url)
    if not main.needs_setup():
        server.start_jarvis()          # otherwise the setup wizard starts him
    if "--browser" in sys.argv:
        webbrowser.open(url)
        print(f"JARVIS app page: {url}  (Ctrl+C to stop)")
        try:
            while True:
                input()
        except (KeyboardInterrupt, EOFError):
            return
    import webview
    server.window = webview.create_window(
        "JARVIS", url, width=WINDOW_SIZE[0], height=WINDOW_SIZE[1], min_size=(720, 560),
        background_color="#050508", text_select=True)
    webview.start(gui="edgechromium")  # returns when the window closes


if __name__ == "__main__":
    try:
        run()
    finally:
        try:
            main.brain.stop()
            from jarvis import voice
            voice.shutdown()
        finally:
            os._exit(0)                # also ends JARVIS's background threads
