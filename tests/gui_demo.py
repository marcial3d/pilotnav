# SPDX-License-Identifier: GPL-3.0-or-later
"""End-to-end check in a real Blender window: load the add-on, feed it the
simulator over UDP, switch modes, take screenshots, log the view, quit.

    blender --factory-startup SCENE.blend --python tests/gui_demo.py -- OUT_DIR PYTHON

Opening a .blend (any scene) skips the splash screen that would cover the
viewport in the screenshots.
"""

import json
import os
import subprocess
import sys
import time

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT = argv[0] if argv else os.path.join(ROOT, "gui_out")
PY = argv[1] if len(argv) > 1 else sys.executable
os.makedirs(OUT, exist_ok=True)

import pilotnav  # noqa: E402

bpy.context.preferences.addons.new().module = "pilotnav"
pilotnav.register()
prefs = bpy.context.preferences.addons["pilotnav"].preferences
prefs.source = "UDP"
prefs.autostart = False

# (time, action)
SCRIPT = [
    (0.8, "tab"),
    (1.0, "shot:00_start"),
    (1.2, "sim"),
    (5.0, "shot:01_orbit"),
    (5.1, "mode:PAN"),
    (9.0, "shot:02_pan"),
    (13.1, "mode:ORBIT"),
    (15.5, "stopsim"),
    (16.2, "shot:04_after_release"),
    (17.0, "check_still"),
    (18.0, "quit"),
]
log = {"events": []}
t0 = time.perf_counter()
sim = None
still_ref = None


def area_and_window():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                return win, area
    return None, None


def snapshot(name):
    win, area = area_and_window()
    rv = area.spaces.active.region_3d
    rt = pilotnav._runtime
    entry = {
        "t": round(time.perf_counter() - t0, 2),
        "name": name,
        "mode": bpy.context.window_manager.pilotnav_mode,
        "rot": [round(v, 4) for v in rv.view_rotation],
        "loc": [round(v, 3) for v in rv.view_location],
        "dist": round(rv.view_distance, 3),
        "connected": bool(rt and rt.source.state.connected),
        "rate": round(rt.rate, 1) if rt else None,
        "packets": rt.source.state.packets if rt else None,
    }
    log["events"].append(entry)
    with bpy.context.temp_override(window=win, area=area):
        bpy.ops.screen.screenshot(filepath=os.path.join(OUT, name + ".png"))
    return entry


def setup():
    win, area = area_and_window()
    space = area.spaces.active
    space.show_region_ui = True
    pilotnav.start()
    return None


def step():
    global sim, still_ref
    t = time.perf_counter() - t0
    while SCRIPT and SCRIPT[0][0] <= t:
        _, action = SCRIPT.pop(0)
        try:
            if action.startswith("shot:"):
                snapshot(action[5:])
            elif action == "tab":
                _, area = area_and_window()
                for region in area.regions:
                    if region.type == "UI":
                        region.active_panel_category = "PilotNav"
                area.tag_redraw()
            elif action == "sim":
                sim = subprocess.Popen(
                    [PY, os.path.join(ROOT, "bridge", "simulator.py"), "replay", "--loop"],
                    cwd=os.path.join(ROOT, "bridge"),
                )
            elif action.startswith("mode:"):
                bpy.context.window_manager.pilotnav_mode = action[5:]
            elif action == "stopsim":
                sim.terminate()
                sim.wait()
            elif action == "check_still":
                a = log["events"][-1]
                b = snapshot("05_still")
                log["still_after_release"] = a["rot"] == b["rot"] and a["dist"] == b["dist"]
            elif action == "quit":
                with open(os.path.join(OUT, "result.json"), "w") as f:
                    json.dump(log, f, indent=1)
                pilotnav.stop()
                bpy.ops.wm.quit_blender()
                return None
        except Exception as e:
            log.setdefault("errors", []).append(f"{action}: {e!r}")
    return 0.05


bpy.app.timers.register(setup, first_interval=0.5)
bpy.app.timers.register(step, first_interval=0.6)
