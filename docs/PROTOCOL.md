# G502 HERO onboard memory: protocol notes

Everything in this file was observed on a G502 HERO (`046d:c08b`, firmware `U1 27.03 build 0010`,
bootloader `BOT 81.00`) with read-only probes, plus write/readback/restore tests on profile 5.
The "source" column says where each fact comes from.

## Transport

| item | value | source |
|---|---|---|
| USB interface | MI_01, top-level collections with usage page `0xFF00` | Windows device list |
| short report | ID `0x10`, 7 bytes, usage `0x0001` (COL04) | HidP_GetCaps |
| long report | ID `0x11`, 20 bytes, usage `0x0002` (COL05) | HidP_GetCaps |
| device index | `0xFF` (wired) | replies |
| protocol | HID++ 4.2 (root ping) | ping |

Request: `[report_id, 0xFF, feature_index, function<<4 | sw_id, params...]`.
Error: `[0x11, 0xFF, 0xFF, feature_index, function<<4 | sw_id, code]`. Codes: 2 = invalid argument,
3 = out of range, 7 = invalid function, 9 = unsupported.

## Feature table (this firmware)

```
 0 0x0000 Root              7 0x1e00 (hidden)        14 0x00c2 DfuControlSigned
 1 0x0001 FeatureSet        8 0x1e22 (hidden)        15 0x1801 ManufacturingMode (hidden)
 2 0x8070 ColorLEDEffects   9 0x1eb0 TdeAccess (h)   16 0x1802 DeviceReset (hidden)
 3 0x0003 DeviceFwVersion  10 0x2201 AdjustableDPI   17 0x1806 ConfigurableDeviceProperties (hidden)
 4 0x0005 DeviceName       11 0x8060 ReportRate      18 0x18b1 (hidden)
 5 0x1300 LedControl       12 0x8100 OnboardProfiles
 6 0x18a1 LedTest (hidden) 13 0x8110 MouseButtonSpy
```
g502ctl only uses 0x0000, 0x0001, 0x0003, 0x0005, 0x2201 (read), 0x8060 (read), 0x8070 (read) and 0x8100.

* `0x2201 fn1` sensor DPI list: `0064 e032 6400` = 100 to 25600 DPI in steps of 50 (an entry `0xE000|n` means "step n").
* `0x8060 fn0` report-rate bitmap `0x8b`: bit *i* set means a (i+1) ms interval is supported, so 1, 2, 4 and 8 ms (1000/500/250/125 Hz).
* `0x8070 fn1` zones: zone 0 location 1 (`primary`, the DPI LEDs), zone 1 location 2 (`logo`). Each zone has 4 effects: off, fixed, cycle (0x03) and breathing (0x0A).

## 0x8100 Onboard Profiles

`getDescription` = `01 02 01 05 05 0b 10 0100 0a 01`:

| field | value |
|---|---|
| memory model | 1 |
| profile format | 2 |
| macro format | 1 |
| user profiles / factory profiles | 5 / 5 |
| buttons | 11 |
| sectors | 16 |
| sector size | 256 |
| mechanical layout | `0x0a`: bit 1 = G-shift, bit 3 = DPI shift |

Functions: 0 describe, 1 setMode (1 onboard, 2 host), 2 getMode, 3 setCurrentProfile(sector),
4 getCurrentProfile, 5 memoryRead(sector, offset) returning 16 bytes, 6 memoryAddrWrite(sector, offset, length),
7 memoryWrite(16 bytes), 8 memoryWriteEnd, 11 getCurrentDpiIndex, 12 setCurrentDpiIndex.

* `memoryRead` with `offset > size-16` fails with error 2, so the last chunk is read at offset 240.
* Writes: `addrWrite(sector, 0, 256)`, sixteen 16-byte `memoryWrite` calls, then `writeEnd`. Writing to sectors `>= 0x0100` is refused.
* User sectors end in a big-endian **CRC-16/CCITT-FALSE** (poly 0x1021, init 0xFFFF) over bytes 0..253. All 6 used sectors on the test mouse matched. ROM sectors have no CRC.
* Calling `setCurrentProfile` again makes the firmware reload the profile. This also resets the live DPI level to the profile default.

