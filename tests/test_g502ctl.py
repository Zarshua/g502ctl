import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from g502ctl import bindings  # noqa: E402
from g502ctl.config import execute_plan, plan_config, profile_to_dict  # noqa: E402
from g502ctl.devices import model_for  # noqa: E402
from g502ctl.onboard import (OnboardProfiles, Profile, build_directory, crc16, crc_ok,  # noqa: E402
                             led_decode, led_encode, parse_directory)

from fake_mouse import FIXTURE, FakeDevice  # noqa: E402

ZONES = ["logo", "primary"]  # G502 HERO profile LED slot order (slot 0 = logo)
FLASH = {int(k, 16): bytes.fromhex(v) for k, v in json.loads(FIXTURE.read_text())["sectors"].items()}


def quiet(*a, **k):
    pass


class TestBindings(unittest.TestCase):
    def test_known_encodings_from_rom(self):
        # values observed in the G502 HERO factory profile 0x0103
        self.assertEqual(bindings.encode("special:gshift"), bytes.fromhex("900bffff"))
        self.assertEqual(bindings.encode("key:ctrl+c"), bytes.fromhex("80020106"))
        self.assertEqual(bindings.encode("key:ctrl+shift+tab"), bytes.fromhex("8002032b"))
        self.assertEqual(bindings.encode("button:back"), bytes.fromhex("80010008"))
        self.assertEqual(bindings.encode("default"), b"\xff" * 4)

    def test_roundtrip(self):
        for text in ["button:left", "button:left+right", "button:9", "key:f4", "key:ctrl+alt+delete",
                     "key:shift", "consumer:volume_up", "consumer:0x0123", "special:dpi_shift",
                     "disabled", "default", "macro:7:0", "raw:12345678", "key:gui+l"]:
            self.assertEqual(bindings.decode(bindings.encode(text)), text, text)

    def test_every_gui_choice_roundtrips(self):
        from g502ctl.gui import BINDING_CHOICES
        for k in bindings.KEYS:
            self.assertIn(f"key:{k}", BINDING_CHOICES)
        for text in BINDING_CHOICES:
            self.assertEqual(bindings.decode(bindings.encode(text)), text, text)

    def test_diagram_points_and_untangle(self):
        from g502ctl.gui import _crosses, untangle
        model = model_for(0xC08B, 11)
        self.assertEqual(set(model.button_points), set(model.buttons))
        pts = {"a": (10, 10), "b": (10, 0)}  # a is lower but listed first: the lines cross
        order, anchors = ["a", "b"], [(0, 0), (0, 10)]
        untangle(order, anchors, pts.get)
        self.assertEqual(order, ["b", "a"])
        self.assertFalse(_crosses(anchors[0], pts["b"], anchors[1], pts["a"]))

    def test_artwork(self):
        from g502ctl.artwork import DRAWINGS, UNLIT, led_colour
        self.assertEqual(led_colour({"mode": "fixed", "color": "#00ff00"}), "#00ff00")
        self.assertEqual(led_colour({"mode": "breathing", "color": "oops"}), "#ffffff")
        self.assertEqual(led_colour({"mode": "off"}), UNLIT)
        self.assertEqual(model_for(0xC08B, 11).artwork, "g502")
        import tkinter as tk
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("no display")
        try:
            leds = DRAWINGS["g502"](tk.Canvas(root), lambda x, y: (x / 2, y / 2))
            self.assertEqual(sorted(leds), ["logo", "primary"])
            self.assertEqual(len(leds["primary"]), 3)
        finally:
            root.destroy()

    def test_errors(self):
        for bad in ["key:ctrl+c+v", "key:nokey", "button:17", "raw:1234", "foo:bar", "wat"]:
            with self.assertRaises(bindings.BindingError, msg=bad):
                bindings.encode(bad)

    def test_same_action_ignores_special_padding(self):
        self.assertTrue(bindings.same_action(bytes.fromhex("9007ff00"), bindings.encode("special:dpi_shift")))
        self.assertFalse(bindings.same_action(bytes.fromhex("9007ff00"), bindings.encode("special:dpi_up")))


