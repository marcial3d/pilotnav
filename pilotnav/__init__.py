# SPDX-License-Identifier: GPL-3.0-or-later
"""PilotNav: SpaceMouse-style analog viewport navigation for the XPPen
Pilot Pro joystick (or any stick that can feed the UDP protocol in
``source.py``)."""

import sys
import time
import traceback
from types import SimpleNamespace

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

from . import focus
from . import navigation as nav
from . import pc_menu

_LINKS = "over USB or Bluetooth"
_LINKS_SHORT = "USB or Bluetooth"
from .pilot_device import JOYSTICK_PRESS, SMALL_KNOB_PRESS, STICK_OK, button_name
from .source import DeviceSource, SimulatedSource, UdpSource

TICK = 1.0 / 60.0
UI_REFRESH = 0.1

MODE_ITEMS = (
    (nav.ORBIT, "Orbit", "Tilt to orbit around the view pivot", "ORIENTATION_GIMBAL", 0),
    (nav.PAN, "Pan", "Tilt to slide the view", "VIEW_PAN", 1),
    (nav.WALK, "Walk", "Blender's Walk navigation: the stick walks, the mouse or pen looks, "
     "the large knob rises and sinks, the small knob sets the speed. Click to finish", "ARMATURE_DATA", 2),
    (nav.FLY, "Fly", "Blender's Fly navigation: the stick flies where you look, the mouse or pen steers, "
     "the large knob rises and sinks, the small knob sets the speed. Click to finish", "FORCE_WIND", 3),
)

# Blender's own operators behind Walk and Fly, also when started with Shift+`.
WALK_OPERATORS = {"VIEW3D_OT_walk": nav.WALK, "VIEW3D_OT_fly": nav.FLY}
WALK_RISE_STEP = 0.1     # one click of the large knob, in seconds of walking
WALK_SPEED_STEP = 1.25   # one click of the small knob multiplies the speed by this
WALK_TICK = 1.0 / 200.0  # how often to check for a new frame while Walk/Fly runs
SPEED_FLASH = 1.5        # seconds the speed stays highlighted after a change
LAUNCH_DELAY = 0.05      # after moving the mouse off the button, before starting Walk/Fly
RECORD_HOLD = 0.5        # keep showing "Recording" this long after the last key


class Runtime:
    def __init__(self, prefs):
        if prefs.source == "SIMULATED":
            self.source = SimulatedSource()
        elif prefs.source == "UDP":
            self.source = UdpSource(prefs.port)
        else:
            self.source = DeviceSource()
        self.smoother = nav.Smoother()
        self.zoom_glide = nav.Glide()
        self.roll_glide = nav.Glide()
        self.last = time.perf_counter()
        self.last_ui = 0.0
        self.last_status = None
        self.rate = 0.0
        self._rate_packets = 0
        self._rate_t = self.last
        self.shaped = (0.0, 0.0)
        self.error = None          # last unexpected error, shown in the panel
        self.in_front = True       # is Blender the active window?
        self.mode_before_pan = None
        self.walk = None           # nav.WALK / nav.FLY while Blender's Walk or Fly runs
        self.launching = False     # PilotNav just started Walk/Fly, not yet seen running
        self.base_mode = nav.ORBIT # Orbit or Pan, to return to when Walk/Fly ends
        self.walk_speed = 1.0      # small-knob factor on Blender's walk speed
        self.rise_glide = nav.Flow()
        self.rec_frame = None      # last frame a camera key was recorded on
        self.recording_until = 0.0
        self.walk_target = None    # (window, area) Walk/Fly runs in
        self.walk_redraw = 0.0
        self.take_pending = False  # Rec armed: start playback once Walk/Fly runs
        self.take_playback = False # PilotNav started the playback, so it stops it
        self.take_done = False     # this take wrapped around: record no more
        self.notice = None         # short message for the panel
        self.draw_n = 0            # frames drawn in the Walk/Fly viewport...
        self.draw_t = 0.0          # ...and when the last one was
        self.prev_draw_t = 0.0
        self.walk_drawn = 0        # frame the last stick step was taken for
        self.speed_changed = -10.0 # when the small knob last changed the speed
        self.flash_shown = False
        self.draw_handle = None
        self.launch_at = None      # when to start Walk/Fly, once the mouse is off the button
        self.last_target = None    # (window, area) moved last
        self.button_map = None     # mapping last sent to the device
        self.assigning = None      # pref being assigned, while waiting for a press
        # Hides PilotController's OK menu while Blender is in front (Windows).
        self.menu_muter = pc_menu.create()

    def close(self):
        if self.menu_muter is not None:
            self.menu_muter.close()
        self.source.close()


_runtime = None


def _prefs():
    return bpy.context.preferences.addons[__package__].preferences


def _area_under_cursor(hit=None):
    """The 3D viewport under the mouse, as (window, area), or None. `hit` is
    focus.cursor_in_blender()'s answer, given only by tests."""
    hit = hit or focus.cursor_in_blender()
    if hit is None:
        return None
    width, height, x, y = hit
    for win in bpy.context.window_manager.windows:
        if (win.width, win.height) != (width, height):
            continue
        for area in win.screen.areas:
            if area.type == "VIEW_3D" and area.x <= x < area.x + area.width and area.y <= y < area.y + area.height:
                return win, area
    return None


def _still_there(win, area):
    return any(w == win for w in bpy.context.window_manager.windows) and any(a == area for a in win.screen.areas)


def _target_area(rt=None):
    """The 3D viewport to move, as (window, area): the one under the mouse,
    else the one moved last, else the largest."""
    hit = _area_under_cursor()
    if hit is None and rt is not None and rt.last_target is not None and _still_there(*rt.last_target):
        hit = rt.last_target
    if hit is None:
        best_size = 0
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == "VIEW_3D" and area.width * area.height > best_size:
                    hit, best_size = (win, area), area.width * area.height
    if hit is None:
        return None, None
    if rt is not None:
        rt.last_target = hit
    return hit


