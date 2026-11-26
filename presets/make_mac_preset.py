"""Build the macOS version of the shared PilotController theme.

    python make_mac_preset.py "Blender (PilotNav).json" "Blender (PilotNav) Mac.json"

Takes the Windows theme ("Blender (PilotNav).json") and writes the same theme
in PilotController's macOS format, the one XPPen's own presets in
defaults/mac use:

- key strings are "Label|<mac virtual keycode, decimal>:0" instead of
  "Label|<Windows VK, hex>:<extended>";
- modifiers are "Control" / "Option" / "Shift";
- softwareBinding is the .app path and systemVersion is 1.

The joystick and both knobs stay empty, as on Windows, because PilotNav reads
them itself. With --stepped (for Macs without PilotNav) they get stepped
navigation with Blender's own numpad keys instead (they work on a laptop with
no numpad; PilotController sends the key codes directly):

- stick up/down/left/right: orbit (Num 8/2/4/6, 15 degrees per step);
- large knob: zoom (Num - / Num +);
- small knob: roll (Shift+Num 4 / Shift+Num 6).

Any key the table below doesn't know stops the script, so nothing is
silently dropped.
"""

import argparse
import copy
import json
import sys

from make_blender_preset import dump_like_qt

BINDING = "/Applications/Blender.app"

MODIFIERS = {"Ctrl": "Control", "Alt": "Option", "Shift": "Shift"}

# Windows VK (hex, lower case) -> (mac label, mac virtual keycode)
KEYS = {
    "43": ("C", 8), "44": ("D", 2), "46": ("F", 3), "47": ("G", 5),
    "52": ("R", 15), "53": ("S", 1), "56": ("V", 9), "5a": ("Z", 6),
    "09": ("Tab", 48), "9": ("Tab", 48),
    "db": ("[", 33), "dd": ("]", 30),
    "25": ("←", 123), "26": ("↑", 126), "27": ("→", 124), "28": ("↓", 125),
    "2e": ("⌦", 117),
    "6e": ("Num .", 65), "6f": ("Num /", 75),
}

NUM = {"2": 84, "4": 86, "6": 88, "8": 91, "+": 69, "-": 78}


def num(k):
    return f"Num {k}|{NUM[k]}:0"


STICK = {12: ("Orbit Up", num("8")), 14: ("Orbit Right", num("6")),
         16: ("Orbit Down", num("2")), 18: ("Orbit Left", num("4"))}
SMALL_KNOB = ("Roll Left", ["Shift", num("4")], "Roll Right", ["Shift", num("6")])
LARGE_KNOB = ("Zoom Out", [num("-")], "Zoom In", [num("+")])


def mac_action(action):
    if action in MODIFIERS:
        return MODIFIERS[action]
    label, _, code = action.rpartition("|")
    vk = code.split(":")[0].lower()
    if not label or vk not in KEYS:
        sys.exit(f"don't know the macOS key for {action!r}; add it to KEYS")
    mac_label, mac_code = KEYS[vk]
    return f"{mac_label}|{mac_code}:0"


def convert_command(cmd):
    if cmd is None:
        return
    if isinstance(cmd, list):  # macro / command set
        for item in cmd:
            convert_command(item["command"])
        return
    for field in ("actions", "actionAppends"):
        cmd[field] = [mac_action(a) for a in cmd.get(field) or []]


def simple(actions, appends=()):
    return {"actionAppends": list(appends), "actionType": 0, "actions": list(actions)}


def add_navigation(maps, report, theme):
    for key, (name, action) in STICK.items():
        if maps[key]["command"] is None:
            maps[key]["command"] = simple([action])
            maps[key]["commandName"] = name
    for key, (n1, a1, n2, a2) in ((20, SMALL_KNOB), (21, LARGE_KNOB)):
        if maps[key]["command"] is None:
            maps[key]["command"] = simple(a1, a2)
            maps[key]["commandName"] = n1
            maps[key]["commandName2"] = n2
    report.append(f"{theme}: stick = orbit, large knob = zoom, small knob = roll")


def convert(preset, stepped=False, binding=BINDING):
    report = []
    for theme in preset["themes"]:
        maps = {m["key"]: m for m in theme["keyMappings"]}
        for m in theme["keyMappings"]:
            convert_command(m["command"])
        if stepped:
            add_navigation(maps, report, theme["themeName"])
    for macro in preset.get("macros") or []:
        if macro.get("actions"):
            sys.exit("macros with actions aren't handled yet")
    preset["softwareBinding"] = binding
    preset["systemVersion"] = 1
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--name", default="Blender (PilotNav)", help="preset name shown in PilotController")
    ap.add_argument("--stepped", action="store_true",
                    help="give the stick and knobs stepped numpad navigation (no PilotNav)")
    ap.add_argument("--binding", default=BINDING, help="Blender .app path the preset is bound to")
    args = ap.parse_args(argv)
    with open(args.src, encoding="utf-8-sig") as f:
        preset = json.load(f)
    preset = copy.deepcopy(preset)
    report = convert(preset, args.stepped, args.binding)
    preset["presetName"] = args.name
    with open(args.dst, "w", encoding="utf-8", newline="\n") as f:
        f.write(dump_like_qt(preset))
    print("\n".join(report))


if __name__ == "__main__":
    main()
