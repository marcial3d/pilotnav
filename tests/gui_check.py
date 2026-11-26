# Live GUI check for PilotNav 0.7.x: viewport under the mouse, Lock Camera to
# View, the Assign/X flow, and a panel screenshot. Writes results to OUT.json.
import ctypes
import ctypes.wintypes as wt
import json
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pilotnav  # noqa: E402

OUT = os.path.join(os.environ["TEMP"], "pilotnav_gui_check")
os.makedirs(OUT, exist_ok=True)
res = {}
bpy.context.preferences.addons.new().module = "pilotnav"
pilotnav.register()
p = bpy.context.preferences.addons["pilotnav"].preferences
p.only_in_front = False
u = ctypes.windll.user32
steps = []


def views():
    win = bpy.context.window_manager.windows[0]
    return win, [a for a in win.screen.areas if a.type == "VIEW_3D"]


def split():
    win, (area,) = views()
    region = next(r for r in area.regions if r.type == "WINDOW")
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.screen.area_split(direction="VERTICAL", factor=0.5)
    pilotnav.start()


def blender_hwnd():
    """Blender's own main window: the largest visible window of this process."""
    best, size = None, 0
    proto = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(h, _):
        nonlocal best, size
        pid = wt.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value == os.getpid() and u.IsWindowVisible(h):
            r = wt.RECT()
            u.GetClientRect(h, ctypes.byref(r))
            if r.right * r.bottom > size:
                best, size = h, r.right * r.bottom
        return True

    u.EnumWindows(proto(cb), 0)
    return best


def under_mouse():
    win, areas = views()
    hwnd = blender_hwnd()
    u.SetForegroundWindow(hwnd)
    rect = wt.RECT()
    u.GetClientRect(hwnd, ctypes.byref(rect))
    res["window_vs_client"] = [win.width, win.height, rect.right, rect.bottom]
    hits = []
    for area in areas:
        pt = wt.POINT(area.x + area.width // 2, rect.bottom - 1 - (area.y + area.height // 2))
        u.ClientToScreen(hwnd, ctypes.byref(pt))
        u.SetCursorPos(pt.x, pt.y)
        found = pilotnav._area_under_cursor(pilotnav.focus.blender_point(pt.x, pt.y))
        hits.append(bool(found) and found[1] == area)
        res.setdefault("over_window", []).append(pilotnav.focus.cursor_in_blender())
        u.WindowFromPoint.argtypes = [wt.POINT]
        u.WindowFromPoint.restype = wt.HWND
        h = u.WindowFromPoint(pt)
        pid = wt.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        cls = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(h, cls, 64)
        res.setdefault("window_at_point", []).append([pid.value == os.getpid(), cls.value, pt.x, pt.y])
    res["viewport_under_mouse"] = hits


def camera_lock():
    win, areas = views()
    area = areas[0]
    space = area.spaces.active
    space.region_3d.view_perspective = "CAMERA"
    space.lock_camera = True
    cam = bpy.context.scene.camera
    before = cam.matrix_world.copy()
    pilotnav._move_view(area, "ORBIT", 0.5, 0.2, 0.0, 0.0, p, 0.1)
    res["camera_moved"] = (cam.matrix_world.translation - before.translation).length > 1e-3
    res["still_camera_view"] = space.region_3d.view_perspective == "CAMERA"
    space.lock_camera = False
    space.region_3d.view_perspective = "PERSP"


def press(mask):
    c = pilotnav._runtime.source.reader.controls
    c.press_count += 1
    c.last_pressed = mask


def invoke(**kw):
    win, areas = views()
    with bpy.context.temp_override(window=win, area=areas[0]):
        bpy.ops.pilotnav.assign_button("INVOKE_DEFAULT", **kw)


def assign_start():
    res["defaults"] = [p.btn_pan, p.btn_sidebar, p.btn_style]
    invoke(function="btn_style")
    res["waiting_after_assign"] = pilotnav._runtime.assigning


def assign_press():
    press(0x1000000)


def assign_check_then_clear():
    res["after_assign"] = [p.btn_sidebar, p.btn_style]   # expect [0, 0x1000000]
    invoke(function="btn_style", clear=True)
    res["after_clear"] = p.btn_style                      # expect 0


def assign_again():
    invoke(function="btn_style")                          # the old bug: this cleared
    res["waiting_after_clear"] = pilotnav._runtime.assigning


def assign_again_press():
    press(0x20)


def screenshot():
    res["after_reassign"] = p.btn_style                   # expect 0x20
    win, areas = views()
    for area in areas:
        area.spaces.active.show_region_ui = True
        area.tag_redraw()


def finish():
    with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
        bpy.ops.screen.screenshot(filepath=os.path.join(OUT, "panel.png"))
    with open(os.path.join(OUT, "result.json"), "w") as f:
        json.dump(res, f, indent=1)
    pilotnav.stop()
    bpy.ops.wm.quit_blender()


steps = [split, under_mouse, screenshot, finish]


def run():
    if not steps:
        return None
    step = steps.pop(0)
    try:
        step()
    except Exception as e:
        res.setdefault("errors", []).append(f"{step.__name__}: {e!r}")
    return 0.6


bpy.app.timers.register(run, first_interval=2.0)
