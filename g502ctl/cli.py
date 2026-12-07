"""Command line interface: g502ctl <command> ..."""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import struct
import sys
from pathlib import Path

from . import __version__, bindings
from .config import FORMAT, MODE_NAMES, execute_plan, plan_config, profile_to_dict
from .devices import LED_LOCATIONS, model_for
from .hid_backend import HIDError, enumerate_devices
from .hidpp import (ADJUSTABLE_DPI, ADJUSTABLE_REPORT_RATE, COLOR_LED_EFFECTS, FEATURE_NAMES,
                    HIDPPError, open_device)
from .onboard import ROM_BASE, OnboardProfiles, crc_ok, led_decode

BACKUP_DIR = Path(os.environ.get("G502CTL_HOME", Path.home() / ".g502ctl")) / "backups"


class Session:
    """An opened mouse with everything the commands need."""

    def __init__(self, args):
        self.dev = open_device(args.pid, args.device)
        self.ob = OnboardProfiles(self.dev)
        self.model = model_for(self.dev.info.pid, self.ob.desc.button_count)
        self.zones = self._zones()
        self.dpi_range = self._dpi_range()

    def _zones(self) -> list[str]:
        """Names for the profile's LED slots, in slot order."""
        if self.model.led_slots:
            return list(self.model.led_slots)
        # Unknown model: guess from the 0x8070 zone list. This order is not
        # guaranteed to match the profile slots (it doesn't on the G502 HERO).
        names = []
        try:
            n = self.dev.call(COLOR_LED_EFFECTS, 0)[0]
            for z in range(min(n, 2)):
                loc = struct.unpack(">H", self.dev.call(COLOR_LED_EFFECTS, 1, bytes([z]))[1:3])[0]
                names.append(LED_LOCATIONS.get(loc, f"zone{z}"))
        except (HIDPPError, HIDError):
            pass
        while len(names) < 2:
            names.append(f"zone{len(names)}")
        if len(set(names)) != len(names):
            names = [f"{n}{i}" for i, n in enumerate(names)]
        return names

    def _dpi_range(self):
        try:
            r = self.dev.call(ADJUSTABLE_DPI, 1, b"\0")[1:]
            vals = [struct.unpack_from(">H", r, i)[0] for i in range(0, len(r) - 1, 2)]
            vals = vals[:vals.index(0)] if 0 in vals else vals
            if len(vals) >= 3 and vals[1] >= 0xE000:
                return vals[0], vals[2], vals[1] & 0x1FFF
            if vals:
                return min(vals), max(vals), 0
        except (HIDPPError, HIDError, ValueError):
            pass
        return 100, 25600, 50

    def close(self):
        self.dev.close()


def _open(args) -> Session:
    try:
        return Session(args)
    except HIDError as e:
        sys.exit(f"error: {e}. Is the mouse plugged in? (G HUB running can also hold the device.)")
    except HIDPPError as e:
        sys.exit(f"error: device does not support onboard profiles ({e})")


# ---------------------------------------------------------------------------
def cmd_list(args):
    devs = enumerate_devices()
    if not devs:
        print("no Logitech HID++ devices found")
    for i, d in enumerate(devs):
        print(f"[{i}] {d}")


def cmd_info(args):
    s = _open(args)
    d, ob = s.dev, s.ob
    print(f"device       : {d.name()}  ({d.info.vid:04x}:{d.info.pid:04x}, serial {d.info.serial or '-'})")
    print(f"model table  : {s.model.name}{'' if s.model.verified else ' (button names not hardware-verified)'}")
    print(f"HID++        : {d.protocol[0]}.{d.protocol[1]}")
    for line in d.firmware():
        print(f"firmware     : {line}")
    desc = ob.desc
    print(f"profiles     : {desc.profile_count} user, {desc.profile_count_oob} factory; format {desc.profile_format}, macro format {desc.macro_format}")
    print(f"flash        : {desc.sector_count} sectors x {desc.sector_size} bytes")
    print(f"buttons      : {desc.button_count}  G-shift: {'yes' if desc.has_gshift else 'no'}  DPI-shift: {'yes' if desc.has_dpi_shift else 'no'}")
    lo, hi, step = s.dpi_range
    print(f"sensor       : {lo}-{hi} DPI, step {step}")
    try:
        bits = d.call(ADJUSTABLE_REPORT_RATE, 0)[0]
        print(f"report rates : {', '.join(str(1000 // (i + 1)) + ' Hz' for i in range(8) if bits & (1 << i))}")
    except (HIDPPError, HIDError):
        pass
    print(f"LED zones    : {', '.join(s.zones)}")
    print(f"mode         : {MODE_NAMES.get(ob.get_mode(), '?')}")
    directory = ob.read_directory()
    cur = ob.get_current_sector()
    for i, e in enumerate(directory, 1):
        mark = "*" if e.sector == cur else " "
        print(f"  {mark} profile {i}: sector 0x{e.sector:04x} {'enabled' if e.enabled else 'disabled'}")
    print(f"current DPI index: {ob.get_dpi_index()}")
    if args.features:
        for i, fid, flags, ver in d.list_features():
            hidden = " (hidden)" if flags & 0x40 else ""
            print(f"  [{i:2}] 0x{fid:04x} {FEATURE_NAMES.get(fid, '?')} v{ver}{hidden}")
    s.close()


