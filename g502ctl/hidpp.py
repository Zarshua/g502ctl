"""HID++ 2.0 protocol layer.

Message layout (both report sizes):
    [report_id, device_index, feature_index, (function << 4) | sw_id, params...]

A wired device answers on device_index 0xFF. Errors come back with
feature_index 0xFF: [id, dev, 0xFF, orig_feature_index, orig_fn_sw, error_code].
"""
from __future__ import annotations

import struct
import time

from .hid_backend import (REPORT_LONG, REPORT_SHORT, DeviceInfo, HIDError,
                          Transport, enumerate_devices, open_transport)

SW_ID = 0x0B  # arbitrary non-zero software id identifying this program

# Feature IDs (HID++ 2.0)
ROOT = 0x0000
FEATURE_SET = 0x0001
DEVICE_FW_VERSION = 0x0003
DEVICE_NAME = 0x0005
RESET = 0x0020
ADJUSTABLE_DPI = 0x2201
ADJUSTABLE_REPORT_RATE = 0x8060
COLOR_LED_EFFECTS = 0x8070
RGB_EFFECTS = 0x8071
ONBOARD_PROFILES = 0x8100
MOUSE_BUTTON_SPY = 0x8110
REPROG_CONTROLS_V4 = 0x1B04

FEATURE_NAMES = {
    0x0000: "Root", 0x0001: "FeatureSet", 0x0002: "FeatureInfo", 0x0003: "DeviceFwVersion",
    0x0005: "DeviceName", 0x0007: "DeviceFriendlyName", 0x0020: "Reset", 0x00C2: "DfuControlSigned",
    0x00D0: "DFU", 0x1000: "BatteryStatus", 0x1300: "LedControl", 0x1800: "GenericTest",
    0x1801: "ManufacturingMode", 0x1802: "DeviceReset", 0x1803: "GpioAccess", 0x1805: "OOBState",
    0x1806: "ConfigurableDeviceProperties", 0x1811: "?", 0x1830: "PowerModes", 0x1890: "RFTest",
    0x18A1: "LedTest", 0x18B1: "?", 0x1B04: "ReprogControlsV4", 0x1EB0: "TdeAccess",
    0x1F20: "ADCMeasurement", 0x2201: "AdjustableDPI", 0x2250: "AnalysisMode", 0x8060: "AdjustableReportRate",
    0x8070: "ColorLEDEffects", 0x8071: "RGBEffects", 0x8100: "OnboardProfiles", 0x8110: "MouseButtonSpy",
}

ERRORS = {
    0: "NoError", 1: "Unknown", 2: "InvalidArgument", 3: "OutOfRange", 4: "HWError",
    5: "LogitechInternal", 6: "InvalidFeatureIndex", 7: "InvalidFunctionID", 8: "Busy", 9: "Unsupported",
}


class HIDPPError(Exception):
    def __init__(self, code: int, feature: int, function: int):
        self.code = code
        super().__init__(f"HID++ error {code} ({ERRORS.get(code, '?')}) on feature 0x{feature:04x} fn {function}")