def _prepare_view(rv3d, mode):
    # Mimic Blender's own orbit: leave camera view and axis-aligned
    # orthographic views so rotation is actually visible.
    if rv3d.view_perspective == "CAMERA":
        rv3d.view_perspective = "PERSP"
    if mode != nav.PAN and rv3d.is_orthographic_side_view:
        rv3d.is_orthographic_side_view = False
        if bpy.context.preferences.inputs.use_auto_perspective:
            rv3d.view_perspective = "PERSP"


THEME_MODE_ITEMS = (
    ("NONE", "Nothing", "Leave Blender's mode alone", "X", 0),
    ("OBJECT", "Object Mode", "", "OBJECT_DATAMODE", 1),
    ("EDIT", "Edit Mode", "", "EDITMODE_HLT", 2),
    ("SCULPT", "Sculpt Mode", "", "SCULPTMODE_HLT", 3),
    ("TEXTURE_PAINT", "Texture Paint", "", "TPAINT_HLT", 4),
    ("VERTEX_PAINT", "Vertex Paint", "", "VPAINT_HLT", 5),
    ("WEIGHT_PAINT", "Weight Paint", "", "WPAINT_HLT", 6),
    ("POSE", "Pose Mode", "", "POSE_HLT", 7),
)
MESH_ONLY_MODES = {"SCULPT", "TEXTURE_PAINT", "VERTEX_PAINT", "WEIGHT_PAINT"}

# Functions a Pilot Pro button can be given: (pref, label, device config key)
BUTTON_FUNCTIONS = (
    ("btn_pan", "Hold to Pan", "pan_button"),
    ("btn_sidebar", "Sidebar (N)", "sidebar_button"),
    ("btn_style", "Object / Camera", "style_toggle"),
)


def _set_mode(mode, win, area):
    """Switch the active object's mode, the way the Mode pie would. Quietly
    does nothing when the object can't enter that mode."""
    obj = bpy.context.view_layer.objects.active
    if obj is None or mode == "NONE" or obj.mode == mode:
        return
    if (mode in MESH_ONLY_MODES and obj.type != "MESH") or (mode == "POSE" and obj.type != "ARMATURE"):
        return
    try:
        with bpy.context.temp_override(window=win, area=area, active_object=obj, object=obj):
            bpy.ops.object.mode_set(mode=mode)
    except (RuntimeError, TypeError) as e:
        print(f"PilotNav: could not switch to {mode}: {e}")


def _step_frames(ticks, p):
    """Big dial: scrub the timeline. Sculpting has no use for it, so it is
    ignored there for now."""
    ticks = int(ticks)
    if not ticks or bpy.context.mode == "SCULPT":
        return
    scene = bpy.context.scene
    if scene is None:
        return
    scene.frame_set(scene.frame_current + ticks * p.dial_frame_step)


def _walk_running():
    """nav.WALK or nav.FLY while Blender's Walk or Fly navigation runs in
    any window, however it was started. Needs Window.modal_operators (4.4+)."""
    for win in bpy.context.window_manager.windows:
        for op in getattr(win, "modal_operators", ()):
            mode = WALK_OPERATORS.get(op.bl_idname)
            if mode:
                return mode
    return None


def _launch_walk(mode, win, area):
    """Start Blender's own Walk or Fly in this viewport. True if it runs."""
    region = next((r for r in area.regions if r.type == "WINDOW"), None)
    if region is None:
        return False
    op = bpy.ops.view3d.walk if mode == nav.WALK else bpy.ops.view3d.fly
    try:
        with bpy.context.temp_override(window=win, area=area, region=region):
            return "RUNNING_MODAL" in op("INVOKE_DEFAULT")
    except RuntimeError as e:
        print(f"PilotNav: could not start {mode.title()}: {e}")
        return False


def _camera_root(camera):
    """The object that moves when the camera is flown: the camera itself, or
    its topmost parent when the camera's Camera Parent Lock is on (as in
    Blender's own Walk/Fly)."""
    obj = camera
    if getattr(camera, "use_camera_lock_parent", False):
        while obj.parent is not None:
            obj = obj.parent
    return obj


def _place_camera(camera, world):
    """Give the camera this world matrix, moving its root object if it has one."""
    root = _camera_root(camera)
    if root is camera:
        camera.matrix_world = world
    else:
        root.matrix_world = world @ camera.matrix_world.inverted() @ root.matrix_world


def _same_matrix(a, b, eps=1e-5):
    return all(abs(a[i][j] - b[i][j]) < eps for i in range(4) for j in range(4))


def _sync_camera(camera, rv3d):
    """In camera view during Walk/Fly the view is the truth: put the camera
    where the view is, the way Blender's Walk/Fly does when it moves."""
    eye = rv3d.view_location + rv3d.view_rotation @ Vector((0.0, 0.0, rv3d.view_distance))
    world = Matrix.LocRotScale(eye, rv3d.view_rotation, camera.matrix_world.to_scale())
    if not _same_matrix(world, camera.matrix_world):
        _place_camera(camera, world)


def _playing():
    return any(w.screen is not None and w.screen.is_animation_playing
               for w in bpy.context.window_manager.windows)


def _recording(rv3d):
    """In camera view while the animation plays, with Rec armed in the panel
    or Blender's Auto Keying on: when PilotNav keys the camera."""
    scene = bpy.context.scene
    if scene is None or scene.camera is None or rv3d.view_perspective != "CAMERA":
        return False
    armed = bpy.context.window_manager.pilotnav_record or scene.tool_settings.use_keyframe_insert_auto
    return armed and _playing()


def _key_object(obj, frame):
    group = "Object Transforms"
    obj.keyframe_insert("location", frame=frame, group=group)
    rotation = {"QUATERNION": "rotation_quaternion", "AXIS_ANGLE": "rotation_axis_angle"}
    obj.keyframe_insert(rotation.get(obj.rotation_mode, "rotation_euler"), frame=frame, group=group)


