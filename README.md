# myFTP

<img src="docs/icon.png" alt="myFTP icon" width="96" align="right">

Serve any local folder over HTTP with in-browser previews, so phones, tablets
and other PCs on the same network can open your videos, images, PDFs, music and
text files straight from the browser - no client software, no uploads.

Everything runs from this folder. `serve.py` and `run.bat` use only the Python
standard library - **no `pip install` needed**. The optional system tray app
(`tray.pyw`) additionally needs PySide6: `pip install -r requirements.txt`.

## Quick start

Double-click **[`run.bat`](run.bat)** and open the printed URL on your other
device, e.g.

```
Serving  D:\Downloads
  http://127.0.0.1:8999/
  http://192.168.29.83:8999/      <- use this one on other devices
```

To stop the server, close the window or double-click **[`stop.bat`](stop.bat)**.

## Features

- Serves any folder: `run.bat` shares `D:\Downloads`; pass your own path to
  `serve.py` (see below).
- Directory listing with file sizes, modified dates and media icons. The
  **Name / Size / Modified** columns are clickable: they sort and show
  ▲/▼ for the active column, and the choice is remembered for every folder and
  device via `view-config.json` (an explicit `?sort=size&order=desc` in the URL
  still wins and updates the stored choice). Folders always list above files.
- Files open in the browser instead of downloading:
  images, video (`<video>`), audio (`<audio>`), text/code, and PDFs in a
  built-in **PDF.js viewer** with its own toolbar.
- Text detection is by **content**, not just extension: `Makefile`, `.env`,
  `Dockerfile`, `*.conf`, and anything extensionless that is not binary opens
  in the text viewer (the first bytes are sniffed for NUL bytes and control
  characters, then cached per file).
- The PDF viewer is **fluid**: every page sits in one scrolling column, the
  indicator and `#page=N` follow the scroll, and only the pages near the
  viewport are rendered (so a long chapter stays light). Toolbar: page
  back/next, page box, page count, zoom in/out, fit-width, *Native* and
  download; arrows, space, `+`/`-`, `0`, `Home`/`End` work too. It falls back to
  an "Open PDF" link if PDF.js cannot load.
- One header row per page: the `myFTP` logo and name, the current path, and the
  buttons at the top right - **About**, **Logs**, **Share** and **Home**
  (plus Back/Open/Download on file pages). The app icon is also the favicon.
- **Share** opens a dialog to upload one or more files, or a whole folder, into
  the server root's `SHARED/` folder (e.g. `D:\Downloads\SHARED`) - always the
  root, never the folder you happen to be browsing - with per-file progress and
  a link to the result. Uploads stream straight to disk and the path is checked
  so nothing can escape `SHARED/`.
- **About** shows the version, copyright and licence; **Logs** browses
  `logs/serve-debug.log` and `logs/tray-debug.log` with auto-refresh, raw view
  and download.
- Dot files (`.env`, `.git/`, ...) and Windows shell clutter (`desktop.ini`,
  `Thumbs.db`, ...) are not listed. They are still reachable by direct URL.
- HTTP range support, so video seeking and PDF page scrolling work.
- Directory traversal is blocked - nothing outside the shared folder is
  reachable.
- Rolling debug log (3 days, logs/serve-debug.log) with client IP and User-Agent per request.
- The app icon is the site favicon and the page brand mark.

PDFs are rendered in-page by PDF.js, so phones, tablets and desktops all get the
same controls instead of a single-page embed or the native viewer. PDF.js is
bundled under `static/` and served from `/__static__/` - nothing is loaded from
the internet. HTML pages are sent with `Cache-Control: no-store` so edits show
up immediately.

## System tray app

[`tray.pyw`](tray.pyw) runs the server from the Windows notification area with no
console window. It is a Qt app, so it needs one Qt binding
(see [`requirements.txt`](requirements.txt)):

```
pip install -r requirements.txt      # installs PySide6
pythonw tray.pyw [FOLDER] [--port 8999] [--host 0.0.0.0]
```

