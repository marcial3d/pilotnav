# SPDX-License-Identifier: GPL-3.0-or-later
"""Turn a PilotController Blender preset into one that leaves navigation to PilotNav.

    python make_blender_preset.py "3. Blender.json" "3. Blender PilotNav.json" [NAME]
        [--lang en] [--binding "C:/Program Files/Blender Foundation/Blender 4.5/blender.exe"]

Following XPPen's own DaVinci Resolve preset, whose "Color" theme leaves the
joystick, knobs and OK button empty so Pilot Run can drive them, this:

* empties the joystick directions and the small and large knobs in every theme
  (PilotNav uses them for orbit/pan, roll and zoom; OK stays empty for Pan);
* sets the big dial to step frames (left/right arrow keys), or in Sculpt
  themes to size the brush ([ and ] keys);
* gives Edit themes the same Shift / Ctrl / Alt side buttons as the Object
  theme, where they are empty;
* puts Blender's transform keys on the cross buttons of the Object and Edit
  themes, placed like the keys on the keyboard (up R rotate, left S scale,
  right G move), and the Snap pie (Shift+S,
  the 3D cursor) on the down button, the same in both, so the left hand starts
  a transform and the pen finishes it;
* moves whatever was on the four joystick directions to the cross (arrow)
  buttons in the same theme, reporting what was on the arrows before so it can
  be placed somewhere else.

It also renames the fourth theme "Temas4" to "Texture M" (theme button D
opens Texture Paint in PilotNav). --lang en makes a preset for sharing: every
Spanish slot and key name becomes the English one PilotController uses, and
the keys that depend on the keyboard layout (Frame Selected, Isolate Selected)
move to Blender's numpad defaults; --binding points the preset at another blender.exe,
since PilotController matches presets to programs by their exact path.

The input file is never modified.
"""

import argparse
import copy
import json
import re

# keyMappings indices, as named in PilotController's presets
STICK = {12: "Arriba", 13: "Arriba a la derecha", 14: "Derecha", 15: "Abajo a la derecha",
         16: "Abajo", 17: "Abajo a la izquierda", 18: "Izquierda", 19: "Arriba a la izquierda"}
ARROW_FOR_STICK = {12: 8, 16: 9, 18: 10, 14: 11}  # up, down, left, right
ARROW_NAMES = {8: "Botón superior en forma de cruz", 9: "Botón inferior en forma de cruz",
               10: "Botón izquierdo en forma de cruz", 11: "Botón derecho en forma de cruz"}
KNOBS = {20: ("Perilla pequeña", 1), 21: ("Perilla grande", 2)}  # (name, configInfo for knobs)

# The big dial steps frames with the arrow keys, written the way XPPen's own
# DaVinci preset writes its big dial. In themes whose name contains "Sculpt" it
# sizes the brush instead, with Blender's [ and ] keys (VK_OEM_4 / VK_OEM_6).
BRUSH_DIAL = {
    "command": {"actionAppends": ["]|dd:0"], "actionType": 0, "actions": ["[|db:0"]},
    "commandName": "Brush Smaller", "commandName2": "Brush Bigger", "commandType": 0,
    "configInfo1": 2, "configInfo2": 2, "configInfo3": 2, "configInfo4": 2, "key": 22,
}
FRAME_DIAL = {
    "command": {"actionAppends": ["Derecha|27:1"], "actionType": 0, "actions": ["Izquierda|25:1"]},
    "commandName": "Previous Frame", "commandName2": "Next Frame", "commandType": 0,
    "configInfo1": 2, "configInfo2": 2, "configInfo3": 2, "configInfo4": 2, "key": 22,
}

RENAMES = {"Islate Selected": "Isolate Selected"}
THEME_RENAMES = {"Temas4": "Texture M"}

# Side buttons holding the Shift / Ctrl / Alt modifiers in the Object theme.
# Edit-mode themes get the same ones where they have nothing, so the modifiers
# sit under the same fingers in every mode.
MODIFIER_KEYS = (0, 1, 3)
MODIFIERS = {"Shift", "Ctrl", "Alt"}

# Cross buttons in Object and Edit themes, laid out like the keys on a QWERTY
# keyboard: R above, S to the left, G to the right. Key strings follow PilotController's
# "label|virtual-key:extended" form (G 0x47, S 0x53, R 0x52).
TRANSFORM_ARROWS = {
    11: ("Move", ["G|47:0"]),
    8: ("Rotate", ["R|52:0"]),
    10: ("Scale", ["S|53:0"]),
    9: ("Snap Pie", ["Shift", "S|53:0"]),
}