def _record(rt, rv3d, now):
    """Blender's own Walk/Fly don't key the camera (tested in 5.2), so PilotNav
    keys whatever moves it, once per frame: Walk/Fly, or the stick with Lock
    Camera to View. A take ends when playback wraps around to the start."""
    if rt.take_done or not _recording(rv3d):
        rt.rec_frame = None
        return False
    scene = bpy.context.scene
    frame = scene.frame_current
    if rt.rec_frame is not None and frame < rt.rec_frame:
        _end_take(rt)
        return False
    if frame != rt.rec_frame:
        rt.rec_frame = frame
        _key_object(_camera_root(scene.camera), frame)
    rt.recording_until = now + RECORD_HOLD
    return True


def _end_take(rt):
    """Stop recording; stop the playback too if PilotNav started it."""
    rt.take_done = True
    rt.rec_frame = None
    rt.recording_until = 0.0
    if rt.take_playback and _playing():
        _anim_op(rt, "animation_cancel", restore_frame=False)
    rt.take_playback = False


def _anim_op(rt, name, **kw):
    win, area = rt.walk_target or (None, None)
    if win is None or not _still_there(win, area):
        win, area = _target_area(rt)
    if area is None:
        return
    region = next((r for r in area.regions if r.type == "WINDOW"), None)
    try:
        with bpy.context.temp_override(window=win, area=area, region=region):
            getattr(bpy.ops.screen, name)(**kw)
    except RuntimeError as e:
        print(f"PilotNav: {name}: {e}")


def _prepare_take(area):
    """Rec is armed and Walk/Fly is about to start: look through the scene
    camera, from the start if the playhead is at the end. False (with the
    reason) when there is no camera to record."""
    scene = bpy.context.scene
    if scene is None or scene.camera is None:
        return "Rec needs a scene camera"
    area.spaces.active.region_3d.view_perspective = "CAMERA"
    if scene.frame_current >= scene.frame_end:
        scene.frame_set(scene.frame_start)
    return None


def _walk_area(rt):
    win, area = rt.walk_target or (None, None)
    if area is None or not _still_there(win, area):
        return None
    return area


def _on_frame_change(scene, depsgraph=None):
    """Right after a new frame is evaluated, put the camera back where Walk/Fly
    has it, before anything draws: otherwise an earlier take's keys would
    flash for a moment on every frame."""
    rt = _runtime
    if rt is None or rt.walk is None or rt.take_done:
        return
    area = _walk_area(rt)
    if area is None:
        return
    rv3d = area.spaces.active.region_3d
    if scene.camera is not None and _recording(rv3d):
        _sync_camera(scene.camera, rv3d)
        _record(rt, rv3d, time.perf_counter())


def _on_draw():
    """Draw callback of every 3D viewport: counts the frames of the one
    Walk/Fly runs in (the stick steps once per frame) and draws the speed."""
    rt = _runtime
    if rt is None or rt.walk is None or rt.walk_target is None:
        return
    if bpy.context.area != rt.walk_target[1]:
        return
    rt.draw_n += 1
    rt.draw_t = time.perf_counter()
    _draw_speed(rt, bpy.context.region)


def _draw_speed(rt, region):
    """The Walk/Fly speed at the bottom of the viewport: big and in the
    theme's highlight color right after the small knob changes it, small and
    quiet otherwise."""
    import blf

    fresh = rt.draw_t - rt.speed_changed < SPEED_FLASH
    scale = bpy.context.preferences.system.ui_scale
    text = f"{rt.walk.title()}  ·  Speed ×{rt.walk_speed:.2g}"
    font = 0
    blf.size(font, (26 if fresh else 15) * scale)
    width, _height = blf.dimensions(font, text)
    if fresh:
        color = (1.0, 0.72, 0.2, 1.0)  # amber: stands out on any scene
    else:
        color = (1.0, 1.0, 1.0, 0.75)
    blf.enable(font, blf.SHADOW)
    blf.shadow(font, 5, 0.0, 0.0, 0.0, 0.9)
    blf.shadow_offset(font, 1, -1)
    blf.color(font, *color)
    blf.position(font, (region.width - width) / 2, 60 * scale, 0)
    blf.draw(font, text)
    blf.disable(font, blf.SHADOW)


def _walk_step(rt, area, sx, sy, rise, dt, now, p):
    """The stick while Blender's Walk/Fly runs: move through the scene on top
    of whatever Walk/Fly does with the mouse and keys."""
    rv3d = area.spaces.active.region_3d
    speed = bpy.context.preferences.inputs.walk_navigation.walk_speed * rt.walk_speed
    offset = nav.walk_offset(rv3d.view_rotation, sx, sy, speed * dt, fly=rt.walk == nav.FLY)
    offset.z += rise * speed
    moved = offset.length_squared > 0.0
    if moved:
        rv3d.view_location = rv3d.view_location + offset
    recording = _recording(rv3d) and not rt.take_done
    camera = bpy.context.scene.camera if bpy.context.scene else None
    if camera is not None and rv3d.view_perspective == "CAMERA" and (moved or recording):
        # In camera view the camera object is what shows, and Walk/Fly only
        # update it when they move themselves: keep it with the view.
        _sync_camera(camera, rv3d)
    if recording:
        _record(rt, rv3d, now)


def _update_walk(rt, wm):
    """Follow Blender's Walk/Fly: show it as the mode while it runs, and go
    back to Orbit or Pan when it ends."""
    running = _walk_running()
    if running:
        if rt.walk is None:
            rt.take_done = False
            rt.take_pending = wm.pilotnav_record
        rt.walk = running
        rt.launching = False
        if wm.pilotnav_mode != running:
            wm.pilotnav_mode = running
    elif rt.walk is not None or rt.launching:
        if rt.take_playback:
            _end_take(rt)
        rt.walk = None
        rt.launching = False
        rt.take_pending = False
        rt.take_done = False
        rt.rise_glide.reset()
        rt.rec_frame = None
        wm.pilotnav_mode = rt.base_mode
    elif wm.pilotnav_mode not in nav.WALK_MODES:
        rt.base_mode = rt.mode_before_pan or wm.pilotnav_mode


