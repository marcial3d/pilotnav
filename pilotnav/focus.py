# SPDX-License-Identifier: GPL-3.0-or-later
"""Is Blender the window the user is working in?

The Pilot Pro is shared with every program (PilotController switches its
preset to whatever app is in front), so PilotNav should only move Blender's
view while Blender is the active window. Windows only for now; elsewhere this
always answers yes.
"""

import os
import sys

_user32 = None
_own_pid = os.getpid()


def _setup():
    global _user32
    import ctypes
    import ctypes.wintypes as wt

    u = ctypes.windll.user32
    u.GetForegroundWindow.restype = wt.HWND
    u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    u.WindowFromPoint.argtypes = [wt.POINT]
    u.WindowFromPoint.restype = wt.HWND
    u.GetAncestor.argtypes = [wt.HWND, ctypes.c_uint]
    u.GetAncestor.restype = wt.HWND
    _user32 = (u, ctypes, wt)


def _pid_of(hwnd):
    u, ctypes, wt = _user32
    pid = wt.DWORD()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def blender_in_front():
    if sys.platform == "darwin":
        try:
            from . import focus_mac
            return focus_mac.blender_in_front()
        except Exception:
            return True
    if sys.platform != "win32":
        return True
    if _user32 is None:
        _setup()
    u, ctypes, wt = _user32
    hwnd = u.GetForegroundWindow()
    return bool(hwnd) and _pid_of(hwnd) == _own_pid


def cursor_in_blender():
    """Where the mouse is inside the Blender window under it, as
    (window width, window height, x from the left, y from the bottom) in
    pixels, matching Blender's own area coordinates. None if the mouse isn't
    over a Blender window, or off Windows."""
    if sys.platform != "win32":
        return None
    if _user32 is None:
        _setup()
    u, ctypes, wt = _user32
    pt = wt.POINT()
    if not u.GetCursorPos(ctypes.byref(pt)):
        return None
    return blender_point(pt.x, pt.y)


def blender_point(x, y):
    """Like cursor_in_blender, for any point on screen (in pixels)."""
    if sys.platform != "win32":
        return None
    if _user32 is None:
        _setup()
    u, ctypes, wt = _user32
    pt = wt.POINT(x, y)
    hwnd = u.WindowFromPoint(pt)
    root = u.GetAncestor(hwnd, 2) if hwnd else None  # GA_ROOT
    if not root or _pid_of(root) != _own_pid:
        return None
    u.ScreenToClient(root, ctypes.byref(pt))
    rect = wt.RECT()
    u.GetClientRect(root, ctypes.byref(rect))
    return rect.right, rect.bottom, pt.x, rect.bottom - 1 - pt.y


def mouse_button_down():
    """Is a mouse button (or the pen tip) held right now? Elsewhere than
    Windows and macOS: no."""
    if sys.platform == "darwin":
        try:
            from . import focus_mac
            return focus_mac.mouse_button_down()
        except Exception:
            return False
    if sys.platform != "win32":
        return False
    if _user32 is None:
        _setup()
    u = _user32[0]
    # VK_LBUTTON, VK_RBUTTON, VK_MBUTTON; the high bit means "down".
    return any(u.GetAsyncKeyState(vk) & 0x8000 for vk in (0x01, 0x02, 0x04))
