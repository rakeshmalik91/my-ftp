# Using myFTP

The longer manual for [`scripts/serve.py`](../scripts/serve.py) and the web interface.
See [TRAY.md](TRAY.md) for the system tray app.

## Command line

```
python scripts\serve.py [FOLDER] [--host 0.0.0.0] [--port 8999]
                [--force] [--log FILE]
```

| Option | Meaning |
| --- | --- |
| `FOLDER` | folder to share (default: the current directory) |
| `--host` | bind address; `0.0.0.0` = every interface (default) |
| `--port` | port (default `8999`) |
| `--force` | start even if the port is already in use |
| `--log` | log file (default `scripts/logs/serve-debug.log`), or `none` |

Windows shortcuts:

| Script | What it does |
| --- | --- |
| `run.bat` | serves `D:\Downloads` on port 8999 in a console window |
| `stop.bat [PORT]` | stops every running server **and** tray app, reports whether the port is free |
| `tray.bat` | checks for Python and PySide6, then starts `tray.pyw` |
| `scripts/icon.py` | `python scripts\icon.py` regenerates `my-ftp.ico` and `docs/icon.png` |

Only `scripts/serve.py`, `scripts/icon.py`, `run.bat` and `stop.bat` are needed for a plain
HTTP share - they use nothing outside the standard library.

## Reaching it from other devices

The startup banner prints every address it can find:

```
Serving  D:\Downloads
  http://127.0.0.1:8999/
  http://192.168.29.83:8999/
```

Open the LAN address on your phone or tablet. Both devices must be on the same
network, and Windows Firewall will ask once to allow Python on private
networks.

## The web interface

### Header

Every page has one header row: the logo and **myFTP** name, the current path,
and buttons at the top right:

| Button | What it does |
| --- | --- |
| Home | back to the served root (`/`) |
| Back | up one folder, or the parent folder on a file page |
| Open | opens a PDF in the browser's native viewer (PDF pages only) |
| Download | saves the file |
| About | opens a popup with version, served folder, address, Python and licence |
| Logs | opens a popup with the rolling log files (see below) |
| Share | opens a dialog to upload files or a folder to `<root>\SHARED\` |

The header is **always visible**: on folder, About and Logs pages it stays fixed
while the content scrolls underneath it, and on media pages (video, PDF) the
page itself never scrolls - only the player or the PDF pages do. `100dvh` is
used so the iOS toolbar cannot change the layout height.

**About** and **Logs** open as popups over the current page, so the folder you
were browsing stays put (both also work as full pages at `?about` and `?logs`).
The Logs popup lists every file under `scripts\logs\`, follows the bottom of the
file as it grows, and offers Raw and Download views.

### Listing

- Folders are always listed above files.
- The **Name / Size / Modified** headers are buttons: click to sort, click again
  to reverse, and the active column shows an arrow. The choice is remembered in
  `view-config.json` and shared by every device and folder; an explicit
  `?sort=size&order=desc` in the URL still wins and updates the stored value.
- Dot files (`.env`, `.git/`, ...) and Windows clutter (`desktop.ini`,
  `Thumbs.db`, ...) are not listed. They stay reachable by direct URL.
- The app icon is also the site favicon.

### Images, audio and text

Images open full-page, audio gets the browser's `<audio>` controls, and text
files open in a scrollable frame. Text is detected **by content**: the first
bytes are checked for NUL bytes and control characters, so extensionless files
and ~200 known text/code extensions all work, while binaries fall back to
download.

### PDFs

PDFs are rendered by a bundled [PDF.js](https://mozilla.github.io/pdf.js/)
(`static/pdfjs/`), served from `/__static__/` - nothing is fetched from the
internet.

- All pages sit in one scrolling column (**fluid view**); the page box and
  `#page=N` in the URL follow the scroll.