def _tick():
    rt = _runtime
    if rt is None:
        return None
    try:
        interval = _step(rt)
        rt.error = None
        return interval
    except Exception as e:  # a timer that raises is dropped by Blender: never let that happen
        if rt.error is None:
            traceback.print_exc()
        rt.error = f"{type(e).__name__}: {e}"
        return 0.5


def _step(rt):
    now = time.perf_counter()
    dt = min(now - rt.last, 0.1)
    rt.last = now
    p = _prefs()
    wm = bpy.context.window_manager

    if hasattr(rt.source, "configure"):
        mapping = tuple(getattr(p, pref) for pref, _label, _key in BUTTON_FUNCTIONS)
        if mapping != rt.button_map:
            rt.source.configure(**{key: getattr(p, pref) for pref, _label, key in BUTTON_FUNCTIONS})
            rt.button_map = mapping

    s = rt.source.poll()
    zoom, roll, mode = s.take_deltas()
    frames = s.take_frames()
    actions = s.take_actions()
    if rt.assigning:
        # Waiting for "press the button to assign": that press shouldn't act.
        mode = None
        actions = [a for a in actions if a == "OK_DOWN"]
    muter = rt.menu_muter
    if muter is not None:
        if "OK_DOWN" in actions:
            muter.ok_pressed()
        muter.mode = p.pc_menu
        try:
            muter.update()
        except OSError as e:  # never let a window call stop navigation
            print(f"PilotNav: PilotController menu: {e}")
            rt.menu_muter = None

    if now - rt._rate_t >= 1.0:
        rt.rate = (s.packets - rt._rate_packets) / (now - rt._rate_t)
        rt._rate_packets, rt._rate_t = s.packets, now

    # The Pilot Pro drives whatever program is in front; only Blender's own
    # turn moves Blender. Input that arrives meanwhile is dropped, not saved.
    rt.in_front = not p.only_in_front or focus.blender_in_front()
    if not rt.in_front:
        rt.smoother.reset()
        rt.zoom_glide.pending = rt.roll_glide.pending = 0.0
        rt.shaped = (0.0, 0.0)
        return 1.0 / 30.0

    if p.swap_knobs:
        zoom, roll = roll, zoom
    _update_walk(rt, wm)
    if rt.walk or rt.launching:
        mode = None  # no switching modes in the middle of Walk/Fly
    if mode in nav.MODES:
        # Holding OK pans; letting go returns to the mode you were in.
        if mode == nav.PAN and wm.pilotnav_mode != nav.PAN:
            rt.mode_before_pan = wm.pilotnav_mode
            wm.pilotnav_mode = nav.PAN
        elif mode != nav.PAN and rt.mode_before_pan is not None:
            wm.pilotnav_mode = rt.mode_before_pan
            rt.mode_before_pan = None
        else:
            wm.pilotnav_mode = mode
    _step_frames(frames, p)
    toggle_sidebar = False
    set_mode = None
    for action in actions:
        if action.startswith("SET_MODE:"):
            set_mode = action[len("SET_MODE:"):]
        elif action.startswith("THEME:"):
            set_mode = getattr(p, "theme_" + action[len("THEME:"):].lower(), "NONE")
        elif action == "TOGGLE_SIDEBAR":
            toggle_sidebar = True
        elif action == "TOGGLE_STYLE":
            p.style = nav.CAMERA_STYLE if p.style == nav.OBJECT_STYLE else nav.OBJECT_STYLE
            rt.last_ui = 0.0  # show the new style in the panel right away

    x = -s.x if p.invert_x else s.x
    y = -s.y if p.invert_y else s.y
    sx, sy = nav.shape_stick(x, y, p.deadzone, p.curve)
    sx, sy = rt.smoother.update(sx, sy, dt, p.smoothing)
    rt.shaped = (sx, sy)

    win, area = _target_area(rt)
    if area is None:
        return 1.0 / p.nav_fps
    if set_mode:
        _set_mode(set_mode, win, area)
    if toggle_sidebar:
        # Same as pressing N over the viewport.
        space = area.spaces.active
        space.show_region_ui = not space.show_region_ui
    if (wm.pilotnav_mode in nav.WALK_MODES and rt.walk is None and not rt.launching
            and not focus.mouse_button_down()):
        # Walk or Fly was picked: hand the view to Blender's own navigation.
        # Not while the click that picked it is still held: Walk/Fly would
        # take its release as "finish".
        if rt.launch_at is None:
            # First move the mouse off the button that picked it, to the
            # middle of the view: Walk/Fly grab the mouse at once, so Blender
            # would never see it leave and the button's tooltip would pop up
            # and stay up the whole time.
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            if region is not None:
                win.cursor_warp(region.x + region.width // 2, region.y + region.height // 2)
            rt.launch_at = now + LAUNCH_DELAY
        elif now >= rt.launch_at:
            rt.launch_at = None
            rt.notice = _prepare_take(area) if wm.pilotnav_record else None
            if rt.notice is None and _launch_walk(wm.pilotnav_mode, win, area):
                rt.launching = True
                rt.walk_speed = 1.0
            else:
                wm.pilotnav_mode = rt.base_mode
    elif wm.pilotnav_mode not in nav.WALK_MODES:
        rt.launch_at = None
    if rt.walk:
        rt.walk_target = (win, area)
        if rt.take_pending:
            rt.take_pending = False
            if area.spaces.active.region_3d.view_perspective == "CAMERA" and not _playing():
                _anim_op(rt, "animation_play")
                rt.take_playback = True
        # Large knob rises and sinks, small knob sets the speed.
        rt.rise_glide.add(zoom * WALK_RISE_STEP)
        if roll:
            rt.walk_speed = min(20.0, max(0.05, rt.walk_speed * WALK_SPEED_STEP ** roll))
            rt.speed_changed = now
        # Step once per frame Blender draws, by exactly that frame's time:
        # Walk/Fly redraw on their own clock, and steps on PilotNav's clock
        # landed unevenly between frames, which flickered at high speed.
        frame_dt = 0.0
        if rt.draw_n != rt.walk_drawn:
            gap = rt.draw_t - rt.prev_draw_t
            frame_dt = gap if 0.0 < gap <= 0.1 else 1.0 / p.nav_fps
            rt.walk_drawn, rt.prev_draw_t = rt.draw_n, rt.draw_t
        rise = rt.rise_glide.take(frame_dt)
        # Pushing the stick away from you goes forward (checked on the device).
        _walk_step(rt, area, sx, -sy, rise, frame_dt, now, p)
        busy = sx or sy or rt.rise_glide.busy
        flash = now - rt.speed_changed < SPEED_FLASH
        if (busy or flash != rt.flash_shown) and now - rt.draw_t >= 1.0 / p.nav_fps:
            rt.flash_shown = flash
            area.tag_redraw()  # ask for the next frame (no faster than Navigation FPS)
        sx = sy = zoom = roll = 0.0
    rt.zoom_glide.add(zoom * p.dial_zoom_step)
    rt.roll_glide.add(roll * p.dial_roll_step)
    zoom = rt.zoom_glide.take(dt, p.dial_smoothing)
    roll = rt.roll_glide.take(dt, p.dial_smoothing)
    moving = sx != 0.0 or sy != 0.0 or zoom or roll
    if moving:
        if _move_view(area, wm.pilotnav_mode, sx, sy, zoom, roll, p, dt):
            _record(rt, area.spaces.active.region_3d, now)
        area.tag_redraw()
    elif now - rt.last_ui >= UI_REFRESH:
        # Keep the status panel live, but only redraw the sidebar, and only
        # when what it shows changed. Redrawing the whole area here would
        # re-render a heavy sculpt ten times a second while nothing moves.
        rt.last_ui = now
        status = (s.connected, getattr(rt.source, "label", None),
                  getattr(rt.source, "battery", None), p.style, wm.pilotnav_mode,
                  rt.error, rt.in_front, p.show_diagnostics, rt.walk,
                  round(rt.walk_speed, 2), now < rt.recording_until, rt.notice,
                  wm.pilotnav_record, now - rt.speed_changed < SPEED_FLASH)
        if p.show_diagnostics:
            status += (round(rt.rate), round(s.x, 2), round(s.y, 2))
        if status != rt.last_status:
            rt.last_status = status
            for region in area.regions:
                if region.type == "UI":
                    region.tag_redraw()
    return WALK_TICK if rt.walk else 1.0 / p.nav_fps


def _navigate(view, mode, sx, sy, zoom, roll, p, dt):
    nav.apply(view, mode, sx, sy, p, dt)
    if zoom:
        nav.dolly(view, zoom, 1.0, 1.0)
    if roll:
        nav.roll(view, roll)


def _move_view(area, mode, sx, sy, zoom, roll, p, dt):
    """Returns True when it moved the camera object (Lock Camera to View)."""
    space = area.spaces.active
    rv3d = space.region_3d
    camera = bpy.context.scene.camera if bpy.context.scene else None
    if rv3d.view_perspective == "CAMERA" and space.lock_camera and camera is not None:
        _move_camera(camera, rv3d, mode, sx, sy, zoom, roll, p, dt)
        return True
    _prepare_view(rv3d, mode)
    _navigate(rv3d, mode, sx, sy, zoom, roll, p, dt)
    return False


def _move_camera(camera, rv3d, mode, sx, sy, zoom, roll, p, dt):
    """'Lock Camera to View' is on: fly the camera itself, around a pivot the
    view's distance in front of it, instead of leaving the camera view."""
    loc, rot, scale = camera.matrix_world.decompose()
    dist = max(rv3d.view_distance, 1e-3)
    view = SimpleNamespace(view_rotation=rot, view_distance=dist,
                           view_location=loc + rot @ Vector((0.0, 0.0, -dist)))
    _navigate(view, mode, sx, sy, zoom, roll, p, dt)
    eye = view.view_location + view.view_rotation @ Vector((0.0, 0.0, view.view_distance))
    _place_camera(camera, Matrix.LocRotScale(eye, view.view_rotation, scale))
    rv3d.view_distance = view.view_distance


def start():
    global _runtime
    stop()
    _runtime = Runtime(_prefs())
    wm = bpy.context.window_manager
    if wm.pilotnav_mode in nav.WALK_MODES:  # never start Walk/Fly by itself
        wm.pilotnav_mode = nav.ORBIT
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=TICK, persistent=True)
    if _on_frame_change not in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.append(_on_frame_change)
    _runtime.draw_handle = bpy.types.SpaceView3D.draw_handler_add(_on_draw, (), "WINDOW", "POST_PIXEL")