def _print_profile(s: Session, slot: int, p, enabled: bool, active: bool, gshift_only=False):
    d = profile_to_dict(p, s.model, s.ob.desc.button_count, s.zones, enabled)
    title = f"Profile {slot}" + (f' "{d["name"]}"' if d["name"] else "")
    flags = []
    if active:
        flags.append("active")
    if not enabled:
        flags.append("disabled")
    print(f"== {title}  [sector 0x{p.sector:04x}{', ' + ', '.join(flags) if flags else ''}]")
    if not gshift_only:
        dpis = d["dpi"]
        shown = []
        for i, v in enumerate(dpis):
            tag = ""
            if i == d["default_dpi_index"]:
                tag += "*"
            if i == d["shift_dpi_index"]:
                tag += "s"
            shown.append(f"{v}{tag}")
        print(f"   report rate {d['report_rate']} Hz   DPI {' '.join(shown)}   (* default, s shift)")
        for z, led in d["leds"].items():
            print(f"   LED {z:8} {_fmt_led(led)}")
    gs = p.gshift_buttons(s.ob.desc.button_count)
    gs_names = ", ".join(s.model.buttons[i] for i in gs) or "none (bind a button to special:gshift)"
    print(f"   G-shift button(s): {gs_names}")
    print(f"   {'button':11} {'normal':28} G-shift")
    for name in s.model.buttons[:s.ob.desc.button_count]:
        print(f"   {name:11} {d['buttons'][name]:28} {d['gshift'][name]}")


def _fmt_led(led: dict) -> str:
    m = led["mode"]
    if m == "fixed":
        return f"fixed {led['color']}"
    if m == "breathing":
        return f"breathing {led['color']} {led['period_ms']} ms {led['brightness']}%"
    if m == "cycle":
        return f"cycle {led['period_ms']} ms {led['brightness']}%"
    if m == "raw":
        return f"raw {led['raw']}"
    return m


def cmd_show(args):
    s = _open(args)
    ob = s.ob
    if args.rom:
        for slot in range(1, ob.desc.profile_count_oob + 1):
            if args.slot and slot != args.slot:
                continue
            p = ob.read_rom_profile(slot, ROM_BASE + slot)
            _print_profile(s, slot, p, True, False, args.gshift)
    else:
        directory = ob.read_directory()
        cur = ob.get_current_sector()
        for slot, e in enumerate(directory, 1):
            if args.slot and slot != args.slot:
                continue
            p = ob.read_profile(slot, directory)
            _print_profile(s, slot, p, e.enabled, e.sector == cur, args.gshift)
    s.close()


def _export_dict(s: Session, rom=False) -> dict:
    ob = s.ob
    out = {"format": FORMAT,
           "device": {"name": s.dev.name(), "pid": f"{s.dev.info.pid:04x}"},
           "mode": MODE_NAMES.get(ob.get_mode(), "onboard"),
           "profiles": {}}
    if rom:
        for slot in range(1, ob.desc.profile_count_oob + 1):
            p = ob.read_rom_profile(slot, ROM_BASE + slot)
            out["profiles"][str(slot)] = profile_to_dict(p, s.model, ob.desc.button_count, s.zones)
        out.pop("mode")
        return out
    directory = ob.read_directory()
    cur = ob.get_current_sector()
    for slot, e in enumerate(directory, 1):
        p = ob.read_profile(slot, directory)
        out["profiles"][str(slot)] = profile_to_dict(p, s.model, ob.desc.button_count, s.zones, e.enabled)
        if e.sector == cur:
            out["active_profile"] = slot
    return out


def cmd_export(args):
    s = _open(args)
    data = json.dumps(_export_dict(s, args.rom), indent=2)
    s.close()
    if args.file == "-":
        print(data)
    else:
        Path(args.file).write_text(data + "\n", encoding="utf-8")
        print(f"wrote {args.file}")


