"""Only one JARVIS at a time, in a window or a terminal (two would both answer
to his name)."""

import ctypes
import sys
import time

NAME = r"Local\JARVIS"  # one per Windows user
TITLE = "JARVIS"         # his window's title
RESTARTED = "--restarted"  # added when JARVIS restarts himself (main.start_again)
_mutex = None


def _claim():
    """Try to become the one JARVIS. True if another one already is."""
    global _mutex
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    _mutex = kernel.CreateMutexW(None, False, NAME)
    if ctypes.get_last_error() != 183:               # ERROR_ALREADY_EXISTS
        return False
    kernel.CloseHandle(ctypes.c_void_p(_mutex))      # let it go, so it can disappear
    _mutex = None
    return True


def already_running(wait=None):
    """True if JARVIS is already running. If his window is open, it's brought
    to the front. When he's restarting himself, wait (up to 20 seconds) for the
    old one to finish closing first."""
    if wait is None:
        wait = 20 if RESTARTED in sys.argv else 0
    give_up = time.time() + wait
    while _claim():
        if time.time() >= give_up:
            break
        time.sleep(0.25)
    else:
        return False
    user = ctypes.windll.user32
    user.FindWindowW.restype = ctypes.c_void_p
    hwnd = user.FindWindowW(None, TITLE)
    if hwnd:
        user.ShowWindow(ctypes.c_void_p(hwnd), 9)    # restore if minimised
        user.SetForegroundWindow(ctypes.c_void_p(hwnd))
    return True
