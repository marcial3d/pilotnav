# SPDX-License-Identifier: GPL-3.0-or-later
"""Keeps PilotController's joystick-click menu out of the way in Blender.

Each short tap on the stick's OK button opens or closes a menu that
PilotController draws in its own windows, and it stays open until the next
tap (holding OK, as for a Pan, doesn't toggle it). It only draws (its log says
it runs no command), but a quick tap just before a Pan leaves it in the way. There is no setting to turn it off, so
while Blender is the active window PilotNav makes those windows fully
transparent and click-through, and puts them back as they were when Blender
loses focus or PilotNav stops.

The menu windows are found by watching which PilotController windows appear
right after an OK press, so the very first menu after PilotController starts
may still flash once.

The windows are restored when Blender quits. If Blender crashes while they are
hidden, the next PilotNav start finds them still invisible and repairs them.

Modes:
    HIDDEN    never shown in Blender
    ORIGINAL  left alone (PilotController's own behavior)

(Showing it on a double tap doesn't work: the first tap opens it and the
second closes it.)
"""

import atexit
import re
import time
import weakref

HIDDEN, ORIGINAL = "HIDDEN", "ORIGINAL"

LEARN_WINDOW = 0.4    # a window that shows within this long after OK is the menu


class MenuMuter:
    """Platform-independent logic; the Windows calls live in `backend`."""

    def __init__(self, backend):
        self.backend = backend
        self.repaired = backend.repair_stuck()  # left invisible by a crash
        self.mode = HIDDEN
        self.menus = set()        # learned menu window handles
        self.muted = set()        # handles we made transparent
        self.visible = {}         # last seen visibility per candidate
        self.last_press = -1.0

    def ok_pressed(self, now=None):
        self.last_press = time.perf_counter() if now is None else now

    def update(self, now=None):
        """Call often (every tick). Learns the menu windows and keeps them
        muted or restored according to the mode and Blender's focus."""
        now = time.perf_counter() if now is None else now
        b = self.backend
        self.menus = {h for h in self.menus if b.is_window(h)}
        self.muted &= self.menus
        for h in b.candidates():
            vis = b.is_visible(h)
            if vis and not self.visible.get(h) and now - self.last_press <= LEARN_WINDOW:
                self.menus.add(h)
            self.visible[h] = vis

        if self.mode != ORIGINAL and b.blender_focused():
            # Re-check the ones already muted too: another program (or a
            # second Blender repairing after a crash) may have restored them.
            for h in self.menus:
                if h in self.muted and b.is_muted(h):
                    continue
                if b.mute(h):
                    self.muted.add(h)
        else:
            # Each short tap opens or closes the menu, and it stays open until
            # the next one. A menu opened (invisibly) in Blender would pop up
            # in the next program, so keep it hidden until PilotController
            # closes it, unless the user switched to Original.
            keep_open = self.mode != ORIGINAL
            for h in list(self.muted):
                if keep_open and self.visible.get(h):
                    continue
                b.unmute(h)
                self.muted.discard(h)

    def _unmute_all(self):
        for h in list(self.muted):
            self.backend.unmute(h)
        self.muted.clear()

    def close(self):
        self._unmute_all()


# Blender doesn't unregister add-ons when it quits, so put the menu back then.
_live = weakref.WeakSet()


@atexit.register
def _restore_on_exit():
    for muter in list(_live):
        try:
            muter.close()
        except OSError:
            pass