def _backup(s: Session, path: str | None = None) -> Path:
    sectors = s.ob.backup()
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    if path is None:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        p = BACKUP_DIR / f"{s.dev.info.pid:04x}-{s.dev.info.serial or 'mouse'}-{stamp}.json"
    else:
        p = Path(path)
    doc = {"format": "g502ctl-backup/1", "device": s.dev.name(), "pid": f"{s.dev.info.pid:04x}",
           "serial": s.dev.info.serial, "created": stamp, "sector_size": s.ob.desc.sector_size,
           "sectors": {f"{k:04x}": v.hex() for k, v in sectors.items()}}
    p.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return p


def _run_plan(s: Session, cfg: dict, args) -> None:
    try:
        plan = plan_config(s.ob, cfg, s.model, s.zones, s.dpi_range)
    except (ValueError, KeyError, bindings.BindingError) as e:
        sys.exit(f"error: {e}")
    for n in plan.notes:
        print(n)
    if not plan.writes and plan.mode is None and plan.active_sector is None:
        print("nothing to change")
        return
    for sector in sorted(plan.writes):
        print(f"will write sector 0x{sector:04x}")
    if getattr(args, "dry_run", False):
        print("dry run: nothing written")
        return
    if plan.writes and not getattr(args, "no_backup", False):
        print(f"backup saved to {_backup(s)}")
    execute_plan(s.ob, plan)
    print("done")


def cmd_apply(args):
    cfg = json.loads(Path(args.file).read_text(encoding="utf-8"))
    s = _open(args)
    _run_plan(s, cfg, args)
    s.close()


def cmd_backup(args):
    s = _open(args)
    print(f"backup saved to {_backup(s, args.file)}")
    s.close()


def cmd_restore(args):
    doc = json.loads(Path(args.file).read_text(encoding="utf-8"))
    s = _open(args)
    ob = s.ob
    if doc.get("pid") != f"{s.dev.info.pid:04x}" and not args.force:
        sys.exit(f"backup is for pid {doc.get('pid')}, this mouse is {s.dev.info.pid:04x} (use --force)")
    if doc.get("sector_size") != ob.desc.sector_size:
        sys.exit("sector size mismatch")
    todo = []
    for key, hx in doc["sectors"].items():
        sector, data = int(key, 16), bytes.fromhex(hx)
        if not crc_ok(data):
            continue  # unused sector: nothing meaningful to restore
        if ob.read_sector(sector) != data:
            todo.append((sector, data))
    if not todo:
        print("mouse already matches the backup")
        return
    todo.sort(key=lambda t: (t[0] == 0, t[0]))
    for sector, data in todo:
        print(f"{'would write' if args.dry_run else 'writing'} sector 0x{sector:04x}")
        if not args.dry_run:
            ob.write_sector(sector, data)
    if not args.dry_run:
        ob.set_current_sector(ob.get_current_sector())
        print("done")
    s.close()


def cmd_mode(args):
    s = _open(args)
    if args.mode:
        _run_plan(s, {"mode": args.mode}, args)
    else:
        print(MODE_NAMES.get(s.ob.get_mode(), "?"))
    s.close()


def cmd_profile(args):
    s = _open(args)
    _run_plan(s, {"active_profile": args.slot}, args)
    s.close()


def cmd_dpi_index(args):
    s = _open(args)
    s.ob.set_dpi_index(args.level)
    print(f"DPI index {args.level} active (not saved; the profile default applies after a profile switch)")
    s.close()


def _edit(args, profile: dict):
    s = _open(args)
    _run_plan(s, {"profiles": {str(args.slot): profile}}, args)
    s.close()


def cmd_bind(args):
    key = "gshift" if args.gshift else "buttons"
    try:
        bindings.encode(args.binding)
    except bindings.BindingError as e:
        sys.exit(f"error: {e}")
    _edit(args, {key: {args.button: args.binding}})


def cmd_dpi(args):
    prof = {"dpi": args.values}
    if args.default is not None:
        prof["default_dpi_index"] = args.default
    if args.shift is not None:
        prof["shift_dpi_index"] = args.shift
    _edit(args, prof)


def cmd_rate(args):
    _edit(args, {"report_rate": args.hz})


def cmd_led(args):
    led = {"mode": args.mode}
    if args.color:
        led["color"] = args.color
    if args.period:
        led["period_ms"] = args.period
    if args.brightness:
        led["brightness"] = args.brightness
    _edit(args, {"alt_leds" if args.alt else "leds": {args.zone: led}})


def cmd_rename(args):
    _edit(args, {"name": args.name})


def cmd_enable(args):
    _edit(args, {"enabled": args.cmd == "enable"})


def cmd_reset(args):
    _edit(args, {"reset": True})


