# SPDX-License-Identifier: GPL-3.0-or-later
"""Bluetooth link to the Pilot Pro on macOS.

Over Bluetooth, macOS (like Windows) doesn't expose the Pilot Pro's vendor HID
interface; the stick, knob and button reports arrive only as notifications on
XPPen's GATT service FFE0. Blender itself can't use Bluetooth on macOS: its
Info.plist has no Bluetooth usage description, so macOS would stop it. The
add-on therefore carries a tiny helper app, macos/PilotNav.app (source in
macos_bt/), with its own Bluetooth permission. It is started through `open`,
so macOS treats it as its own app (and asks once: "PilotNav would like to use
Bluetooth"), and it forwards every report here over a local UDP socket:

    helper -> here   b"R" + report bytes    b"S" + status text
    here -> helper   b"P" (ping)            b"Q" (quit)

The helper quits when told to, when the pings stop for 15 s, or when this
Blender process is gone. One helper serves every link this process opens.
"""

import os
import socket
import stat
import subprocess
import threading
import time

APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "macos", "PilotNav.app")
EXE = os.path.join(APP, "Contents", "MacOS", "PilotNav")
CONNECT_WAIT = 3.0  # seconds a new link waits for the Pilot Pro
SILENCE = 3.0  # the helper reports at least every 0.5 s; this long means it's gone

MESSAGES = {
    "unauthorized": "Allow PilotNav in System Settings → Privacy & Security → Bluetooth",
    "off": "Bluetooth is off",
    "unsupported": "This Mac has no Bluetooth LE",
    "no XPPen service": "Pilot Pro found, but not its XPPen Bluetooth service",
}


def available():
    """None if the helper is there, else the reason Bluetooth can't be used."""
    if not os.path.isfile(EXE):
        return "Bluetooth helper missing from the add-on"
    return None


class _Helper:
    """The running helper app and the UDP socket it talks to."""

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.addr = None  # the helper's address, learned from its first packet
        self.status = "starting"
        self.heard = time.monotonic()
        # Blender's extension installer doesn't keep file modes.
        mode = os.stat(EXE).st_mode
        if not mode & stat.S_IXUSR:
            os.chmod(EXE, mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        port = self.sock.getsockname()[1]
        # `open` makes it its own app for macOS privacy (TCC); started
        # directly it would count as Blender and be stopped.
        subprocess.Popen(["open", "-g", "-n", APP, "--args", "--port", str(port), "--parent", str(os.getpid())],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def alive(self):
        return time.monotonic() - self.heard < SILENCE + CONNECT_WAIT

    def send(self, msg):
        if self.addr is not None:
            try:
                self.sock.sendto(msg, self.addr)
            except OSError:
                pass

    def receive(self, timeout):
        """The next report (list of ints), or None; updates the status."""
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return None
            self.sock.settimeout(left)
            try:
                data, addr = self.sock.recvfrom(256)
            except (socket.timeout, BlockingIOError):
                return None
            self.addr, self.heard = addr, time.monotonic()
            if data[:1] == b"R":
                return list(data[1:])
            if data[:1] == b"S":
                self.status = data[1:].decode("utf-8", "replace")

    def quit(self):
        self.send(b"Q")
        self.sock.close()


_helper = None
_lock = threading.Lock()


def _get_helper():
    global _helper
    with _lock:
        if _helper is None or not _helper.alive():
            if _helper is not None:
                _helper.quit()
            _helper = _Helper()
        return _helper


def shutdown():
    """Stop the helper now (it would also stop by itself within 15 s)."""
    global _helper
    with _lock:
        if _helper is not None:
            _helper.quit()
            _helper = None


class MacBleLink:
    """Same read()/close() shape as a hidapi device."""

    def __init__(self):
        self.h = _get_helper()
        end = time.monotonic() + CONNECT_WAIT
        while self.h.status != "connected" and time.monotonic() < end:
            self.h.send(b"P")
            self.h.receive(0.2)
        if self.h.status != "connected":
            e = OSError(MESSAGES.get(self.h.status, "Pilot Pro not connected over Bluetooth"))
            e.show = self.h.status in MESSAGES  # worth showing in the panel
            raise e
        self._ping = 0.0

    def read(self, _size, timeout_ms=0):
        now = time.monotonic()
        if now - self._ping > 1.0:
            self.h.send(b"P")
            self._ping = now
        r = self.h.receive(max(timeout_ms, 1) / 1000.0)
        if self.h.status != "connected" or not self.h.alive():
            raise OSError("Bluetooth connection lost")
        return r or []

    def close(self):
        pass  # the helper stays for the next link; it stops when the pings do