def stop():
    global _runtime
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    if _on_frame_change in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.remove(_on_frame_change)
    if _runtime is not None:
        if _runtime.draw_handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(_runtime.draw_handle, "WINDOW")
        _runtime.close()
        _runtime = None


def _restart_if_running(self, context):
    if _runtime is not None:
        try:
            start()
        except OSError as e:
            stop()
            print(f"PilotNav: could not restart: {e}")


class PILOTNAV_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    source: EnumProperty(
        name="Source",
        items=(
            ("DEVICE", "Pilot Pro", "Read the Pilot Pro directly, " + _LINKS),
            ("UDP", "UDP", "Receive stick data from another program, such as the standalone bridge"),
            ("SIMULATED", "Simulated", "Built-in demo motion, no hardware needed"),
        ),
        default="DEVICE",
        update=_restart_if_running,
    )
    port: IntProperty(
        name="UDP Port", default=52790, min=1024, max=65535, update=_restart_if_running
    )
    autostart: BoolProperty(
        name="Start Automatically",
        description="Start listening when Blender opens",
        default=True,
    )
    only_in_front: BoolProperty(
        name="Only When Blender Is Active",
        description="Ignore the Pilot Pro while another program is in front, since it drives "
                    "that program then. Turn off to steer Blender from the background",
        default=True,
    )
    deadzone: FloatProperty(
        name="Dead Zone",
        description="Stick travel ignored around center",
        default=0.08, min=0.0, max=0.6, subtype="FACTOR",
    )
    curve: FloatProperty(
        name="Response Curve",
        description="1 is linear; higher gives finer control near center",
        default=1.8, min=1.0, max=4.0,
    )
    smoothing: FloatProperty(
        name="Smoothing",
        description="Time constant of the motion filter (0 disables it)",
        default=0.06, min=0.0, max=0.5, subtype="TIME_ABSOLUTE", unit="TIME_ABSOLUTE",
    )
    orbit_speed: FloatProperty(
        name="Orbit Speed",
        description="Rotation per second at full tilt",
        default=2.6, min=0.1, max=12.0, subtype="ANGLE", unit="ROTATION",
    )
    pan_speed: FloatProperty(
        name="Pan Speed",
        description="View widths per second at full tilt",
        default=0.8, min=0.05, max=5.0,
    )
    zoom_speed: FloatProperty(
        name="Zoom Speed",
        description="Zoom rate at full tilt (higher is faster)",
        default=1.5, min=0.1, max=6.0,
    )
    dial_zoom_step: FloatProperty(
        name="Dial Zoom Step", default=0.08, min=0.005, max=0.5,
    )
    dial_roll_step: FloatProperty(
        name="Dial Roll Step", default=0.0436, min=0.001, max=0.5,
        subtype="ANGLE", unit="ROTATION",
    )
    swap_knobs: BoolProperty(
        name="Swap Knobs",
        description="Small knob zooms, large knob rolls",
        default=False,
    )
    btn_pan: IntProperty(name="Hold to Pan", default=STICK_OK, min=0)
    btn_sidebar: IntProperty(name="Sidebar", default=SMALL_KNOB_PRESS, min=0)
    btn_style: IntProperty(name="Object / Camera", default=JOYSTICK_PRESS, min=0)
    theme_a: EnumProperty(name="A", items=THEME_MODE_ITEMS, default="OBJECT",
                          description="Mode to enter when theme button A is double-clicked")
    theme_b: EnumProperty(name="B", items=THEME_MODE_ITEMS, default="EDIT",
                          description="Mode to enter when theme button B is double-clicked")
    theme_c: EnumProperty(name="C", items=THEME_MODE_ITEMS, default="SCULPT",
                          description="Mode to enter when theme button C is double-clicked")
    theme_d: EnumProperty(name="D", items=THEME_MODE_ITEMS, default="TEXTURE_PAINT",
                          description="Mode to enter when theme button D is double-clicked")
    dial_frame_step: IntProperty(
        name="Dial Frame Step",
        description="Frames moved per click of the big dial (ignored in Sculpt Mode)",
        default=1, min=1, max=100,
    )
    pc_menu: EnumProperty(
        name="OK Menu",
        description="The menu PilotController opens or closes on each short tap of the stick's "
                    "OK button, which gets in the way of holding OK to pan",
        items=(
            (pc_menu.HIDDEN, "Hidden", "Never show it while Blender is in front"),
            (pc_menu.ORIGINAL, "Original", "Leave it to PilotController: each short tap on OK opens or closes it"),
        ),
        default=pc_menu.HIDDEN,
    )
    show_advanced: BoolProperty(
        name="Show UDP Input",
        description="Offer the UDP source, for developers connecting other programs or controllers",
        default=False,
    )
    show_diagnostics: BoolProperty(
        name="Show Diagnostics",
        description="Show the report rate and the raw stick position in the PilotNav panel, "
                    "to check the connection or tune the dead zone",
        default=False,
    )
    nav_fps: IntProperty(
        name="Navigation FPS",
        description="How many times a second PilotNav moves and redraws the view. "
                    "Lower it (30 or less) if heavy scenes make the GPU run hot; "
                    "the motion keeps the same speed",
        default=60, min=10, max=120,
    )
    dial_smoothing: FloatProperty(
        name="Dial Smoothing",
        description="How long dial zoom and roll take to glide in, in seconds (0 = instant steps)",
        default=0.12, min=0.0, max=0.6, subtype="TIME_ABSOLUTE", unit="TIME_ABSOLUTE",
    )
    invert_x: BoolProperty(name="Invert X", default=False)
    invert_y: BoolProperty(name="Invert Y", default=False)
    style: EnumProperty(
        name="Navigation Style",
        items=(
            (nav.OBJECT_STYLE, "Object", "You hold the scene: it moves the way you push (3Dconnexion default)"),
            (nav.CAMERA_STYLE, "Camera", "You move the viewpoint: everything reverses"),
        ),
        default=nav.OBJECT_STYLE,
    )

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        col = layout.column(heading="Input")
        _draw_main(col, self)
        col.prop(self, "autostart")
        col.prop(self, "only_in_front")
        layout.prop(self, "style")
        _draw_feel(layout, self)
        col = layout.column(heading="Theme Buttons")
        col.label(text="Double-clicking A–D switches PilotController's sub-theme and, with this, Blender's mode:")
        for key in "abcd":
            col.prop(self, "theme_" + key)
        col = layout.column(heading="Advanced")
        col.prop(self, "show_diagnostics")
        col.prop(self, "show_advanced")
        if self.show_advanced:
            col.label(text="UDP lets another program drive PilotNav, e.g. a script for a different controller.")
            col.prop(self, "port")