- Only pages near the viewport are rendered, so long documents stay light.
- Toolbar: page back/next, page box, page count, zoom out/in, fit-width,
  **Native** (open in the browser's viewer) and download.
- Keyboard: arrows, space, PageUp/PageDown, `+`/`-`, `0` (fit), `Home`/`End`.
- Opens at 120% and never scrolls sideways, including double-width spread
  pages. If PDF.js cannot load, an "Open PDF" link is shown instead.
- On phones and tablets this replaces the native viewer, which only paints the
  first page of an embedded PDF.

### Videos

The player is fitted to **80% of the available width and 70% of the available
height**, centred, with the controls underneath, so it never gets cut off.

- Play/pause on the big button, the control bar button or by tapping the video;
  a play/pause icon flashes in the middle as feedback.
- A **double tap** (or click) on the left or right third of the video seeks
  **10 seconds** back or forward, with a `« 10s` / `10s »` ripple; a double tap
  in the middle toggles fullscreen.
- Play/pause, a seek bar with buffered and played ranges, current and total
  time, volume and mute, playback speed, subtitles toggle, picture-in-picture
  and fullscreen.
- The controls hide themselves during playback and return on mouse movement.
- Keyboard: space or `k`, arrows (wasd-style `j`/`l` for +/-30s), `Up`/`Down`
  for volume, `m`, `f`, `c`, and `0`-`9` to jump to a percentage.
- Autoplay follows each browser's policy; the first click starts playback.

**Subtitles** - the server looks for a subtitle file next to the video:
`Movie.mkv` picks up `Movie.srt`, then `Movie.en.vtt`, `.ass`, and so on
(case-insensitive). If there is none beside it, a sibling `subs\`, `sub\` or
`subtitles\` folder is searched for the same basename, and a folder holding a
single subtitle file is used as-is. The `CC` button toggles them; SRT and VTT
are parsed in the browser and drawn over the video.

**Containers the browser cannot play** - each video is probed with `ffprobe`.
Unless the container and codecs are universally supported (`mp4`/`m4v`/`webm`
with H.264/VP8/VP9/AV1 and AAC/MP3/Opus/Vorbis/FLAC), the server streams a
converted copy instead, which is what makes HEVC/mkv/avi/wmv/flv work on iPad
and Android:

- `ffmpeg` is invoked as
  `ffmpeg -i <file> -c:v libx264 -profile:v high -pix_fmt yuv420p -c:a aac
  -movflags frag_keyframe+empty_moov+default_base_moof -f mp4 pipe:1`, and the
  result is streamed chunked (`Accept-Ranges: none`), so playback starts before
  the whole file is converted.
- Seeking in the player restarts the conversion from that point.
- If the converted stream fails, the player falls back to the original file,
  and a **Convert with ffmpeg** button is still offered for anything that fails
  unexpectedly.
- Requires `ffmpeg` on the server's `PATH`; a JSON error (logged in
  `scripts/logs/serve-debug.log`) is returned when it is missing or cannot convert.

### Share (uploads)

The **Share** button opens a dialog with **Choose files** and **Choose folder**
(the folder picker keeps the internal structure). Files are uploaded to
`<shared root>\SHARED\` - always the root of the folder being served, never the
folder you happen to be browsing - with per-file progress and a link to the
result when it finishes.

The body is streamed straight to disk; paths are sanitised (no `..`, no
absolute paths, no drive letters), so nothing can escape `SHARED\`.

### Logs and About

- **Logs** lists every file under `scripts\logs\` with size and modification date,
  shows the selected one with a five-second auto-refresh that follows the
  bottom of the file, and offers a raw view and a download.
- **About** shows the version, the served folder, the address, the Python
  version and the licence.

### Log files

Both `serve.py` and `tray.pyw` log to `scripts\logs\`:

| File | Contents |
| --- | --- |
| `scripts\logs\serve-debug.log` | every request (client IP and User-Agent), transcode results and ffmpeg errors |
| `scripts\logs\tray-debug.log` | tray-side failures, since `pythonw` shows no console |

Both roll at midnight, keep three days, and are git-ignored.

```
2026-10-12 09:39:07,012 INFO    192.168.29.186 "GET /MANGA/One%20Piece/OP_Chapter 1195.pdf HTTP/1.1" 200 - ua=Mozilla/5.0 (iPad; CPU OS 26_6_2 ...)
```

## Configuration files

Both are created on first use and git-ignored.

| File | Used by | Contents |
| --- | --- | --- |
| `assets\tray-config.json` | `tray.pyw` | folder, host, port, autostart, open-on-start |
| `assets\view-config.json` | `serve.py` | remembered listing sort |

`serve.py` can be started twice - a second instance refuses to start when the
port is busy instead of silently stealing it (`--force` to override).

## Notes

- Directory traversal is blocked: nothing outside the shared folder is
  reachable.
- HTTP range requests are supported, so video seeking and PDF scrolling work.
- HTML pages are served with `Cache-Control: no-store`, so edits show up on the
  next reload.
- PDF.js, the video player and the share dialog are served from
  `/__static__/` (static assets, with their own cache headers).

