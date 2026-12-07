"""Tkinter front end: python -m g502ctl.gui"""
from __future__ import annotations

import json
import os
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk

from . import bindings
from .artwork import DRAWINGS, led_colour
from .cli import Session, _backup
from .config import MODE_NAMES, execute_plan, plan_config, profile_to_dict

BINDING_CHOICES = (
    ["default", "disabled", "button:left", "button:right", "button:middle", "button:back", "button:forward"]
    + [f"special:{n}" for n in bindings.SPECIALS.values()]
    # every single keyboard key (a-z, 0-9, punctuation, F1-F24, navigation, keypad)
    + [f"key:{k}" for k in bindings.KEYS]
    + [f"key:{m}" for m in ("ctrl", "shift", "alt", "gui", "rctrl", "rshift", "ralt", "rgui")]
    # common shortcuts; any other combination can be typed, e.g. key:ctrl+shift+s
    + ["key:ctrl+c", "key:ctrl+v", "key:ctrl+x", "key:ctrl+z", "key:ctrl+y", "key:ctrl+t", "key:ctrl+w",
       "key:ctrl+tab", "key:alt+tab", "key:alt+f4"]
    + [f"consumer:{n}" for n in bindings.CONSUMER]
)
LED_MODES = ["off", "fixed", "breathing", "cycle", "default"]

# Button diagram. Model.button_points are pixel positions on a 1200x1200
# three-quarter view. By default the GUI draws g502ctl's own illustration of the
# mouse (artwork.py) in that space. Logitech's product photo of the same view can
# be used instead: it is not shipped, but a copy at ~/.g502ctl/g502.png (or at
# G502CTL_IMAGE) is picked up.
PHOTO_SIZE = 1200
PHOTO_CROP = (0, 200, 1200, 950)  # the part of the photo that shows the mouse
DIAGRAM_SCALE = 2  # photo pixels per screen pixel
LINE, LINE_HOT = "#1e88e5", "#ff6d00"


def mouse_photo_path() -> Path:
    if os.environ.get("G502CTL_IMAGE"):
        return Path(os.environ["G502CTL_IMAGE"])
    return Path(os.environ.get("G502CTL_HOME", Path.home() / ".g502ctl")) / "g502.png"


def is_gshift(text: str) -> bool:
    try:
        return bindings.encode(text)[:2] == bytes([0x90, 0x0B])  # special 0x0B = G-shift
    except bindings.BindingError:
        return False


def _crosses(a, b, c, d) -> bool:
    """True if segment a-b properly intersects segment c-d."""
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def untangle(order: list, anchors: list, point) -> None:
    """Reorder `order` in place so that no two leader lines anchor[i] -> point(order[i]) cross."""
    for _ in range(len(order)):
        changed = False
        for i in range(len(order) - 1):
            if _crosses(anchors[i], point(order[i]), anchors[i + 1], point(order[i + 1])):
                order[i], order[i + 1] = order[i + 1], order[i]
                changed = True
        if not changed:
            return