# PilotController names empty slots and keys in the language of the system it
# runs on. --lang en rewrites the Spanish ones with the English strings
# PilotController itself uses (from its RSMController_en.qm and XPPen's en_*
# presets), so a shared preset reads right for everyone.
ENGLISH = {
    "Arriba": "Up", "Arriba a la derecha": "Upper right", "Derecha": "Right",
    "Abajo a la derecha": "Lower right", "Abajo": "Down", "Abajo a la izquierda": "Lower left",
    "Izquierda": "Left", "Arriba a la izquierda": "Upper left",
    "Perilla pequeña": "Small knob", "Perilla grande": "Large knob", "Dial grande": "Large dial",
    "Botón superior en forma de cruz": "Cross Up", "Botón inferior en forma de cruz": "Cross Down",
    "Botón izquierdo en forma de cruz": "Cross Left", "Botón derecho en forma de cruz": "Cross Right",
    "Botón A": "A button", "Botón B": "B button", "Botón C": "C button", "Botón D": "D button",
    "Botón OK de la palanca": "Joystick OK button",
    **{f"Botón lateral izquierdo 0{n}": f"Left Btn {n}" for n in range(1, 5)},
    **{f"Botón lateral derecho 0{n}": f"Right Btn {n}" for n in range(1, 5)},
}
# Key labels, by the text before "|" (the virtual-key code after it is what
# PilotController actually sends).
ENGLISH_KEYS = {"Izquierda": "Left", "Derecha": "Right", "Arriba": "Up", "Abajo": "Down",
                "Suprimir": "Delete", "Tabulador": "Tab", "Espacio": "Space", "Retroceso": "Backspace"}

# Keys that depend on the keyboard layout get Blender's numpad defaults in
# shared presets: the numpad sends the same key on every layout.
PORTABLE = {
    "Frame Selected": ["Num .|6e:0"],   # View Selected, numpad period
    "Frame Select": ["Num .|6e:0"],
    "Isolate Selected": ["Num /|6f:0"],  # Local View, numpad slash
}


def empty(key, name, knob=None):
    m = {"command": None, "commandName": name, "commandName2": "", "commandType": 0,
         "configInfo1": 0, "configInfo2": 0, "configInfo3": 0, "configInfo4": 0, "key": key}
    if knob:
        m.update(configInfo1=2, configInfo2=knob, configInfo3=2, configInfo4=knob)
    return m


def is_empty(m):
    return not m.get("command")


def convert(preset, lang="es"):
    report = []
    say = (lambda s: ENGLISH.get(s, s)) if lang == "en" else (lambda s: s)
    for theme in preset["themes"]:
        maps = {m["key"]: m for m in theme["keyMappings"]}
        tname = theme["themeName"]
        if tname in THEME_RENAMES:
            theme["themeName"] = THEME_RENAMES[tname]
            report.append(f"theme {tname!r} renamed to {theme['themeName']!r}")
            tname = theme["themeName"]
        for stick, arrow in ARROW_FOR_STICK.items():
            src = maps[stick]
            if is_empty(src):
                continue
            old = maps[arrow]
            if not is_empty(old):
                report.append(f"{tname}: arrow {ARROW_NAMES[arrow]!r} had {old['commandName']!r}, needs a new place")
            moved = copy.deepcopy(src)
            moved["key"] = arrow
            maps[arrow].clear()
            maps[arrow].update(moved)
            report.append(f"{tname}: {src['commandName']!r} moved from joystick {STICK[stick]} to {ARROW_NAMES[arrow]}")
        for stick, name in STICK.items():
            if not is_empty(maps[stick]) and stick not in ARROW_FOR_STICK:
                report.append(f"{tname}: diagonal {name} had {maps[stick]['commandName']!r}, removed")
            maps[stick].clear()
            maps[stick].update(empty(stick, say(name)))
        for key, (name, knob) in KNOBS.items():
            if not is_empty(maps[key]):
                report.append(f"{tname}: {name} had {maps[key]['commandName']!r}, cleared for PilotNav")
            maps[key].clear()
            maps[key].update(empty(key, say(name), knob))
        dial = BRUSH_DIAL if "sculpt" in tname.lower() else FRAME_DIAL
        if not is_empty(maps[22]) and maps[22]["command"] != dial["command"]:
            report.append(f"{tname}: Dial grande had {maps[22]['commandName']!r}, now {dial['commandName']!r} / {dial['commandName2']!r}")
        maps[22].clear()
        maps[22].update(copy.deepcopy(dial))
        cmd = maps[22]["command"]
        cmd["actions"] = [say(a) for a in cmd["actions"]]
        cmd["actionAppends"] = [say(a) for a in cmd["actionAppends"]]
        for m in theme["keyMappings"]:
            if m["commandName"] in RENAMES:
                m["commandName"] = RENAMES[m["commandName"]]
    _share_modifiers(preset, report)
    _transform_arrows(preset, report)
    if lang == "en":
        _to_english(preset, report)
    return report


