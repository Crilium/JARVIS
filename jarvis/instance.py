"""Only one JARVIS at a time, in a window or a terminal (two would both answer
to his name)."""

import ctypes

NAME = r"Local\JARVIS"  # one per Windows user
TITLE = "JARVIS"         # his window's title
_mutex = None


def already_running():
    """True if JARVIS is already running. If his window is open, it's brought
    to the front."""
    global _mutex
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    _mutex = kernel.CreateMutexW(None, False, NAME)
    if ctypes.get_last_error() != 183:               # ERROR_ALREADY_EXISTS
        return False
    user = ctypes.windll.user32
    user.FindWindowW.restype = ctypes.c_void_p
    hwnd = user.FindWindowW(None, TITLE)
    if hwnd:
        user.ShowWindow(ctypes.c_void_p(hwnd), 9)    # restore if minimised
        user.SetForegroundWindow(ctypes.c_void_p(hwnd))
    return True
