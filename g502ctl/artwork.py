"""Original illustration of a G502-style mouse, drawn with Tk canvas shapes.

This drawing was made for g502ctl and is MIT licensed with the rest of the
project. It is a simplified three-quarter view (cable to the lower left, palm
to the upper right). Its coordinates use the same 1200x1200 space as
Model.button_points, so the button markers land on the drawn buttons.
It has no maker's logo: the logo light is drawn as a plain ring.
"""
from __future__ import annotations

from typing import Callable

XY = Callable[[float, float], tuple[float, float]]

BODY = "#202226"
SHELL = "#2c2f34"
KEY = "#363a40"
KEY_EDGE = "#4b5058"
SHADOW = "#e4e4e4"
UNLIT = "#3c3f44"

# Shapes in photo space. Each is (points, fill, outline).
SHAPES: list[tuple[list[tuple[int, int]], str, str]] = [
    # side wall / base
    ([(95, 690), (110, 600), (200, 520), (330, 410), (470, 330), (640, 290), (820, 280), (980, 300), (1090, 350),
      (1170, 430), (1185, 520), (1150, 600), (1120, 700), (1060, 770), (900, 800), (720, 840), (520, 845),
      (330, 800), (180, 760)], BODY, "#15161a"),
    # top shell and palm rest
    ([(170, 600), (300, 470), (460, 370), (640, 320), (820, 300), (960, 320), (1060, 380), (1100, 450),
      (1060, 500), (960, 470), (820, 460), (660, 500), (500, 560), (340, 625), (220, 665)], SHELL, SHELL),
    # right click (front left of the picture)
    ([(100, 660), (130, 590), (230, 520), (335, 465), (375, 515), (265, 600), (150, 690)], KEY, KEY_EDGE),
    # left click
    ([(190, 720), (300, 640), (420, 585), (525, 560), (505, 620), (400, 680), (270, 745)], KEY, KEY_EDGE),
    # wheel-mode button (not programmable) and G9 behind it
    ([(495, 372), (555, 335), (585, 352), (528, 393)], KEY, KEY_EDGE),
    ([(588, 333), (650, 298), (690, 318), (630, 356)], KEY, KEY_EDGE),
    # G8 (front) and G7 (rear), beside the left click
    ([(470, 690), (560, 625), (640, 602), (602, 668), (500, 710)], KEY, KEY_EDGE),
    ([(622, 600), (700, 535), (772, 512), (742, 580), (652, 622)], KEY, KEY_EDGE),
    # DPI light panel
    ([(800, 525), (858, 412), (918, 400), (878, 522)], "#26282c", KEY_EDGE),
    # thumb buttons: G4 back, G5 forward, G6 sniper
    ([(930, 512), (1000, 472), (1060, 462), (1040, 502), (960, 532)], KEY, KEY_EDGE),
    ([(800, 612), (880, 562), (932, 552), (910, 592), (830, 627)], KEY, KEY_EDGE),
    ([(700, 762), (770, 702), (842, 690), (822, 742), (730, 777)], "#3a3437", "#5a4f54"),
]
WHEEL_CENTER, WHEEL_AXIS, WHEEL_SIDE = (398, 470), (0.37, -0.93), (0.93, 0.37)
DPI_BARS = [((828, 508), (852, 500)), ((852, 472), (876, 464)), ((876, 436), (900, 428))]
LOGO = (1010, 345, 36)  # centre x, centre y, radius


def draw_g502(canvas, xy: XY) -> dict[str, list[int]]:
    """Draw the mouse. Returns the canvas items of each LED zone, to recolour with led_colour()."""
    sx0, sy = xy(650, 805)
    sx1, _ = xy(1170, 805)
    rx = sx1 - sx0
    canvas.create_oval(sx0 - rx, sy - rx * 0.14, sx0 + rx, sy + rx * 0.14, fill=SHADOW, outline="")
    # cable
    cable = [xy(*p) for p in [(130, 715), (90, 760), (40, 830), (0, 900)]]
    canvas.create_line(*[c for p in cable for c in p], fill="#1a1a1a", width=5, smooth=True, capstyle="round")
    for pts, fill, outline in SHAPES:
        canvas.create_polygon(*[c for p in pts for c in xy(*p)], fill=fill, outline=outline, smooth=True,
                              splinesteps=8, width=1)
    # scroll wheel: a rounded slab with grooves
    cx, cy = WHEEL_CENTER
    (ax, ay), (bx, by) = WHEEL_AXIS, WHEEL_SIDE
    corners = [(cx + ax * l + bx * w, cy + ay * l + by * w) for l, w in ((100, -32), (100, 32), (-100, 32), (-100, -32))]
    canvas.create_polygon(*[c for p in corners for c in xy(*p)], fill="#4d5157", outline="#6b7078", smooth=True,
                          splinesteps=6)
    for l in range(-84, 85, 14):
        p1 = xy(cx + ax * l - bx * 27, cy + ay * l - by * 27)
        p2 = xy(cx + ax * l + bx * 27, cy + ay * l + by * 27)
        canvas.create_line(*p1, *p2, fill="#33363b", width=2)
    # tilt arrows, from the wheel's sides out to the tilt markers
    for tip, sign in (((335, 450), -1), ((490, 520), 1)):
        base = (cx + bx * 38 * sign, cy + by * 38 * sign)
        canvas.create_line(*xy(*base), *xy(*tip), fill="#8a9099", width=2, arrow="last", arrowshape=(7, 8, 3))
    leds = {"primary": [], "logo": []}
    for a, b in DPI_BARS:
        leds["primary"].append(canvas.create_line(*xy(*a), *xy(*b), fill=UNLIT, width=4, capstyle="round"))
    lx, ly, r = LOGO
    (x0, y0), (x1, y1) = xy(lx - r, ly - r * 0.8), xy(lx + r, ly + r * 0.8)
    leds["logo"].append(canvas.create_oval(x0, y0, x1, y1, outline=UNLIT, width=4))
    return leds


def led_colour(led: dict) -> str:
    """Colour to paint a drawn LED for a profile LED setting (the GUI's form values)."""
    mode = led.get("mode")
    if mode in ("fixed", "breathing"):
        colour = str(led.get("color") or "")
        if len(colour) == 7 and colour.startswith("#"):
            try:
                int(colour[1:], 16)
                return colour
            except ValueError:
                pass
        return "#ffffff"
    if mode == "cycle":
        return "#b388ff"  # stands in for the colour cycle
    return UNLIT


DRAWINGS = {"g502": draw_g502}
