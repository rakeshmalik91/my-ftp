# Linux & macOS support — audit and required changes

Status: **implemented** — §3–§6 changes are in the tree (see §7 checklist);
§8 CI/release automation is covered by the following commits.
This document records what must change for my-ftp to run on Linux and macOS
in addition to Windows, grouped by area. It was written from a full read of
the server package (`scripts/myftp/`), the tray app (`tray.pyw`), the
launchers, `packaging/`, and the test suite — file references are to the
pre-change tree.

## 1. Summary

| Area | Windows today | Linux / macOS | Verdict |
| --- | --- | --- | --- |
| Core server (`scripts/serve.py`, `scripts/myftp/`) | stdlib only, `#!/usr/bin/env python3` already present | runs as-is in almost all respects | mostly portable — small fixes (§3) |
| Media tools (`ffmpeg`/`ffprobe`, ExifTool, Pillow) | `ffmpeg` on PATH, bundled `exiftool.exe`, GPU encoders NVENC/QSV/AMF | install via apt/brew; bundled ExifTool is a Windows build and cannot run; macOS GPU encoder is VideoToolbox | needs fixes (§4) |
| Tray app (`tray.pyw`) | native template: `pythonw`, Startup-folder `.lnk` via PowerShell COM, `D:\Downloads` default, `Segoe UI Emoji` icons | no `pythonw`, no Windows Startup folder, no `D:` drive, different emoji fonts; system tray is a menu-bar/status-notifier icon with DE caveats | the main work (§5) |
| Launchers | `run.bat`, `tray.bat`, `stop.bat`, `run_all_tests.bat`, `release.bat` | no `.bat` support at all | add `.sh` (+ macOS `.command`) equivalents (§6) |
| Packaging / release | PyInstaller onedir `.exe` pair + WiX `.msi`, driven by `release.bat` + `packaging/release_tools.py` (PowerShell, `netstat`/`taskkill`, hard-coded `.exe`) | PyInstaller works (`strip=False`, `.ico` icon is Windows-only); WiX/MSI is Windows-only by definition | platform-aware specs + cross-platform build/release tooling (§6) |
| Tests | pass on Windows; several tests hard-code Windows paths/semantics (`D:\…` shares, `.lnk` autostart) | `basename()`/`folder_name()` split only on the host separator, so `D:\…` literals misbehave on POSIX; autostart tests assume a `.lnk` | make helpers separator-agnostic and tests platform-aware (§3, §5) |

Platforms in scope: **Windows 10/11 (existing), Linux x86_64** (glibc
distros; tray needs a desktop with a status-notifier/AppIndicator host),
**macOS 12+ arm64 and x86_64** (tray = menu-bar app). Mobile clients are
unchanged: the web UI is already browser-based and platform-neutral.

## 2. What is already portable (no change needed)

- `scripts/serve.py` is a thin facade over `scripts/myftp/`; the package is
  pure stdlib (`http.server`, `threading`, `subprocess`, `shutil.which`).
- `NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)`
  (`scripts/myftp/state.py:57`) is `0` on POSIX, which `subprocess` accepts;
  every `creationflags=NO_WINDOW` call site is therefore already safe.
- Path handling in the handler (`split_url`, `rel_of`, zip arcnames) builds
  URLs with `/` and filesystem paths with `os.sep` consistently; upload
  validation (`safe_upload_path`, `kinds.py`) is deliberately stricter than
  any single OS requires.
- External binaries are located with `shutil.which()` argument lists — no
  shell strings — so quoting/escaping is not a portability problem.

## 3. Core server changes

1. **Frozen log directory** — `state.py:34-36` uses `%LOCALAPPDATA%` or the
   temp dir on every platform. Linux/macOS need their idiomatic equivalents
   (`~/.local/state/my-ftp/logs` / `~/Library/Logs/myFTP`), with the
   `XDG_STATE_HOME` override honoured on Linux. Source-tree runs keep
   `<root>/logs` everywhere (unchanged).
2. **User config directory** — `state.py:40` and the duplicate in
   `tray.pyw:63` both hard-code `~/.my-ftp`. Keep Windows exactly as-is
   (existing installs); on Linux use `$XDG_CONFIG_HOME/my-ftp` (default
   `~/.config/my-ftp`), on macOS `~/Library/Application Support/myFTP`.
   Both readers must agree (the tunnel-state file and `view-config.json` are
   shared between tray and server), and both must fall back to a legacy
   `~/.my-ftp/*.json` when the new location has no file yet.
3. **Port-in-use message** — `server.py:183-185` tells the user to run
   `stop.bat`. Make the text platform-neutral.
