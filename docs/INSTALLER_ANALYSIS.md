# What `lghub_installer.exe` contains

The installer was analysed statically with [REA](https://github.com/morluto/rea) (`rea-agents` 7.0.0,
run with `npx`). Nothing was executed.

| step | REA command | finding |
|---|---|---|
| 1 | `inspect-artifact` | root is a 71,348,656-byte PE32+ x64 file, sha256 `474e331f…2695` |
| 2 | `inspect-pe-certificates` | Authenticode PKCS#7, DigiCert Trusted G4 Code Signing CA chain (signature not verified by REA) |
| 3 | `inspect-pe-imports` | small native stub: COMCTL32, ADVAPI32 (ACL / token APIs), KERNEL32 |
| 4 | `inspect-pe-overlay --max-file-bytes 134217728` | no appended data; sections `.text` 87 KB … `.rsrc` **71.2 MB** |
| 5 | `inspect-pe-resources --max-file-bytes 134217728` | the bulk is `RT_RCDATA` #101, 70,836,656 bytes at file offset 497,068, starting with `MZ` |
| 6 | (carved #101 with a small script using REA's offsets) | second PE32+ file |
| 7 | `inspect-managed-artifact` | .NET Framework 4.7.2 IL-only assembly **`lghub_setup` v2026.8.2159.0**, 1,895 types, 17 managed resources |
| 8 | `inspect-managed-members` | namespaces `Logi`, `Logi.Util`, Sentry, System.Text.Json, System.Reflection.Metadata (ILRepack-merged) |

Managed resources: `lghub_setup.g.resources` (WPF/BAML UI), `logi_installer_shared.dll`,
`logi_codecs_shared.dll`, `logi_crashpad_handler.exe`, `vc_redist.x86/x64/arm64.exe`, and framework string tables.

String literals (from `inspect-managed-members`) show what it does: it is a **downloader/bootstrapper**.
It installs the VC++ runtime, downloads "depots" with `lghub_software_manager.exe` / `lghub_updater.exe`,
and then starts `lghub.exe` and `lghub_agent`. Examples: `Installer::Download and unpacking are done`,
`Updater (SW manager) error: Failed to install a depot!`, `Core::installRuntime: Runtime package verification failed`.
It reports crashes to Sentry.

## Consequence for this project

The installer has **no device protocol code**. A full-payload scan finds no HID++ strings,
no feature IDs and no onboard-profile logic. That code is in `lghub_agent`, which the installer
downloads at install time. So the protocol in [PROTOCOL.md](PROTOCOL.md) was worked out from the mouse
itself instead:

* feature discovery and `0x8100` description over HID++,
* a dump of all 16 user sectors and the read-only factory sectors,
* CRC verification against every stored sector,
* the factory G-shift profile (`0x0103`), which pins down special `0x0B` and the G-shift table,
* write / read-back / restore tests on an inactive profile.

Reproduce the installer analysis:

```powershell
npx -y rea-agents@latest inspect-pe-resources C:\path\lghub_installer.exe --max-file-bytes 134217728 --json
npx -y rea-agents@latest inspect-managed-artifact C:\path\payload.bin --json
npx -y rea-agents@latest inspect-managed-members  C:\path\payload.bin --detail complete --max-metadata-representation-bytes 536870912 --json
```