class Device:
    """An opened HID++ 2.0 device."""

    def __init__(self, transport: Transport, info: DeviceInfo, device_index: int = 0xFF):
        self.t = transport
        self.info = info
        self.idx = device_index
        self._features: dict[int, int] = {ROOT: 0}
        self._rev: dict[int, int] = {}
        self.protocol = self.ping()

    # -- low level ---------------------------------------------------------
    def request(self, feature_index: int, function: int, params: bytes = b"",
                timeout: float = 1.0, long: bool | None = None) -> bytes:
        if long is None:
            long = len(params) > 3
        rid = REPORT_LONG if long else REPORT_SHORT
        size = 20 if long else 7
        msg = bytes([rid, self.idx, feature_index, (function << 4) | SW_ID]) + params
        if len(msg) > size:
            raise ValueError("params too long")
        self._drain()
        self.t.write(msg.ljust(size, b"\0"))
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise HIDError(f"timeout waiting for reply to feature idx {feature_index} fn {function}")
            r = self.t.read(left)
            if not r or len(r) < 4 or r[0] not in (REPORT_SHORT, REPORT_LONG):
                continue
            if r[1] != self.idx:
                continue
            if r[2] == 0xFF and r[3] == feature_index and r[4] == msg[3]:
                raise HIDPPError(r[5], self._feature_id(feature_index), function)
            if r[0] == REPORT_SHORT and r[2] == 0x8F and r[3] == feature_index:  # HID++ 1.0 style error
                raise HIDPPError(r[5], self._feature_id(feature_index), function)
            if r[2] == feature_index and r[3] == msg[3]:
                return bytes(r[4:])

    def _drain(self):
        while self.t.read(0):
            pass

    def _feature_id(self, index: int) -> int:
        for fid, i in self._features.items():
            if i == index:
                return fid
        return 0xFFFF

    # -- root / feature discovery -----------------------------------------
    def ping(self) -> tuple[int, int]:
        r = self.request(0, 1, bytes([0, 0, 0x5A]))
        return r[0], r[1]

    def feature_index(self, feature_id: int) -> int | None:
        if feature_id in self._features:
            return self._features[feature_id]
        r = self.request(0, 0, struct.pack(">H", feature_id))
        if r[0] == 0:
            self._features[feature_id] = None  # type: ignore[assignment]
            return None
        self._features[feature_id] = r[0]
        self._rev[feature_id] = r[2]
        return r[0]

    def call(self, feature_id: int, function: int, params: bytes = b"", **kw) -> bytes:
        idx = self.feature_index(feature_id)
        if idx is None:
            raise HIDPPError(9, feature_id, function)
        return self.request(idx, function, params, **kw)

    def has(self, feature_id: int) -> bool:
        return self.feature_index(feature_id) is not None

    def list_features(self) -> list[tuple[int, int, int, int]]:
        """[(index, feature_id, type_flags, version)]"""
        count = self.call(FEATURE_SET, 0)[0]
        out = [(0, ROOT, 0, 0)]
        for i in range(1, count + 1):
            r = self.call(FEATURE_SET, 1, bytes([i]))
            fid = struct.unpack(">H", r[:2])[0]
            out.append((i, fid, r[2], r[3]))
            self._features.setdefault(fid, i)
        return out

    # -- convenience -------------------------------------------------------
    def name(self) -> str:
        n = self.call(DEVICE_NAME, 0)[0]
        s = b""
        while len(s) < n:
            s += self.call(DEVICE_NAME, 1, bytes([len(s)]))
        return s[:n].decode("utf-8", "replace")

    def firmware(self) -> list[str]:
        out = []
        count = self.call(DEVICE_FW_VERSION, 0)[0]
        for i in range(count):
            r = self.call(DEVICE_FW_VERSION, 1, bytes([i]))
            kind = {0: "main", 1: "boot", 2: "hw", 3: "touchpad", 4: "optical", 5: "softdevice", 6: "rf"}.get(r[0], str(r[0]))
            prefix = r[1:4].decode("ascii", "replace").strip("\0")
            out.append(f"{kind}: {prefix} {r[4]:02x}.{r[5]:02x} build {struct.unpack('>H', r[6:8])[0]:04x}")
        return out

    def close(self):
        self.t.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def find_devices(pid: int | None = None) -> list[DeviceInfo]:
    devs = enumerate_devices()
    if pid is not None:
        devs = [d for d in devs if d.pid == pid]
    return devs


def open_device(pid: int | None = None, index: int = 0) -> Device:
    devs = find_devices(pid)
    if not devs:
        raise HIDError("no Logitech HID++ device found")
    if not 0 <= index < len(devs):
        raise HIDError(f"device {index} not found ({len(devs)} matching device(s))")
    info = devs[index]
    t = open_transport(info)
    try:
        return Device(t, info)
    except Exception:
        t.close()
        raise
