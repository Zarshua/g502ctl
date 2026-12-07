"""Minimal, dependency-free HID transport for HID++ devices.

Backends:
  * Windows  - ctypes over hid.dll / setupapi.dll / kernel32.dll
  * Linux    - /dev/hidraw*
  * fallback - the optional ``hid`` (hidapi) Python package, used on macOS or
               when explicitly requested with G502CTL_BACKEND=hidapi

HID++ uses two vendor reports:
  * 0x10 "short" report,  7 bytes total
  * 0x11 "long"  report, 20 bytes total
On Windows each one lives in its own top-level collection (usage page 0xFF00,
usage 0x0001 / 0x0002), so a Windows "device" here is a pair of handles.
"""
from __future__ import annotations

import os
import select
import sys
import time
from dataclasses import dataclass, field

LOGITECH_VID = 0x046D
REPORT_SHORT = 0x10
REPORT_LONG = 0x11
SHORT_LEN = 7
LONG_LEN = 20


class HIDError(IOError):
    pass


@dataclass
class DeviceInfo:
    vid: int
    pid: int
    product: str = ""
    serial: str = ""
    # backend-specific locator(s)
    paths: dict = field(default_factory=dict)

    def __str__(self) -> str:
        return f"{self.vid:04x}:{self.pid:04x} {self.product} {self.serial}".strip()


