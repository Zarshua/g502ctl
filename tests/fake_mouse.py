"""A simulated G502 that speaks the 0x8100 subset of HID++ used by g502ctl."""
from __future__ import annotations

import json
import struct
from pathlib import Path

from g502ctl.hidpp import HIDPPError, ONBOARD_PROFILES

FIXTURE = Path(__file__).parent / "fixtures" / "g502hero_flash.json"


class FakeInfo:
    vid, pid, serial, product = 0x046D, 0xC08B, "TEST", "G502 HERO Gaming Mouse"


class FakeDevice:
    def __init__(self, fixture: Path = FIXTURE):
        doc = json.loads(fixture.read_text())
        self.desc = bytes.fromhex(doc["description"])
        self.sector_size = struct.unpack(">H", self.desc[7:9])[0]
        self.flash = {int(k, 16): bytearray.fromhex(v) for k, v in doc["sectors"].items()}
        self.mode = doc["mode"]
        self.current = doc["current_sector"]
        self.dpi_index = 0
        self.info = FakeInfo()
        self.write_log: list[int] = []
        self._w = None

    def has(self, fid):
        return fid == ONBOARD_PROFILES

    def call(self, fid, fn, params=b"", **kw):
        assert fid == ONBOARD_PROFILES
        p = bytes(params)
        if fn == 0:
            return self.desc
        if fn == 1:
            self.mode = p[0]
            return b""
        if fn == 2:
            return bytes([self.mode])
        if fn == 3:
            self.current = struct.unpack(">H", p[:2])[0]
            return b""
        if fn == 4:
            return struct.pack(">H", self.current)
        if fn == 5:
            s, off = struct.unpack(">HH", p[:4])
            if s not in self.flash or off > self.sector_size - 16:
                raise HIDPPError(2, fid, fn)
            return bytes(self.flash[s][off:off + 16])
        if fn == 6:
            s, off, n = struct.unpack(">HHH", p[:6])
            if s >= 0x100:
                raise HIDPPError(2, fid, fn)
            self._w = [s, off, n, bytearray()]
            return b""
        if fn == 7:
            self._w[3] += p[:16]
            return b""
        if fn == 8:
            s, off, n, buf = self._w
            sec = self.flash.setdefault(s, bytearray(self.sector_size))
            sec[off:off + n] = buf[:n]
            self.write_log.append(s)
            self._w = None
            return b""
        if fn == 11:
            return bytes([self.dpi_index])
        if fn == 12:
            self.dpi_index = p[0]
            return b""
        raise HIDPPError(7, fid, fn)