class Args:
    pid = None
    device = 0


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("g502ctl")
        self.resizable(False, False)
        self.s: Session | None = None
        self.profiles: dict[str, dict] = {}
        self.slot = tk.IntVar(value=1)
        self.status = tk.StringVar(value="")
        self._build()
        self.after(50, self.connect)

    # ------------------------------------------------------------------ ui
    def _build(self):
        top = ttk.Frame(self, padding=8)
        top.grid(row=0, column=0, sticky="ew")
        self.dev_label = ttk.Label(top, text="no device")
        self.dev_label.grid(row=0, column=0, columnspan=8, sticky="w")
        ttk.Label(top, text="Profile").grid(row=1, column=0, sticky="w")
        self.slot_box = ttk.Combobox(top, width=4, state="readonly", textvariable=self.slot)
        self.slot_box.grid(row=1, column=1, sticky="w")
        self.slot_box.bind("<<ComboboxSelected>>", lambda e: self.show_profile())
        self.enabled = tk.BooleanVar()
        ttk.Checkbutton(top, text="enabled", variable=self.enabled).grid(row=1, column=2, padx=6)
        ttk.Label(top, text="Name").grid(row=1, column=3)
        self.name = ttk.Entry(top, width=24)
        self.name.grid(row=1, column=4, sticky="w")
        self.mode = tk.StringVar()
        ttk.Label(top, text="Mode").grid(row=1, column=5, padx=(10, 0))
        ttk.Combobox(top, width=8, state="readonly", values=["onboard", "host"],
                     textvariable=self.mode).grid(row=1, column=6)

        perf = ttk.LabelFrame(self, text="Performance", padding=8)
        perf.grid(row=1, column=0, sticky="ew", padx=8)
        ttk.Label(perf, text="Report rate").grid(row=0, column=0, sticky="w")
        self.rate = ttk.Combobox(perf, width=6, state="readonly", values=["125", "250", "500", "1000"])
        self.rate.grid(row=0, column=1, sticky="w")
        ttk.Label(perf, text="DPI levels").grid(row=1, column=0, sticky="w")
        self.dpi = [ttk.Entry(perf, width=7) for _ in range(5)]
        for i, e in enumerate(self.dpi):
            e.grid(row=1, column=1 + i, padx=2)
        ttk.Label(perf, text="Default level").grid(row=2, column=0, sticky="w")
        self.dpi_default = ttk.Combobox(perf, width=4, state="readonly", values=list(range(5)))
        self.dpi_default.grid(row=2, column=1)
        ttk.Label(perf, text="Shift level").grid(row=2, column=2)
        self.dpi_shift = ttk.Combobox(perf, width=4, state="readonly", values=list(range(5)))
        self.dpi_shift.grid(row=2, column=3)

        btns = ttk.LabelFrame(self, text="Buttons  (bind one to special:gshift; hold it to use the G-shift bindings)",
                              padding=8)
        btns.grid(row=2, column=0, sticky="ew", padx=8, pady=4)
        self.btn_frame = btns
        self.btn_widgets: dict[str, tuple] = {}

        leds = ttk.LabelFrame(self, text="Lighting", padding=8)
        leds.grid(row=3, column=0, sticky="ew", padx=8)
        self.led_frame = leds
        self.led_widgets: dict[str, dict] = {}

        bar = ttk.Frame(self, padding=8)
        bar.grid(row=4, column=0, sticky="ew")
        ttk.Button(bar, text="Reload", command=self.reload).pack(side="left")
        ttk.Button(bar, text="Factory default", command=self.factory).pack(side="left", padx=4)
        ttk.Button(bar, text="Export…", command=self.export).pack(side="left")
        ttk.Button(bar, text="Import…", command=self.import_).pack(side="left", padx=4)
        ttk.Button(bar, text="Activate profile", command=self.activate).pack(side="right")
        ttk.Button(bar, text="Write to mouse", command=self.apply).pack(side="right", padx=4)
        ttk.Label(self, textvariable=self.status, padding=(8, 0, 8, 8)).grid(row=5, column=0, sticky="w")

    def _build_device_widgets(self):
        names = self.s.model.buttons[:self.s.ob.desc.button_count]
        points = self.s.model.button_points or {}
        if all(n in points for n in names):
            self._build_diagram(names, points)
        else:
            self._build_button_table(names)
        self._build_led_widgets()

    def _build_button_table(self, names):
        for c, t in enumerate(("Button", "Normal", "G-shift")):
            ttk.Label(self.btn_frame, text=t, font=("", 9, "bold")).grid(row=0, column=c, sticky="w")
        for r, n in enumerate(names, 1):
            desc = self.s.model.descriptions.get(n, "")
            ttk.Label(self.btn_frame, text=n).grid(row=r, column=0, sticky="w")
            a = ttk.Combobox(self.btn_frame, width=28, height=25, values=BINDING_CHOICES)
            b = ttk.Combobox(self.btn_frame, width=28, height=25, values=BINDING_CHOICES)
            a.grid(row=r, column=1, padx=2)
            b.grid(row=r, column=2, padx=2)
            ttk.Label(self.btn_frame, text=desc, foreground="gray").grid(row=r, column=3, sticky="w", padx=6)
            self.btn_widgets[n] = (a, b)
            self._watch_normal(n)

    def _load_photo(self):
        """The cropped, scaled product photo, or None. Returns (image, scale, x0, y0) in photo pixels."""
        path = mouse_photo_path()
        if not path.is_file():
            return None
        try:
            img = tk.PhotoImage(file=str(path))
        except tk.TclError:
            return None
        f = img.width() / PHOTO_SIZE
        k = max(1, round(DIAGRAM_SCALE * f))
        x0, y0, x1, y1 = (round(v * f) for v in PHOTO_CROP)
        out = tk.PhotoImage()
        out.tk.call(out, "copy", img, "-from", x0, y0, x1, y1, "-subsample", k, k)
        return out, k / f

    def _build_diagram(self, names, points):
        """Binding boxes in two columns around a picture of the mouse, each with a line to its button."""
        photo = self._load_photo()
        scale = photo[1] if photo else DIAGRAM_SCALE
        cx0, cy0, cx1, cy1 = PHOTO_CROP
        img_w, img_h = round((cx1 - cx0) / scale), round((cy1 - cy0) / scale)

        def to_img(x, y):
            return (x - cx0) / scale, (y - cy0) / scale

        canvas = tk.Canvas(self.btn_frame, highlightthickness=0, background="white")
        canvas.grid(row=0, column=0)
        blocks = {}
        for n in names:
            fr = ttk.Frame(canvas, padding=2)
            head = ttk.Frame(fr)
            head.grid(row=0, column=0, columnspan=2, sticky="w")
            ttk.Label(head, text=n, font=("", 9, "bold")).pack(side="left")
            desc = self.s.model.descriptions.get(n, "")
            ttk.Label(head, text=desc, foreground="gray", font=("", 8)).pack(side="left", padx=(6, 0))
            combos = []
            for r, label in enumerate(("normal", "G-shift"), 1):
                ttk.Label(fr, text=label, width=7, foreground="gray").grid(row=r, column=0, sticky="w")
                cb = ttk.Combobox(fr, width=24, height=25, values=BINDING_CHOICES)
                cb.grid(row=r, column=1, sticky="w", pady=1)
                cb.bind("<FocusIn>", lambda e, n=n: self._highlight(n))
                combos.append(cb)
            fr.bind("<Enter>", lambda e, n=n: self._highlight(n))
            self.btn_widgets[n] = tuple(combos)
            self._watch_normal(n)
            blocks[n] = fr
        self.update_idletasks()
        col_w = max(fr.winfo_reqwidth() for fr in blocks.values())
        row_h = max(fr.winfo_reqheight() for fr in blocks.values()) + 6

        # left column: the half of the buttons nearest the left of the picture; each column top to bottom
        by_x = sorted(names, key=lambda n: points[n][0])
        half = (len(by_x) + 1) // 2
        columns = [sorted(by_x[:half], key=lambda n: points[n][1]), sorted(by_x[half:], key=lambda n: points[n][1])]
        gap = 24
        height = max(img_h, max(len(c) for c in columns) * row_h)
        width = 2 * col_w + 2 * gap + img_w
        canvas.config(width=width, height=height)
        ix, iy = col_w + gap, (height - img_h) / 2
        if photo:
            canvas.create_image(ix, iy, image=photo[0], anchor="nw")
            self._photo = photo[0]  # keep a reference
        elif self.s.model.artwork in DRAWINGS:
            def to_canvas(x, y):
                px, py = to_img(x, y)
                return px + ix, py + iy
            self.art_leds = DRAWINGS[self.s.model.artwork](canvas, to_canvas)
            self._art_canvas = canvas
        self.leaders = {}

        def dot(n):
            x, y = to_img(*points[n])
            return x + ix, y + iy

        for side, col in enumerate(columns):
            top = (height - len(col) * row_h) / 2
            ax = col_w + 4 if side == 0 else width - col_w - 4
            anchors = [(ax, top + i * row_h + 15) for i in range(len(col))]  # level with each button's name
            untangle(col, anchors, dot)
            for i, n in enumerate(col):
                y = top + i * row_h + 3
                if side == 0:
                    canvas.create_window(0, y, window=blocks[n], anchor="nw")
                else:
                    canvas.create_window(width, y, window=blocks[n], anchor="ne")
                ax, ay = anchors[i]
                px, py = dot(n)
                halo = canvas.create_line(ax, ay, px, py, fill="white", width=4)
                line = canvas.create_line(ax, ay, px, py, fill=LINE, width=2)
                ring = canvas.create_oval(px - 8, py - 8, px + 8, py + 8, outline=LINE, width=2)
                if not photo:  # the photo has its own blue dots; the drawing gets matching ones
                    canvas.create_oval(px - 3, py - 3, px + 3, py + 3, fill="#29b6f6", outline="")
                self.leaders[n] = (canvas, halo, line, ring)
        self._hot = None

    def _watch_normal(self, n):
        a = self.btn_widgets[n][0]
        for ev in ("<<ComboboxSelected>>", "<KeyRelease>", "<FocusOut>"):
            a.bind(ev, lambda e, n=n: self._sync_gshift(n), add="+")

    def _sync_gshift(self, n):
        """The button bound to G-shift has no G-shift binding of its own: lock that field."""
        a, b = self.btn_widgets[n]
        if is_gshift(a.get()):
            b.set("default")
            b.state(["disabled"])
        else:
            b.state(["!disabled"])

    def _highlight(self, name):
        if self._hot == name:
            return
        for n, (c, halo, line, ring) in self.leaders.items():
            hot = n == name
            c.itemconfig(line, fill=LINE_HOT if hot else LINE, width=3 if hot else 2)
            c.itemconfig(ring, outline=LINE_HOT if hot else LINE, width=3 if hot else 2)
            if hot:
                for item in (halo, line, ring):
                    c.tag_raise(item)
        self._hot = name

    def _build_led_widgets(self):
        for r, z in enumerate(self.s.zones):
            w = {"mode": ttk.Combobox(self.led_frame, width=10, state="readonly", values=LED_MODES),
                 "color": ttk.Entry(self.led_frame, width=9),
                 "period": ttk.Entry(self.led_frame, width=7),
                 "brightness": ttk.Entry(self.led_frame, width=5)}
            ttk.Label(self.led_frame, text=z).grid(row=r, column=0, sticky="w")
            w["mode"].grid(row=r, column=1)
            ttk.Label(self.led_frame, text="colour").grid(row=r, column=2, padx=(8, 0))
            w["color"].grid(row=r, column=3)
            ttk.Button(self.led_frame, text="…", width=2,
                       command=lambda e=w["color"]: self.pick(e)).grid(row=r, column=4)
            ttk.Label(self.led_frame, text="period ms").grid(row=r, column=5, padx=(8, 0))
            w["period"].grid(row=r, column=6)
            ttk.Label(self.led_frame, text="brightness %").grid(row=r, column=7, padx=(8, 0))
            w["brightness"].grid(row=r, column=8)
            self.led_widgets[z] = w
            w["mode"].bind("<<ComboboxSelected>>", lambda e: self._paint_leds(), add="+")
            w["color"].bind("<KeyRelease>", lambda e: self._paint_leds(), add="+")

    def _paint_leds(self):
        """Light the drawn logo ring and DPI bars in the colours the form currently holds."""
        art = getattr(self, "art_leds", None)
        if not art:
            return
        for z, items in art.items():
            w = self.led_widgets.get(z)
            if not w:
                continue
            colour = led_colour({"mode": w["mode"].get(), "color": w["color"].get().strip()})
            for item in items:
                key = "outline" if self._art_canvas.type(item) == "oval" else "fill"
                self._art_canvas.itemconfig(item, **{key: colour})

    # --------------------------------------------------------------- logic
    def connect(self):
        try:
            self.s = Session(Args())
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("g502ctl", f"Could not open a G502:\n{e}")
            self.destroy()
            return
        d = self.s.dev
        fw = " ".join(d.firmware()[0].split(": ", 1)[1].split())
        self.dev_label.config(text=f"{d.name()}  ·  firmware {fw}  ·  "
                                   f"{self.s.dpi_range[0]}-{self.s.dpi_range[1]} DPI")
        self._build_device_widgets()
        self.reload()

    def reload(self):
        ob = self.s.ob
        directory = ob.read_directory()
        self.current = ob.get_current_sector()
        self.mode.set(MODE_NAMES.get(ob.get_mode(), "onboard"))
        self.profiles = {}
        self.sectors = {}
        for slot, e in enumerate(directory, 1):
            p = ob.read_profile(slot, directory)
            self.profiles[str(slot)] = profile_to_dict(p, self.s.model, ob.desc.button_count, self.s.zones, e.enabled)
            self.sectors[slot] = e.sector
        self.slot_box.config(values=list(range(1, ob.desc.profile_count + 1)))
        active = next((s for s, sec in self.sectors.items() if sec == self.current), 1)
        self.slot.set(active)
        self.show_profile()
        self.status.set("read profiles from the mouse")

    def show_profile(self):
        d = self.profiles.get(str(self.slot.get()))
        if d is None:
            return
        self.enabled.set(d["enabled"])
        self.name.delete(0, "end")
        self.name.insert(0, d["name"])
        self.rate.set(str(d["report_rate"]))
        for i, e in enumerate(self.dpi):
            e.delete(0, "end")
            if i < len(d["dpi"]):
                e.insert(0, str(d["dpi"][i]))
        self.dpi_default.set(d["default_dpi_index"])
        self.dpi_shift.set(d["shift_dpi_index"])
        for n, (a, b) in self.btn_widgets.items():
            a.set(d["buttons"][n])
            b.set(d["gshift"][n])
            self._sync_gshift(n)
        for z, w in self.led_widgets.items():
            led = d["leds"][z]
            w["mode"].set(led["mode"] if led["mode"] in LED_MODES else "default")
            for k, key in (("color", "color"), ("period", "period_ms"), ("brightness", "brightness")):
                w[k].delete(0, "end")
                if key in led:
                    w[k].insert(0, str(led[key]))
        self._paint_leds()
        is_active = self.sectors.get(self.slot.get()) == self.current
        self.status.set(f"profile {self.slot.get()}{' (active)' if is_active else ''}")

    def collect(self) -> dict:
        d = {"enabled": self.enabled.get(), "name": self.name.get(), "report_rate": int(self.rate.get()),
             "dpi": [int(e.get()) for e in self.dpi if e.get().strip()],
             "default_dpi_index": int(self.dpi_default.get()), "shift_dpi_index": int(self.dpi_shift.get()),
             "buttons": {n: a.get() for n, (a, b) in self.btn_widgets.items()},
             "gshift": {n: b.get() for n, (a, b) in self.btn_widgets.items()},
             "leds": {}}
        for z, w in self.led_widgets.items():
            led = {"mode": w["mode"].get()}
            if led["mode"] in ("fixed", "breathing"):
                led["color"] = w["color"].get() or "#ffffff"
            if led["mode"] in ("breathing", "cycle"):
                led["period_ms"] = int(w["period"].get() or 8000)
                led["brightness"] = int(w["brightness"].get() or 100)
            d["leds"][z] = led
        return d

    def apply(self):
        try:
            cfg = {"mode": self.mode.get(), "profiles": {str(self.slot.get()): self.collect()}}
            plan = plan_config(self.s.ob, cfg, self.s.model, self.s.zones, self.s.dpi_range)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("g502ctl", str(e))
            return
        if not plan.writes and plan.mode is None:
            self.status.set("nothing to change")
            return
        path = _backup(self.s) if plan.writes else None
        execute_plan(self.s.ob, plan, log=lambda m: None)
        self.reload()
        self.status.set(f"written ({len(plan.writes)} sector(s)); backup: {path}" if path else "mode changed")

    def activate(self):
        try:
            plan = plan_config(self.s.ob, {"active_profile": self.slot.get()}, self.s.model, self.s.zones)
            execute_plan(self.s.ob, plan, log=lambda m: None)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("g502ctl", str(e))
            return
        self.reload()

    def factory(self):
        slot = self.slot.get()
        if not messagebox.askyesno("g502ctl", f"Load the factory settings for profile {slot} into the editor?\n"
                                              "Nothing is written until you press 'Write to mouse'."):
            return
        p = self.s.ob.read_rom_profile(slot)
        d = profile_to_dict(p, self.s.model, self.s.ob.desc.button_count, self.s.zones, True)
        d["name"] = self.name.get()
        self.profiles[str(slot)] = d
        self.show_profile()

    def export(self):
        path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON", "*.json")])
        if path:
            self.profiles[str(self.slot.get())] = self.collect()
            doc = {"format": "g502ctl/1", "profiles": self.profiles}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(doc, f, indent=2)
            self.status.set(f"exported to {path}")

    def import_(self):
        path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
        if not path:
            return
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        for k, v in (doc.get("profiles") or {}).items():
            if k in self.profiles:
                merged = dict(self.profiles[k])
                for key, val in v.items():
                    merged[key] = {**merged[key], **val} if isinstance(val, dict) and isinstance(merged.get(key), dict) else val
                self.profiles[k] = merged
        self.show_profile()
        self.status.set("imported into the editor; press 'Write to mouse' per profile")

    def pick(self, entry):
        c = colorchooser.askcolor(entry.get() or "#ffffff")[1]
        if c:
            entry.delete(0, "end")
            entry.insert(0, c)
            self._paint_leds()


def main():
    App().mainloop()


if __name__ == "__main__":
    main()
