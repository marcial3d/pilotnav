# SPDX-License-Identifier: GPL-3.0-or-later
"""Read the Pilot Pro over USB or Bluetooth and send it to PilotNav over UDP.

    python pilot_bridge.py            # run
    python pilot_bridge.py --show     # also print what the device sends

The Blender extension reads the Pilot Pro by itself, so Blender doesn't need
this. It is for other programs that speak PilotNav's UDP protocol, and for
debugging. Needs `hidapi` for USB and, on Windows, `bleak` (for its winrt
packages) for Bluetooth: pip install hidapi bleak.

The device code lives in pilotnav/pilot_device.py and is shared with the
add-on; see there for the report format.
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "pilotnav"))

import pilot_device as dev  # noqa: E402
from pilot_common import DEFAULT_PORT, Sender  # noqa: E402

now_s = time.perf_counter


def parse_dials(spec):
    """'1=zoom,2=roll' -> {1: 'zoom', 2: 'roll'}"""
    out = {}
    for part in filter(None, spec.split(",")):
        num, action = part.split("=")
        out[int(num, 0)] = action.strip()
    return out


class Bridge:
    def __init__(self, args):
        self.args = args
        self.sender = Sender(args.port)
        self.controls = dev.Controls(
            dials=parse_dials(args.dials),
            flip_dials=args.flip_dials,
            invert_y=args.invert_y,
            mode_button=args.mode_button,
            pan_button=args.pan_button,
            pan_toggle=args.pan_toggle,
            style_toggle=args.style_toggle,
            sidebar_button=args.sidebar_button,
        )

    def send(self):
        x, y, zoom, roll, frame, mode, actions = self.controls.take()
        self.sender.send(x, y, zoom=zoom, roll=roll, mode=mode, actions=actions, frame=frame)
        return x, y

    def run_device(self, link):
        period = 1.0 / self.args.rate
        next_send = now_s()
        last_show = 0.0
        while not self.args.seconds or now_s() - self.started < self.args.seconds:
            r = link.read(64, 2)
            while r:
                msg = self.controls.handle(r)
                if msg and self.args.show:
                    print(msg)
                r = link.read(64, 1)
            now = now_s()
            if now >= next_send:
                x, y = self.send()
                next_send = max(next_send + period, now)
                if self.args.show and (x or y) and now - last_show > 0.1:
                    raw = self.controls.raw
                    print(f"stick raw {raw[0]:+4d} {raw[1]:+4d}  ->  x {x:+.2f}  y {y:+.2f}")
                    last_show = now

    def run(self):
        print(f"PilotNav bridge: sending to 127.0.0.1:{self.args.port}. Ctrl+C to stop.")
        reason = dev.ble_available()
        if reason:
            print(f"Bluetooth is not available ({reason}); USB only.")
        waiting = False
        self.started = now_s()
        while not self.args.seconds or now_s() - self.started < self.args.seconds:
            try:
                opened = dev.open_link(self.args.transport)
            except OSError as e:
                print(f"Could not open the Pilot Pro ({e}).")
                opened = None
            if opened is None:
                if not waiting:
                    print("Waiting for the Pilot Pro (USB or Bluetooth)...")
                    waiting = True
                time.sleep(2.0)
                continue
            link, label = opened
            try:
                print(f"Pilot Pro connected over {label}.")
                waiting = False
                self.run_device(link)
                return
            except OSError as e:
                print(f"Device lost ({e}).")
                self.controls.raw = (0, 0)
                self.send()
                time.sleep(1.0)
            finally:
                link.close()


def main(argv=None):
    mask = lambda s: int(s, 0)  # noqa: E731
    d = dev.DEFAULTS
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--transport", choices=("auto", "usb", "ble"), default="auto",
                   help="how to reach the Pilot Pro (default auto: USB if plugged in, else Bluetooth)")
    p.add_argument("--rate", type=float, default=100.0, help="packets per second")
    p.add_argument("--dials", default=",".join(f"{k}={v}" for k, v in d["dials"].items()),
                   help="dial number=zoom|roll|frame|none, comma separated (default %(default)s; "
                        "1 is the large knob, 2 the small one, 4 the big dial)")
    p.add_argument("--flip-dials", action="store_true", help="reverse dial direction")
    p.add_argument("--invert-y", action="store_true", help="flip the stick's up/down")
    p.add_argument("--mode-button", type=mask, default=d["mode_button"],
                   help="button bitmask (as shown by --show) that cycles Orbit/Pan/Zoom")
    p.add_argument("--pan-button", type=mask, default=d["pan_button"],
                   help="button bitmask to hold for Pan (default 0x10, the stick's OK button; 0 to disable)")
    p.add_argument("--pan-toggle", type=mask, default=d["pan_toggle"],
                   help="button bitmask that turns Pan on with one click and off with the next")
    p.add_argument("--style-toggle", type=mask, default=d["style_toggle"],
                   help="button bitmask that switches Object/Camera navigation "
                        "(default 0x20, pressing the whole joystick; 0 to disable)")
    p.add_argument("--sidebar-button", type=mask, default=d["sidebar_button"],
                   help="button bitmask that shows/hides the sidebar, like N "
                        "(default 0x1000000, pressing the small knob; 0 to disable)")
    p.add_argument("--seconds", type=float, default=0, help="stop after this long (for testing)")
    p.add_argument("--show", action="store_true", help="print decoded device events")
    args = p.parse_args(argv)
    try:
        Bridge(args).run()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
