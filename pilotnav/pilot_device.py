# SPDX-License-Identifier: GPL-3.0-or-later
"""Talks to the Pilot Pro itself: opens it over USB or Bluetooth, decodes its
reports and maps them to navigation. No bpy here, so the standalone bridge
(bridge/pilot_bridge.py) shares this exact code with the add-on.

Reports are the same over USB (vendor HID interface MI_02, usage page 0xFF0A,
12 bytes) and Bluetooth (GATT service FFE0, characteristic 0003, see pilot_ble):

    02 f3 01 01 XX XX YY YY ...   stick, signed 16-bit little endian, ±511
    02 f3 02 DD NN 01 ...         dial NN (1, 2, 4) turned one step, DD 1 or 2
    02 f3 03 01 B4 B5 B6 ...      buttons down, bitmask from byte 4 on
    02 f3 03 00 ...               all buttons up
    02 f3 03 04 NN ...            theme button double-clicked (A 01, B 04, C 08,
                                  D 02); PilotController switches its sub-theme
                                  (stick OK = 0x10, whole joystick press = 0x20,
                                  small knob press = 0x1000000)
    02 f2 01 NN 01 PP ...         heartbeat every ~10 s, PP battery %

Both links are opened in shared mode, so PilotController keeps working.
"""

import math
import struct
import sys
import threading
import time

VID, PID = 0x28BD, 0x0203
VENDOR_PAGE = 0xFF0A
RAW_MAX = 511.0
MODES = ("ORBIT", "PAN", "WALK", "FLY")

# While the stick is held it repeats its position about 100 times a second, so
# a gap this long means the release report was lost: treat it as centered.
STICK_TIMEOUT = 0.25

STICK_OK = 0x10
JOYSTICK_PRESS = 0x20
SMALL_KNOB_PRESS = 0x1000000
LARGE_KNOB, SMALL_KNOB, BIG_DIAL = 1, 2, 4
# Theme buttons above the joystick. They only report a double click, which is
# also what makes PilotController switch its sub-theme.
THEME_BUTTONS = {0x01: "A", 0x04: "B", 0x08: "C", 0x02: "D"}
BUTTON_NAMES = {STICK_OK: "Stick OK", JOYSTICK_PRESS: "Joystick Press", SMALL_KNOB_PRESS: "Small Knob Press"}


def button_name(mask):
    if not mask:
        return "None"
    return BUTTON_NAMES.get(mask, f"Button 0x{mask:X}")

DEFAULTS = dict(
    dials={LARGE_KNOB: "zoom", SMALL_KNOB: "roll"},
    flip_dials=False,
    invert_y=False,
    mode_button=0,
    pan_button=STICK_OK,
    pan_toggle=0,
    # The sidebar is used far more, so it gets the easy small-knob click; the
    # stiff whole-joystick press switches the rarely changed Object/Camera style.
    style_toggle=JOYSTICK_PRESS,
    sidebar_button=SMALL_KNOB_PRESS,
)


def normalize(raw_x, raw_y):
    """Device units -> [-1, 1] with right and up positive."""
    x = raw_x / RAW_MAX
    y = -raw_y / RAW_MAX
    mag = math.hypot(x, y)
    if mag > 1.0:
        x, y = x / mag, y / mag
    return x, y


class Controls:
    """Turns raw reports into navigation input: stick position, dial ticks,
    mode changes and one-shot actions, following the button/dial mapping."""

    def __init__(self, **config):
        self.config = dict(DEFAULTS, **config)
        self.raw = (0, 0)
        self.stick_time = 0.0
        self.zoom = self.roll = self.frame = 0.0
        self.buttons = 0
        self.mode_index = 0
        self.pan_on = False
        self.pending_mode = None
        self.actions = []
        self.battery = None
        self.reports = 0
        self.press_count = 0      # bumps on every new button press,
        self.last_pressed = 0     # so a "press any button" prompt can catch it

    def handle(self, r, now=None):
        """Feed one report. Returns a short description, for logging."""
        if len(r) < 8 or r[0] != 0x02:
            return None
        self.reports += 1
        c = self.config
        kind, sub = r[1], r[2]
        if kind == 0xF3 and sub == 0x01:
            self.raw = struct.unpack_from("<hh", bytes(r), 4)
            self.stick_time = time.perf_counter() if now is None else now
            return None
        if kind == 0xF3 and sub == 0x02:
            step = 1 if r[3] == 1 else -1
            if c["flip_dials"]:
                step = -step
            action = c["dials"].get(r[4])
            if action in ("zoom", "roll", "frame"):
                setattr(self, action, getattr(self, action) + step)
            return f"dial {r[4]} {step:+d} -> {action or '-'}"
        if kind == 0xF3 and sub == 0x03 and r[3] in (0, 1):
            buttons = int.from_bytes(bytes(r[4:12]), "little") if r[3] else 0
            pressed = buttons & ~self.buttons
            released = self.buttons & ~buttons
            self.buttons = buttons
            if pressed:
                self.press_count += 1
                self.last_pressed = pressed & -pressed  # lowest new bit
            if pressed & c["mode_button"]:
                self.mode_index = (self.mode_index + 1) % len(MODES)
                self.pending_mode = MODES[self.mode_index]
            # Holding the pan button pans; letting go returns to the base mode.
            if pressed & c["pan_button"]:
                self.pending_mode = "PAN"
            elif released & c["pan_button"]:
                self.pending_mode = MODES[self.mode_index]
            # One click of the toggle button switches Pan on, the next one off.
            if pressed & c["pan_toggle"]:
                self.pan_on = not self.pan_on
                self.pending_mode = "PAN" if self.pan_on else MODES[self.mode_index]
            if pressed & c["style_toggle"]:
                self.actions.append("TOGGLE_STYLE")
            if pressed & c["sidebar_button"]:
                self.actions.append("TOGGLE_SIDEBAR")
            # PilotController opens its menu on the physical OK button,
            # whatever PilotNav maps it to; report it so the menu can be muted.
            if pressed & STICK_OK:
                self.actions.append("OK_DOWN")
            return f"buttons 0x{buttons:06x}  [{bytes(r[:12]).hex(' ')}]"
        if kind == 0xF3 and sub == 0x03 and r[3] == 0x04:
            # What each one does is the receiver's choice (PilotNav's prefs).
            name = THEME_BUTTONS.get(r[4])
            if name:
                self.actions.append("THEME:" + name)
            return f"theme button {name or hex(r[4])} (double click)"
        if kind == 0xF2:
            if 0 <= r[5] <= 100:
                self.battery = r[5]
            return f"heartbeat, battery {r[5]}%"
        return "unknown " + bytes(r[:12]).hex(" ")

    def stick(self, now=None):
        """Current stick position in [-1, 1], centered if it went quiet."""
        now = time.perf_counter() if now is None else now
        if now - self.stick_time > STICK_TIMEOUT:
            self.raw = (0, 0)
        x, y = normalize(*self.raw)
        return x, (-y if self.config["invert_y"] else y)

    def take(self, now=None):
        """Return (x, y, zoom, roll, frame, mode, actions) and clear the
        accumulated ticks, mode request and actions."""
        x, y = self.stick(now)
        out = (x, y, self.zoom, self.roll, self.frame, self.pending_mode, self.actions)
        self.zoom = self.roll = self.frame = 0.0
        self.pending_mode = None
        self.actions = []
        return out


