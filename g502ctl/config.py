"""JSON configuration <-> onboard profiles.

Every key is optional when applying: whatever a config leaves out stays as
it is on the mouse. Example:

{
  "mode": "onboard",
  "active_profile": 1,
  "profiles": {
    "1": {
      "name": "Shooter",
      "report_rate": 1000,
      "dpi": [400, 800, 1600, 3200],
      "default_dpi_index": 1,
      "shift_dpi_index": 0,
      "buttons": {"g6": "special:gshift", "g7": "special:dpi_down"},
      "gshift":  {"g7": "key:ctrl+c", "g8": "key:ctrl+v", "left": "button:back"},
      "leds": {"primary": {"mode": "fixed", "color": "#00ff00"},
               "logo": {"mode": "breathing", "color": "#0040ff", "period_ms": 4000}}
    }
  }
}
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import bindings
from .devices import LED_ALIASES, Model, slot_of
from .onboard import (LED_ZONES, MODE_HOST, MODE_ONBOARD, DirEntry, OnboardProfiles,
                      Profile, build_directory, led_decode, led_encode)

FORMAT = "g502ctl/1"
MODES = {"onboard": MODE_ONBOARD, "host": MODE_HOST}
MODE_NAMES = {v: k for k, v in MODES.items()}


def profile_to_dict(p: Profile, model: Model, button_count: int, zones: list[str], enabled: bool = True) -> dict:
    names = model.buttons[:button_count]
    d = {
        "enabled": enabled,
        "name": p.name,
        "report_rate": p.report_rate,
        "dpi": [v for v in p.dpi if v],
        "default_dpi_index": p.default_dpi_index,
        "shift_dpi_index": p.shift_dpi_index,
        "buttons": {n: bindings.decode(p.binding(i)) for i, n in enumerate(names)},
        "gshift": {n: bindings.decode(p.binding(i, gshift=True)) for i, n in enumerate(names)},
        "leds": {z: led_decode(p.led(i)) for i, z in enumerate(zones)},
    }
    # The second LED copy normally mirrors the first (G HUB writes both). Only
    # export it where it differs, so editing "leds" alone updates both copies.
    alt = {z: led_decode(p.led(i, alt=True)) for i, z in enumerate(zones)}
    alt = {z: v for z, v in alt.items() if v != d["leds"][z]}
    if alt:
        d["alt_leds"] = alt
    return d


def _zone_index(zones: list[str], name: str) -> int:
    key = LED_ALIASES.get(name.lower(), name.lower())
    if key in zones:
        return zones.index(key)
    if key.isdigit() and int(key) < LED_ZONES:
        return int(key)
    raise KeyError(f"unknown LED zone {name!r}; known: {', '.join(zones)}")


def apply_profile_dict(p: Profile, d: dict, model: Model, zones: list[str], dpi_range=(100, 25600, 50)):
    """Apply the keys present in d to profile p (in place)."""
    known = {"enabled", "name", "report_rate", "dpi", "default_dpi_index", "shift_dpi_index",
             "buttons", "gshift", "leds", "alt_leds", "reset"}
    unknown = set(d) - known
    if unknown:
        raise KeyError(f"unknown profile keys: {', '.join(sorted(unknown))}")
    if "name" in d and d["name"] != p.name:
        p.name = d["name"]
    if "report_rate" in d and int(d["report_rate"]) != p.report_rate:
        p.report_rate = int(d["report_rate"])
    if "dpi" in d and [int(v) for v in d["dpi"]] != [v for v in p.dpi if v]:
        p.set_dpi([int(v) for v in d["dpi"]], *dpi_range)
    if "default_dpi_index" in d:
        p.default_dpi_index = int(d["default_dpi_index"])
    if "shift_dpi_index" in d:
        p.shift_dpi_index = int(d["shift_dpi_index"])
    for key, gs in (("buttons", False), ("gshift", True)):
        for name, text in (d.get(key) or {}).items():
            p.set_binding(slot_of(model, name), bindings.encode(text), gshift=gs)
    # A button bound to G-shift is being held whenever the G-shift layer is in
    # use, so its own G-shift binding can never fire: keep it unprogrammed.
    asked = {slot_of(model, n): t for n, t in (d.get("gshift") or {}).items()}
    for i in p.gshift_buttons(len(model.buttons)):
        if asked.get(i, "default") != "default":
            raise ValueError(f"{model.buttons[i]} is the G-shift button, so it cannot have a G-shift binding "
                             f"(got {asked[i]!r}); leave it 'default'")
        p.set_binding(i, b"\xff\xff\xff\xff", gshift=True)
    # The firmware shows the second LED copy (bytes 230-251) after a profile
    # switch, so "leds" is written to both copies unless "alt_leds" sets that
    # zone explicitly. Writing only the first copy left the old colour visible.
    alt_given = {_zone_index(zones, n) for n in (d.get("alt_leds") or {})}
    for name, led in (d.get("leds") or {}).items():
        z = _zone_index(zones, name)
        p.set_led(z, led_encode(led, p.led(z)))
        if z not in alt_given:
            p.set_led(z, led_encode(led, p.led(z, True)), alt=True)
    for name, led in (d.get("alt_leds") or {}).items():
        z = _zone_index(zones, name)
        p.set_led(z, led_encode(led, p.led(z, True)), alt=True)


@dataclass
class Plan:
    """The sector writes needed to reach a configuration."""
    writes: dict[int, bytes] = field(default_factory=dict)
    mode: int | None = None
    active_sector: int | None = None
    notes: list[str] = field(default_factory=list)


def plan_config(ob: OnboardProfiles, cfg: dict, model: Model, zones: list[str], dpi_range=(100, 25600, 50)) -> Plan:
    plan = Plan()
    unknown = set(cfg) - {"format", "device", "mode", "active_profile", "profiles"}
    if unknown:
        raise KeyError(f"unknown top-level keys: {', '.join(sorted(unknown))}")
    count = ob.desc.profile_count
    directory = ob.read_directory()
    new_dir = [DirEntry(e.sector, e.enabled, e.extra) for e in directory]
    profiles = cfg.get("profiles") or {}
    for key, pd in profiles.items():
        slot = int(key)
        if not 1 <= slot <= count:
            raise ValueError(f"profile {slot} out of range 1..{count}")
        while len(new_dir) < slot:  # grow the directory with the standard sector numbering
            n = len(new_dir) + 1
            new_dir.append(DirEntry(n, False, 0))
            plan.notes.append(f"profile {n}: added to directory (sector {n})")
        sector = new_dir[slot - 1].sector
        if pd.get("reset"):
            p = ob.read_rom_profile(slot, sector)
            plan.notes.append(f"profile {slot}: reset to factory profile")
        else:
            p = ob.read_profile(slot, new_dir)
        before = p.to_bytes()
        apply_profile_dict(p, pd, model, zones, dpi_range)
        after = p.to_bytes()
        current = ob.read_sector(sector)
        if after != current:
            plan.writes[sector] = after
            if before != current:
                plan.notes.append(f"profile {slot}: sector 0x{sector:04x} was empty/invalid, rebuilt from factory profile")
        if "enabled" in pd:
            new_dir[slot - 1].enabled = bool(pd["enabled"])
    dir_bytes = build_directory(new_dir, ob.desc.sector_size)
    if dir_bytes != ob.read_sector(0):
        if not any(e.enabled for e in new_dir):
            raise ValueError("at least one profile must stay enabled")
        plan.writes[0] = dir_bytes
    if "mode" in cfg:
        m = cfg["mode"]
        if m not in MODES:
            raise ValueError("mode must be 'onboard' or 'host'")
        if MODES[m] != ob.get_mode():
            plan.mode = MODES[m]
    if "active_profile" in cfg:
        slot = int(cfg["active_profile"])
        if not 1 <= slot <= len(new_dir):
            raise ValueError("active_profile is not in the directory")
        if not new_dir[slot - 1].enabled:
            raise ValueError(f"active_profile {slot} is disabled")
        if new_dir[slot - 1].sector != ob.get_current_sector():
            # re-selecting the active profile would reset its live DPI level
            plan.active_sector = new_dir[slot - 1].sector
    return plan


def execute_plan(ob: OnboardProfiles, plan: Plan, log=print):
    current = ob.get_current_sector()
    # directory last, so it never points at a half-written profile
    for sector in sorted(plan.writes, key=lambda s: (s == 0, s)):
        log(f"writing sector 0x{sector:04x}")
        ob.write_sector(sector, plan.writes[sector])
    if plan.mode is not None and plan.mode != ob.get_mode():
        log(f"setting mode {MODE_NAMES[plan.mode]}")
        ob.set_mode(plan.mode)
    target = plan.active_sector if plan.active_sector is not None else current
    if plan.active_sector is not None or target in plan.writes:
        # re-selecting the profile makes the firmware reload it from flash
        log(f"activating profile sector 0x{target:04x}")
        ob.set_current_sector(target)