def _key_label(action):
    label, sep, code = action.partition("|")
    return ENGLISH_KEYS.get(label, label) + sep + code


def _english_command(cmd):
    if isinstance(cmd, list):            # a macro: a list of named steps
        for step in cmd:
            _english_command(step.get("command"))
    elif isinstance(cmd, dict):
        for field in ("actions", "actionAppends"):
            cmd[field] = [_key_label(a) for a in cmd.get(field) or []]


def _to_english(preset, report):
    preset["currIndex"] = 0
    for theme in preset["themes"]:
        for m in theme["keyMappings"]:
            m["commandName"] = ENGLISH.get(m["commandName"], m["commandName"])
            m["commandName2"] = ENGLISH.get(m["commandName2"], m["commandName2"])
            if m["commandName"] in PORTABLE and isinstance(m.get("command"), dict):
                keys = PORTABLE[m["commandName"]]
                if m["command"]["actions"] != keys:
                    report.append(f"{theme['themeName']}: {m['commandName']!r} now uses {keys[0]!r}, the same on every keyboard layout")
                    m["command"]["actions"] = list(keys)
            _english_command(m.get("command"))


def _transform_arrows(preset, report):
    for theme in preset["themes"]:
        tname = theme["themeName"]
        if not tname.lower().startswith(("object", "edit")):
            continue
        maps = {m["key"]: m for m in theme["keyMappings"]}
        for key, (name, actions) in TRANSFORM_ARROWS.items():
            old = maps[key]
            cmd = {"actionAppends": [], "actionType": 0, "actions": actions}
            if old.get("command") == cmd:
                continue
            if not is_empty(old):
                report.append(f"{tname}: {ARROW_NAMES[key]} had {old['commandName']!r}, now {name!r}")
            old.clear()
            old.update(empty(key, name))
            old["command"] = cmd


def _share_modifiers(preset, report):
    source = next((t for t in preset["themes"] if t["themeName"].lower().startswith("object")), None)
    if source is None:
        return
    src = {m["key"]: m for m in source["keyMappings"]}
    for theme in preset["themes"]:
        if not theme["themeName"].lower().startswith("edit"):
            continue
        maps = {m["key"]: m for m in theme["keyMappings"]}
        for key in MODIFIER_KEYS:
            mod = src.get(key)
            if mod is None or mod["commandName"] not in MODIFIERS or not is_empty(maps[key]):
                continue
            maps[key].clear()
            maps[key].update(copy.deepcopy(mod))
            report.append(f"{theme['themeName']}: side button {key} gets {mod['commandName']!r} like {source['themeName']}")


def dump_like_qt(obj):
    """PilotController (Qt) writes sorted keys, 4-space indent, and empty
    containers split over two lines; match it so diffs stay readable."""
    text = json.dumps(obj, indent=4, ensure_ascii=False, sort_keys=True)
    return re.sub(r"^( *)(.*)(\[\]|\{\})", lambda m: f"{m[1]}{m[2]}{m[3][0]}\n{m[1]}{m[3][1]}",
                  text, flags=re.M) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("name", nargs="?", help="preset name (default: keep the input's)")
    ap.add_argument("--lang", choices=("es", "en"), default="es", help="language of the names written")
    ap.add_argument("--binding", help="path of the blender.exe this preset is for")
    args = ap.parse_args(argv)
    with open(args.src, encoding="utf-8-sig") as f:
        raw = f.read()
    preset = json.loads(raw)
    assert dump_like_qt(preset) == raw, "unexpected file format; not touching it"
    report = convert(preset, args.lang)
    if args.name:
        preset["presetName"] = args.name
    if args.binding:
        preset["softwareBinding"] = args.binding.replace("\\", "/")
    with open(args.dst, "w", encoding="utf-8", newline="\n") as f:
        f.write(dump_like_qt(preset))
    print("\n".join(report))


if __name__ == "__main__":
    main()