class TestFormat(unittest.TestCase):
    def test_crc_matches_device(self):
        for s in range(1, 6):
            self.assertTrue(crc_ok(FLASH[s]), f"sector {s}")
        self.assertTrue(crc_ok(FLASH[0]))
        self.assertEqual(crc16(b"123456789"), 0x29B1)  # CRC-16/CCITT-FALSE check value

    def test_profile_roundtrip_is_byte_exact(self):
        for s in range(1, 6):
            p = Profile.from_bytes(FLASH[s], s)
            d = profile_to_dict(p, model_for(0xC08B, 11), 11, ZONES)
            from g502ctl.config import apply_profile_dict
            apply_profile_dict(p, d, model_for(0xC08B, 11), ZONES)
            self.assertEqual(p.to_bytes(), FLASH[s], f"sector {s}")

    def test_directory_roundtrip(self):
        d = parse_directory(FLASH[0], 5)
        self.assertEqual([e.sector for e in d], [1, 2, 3, 4, 5])
        self.assertEqual(build_directory(d, 256), FLASH[0])

    def test_profile_fields(self):
        p = Profile.from_bytes(FLASH[2], 2)
        self.assertEqual(p.report_rate, 1000)
        self.assertEqual(p.dpi, [100, 200, 400, 800, 0])
        self.assertEqual(p.default_dpi_index, 2)
        self.assertEqual(led_decode(p.led(0)), {"mode": "breathing", "color": "#00dcff", "period_ms": 8000, "brightness": 100})

    def test_led_encode(self):
        for d in [{"mode": "off"}, {"mode": "fixed", "color": "#123456"},
                  {"mode": "cycle", "period_ms": 5000, "brightness": 40},
                  {"mode": "breathing", "color": "#ff0000", "period_ms": 3000, "brightness": 100}]:
            self.assertEqual(led_decode(led_encode(d)), d)

    def test_rom_gshift_profile(self):
        p = Profile.from_bytes(FLASH[0x103], 0x103)
        self.assertEqual(p.gshift_buttons(11), [5])
        self.assertEqual(bindings.decode(p.binding(6, gshift=True)), "key:ctrl+x")


