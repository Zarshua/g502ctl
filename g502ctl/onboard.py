"""HID++ 2.0 feature 0x8100 "Onboard Profiles": flash access and the profile format.

Functions (verified on a G502 HERO, firmware U1 27.03):
    0 getDescription     -> memory_model, profile_format, macro_format, profile_count,
                            profile_count_oob, button_count, sector_count, sector_size(BE16),
                            mechanical_layout, various_info
    1 setMode(m)         1 = onboard (profiles in flash drive the mouse), 2 = host (software)
    2 getMode
    3 setCurrentProfile(sector BE16)
    4 getCurrentProfile  -> sector BE16
    5 memoryRead(sector BE16, offset BE16) -> 16 bytes (offset must be <= size-16)
    6 memoryAddrWrite(sector BE16, offset BE16, length BE16)
    7 memoryWrite(16 bytes)
    8 memoryWriteEnd
   11 getCurrentDpiIndex
   12 setCurrentDpiIndex(i)

Sector 0x0000 is the profile directory, 0x0001.. hold user profiles and macros,
0x0100 + n are read-only factory (ROM) copies. Writable sectors end in a
big-endian CRC-16/CCITT (poly 0x1021, init 0xFFFF) over the preceding bytes.

Profile sector layout (profile format 1..3, 256-byte sector):
      0  report rate (ms between reports: 1 = 1000 Hz)
      1  default DPI index
      2  DPI-shift (sniper) DPI index
   3-12  5 x DPI, little-endian, 0x0000 / 0xFFFF = unused
  13-15  profile colour (unused by the G502)
  16-31  power / misc settings (preserved untouched)
  32-95  16 x 4-byte button bindings
 96-159  16 x 4-byte G-shift bindings: used while a button bound to special 0x0B is held
160-207  profile name, UTF-16LE, 24 characters
208-229  2 x 11-byte LED effect (G502 HERO: slot 0 logo, slot 1 primary/DPI)
230-251  2 x 11-byte second LED copy, shown after a profile switch (keep equal to 208-229)
254-255  CRC
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

from . import bindings
from .hidpp import ONBOARD_PROFILES, Device, HIDPPError

MODE_ONBOARD = 1
MODE_HOST = 2
ROM_BASE = 0x0100

OFF_RATE, OFF_DPI_DEFAULT, OFF_DPI_SHIFT, OFF_DPI = 0, 1, 2, 3
DPI_SLOTS = 5
OFF_BUTTONS, OFF_GSHIFT, BUTTON_SLOTS = 32, 96, 16
OFF_NAME, NAME_BYTES = 160, 48
OFF_LEDS, OFF_ALT_LEDS, LED_BYTES, LED_ZONES = 208, 230, 11, 2
SUPPORTED_PROFILE_FORMATS = (1, 2, 3)


def crc16(data: bytes, crc: int = 0xFFFF) -> int:
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def seal(sector: bytes | bytearray) -> bytes:
    s = bytearray(sector)
    s[-2:] = crc16(bytes(s[:-2])).to_bytes(2, "big")
    return bytes(s)


def crc_ok(sector: bytes) -> bool:
    return crc16(sector[:-2]) == int.from_bytes(sector[-2:], "big")


@dataclass
class Description:
    memory_model: int
    profile_format: int
    macro_format: int
    profile_count: int
    profile_count_oob: int
    button_count: int
    sector_count: int
    sector_size: int
    mechanical_layout: int
    various_info: int

    @classmethod
    def parse(cls, r: bytes) -> "Description":
        return cls(r[0], r[1], r[2], r[3], r[4], r[5], r[6], struct.unpack(">H", r[7:9])[0], r[9], r[10])

    @property
    def has_gshift(self) -> bool:
        return bool(self.mechanical_layout & 0x02)

    @property
    def has_dpi_shift(self) -> bool:
        return bool(self.mechanical_layout & 0x08)


# --------------------------------------------------------------------------
# LED effects (11 bytes)
# --------------------------------------------------------------------------
LED_MODES = {0x00: "off", 0x01: "fixed", 0x03: "cycle", 0x0A: "breathing"}
LED_MODE_CODES = {v: k for k, v in LED_MODES.items()}


def led_decode(b: bytes) -> dict:
    b = bytes(b)
    mode = LED_MODES.get(b[0])
    if b == b"\xff" * LED_BYTES:
        return {"mode": "default"}
    if mode == "off":
        return {"mode": "off"}
    if mode == "fixed":
        return {"mode": "fixed", "color": "#" + b[1:4].hex()}
    if mode == "cycle":
        return {"mode": "cycle", "period_ms": struct.unpack(">H", b[6:8])[0], "brightness": b[8] or 100}
    if mode == "breathing":
        return {"mode": "breathing", "color": "#" + b[1:4].hex(),
                "period_ms": struct.unpack(">H", b[4:6])[0], "brightness": b[7] or 100}
    return {"mode": "raw", "raw": b.hex()}


def _color(s: str) -> bytes:
    s = s.strip().lstrip("#")
    if len(s) != 6:
        raise ValueError(f"colour must be #rrggbb, got {s!r}")
    return bytes.fromhex(s)


def _brightness(v) -> int:
    v = int(v)
    if not 1 <= v <= 100:
        raise ValueError("brightness must be 1..100")
    return 0 if v == 100 else v  # firmware stores 0 for "full"


def _period(v) -> int:
    v = int(v)
    if not 100 <= v <= 65535:
        raise ValueError("period_ms must be 100..65535")
    return v


def led_encode(d: dict, old: bytes | None = None) -> bytes:
    if old is not None and led_decode(old) == d:
        return bytes(old)  # unchanged: keep exact bytes
    mode = d.get("mode", "fixed")
    out = bytearray(LED_BYTES)
    if mode == "default":
        return b"\xff" * LED_BYTES
    if mode == "raw":
        raw = bytes.fromhex(d["raw"])
        if len(raw) != LED_BYTES:
            raise ValueError("raw LED effect must be 11 bytes")
        return raw
    if mode not in LED_MODE_CODES:
        raise ValueError(f"unknown LED mode {mode!r}; use off, fixed, cycle, breathing")
    out[0] = LED_MODE_CODES[mode]
    if mode == "fixed":
        out[1:4] = _color(d.get("color", "#ffffff"))
    elif mode == "cycle":
        out[6:8] = _period(d.get("period_ms", 8000)).to_bytes(2, "big")
        out[8] = _brightness(d.get("brightness", 100))
    elif mode == "breathing":
        out[1:4] = _color(d.get("color", "#ffffff"))
        out[4:6] = _period(d.get("period_ms", 8000)).to_bytes(2, "big")
        out[7] = _brightness(d.get("brightness", 100))
    return bytes(out)


# --------------------------------------------------------------------------
# Profile
# --------------------------------------------------------------------------
@dataclass
class Profile:
    """A profile sector. Unknown bytes are kept exactly as read."""
    data: bytearray
    sector: int = 0

    @classmethod
    def from_bytes(cls, b: bytes, sector: int = 0) -> "Profile":
        return cls(bytearray(b), sector)

    def to_bytes(self) -> bytes:
        return seal(self.data)

    # report rate -------------------------------------------------------
    @property
    def report_rate(self) -> int:
        ms = self.data[OFF_RATE]
        return 1000 // ms if 1 <= ms <= 8 else 0

    @report_rate.setter
    def report_rate(self, hz: int):
        if hz not in (125, 250, 500, 1000):
            raise ValueError("report rate must be 125, 250, 500 or 1000 Hz")
        self.data[OFF_RATE] = 1000 // hz

    # dpi -----------------------------------------------------------------
    @property
    def dpi(self) -> list[int]:
        out = []
        for i in range(DPI_SLOTS):
            v = struct.unpack_from("<H", self.data, OFF_DPI + 2 * i)[0]
            out.append(0 if v == 0xFFFF else v)
        return out

    def set_dpi(self, values: list[int], lo: int = 100, hi: int = 25600, step: int = 50):
        if not 1 <= len(values) <= DPI_SLOTS:
            raise ValueError(f"1..{DPI_SLOTS} DPI values required")
        for v in values:
            if not lo <= v <= hi or (step and (v - lo) % step):
                raise ValueError(f"DPI {v} outside {lo}..{hi} in steps of {step}")
        padded = list(values) + [0] * (DPI_SLOTS - len(values))
        for i, v in enumerate(padded):
            struct.pack_into("<H", self.data, OFF_DPI + 2 * i, v)
        n = len(values)
        if self.data[OFF_DPI_DEFAULT] >= n:
            self.data[OFF_DPI_DEFAULT] = 0
        if self.data[OFF_DPI_SHIFT] >= n:
            self.data[OFF_DPI_SHIFT] = 0

    @property
    def default_dpi_index(self) -> int:
        return self.data[OFF_DPI_DEFAULT]

    @default_dpi_index.setter
    def default_dpi_index(self, i: int):
        self._check_dpi_index(i)
        self.data[OFF_DPI_DEFAULT] = i

    @property
    def shift_dpi_index(self) -> int:
        return self.data[OFF_DPI_SHIFT]

    @shift_dpi_index.setter
    def shift_dpi_index(self, i: int):
        self._check_dpi_index(i)
        self.data[OFF_DPI_SHIFT] = i

    def _check_dpi_index(self, i: int):
        n = sum(1 for v in self.dpi if v)
        if not 0 <= i < max(n, 1):
            raise ValueError(f"DPI index {i} out of range (profile has {n} DPI levels)")

    # buttons -------------------------------------------------------------
    def binding(self, slot: int, gshift: bool = False) -> bytes:
        off = (OFF_GSHIFT if gshift else OFF_BUTTONS) + 4 * slot
        return bytes(self.data[off:off + 4])

    def set_binding(self, slot: int, value: bytes, gshift: bool = False):
        if not 0 <= slot < BUTTON_SLOTS:
            raise ValueError("button slot out of range")
        if bindings.same_action(self.binding(slot, gshift), value):
            return  # keep the exact existing bytes
        off = (OFF_GSHIFT if gshift else OFF_BUTTONS) + 4 * slot
        self.data[off:off + 4] = value

    def gshift_buttons(self, count: int) -> list[int]:
        """Slots whose normal binding is the G-shift special."""
        return [i for i in range(count) if self.binding(i)[:2] == b"\x90\x0b"]

    # name ----------------------------------------------------------------
    @property
    def name(self) -> str:
        raw = bytes(self.data[OFF_NAME:OFF_NAME + NAME_BYTES])
        if raw == b"\xff" * NAME_BYTES:
            return ""
        return raw.decode("utf-16-le", "replace").split("\0", 1)[0]

    @name.setter
    def name(self, s: str):
        enc = s.encode("utf-16-le")
        if len(enc) > NAME_BYTES:
            raise ValueError("profile name is limited to 24 characters")
        self.data[OFF_NAME:OFF_NAME + NAME_BYTES] = enc.ljust(NAME_BYTES, b"\0")

    # leds ----------------------------------------------------------------
    def led(self, zone: int, alt: bool = False) -> bytes:
        off = (OFF_ALT_LEDS if alt else OFF_LEDS) + LED_BYTES * zone
        return bytes(self.data[off:off + LED_BYTES])

    def set_led(self, zone: int, value: bytes, alt: bool = False):
        off = (OFF_ALT_LEDS if alt else OFF_LEDS) + LED_BYTES * zone
        self.data[off:off + LED_BYTES] = value


# --------------------------------------------------------------------------
# Directory
# --------------------------------------------------------------------------
@dataclass
class DirEntry:
    sector: int
    enabled: bool
    extra: int = 0


def parse_directory(b: bytes, max_entries: int) -> list[DirEntry]:
    out = []
    for i in range(max_entries):
        sector = struct.unpack_from(">H", b, 4 * i)[0]
        if sector == 0xFFFF:
            break
        out.append(DirEntry(sector, bool(b[4 * i + 2]), b[4 * i + 3]))
    return out


def build_directory(entries: list[DirEntry], size: int) -> bytes:
    out = bytearray(b"\xff" * size)
    for i, e in enumerate(entries):
        struct.pack_into(">HBB", out, 4 * i, e.sector, 1 if e.enabled else 0, e.extra & 0xFF)
    struct.pack_into(">HBB", out, 4 * len(entries), 0xFFFF, 0, 0)
    return seal(out)


# --------------------------------------------------------------------------
# Device access
# --------------------------------------------------------------------------
class OnboardProfiles:
    def __init__(self, dev: Device):
        self.dev = dev
        if not dev.has(ONBOARD_PROFILES):
            raise HIDPPError(9, ONBOARD_PROFILES, 0)
        self.desc = Description.parse(self._call(0))

    def _call(self, fn: int, params: bytes = b"") -> bytes:
        return self.dev.call(ONBOARD_PROFILES, fn, params)

    # mode / live state ---------------------------------------------------
    def get_mode(self) -> int:
        return self._call(2)[0]

    def set_mode(self, mode: int):
        self._call(1, bytes([mode]))

    def get_current_sector(self) -> int:
        return struct.unpack(">H", self._call(4)[:2])[0]

    def set_current_sector(self, sector: int):
        self._call(3, struct.pack(">H", sector))

    def get_dpi_index(self) -> int:
        return self._call(11)[0]

    def set_dpi_index(self, i: int):
        self._call(12, bytes([i]))

    # raw flash -----------------------------------------------------------
    def read_sector(self, sector: int) -> bytes:
        size = self.desc.sector_size
        out = bytearray(size)
        offsets = list(range(0, size - 16, 16)) + [size - 16]
        for off in offsets:
            out[off:off + 16] = self._call(5, struct.pack(">HH", sector, off))[:16]
        return bytes(out)

    def write_sector(self, sector: int, data: bytes, verify: bool = True):
        size = self.desc.sector_size
        if sector >= ROM_BASE:
            raise ValueError("refusing to write a ROM sector")
        if sector >= self.desc.sector_count:
            raise ValueError(f"sector {sector} beyond sector_count {self.desc.sector_count}")
        if len(data) != size:
            raise ValueError(f"sector data must be {size} bytes")
        if not crc_ok(data):
            raise ValueError("sector CRC is wrong (use seal())")
        self._call(6, struct.pack(">HHH", sector, 0, size))
        for off in range(0, size, 16):
            self._call(7, data[off:off + 16].ljust(16, b"\0"))
        self._call(8)
        if verify:
            back = self.read_sector(sector)
            if back != data:
                raise IOError(f"verify failed for sector 0x{sector:04x}")

    # structured access ---------------------------------------------------
    def read_directory(self) -> list[DirEntry]:
        return parse_directory(self.read_sector(0), self.desc.profile_count)

    def rom_directory(self) -> list[DirEntry]:
        return parse_directory(self.read_sector(ROM_BASE), self.desc.profile_count_oob)

    def sector_for_slot(self, slot: int, directory: list[DirEntry] | None = None) -> int:
        """slot is 1-based, as shown on the mouse and in G HUB."""
        directory = self.read_directory() if directory is None else directory
        if 1 <= slot <= len(directory):
            return directory[slot - 1].sector
        return slot

    def read_profile(self, slot: int, directory: list[DirEntry] | None = None) -> Profile:
        sector = self.sector_for_slot(slot, directory)
        data = self.read_sector(sector)
        if not crc_ok(data):
            # empty / never written: start from the factory profile for that slot
            return self.read_rom_profile(slot, sector)
        return Profile.from_bytes(data, sector)

    def read_rom_profile(self, slot: int, target_sector: int | None = None) -> Profile:
        rom_count = max(1, self.desc.profile_count_oob)
        rom = self.read_sector(ROM_BASE + ((slot - 1) % rom_count) + 1)
        p = Profile.from_bytes(rom, target_sector if target_sector is not None else slot)
        # ROM sectors are not CRC-sealed and use FF padding for the name
        if bytes(p.data[OFF_NAME:OFF_NAME + NAME_BYTES]) == b"\xff" * NAME_BYTES:
            p.data[OFF_NAME:OFF_NAME + NAME_BYTES] = bytes(NAME_BYTES)
        return p

    def backup(self) -> dict[int, bytes]:
        """Read every writable sector."""
        out = {}
        for s in range(self.desc.sector_count):
            try:
                out[s] = self.read_sector(s)
            except HIDPPError:
                pass
        return out