def cmd_bindings(args):
    print("Binding syntax (normal or G-shift layer):")
    print("  button:left|right|middle|back|forward|6..16   mouse buttons, combine with +")
    print("  key:[mods+]KEY        mods: " + ", ".join(sorted({k for k in bindings.MODIFIERS})))
    print("        keys: a-z 0-9 f1-f24 " + " ".join(sorted(k for k in bindings.KEYS if len(k) > 1 and not k.startswith(("f", "kp_")))))
    print("  consumer:NAME|0xNNNN  " + " ".join(sorted(bindings.CONSUMER)))
    print("  special:NAME          " + " ".join(bindings.SPECIALS.values()))
    print("  disabled | default | macro:SECTOR:OFFSET | raw:XXXXXXXX")
    print("\nG-shift: bind any button to special:gshift. While it is held, the mouse uses")
    print("the profile's G-shift bindings ('g502ctl bind --gshift ...').")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="g502ctl", description="Configure Logitech G502 onboard memory (HID++ 2.0).")
    ap.add_argument("--version", action="version", version=f"g502ctl {__version__}")
    ap.add_argument("--pid", type=lambda x: int(x, 16), help="USB product id (hex) to select")
    ap.add_argument("--device", dest="device", type=int, default=0, help="which matching device, as numbered by 'list'")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help, write=False):
        p = sub.add_parser(name, help=help)
        p.set_defaults(fn=fn)
        if write:
            p.add_argument("--dry-run", action="store_true", help="show what would be written")
            p.add_argument("--no-backup", action="store_true", help="skip the automatic backup")
        return p

    add("list", cmd_list, "list Logitech HID++ devices")
    p = add("info", cmd_info, "device, firmware and onboard memory summary")
    p.add_argument("--features", action="store_true", help="also list HID++ features")
    p = add("show", cmd_show, "show profiles")
    p.add_argument("slot", type=int, nargs="?")
    p.add_argument("--rom", action="store_true", help="show the factory profiles")
    p.add_argument("--gshift", action="store_true", help="only the button tables")
    p = add("export", cmd_export, "export profiles to JSON")
    p.add_argument("file", help="output file, or - for stdout")
    p.add_argument("--rom", action="store_true", help="export the factory profiles")
    p = add("apply", cmd_apply, "write a JSON config to the mouse", write=True)
    p.add_argument("file")
    p = add("backup", cmd_backup, "save all writable flash sectors")
    p.add_argument("file", nargs="?")
    p = add("restore", cmd_restore, "write a backup back to the mouse")
    p.add_argument("file")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true")
    p = add("mode", cmd_mode, "get/set onboard or host mode", write=True)
    p.add_argument("mode", nargs="?", choices=["onboard", "host"])
    p = add("profile", cmd_profile, "switch the active profile", write=True)
    p.add_argument("slot", type=int)
    p = add("dpi-index", cmd_dpi_index, "select a DPI level of the active profile (temporary)")
    p.add_argument("level", type=int, help="0-based DPI level")
    p = add("bind", cmd_bind, "bind a button (use --gshift for the G-shift layer)", write=True)
    p.add_argument("slot", type=int, help="profile number")
    p.add_argument("button", help="left, right, middle, g4..g9, tilt_left, tilt_right")
    p.add_argument("binding", help="see 'g502ctl bindings'")
    p.add_argument("--gshift", action="store_true", help="edit the G-shift layer")
    p = add("dpi", cmd_dpi, "set a profile's DPI levels", write=True)
    p.add_argument("slot", type=int)
    p.add_argument("values", type=int, nargs="+")
    p.add_argument("--default", type=int, help="default DPI index")
    p.add_argument("--shift", type=int, help="DPI-shift (sniper) index")
    p = add("rate", cmd_rate, "set a profile's report rate", write=True)
    p.add_argument("slot", type=int)
    p.add_argument("hz", type=int, choices=[125, 250, 500, 1000])
    p = add("led", cmd_led, "set a profile's LED effect", write=True)
    p.add_argument("slot", type=int)
    p.add_argument("zone", help="primary (dpi) or logo")
    p.add_argument("mode", choices=["off", "fixed", "breathing", "cycle"])
    p.add_argument("--color")
    p.add_argument("--period", type=int, help="ms")
    p.add_argument("--brightness", type=int, help="1-100")
    p.add_argument("--alt", action="store_true", help="edit the secondary LED set")
    p = add("rename", cmd_rename, "rename a profile", write=True)
    p.add_argument("slot", type=int)
    p.add_argument("name")
    for name in ("enable", "disable"):
        p = add(name, cmd_enable, f"{name} a profile", write=True)
        p.add_argument("slot", type=int)
    p = add("reset", cmd_reset, "reset a profile to its factory default", write=True)
    p.add_argument("slot", type=int)
    add("bindings", cmd_bindings, "describe the binding syntax")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
    except (HIDError, HIDPPError) as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
