"""Live check of the macOS Bluetooth link (run on a Mac, Pilot Pro on Bluetooth).

    /Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup \
        --python tests/mac_ble_check.py -- <seconds>

Opens the link the way PilotNav does (USB first, then Bluetooth through the
helper app), prints the link, then decodes reports for <seconds> (default 20):
move the stick, turn the knobs, press buttons.
"""

import os
import site
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.environ.get("PILOTNAV_DIR") or os.path.join(ROOT, "pilotnav"))
for v in ("4.5", "4.4", "4.3", "4.2"):  # hidapi from an installed PilotNav
    site.addsitedir(os.path.expanduser(
        f"~/Library/Application Support/Blender/{v}/extensions/.local/lib/python3.11/site-packages"))

import pilot_device  # noqa: E402

seconds = float(sys.argv[sys.argv.index("--") + 1]) if "--" in sys.argv else 20.0
print("bluetooth available:", pilot_device.ble_available() or "yes")
opened = None
end = time.monotonic() + 30
while opened is None and time.monotonic() < end:
    try:
        opened = pilot_device.open_link("auto")
    except OSError as e:
        print("waiting:", e)
        time.sleep(1)
if opened is None:
    sys.exit("no Pilot Pro found")
link, label = opened
print("link:", label)
c = pilot_device.Controls()
n = 0
last = None
end = time.monotonic() + seconds
while time.monotonic() < end:
    r = link.read(64, 50)
    if r:
        n += 1
        what = c.handle(r) or "stick"
        if what != last and not what.startswith("stick"):
            print(" ", what)
        last = what
print(f"{n} reports in {seconds:.0f} s, last stick {c.raw}, battery {c.battery}")
link.close()
if sys.platform == "darwin":
    pilot_device._ble_module().shutdown()
