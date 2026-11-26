# SPDX-License-Identifier: GPL-3.0-or-later
"""Send simulated Pilot Pro stick data to the PilotNav add-on.

    python simulator.py circle            # slow circles
    python simulator.py sweep             # each direction, ramping, then release
    python simulator.py replay LOG.html   # real motion from a PilotController log
    python simulator.py replay            # log with the most recorded stick data

Options: --port N, --rate HZ, --seconds S (0 = forever), --loop (replay).
"""

import argparse
import glob
import math
import os
import re
import sys
import time

from pilot_common import DEFAULT_PORT, Sender, normalize

LOG_DIR = os.path.expandvars(r"%APPDATA%\PilotController\Log")
LINE = re.compile(
    r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) 输出方向数据 (\S+) (\S+) (-?\d+) (-?\d+)"
)


def raw_circle(t):
    a = t * 2.0 * math.pi / 4.0
    r = 260.0
    return r * math.cos(a), -r * math.sin(a)


def raw_sweep(t):
    # up, right, down, left: 1.5 s ramp to full, 0.5 s released.
    dirs = ((0, -1), (1, 0), (0, 1), (-1, 0))
    t %= 8.0
    i, local = int(t // 2.0), t % 2.0
    if local >= 1.5:
        return 0.0, 0.0
    k = 400.0 * local / 1.5
    dx, dy = dirs[i]
    return dx * k, dy * k


def load_replay(path):
    """Parse logged stick samples into [(t, raw_x, raw_y)].

    Logs only have 1 s resolution, so samples sharing a second are spread
    evenly across it, and the "0 0 0 0" release lines are kept.
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        text = re.sub(r"<[^>]+>", "", f.read())
    by_second = {}
    order = []
    for m in LINE.finditer(text):
        sec = m.group(1)
        if sec not in by_second:
            by_second[sec] = []
            order.append(sec)
        by_second[sec].append((int(m.group(4)), int(m.group(5))))
    samples, t = [], 0.0
    prev = None
    for sec in order:
        stamp = time.mktime(time.strptime(sec, "%Y-%m-%d %H:%M:%S"))
        if prev is not None:
            # Cap idle gaps so a replay doesn't sit still for minutes.
            t += min(stamp - prev, 1.5)
        prev = stamp
        pts = by_second[sec]
        for i, (x, y) in enumerate(pts):
            samples.append((t + i / len(pts), x, y))
    return samples


def richest_log():
    """The log with the most recorded stick samples."""
    best, best_n = None, 0
    for path in glob.glob(os.path.join(LOG_DIR, "*.html")):
        with open(path, encoding="utf-8", errors="replace") as f:
            n = f.read().count("输出方向数据")
        if n > best_n:
            best, best_n = path, n
    return best


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pattern", choices=("circle", "sweep", "replay"))
    ap.add_argument("log", nargs="?")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--rate", type=float, default=100.0)
    ap.add_argument("--seconds", type=float, default=0.0)
    ap.add_argument("--loop", action="store_true")
    args = ap.parse_args()

    replay = None
    if args.pattern == "replay":
        path = args.log or richest_log()
        if not path:
            sys.exit(f"No log with stick data found in {LOG_DIR}")
        replay = load_replay(path)
        if not replay:
            sys.exit(f"No stick samples in {path}")
        print(f"Replaying {len(replay)} samples ({replay[-1][0]:.1f} s) from {path}")

    sender = Sender(args.port)
    print(f"Sending to 127.0.0.1:{args.port} at {args.rate:.0f} Hz - Ctrl+C to stop")
    t0 = time.perf_counter()
    period = 1.0 / args.rate
    idx = 0
    try:
        while True:
            t = time.perf_counter() - t0
            if args.seconds and t >= args.seconds:
                break
            if args.pattern == "circle":
                rx, ry = raw_circle(t)
            elif args.pattern == "sweep":
                rx, ry = raw_sweep(t)
            else:
                end = replay[-1][0] + 0.5
                if t >= end:
                    if not args.loop:
                        break
                    t0 += end
                    t -= end
                    idx = 0
                # Hold the latest sample at or before t (the device reports
                # positions, so holding is the faithful interpolation).
                if t < replay[idx][0]:
                    idx = 0
                while idx + 1 < len(replay) and replay[idx + 1][0] <= t:
                    idx += 1
                _, rx, ry = replay[idx] if replay[idx][0] <= t else (0, 0, 0)
            sender.send(*normalize(rx, ry))
            time.sleep(max(0.0, period - (time.perf_counter() - t0 - t)))
    except KeyboardInterrupt:
        pass
    sender.send(0.0, 0.0)


if __name__ == "__main__":
    main()