### Sector map

| sector | content |
|---|---|
| `0x0000` | directory: 4-byte entries `[sector BE16, enabled, 0]`, ended by `ff ff 00 00` |
| `0x0001`–`0x0005` | user profiles 1–5 |
| `0x0006`–`0x000f` | free (macros would go here) |
| `0x0100` | factory directory + firmware id `U127.03_B0010` + factory tables |
| `0x0101`–`0x0105` | factory profiles 1–5 (read-only) |

### Profile layout (format 2)

| offset | size | field |
|---|---|---|
| 0 | 1 | report interval in ms (1 = 1000 Hz) |
| 1 | 1 | default DPI index |
| 2 | 1 | DPI-shift index |
| 3 | 10 | 5 × DPI, LE16; `0000` = unused |
| 13 | 3 | profile colour (unused) |
| 16 | 16 | misc (`ff`, kept as-is) |
| 32 | 64 | 16 × button binding (11 used) |
| 96 | 64 | 16 × **G-shift** binding |
| 160 | 48 | name, UTF-16LE (G HUB uses `PROFILE_NAME_DEFAULT`) |
| 208 | 22 | 2 × 11-byte LED effect: slot 0 = logo, slot 1 = primary (DPI LEDs). Note: the reverse of the 0x8070 zone order |
| 230 | 22 | 2 × 11-byte second LED copy: shown after a profile switch, so it must match the first copy (G HUB writes both) |
| 252 | 2 | `ff ff` |
| 254 | 2 | CRC |

Button slot order, read from factory profile 1: `0 left, 1 right, 2 middle, 3 G4 back, 4 G5 forward,
5 G6 DPI shift, 6 G7 DPI down, 7 G8 DPI up, 8 G9 profile cycle, 9 tilt right, 10 tilt left`.

### Bindings (4 bytes)

| bytes | meaning |
|---|---|
| `80 01 hh ll` | mouse buttons, BE bitmask (`0001` left, `0002` right, `0004` middle, `0008` back, `0010` forward) |
| `80 02 mm kk` | key: modifier bitmap (`01` Ctrl, `02` Shift, `04` Alt, `08` GUI, `1x`–`8x` right-hand modifiers) + HID usage |
| `80 03 hh ll` | consumer usage |
| `90 ss ff ff` | special: `01` wheel left, `02` wheel right, `03` DPI up, `04` DPI down, `05` DPI cycle, `06` DPI default, `07` DPI shift, `08` profile next, `09` profile prev, `0a` profile cycle, **`0b` G-shift**, `0c` battery |
| `00 ss 00 oo` | macro at sector/offset |
| `80 00 00 00` | disabled |
| `ff ff ff ff` | unprogrammed (firmware default) |

G HUB sometimes writes specials with other trailing bytes (`90 07 ff 00`). The firmware ignores
them, and g502ctl keeps them unchanged when the action is the same.

#### G-shift evidence

Factory profile 3 (`0x0103`) is a productivity layout. Its normal table binds slot 5 (G6) to `90 0b`.
Its G-shift table (offset 96) holds `Ctrl+T`, `Ctrl+F4`, `Ctrl+Shift+T`, `Ctrl+X`, `Ctrl+Z`, `Ctrl+0`,
`Ctrl+Tab` and `Ctrl+Shift+Tab` on the other buttons. This confirms that special `0x0B` is G-shift and
that the second table is the G-shift layer. `g502ctl show --rom 3` prints it.

### LED effect (11 bytes)

| mode byte | layout |
|---|---|
| `00` off | — |
| `01` fixed | `01 RR GG BB 00 …` |
| `03` cycle | `03 00 00 00 00 00 PP PP II …` (period ms BE, intensity %, 0 = 100) |
| `0a` breathing | `0a RR GG BB PP PP WW II …` (period BE, waveform, intensity) |
| `ff…ff` | unset (factory profiles) |