def _share_on_macos(hid):
    """hidapi opens devices exclusively on macOS, which would cut
    PilotController off from the Pilot Pro. Ask for a shared open."""
    try:
        import ctypes

        ctypes.CDLL(hid.__file__).hid_darwin_set_open_exclusive(0)
    except (OSError, AttributeError):
        pass


class HidLink:
    def __init__(self, path):
        import hid

        if sys.platform == "darwin":
            _share_on_macos(hid)
        self._dev = hid.device()
        self._dev.open_path(path)

    def read(self, size, timeout_ms=0):
        # hidapi treats a 0 timeout as "block forever" in blocking mode.
        return self._dev.read(size, max(1, timeout_ms))

    def close(self):
        self._dev.close()


def find_usb():
    import hid

    for d in hid.enumerate(VID, PID):
        if d["usage_page"] == VENDOR_PAGE:
            return d["path"]
    return None


def _ble_module():
    if sys.platform == "darwin":
        if __package__:
            from . import pilot_mac_ble
        else:
            import pilot_mac_ble
        return pilot_mac_ble
    if __package__:  # inside the add-on
        from . import pilot_ble
    else:  # the standalone bridge imports this file as a top-level module
        import pilot_ble
    return pilot_ble


def ble_available():
    """None if Bluetooth can be used, else the reason it can't."""
    try:
        module = _ble_module()
    except ImportError as e:
        return f"Bluetooth unavailable: {e}"
    if sys.platform == "darwin":
        return module.available()
    return None


def open_link(transport="auto"):
    """USB first (lowest latency), then Bluetooth. Returns (link, label) or None."""
    if transport in ("auto", "usb"):
        path = find_usb()
        if path is not None:
            return HidLink(path), "USB"
    if transport in ("auto", "ble") and ble_available() is None:
        try:
            module = _ble_module()
            link = module.MacBleLink() if sys.platform == "darwin" else module.BleLink()
            return link, "Bluetooth"
        except OSError as e:
            if getattr(e, "show", False):  # something the user can fix
                raise
    return None


class DeviceReader:
    """Reads the Pilot Pro on a background thread and keeps Controls up to
    date. The main thread calls take() whenever it likes; nothing here
    touches Blender, so it is safe to run alongside the UI."""

    RETRY = 2.0

    def __init__(self, transport="auto", **config):
        self.transport = transport
        self.controls = Controls(**config)
        self.link_label = None  # "USB" / "Bluetooth" while connected
        self.error = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="PilotNav device", daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            try:
                opened = open_link(self.transport)
            except Exception as e:  # missing library, device busy, ...
                self.error = str(e)
                opened = None
            if opened is None:
                self._stop.wait(self.RETRY)
                continue
            link, label = opened
            self.link_label, self.error = label, None
            try:
                while not self._stop.is_set():
                    r = link.read(64, 20)
                    if r:
                        with self._lock:
                            self.controls.handle(r)
            except OSError as e:
                self.error = str(e)
            finally:
                self.link_label = None
                with self._lock:
                    self.controls.raw = (0, 0)
                link.close()
            self._stop.wait(1.0)

    def take(self):
        with self._lock:
            return self.controls.take()

    def configure(self, **config):
        """Change the button mapping while running."""
        with self._lock:
            self.controls.config.update(config)

    def last_press(self):
        """(press counter, button mask of the latest press)."""
        with self._lock:
            return self.controls.press_count, self.controls.last_pressed

    @property
    def reports(self):
        return self.controls.reports

    @property
    def battery(self):
        """Battery %, from the heartbeat the device sends every ~10 s
        (None until the first one)."""
        return self.controls.battery

    def close(self):
        self._stop.set()
        self._thread.join(2.0)
        if sys.platform == "darwin" and any(k.endswith("pilot_mac_ble") for k in sys.modules):
            try:
                _ble_module().shutdown()
            except Exception:
                pass
