#!/bin/bash
# Build PilotNav's Bluetooth link for macOS (PilotNav.app, Intel + Apple
# Silicon in one binary, ad-hoc signed) into ../pilotnav/macos/. Run on a Mac
# with the Command Line Tools.
set -euo pipefail
cd "$(dirname "$0")"
OUT=../pilotnav/macos/PilotNav.app
BUILD=$(mktemp -d)
for arch in x86_64 arm64; do
  swiftc -O -target "$arch-apple-macos11" BluetoothLink.swift -o "$BUILD/pilotnav-$arch"
done
rm -rf "$OUT"
mkdir -p "$OUT/Contents/MacOS"
lipo -create "$BUILD/pilotnav-x86_64" "$BUILD/pilotnav-arm64" -output "$OUT/Contents/MacOS/PilotNav"
cp Info.plist "$OUT/Contents/Info.plist"
codesign --force --sign - "$OUT"
codesign --verify --verbose "$OUT"
lipo -info "$OUT/Contents/MacOS/PilotNav"
rm -rf "$BUILD"
