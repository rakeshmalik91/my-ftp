# myFTP

<img src="assets/icon.png" alt="myFTP" width="96" align="right">
Serve any local folder over HTTP with in-browser previews - videos, images,
PDFs, music and text files play straight in the browser on your phone, tablet
or another PC. No uploads, no client software.

## Quick start

| | |
| --- | --- |
| **Double-click `run.bat`** (Windows) / **`./run.sh`** or **`run.command`** (Linux/macOS) | serves `D:\Downloads` / `~/Downloads` on port 8999 |
| **Double-click `tray.bat`** / **`./tray.sh`** or **`tray.command`** | same server, from the system tray (menu bar on macOS) |
| **`stop.bat`** / **`./stop.sh`** | stops the servers and the tray app |
| **`pip install -r requirements.txt`** | Qt for the tray app (optional) |

Then open the printed `http://<your-ip>:8999/` on your other device.

`scripts/serve.py` needs only Python 3.8+; the tray app also needs
[PySide6](requirements.txt). For Linux/macOS installs (`ffmpeg`, `exiftool`),
per-platform config/log locations and tray caveats, see
[docs/CROSS_PLATFORM.md](docs/CROSS_PLATFORM.md).

## What it does

- **Folder listing** - sizes, dates, sortable Name/Size/Modified columns
  (remembered), no dot-files or `desktop.ini` clutter.
- **Details pane** - preview plus metadata for the selected file: runtime,
  dimensions, bitrate and codecs for media, dimensions and EXIF (camera,
  lens, ISO, exposure, ...) for images and camera raw files, and PDF page one.
- **Preview in the browser** - images (JPEG, PNG, animated GIF, WebP, AVIF,
  camera raw like ARW/DNG/CR2, plus HEIC/TIFF/PSD via Pillow or ffmpeg), with
  a **Save as JPG** button for the raw/HEIC formats, video, audio, text and
  code (detected by content, so `Makefile`, `.env`, `Dockerfile`, ... all
  open), and PDFs in a bundled PDF.js viewer with page/zoom controls.
- **Image viewer** - arrows, keyboard and swipe step through every image in
  the folder; wheel, pinch and double click/tap zoom, drag pans.
- **Video** - custom player with seek bar, volume, speed, subtitles, PiP and
  fullscreen. A sibling `Movie.srt` is loaded automatically. Formats browsers
  cannot play (HEVC/mkv/avi/wmv/flv, or MP4s without a leading `moov`) are
  converted with ffmpeg on the fly.
- **Several folders at once** - each one served under its own name, so the
  breadcrumbs read `Home / Photos / 2026 / IMG_1234.ARW`
  (`--share Photos=D:\Pictures --share Docs=D:\Docs`, or a list in the tray
  app's Preferences).
- **Share** - upload files or whole folders to the Uploads folder.
- **About / Logs** buttons on every page; rolling logs under `scripts\logs\`.
- System tray app: start/stop/restart, folders, preferences, autostart.

## Screenshots

| Home                                               | Image folder viewer                                | Music folder viewer                                | Video player                                       | Server settings                                                                                           |
| ----------------------------------------------------| ----------------------------------------------------| ----------------------------------------------------| ----------------------------------------------------| -----------------------------------------------------------------------------------------------------------|
| <img src="assets/screenshots/ss1.jpg" width="220"> | <img src="assets/screenshots/ss2.jpg" width="220"> | <img src="assets/screenshots/ss3.jpg" width="220"> | <img src="assets/screenshots/ss4.jpg" width="220"> | <img src="assets/screenshots/ss5.jpg" width="220"></br><img src="assets/screenshots/ss6.jpg" width="220"> |

## Layout

| Path | Contents |
| --- | --- |
| `assets/` | `my-ftp.ico`, `icon.png`, screenshots, generated config (`view-config.json`, `tray-config.json`) |
| `scripts/` | `serve.py` (the entry point), the `myftp/` package it is a facade over, `utils/icon.py` and the rolling logs |
| `static/` | bundled PDF.js, `pdf-viewer.js`, `video-player.js`, `image-viewer.js`, `share.js` |
| `docs/` | detailed documentation |
| `test/` | the test suite (`run_tests.py`, `test_serve.py`, `test_http.py`, `client/`) |
| `run.bat`/`run.sh`, `stop.bat`/`stop.sh`, `tray.bat`/`tray.sh`, `tray.pyw` | launchers (Windows + Linux/macOS) and the tray app |

## Running the tests

```
run_all_tests.bat  (Windows)  /  ./run_all_tests.sh  (Linux/macOS)
                                 (or)   python3 test/run_tests.py
```

Runs the Python tests for `serve.py` plus a live server on fixture files, and
the client tests for the static JavaScript (needs `node`; skipped without it).
No third-party packages are installed, and `pytest` is not required.

## Documentation

- [docs/USAGE.md](docs/USAGE.md) - command line, web UI, media support, uploads,
  logs and configuration.
- [docs/TRAY.md](docs/TRAY.md) - the system tray app, its menu and preferences.
- [docs/CROSS_PLATFORM.md](docs/CROSS_PLATFORM.md) - Linux/macOS support:
  installs, per-platform paths, autostart, packaging and CI/release.

## License

[GNU General Public License v3](LICENSE) - Copyright (C) 2026 Rakesh Malik.
Co-authored by Stepfun Step 5 and Meta Muse Ember 1.1.