class Transport:
    def write(self, data: bytes) -> None:
        raise NotImplementedError

    def read(self, timeout: float) -> bytes | None:
        raise NotImplementedError

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# --------------------------------------------------------------------------
# Windows
# --------------------------------------------------------------------------
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _hid = ctypes.WinDLL("hid.dll")
    _setupapi = ctypes.WinDLL("setupapi.dll", use_last_error=True)
    _k32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("InterfaceClassGuid", GUID),
                    ("Flags", wintypes.DWORD), ("Reserved", ctypes.c_void_p)]

    class HIDD_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Size", wintypes.ULONG), ("VendorID", wintypes.USHORT),
                    ("ProductID", wintypes.USHORT), ("VersionNumber", wintypes.USHORT)]

    class HIDP_CAPS(ctypes.Structure):
        _fields_ = [("Usage", wintypes.USHORT), ("UsagePage", wintypes.USHORT),
                    ("InputReportByteLength", wintypes.USHORT),
                    ("OutputReportByteLength", wintypes.USHORT),
                    ("FeatureReportByteLength", wintypes.USHORT),
                    ("Reserved", wintypes.USHORT * 17),
                    ("rest", wintypes.USHORT * 10)]

    class OVERLAPPED(ctypes.Structure):
        _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p),
                    ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD),
                    ("hEvent", wintypes.HANDLE)]

    HANDLE = wintypes.HANDLE
    INVALID_HANDLE_VALUE = HANDLE(-1).value
    GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
    FILE_SHARE_READ, FILE_SHARE_WRITE = 1, 2
    OPEN_EXISTING = 3
    FILE_FLAG_OVERLAPPED = 0x40000000
    DIGCF_PRESENT, DIGCF_DEVICEINTERFACE = 0x2, 0x10
    ERROR_IO_PENDING = 997
    WAIT_OBJECT_0, WAIT_TIMEOUT = 0, 258

    _setupapi.SetupDiGetClassDevsW.restype = HANDLE
    _setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
    _setupapi.SetupDiEnumDeviceInterfaces.argtypes = [HANDLE, ctypes.c_void_p, ctypes.POINTER(GUID), wintypes.DWORD, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
    _setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [HANDLE, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA), ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    _setupapi.SetupDiDestroyDeviceInfoList.argtypes = [HANDLE]
    _k32.CreateFileW.restype = HANDLE
    _k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, HANDLE]
    _k32.CloseHandle.argtypes = [HANDLE]
    _k32.CreateEventW.restype = HANDLE
    _k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.ReadFile.argtypes = [HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(OVERLAPPED)]
    _k32.WriteFile.argtypes = [HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(OVERLAPPED)]
    _k32.GetOverlappedResult.argtypes = [HANDLE, ctypes.POINTER(OVERLAPPED), ctypes.POINTER(wintypes.DWORD), wintypes.BOOL]
    _k32.WaitForMultipleObjects.argtypes = [wintypes.DWORD, ctypes.POINTER(HANDLE), wintypes.BOOL, wintypes.DWORD]
    _k32.WaitForSingleObject.argtypes = [HANDLE, wintypes.DWORD]
    _k32.CancelIo.argtypes = [HANDLE]
    _k32.ResetEvent.argtypes = [HANDLE]
    _hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
    _hid.HidD_GetAttributes.argtypes = [HANDLE, ctypes.POINTER(HIDD_ATTRIBUTES)]
    _hid.HidD_GetPreparsedData.argtypes = [HANDLE, ctypes.POINTER(ctypes.c_void_p)]
    _hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
    _hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
    _hid.HidD_GetProductString.argtypes = [HANDLE, ctypes.c_void_p, wintypes.ULONG]
    _hid.HidD_GetSerialNumberString.argtypes = [HANDLE, ctypes.c_void_p, wintypes.ULONG]

    def _win_paths():
        guid = GUID()
        _hid.HidD_GetHidGuid(ctypes.byref(guid))
        hdev = _setupapi.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
        if hdev == INVALID_HANDLE_VALUE:
            return
        try:
            idx = 0
            while True:
                ifd = SP_DEVICE_INTERFACE_DATA()
                ifd.cbSize = ctypes.sizeof(ifd)
                if not _setupapi.SetupDiEnumDeviceInterfaces(hdev, None, ctypes.byref(guid), idx, ctypes.byref(ifd)):
                    break
                idx += 1
                need = wintypes.DWORD()
                _setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(ifd), None, 0, ctypes.byref(need), None)
                buf = ctypes.create_string_buffer(need.value)
                # cbSize of SP_DEVICE_INTERFACE_DETAIL_DATA_W: 8 on x64, 6 on x86
                ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
                if _setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, ctypes.byref(ifd), buf, need, None, None):
                    yield ctypes.wstring_at(ctypes.addressof(buf) + 4)
        finally:
            _setupapi.SetupDiDestroyDeviceInfoList(hdev)

    def _win_open(path: str, rw: bool = True):
        access = (GENERIC_READ | GENERIC_WRITE) if rw else 0
        h = _k32.CreateFileW(path, access, FILE_SHARE_READ | FILE_SHARE_WRITE, None,
                             OPEN_EXISTING, FILE_FLAG_OVERLAPPED, None)
        return None if h == INVALID_HANDLE_VALUE else h

    def _win_describe(path: str):
        h = _win_open(path, rw=False)
        if h is None:
            return None
        try:
            attr = HIDD_ATTRIBUTES()
            attr.Size = ctypes.sizeof(attr)
            if not _hid.HidD_GetAttributes(h, ctypes.byref(attr)):
                return None
            caps = HIDP_CAPS()
            pp = ctypes.c_void_p()
            if _hid.HidD_GetPreparsedData(h, ctypes.byref(pp)):
                _hid.HidP_GetCaps(pp, ctypes.byref(caps))
                _hid.HidD_FreePreparsedData(pp)
            sbuf = ctypes.create_unicode_buffer(128)
            product = sbuf.value if _hid.HidD_GetProductString(h, sbuf, ctypes.sizeof(sbuf)) else ""
            sbuf2 = ctypes.create_unicode_buffer(128)
            serial = sbuf2.value if _hid.HidD_GetSerialNumberString(h, sbuf2, ctypes.sizeof(sbuf2)) else ""
            return attr.VendorID, attr.ProductID, caps.UsagePage, caps.Usage, product, serial
        finally:
            _k32.CloseHandle(h)

    def _win_enumerate(vid: int = LOGITECH_VID):
        groups: dict[tuple, DeviceInfo] = {}
        for path in _win_paths():
            d = _win_describe(path)
            if not d:
                continue
            v, p, upage, usage, product, serial = d
            if v != vid or upage != 0xFF00 or usage not in (1, 2):
                continue
            # group collections of the same physical interface: path up to "&col"
            key = (v, p, path.lower().split("&col")[0])
            info = groups.setdefault(key, DeviceInfo(v, p, product, serial))
            info.paths["short" if usage == 1 else "long"] = path
        return list(groups.values())

    class _WinHandle:
        def __init__(self, path: str, report_len: int):
            self.h = _win_open(path)
            if self.h is None:
                raise HIDError(f"cannot open {path} (error {ctypes.get_last_error()})")
            self.len = report_len
            self.ev = _k32.CreateEventW(None, True, False, None)
            self.ov = OVERLAPPED()
            self.ov.hEvent = self.ev
            self.buf = ctypes.create_string_buffer(64)
            self.pending = False

        def arm(self):
            if self.pending:
                return
            _k32.ResetEvent(self.ev)
            n = wintypes.DWORD()
            ok = _k32.ReadFile(self.h, self.buf, self.len, ctypes.byref(n), ctypes.byref(self.ov))
            if not ok and ctypes.get_last_error() != ERROR_IO_PENDING:
                raise HIDError(f"ReadFile failed ({ctypes.get_last_error()})")
            self.pending = True

        def collect(self) -> bytes:
            n = wintypes.DWORD()
            ok = _k32.GetOverlappedResult(self.h, ctypes.byref(self.ov), ctypes.byref(n), False)
            self.pending = False
            if not ok:
                raise HIDError(f"read failed ({ctypes.get_last_error()})")
            return self.buf.raw[: n.value]

        def write(self, data: bytes):
            data = data.ljust(self.len, b"\0")
            ev = _k32.CreateEventW(None, True, False, None)
            ov = OVERLAPPED()
            ov.hEvent = ev
            n = wintypes.DWORD()
            try:
                ok = _k32.WriteFile(self.h, data, len(data), ctypes.byref(n), ctypes.byref(ov))
                if not ok:
                    if ctypes.get_last_error() != ERROR_IO_PENDING:
                        raise HIDError(f"WriteFile failed ({ctypes.get_last_error()})")
                    if _k32.WaitForSingleObject(ev, 1000) != WAIT_OBJECT_0:
                        _k32.CancelIo(self.h)
                        raise HIDError("write timeout")
                    _k32.GetOverlappedResult(self.h, ctypes.byref(ov), ctypes.byref(n), False)
            finally:
                _k32.CloseHandle(ev)

        def close(self):
            if self.h is not None:
                _k32.CancelIo(self.h)
                _k32.CloseHandle(self.h)
                _k32.CloseHandle(self.ev)
                self.h = None

    class WindowsTransport(Transport):
        def __init__(self, info: DeviceInfo):
            self.handles: dict[str, _WinHandle] = {}
            if "short" in info.paths:
                self.handles["short"] = _WinHandle(info.paths["short"], SHORT_LEN)
            if "long" in info.paths:
                self.handles["long"] = _WinHandle(info.paths["long"], LONG_LEN)
            if not self.handles:
                raise HIDError("device exposes no HID++ collections")

        def write(self, data: bytes) -> None:
            kind = "short" if data[0] == REPORT_SHORT else "long"
            h = self.handles.get(kind)
            if h is None:
                raise HIDError(f"device has no {kind} HID++ collection")
            h.write(data)

        def read(self, timeout: float) -> bytes | None:
            hs = list(self.handles.values())
            for h in hs:
                h.arm()
            arr = (HANDLE * len(hs))(*[h.ev for h in hs])
            r = _k32.WaitForMultipleObjects(len(hs), arr, False, max(0, int(timeout * 1000)))
            if r == WAIT_TIMEOUT or r >= len(hs):
                return None
            return hs[r].collect()

        def close(self) -> None:
            for h in self.handles.values():
                h.close()
            self.handles.clear()


