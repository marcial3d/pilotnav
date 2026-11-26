# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless tests. Run with:

    blender -b --factory-startup --python tests/test_headless.py
"""

import json
import math
import os
import socket
import sys
import time
import traceback
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "bridge"))

from mathutils import Quaternion, Vector  # noqa: E402

from pilotnav import navigation as nav  # noqa: E402
from pilotnav.source import STALE_AFTER, UdpSource  # noqa: E402
import pilot_common  # noqa: E402


def fake_view():
    # Blender's default startup view, roughly.
    return SimpleNamespace(
        view_rotation=Quaternion((0.716, 0.439, 0.291, 0.459)).normalized(),
        view_location=Vector((0.0, 0.0, 0.0)),
        view_distance=17.98,
    )


def settings(**kw):
    base = dict(orbit_speed=2.6, pan_speed=0.8, zoom_speed=1.5)
    base.update(kw)
    return SimpleNamespace(**base)


def view_dir(rv3d):
    return rv3d.view_rotation @ Vector((0.0, 0.0, -1.0))


class ShapeStick(unittest.TestCase):
    def test_deadzone_is_silent(self):
        self.assertEqual(nav.shape_stick(0.05, 0.05, 0.08, 1.8), (0.0, 0.0))

    def test_full_tilt_is_unit(self):
        x, y = nav.shape_stick(0.0, 1.0, 0.08, 1.8)
        self.assertAlmostEqual(math.hypot(x, y), 1.0)

    def test_starts_from_zero_at_edge(self):
        x, _ = nav.shape_stick(0.0801, 0.0, 0.08, 1.0)
        self.assertLess(x, 1e-3)

    def test_direction_preserved(self):
        x, y = nav.shape_stick(0.3, -0.4, 0.08, 2.0)
        self.assertAlmostEqual(math.atan2(y, x), math.atan2(-0.4, 0.3))

    def test_monotonic(self):
        vals = [nav.shape_stick(v / 100, 0, 0.08, 1.8)[0] for v in range(101)]
        self.assertEqual(vals, sorted(vals))


class Smoothing(unittest.TestCase):
    def test_converges_and_stops(self):
        s = nav.Smoother()
        for _ in range(60):
            s.update(1.0, 0.0, 1 / 60, 0.06)
        self.assertGreater(s.x, 0.99)
        for _ in range(60):
            x, y = s.update(0.0, 0.0, 1 / 60, 0.06)
        self.assertEqual((x, y), (0.0, 0.0))

    def test_framerate_independent(self):
        a, b = nav.Smoother(), nav.Smoother()
        for _ in range(30):
            a.update(1.0, 0.0, 1 / 30, 0.1)
        for _ in range(120):
            b.update(1.0, 0.0, 1 / 120, 0.1)
        self.assertAlmostEqual(a.x, b.x, places=6)


class DialGlide(unittest.TestCase):
    def test_glides_in_full_amount(self):
        g = nav.Glide()
        g.add(0.08)
        first = g.take(1 / 60, 0.12)
        self.assertGreater(first, 0.0)
        self.assertLess(first, 0.08 * 0.5)  # not a jump
        total = first + sum(g.take(1 / 60, 0.12) for _ in range(120))
        self.assertAlmostEqual(total, 0.08, places=6)
        self.assertEqual(g.take(1 / 60, 0.12), 0.0)

    def test_zero_smoothing_is_instant(self):
        g = nav.Glide()
        g.add(-0.05)
        self.assertEqual(g.take(1 / 60, 0.0), -0.05)


class RiseFlow(unittest.TestCase):
    def test_one_click_moves_its_amount_and_eases_in(self):
        f = nav.Flow()
        f.add(0.1)
        steps = [f.take(1 / 60) for _ in range(300)]
        self.assertAlmostEqual(sum(steps), 0.1, places=3)
        self.assertLess(steps[0], steps[5])  # starts gently, no jump
        self.assertFalse(f.busy)

    def test_steady_turning_gives_steady_speed(self):
        f = nav.Flow()
        speeds = []
        for i in range(240):  # 8 clicks a second, 60 fps
            if i % 7 == 0:
                f.add(0.1)
            speeds.append(f.take(1 / 60) * 60)
        tail = speeds[120:]
        mean = sum(tail) / len(tail)
        self.assertLess((max(tail) - min(tail)) / mean, 0.25)  # no tack-tack


class Level(unittest.TestCase):
    def test_level_removes_roll_keeps_direction(self):
        rv = fake_view()
        nav.roll(rv, 0.4)
        before = view_dir(rv)
        nav.level(rv)
        right = rv.view_rotation @ Vector((1.0, 0.0, 0.0))
        self.assertAlmostEqual(right.z, 0.0, places=5)
        self.assertAlmostEqual((view_dir(rv) - before).length, 0.0, places=5)


class Orbit(unittest.TestCase):
    def test_yaw_about_world_z(self):
        rv = fake_view()
        d0 = view_dir(rv)
        nav.orbit(rv, 1.0, 0.0, 1.0, 0.5)  # 0.5 rad
        d1 = view_dir(rv)
        self.assertAlmostEqual(d0.z, d1.z, places=5)  # elevation unchanged
        a0 = math.atan2(d0.y, d0.x)
        a1 = math.atan2(d1.y, d1.x)
        self.assertAlmostEqual(abs((a1 - a0 + math.pi) % (2 * math.pi) - math.pi), 0.5, places=4)

    def test_pitch_keeps_horizon_level(self):
        # Turntable orbit never introduces roll: the view's right vector
        # keeps the same height no matter how much we yaw and pitch.
        rv = fake_view()
        z0 = (rv.view_rotation @ Vector((1.0, 0.0, 0.0))).z
        for _ in range(100):
            nav.orbit(rv, 0.3, 0.7, 2.6, 1 / 60)
        right = rv.view_rotation @ Vector((1.0, 0.0, 0.0))
        self.assertAlmostEqual(right.z, z0, places=5)

    def test_pivot_and_distance_untouched(self):
        rv = fake_view()
        nav.orbit(rv, 0.5, 0.5, 2.6, 0.2)
        self.assertEqual(rv.view_location, Vector((0, 0, 0)))
        self.assertAlmostEqual(rv.view_distance, 17.98)


class PanDolly(unittest.TestCase):
    def test_pan_moves_in_view_plane(self):
        rv = fake_view()
        nav.pan(rv, 1.0, 0.0, 0.8, 0.5)
        off = rv.view_location
        self.assertAlmostEqual(off.length, 0.8 * 0.5 * 17.98, places=4)
        self.assertAlmostEqual(off.dot(view_dir(rv)), 0.0, places=5)

    def test_pan_right_moves_along_view_right(self):
        rv = fake_view()
        nav.pan(rv, 1.0, 0.0, 0.8, 0.1)
        right = rv.view_rotation @ Vector((1, 0, 0))
        self.assertGreater(rv.view_location.dot(right), 0)

    def test_dolly_in_and_out(self):
        rv = fake_view()
        nav.dolly(rv, 1.0, 1.5, 1.0)
        self.assertAlmostEqual(rv.view_distance, 17.98 * math.exp(-1.5), places=4)
        nav.dolly(rv, -1.0, 1.5, 1.0)
        self.assertAlmostEqual(rv.view_distance, 17.98, places=4)

    def test_dolly_never_reaches_zero(self):
        rv = fake_view()
        for _ in range(10000):
            nav.dolly(rv, 1.0, 6.0, 0.1)
        self.assertGreater(rv.view_distance, 0.0)

    def test_apply_idle_does_nothing(self):
        rv = fake_view()
        before = rv.view_rotation.copy()
        self.assertFalse(nav.apply(rv, nav.ORBIT, 0.0, 0.0, settings(), 1 / 60))
        self.assertEqual(rv.view_rotation, before)

    def test_object_style_flips_vertical_for_pan_and_orbit(self):
        # Confirmed on hardware: with the object style the scene follows the
        # push, so pan reverses the raw (viewpoint) helper on both axes, orbit
        # left/right is unchanged and orbit up/down is reversed.
        a = fake_view()
        nav.apply(a, nav.PAN, 0.3, 0.5, settings(), 0.1)
        b = fake_view()
        nav.pan(b, -0.3, 0.5, 0.8, 0.1)
        self.assertTrue((a.view_location - b.view_location).length < 1e-6)
        c = fake_view()
        nav.apply(c, nav.ORBIT, 0.3, 0.5, settings(), 0.1)
        d = fake_view()
        nav.orbit(d, 0.3, -0.5, 2.6, 0.1)
        self.assertAlmostEqual(c.view_rotation.rotation_difference(d.view_rotation).angle, 0.0, places=6)

    def test_camera_style_reverses_everything(self):
        a = fake_view()
        nav.apply(a, nav.PAN, 0.3, 0.5, settings(), 0.1)
        b = fake_view()
        nav.apply(b, nav.PAN, 0.3, 0.5, settings(style=nav.CAMERA_STYLE), 0.1)
        self.assertTrue((a.view_location + b.view_location).length < 1e-6)
        c = fake_view()
        nav.apply(c, nav.ORBIT, 0.3, 0.5, settings(style=nav.CAMERA_STYLE), 0.1)
        d = fake_view()
        nav.orbit(d, -0.3, 0.5, 2.6, 0.1)
        self.assertAlmostEqual(c.view_rotation.rotation_difference(d.view_rotation).angle, 0.0, places=6)

    def test_walk_modes_leave_the_view_to_blender(self):
        rv = fake_view()
        rot = rv.view_rotation.copy()
        for mode in nav.WALK_MODES:
            self.assertFalse(nav.apply(rv, mode, 0.5, 1.0, settings(), 0.2))
        self.assertEqual(rv.view_rotation, rot)

    def test_walk_stays_level_fly_follows_the_view(self):
        # Looking 30 degrees down, toward +Y.
        rot = Quaternion((1, 0, 0), math.radians(60))
        walk = nav.walk_offset(rot, 0.0, 1.0, 2.0)
        self.assertAlmostEqual(walk.z, 0.0)
        self.assertAlmostEqual(walk.length, 2.0, places=5)
        self.assertGreater(walk.y, 1.99)
        fly = nav.walk_offset(rot, 0.0, 1.0, 2.0, fly=True)
        self.assertAlmostEqual(fly.length, 2.0, places=5)
        self.assertAlmostEqual(math.degrees(math.atan2(-fly.z, fly.y)), 30.0, places=4)
        # Right strafes right, level in both.
        right = nav.walk_offset(rot, 1.0, 0.0, 1.0, fly=True)
        self.assertAlmostEqual(right.x, 1.0, places=5)

    def test_walk_looking_straight_down_goes_screen_up(self):
        down = Quaternion()  # identity: looking down -Z, screen up is +Y
        step = nav.walk_offset(down, 0.0, 1.0, 1.0)
        self.assertAlmostEqual(step.y, 1.0, places=5)
        self.assertAlmostEqual(step.z, 0.0)


class Protocol(unittest.TestCase):
    def test_normalize_matches_logged_angles(self):
        # From the log: angle 101.47, x=-28, y=-138 -> pointing mostly up.
        x, y = pilot_common.normalize(-28, -138)
        self.assertAlmostEqual(math.degrees(math.atan2(y, x)), 101.47, delta=0.1)
        self.assertGreater(y, 0)

    def test_normalize_clamps(self):
        x, y = pilot_common.normalize(-1000, 0)
        self.assertAlmostEqual(x, -1.0)

    def test_udp_roundtrip_and_stale(self):
        port = _free_port()
        src = UdpSource(port)
        try:
            tx = pilot_common.Sender(port)
            tx.send(0.5, -0.25, zoom=2, mode="PAN")
            tx.send(0.6, -0.2, zoom=1)
            time.sleep(0.05)
            s = src.poll()
            self.assertTrue(s.connected)
            self.assertAlmostEqual(s.x, 0.6)
            self.assertAlmostEqual(s.y, -0.2)
            self.assertEqual(s.take_deltas(), (3.0, 0.0, "PAN"))
            self.assertEqual(s.take_deltas(), (0.0, 0.0, None))
            tx.send(0.0, 0.0, actions=["TOGGLE_STYLE"])
            time.sleep(0.05)
            self.assertEqual(src.poll().take_actions(), ["TOGGLE_STYLE"])
            self.assertEqual(s.take_actions(), [])
            time.sleep(STALE_AFTER + 0.05)
            s = src.poll()
            self.assertFalse(s.connected)
            self.assertEqual((s.x, s.y), (0.0, 0.0))
        finally:
            tx.close()
            src.close()

    def test_garbage_is_ignored(self):
        port = _free_port()
        src = UdpSource(port)
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.sendto(b"not json", ("127.0.0.1", port))
            sock.sendto(json.dumps({"x": "nan?", "y": 9}).encode(), ("127.0.0.1", port))
            time.sleep(0.05)
            s = src.poll()
            self.assertEqual((s.x, s.y), (0.0, 1.0))
            # Valid JSON of the wrong shape, or with junk numbers, is skipped too.
            for bad in (b"[1, 2]", b'"hi"', b'{"zoom": "abc"}', b'{"zoom": 1e999, "x": 1e999}'):
                sock.sendto(bad, ("127.0.0.1", port))
            time.sleep(0.05)
            s = src.poll()
            self.assertTrue(math.isfinite(s.zoom) and math.isfinite(s.x))
        finally:
            sock.close()
            src.close()


def report(hexstr):
    return list(bytes.fromhex(hexstr.replace(" ", "")))


class DeviceDecoding(unittest.TestCase):
    """Reports captured from a real Pilot Pro (USB and Bluetooth)."""

    def setUp(self):
        from pilotnav import pilot_device

        self.dev = pilot_device
        self.c = pilot_device.Controls()

    def test_stick_full_up_is_plus_one(self):
        # raw y = 0xfe01 = -511, which is up on the device
        self.c.handle(report("02 f3 01 01 00 00 01 fe 00 00 00 00"), now=1.0)
        x, y = self.c.stick(now=1.0)
        self.assertAlmostEqual(x, 0.0)
        self.assertAlmostEqual(y, 1.0)

    def test_stick_goes_quiet_means_centered(self):
        self.c.handle(report("02 f3 01 01 f1 01 7d ff 00 00 00 00"), now=1.0)
        self.assertNotEqual(self.c.stick(now=1.1), (0.0, 0.0))
        self.assertEqual(self.c.stick(now=1.0 + self.dev.STICK_TIMEOUT + 0.01), (0.0, 0.0))

    def test_dials_map_to_zoom_and_roll(self):
        self.c.handle(report("02 f3 02 01 01 01 00 00 00 00 00 00"))  # large knob +1
        self.c.handle(report("02 f3 02 02 02 01 00 00 00 00 00 00"))  # small knob -1
        self.c.handle(report("02 f3 02 01 04 01 00 00 00 00 00 00"))  # big dial: left to PilotController
        _, _, zoom, roll, frame, _, _ = self.c.take()
        self.assertEqual((zoom, roll, frame), (1.0, -1.0, 0.0))
        self.assertEqual(self.c.take()[2:5], (0.0, 0.0, 0.0))

    def test_hold_ok_pans_then_returns_to_orbit(self):
        self.c.handle(report("02 f3 03 01 10 00 00 00 00 00 00 00"))
        out = self.c.take()
        self.assertEqual((out[5], out[6]), ("PAN", ["OK_DOWN"]))
        self.c.handle(report("02 f3 03 00 00 00 00 00 00 00 00 00"))
        out = self.c.take()
        self.assertEqual((out[5], out[6]), ("ORBIT", []))

    def test_buttons_send_actions(self):
        # Bluetooth button reports are 10 bytes long.
        self.c.handle(report("02 f3 03 01 00 00 00 01 00 00"))  # small knob press
        self.c.handle(report("02 f3 03 00 00 00 00 00 00 00"))
        self.c.handle(report("02 f3 03 01 20 00 00 00 00 00"))  # whole joystick press
        self.assertEqual(self.c.take()[6], ["TOGGLE_SIDEBAR", "TOGGLE_STYLE"])

    def test_theme_buttons_switch_mode(self):
        # Pressed A, B, C, D in order on the real device.
        for code in ("01", "04", "08", "02"):
            self.c.handle(report(f"02 f3 03 04 {code} 00 00 00 00 00"))
        self.assertEqual(self.c.take()[6], ["THEME:A", "THEME:B", "THEME:C", "THEME:D"])

    def test_counts_presses_for_assigning(self):
        self.c.handle(report("02 f3 03 01 20 00 00 00 00 00"))
        self.c.handle(report("02 f3 03 00 00 00 00 00 00 00"))
        self.assertEqual((self.c.press_count, self.c.last_pressed), (1, 0x20))
        self.assertEqual(self.dev.button_name(0x20), "Joystick Press")
        self.assertEqual(self.dev.button_name(0), "None")

    def test_remapped_buttons(self):
        c = self.dev.Controls(sidebar_button=0x20, style_toggle=0)
        c.handle(report("02 f3 03 01 20 00 00 00 00 00"))
        self.assertEqual(c.take()[6], ["TOGGLE_SIDEBAR"])

    def test_bluetooth_reason_is_the_real_error(self):
        reason = self.dev.ble_available()
        self.assertTrue(reason is None or "pilot_ble" not in reason, reason)

    def test_heartbeat_and_garbage(self):
        self.assertIn("battery 100%", self.c.handle(report("02 f2 01 64 00 64 00 00 00 00")))
        self.assertIsNone(self.c.handle(report("01 02 03")))
        self.assertEqual(self.c.battery, 100)

    def test_battery_keeps_last_sane_value(self):
        self.c.handle(report("02 f2 01 05 01 4b 00 00 00 00"))
        self.c.handle(report("02 f2 01 06 01 ff 00 00 00 00"))   # not a percentage
        self.assertEqual(self.c.battery, 75)

    def test_battery_line_in_panel(self):
        import pilotnav

        self.assertEqual(pilotnav._battery(None), ("", False))
        self.assertEqual(pilotnav._battery(80), (" · Battery 80%", False))
        self.assertEqual(pilotnav._battery(10), (" · Battery 10%", True))


class FakeWindows:
    """Stand-in for pc_menu.Win32Backend."""

    def __init__(self):
        self.windows = {1: False, 2: False}  # hwnd -> visible (1 = menu, 2 = toast)
        self.focused = True
        self.transparent = set()

    def candidates(self):
        return list(self.windows)

    def is_window(self, h):
        return h in self.windows

    def is_visible(self, h):
        return self.windows[h]

    def blender_focused(self):
        return self.focused

    def repair_stuck(self):
        return 0

    def is_muted(self, h):
        return h in self.transparent

    def mute(self, h):
        self.transparent.add(h)
        return True

    def unmute(self, h):
        self.transparent.discard(h)


class PilotControllerMenu(unittest.TestCase):
    def setUp(self):
        from pilotnav import pc_menu

        self.pm = pc_menu
        self.win = FakeWindows()
        self.m = pc_menu.MenuMuter(self.win)

    def press(self, t, show=True):
        self.m.ok_pressed(now=t)
        if show:
            self.win.windows[1] = True
        self.m.update(now=t + 0.05)

    def release(self, t):
        self.win.windows[1] = False
        self.m.update(now=t)

    def test_learns_the_menu_and_hides_it(self):
        self.win.windows[2] = True          # a toast shows with no OK press
        self.m.update(now=10.0)
        self.press(11.0)
        self.assertEqual(self.m.menus, {1})
        self.assertEqual(self.win.transparent, {1})

    def test_restores_when_blender_loses_focus_or_stops(self):
        self.press(1.0)
        self.release(1.2)
        self.win.focused = False
        self.m.update(now=2.0)
        self.assertEqual(self.win.transparent, set())
        self.win.focused = True
        self.m.update(now=3.0)
        self.assertEqual(self.win.transparent, {1})
        self.m.close()
        self.assertEqual(self.win.transparent, set())

    def test_menu_left_open_in_blender_stays_hidden_elsewhere(self):
        self.press(1.0)                      # a short tap: the menu stays open
        self.m.update(now=1.2)
        self.win.focused = False             # switch to another program
        self.m.update(now=2.0)
        self.assertEqual(self.win.transparent, {1})
        self.win.windows[1] = False          # the next tap closes it there
        self.m.update(now=3.0)
        self.assertEqual(self.win.transparent, set())

    def test_mutes_again_if_something_restored_it(self):
        self.press(1.0)
        self.win.transparent.clear()         # e.g. a second Blender repaired it
        self.m.update(now=1.5)
        self.assertEqual(self.win.transparent, {1})

    def test_original_leaves_it_alone(self):
        self.m.mode = self.pm.ORIGINAL
        self.press(1.0)
        self.assertEqual(self.win.transparent, set())


class AddonRegistration(unittest.TestCase):
    def test_register_tick_unregister(self):
        import addon_utils  # noqa: F401
        import bpy
        import pilotnav

        # Register the way Blender would for a legacy-path add-on.
        bpy.context.preferences.addons.new().module = "pilotnav"
        pilotnav.register()
        try:
            self.assertTrue(hasattr(bpy.types.WindowManager, "pilotnav_mode"))
            prefs = bpy.context.preferences.addons["pilotnav"].preferences
            prefs.source = "SIMULATED"
            prefs.only_in_front = False  # no window is in front in background mode
            pilotnav.start()
            self.assertIsNotNone(pilotnav._runtime)
            # Timers don't fire in background mode; drive one tick by hand.
            self.assertEqual(pilotnav._tick(), pilotnav.TICK)
            pilotnav._runtime.source.state.actions.append("TOGGLE_STYLE")
            pilotnav._tick()
            self.assertEqual(prefs.style, "CAMERA")
            # Theme buttons: the mode each one opens comes from the prefs.
            self.assertEqual(prefs.theme_d, "TEXTURE_PAINT")
            cube = bpy.data.objects.get("Cube")
            if cube is not None and pilotnav._target_area()[1] is not None:
                bpy.context.view_layer.objects.active = cube
                pilotnav._runtime.source.state.actions.append("THEME:C")
                pilotnav._tick()
                self.assertEqual(cube.mode, "SCULPT")
                pilotnav._runtime.source.state.actions.append("THEME:A")
                pilotnav._tick()
                self.assertEqual(cube.mode, "OBJECT")
            prefs.theme_a = "NONE"
            pilotnav._runtime.source.state.actions.append("THEME:A")
            self.assertEqual(pilotnav._tick(), pilotnav.TICK)
            # Swapping knobs turns the large knob's zoom ticks into roll.
            rt = pilotnav._runtime
            prefs.swap_knobs = True
            rt.zoom_glide.pending = rt.roll_glide.pending = 0.0
            rt.source.state.zoom = 2
            pilotnav._tick()
            self.assertEqual(rt.zoom_glide.pending, 0.0)
            self.assertNotEqual(rt.roll_glide.pending, 0.0)
            prefs.swap_knobs = False
            # Lower navigation FPS slows the timer, not the motion.
            prefs.nav_fps = 30
            self.assertAlmostEqual(pilotnav._tick(), 1.0 / 30)
            prefs.nav_fps = 60
            rt = pilotnav._runtime
            wm = bpy.context.window_manager
            # Letting go of OK returns to the mode you were in.
            wm.pilotnav_mode = "ORBIT"
            rt.source.state.mode = "PAN"
            pilotnav._tick()
            self.assertEqual(wm.pilotnav_mode, "PAN")
            rt.source.state.mode = "ORBIT"
            pilotnav._tick()
            self.assertEqual(wm.pilotnav_mode, "ORBIT")
            # Walk/Fly: remembers Orbit or Pan, and goes back there when
            # Blender's Walk/Fly ends (or never got going).
            wm.pilotnav_mode = "PAN"
            pilotnav._update_walk(rt, wm)
            self.assertEqual(rt.base_mode, "PAN")
            wm.pilotnav_mode = "WALK"
            rt.launching = True
            pilotnav._update_walk(rt, wm)
            self.assertEqual(wm.pilotnav_mode, "PAN")
            self.assertFalse(rt.launching)
            self.assertIsNone(pilotnav._walk_running())
            wm.pilotnav_mode = "ORBIT"
            # While walking, the stick moves at Blender's walk speed, and the
            # small knob scales it.
            view = fake_view()
            view.view_perspective = "PERSP"
            area = SimpleNamespace(spaces=SimpleNamespace(active=SimpleNamespace(region_3d=view)),
                                   tag_redraw=lambda: None)
            rt.walk, rt.walk_speed = "WALK", 2.0
            start = view.view_location.copy()
            pilotnav._walk_step(rt, area, 0.0, 1.0, 0.0, 0.5, time.perf_counter(), prefs)
            speed = bpy.context.preferences.inputs.walk_navigation.walk_speed
            moved = view.view_location - start
            self.assertAlmostEqual(moved.length, speed * 2.0 * 0.5, places=4)
            self.assertAlmostEqual(moved.z, 0.0)
            pilotnav._walk_step(rt, area, 0.0, 0.0, 0.25, 0.1, time.perf_counter(), prefs)
            self.assertAlmostEqual((view.view_location - start).z, 0.25 * speed * 2.0, places=4)
            rt.walk, rt.walk_speed = None, 1.0
            # Rec: picking Walk/Fly looks through the camera, rewinding a
            # playhead left at the end; no camera, no take.
            scene = bpy.context.scene
            view.view_perspective = "PERSP"
            scene.frame_set(scene.frame_end)
            self.assertIsNone(pilotnav._prepare_take(area))
            self.assertEqual(view.view_perspective, "CAMERA")
            self.assertEqual(scene.frame_current, scene.frame_start)
            cam_obj, scene.camera = scene.camera, None
            self.assertIn("camera", pilotnav._prepare_take(area))
            scene.camera = cam_obj
            # A take ends when playback wraps to the start (not playing in
            # background mode, so drive _end_take's bookkeeping directly).
            rt.take_done, rt.rec_frame = False, 40
            pilotnav._end_take(rt)
            self.assertTrue(rt.take_done)
            self.assertIsNone(rt.rec_frame)
            rt.take_done = False
            # With another program in front, input is dropped.
            prefs.only_in_front = True
            style = prefs.style
            rt.source.state.actions.append("TOGGLE_STYLE")
            self.assertAlmostEqual(pilotnav._tick(), 1.0 / 30)
            self.assertEqual(prefs.style, style)
            self.assertFalse(rt.in_front)
            prefs.only_in_front = False
            # An unexpected error keeps the timer alive and shows in the panel.
            poll = rt.source.poll
            rt.source.poll = lambda: 1 / 0
            self.assertEqual(pilotnav._tick(), 0.5)
            self.assertIn("ZeroDivisionError", rt.error)
            rt.source.poll = poll
            pilotnav._tick()
            self.assertIsNone(rt.error)
            # Lock Camera to View: the camera itself moves.
            cam = bpy.data.objects.get("Camera")
            if cam is not None:
                before = cam.matrix_world.translation.copy()
                view = SimpleNamespace(view_distance=10.0)
                pilotnav._move_camera(cam, view, "ORBIT", 0.5, 0.0, 0.0, 0.0, prefs, 0.1)
                self.assertGreater((cam.matrix_world.translation - before).length, 0.01)
                self.assertAlmostEqual(view.view_distance, 10.0)
            # Big dial steps the timeline.
            scene = bpy.context.scene
            scene.frame_set(10)
            pilotnav._runtime.source.state.frame = 3
            pilotnav._tick()
            self.assertEqual(scene.frame_current, 13)
            # Background mode has no 3D view, so TOGGLE_SIDEBAR must be harmless.
            pilotnav._runtime.source.state.actions.append("TOGGLE_SIDEBAR")
            self.assertEqual(pilotnav._tick(), pilotnav.TICK)
            bpy.ops.pilotnav.cycle_mode()
            self.assertEqual(bpy.context.window_manager.pilotnav_mode, "PAN")
            # Starting never drops you straight into Walk/Fly.
            wm.pilotnav_mode = "FLY"
            pilotnav.start()
            self.assertEqual(wm.pilotnav_mode, "ORBIT")
            pilotnav.stop()
            self.assertIsNone(pilotnav._runtime)
        finally:
            pilotnav.unregister()


class CameraRecording(unittest.TestCase):
    def setUp(self):
        import bpy
        self.bpy = bpy
        self.made = []

    def tearDown(self):
        for obj in self.made:
            self.bpy.data.objects.remove(obj)

    def _empty(self, name):
        obj = self.bpy.data.objects.new(name, None)
        self.bpy.context.scene.collection.objects.link(obj)
        self.made.append(obj)
        return obj

    def test_keys_location_and_the_rotation_in_use(self):
        import pilotnav
        obj = self._empty("PN_Key")
        obj.rotation_mode = "QUATERNION"
        pilotnav._key_object(obj, 7)
        paths = {fc.data_path for fc in _fcurves(obj)}
        self.assertEqual(paths, {"location", "rotation_quaternion"})

    def test_camera_parent_lock_moves_the_root(self):
        from mathutils import Matrix
        import pilotnav
        rig = self._empty("PN_Rig")
        cam = self._empty("PN_Cam")
        cam.parent = rig
        cam.location = (0.0, 0.0, 1.0)
        self.bpy.context.view_layer.update()
        self.assertIs(pilotnav._camera_root(cam), cam)
        cam.use_camera_lock_parent = True
        self.assertIs(pilotnav._camera_root(cam), rig)
        target = Matrix.Translation((5.0, 0.0, 1.0))
        pilotnav._place_camera(cam, target)
        self.bpy.context.view_layer.update()
        self.assertAlmostEqual(rig.matrix_world.translation.x, 5.0, places=5)
        self.assertAlmostEqual((cam.matrix_world.translation - target.translation).length, 0.0, places=5)

    def test_sync_puts_the_camera_at_the_eye(self):
        import pilotnav
        cam = self._empty("PN_Eye")
        view = SimpleNamespace(view_rotation=Quaternion(), view_location=Vector((1.0, 2.0, 3.0)),
                               view_distance=4.0)
        pilotnav._sync_camera(cam, view)
        self.assertAlmostEqual((cam.matrix_world.translation - Vector((1.0, 2.0, 7.0))).length, 0.0, places=5)


def _fcurves(obj):
    """F-curves of an object's action, layered (Blender 5) or not."""
    action = obj.animation_data.action
    if hasattr(action, "fcurves") and len(action.fcurves):
        return list(action.fcurves)
    out = []
    for layer in getattr(action, "layers", ()):
        for strip in layer.strips:
            for bag in strip.channelbags:
                out.extend(bag.fcurves)
    return out


def _free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


if __name__ == "__main__":
    try:
        result = unittest.main(argv=["blender"], exit=False, verbosity=2).result
        code = 0 if result.wasSuccessful() else 1
    except Exception:
        traceback.print_exc()
        code = 2
    sys.stdout.flush()
    os._exit(code)
