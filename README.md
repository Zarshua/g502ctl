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

If Windows Smart App Control blocks `g502ctl-gui.exe` (it blocks unsigned launchers that pip creates),
run `pythonw -m g502ctl.gui` instead, or point a shortcut at it.

### The mouse picture

The button editor is laid out around a picture of the mouse. A line runs from each button's two bindings
(normal and G-shift) to that button, and hovering over or clicking into a binding highlights its line.

By default the picture is **g502ctl's own drawing** of the mouse (`g502ctl/artwork.py`, MIT licensed with
the rest of the project). Its logo ring and DPI bars light up in the colours of the profile you're editing,
and they update as you change the Lighting settings.

#### Using Logitech's photo instead (optional)

Logitech's product photo of the same view can replace the drawing, but **it is not included**: it is
Logitech's photo, and a disclaimer doesn't give this repository the right to redistribute it; that would need
Logitech's permission. To use your own copy:

1. **Get it.** It is Logitech's "programmable buttons" shot of the G502 HERO, which marks the 11 buttons
   with blue dots and the wheel tilt with blue arrows, seen from the front left (cable to the lower left,
   logo to the upper right). Look for it in the photos on the
   [G502 HERO product page](https://www.logitech.com/en-us/products/mice/g502-hero-gaming-mouse.html)
   or on retailer listings of the mouse, which reuse Logitech's images. One known copy is on
   [Walmart's listing](https://i5.walmartimages.com/asr/70b7d54c-54c7-454a-83b4-9a077616780d.5a8d06a50eb1fc8bb7045fb0e62760b1.jpeg)
   (a JPEG, so do step 2).
   Use the square version; the marker positions were measured on a 1200×1200 copy, and other square sizes
   are scaled to fit.
2. **Convert it to PNG** if it is a JPEG or WebP, because Tk reads only PNG and GIF. In Paint: open it,
   then **File → Save as → PNG picture**.
3. **Store it** as `g502.png` in the g502ctl folder in your home directory:

   | system | path |
   |---|---|
   | Windows | `C:\Users\<you>\.g502ctl\g502.png` |
   | Linux / macOS | `~/.g502ctl/g502.png` |

   To keep it somewhere else, set `G502CTL_IMAGE` to its full path. If you set `G502CTL_HOME`,
   the GUI looks for `g502.png` in that folder instead.

Restart the GUI to load the photo; delete or rename the file to go back to the drawing. If the dots don't
line up with the markers, the image is a different crop of the photo.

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
