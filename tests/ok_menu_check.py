"""Live check of the OK menu hiding with the installed PilotController (Windows).

    blender --python tests/ok_menu_check.py -- <seconds> <log file>

Opens Blender with PilotNav running and logs, twice a second, the connection,
the PilotController windows PilotNav learned as its menu, which are hidden,
and whether Blender is in front. Tap OK a few times with Blender in front (no
menu should show), then in another program (it should show there). Quits by
itself after <seconds>.
"""

import sys
import time

import bpy

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
SECONDS = float(args[0]) if args else 60.0
LOG = args[1] if len(args) > 1 else "ok_menu_check.log"

from importlib import import_module  # noqa: E402

mod = "bl_ext.user_default.pilotnav"
if mod not in bpy.context.preferences.addons:
    bpy.ops.preferences.addon_enable(module=mod)
pilotnav = sys.modules[mod]

focus = import_module(mod + ".focus")
start = time.monotonic()
log = open(LOG, "w", encoding="utf-8")


def tick():
    rt = pilotnav._runtime
    t = time.monotonic() - start
    if rt is None:
        log.write(f"{t:5.1f} not running\n")
    else:
        m = rt.menu_muter
        src = rt.source
        state = getattr(src, "state", None)
        label = getattr(src, "label", None)
        log.write(f"{t:5.1f} link={label} connected={getattr(state, 'connected', None)} "
                  f"front={focus.blender_in_front()} menus={sorted(m.menus) if m else None} "
                  f"muted={sorted(m.muted) if m else None} visible="
                  f"{sorted(h for h, v in (m.visible.items() if m else []) if v)}\n")
    log.flush()
    if t > SECONDS:
        log.close()
        bpy.ops.wm.quit_blender()
        return None
    return 0.5


def begin():
    pilotnav.start()
    bpy.app.timers.register(tick)


bpy.app.timers.register(begin, first_interval=2.0)