def _draw_choice(layout, p, prop, label, items):
    """A row of buttons, one per option, with the label on the left: laid out
    like a property-split row, but with each name inside its button (property
    split would pull the names out of the buttons)."""
    split = layout.row().split(factor=0.4)
    left = split.row()
    left.alignment = "RIGHT"
    left.label(text=label)
    buttons = split.row(align=True)
    buttons.use_property_split = False
    for item in items:
        buttons.prop_enum(p, prop, item)


def _draw_source(layout, p):
    """Pilot Pro and Simulated for everyone; UDP only when Advanced is on,
    or when it is already selected so it can be switched back."""
    items = ["DEVICE", "SIMULATED"]
    if p.show_advanced or p.source == "UDP":
        items.append("UDP")
    _draw_choice(layout, p, "source", "Input", items)


def _draw_main(layout, p):
    _draw_source(layout, p)
    if sys.platform == "win32":
        _draw_choice(layout, p, "pc_menu", "OK Menu", [pc_menu.HIDDEN, pc_menu.ORIGINAL])


def _draw_buttons(layout, p):
    assigning = _runtime.assigning if _runtime is not None else None
    for pref, label, _key in BUTTON_FUNCTIONS:
        split = layout.row().split(factor=0.4)
        left = split.row()
        left.alignment = "RIGHT"
        left.label(text=label)
        row = split.row(align=True)
        if assigning == pref:
            row.label(text="Press a Pilot Pro button…", icon="HAND")
        else:
            row.label(text=button_name(getattr(p, pref)))
        op = row.operator("pilotnav.assign_button", text="Assign")
        op.function, op.clear = pref, False
        op = row.operator("pilotnav.assign_button", text="", icon="X")
        op.function, op.clear = pref, True