Double-click [`tray.bat`](tray.bat) - it checks for Python and PySide6 first - or
run `tray.pyw` at logon with the **Start with Windows** preference. The
right-click menu has:

| Menu item | What it does |
| --- | --- |
| \U0001F310 Open in browser | Opens the served folder in your default browser |
| \u25B6 Start server | Starts `serve.py` |
| \u23F9 Stop server | Stops it (the tray icon stays) |
| \U0001F504 Restart myFTP | Restarts the whole tray app and its server |
| \u2699 Preferences... | Opens the preferences window (below) |
| \U0001F4DC Open debug log | Opens `logs/serve-debug.log` |
| \u2139 About | Shows the version, copyright and licence |
| \U0001F504 Restart myFTP | Restarts the whole tray app and its server |
| \u2716 Exit | Stops the server and closes the tray app - no confirmation |

Left-click or double-click the tray icon opens the browser.

### Preferences window

**Preferences...** opens a window with:

- **Served folder** - text field plus *Browse...* (Qt folder picker)
- **Port** - 1 to 65535
- **Start with Windows** - checkbox; adds/removes the Startup shortcut

Changing the folder or port while the server runs restarts everything.
Settings are stored in `tray-config.json` (per machine, git-ignored); the tray
icon is the shipped `my-ftp.ico`, which `icon.py` regenerates. If the tray app
misbehaves, check `logs/tray-debug.log`.

The first Qt binding found wins: PySide6, PyQt6, PyQt5, then PySide2.

## Command line

```
python serve.py [FOLDER] [--host 0.0.0.0] [--port 8999]
                [--force] [--log FILE]
```

| Option | Meaning |
| --- | --- |
| `FOLDER` | Folder to share (default: current directory) |
| `--host` | Bind address, `0.0.0.0` = all interfaces (default) |
| `--port` | Port (default `8999`) |
| `--force` | Start even if the port already has a listener |
| `--log` | Log file (default `logs/serve-debug.log`), or `none` to disable logging |

`stop.bat [PORT]` stops every running server **and tray app**, and reports
whether the port is free (default port `8999`) - handy when the tray menu is
unreachable.

## Accessing it from other devices

Make sure the devices are on the same network and that Windows Firewall allows
Python for private networks (Windows asks the first time). Then open the
`http://<your-ip>:8999/` URL printed at startup. The app prints every LAN
address it can find.

## Debug logs

Every request is written to `logs/serve-debug.log`, and the tray app writes its
own `logs/tray-debug.log` (pythonw has no console, so crashes land there):

```
logs/serve-debug.log
logs/serve-debug.log.2026-10-11
logs/serve-debug.log.2026-10-10
```

Both files roll at midnight and the last 3 days are kept; the folder is
git-ignored. Open them from the tray with **Open debug log**.

```
2026-10-12 08:29:52,717 INFO    192.168.29.186 "GET /MANGA/One%20Piece/OP_Chapter 1195.pdf HTTP/1.1" 200 - ua=Mozilla/5.0 (iPad; CPU OS 26_6_2 ...)
```

## Files

| File | Purpose |
| --- | --- |
| `serve.py` | The HTTP server (standard library only) |
| `icon.py` | Draws the icon; `python icon.py` regenerates `my-ftp.ico` and `docs/icon.png` |
| `run.bat` | Serves `D:\Downloads` on port 8999 |
| `stop.bat` | Stops running servers and the tray app |
| `tray.bat` | Starts the tray app (checks Python + PySide6) |
| `tray.pyw` | Qt system tray app (start/stop/restart, preferences, about) |
| `requirements.txt` | Qt dependency for the tray app |
| `my-ftp.ico` | Application / tray icon (16, 32 and 48 px) |
| `static/` | Bundled PDF.js + `pdf-viewer.js`, served at `/__static__/` |
| `tray-config.json` | Tray app settings (git-ignored, per machine) |
| `view-config.json` | Remembered listing sort (git-ignored, shared by devices) |
| `logs/` | Rolling debug logs (git-ignored) |

## License

Released under the [GNU General Public License v3](LICENSE). Copyright
(C) 2026 rakeshmalik91.
