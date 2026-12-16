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
| `--public-base URL` | base URL the **Share** buttons copy (default: the active public tunnel URL, else the LAN address) |
| `--show-logs-on-public` | show the server logs even when a page is opened through the public tunnel URL (logs are hidden there by default) |

Launchers (Windows `.bat`, Linux/macOS `.sh`; macOS Finder can also
double-click the `.command` files):

| Script | What it does |
| --- | --- |
| `run.bat` / `run.sh` | serves `D:\Downloads` / `~/Downloads` on port 8999 in a console window (`MYFTP_SHARE` overrides the folder on POSIX) |
| `stop.bat [PORT]` / `stop.sh [PORT]` | stops every running server **and** tray app, reports whether the port is free |
| `tray.bat` / `tray.sh` | checks for Python and PySide6, then starts `tray.pyw` |
| `scripts/icon.py` | `python scripts/utils/icon.py` regenerates `my-ftp.ico`, `my-ftp.icns` and `icon.png` |

Only `scripts/serve.py` (and the `scripts/myftp/` package it runs from),
`scripts/utils/icon.py`, `run.bat`/`run.sh` and `stop.bat`/`stop.sh` are
needed for a plain HTTP share - they use nothing outside the standard
library. On Linux/macOS, `ffmpeg`/`ffprobe` and `exiftool` come from your
package manager (`apt install ffmpeg libimage-exiftool-perl`, or
`brew install ffmpeg exiftool`); see [CROSS_PLATFORM.md](CROSS_PLATFORM.md)
for per-platform paths and the tray caveats.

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

### Served folders

Any number of folders can be served at once. Each one gets a **unique name**
and shows up as its own top level in the browser:

```
Home / Photos / 2026-03-14 Baratang / DSC02670.ARW
```

`Home` is the folder list itself - one big card per served folder, named after
the name you gave it, showing its path and with its own icon (a desktop
computer) so it reads as a served folder rather than an ordinary subfolder.
The same mark shows next to its name in the breadcrumbs. The cards are not
grouped by date, and an unavailable folder is dimmed with `not available`
instead of its path. Configure the list in the tray app's **Preferences** window
(a row per folder: name + path, with Add/Remove) or on the command line:

```
python scripts\serve.py --share Photos="D:\Pictures" --share Docs="D:\Docs"
python scripts\serve.py --shares shares.json          # {"Photos": "D:\\Pictures"}
python scripts\serve.py "D:\Downloads"                 # one folder, named Downloads
```

Names only matter as URLs: the files stay exactly where they are. Uploads land
in the `SHARED` folder of the folder you are viewing, and an old single-folder
`tray-config.json` is picked up as one folder named after it.

A folder whose drive is not connected right now is **kept and shown as
unavailable**: it stays in the list greyed out with a `not available` note, and
opening it shows a short message instead of an error. Nothing has to be
reconfigured - it comes back on its own when the drive is mounted again.

### Header

Every page has one header row. On a folder or file page it holds a **back**
button (icon only), then the **breadcrumbs** (the myFTP logo + `Home`, then each
parent folder separated by `/`, ending with the current folder or file) and, at
the right, a compact sort control, the folder download and the dialog buttons:

| Button | What it does |
| --- | --- |
| Breadcrumbs | `Home / Photos / 2026 / IMG_1234.ARW` - click any part to jump there |
| **←** | back to the folder this page came from, with its sort and its search |
| Sort | `Name / Size / Date` picker plus an arrow to reverse the order |
| Search | filters the listing as you type; it lives in the URL, so every way out of a folder - the **←** button, `Esc` from the image viewer, `Backspace` anywhere, the browser's own Back - lands back on the listing still filtered |
| **Play Slideshow** | image folders only: plays every image in the folder as a slideshow, starting on the one the listing puts first (see below) |
| Download | downloads the whole folder as a `.zip` (not on the Home page, which is not a folder). A card in the corner counts the files as the server adds them - see below |
| About | opens a popup with version, served folder, address, Python and licence |
| Logs | opens a popup with the rolling log files (see below) |
| Share | copies a link other devices can open: the LAN address normally, or the public tunnel URL while a tunnel is on (the tray publishes the live tunnel URL in `<user-home>\.my-ftp\tunnel-url.json`, or pass `--public-base`) |

File pages use the same breadcrumbs, with the file itself as the last crumb
(prefixed by its type icon), plus Open (PDFs) and Download at the right. A
camera raw, HEIC or TIFF image also gets **Save as JPG**, which downloads the
same JPEG the viewer shows (the preview embedded in the raw file, at full
size) - the quality a raw file can give without a raw engine.