class Win32Backend:
    """The Windows side: find PilotController's tool windows and switch them
    between fully transparent/click-through and their original look."""

    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020
    LWA_ALPHA = 0x2
    CLASS = re.compile(r"^Qt\d+QWindowToolSaveBits$")

    def __init__(self):
        import ctypes
        import ctypes.wintypes as wt
        import os

        self.ct, self.wt = ctypes, wt
        u = ctypes.windll.user32
        u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
        u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
        self.user32 = u
        self.own_pid = os.getpid()
        self.saved = {}  # hwnd -> original extended style
        self._pids = set()
        self._pids_checked = -10.0
        self._listed = []
        self._listed_at = -10.0
        self._enum_proto = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def _window_pid(self, hwnd):
        pid = self.wt.DWORD()
        self.user32.GetWindowThreadProcessId(hwnd, self.ct.byref(pid))
        return pid.value

    def _pc_pids(self):
        now = time.perf_counter()
        if now - self._pids_checked < 5.0:
            return self._pids
        self._pids_checked = now
        ct, wt = self.ct, self.wt

        class PROCESSENTRY32W(ct.Structure):
            _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                        ("th32DefaultHeapID", ct.c_size_t), ("th32ModuleID", wt.DWORD),
                        ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                        ("pcPriClassBase", ct.c_long), ("dwFlags", wt.DWORD),
                        ("szExeFile", ct.c_wchar * 260)]

        k = ct.windll.kernel32
        k.CreateToolhelp32Snapshot.restype = wt.HANDLE
        snap = k.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        pids = set()
        entry = PROCESSENTRY32W()
        entry.dwSize = ct.sizeof(PROCESSENTRY32W)
        ok = k.Process32FirstW(snap, ct.byref(entry))
        while ok:
            if entry.szExeFile.lower() == "pilotcontroller.exe":
                pids.add(entry.th32ProcessID)
            ok = k.Process32NextW(snap, ct.byref(entry))
        k.CloseHandle(snap)
        self._pids = pids
        return pids

    def candidates(self):
        # Listing every window is too slow to do each frame; PilotController's
        # windows live as long as it runs, so refresh the list now and then.
        now = time.perf_counter()
        if now - self._listed_at >= 2.0:
            self._listed_at = now
            self._listed = self._list_candidates()
        return self._listed

    def _list_candidates(self):
        pids = self._pc_pids()
        if not pids:
            return []
        found = []
        title = self.ct.create_unicode_buffer(64)
        cls = self.ct.create_unicode_buffer(64)

        def cb(hwnd, _):
            if self._window_pid(hwnd) in pids:
                self.user32.GetClassNameW(hwnd, cls, 64)
                self.user32.GetWindowTextW(hwnd, title, 64)
                if self.CLASS.match(cls.value) and title.value == "PilotController":
                    found.append(hwnd)
            return True

        self.user32.EnumWindows(self._enum_proto(cb), 0)
        return found

    def is_window(self, hwnd):
        return bool(self.user32.IsWindow(hwnd))

    def is_visible(self, hwnd):
        return bool(self.user32.IsWindowVisible(hwnd))

    def blender_focused(self):
        fg = self.user32.GetForegroundWindow()
        return bool(fg) and self._window_pid(fg) == self.own_pid

    def mute(self, hwnd):
        u = self.user32
        ex = u.GetWindowLongPtrW(hwnd, self.GWL_EXSTYLE)
        self.saved.setdefault(hwnd, ex)
        u.SetWindowLongPtrW(hwnd, self.GWL_EXSTYLE, ex | self.WS_EX_LAYERED | self.WS_EX_TRANSPARENT)
        return bool(u.SetLayeredWindowAttributes(hwnd, 0, 0, self.LWA_ALPHA))

    def is_muted(self, hwnd):
        alpha, flags = self.ct.c_ubyte(), self.wt.DWORD()
        if not self.user32.GetLayeredWindowAttributes(hwnd, None, self.ct.byref(alpha), self.ct.byref(flags)):
            return False
        return bool(flags.value & self.LWA_ALPHA) and alpha.value == 0

    def repair_stuck(self):
        """Make visible again any PilotController window left fully
        transparent (by a Blender crash while it was muted). Returns how many."""
        u = self.user32
        fixed = 0
        for hwnd in self._list_candidates():
            if self.is_muted(hwnd):
                ex = u.GetWindowLongPtrW(hwnd, self.GWL_EXSTYLE)
                u.SetWindowLongPtrW(hwnd, self.GWL_EXSTYLE, ex & ~(self.WS_EX_LAYERED | self.WS_EX_TRANSPARENT))
                u.SetWindowLongPtrW(hwnd, self.GWL_EXSTYLE, (ex | self.WS_EX_LAYERED) & ~self.WS_EX_TRANSPARENT)
                fixed += 1
        return fixed

    def unmute(self, hwnd):
        # SetLayeredWindowAttributes sticks until WS_EX_LAYERED is cleared, so
        # clear it and set the original style again: Qt can then draw the
        # window with per-pixel alpha as before.
        u = self.user32
        ex = self.saved.pop(hwnd, None)
        if ex is None or not u.IsWindow(hwnd):
            return
        u.SetWindowLongPtrW(hwnd, self.GWL_EXSTYLE, ex & ~(self.WS_EX_LAYERED | self.WS_EX_TRANSPARENT))
        u.SetWindowLongPtrW(hwnd, self.GWL_EXSTYLE, ex)


def create():
    """A MenuMuter for this platform, or None where it doesn't apply."""
    import sys

    if sys.platform != "win32":
        return None
    try:
        muter = MenuMuter(Win32Backend())
    except (OSError, AttributeError):
        return None
    _live.add(muter)
    return muter
