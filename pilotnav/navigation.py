# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure navigation math, independent of Blender's UI.

Everything here works on any object exposing ``view_rotation``,
``view_location`` and ``view_distance`` (a RegionView3D, or a stand-in in
tests), so it can be tested headless.
"""

import math

from mathutils import Matrix, Quaternion, Vector

ORBIT = "ORBIT"
PAN = "PAN"
# Walk and Fly hand the view to Blender's own Walk/Fly navigation; while it
# runs, the stick moves you and the mouse or pen looks around.
WALK = "WALK"
FLY = "FLY"
MODES = (ORBIT, PAN, WALK, FLY)
WALK_MODES = (WALK, FLY)

OBJECT_STYLE = "OBJECT"
CAMERA_STYLE = "CAMERA"

_Z = Vector((0.0, 0.0, 1.0))
_X = Vector((1.0, 0.0, 0.0))


def shape_stick(x, y, deadzone, curve):
    """Map a raw stick vector in [-1, 1]^2 to a shaped one.

    Uses a radial dead zone (so diagonals stay smooth) and rescales the
    remaining range so output starts at 0 right at the dead zone edge. The
    power ``curve`` gives fine control near center and speed at the edge,
    the way a SpaceMouse feels.
    """
    mag = math.hypot(x, y)
    if mag <= deadzone or mag == 0.0:
        return 0.0, 0.0
    m = min(1.0, (mag - deadzone) / (1.0 - deadzone)) ** curve
    return x / mag * m, y / mag * m


class Smoother:
    """Frame-rate independent exponential smoothing of the stick vector."""

    def __init__(self):
        self.x = 0.0
        self.y = 0.0

    def reset(self):
        self.x = self.y = 0.0

    def update(self, x, y, dt, tau):
        if tau <= 0.0:
            self.x, self.y = x, y
        else:
            k = 1.0 - math.exp(-dt / tau)
            self.x += (x - self.x) * k
            self.y += (y - self.y) * k
            # Snap to rest so the view fully stops instead of creeping.
            if x == 0.0 and y == 0.0 and math.hypot(self.x, self.y) < 1e-3:
                self.x = self.y = 0.0
        return self.x, self.y


class Glide:
    """Spreads discrete dial steps over time so zoom and roll glide instead of
    jumping. Every step is still applied in full, just eased in."""

    def __init__(self):
        self.pending = 0.0

    def add(self, amount):
        self.pending += amount

    def take(self, dt, tau):
        if tau <= 0.0 or abs(self.pending) < 1e-5:
            out, self.pending = self.pending, 0.0
            return out
        out = self.pending * (1.0 - math.exp(-dt / tau))
        self.pending -= out
        return out


class Flow:
    """Turns dial clicks into a smooth speed, so turning the knob feels like
    holding a stick instead of a series of hops. Clicks pass through two
    smoothing stages: the speed rises and falls without corners, a steady turn
    gives a steady speed, and each click still moves exactly ``amount`` in the
    end."""

    def __init__(self, tau=0.15):
        self.tau = tau
        self.rate = 0.0    # first stage
        self.speed = 0.0   # second stage: what moves the view

    def add(self, amount):
        self.rate += amount / self.tau

    def take(self, dt):
        if dt <= 0.0:
            return 0.0
        # Exact solution over dt, so no click is lost or gained at any fps.
        e = math.exp(-dt / self.tau)
        r, s = self.rate, self.speed
        out = s * self.tau * (1.0 - e) + r * (self.tau * (1.0 - e) - dt * e)
        self.speed = (s + r * dt / self.tau) * e
        self.rate = r * e
        if abs(self.rate) < 1e-4 and abs(self.speed) < 1e-4:
            self.rate = self.speed = 0.0
        return out

    @property
    def busy(self):
        return self.rate != 0.0 or self.speed != 0.0

    def reset(self):
        self.rate = self.speed = 0.0


def orbit(rv3d, sx, sy, speed, dt):
    """Turntable orbit around the view pivot. ``speed`` is rad/s at full tilt."""
    yaw = -sx * speed * dt
    pitch = sy * speed * dt
    rot = Quaternion(_Z, yaw) @ rv3d.view_rotation @ Quaternion(_X, pitch)
    rot.normalize()
    rv3d.view_rotation = rot


def roll(rv3d, angle):
    """Roll the view around its own viewing axis."""
    rot = rv3d.view_rotation @ Quaternion(Vector((0.0, 0.0, 1.0)), angle)
    rot.normalize()
    rv3d.view_rotation = rot


def level(rv3d):
    """Remove any roll: keep the viewing direction, put the horizon back level."""
    forward = rv3d.view_rotation @ Vector((0.0, 0.0, -1.0))
    right = forward.cross(_Z)
    if right.length < 1e-6:  # looking straight up or down: nothing to level
        return
    right.normalize()
    up = right.cross(forward)
    m = Matrix((right, up, -forward)).transposed()
    rv3d.view_rotation = m.to_quaternion()


def pan(rv3d, sx, sy, speed, dt):
    """Slide the pivot in the view plane. ``speed`` is view-widths/s.

    Scaling by view_distance keeps the on-screen speed the same whether the
    camera is close or far.
    """
    step = speed * dt * rv3d.view_distance
    offset = rv3d.view_rotation @ Vector((sx * step, sy * step, 0.0))
    rv3d.view_location = rv3d.view_location + offset


def dolly(rv3d, amount, speed, dt, min_distance=1e-4):
    """Zoom toward the pivot. Positive ``amount`` moves closer.

    Exponential so each second of full tilt zooms by the same factor at any
    distance.
    """
    d = rv3d.view_distance * math.exp(-amount * speed * dt)
    rv3d.view_distance = max(min_distance, d)


def apply(rv3d, mode, sx, sy, settings, dt):
    """Apply one frame of motion for the given mode. Returns True if moved."""
    if sx == 0.0 and sy == 0.0:
        return False
    # OBJECT (the 3Dconnexion default): you hold the scene, so it moves the
    # way you push. CAMERA: you move the viewpoint, so everything reverses.
    # pan() moves the viewpoint, hence the extra minus for Object panning.
    s = -1.0 if getattr(settings, "style", OBJECT_STYLE) == CAMERA_STYLE else 1.0
    if mode == ORBIT:
        orbit(rv3d, s * sx, -s * sy, settings.orbit_speed, dt)
    elif mode == PAN:
        pan(rv3d, -s * sx, s * sy, settings.pan_speed, dt)
    else:
        return False
    return True


def walk_offset(rotation, sx, sy, distance, fly=False):
    """How far one frame of stick moves you in Walk or Fly: up goes forward,
    right strafes right, ``distance`` is the step at full tilt.

    Walk keeps you on level ground like Blender's own Walk does, whatever the
    pitch; Fly goes exactly where the view points.
    """
    forward = rotation @ Vector((0.0, 0.0, -1.0))
    right = rotation @ Vector((1.0, 0.0, 0.0))
    if not fly:
        if math.hypot(forward.x, forward.y) < 1e-6:  # looking straight down or up
            forward = rotation @ Vector((0.0, 1.0, 0.0)) * (1.0 if forward.z < 0.0 else -1.0)
        forward = Vector((forward.x, forward.y, 0.0)).normalized()
        right = Vector((right.x, right.y, 0.0)).normalized()
    return (forward * sy + right * sx) * distance