4. **LAN address discovery** — `net.py:7` relies on `gethostname()` resolving
   to a LAN address, which fails on some Linux/macOS setups (hostname →
   loopback only). Add the UDP-connect trick (connect a UDP socket to a
   public address, read `getsockname()`) as a fallback; both are stdlib and
   platform-neutral.
5. **Hidden junk files** — `is_hidden_name` (`kinds.py:181`) already hides
   everything starting with `.`, which covers `.DS_Store`, `.Trash-*`,
   `.fseventsd`, etc. Add the few non-dot macOS names (`Icon\r`,
   `Network Trash Folder`, `Temporary Items`) to `HIDDEN_NAMES` for
   completeness; Windows names stay.
6. **Reserved device names on upload** — `safe_upload_path` rejects `< > | ?
   *` and trailing dots (Windows rules) on all platforms; that conservatism
   is fine to keep, but Windows reserved names (`CON`, `PRN`, `AUX`, `NUL`,
   `COM1`–`LPT9`) are not rejected and only fail at write time — reject them
   on `win32` only, so Linux/macOS keep allowing the (legal there) names.
7. **Case sensitivity** — share names are matched case-insensitively
   (`SHARE_LOOKUP`, `handler.py:145`) on every platform. On Linux the
   filesystem itself is case-sensitive (two folders `Photos`/`photos` can
   coexist) while macOS APFS is case-insensitive by default; keeping the
   case-insensitive share-name rule everywhere is the consistent choice and
   stays documented behaviour, not a bug.
8. **Symlinks** — `split_url` checks the *lexical* prefix, not the resolved
   path, on all platforms. A symlink inside a served folder pointing outside
   it is served. This is pre-existing behaviour on Windows and is kept
   (documented), not silently changed by the port.
9. **`tray.bat` bug (found during audit)** — it launches
   `scripts\serve.py` detached, not `tray.pyw`, despite its name and the
   README description. Fix it to launch the tray app; the new POSIX
   launchers follow the fixed behaviour.

## 4. Media-tool changes

1. **ExifTool** — `exif.py:19` prefers the bundled
   `lib/exif-tools/exiftool.exe` (a Strawberry-Perl Windows build with
   `.dll`s). On Linux/macOS that file must never be executed. Resolution
   order becomes: bundled `exiftool.exe` on Windows only; elsewhere an
   executable `lib/exif-tools/exiftool` if present, then `shutil.which(
   "exiftool")`. The built-in TIFF reader remains the dependency-free
   fallback, so a machine with no ExifTool still works. POSIX release
   artifacts must not ship the Windows Perl tree (it is large and dead
   weight); PyInstaller specs include `lib/` only on Windows.
2. **GPU encoders** — `transcode.py:25` lists `h264_nvenc, h264_qsv,
   h264_amf` (all Windows-centric) and `server.py:92` hard-codes the same
   CLI choices. Add `h264_videotoolbox` for macOS (with its `-q:v` quality
   argument form) and make the candidate list platform-aware:
   macOS → VideoToolbox first; Linux → NVENC/QSV (VAAPI needs an
   `hwupload` filter chain and is follow-up work — the 1-frame probe in
   `detect_h264_encoder` already rejects encoders that cannot initialise,
   so listing a broken candidate is safe but pointless); Windows unchanged.
3. **Install instructions** (docs, §6): Linux `sudo apt install ffmpeg
   libimage-exiftool-perl` (or distro equivalent); macOS `brew install
   ffmpeg exiftool`. Nothing is bundled for POSIX in this iteration beyond
   what PyInstaller collects from the host Python environment.

## 5. Tray app changes (`tray.pyw`)

1. **Default folder** — `DEFAULT_FOLDER = "D:\\Downloads"` (`tray.pyw:86`)
   is meaningless off Windows. Windows keeps `D:\Downloads` (existing
   installs/tests); Linux/macOS use `~/Downloads`.
2. **Frozen log/config dirs** — same platform mapping as §3 items 1–2;
   `LOG_DIR` and `USER_CONFIG_DIR` are duplicated between `tray.pyw` and
   `state.py` and must stay in sync (comment in both places).
3. **Icon** — `ICON_FILE` is `my-ftp.ico` (`tray.pyw:67`), loadable by Qt
   mainly on Windows. Linux/macOS use `icon.png` (and a new
   `assets/my-ftp.icns` for macOS bundles), generated by extending
   `scripts/utils/icon.py` with an `icns` writer (PNG-packed entries).
4. **Emoji menu icons** — `emoji_icon()` hard-codes `Segoe UI Emoji`
   (`tray.pyw:374`). Use `Apple Color Emoji` on macOS and
   `Noto Color Emoji` on Linux.