def _draw_feel(layout, p):
    col = layout.column(heading="Feel")
    col.prop(p, "nav_fps")
    col.prop(p, "deadzone")
    col.prop(p, "curve")
    col.prop(p, "smoothing")
    col = layout.column(heading="Speed")
    col.prop(p, "orbit_speed")
    col.prop(p, "pan_speed")
    col.prop(p, "zoom_speed")
    col.prop(p, "dial_zoom_step")
    col.prop(p, "dial_roll_step")
    col.prop(p, "dial_smoothing")
    col.prop(p, "dial_frame_step")
    col = layout.column(heading="Knobs")
    col.prop(p, "swap_knobs", text="Small Zooms, Large Rolls")
    col = layout.column(heading="Invert")
    col.prop(p, "invert_x", text="X")
    col.prop(p, "invert_y", text="Y")
    col = layout.column(heading="Buttons")
    _draw_buttons(col, p)


class PILOTNAV_OT_toggle(bpy.types.Operator):
    bl_idname = "pilotnav.toggle"
    bl_label = "Start/Stop PilotNav"
    bl_description = "Start or stop listening for joystick input"

    def execute(self, context):
        if _runtime is not None:
            stop()
            self.report({"INFO"}, "PilotNav stopped")
            return {"FINISHED"}
        try:
            start()
        except OSError as e:
            self.report({"ERROR"}, f"PilotNav could not open port {_prefs().port}: {e}")
            return {"CANCELLED"}
        self.report({"INFO"}, "PilotNav running")
        return {"FINISHED"}


class PILOTNAV_OT_cycle_mode(bpy.types.Operator):
    bl_idname = "pilotnav.cycle_mode"
    bl_label = "Cycle PilotNav Mode"
    bl_description = "Switch Orbit → Pan → Walk → Fly (bind this to a Pilot Pro button)"

    def execute(self, context):
        wm = context.window_manager
        i = nav.MODES.index(wm.pilotnav_mode)
        wm.pilotnav_mode = nav.MODES[(i + 1) % len(nav.MODES)]
        return {"FINISHED"}


class PILOTNAV_OT_set_mode(bpy.types.Operator):
    bl_idname = "pilotnav.set_mode"
    bl_label = "Set PilotNav Mode"

    mode: EnumProperty(items=MODE_ITEMS)

    def execute(self, context):
        context.window_manager.pilotnav_mode = self.mode
        return {"FINISHED"}


class PILOTNAV_OT_assign_button(bpy.types.Operator):
    bl_idname = "pilotnav.assign_button"
    bl_label = "Assign Pilot Pro Button"
    bl_description = "Press this, then the Pilot Pro button you want for this function (Esc cancels)"

    function: EnumProperty(items=[(pref, label, "") for pref, label, _key in BUTTON_FUNCTIONS])
    # SKIP_SAVE: Blender remembers operator settings between uses, so without
    # it one click on X would turn every later "Assign" into a clear.
    clear: BoolProperty(name="Clear", description="Leave this function without a button",
                        options={"SKIP_SAVE"})

    TIMEOUT = 10.0

    def invoke(self, context, event):
        p = _prefs()
        if self.clear:
            setattr(p, self.function, 0)
            return {"FINISHED"}
        rt = _runtime
        if rt is None or not hasattr(rt.source, "last_press"):
            self.report({"WARNING"}, "Start PilotNav with Input set to Pilot Pro first")
            return {"CANCELLED"}
        self._start = rt.source.last_press()[0]
        self._t0 = time.perf_counter()
        rt.assigning = self.function
        self._timer = context.window_manager.event_timer_add(0.05, window=context.window)
        context.window_manager.modal_handler_add(self)
        _redraw_sidebars()
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        rt = _runtime
        if event.type in {"ESC", "RIGHTMOUSE"} or rt is None or rt.assigning != self.function:
            return self._finish(context, None)
        if event.type == "TIMER":
            count, mask = rt.source.last_press()
            if count != self._start and mask:
                return self._finish(context, mask)
            if time.perf_counter() - self._t0 > self.TIMEOUT:
                self.report({"INFO"}, "No button pressed")
                return self._finish(context, None)
        return {"PASS_THROUGH"}

    def _finish(self, context, mask):
        context.window_manager.event_timer_remove(self._timer)
        if _runtime is not None:
            _runtime.assigning = None
        if mask:
            p = _prefs()
            for pref, label, _key in BUTTON_FUNCTIONS:  # one button, one function
                if pref != self.function and getattr(p, pref) == mask:
                    setattr(p, pref, 0)
                    self.report({"INFO"}, f"{button_name(mask)} no longer does {label}")
            setattr(p, self.function, mask)
        _redraw_sidebars()
        return {"FINISHED"} if mask else {"CANCELLED"}


