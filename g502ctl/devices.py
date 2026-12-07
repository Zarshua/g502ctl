"""Per-model knowledge: button slot names and LED zone names.

Slot order is the order of the 4-byte bindings inside a profile sector.
The G502 HERO table was derived from that mouse's factory ROM profiles
(sector 0x0101: slot 5 = DPI shift, 6 = DPI down, 7 = DPI up, 8 = profile
cycle, 9/10 = wheel tilt) and matches the printed G-numbers on the shell.
"""
from __future__ import annotations

from dataclasses import dataclass, field

G502_BUTTONS = ["left", "right", "middle", "g4", "g5", "g6", "g7", "g8", "g9", "tilt_right", "tilt_left"]
G502_ALIASES = {
    "back": "g4", "forward": "g5", "sniper": "g6", "dpi_shift": "g6", "dpi_down": "g7",
    "dpi_up": "g8", "profile": "g9", "wheel_right": "tilt_right", "wheel_left": "tilt_left",
}
G502_POINTS = {
    "left": (365, 683), "right": (172, 612), "middle": (398, 470),
    "tilt_right": (335, 450), "tilt_left": (490, 520),  # the arrows either side of the wheel
    "g4": (988, 495), "g5": (866, 588), "g6": (772, 728),  # thumb: back, forward, sniper
    "g7": (707, 563), "g8": (567, 658),  # beside the left click: rear, front
    "g9": (630, 325),  # behind the wheel-mode button
}
G502_DESCRIPTIONS = {
    "left": "Left click", "right": "Right click", "middle": "Wheel click", "g4": "Thumb back",
    "g5": "Thumb forward", "g6": "Thumb sniper button", "g7": "Left of left click, rear (DPI down)",
    "g8": "Left of left click, front (DPI up)", "g9": "Behind the wheel (profile)",
    "tilt_right": "Wheel tilt right", "tilt_left": "Wheel tilt left",
}


@dataclass
class Model:
    name: str
    buttons: list[str]
    aliases: dict[str, str] = field(default_factory=dict)
    descriptions: dict[str, str] = field(default_factory=dict)
    verified: bool = False
    # Physical zone for each LED slot in a profile sector (bytes 208.., 219..).
    # This order is NOT the 0x8070 zone index order: on the G502 HERO 0x8070
    # lists primary first, but profile slot 0 drives the logo (seen on hardware).
    led_slots: list[str] | None = None
    # Where each button's marker sits on a 1200x1200 three-quarter product photo
    # (front/cable to the lower left, palm and logo to the upper right). The GUI
    # draws its button editor around that picture, or around an outline if absent.
    button_points: dict[str, tuple[int, int]] | None = None
    artwork: str | None = None  # key into artwork.DRAWINGS, drawn in the same space as button_points


MODELS = {
    0xC08B: Model("G502 HERO", G502_BUTTONS, G502_ALIASES, G502_DESCRIPTIONS, verified=True,
                  led_slots=["logo", "primary"], button_points=G502_POINTS, artwork="g502"),
    # Same shell and button layout; the layout is expected to match but has not been checked on hardware.
    0xC08D: Model("G502 LIGHTSPEED (wired)", G502_BUTTONS, G502_ALIASES, G502_DESCRIPTIONS,
                  button_points=G502_POINTS, artwork="g502"),
    0xC332: Model("G502 Proteus Spectrum", G502_BUTTONS, G502_ALIASES, G502_DESCRIPTIONS,
                  button_points=G502_POINTS, artwork="g502"),
    0xC07D: Model("G502 Proteus Core", G502_BUTTONS, G502_ALIASES, G502_DESCRIPTIONS,
                  button_points=G502_POINTS, artwork="g502"),
}

# HID++ 0x8070 zone "location" values
LED_LOCATIONS = {1: "primary", 2: "logo", 3: "left", 4: "right", 5: "combined", 6: "primary1",
                 7: "primary2", 8: "primary3", 9: "primary4", 10: "primary5", 11: "primary6"}
LED_ALIASES = {"dpi": "primary"}


def model_for(pid: int, button_count: int) -> Model:
    m = MODELS.get(pid)
    if m and len(m.buttons) == button_count:
        return m
    return Model(f"unknown {pid:04x}", [f"button{i}" for i in range(button_count)])


def slot_of(model: Model, name: str) -> int:
    key = name.strip().lower()
    key = model.aliases.get(key, key)
    if key in model.buttons:
        return model.buttons.index(key)
    if key.startswith("button") and key[6:].isdigit():
        key = key[6:]
    if key.isdigit() and int(key) < len(model.buttons):
        return int(key)
    raise KeyError(f"unknown button {name!r}; known: {', '.join(model.buttons)}")