class TestPlan(unittest.TestCase):
    def setUp(self):
        self.dev = FakeDevice()
        self.ob = OnboardProfiles(self.dev)
        self.model = model_for(0xC08B, 11)

    def run_cfg(self, cfg):
        plan = plan_config(self.ob, cfg, self.model, ZONES)
        execute_plan(self.ob, plan, log=quiet)
        return plan

    def test_noop_export_reapply(self):
        directory = self.ob.read_directory()
        cfg = {"profiles": {str(i): profile_to_dict(self.ob.read_profile(i, directory), self.model, 11, ZONES, e.enabled)
                            for i, e in enumerate(directory, 1)}}
        cfg["active_profile"] = 2  # already active in the fixture
        cfg["mode"] = "onboard"
        plan = plan_config(self.ob, cfg, self.model, ZONES)
        self.assertEqual(plan.writes, {})
        self.assertIsNone(plan.active_sector)

    def test_gshift_setup(self):
        self.run_cfg({"profiles": {"1": {
            "buttons": {"g6": "special:gshift"},
            "gshift": {"g7": "key:ctrl+c", "g8": "key:ctrl+v", "left": "button:back"}}}})
        self.assertEqual(self.dev.write_log, [1])
        p = Profile.from_bytes(bytes(self.dev.flash[1]), 1)
        self.assertTrue(crc_ok(bytes(self.dev.flash[1])))
        self.assertEqual(p.gshift_buttons(11), [5])
        self.assertEqual(bindings.decode(p.binding(6, True)), "key:ctrl+c")
        self.assertEqual(bindings.decode(p.binding(0, True)), "button:back")
        self.assertEqual(bindings.decode(p.binding(0)), "button:left")  # normal layer untouched
        # everything outside the edited bytes is unchanged
        diff = [i for i in range(254) if FLASH[1][i] != self.dev.flash[1][i]]
        self.assertTrue(all(32 + 20 <= i < 56 or 96 <= i < 128 for i in diff), diff)

    def test_dpi_validation(self):
        with self.assertRaises(ValueError):
            plan_config(self.ob, {"profiles": {"1": {"dpi": [123]}}}, self.model, ZONES)
        with self.assertRaises(ValueError):
            plan_config(self.ob, {"profiles": {"1": {"dpi": [400, 800], "default_dpi_index": 3}}}, self.model, ZONES)

    def test_disable_and_activate(self):
        self.run_cfg({"active_profile": 3, "profiles": {"5": {"enabled": False}}})
        self.assertEqual(self.dev.current, 3)
        self.assertFalse(parse_directory(bytes(self.dev.flash[0]), 5)[4].enabled)
        with self.assertRaises(ValueError):
            plan_config(self.ob, {"active_profile": 5}, self.model, ZONES)

    def test_reset_to_rom(self):
        self.run_cfg({"profiles": {"3": {"reset": True}}})
        p = Profile.from_bytes(bytes(self.dev.flash[3]), 3)
        rom = Profile.from_bytes(FLASH[0x103])
        self.assertEqual(p.data[32:160], rom.data[32:160])
        self.assertTrue(crc_ok(bytes(self.dev.flash[3])))

    def test_unknown_keys_rejected(self):
        with self.assertRaises(KeyError):
            plan_config(self.ob, {"profiles": {"1": {"buttons": {"g99": "default"}}}}, self.model, ZONES)
        with self.assertRaises(KeyError):
            plan_config(self.ob, {"profile": {}}, self.model, ZONES)

    def test_led_writes_both_copies(self):
        green = {"mode": "fixed", "color": "#008000"}
        self.run_cfg({"profiles": {"5": {"leds": {"primary": green, "logo": green}}}})
        p = Profile.from_bytes(bytes(self.dev.flash[5]), 5)
        for z in range(2):
            self.assertEqual(led_decode(p.led(z)), green)
            self.assertEqual(led_decode(p.led(z, alt=True)), green)
        # an explicit alt_leds entry still wins for its zone
        red = {"mode": "fixed", "color": "#ff0000"}
        self.run_cfg({"profiles": {"5": {"leds": {"logo": green}, "alt_leds": {"logo": red}}}})
        p = Profile.from_bytes(bytes(self.dev.flash[5]), 5)
        self.assertEqual(led_decode(p.led(ZONES.index("logo"), alt=True)), red)

    def test_mismatched_copies_exported(self):
        p = Profile.from_bytes(FLASH[5], 5)
        p.set_led(0, led_encode({"mode": "fixed", "color": "#008000"}))
        d = profile_to_dict(p, self.model, 11, ZONES)
        self.assertEqual(list(d["alt_leds"]), ["logo"])
        self.assertNotIn("alt_leds", profile_to_dict(Profile.from_bytes(FLASH[5], 5), self.model, 11, ZONES))

    def test_g502_led_slot_names(self):
        self.assertEqual(self.model.led_slots, ["logo", "primary"])
        red = {"mode": "fixed", "color": "#ff0000"}
        self.run_cfg({"profiles": {"2": {"leds": {"primary": red}}}})
        p = Profile.from_bytes(bytes(self.dev.flash[2]), 2)
        self.assertEqual(led_decode(p.led(1)), red)      # slot 1 = DPI / primary LEDs
        self.assertNotEqual(led_decode(p.led(0)), red)   # slot 0 = logo untouched

    def test_gshift_button_has_no_gshift_binding(self):
        with self.assertRaises(ValueError):
            plan_config(self.ob, {"profiles": {"1": {"buttons": {"g6": "special:gshift"},
                                                     "gshift": {"g6": "key:a"}}}}, self.model, ZONES)
        # a stale G-shift binding on the button that becomes the G-shift key is cleared
        self.run_cfg({"profiles": {"1": {"gshift": {"g6": "key:a"}}}})
        self.run_cfg({"profiles": {"1": {"buttons": {"g6": "special:gshift"}}}})
        p = Profile.from_bytes(bytes(self.dev.flash[1]), 1)
        self.assertEqual(bindings.decode(p.binding(5, True)), "default")
        from g502ctl.gui import is_gshift
        self.assertTrue(is_gshift("special:gshift"))
        self.assertFalse(is_gshift("key:a") or is_gshift("garbage"))

    def test_example_config(self):
        cfg = json.loads((Path(__file__).parents[1] / "examples" / "gshift.json").read_text())
        self.run_cfg(cfg)
        p = Profile.from_bytes(bytes(self.dev.flash[1]), 1)
        self.assertEqual(p.name, "Desktop + G-shift")
        self.assertEqual(p.gshift_buttons(11), [5])
        self.assertEqual(bindings.decode(p.binding(9, True)), "consumer:volume_up")

    def test_rom_write_refused(self):
        with self.assertRaises(ValueError):
            self.ob.write_sector(0x101, FLASH[1])


if __name__ == "__main__":
    unittest.main()
