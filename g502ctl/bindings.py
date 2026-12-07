"""Button binding encoding for HID++ 2.0 onboard profiles (4 bytes per button).

    80 00 00 00            disabled (HID, no-op)
    80 01 HH LL            mouse buttons, big-endian bitmask (bit0 = left)
    80 02 MM KK            keyboard: modifier bitmap MM, HID usage KK
    80 03 HH LL            consumer control usage (big-endian)
    90 SS xx xx            special function SS (see SPECIALS)
    00 PP 00 OO            macro stored at sector PP, offset OO (kept as-is)
    FF FF FF FF            unprogrammed: device falls back to its default

Text syntax used in config files and on the command line:
    button:left | button:right | button:middle | button:back | button:forward | button:6 ...
    key:ctrl+c | key:f4 | key:ctrl+shift+tab | key:0x2c
    consumer:volume_up | consumer:0x00e9
    special:gshift | special:dpi_up | ...
    disabled | default | macro:PP:OO | raw:80020106
"""
from __future__ import annotations

MOUSE_BUTTONS = {"left": 0, "right": 1, "middle": 2, "back": 3, "forward": 4}

# Special function codes. 0x0B (G-shift) and the alternate button table it
# activates were confirmed against the G502 HERO factory ROM profile 0x0103.
SPECIALS = {
    0x01: "wheel_left",
    0x02: "wheel_right",
    0x03: "dpi_up",
    0x04: "dpi_down",
    0x05: "dpi_cycle",
    0x06: "dpi_default",
    0x07: "dpi_shift",       # "sniper": hold for the shift DPI
    0x08: "profile_next",
    0x09: "profile_prev",
    0x0A: "profile_cycle",
    0x0B: "gshift",          # hold to use the G-shift (alternate) button table
    0x0C: "battery",
}
SPECIAL_CODES = {v: k for k, v in SPECIALS.items()}
SPECIAL_CODES.update({"g-shift": 0x0B, "g_shift": 0x0B, "sniper": 0x07, "dpi_next": 0x05})

MODIFIERS = {"ctrl": 0x01, "lctrl": 0x01, "shift": 0x02, "lshift": 0x02, "alt": 0x04, "lalt": 0x04,
             "gui": 0x08, "win": 0x08, "super": 0x08, "meta": 0x08, "cmd": 0x08,
             "rctrl": 0x10, "rshift": 0x20, "ralt": 0x40, "altgr": 0x40, "rgui": 0x80, "rwin": 0x80}
MOD_NAMES = [(0x01, "ctrl"), (0x02, "shift"), (0x04, "alt"), (0x08, "gui"),
             (0x10, "rctrl"), (0x20, "rshift"), (0x40, "ralt"), (0x80, "rgui")]

# HID keyboard usage page (0x07)
KEYS: dict[str, int] = {}
for i, c in enumerate("abcdefghijklmnopqrstuvwxyz"):
    KEYS[c] = 0x04 + i
for i, c in enumerate("1234567890"):
    KEYS[c] = 0x1E + i
KEYS.update({
    "enter": 0x28, "esc": 0x29, "backspace": 0x2A, "tab": 0x2B, "space": 0x2C, "minus": 0x2D,
    "equal": 0x2E, "lbracket": 0x2F, "rbracket": 0x30, "backslash": 0x31, "semicolon": 0x33,
    "quote": 0x34, "grave": 0x35, "comma": 0x36, "period": 0x37, "slash": 0x38, "capslock": 0x39,
    "printscreen": 0x46, "scrolllock": 0x47, "pause": 0x48, "insert": 0x49, "home": 0x4A,
    "pageup": 0x4B, "delete": 0x4C, "end": 0x4D, "pagedown": 0x4E, "right": 0x4F, "left": 0x50,
    "down": 0x51, "up": 0x52, "numlock": 0x53, "kp_divide": 0x54, "kp_multiply": 0x55,
    "kp_minus": 0x56, "kp_plus": 0x57, "kp_enter": 0x58, "kp_period": 0x63, "application": 0x65,
    "mute": 0x7F, "volumeup": 0x80, "volumedown": 0x81,
})
for i in range(12):
    KEYS[f"f{i + 1}"] = 0x3A + i
for i in range(12):
    KEYS[f"f{i + 13}"] = 0x68 + i
for i in range(9):
    KEYS[f"kp_{i + 1}"] = 0x59 + i
KEYS["kp_0"] = 0x62
KEY_ALIASES = {"return": "enter", "escape": "esc", "del": "delete", "ins": "insert", "pgup": "pageup",
               "pgdn": "pagedown", "-": "minus", "=": "equal", "[": "lbracket", "]": "rbracket",
               "\\": "backslash", ";": "semicolon", "'": "quote", "`": "grave", ",": "comma",
               ".": "period", "/": "slash", "menu": "application", "prtsc": "printscreen"}
KEY_NAMES = {v: k for k, v in KEYS.items()}