The header is **always visible**: on folder, About and Logs pages it stays fixed
while the content scrolls underneath it, and on media pages (video, PDF) the
page itself never scrolls - only the player or the PDF pages do. `100dvh` is
used so the iOS toolbar cannot change the layout height.

### Listing

Files are grouped by the date they belong to - **Today**, **Yesterday**,
**Last 7 Days**, **Last 1 Month**, **Last 3 Months**, **Last 1 Year**,
**Last 2 Years**, **Last 5 Years**, **Older** - newest group first, each
one collapsible (click the header; the state is not remembered between visits).
Inside a group folders are listed first, then files, ordered by the sort control
in the header (the choice is remembered in `<user-home>\.my-ftp\view-config.json`).

An image is grouped by the day it was **taken** rather than by the day the file
system last touched it: a photo copied off a card, synced from a phone or
renamed by hand keeps the date the camera wrote into it (EXIF's
`DateTimeOriginal`), while its modification time moves to the day of the copy.
The date is read from the file's own header - a JPEG's EXIF segment, the IFDs of
a TIFF or a camera raw file (ARW, DNG, CR2, NEF...), a PNG's `eXIf` chunk - so
nothing is decoded and no external tool runs, and it is cached per file version
so a folder costs one header read per photo the first time and nothing after
that. A camera raw file whose block the built-in reader cannot reach falls back
to ExifTool, the same reader the details panel prefers. A file with no date
taken - a screenshot, a scan, an image pasted together, anything that is not an
image - keeps its modification time, and the details panel still reports both.

Each entry is a small row of icon + name + size (dimmed), laid out in a
multi-column grid, with the full name, size and modification date as a
hover/focus tooltip. Double click or double tap to open; folders show their
size as empty and always keep the trailing `/`.

Dot files and Windows clutter (`desktop.ini`, `Thumbs.db`,
`$RECYCLE.BIN`, `System Volume Information`, ...) are not listed, though they
remain reachable by direct URL.

**Image folders** - when more than 70% of the bytes below a folder are images,
or more than 60% of the files are, the listing turns into a contact sheet: a
grid of square thumbnails instead of rows, each showing the picture at a small
size (camera raw files show the preview embedded in them). The name is
overlaid at the bottom of each card, folders stay ordinary rows, and the
thumbnails load as you scroll. The count bar is the lower of the two because a
phone backup holds its pictures next to a good third as many videos - those
pictures are still mostly images. The verdict is computed once per folder per
hour and cached in the browser, the same way the music folder check is. The
thumbnails are produced on demand (a raw file's embedded preview, a video's
first frame) and arrive a few at a time, so a folder of hundreds of them keeps
filling in while the rest of the app stays responsive - and leaving the page
drops them rather than letting them hold up the navigation behind them.