5. **Autostart (login item)** — `startup_lnk()`/`set_autostart()`
   (`tray.pyw:445-499`) create a Startup-folder shortcut through a
   PowerShell COM script and point it at `pythonw.exe`. Replace with a
   per-platform `autostart_path()` / `set_autostart()`:
   - Windows: unchanged (`.lnk` in the Startup folder).
   - Linux: `~/.config/autostart/my-ftp-tray.desktop` (`$XDG_CONFIG_HOME`
     honoured), `Exec=` with the tray command line, `X-GNOME-Autostart-enabled=true`.
   - macOS: `~/Library/LaunchAgents/com.myftp.tray.plist` (launchd,
     `RunAtLoad`, arguments array — no quoting problems), logs to the
     tray log directory.
   The preferences checkbox text changes from “Start my-ftp with Windows”
   to “Start my-ftp at login”. The Windows helper names are kept as the
   Windows branch so existing tests keep meaning the same thing there.
6. **Separator-agnostic names** — `normalize_shares()` and
   `PreferencesDialog.folder_name()` use `os.path.basename`, which on POSIX
   does not split `D:\Music\Hindi`. A small helper that splits on both `/`
   and `\` makes saved configs and tests behave identically everywhere.
   `default_upload_folder()` already strips both separators.
7. **Cloudflare download URL** — `cloudflared_download_url()`
   (`tray.pyw:841-850`) returns the Linux binary for every non-Windows OS.
   Add the macOS assets (`cloudflared-darwin-arm64` /
   `cloudflared-darwin-amd64`). The downloaded binary already gets
   `chmod 0o755` off-Windows (`tray.pyw:1352`).
8. **Serveo/ssh message** — “ssh.exe was not found” (`tray.pyw:1361`) →
   platform-neutral text (OpenSSH ships with macOS and most Linux distros).
9. **System-tray availability caveats (documented, not fixable in code)** —
   on macOS the tray icon is a menu-bar item (the app should be treated as
   an accessory/agent); on Linux it needs a status-notifier host — GNOME
   requires the AppIndicator extension, KDE/Unity/Xfce work out of the box.
   Headless machines have no tray at all and the app exits 1 by design, as
   today on Windows-without-desktop.
10. **App identity** — the `SetCurrentProcessExplicitAppUserModelID` calls
    are already `win32`-guarded; nothing to do (Qt's
    `setApplicationName` already runs everywhere).

## 6. Launchers, packaging, distribution

1. **POSIX launchers** mirroring the `.bat` set:
   `run.sh` (serve `~/Downloads` on 8999), `tray.sh` (detached tray via
   `nohup`, logs to the tray log), `stop.sh` (`pgrep -f` for
   `serve.py`/`tray.pyw`, kill, then report whether the port is free),
   `run_all_tests.sh` (`python3 test/run_tests.py`), plus `run.command`
   and `tray.command` so macOS Finder double-click opens a Terminal.
   All are `chmod +x` in git and LF-only via `.gitattributes`.
2. **Cross-platform build script** — `packaging/build_release.py`
   (stdlib only): compile-check → tests (skippable) → PyInstaller server +
   tray → stage one merged folder with `VERSION` stamped → smoke-test →
   archive + SHA-256. Windows archive is `.zip`; Linux/macOS archives are
   `.tar.gz` (preserves the executable bits PyInstaller needs). This
   replaces the PowerShell staging/checksum steps of `release.bat`;
   `release.bat` itself keeps its Windows-only WiX/MSI + `--upload`
   behaviour, and `release.sh` wraps the new script.
3. **`release_tools.py`** — `_kill_listening()` uses `netstat`/`taskkill`
   (Windows-only): add `lsof`/`fuser` fallbacks on POSIX. `smoke()` hard-
   codes `.exe` names, `%LOCALAPPDATA%` log paths and `USERPROFILE`:
   make executable suffix, scratch-home env and log path platform-aware,
   and add a `--server-only` smoke mode for headless CI (the tray phase
   needs a desktop). `release_notes()` hard-codes the Windows zip/MSI
   download list: generalise to a multi-artifact notes builder (the old
   signature stays for `release.bat`).
4. **PyInstaller specs** — `icon=` must be `.ico` on Windows, `.icns` on
   macOS, `.png` elsewhere; `lib/` datas only on Windows (§4.1). macOS
   `.app` bundle/`BUNDLE` and code-signing/notarisation are **follow-up
   work**, not this iteration: the macOS tarball ships the two binaries
   plus usage notes (`xattr -dr com.apple.quarantine` for Gatekeeper).
   Linux ships a `.desktop` entry (`packaging/my-ftp-tray.desktop`) in the
   tarball.
5. **Docs** — README quick-start gains the POSIX rows; `docs/TRAY.md` and
   `docs/USAGE.md` autostart/launcher sections get the per-platform paths;
   requirements (`requirements.txt`) and this file are the install
   reference: Python 3.9+ for the tray (PySide6 wheels; the server alone
   still needs only 3.8+), Linux Qt runtime libs (`libegl1 libgl1
   libxkbcommon-x11-0` on Debian/Ubuntu), `ffmpeg` + `exiftool` from the
   distro/brew.
6. **`.gitignore`/`.gitattributes`** — ignore `.DS_Store` and friends;
   pin `*.sh`/`*.command`/`*.desktop` to LF.
7. **Packaged vs external dependencies (verified against a staged build)** —
   packaged by PyInstaller into `_internal/` when present in the build
   environment (build scripts install them if missing): the CPython
   runtime, PySide6 with its Qt platform/image-format plugins
   (`qwindows`/`qxcb`/macOS equivalents are collected automatically and
   were confirmed in a staged Windows build), Pillow (+ its binary
   decoders) and pillow-heif, the app's `static`/`templates`/`assets`
   data folders, and — Windows only — the vendored ExifTool tree under
   `lib/`. External by design, with graceful fallbacks in code: `ffmpeg`/
   `ffprobe` (video conversion/thumbnails; without it those features say
   so and everything else works), a system `exiftool` on Linux/macOS
   (built-in TIFF reader fallback), OpenSSH for Serveo (ships with macOS
   and most Linux distros), and `cloudflared`, which the tray downloads
   on first use into `<config-dir>/bin` (per-user, writable on every
   platform - never the install folder). Linux builds additionally need
   the system `libEGL`/`libGL`/`libxkbcommon` libraries at runtime in
   the worst case; the release workflows install them before building so
   PyInstaller can collect what it can.

## 7. Implementation checklist

- [x] §3 server: platform config/log dirs (+ legacy fallback), neutral
      port message, UDP LAN fallback, reserved-name upload guard (win32),
      extra hidden names.
- [x] §4 media: ExifTool resolution per platform, VideoToolbox encoder
      + CLI choice, specs exclude Windows `lib/` off-Windows.
- [x] §5 tray: default folder, icon/emoji font per platform, autostart
      per platform, separator-agnostic basename, cloudflared macOS URL,
      neutral ssh message, fixes `tray.bat` target.
- [x] §6 launchers/packaging: `.sh`/`.command` launchers,
      `packaging/build_release.py` + `release.sh`, platform-aware
      `release_tools.py` (kill, smoke incl. `--server-only`, notes),
      spec icons, `my-ftp.icns`, desktop entry, gitignore/attributes.
- [x] Tests: tray/path helpers pass on POSIX (both-separator basename,
      platform-aware autostart/default-folder expectations), new
      `h264_videotoolbox` args test, smoke missing-stage still reports
      both executables; full suite green on Windows, exercised on
      Linux/macOS by CI.
- [x] Docs: README + TRAY/USAGE launcher/autostart updates.

## 8. CI and release automation (separate commits, planned here)

- **CI** (`.github/workflows/ci.yml`): on every push/PR, matrix over
  `windows-latest`, `ubuntu-latest`, `macos-latest` × Python 3.10–3.12:
  install `requirements.txt` + `ffmpeg`/`exiftool`, compile-check, run
  `test/run_tests.py` (client tests need `node`, present on the runners).
  Qt is faked in the tray tests, so no display is needed — but PySide6
  must still *install* cleanly per platform.
- **Release** (`.github/workflows/release.yml`): manual
  `workflow_dispatch` from `master` only. Computes today's date as the
  tag `YYYY.MM.DD`, builds the PyInstaller pair on all three OSes
  (Windows job also builds the WiX `.msi` via the pinned WiX v3 binaries,
  as `release.bat` does), smoke-tests headless (server phase), and a
  final job creates the tag on the latest `master` commit and publishes
  release **`my-ftp-YYYY.MM.DD`** with the per-platform archives
  (`my-ftp-YYYY.MM.DD-windows-x64.zip` + `.msi`,
  `my-ftp-YYYY.MM.DD-linux-x64.tar.gz`,
  `my-ftp-YYYY.MM.DD-macos-arm64.tar.gz`) and SHA-256 checksums.
  Re-running on the same day **replaces** that day's tag and release (the
  old release is deleted only after the new builds succeed); `release.bat
  --upload` behaves the same way.

## 9. Non-goals / follow-ups

- macOS `.app`/`.dmg`, signing and notarisation; Linux `.deb`/AppImage.
- VAAPI hardware encoding on Linux (needs filter-graph plumbing).
- Bundling `ffmpeg`/`exiftool` for POSIX (large, licence/redistribution
  review needed); POSIX installs use distro/brew packages.
- Non-UTF-8 filenames on Linux (surrogateescape paths) — unchanged from
  today, noted for completeness.
