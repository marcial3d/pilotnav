# SPDX-License-Identifier: GPL-3.0-or-later
"""macOS: is Blender the frontmost app? Uses the Objective-C runtime through
ctypes (no extra libraries)."""

import ctypes
import ctypes.util
import os

_rt = None


def _setup():
    global _rt
    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
    objc.objc_getClass.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = [ctypes.c_char_p]
    objc.sel_registerName.restype = ctypes.c_void_p
    objc.sel_registerName.argtypes = [ctypes.c_char_p]
    send_ptr = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(
        ("objc_msgSend", objc))
    send_int = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(
        ("objc_msgSend", objc))
    ws = send_ptr(objc.objc_getClass(b"NSWorkspace"), objc.sel_registerName(b"sharedWorkspace"))
    _rt = (objc, send_ptr, send_int, ws, os.getpid())


def frontmost_pid():
    if _rt is None:
        _setup()
    objc, send_ptr, send_int, ws, _ = _rt
    app = send_ptr(ws, objc.sel_registerName(b"frontmostApplication"))
    if not app:
        return None
    return send_int(app, objc.sel_registerName(b"processIdentifier"))


def blender_in_front():
    if _rt is None:
        _setup()
    return frontmost_pid() == _rt[4]


def mouse_button_down():
    """Is any mouse button (or the pen tip) held right now?"""
    if _rt is None:
        _setup()
    objc = _rt[0]
    send_uint = ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p)(
        ("objc_msgSend", objc))
    return bool(send_uint(objc.objc_getClass(b"NSEvent"), objc.sel_registerName(b"pressedMouseButtons")))
