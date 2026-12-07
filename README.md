# g502ctl

An open source configuration tool for the **Logitech G502** that works without G HUB.
It writes straight to the mouse's **onboard memory**, so settings stay with the mouse on any
computer, and it fully supports **G-shift**: hold a button to switch every other button to a
second set of bindings.

* Pure Python 3.9+, no dependencies (Windows and Linux; macOS through the optional `hidapi` package)
* Command line tool and a small Tkinter GUI
* 5 onboard profiles: name, report rate, up to 5 DPI levels, default and DPI-shift (sniper) level,
  11 buttons + 11 G-shift bindings, lighting for both zones
* Every write is backed up first, checked by reading it back, and can be restored
* Bytes it does not understand are kept exactly as they are

Tested on a **G502 HERO** (`046d:c08b`, firmware U1 27.03). The G502 LIGHTSPEED (wired),
Proteus Spectrum and Proteus Core use the same profile format and button layout, but they are
untested. Other HID++ 2.0 mice with feature 0x8100 work with generic button names (`button0`…).

> Close G HUB before using g502ctl. G HUB rewrites the onboard memory and can switch the mouse into host mode.

## Install

```powershell
pip install .
```
or run from the checkout without installing: `python -m g502ctl ...` / `python -m g502ctl.gui`.

On Linux, grant your user access to hidraw with a udev rule such as:
```
KERNEL=="hidraw*", ATTRS{idVendor}=="046d", MODE="0660", TAG+="uaccess"
```

## GUI

```powershell
g502ctl-gui
```
Pick a profile, edit it, and press **Write to mouse**. **Activate profile** makes the selected profile the active one.

The button editor is laid out around a picture of the mouse, with a line from each button's two
bindings (normal and G-shift) to that button. Hovering over or clicking into a binding highlights its line.
No product photo ships with g502ctl. To see one, save the standard 1200×1200 three-quarter G502 HERO photo
(cable to the lower left, logo to the upper right) as `~/.g502ctl/g502.png`, or set `G502CTL_IMAGE` to its path.
Without a photo the GUI draws a plain outline in its place, with the same markers.

## Command line

```powershell
g502ctl info                    # device, firmware, flash layout, profiles
g502ctl show                    # all profiles with both button layers
g502ctl show --rom 3            # factory profile 3 (it has a G-shift layout)
g502ctl export my.json          # everything as editable JSON
g502ctl apply my.json --dry-run # list the sectors that would change
g502ctl apply my.json
```

Quick edits (every one supports `--dry-run`):

```powershell
g502ctl bind 1 g6 special:gshift          # G6 (sniper button) becomes the G-shift key
g502ctl bind 1 g7 key:ctrl+c --gshift     # G-shift + G7 = copy
g502ctl bind 1 g8 key:ctrl+v --gshift     # G-shift + G8 = paste
g502ctl dpi 1 400 800 1600 3200 --default 1 --shift 0
g502ctl rate 1 1000
g502ctl led 1 logo breathing --color "#ff0040" --period 3000
g502ctl rename 1 "Work"
g502ctl profile 1                          # make profile 1 active
g502ctl reset 3                            # back to the factory profile
g502ctl backup / g502ctl restore FILE
g502ctl mode onboard                       # host mode hands control to software
g502ctl bindings                           # full binding syntax
```

Buttons: `left right middle g4(back) g5(forward) g6(sniper) g7(DPI down) g8(DPI up) g9(profile) tilt_left tilt_right`.

Bindings:

| syntax | meaning |
|---|---|
| `button:left`, `button:back`, `button:left+right`, `button:6` | mouse buttons |
| `key:ctrl+shift+t`, `key:f13`, `key:0x68` | keyboard key with modifiers |
| `consumer:volume_up`, `consumer:0x00cd` | media / consumer keys |
| `special:gshift` | **G-shift**: hold to use the G-shift bindings |
| `special:dpi_up` `dpi_down` `dpi_cycle` `dpi_default` `dpi_shift` | DPI |
| `special:profile_next` `profile_prev` `profile_cycle` | profiles |
| `special:wheel_left` `wheel_right` | horizontal scroll |
| `disabled` / `default` | do nothing / factory behaviour |
| `macro:S:O`, `raw:XXXXXXXX` | existing macro reference / raw 4-byte binding |

A config only needs the keys you want to change. See [examples/gshift.json](examples/gshift.json).

## How it works

The mouse speaks Logitech's HID++ 2.0 over a vendor HID interface. Profiles live in 256-byte
flash sectors read and written through feature `0x8100` (Onboard Profiles). Each profile has two
16-entry button tables: the normal one and the G-shift one, which the firmware switches to while a
button bound to special function `0x0B` is held. See [docs/PROTOCOL.md](docs/PROTOCOL.md) for
the format, and [docs/INSTALLER_ANALYSIS.md](docs/INSTALLER_ANALYSIS.md) for what the G HUB installer
does and does not contain.

## Tests

```powershell
python -m unittest discover -s tests
```
The tests run against a simulated mouse loaded with a real G502 HERO flash dump (`tests/fixtures`).

## Disclaimer

Not affiliated with or endorsed by Logitech. "Logitech", "G502", "G HUB" and "G-shift" are
trademarks of their owners. Use at your own risk. Factory (ROM) profiles cannot be overwritten,
and `g502ctl reset` or `restore` puts a profile back.
