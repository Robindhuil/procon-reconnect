"""Windows Bluetooth: find, forget and pair a "Pro Controller".

Lookup and removal use the classic Win32 API. Pairing uses WinRT, because
answering a Win32 pairing callback failed with error 31 (see docs/FINDINGS.md).
"""
import ctypes
import datetime
import queue
import time

from .state import log

NAME = "pro controller"


class SystemTime(ctypes.Structure):
    _fields_ = [("field", ctypes.c_uint16 * 8)]


class DeviceInfo(ctypes.Structure):         # BLUETOOTH_DEVICE_INFO
    _fields_ = [("dwSize", ctypes.c_uint32), ("Address", ctypes.c_uint64),
                ("ulClassofDevice", ctypes.c_uint32), ("fConnected", ctypes.c_int32),
                ("fRemembered", ctypes.c_int32), ("fAuthenticated", ctypes.c_int32),
                ("stLastSeen", SystemTime), ("stLastUsed", SystemTime),
                ("szName", ctypes.c_uint16 * 248)]

    @property
    def name(self):
        return bytes(self.szName).decode("utf-16-le", "ignore").split("\0")[0]

    @property
    def address(self):
        return ":".join(f"{b:02x}" for b in self.Address.to_bytes(8, "big")[2:])

    @property
    def paired(self):
        return bool(self.fAuthenticated or self.fRemembered)

    @property
    def last_seen(self):
        year, month, _, day, hour, minute, second, _ = self.stLastSeen.field
        try:
            return datetime.datetime(year, month, day, hour, minute, second)
        except ValueError:
            return None


class SearchParams(ctypes.Structure):       # BLUETOOTH_DEVICE_SEARCH_PARAMS
    _fields_ = [("dwSize", ctypes.c_uint32), ("fReturnAuthenticated", ctypes.c_int32),
                ("fReturnRemembered", ctypes.c_int32), ("fReturnUnknown", ctypes.c_int32),
                ("fReturnConnected", ctypes.c_int32), ("fIssueInquiry", ctypes.c_int32),
                ("cTimeoutMultiplier", ctypes.c_uint8), ("hRadio", ctypes.c_void_p)]


class RadioOff(Exception):
    """Bluetooth is switched off or there is no adapter."""


class Radio:
    """The local Bluetooth adapter. Use as a context manager."""

    def __init__(self):
        P, D, H = ctypes.POINTER, ctypes.c_uint32, ctypes.c_void_p
        self.api = ctypes.WinDLL("bthprops.cpl")
        for name, result, args in (
            ("BluetoothFindFirstRadio", H, [P(D), P(H)]),
            ("BluetoothFindRadioClose", ctypes.c_int32, [H]),
            ("BluetoothFindFirstDevice", H, [P(SearchParams), P(DeviceInfo)]),
            ("BluetoothFindNextDevice", ctypes.c_int32, [H, P(DeviceInfo)]),
            ("BluetoothFindDeviceClose", ctypes.c_int32, [H]),
            ("BluetoothRemoveDevice", D, [P(ctypes.c_uint64)]),
        ):
            function = getattr(self.api, name)
            function.restype, function.argtypes = result, args

    def __enter__(self):
        self.handle = ctypes.c_void_p()
        size = ctypes.c_uint32(ctypes.sizeof(ctypes.c_uint32))
        search = self.api.BluetoothFindFirstRadio(ctypes.byref(size), ctypes.byref(self.handle))
        if not search:
            raise RadioOff
        self.api.BluetoothFindRadioClose(search)
        return self

    def __exit__(self, *_):
        kernel = ctypes.WinDLL("kernel32")
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.CloseHandle(self.handle)

    def find(self, inquiry=0):
        """Return every "Pro Controller" Windows knows about, the connected one first.

        inquiry > 0 also scans the air for that many 1.28 s units. Windows returns
        devices from its cache too, so a result alone doesn't prove the pad is here.
        """
        params = SearchParams(ctypes.sizeof(SearchParams), 1, 1, int(inquiry > 0), 1,
                              int(inquiry > 0), inquiry, self.handle)
        info = DeviceInfo()
        info.dwSize = ctypes.sizeof(DeviceInfo)
        search = self.api.BluetoothFindFirstDevice(ctypes.byref(params), ctypes.byref(info))
        if not search:
            return []
        found = []
        try:
            while True:
                if info.name.strip().lower() == NAME:
                    found.append(DeviceInfo.from_buffer_copy(info))
                if not self.api.BluetoothFindNextDevice(search, ctypes.byref(info)):
                    return sorted(found, key=lambda d: not d.fConnected)
        finally:
            self.api.BluetoothFindDeviceClose(search)

    def forget(self, info):
        start = time.time()
        code = self.api.BluetoothRemoveDevice(ctypes.byref(ctypes.c_uint64(info.Address)))
        log(f"  old pairing removed: {'ok' if code == 0 else f'error {code}'}, {time.time() - start:.1f} s")
        return code == 0


class Pairer:
    """Pairs through the same WinRT interface that Windows Settings uses."""

    def __init__(self):
        from winrt.windows.devices.bluetooth import BluetoothDevice
        from winrt.windows.devices.enumeration import (
            DeviceInformation, DeviceInformationKind, DevicePairingKinds, DevicePairingResultStatus)
        self.information, self.kind = DeviceInformation, DeviceInformationKind.ASSOCIATION_ENDPOINT
        self.confirm, self.status = DevicePairingKinds.CONFIRM_ONLY, DevicePairingResultStatus
        self.unpaired = BluetoothDevice.get_device_selector_from_pairing_state(False)

    def wait_for(self, address, timeout):
        """Return the unpaired device with this Bluetooth address, or None."""
        found, known = queue.Queue(), {}

        def matches(device):
            return device.id.lower().endswith(address)

        def added(_, device):
            known[device.id] = device
            if matches(device):
                found.put(device)

        def updated(_, update):
            device = known.get(update.id)
            if device is not None:
                device.update(update)
                if matches(device):
                    found.put(device)

        watcher = self.information.create_watcher(self.unpaired, None, self.kind)
        tokens = watcher.add_added(added), watcher.add_updated(updated)
        watcher.start()
        try:
            return found.get(timeout=timeout)
        except queue.Empty:
            return None
        finally:
            watcher.remove_added(tokens[0])
            watcher.remove_updated(tokens[1])
            watcher.stop()

    def pair(self, device):
        custom = device.pairing.custom
        token = custom.add_pairing_requested(lambda _, args: args.accept())
        start = time.time()
        try:
            result = custom.pair_async(self.confirm).get().status
        finally:
            custom.remove_pairing_requested(token)
        log(f"  pairing: {self.status(result).name}, {time.time() - start:.1f} s")
        return result in (self.status.PAIRED, self.status.ALREADY_PAIRED)
