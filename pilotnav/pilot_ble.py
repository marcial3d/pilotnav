# SPDX-License-Identifier: GPL-3.0-or-later
"""Bluetooth LE link to the Pilot Pro (Windows only).

Over Bluetooth, Windows doesn't expose the vendor HID interface. The same
12-byte reports arrive as notifications on XPPen's own GATT service instead:

    service 0000ffe0-...   characteristic 00000003-...   stick, dials, buttons

The service is opened in shared mode, so PilotController keeps working.
Needs the `winrt-Windows.Devices.Bluetooth` family of packages (bleak brings
them: pip install bleak).
"""

import asyncio
import queue
import re
import threading

from winrt.windows.devices.bluetooth import BluetoothCacheMode, BluetoothConnectionStatus, BluetoothLEDevice
from winrt.windows.devices.bluetooth.genericattributeprofile import (
    GattClientCharacteristicConfigurationDescriptorValue as CCCD,
    GattCommunicationStatus,
    GattSharingMode,
)
from winrt.windows.storage.streams import DataReader

SERVICE = "0000ffe0-0000-1000-8000-00805f9b34fb"
REPORTS = "00000003-0000-1000-8000-00805f9b34fb"


def _bytes(buf):
    r = DataReader.from_buffer(buf)
    return [r.read_byte() for _ in range(buf.length)]


def _addresses():
    """Bluetooth addresses of connected Pilot Pros, read from Windows' HID list.

    Over Bluetooth its HID paths look like
    ...{00001812-...}_Dev_VID&0228bd_PID&0203_REV&0001_<bluetooth address>&Col01...
    which is instant, unlike a DeviceInformation name search (~30 s).
    """
    import hid

    found = []
    for d in hid.enumerate(0x28BD, 0x0203):
        m = re.search(rb"_([0-9a-f]{12})&col", d["path"], re.I)
        if m and int(m.group(1), 16) not in found:
            found.append(int(m.group(1), 16))
    return found


async def _find():
    """The paired Pilot Pro, if Windows has it connected right now."""
    for addr in _addresses():
        dev = await BluetoothLEDevice.from_bluetooth_address_async(addr)
        if dev and dev.connection_status == BluetoothConnectionStatus.CONNECTED:
            return dev
    return None


class BleLink:
    """Same read()/close() shape as a hidapi device, fed by GATT notifications."""

    def __init__(self):
        self._q = queue.Queue()
        self._lost = threading.Event()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._error = None
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(10.0)
        if self._error or not self._ready.is_set():
            self.close()
            raise OSError(self._error or "Bluetooth setup timed out")

    def _run(self):
        try:
            asyncio.run(self._main())
        except Exception as e:  # report setup failures to the constructor
            self._error = self._error or str(e)
            self._ready.set()
            self._lost.set()

    async def _main(self):
        dev = await _find()
        if dev is None:
            self._error = "Pilot Pro not connected over Bluetooth"
            self._ready.set()
            return
        services = await dev.get_gatt_services_async(BluetoothCacheMode.UNCACHED)
        service = next((s for s in services.services if str(s.uuid) == SERVICE), None)
        if service is None:
            self._error = "XPPen GATT service not found"
            self._ready.set()
            return
        await service.open_async(GattSharingMode.SHARED_READ_AND_WRITE)
        chars = await service.get_characteristics_async(BluetoothCacheMode.UNCACHED)
        if chars.status != GattCommunicationStatus.SUCCESS:
            self._error = f"GATT access failed (status {chars.status})"
            self._ready.set()
            return
        ch = next((c for c in chars.characteristics if str(c.uuid) == REPORTS), None)
        if ch is None:
            self._error = "report characteristic not found"
            self._ready.set()
            return
        ch.add_value_changed(lambda _s, args: self._q.put(_bytes(args.characteristic_value)))
        st = await ch.write_client_characteristic_configuration_descriptor_async(CCCD.NOTIFY)
        if st != GattCommunicationStatus.SUCCESS:
            self._error = f"subscribe failed (status {st})"
            self._ready.set()
            return
        dev.add_connection_status_changed(
            lambda d, _a: self._lost.set() if d.connection_status != BluetoothConnectionStatus.CONNECTED else None
        )
        self._ready.set()
        while not self._stop.is_set() and not self._lost.is_set():
            await asyncio.sleep(0.2)
        try:
            await ch.write_client_characteristic_configuration_descriptor_async(CCCD.NONE)
        except Exception:
            pass
        dev.close()

    def read(self, _size, timeout_ms=0):
        if self._lost.is_set():
            raise OSError("Bluetooth connection lost")
        try:
            return self._q.get(timeout=timeout_ms / 1000.0) if timeout_ms else self._q.get_nowait()
        except queue.Empty:
            return []

    def close(self):
        self._stop.set()
        self._thread.join(2.0)