**About** and **Logs** open as popups over the current page, so the folder you
were browsing stays put (both also work as full pages at `?about` and `?logs`).
The Logs popup lists every file under `scripts\logs\`, follows the bottom of the
file as it grows, and offers Raw and Download views.

### Listing

- Files are grouped by the date they belong to - the day an image was taken,
  the day anything else was last modified (Today / Yesterday / Last 7 Days /
  Last 1 Month / Last 3 Months / Last 1 Year / Last 2 Years / Last 5 Years /
  Older), each group collapsible, with folders listed above files inside a
  group.
- The header's sort control picks Name, Size or Date and reverses the order; the
  choice is kept in the browser's `localStorage` (per device, per browser) and
  re-applied on the next visit, with the server-side `<user-home>\.my-ftp\view-config.json`
  used as the default for a fresh browser. `?sort=size&order=desc` in the URL
  still works. Date sorts an image by the day it was taken, everything else by
  its modification time.
- Which date groups are collapsed is remembered in `localStorage` too.
- Dot files (`.env`, `.git/`, ...) and Windows clutter (`desktop.ini`,
  `Thumbs.db`, ...) are not listed. They stay reachable by direct URL.
- Each folder has a **Download** button in the header that streams the whole
  folder as a `.zip` (skipping hidden files).
- A zip is streamed, so it has no size until it is finished: while the server
  builds it, a card counts the files it has added against the total the
  confirmation step already showed, with the bytes written beside them, and
  closes itself when the archive is done. Drag it by its title bar to get it out
  of the way (desktop only - a phone's card is a fixed sheet at the bottom).
  The screen is also asked to stay awake for as long as the download is being
  watched, so a phone set down to wait does not dim and lock; with no item
  count to measure against - a single file, which the browser's own download bar
  already measures - the card does not open at all.
- The app icon is also the site favicon.

### Details pane

Entries and folders open on a **double click or double tap**, whether the
details pane is open or not: one click/tap selects (handy with the pane open,
harmless without it), and a modifier click (ctrl/cmd/shift) still opens in a
new tab. While the pane is open you can also move the selection with the arrow
keys and press Enter, or use the pane's **Open** button.

The **Details** button in the header (clipboard icon) opens a pane next to the
listing that shows the selected file's name, type, size, created/modified
dates, path and a preview. Under it sit the **Open** and **Download** buttons,
plus **Save as JPG** for camera raw, HEIC and TIFF files only - the button is
not there at all for anything else (including folders and images the browser
already shows). Download hands a file its raw bytes and a folder its `.zip`
(the same archive the header's zip button builds), with the same confirmation
and the same progress card.
The preview draws images, video with controls, audio, and the **first page of a
PDF** (rendered with the bundled PDF.js, with the page count listed alongside
the metadata). One small `?meta=1` JSON request per file adds the media
details:

| File type | Rows shown |
| --- | --- |
| Video / audio | runtime, dimensions (video), video and audio codec, frame rate, channels, sample rate, bitrate, container |
| Image | pixel dimensions, megapixels, and the EXIF block when present: camera, lens, exposure, aperture, ISO, focal length, time taken |
| PDF | page count |

Everything comes from `ffprobe` (video/audio) and from the file headers
(images, EXIF, PDF); answers are cached in the browser for the rest of the
visit. Missing values simply leave their row out.

Camera raw files (ARW, DNG, CR2, NEF, ...) report the sensor size and the EXIF
camera settings read from their TIFF IFDs, and their preview comes from the
small JPEG every raw file embeds.

### Selecting several items

A folder listing can pick more than one file at a time. With a mouse and
keyboard, **Ctrl/⌘-click** toggles an item in and out and **Shift-click**
selects everything between it and the last pick; on a touch device there is no
modifier key, so a **tap that is held** (about half a second) enters that item
instead. A held item flashes and the phone vibrates once where it can, the
browser's own long-press menu stands down while the selection is being built,
and the listing switches to selection mode: a plain tap then **selects another
item** - in or out - rather than starting a fresh pick. A finger that slides
across the listing scrolls it as usual and selects nothing, and a short tap is
always left alone, so opening a file still works exactly as before.

The bar at the bottom counts what is picked and offers **Download** - a `.zip`
of only those items, with the same size confirmation as every other download -
and the same progress card while the server builds it - and **Clear**. Touch
also gets **Done**, which clears the selection and brings
ordinary taps back; a tap on the folder's blank space does the same, and
`Esc` clears with the keyboard. The selection is per folder: navigating away
drops it along with the listing.

### Images

Images open in a full-bleed viewer that steps through the folder's images: the
arrows on the sides, the `Left`/`Right` keys (desktop) and a horizontal swipe
(touch) all move to the next or previous image without reloading the page, with
a `3 / 57` counter in the corner. The order matches the listing's sort (Name,
Size or Date), folders are never mixed in, and the address bar and page title
follow the image you are on.
**A search stays in force.** Every walker through a folder follows what the
listing showed, not whatever is in it: the image viewer's arrows, the video
player's arrows, a slideshow and the music queue's previous/next all step
through the matches alone, and their counters count the matches.

**A search stays where it belongs.** Open a *file* out of a filtered listing
and the filter travels with it, however you got there - a click, the details
pane's Open, a Ctrl-click into a new tab, or the slideshow button - so the
viewer knows which files the listing was showing. Open a *folder* and the
search does not follow: the new folder opens as a fresh listing, because the
parent matched on names its files do not carry and would only show you an empty
folder. The `←` in the header, Escape and the browser's Back all land you back
on the listing you filtered, still filtered - and a playlist that is already
playing keeps playing, unfiltered, until you open a new one.

What the viewer can show:

| Format | How |
| --- | --- |
| JPEG, PNG, GIF (animated), WebP, AVIF, BMP, ICO, SVG | served as they are, so animation and transparency survive |
| ARW, DNG, CR2, NEF, ORF, PEF, RW2, SRW, 3FR, ... (camera raw) | the preview JPEG embedded in the TIFF IFDs, reduced to **25%** of the sensor size for the viewer and **5%** for the details pane |
| HEIC/HEIF, TIFF, PSD, JPEG 2000 | decoded on the server - Pillow when it is installed (with pillow-heif for HEIC), else ffmpeg - then served as JPEG |

**Zoom** - the mouse wheel (or a trackpad pinch) zooms around the pointer, a
two-finger pinch does the same on touch, and a double click/tap jumps to 250%
and back to fit. Drag (or one finger) pans while zoomed in, and a small bar in
the corner shows the level with -, + and **Fit** buttons; `+`/`-`/`0` do the
same on the keyboard. Zoom resets to fit when you move to the next image.

Every scaled copy is cached under `%TEMP%\myftp-images`, so each file is only
decoded once. The viewer page itself sends one small request per image, which
is what keeps a folder of 50 MB raw files light. Without Pillow or ffmpeg a
raw file shows the viewer's "cannot be displayed" note and the details pane
falls back to the type icon, but the sensor size and EXIF rows still appear.

Raw, HEIC and TIFF files can also be **saved as JPEG** - the header's
`Save as JPG` button (or the same button in the details pane) hands out the
full-size preview JPEG as `NAME.jpg`.

### Music folders

When more than 95% of the **bytes** below a folder (searched recursively) are
audio - or more than 95% of the **files** are, counted the same way - the
folder is treated as a music folder and its header gains two buttons next to
Download:

| Button | What it does |
| --- | --- |
| Play All | opens the playlist of every audio file in the folder, in path order |
| Shuffle and Play | the same playlist, in shuffled order |

The answer needs a walk of the whole subtree, so the listing never waits for
it: the browser asks `?infer=1` once and keeps the result in `localStorage`
with a one-hour expiry, which also means the buttons appear immediately on the
next visit and the walk is repeated at most once an hour per folder. A folder
of scans next to a few MP3s is not music by that measure; a folder of
lossless tracks with two cover images is.

Both open the playlist as a **popup on top of the folder listing**, dimmed by a
backdrop that also closes it - the listing stays where it is, so you keep
browsing while the music plays. The popup is centred on screen and can be
dragged around by its title bar. It has the folder name and a close button (or
`Esc`, which also pauses), the **album art** of the folder you opened, one
player with the current track name, its path and the position (`7 / 129`),
previous/next buttons, a **loop** button that cycles *off -> all -> one*, a
shuffle toggle that switches between shuffled and folder order without
restarting playback, and the queue below it with the playing track highlighted
- click any row to jump to it. The player stays put while the queue scrolls,
tracks advance by themselves when one ends (stopping at the last one unless
looping), and `Left`/`Right` plus `Space` work like the buttons. On a phone the
popup becomes a nearly full-screen sheet; a single song opened from the file
page plays in the very same popup - with no backdrop and no close button, since
it is not a modal window over anything.

**Cover art** - when the folder an album lives in has a picture in it, that
picture is used as the art: the player shows it next to the current track (it
follows the track, so a compilation shows each disc's own cover), and the
details pane shows it for a selected song or a selected folder. `Folder.jpg`,
`Cover.jpg`, `Front.png` and `AlbumArtSmall.jpg` style names are preferred,
otherwise the first picture in the folder is used; formats the browser cannot
paint (camera raw) are skipped so the art never waits on a decode.

**Visualizer** - on a desktop-width window the player adds a spectrum bar
display under the controls, drawn with the Web Audio analyser. It appears the
first time a track plays (the audio graph is only wired once the browser has
let sound start) and freezes when you pause. Phones do not get it: the canvas
is hidden below the 860px breakpoint, so no audio context is created there.

**The meter on iOS** - iOS spends a tap's audio permission on the one play it
honours, and refuses an audio graph from that same tap, so playback starts on
the first tap and the meter joins in on the next one. That cannot be automated:
there is no gesture to resume the graph from before then. The meter says
"Tap to start visualizer" on itself in the meantime, and the words give way to
the bars as they come up. The same words cover a meter that is wired but gets
nothing through it - a refresh can leave the silent twin unplayed - so a blank
meter always says so instead of sitting flat.

The queue is built once per folder (cached per folder version) and covers up to
2000 tracks; closing the popup pauses playback.

### Text files

`.txt`, `.srt`/`.vtt`/`.ass`, `.java`, `.py`, `.html`, `.json`, `Makefile`,
`.env` and any other text file open in an in-page editor with:

- Line numbers in a gutter, monospace font and a live line/character count.
- Word-wrap toggle, font size (A-/A+), **Copy** and **Download**.
- Search with **Ctrl+F** (or the Find box): match count, next/previous with the
  buttons or Enter/Shift+Enter, Esc to close; matches are selected in place.
- Read-only, keyboard friendly, and the page itself never scrolls - only the
  text area does.

Text is detected by content, not only by extension. Files larger than 5 MB are
not loaded into the editor; the status line says so and the Download button
still fetches the whole file.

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
- **Next / previous video**: big arrows on either side of the picture, like the
  image viewer's, plus the ⏮️ and ⏭️ buttons in the control bar (or the `p` and
  `n` keys) - both step through every other video in the same folder in name
  order, wrapping around at the ends, and both step through what a search left
  behind when the folder was filtered. With only one video in the folder the
  buttons stay hidden; in fullscreen the arrows stand aside, since the video
  already owns the screen.
- A **double tap** (or click) on the left or right third of the video seeks
  **10 seconds** back or forward, with a `« 10s` / `10s »` ripple; a double tap
  in the middle toggles fullscreen.
- Play/pause, a seek bar with buffered and played ranges, current and total
  time, volume and mute, playback speed, subtitles toggle, picture-in-picture
  and fullscreen.
- The controls hide themselves during playback and return on mouse movement.
- Keyboard: space or `k`, arrows (wasd-style `j`/`l` for +/-30s), `p`/`n` for
  the previous/next video in the folder, `Up`/`Down` for volume, `m`, `f`, `c`,
  and `0`-`9` to jump to a percentage.
- Autoplay follows each browser's policy; the first click starts playback.

**Subtitles** - the server looks for a subtitle file next to the video:
`Movie.mkv` picks up `Movie.srt`, then `Movie.en.vtt`, `.ass`, and so on
(case-insensitive). If there is none beside it, a sibling `subs\`, `sub\` or
`subtitles\` folder is searched for the same basename, and a folder holding a
single subtitle file is used as-is. The `CC` button toggles them.

Subtitles are the player's own, not the browser's: the file is fetched as text
and SRT and VTT are parsed in JavaScript, then drawn over the video as cues.
That keeps the look consistent on every device and works even where a browser
has no `track` support for the container; the trade-off is that chapters and
_VTT styling are not carried over.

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
(the folder picker keeps the internal structure). Files are uploaded to the
**Uploads** folder - a single destination for the whole app, set in the tray's
Preferences (it defaults to `<first served folder>\UPLOADS`) - with per-file
progress and a link to the result when it finishes.

The Uploads folder is served silently under `/__uploads__/`, so it is browsable
in the app (and shown as an "Uploads" tile in its own group on the home page),
but it is never listed among the served folders in the tray or About.

The body is streamed straight to disk; paths are sanitised (no `..`, no
absolute paths, no drive letters), so nothing can escape the Uploads folder.

### Logs and About

- **Logs** lists every file under `scripts\logs\` with size and modification date,
  shows the selected one with a five-second auto-refresh that follows the
  bottom of the file, and offers a raw view and a download. On the public
  tunnel URL the Logs button is not shown and `?logs` is refused (403): the
  logs name local paths and every request. Turn that off in the tray's
  Preferences (**Hide server logs on the public tunnel URL**) or with
  `--show-logs-on-public`.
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
| `<user-home>\.my-ftp\tray-config.json` | `tray.pyw` | served folders (`shares`: name + path pairs), host, port, autostart, open-on-start, public tunnel provider/on-off, hide-logs-on-public, the Preferences window's remembered size and position |
| `<user-home>\.my-ftp\view-config.json` | `serve.py` | remembered listing sort |
| `<user-home>\.my-ftp\tunnel-url.json` | `tray.pyw` writes, `serve.py` reads | the live public tunnel URL (or inactive), so Share copies it; rewritten on every tunnel change and cleared when the tunnel stops |

`serve.py` can be started twice - a second instance refuses to start when the
port is busy instead of silently stealing it (`--force` to override).

## Notes

- Directory traversal is blocked: nothing outside every served folder is
  reachable, and each served folder only ever sees its own files.
- HTTP range requests are supported, so video seeking and PDF scrolling work.
- HTML pages are served with `Cache-Control: no-store`, so edits show up on the
  next reload.
- Navigation never reloads the page: the audio player keeps playing, the address
  bar stays truthful, and Back/Forward work. Some folders take a moment to
  answer - a long listing to size and group, the first look at a tree of images
  to classify - so a folder that does not answer straight away shows a loading
  overlay naming the folder it is waiting for. It comes up only when the wait is
  real, goes the moment the page arrives, and leaves the music player playing
  underneath. A hop that cannot be swapped falls back to a normal full load,
  with the overlay covering it until the browser has the new page.
- PDF.js, the video player and the share dialog are served from
  `/__static__/` (static assets, with their own cache headers).

