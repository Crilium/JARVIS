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
# Title bar colours (Windows 11): the same near-black as the window, light text
TITLE_BAR = "#050508"
TITLE_TEXT = "#7cc4f5"


def _colorref(hex_colour):
    """'#rrggbb' -> the 0x00bbggrr number Windows wants."""
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    return (b << 16) | (g << 8) | r


def style_title_bar(window):
    """Make the window's title bar dark to match JARVIS (Windows 11; on older
    Windows it falls back to a dark-mode title bar, or stays as it was)."""
    import ctypes
    try:
        hwnd = window.native.Handle.ToInt64()
        dwm = ctypes.windll.dwmapi

        def set_attribute(attribute, value):
            value = ctypes.c_int(value)
            return dwm.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attribute,
                                             ctypes.byref(value), ctypes.sizeof(value))
        set_attribute(20, 1)                         # dark mode title bar
        set_attribute(35, _colorref(TITLE_BAR))      # caption colour (Windows 11)
        set_attribute(34, _colorref(TITLE_BAR))      # border colour
        set_attribute(36, _colorref(TITLE_TEXT))     # title text colour
    except Exception as error:
        log.warning("Couldn't colour the title bar: %s", error)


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
    server.window.events.shown += lambda: style_title_bar(server.window)
    server.window.events.closing += lambda: confirm_close(server.window)
    webview.start(gui="edgechromium")  # returns when the window closes


def confirm_close(window):
    """Closing the window while JARVIS is busy asks first. Returning False keeps
    the window open."""
    busy = main.busy_reasons()
    if not busy:
        return True
    return window.create_confirmation_dialog(
        "Close JARVIS?", f"JARVIS is still {' and '.join(busy)}. Close anyway?")


if __name__ == "__main__":
    try:
        run()
    finally:
        try:
            main.shutdown()            # closes everything in a safe order
        finally:
            os._exit(0)                # also ends JARVIS's background threads