def _redraw_sidebars():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                for region in area.regions:
                    if region.type == "UI":
                        region.tag_redraw()


class PILOTNAV_OT_level_view(bpy.types.Operator):
    bl_idname = "pilotnav.level_view"
    bl_label = "Level View"
    bl_description = "Remove any roll so the horizon is level again"

    def execute(self, context):
        win, area = (context.window, context.area) if context.area and context.area.type == "VIEW_3D" else _target_area(_runtime)
        if area is None:
            return {"CANCELLED"}
        nav.level(area.spaces.active.region_3d)
        area.tag_redraw()
        return {"FINISHED"}


class PILOTNAV_PT_panel(bpy.types.Panel):
    bl_label = "PilotNav"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PilotNav"

    def draw(self, context):
        layout = self.layout
        p = _prefs()
        running = _runtime is not None
        row = layout.row()
        row.scale_y = 1.4
        row.operator(
            "pilotnav.toggle",
            text="Stop" if running else "Start",
            icon="PAUSE" if running else "PLAY",
            depress=running,
        )
        wm = context.window_manager
        recording = running and time.perf_counter() < _runtime.recording_until
        row = layout.row()
        row.prop(wm, "pilotnav_mode", expand=True)
        # Like Blender's own Auto Keying button: red center when armed, the
        # whole button red while a take is recording.
        rec = row.row()
        rec.alert = recording
        rec.prop(wm, "pilotnav_record", text="", toggle=True,
                 icon="RECORD_ON" if wm.pilotnav_record else "RECORD_OFF")
        # Also switched by pressing the whole joystick on the Pilot Pro.
        row = layout.row()
        row.prop(p, "style", expand=True)
        row.operator("pilotnav.level_view", text="", icon="ORIENTATION_VIEW")

        box = layout.box()
        if not running:
            box.label(text="Stopped", icon="RADIOBUT_OFF")
        else:
            s = _runtime.source.state
            src = _runtime.source
            diag = p.show_diagnostics
            hz = f" · {_runtime.rate:.0f} Hz" if diag else ""
            if isinstance(src, DeviceSource):
                if s.connected:
                    text, low = _battery(src.battery)
                    box.label(text=f"Pilot Pro · {src.label}{hz}{text}",
                              icon="ERROR" if low else "LINKED")
                else:
                    box.label(text=f"Looking for the Pilot Pro ({_LINKS_SHORT})…", icon="UNLINKED")
                    if src.error:
                        box.label(text=src.error, icon="ERROR")
            elif s.connected:
                box.label(text=f"Receiving{hz}", icon="LINKED")
            else:
                box.label(text=f"Waiting for data on :{p.port}", icon="UNLINKED")
            if _runtime.walk:
                box.label(text=f"{_runtime.walk.title()} · click to finish",
                          icon="ARMATURE_DATA" if _runtime.walk == nav.WALK else "FORCE_WIND")
                row = box.row()
                row.scale_y = 1.4
                row.alert = time.perf_counter() - _runtime.speed_changed < SPEED_FLASH
                row.label(text=f"Speed ×{_runtime.walk_speed:.2g}  (small knob)", icon="SORTTIME")
            if recording:
                row = box.row()
                row.alert = True
                row.label(text=f"Recording the camera · frame {context.scene.frame_current}", icon="RECORD_ON")
            elif context.window_manager.pilotnav_record and not _runtime.walk:
                box.label(text="Rec armed: Walk or Fly records a camera take", icon="REC")
            if _runtime.notice:
                box.label(text=_runtime.notice, icon="ERROR")
            if diag:
                sx, sy = _runtime.shaped
                box.label(text=f"Stick  {s.x:+.2f}  {s.y:+.2f}   →  {sx:+.2f}  {sy:+.2f}")
            if _runtime.error:
                box.label(text=_runtime.error, icon="ERROR")
            elif not _runtime.in_front:
                box.label(text="Paused while another program is in front", icon="PAUSE")

        layout.use_property_split = True
        layout.use_property_decorate = False
        _draw_main(layout, p)


BATTERY_LOW = 15


def _battery(pct):
    """Suffix for the connection line, and whether the battery is low. The
    device reports it every ~10 s, so it shows up shortly after connecting."""
    if pct is None:
        return "", False
    return f" · Battery {pct}%", pct <= BATTERY_LOW


class PILOTNAV_PT_settings(bpy.types.Panel):
    bl_label = "Settings"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PilotNav"
    bl_parent_id = "PILOTNAV_PT_panel"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        _draw_feel(layout, _prefs())


classes = (
    PILOTNAV_Preferences,
    PILOTNAV_OT_toggle,
    PILOTNAV_OT_cycle_mode,
    PILOTNAV_OT_set_mode,
    PILOTNAV_OT_level_view,
    PILOTNAV_OT_assign_button,
    PILOTNAV_PT_panel,
    PILOTNAV_PT_settings,
)


def _autostart():
    try:
        if _prefs().autostart and _runtime is None:
            start()
    except OSError as e:
        print(f"PilotNav: autostart failed: {e}")
    return None


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.WindowManager.pilotnav_mode = EnumProperty(
        name="Mode", items=MODE_ITEMS, default=nav.ORBIT
    )
    bpy.types.WindowManager.pilotnav_record = BoolProperty(
        name="Rec",
        description="Arm recording: picking Walk or Fly then looks through the scene camera, "
                    "plays the animation and keys the camera on every frame, until you finish "
                    "or playback reaches the end. No need for Auto Keying",
        default=False,
    )
    # persistent: opening a .blend at startup would drop the timer.
    bpy.app.timers.register(_autostart, first_interval=0.5, persistent=True)


def unregister():
    stop()
    if bpy.app.timers.is_registered(_autostart):
        bpy.app.timers.unregister(_autostart)
    del bpy.types.WindowManager.pilotnav_mode
    del bpy.types.WindowManager.pilotnav_record
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