# --------------------------------------------------------------------------
# Linux hidraw
# --------------------------------------------------------------------------
def _linux_enumerate(vid: int = LOGITECH_VID):
    out = []
    base = "/sys/class/hidraw"
    if not os.path.isdir(base):
        return out
    for node in sorted(os.listdir(base)):
        try:
            uevent = open(f"{base}/{node}/device/uevent").read()
            rdesc = open(f"{base}/{node}/device/report_descriptor", "rb").read()
        except OSError:
            continue
        kv = dict(line.split("=", 1) for line in uevent.splitlines() if "=" in line)
        hid_id = kv.get("HID_ID", "0:0:0").split(":")
        v, p = int(hid_id[1], 16), int(hid_id[2], 16)
        # vendor usage page 0xFF00 with report IDs 0x10/0x11
        if v != vid or b"\x06\x00\xff" not in rdesc or b"\x85\x11" not in rdesc:
            continue
        out.append(DeviceInfo(v, p, kv.get("HID_NAME", ""), kv.get("HID_UNIQ", ""), {"hidraw": f"/dev/{node}"}))
    return out


class HidrawTransport(Transport):
    def __init__(self, info: DeviceInfo):
        self.fd = os.open(info.paths["hidraw"], os.O_RDWR | os.O_NONBLOCK)

    def write(self, data: bytes) -> None:
        os.write(self.fd, data.ljust(SHORT_LEN if data[0] == REPORT_SHORT else LONG_LEN, b"\0"))

    def read(self, timeout: float) -> bytes | None:
        r, _, _ = select.select([self.fd], [], [], timeout)
        if not r:
            return None
        return os.read(self.fd, 64)

    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