CONSUMER = {
    "play_pause": 0x00CD, "next_track": 0x00B5, "prev_track": 0x00B6, "stop": 0x00B7,
    "mute": 0x00E2, "volume_up": 0x00E9, "volume_down": 0x00EA, "calculator": 0x0192,
    "mail": 0x018A, "browser_home": 0x0223, "browser_back": 0x0224, "browser_forward": 0x0225,
    "browser_refresh": 0x0227, "my_computer": 0x0194,
}
CONSUMER_NAMES = {v: k for k, v in CONSUMER.items()}

DEFAULT = b"\xff\xff\xff\xff"
DISABLED = b"\x80\x00\x00\x00"


class BindingError(ValueError):
    pass


def _num(s: str) -> int:
    return int(s, 0)


def encode(text: str) -> bytes:
    """Parse a binding string into its 4-byte encoding."""
    t = text.strip().lower()
    if t in ("default", "unset"):
        return DEFAULT
    if t in ("disabled", "none", "off"):
        return DISABLED
    kind, _, arg = t.partition(":")
    if not arg:
        # allow bare special / mouse button names
        if t in SPECIAL_CODES:
            kind, arg = "special", t
        elif t in MOUSE_BUTTONS:
            kind, arg = "button", t
        else:
            raise BindingError(f"cannot parse binding {text!r}")
    if kind in ("button", "mouse"):
        mask = 0
        for part in arg.split("+"):
            if part in MOUSE_BUTTONS:
                bit = MOUSE_BUTTONS[part]
            else:
                n = _num(part)
                if not 1 <= n <= 16:
                    raise BindingError(f"mouse button number out of range: {part}")
                bit = n - 1
            mask |= 1 << bit
        return bytes([0x80, 0x01]) + mask.to_bytes(2, "big")
    if kind in ("key", "keyboard"):
        mods = 0
        key = 0
        *head, last = arg.split("+")
        for part in head:
            if part not in MODIFIERS:
                raise BindingError(f"{part!r} is not a modifier (ctrl, shift, alt, gui, rctrl, ...)")
            mods |= MODIFIERS[part]
        name = KEY_ALIASES.get(last, last)
        if name in KEYS:
            key = KEYS[name]
        elif name in MODIFIERS:  # modifier-only binding, e.g. key:shift
            mods |= MODIFIERS[name]
        else:
            try:
                key = _num(name)
            except ValueError:
                raise BindingError(f"unknown key {last!r}") from None
            if not 0 < key < 0x100:
                raise BindingError(f"key usage out of range: {last!r}")
        return bytes([0x80, 0x02, mods, key])
    if kind == "consumer":
        code = CONSUMER.get(arg)
        if code is None:
            code = _num(arg)
        return bytes([0x80, 0x03]) + code.to_bytes(2, "big")
    if kind == "special":
        code = SPECIAL_CODES.get(arg)
        if code is None:
            code = _num(arg)
        return bytes([0x90, code, 0xFF, 0xFF])
    if kind == "macro":
        page, _, off = arg.partition(":")
        return bytes([0x00, _num(page), 0x00, _num(off or "0")])
    if kind == "raw":
        b = bytes.fromhex(arg.replace(" ", ""))
        if len(b) != 4:
            raise BindingError("raw binding must be exactly 4 bytes")
        return b
    raise BindingError(f"unknown binding type {kind!r}")


def decode(b: bytes) -> str:
    """Render a 4-byte binding as text. decode(encode(s)) is stable."""
    b = bytes(b)
    if b == DEFAULT:
        return "default"
    t = b[0]
    if t == 0x80:
        sub = b[1]
        if sub == 0x00:
            return "disabled" if b[2:] == b"\0\0" else "raw:" + b.hex()
        if sub == 0x01:
            mask = int.from_bytes(b[2:4], "big")
            if not mask:
                return "raw:" + b.hex()
            names = []
            inv = {v: k for k, v in MOUSE_BUTTONS.items()}
            for bit in range(16):
                if mask & (1 << bit):
                    names.append(inv.get(bit, str(bit + 1)))
            return "button:" + "+".join(names)
        if sub == 0x02:
            mods = [n for m, n in MOD_NAMES if b[2] & m]
            key = KEY_NAMES.get(b[3], f"0x{b[3]:02x}") if b[3] else None
            parts = mods + ([key] if key else [])
            return "key:" + "+".join(parts) if parts else "raw:" + b.hex()
        if sub == 0x03:
            code = int.from_bytes(b[2:4], "big")
            return "consumer:" + CONSUMER_NAMES.get(code, f"0x{code:04x}")
    if t == 0x90:
        name = SPECIALS.get(b[1])
        # G HUB sometimes leaves trailing bytes other than FF FF (e.g. 90 07 ff 00).
        # They are ignored here; same_action() lets a round trip keep them.
        return "special:" + name if name else "raw:" + b.hex()
    if t == 0x00 and b[2] == 0:
        return f"macro:{b[1]}:{b[3]}"
    return "raw:" + b.hex()


def same_action(a: bytes, b: bytes) -> bool:
    """True when two encodings do the same thing (ignores unused trailing bytes of specials)."""
    a, b = bytes(a), bytes(b)
    if a[0] == 0x90 and b[0] == 0x90:
        return a[1] == b[1]
    return a == b
