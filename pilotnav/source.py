# SPDX-License-Identifier: GPL-3.0-or-later
"""Input sources feeding the navigation loop.

DeviceSource reads the Pilot Pro directly (USB or Bluetooth) on a background
thread; that is the default. UdpSource instead listens for a separate program
sending small JSON datagrams to localhost, which is how other tools (or the
standalone bridge) can drive PilotNav:

    {"x": 0.42, "y": -0.10, "zoom": 0, "roll": 0, "frame": 0, "mode": null, "actions": []}

* ``x``, ``y``: stick position normalized to [-1, 1], right/up positive.
* ``zoom``, ``roll``: optional relative dial ticks since the last packet.
* ``frame``: optional dial ticks for stepping the timeline (+ is forward).
* ``mode``: optional mode name to switch to ("ORBIT", "PAN", "WALK", "FLY").
* ``actions``: optional one-shot commands: "TOGGLE_STYLE" switches between
  Object and Camera navigation, "TOGGLE_SIDEBAR" shows or hides the sidebar (N),
  "THEME:A" (to "THEME:D") reports a double click on a theme button, which
  does whatever PilotNav's preferences say; "SET_MODE:SCULPT" (or another
  Blender mode) changes the object's mode directly; "OK_DOWN" reports the stick's
  OK button, which opens PilotController's menu.

The bridge should send at a steady rate (~100 Hz) even while the stick is
centered; if packets stop, the stick is treated as released.
"""

import json
import math
import socket
import time

STALE_AFTER = 0.25  # seconds without packets before the stick is zeroed


class StickState:
    def __init__(self):
        self.x = 0.0
        self.y = 0.0
        self.zoom = 0.0
        self.roll = 0.0
        self.frame = 0.0
        self.mode = None
        self.actions = []
        self.connected = False
        self.packets = 0

    def take_deltas(self):
        """Return and clear accumulated dial ticks and mode requests."""
        out = (self.zoom, self.roll, self.mode)
        self.zoom = self.roll = 0.0
        self.mode = None
        return out

    def take_frames(self):
        """Return and clear accumulated timeline dial ticks."""
        out, self.frame = self.frame, 0.0
        return out

    def take_actions(self):
        """Return and clear one-shot actions received since the last call."""
        out, self.actions = self.actions, []
        return out


class UdpSource:
    def __init__(self, port):
        self.port = port
        self.state = StickState()
        self._last = 0.0
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind(("127.0.0.1", port))
        self._sock.setblocking(False)

    def poll(self):
        s = self.state
        while True:
            try:
                data = self._sock.recv(2048)
            except (BlockingIOError, InterruptedError):
                break
            except OSError:
                # Windows reports ICMP "port unreachable" as recv errors.
                break
            try:
                msg = json.loads(data)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            s.x = _clamp(msg.get("x", 0.0))
            s.y = _clamp(msg.get("y", 0.0))
            s.zoom += _ticks(msg.get("zoom"))
            s.roll += _ticks(msg.get("roll"))
            s.frame += _ticks(msg.get("frame"))
            if isinstance(msg.get("mode"), str):
                s.mode = msg["mode"]
            actions = msg.get("actions")
            if isinstance(actions, list):
                s.actions.extend(a for a in actions if isinstance(a, str))
            s.packets += 1
            self._last = time.perf_counter()
        s.connected = time.perf_counter() - self._last < STALE_AFTER
        if not s.connected:
            s.x = s.y = 0.0
        return s

    def close(self):
        self._sock.close()


class DeviceSource:
    """The Pilot Pro itself, through pilot_device.DeviceReader."""

    def __init__(self, transport="auto", **config):
        from . import pilot_device

        self.state = StickState()
        self.reader = pilot_device.DeviceReader(transport, **config)

    @property
    def label(self):
        return self.reader.link_label

    @property
    def error(self):
        return self.reader.error

    @property
    def battery(self):
        return self.reader.battery

    def poll(self):
        s = self.state
        x, y, zoom, roll, frame, mode, actions = self.reader.take()
        s.x, s.y = x, y
        s.zoom += zoom
        s.roll += roll
        s.frame += frame
        if mode:
            s.mode = mode
        s.actions.extend(actions)
        s.connected = self.reader.link_label is not None
        s.packets = self.reader.reports
        return s

    def configure(self, **config):
        self.reader.configure(**config)

    def last_press(self):
        return self.reader.last_press()

    def close(self):
        self.reader.close()


class SimulatedSource:
    """Built-in demo: slow push right, release, then a circle. Lets people
    try the add-on (and tune the feel) without any hardware."""

    PERIOD = 8.0

    def __init__(self):
        self.state = StickState()
        self._t0 = time.perf_counter()

    def poll(self):
        s = self.state
        t = (time.perf_counter() - self._t0) % self.PERIOD
        if t < 2.0:
            s.x, s.y = t / 2.0, 0.0  # ramp right from center to full
        elif t < 3.0:
            s.x = s.y = 0.0
        elif t < 7.0:
            a = (t - 3.0) / 4.0 * 2.0 * math.pi
            s.x, s.y = 0.6 * math.cos(a), 0.6 * math.sin(a)
        else:
            s.x = s.y = 0.0
        s.connected = True
        s.packets += 1
        return s

    def close(self):
        pass


def _clamp(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(v):
        return 0.0
    return max(-1.0, min(1.0, v))


def _ticks(v, limit=100.0):
    """Dial ticks from a packet: a finite number, capped so a bad sender
    can't throw the view across the scene."""
    try:
        v = float(v or 0)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(v):
        return 0.0
    return max(-limit, min(limit, v))
