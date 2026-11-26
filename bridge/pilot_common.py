# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared bits for bridge programs: raw-to-normalized conversion and the
UDP sender. Plain Python, no dependencies."""

import json
import math
import socket

DEFAULT_PORT = 52790

# Observed in PilotController logs ("输出方向数据" = angle, magnitude, x, y):
# magnitude peaks near 400, and angle == atan2(-y, x), so 90° (up) has y < 0.
RAW_MAX = 400.0


def normalize(raw_x, raw_y):
    """PilotController log units -> [-1, 1] with right and up positive.
    (The device itself reports ±511; see pilotnav/pilot_device.py.)"""
    x = raw_x / RAW_MAX
    y = -raw_y / RAW_MAX
    mag = math.hypot(x, y)
    if mag > 1.0:
        x, y = x / mag, y / mag
    return x, y


class Sender:
    def __init__(self, port=DEFAULT_PORT, host="127.0.0.1"):
        self.addr = (host, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(self, x, y, zoom=0, roll=0, mode=None, actions=None, frame=0):
        msg = {"x": round(x, 4), "y": round(y, 4)}
        if actions:
            msg["actions"] = list(actions)
        if zoom:
            msg["zoom"] = zoom
        if roll:
            msg["roll"] = roll
        if frame:
            msg["frame"] = frame
        if mode:
            msg["mode"] = mode
        self.sock.sendto(json.dumps(msg).encode(), self.addr)

    def close(self):
        self.sock.close()
