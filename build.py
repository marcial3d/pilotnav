"""Build the PilotNav zips, one for Windows and one for macOS, into dist/.

    python build.py [path to blender.exe]

Runs Blender's own `extension build`, then makes one zip per system from it:

- pilotnav-<version>-windows.zip: Windows 64-bit, with the hidapi wheels for
  Blender 4.2-4.5 and 5.0-5.3 and the Bluetooth (winrt) libraries.
- pilotnav-<version>-macos.zip: every Mac, Intel and Apple Silicon. It carries
  the hidapi wheels for both chips (Blender installs only the ones that fit the
  Mac) and the Bluetooth helper macos/PilotNav.app, which is one universal
  file built by macos_bt/build.sh on a Mac.

Each zip leaves out the other system's files and lists only its own platforms
and wheels in its manifest. Every zip is then checked with `extension validate`.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
ADDON = os.path.join(ROOT, "pilotnav")
DIST = os.path.join(ROOT, "dist")
DEFAULT_BLENDER = r"C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"

TARGETS = {
    # name: (platforms, files only the OTHER system needs)
    "windows": (["windows-x64"],
                re.compile(r"macos/|pilot_mac_ble\.py$|focus_mac\.py$|wheels/.*macosx_")),
    "macos": (["macos-x64", "macos-arm64"],
              re.compile(r"wheels/(winrt_|typing_extensions-|.*win_amd64)|pilot_ble\.py$")),
}


def blender(exe, *args):
    subprocess.run([exe, "--factory-startup", "--command", "extension", *args], check=True)


def version():
    with open(os.path.join(ADDON, "blender_manifest.toml"), encoding="utf-8") as f:
        return re.search(r'^version = "([^"]+)"', f.read(), re.M).group(1)


def manifest_for(text, platforms, other):
    """The manifest with only these platforms and without the other system's
    wheels."""
    text, n = re.subn(r"^platforms = \[.*?\]", "platforms = " + str(platforms).replace("'", '"'),
                      text, count=1, flags=re.M | re.S)
    assert n == 1, "no platforms list in the manifest"
    lines = [line for line in text.splitlines(keepends=True)
             if not (line.strip().startswith('"./wheels/') and other.search(line.strip().strip('",')))]
    return "".join(lines)


def make(source, dest, platforms, other):
    """Copy the full zip to `dest` without the files matching `other`."""
    removed = []
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            if other.search(info.filename):
                removed.append(info.filename)
                continue
            data = src.read(info)
            if info.filename == "blender_manifest.toml":
                data = manifest_for(data.decode("utf-8"), platforms, other).encode("utf-8")
            dst.writestr(info, data)
    return removed


def main():
    exe = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_BLENDER
    ver = version()
    helper = os.path.join(ADDON, "macos", "PilotNav.app", "Contents", "MacOS", "PilotNav")
    assert os.path.isfile(helper), "macos/PilotNav.app is missing: run macos_bt/build.sh on a Mac"
    with tempfile.TemporaryDirectory() as out:
        blender(exe, "build", "--source-dir", ADDON, "--output-dir", out)
        (full,) = os.listdir(out)
        for name, (platforms, other) in TARGETS.items():
            dest = os.path.join(DIST, f"pilotnav-{ver}-{name}.zip")
            removed = make(os.path.join(out, full), dest, platforms, other)
            print(f"{os.path.basename(dest)}: left out {len(removed)} files for the other system")
            blender(exe, "validate", dest)
            print(f"{os.path.basename(dest)}: {os.path.getsize(dest) // 1024} KB, valid")


if __name__ == "__main__":
    main()