# --------------------------------------------------------------------------
# hidapi fallback
# --------------------------------------------------------------------------
def _hidapi_enumerate(vid: int = LOGITECH_VID):
    import hid  # type: ignore
    out: dict[tuple, DeviceInfo] = {}
    for d in hid.enumerate(vid, 0):
        if d.get("usage_page") != 0xFF00 or d.get("usage") not in (1, 2):
            continue
        key = (d["vendor_id"], d["product_id"], d.get("interface_number"), d.get("serial_number"))
        info = out.setdefault(key, DeviceInfo(d["vendor_id"], d["product_id"], d.get("product_string") or "", d.get("serial_number") or ""))
        info.paths["short" if d["usage"] == 1 else "long"] = d["path"]
    return list(out.values())


class HidapiTransport(Transport):
    def __init__(self, info: DeviceInfo):
        import hid  # type: ignore
        self.devs = {}
        for k, p in info.paths.items():
            dev = hid.device()
            dev.open_path(p)
            dev.set_nonblocking(True)
            self.devs[k] = dev
        self._same = len({id(v) for v in self.devs.values()}) == 1

    def write(self, data: bytes) -> None:
        kind = "short" if data[0] == REPORT_SHORT else "long"
        dev = self.devs.get(kind) or next(iter(self.devs.values()))
        dev.write(list(data.ljust(SHORT_LEN if kind == "short" else LONG_LEN, b"\0")))

    def read(self, timeout: float) -> bytes | None:
        end = time.monotonic() + timeout
        while True:
            for dev in self.devs.values():
                d = dev.read(64)
                if d:
                    return bytes(d)
            if time.monotonic() >= end:
                return None
            time.sleep(0.001)

    def close(self) -> None:
        for d in self.devs.values():
            d.close()
        self.devs.clear()


def _backend_name() -> str:
    forced = os.environ.get("G502CTL_BACKEND")
    if forced:
        return forced
    if sys.platform == "win32":
        return "windows"
    if sys.platform.startswith("linux"):
        return "hidraw"
    return "hidapi"


def enumerate_devices(vid: int = LOGITECH_VID) -> list[DeviceInfo]:
    b = _backend_name()
    if b == "windows":
        return _win_enumerate(vid)
    if b == "hidraw":
        return _linux_enumerate(vid)
    return _hidapi_enumerate(vid)


def open_transport(info: DeviceInfo) -> Transport:
    b = _backend_name()
    if b == "windows":
        return WindowsTransport(info)
    if b == "hidraw":
        return HidrawTransport(info)
    return HidapiTransport(info)
