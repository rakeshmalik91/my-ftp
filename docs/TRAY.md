# The system tray app

[`tray.pyw`](../tray.pyw) runs the server from the system tray (the menu bar
on macOS). It is a Qt app, so it needs one Qt binding:

```
pip install -r requirements.txt      # PySide6, or PyQt6/PyQt5/PySide2
pythonw tray.pyw [FOLDER] ...        # Windows
python3 tray.pyw [FOLDER] ...        # Linux / macOS
```

or double-click [`tray.bat`](../tray.bat) (Windows), run `./tray.sh`
(Linux), or double-click `tray.command` (macOS) — each checks for Python and
a Qt binding first. Because it runs detached there is no console window;
failures go to `logs/tray-debug.log` next to `tray.pyw` (see
[USAGE.md](USAGE.md#log-files)). On Linux the tray icon needs a
status-notifier host (GNOME needs the AppIndicator extension); with no
desktop tray at all the app exits with a message, as on a headless Windows
machine.

Settings live in `tray-config.json` in the per-user config directory
(`~/.my-ftp` on Windows, `$XDG_CONFIG_HOME/my-ftp` on Linux,
`~/Library/Application Support/myFTP` on macOS; an older `~/.my-ftp` copy
is still read) and are re-read on every start: served folders, host, port,
autostart and open-on-start. Command-line arguments override them. A single
old-style `folder` entry is picked up as one folder named after it, and an
empty list falls back to `D:\Downloads` on Windows, `~/Downloads` elsewhere.

## Served folders

Each row of the folder list is one served folder: a **unique name** plus its
path. The name becomes the first level of the URL, so `Home / Photos / ...` in
the browser maps `/Photos/...` to the folder you picked. The files never move,
and the list is saved as `shares` in `tray-config.json`:

```json
{
  "shares": [
    { "name": "Photos", "path": "D:\\Pictures" },
    { "name": "Docs", "path": "D:\\Documents" }
  ],
  "host": "0.0.0.0",
  "port": 8999
}
```

## Menu

Right-click the tray icon:

| Menu item | What it does |
| --- | --- |
| \U0001F310 Open in browser | opens the folder list in the default browser |
| \U0001F517 Public Tunnel... | starts/stops a public tunnel (Cloudflare or Serveo) and shows its temporary URL, with Copy and Open in browser buttons |
| \u25B6 Start server | starts `serve.py` |
| \u23F9 Stop server | stops it; the tray icon stays |
| \u2699 Preferences... | opens the preferences window (below) |
| \U0001F4DC Open debug log | opens `scripts\logs\serve-debug.log` |
| \u2139 About | version, copyright, co-author and licence |
| \U0001F504 Restart myFTP | stops this instance and starts a fresh one - use it after changing the code |
| \u2716 Exit | stops the server and closes the tray app, with no confirmation |

Left-clicking or double-clicking the icon opens the browser. While the server
runs, the tooltip shows the state, the served folder names and the port
(`myFTP running - Photos, Docs (port 8999)`), and it is re-checked every second
so an externally stopped server is noticed.

Rows have emoji as real 16x16 icons, which keeps them aligned, with a blue
hover state and a darker pressed state; disabled rows stay dimmed.

## Preferences window

**Preferences...** opens a window with:

| Field | Notes |
| --- | --- |
| Served folders | a row per folder: name + path + a green/red available/unavailable flag + **Browse...**, with **Add folder** and **Remove** |
| Port | 1-65535 |
| Uploads folder | where the web app's Share uploads land; blank defaults to `<first served folder>\UPLOADS` |
| Start at login ("Start with Windows" on Windows) | adds/removes the platform login item (below) |
| Hide server logs on the public tunnel URL | on by default: the web app shows no Logs button and refuses `?logs` when a page is opened through the tunnel URL (the logs name local paths and every request) |
| Window size/position | remembered in `tray-config.json` and restored next time; resizing the window only grows/shrinks the folder list - every other control keeps its fixed height and spacing |

Saving restarts the server when a folder, the port, the uploads folder or
the hide-logs choice changed. If a public tunnel is live at that moment it
is restarted with the server - on a **new** public URL - so saving first
shows a warning ("the public URL will change") and backing out of it saves
nothing. Every row needs a
unique, slash-free name and a path; a path that is missing right now - a drive
that is not connected - is **kept and marked `unavailable`** (red) rather than
rejected, and the tray notes how many folders are unavailable after saving.

The **Uploads folder** is not a served folder: it is served silently under
`/__uploads__/` (shown as an "Uploads" tile on the home page) and never appears
in the served-folder list here or in the web app's About.

## Public tunnel

**Public Tunnel...** exposes the server on a temporary HTTPS URL anyone with
the link can open. The dialog shows the provider, progress, the URL once it
is live (new URL on every start/restart), and **Copy**, **Open in browser**
and **Stop** buttons. While a tunnel is on, the web app's **Share** buttons
copy the public URL instead of the LAN address.

- **Cloudflare Quick Tunnel** - downloads the official cloudflared binary
  for your OS/architecture on first use into the `bin` folder of the
  per-user config directory (an existing `cloudflared` on PATH, or one in
  `lib/cloudflared/` beside the app, is used instead); uploads through it
  are limited to 100 MB.
- **Serveo via SSH** - uses the `ssh` already on PATH, nothing to download
  (that is what Serveo's own "no downloads" pitch means - **file downloads
  through it work like any tunnel**). It has no 100 MB limit, but the free
  anonymous tunnel expires after 10 minutes, is bandwidth-capped and shows
  a one-time browser warning page; a free Serveo account with your SSH key
  removes the timer.

A tunnel left on is remembered: restarting the tray (Preferences save or
**Restart myFTP**) brings it back with the server - under a new URL, which
a tray notification announces. Only the dialog's **Stop** button switches
it off for good. The live URL is published to `tunnel-url.json` in the
per-user config directory (`~/.my-ftp` on Windows, `$XDG_CONFIG_HOME/my-ftp`
on Linux, `~/Library/Application Support/myFTP` on macOS) for `serve.py`
to read - both sides resolve the same path from the same helpers.

`Start at login` creates the platform's login item pointing at the tray with
the current `--share "Name=Path" ... --host ... --port ...` arguments;
unchecking it removes the item:

- Windows: `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\my-ftp-tray.lnk`
  → `pythonw.exe tray.pyw ...`
- Linux: `$XDG_CONFIG_HOME/autostart/my-ftp-tray.desktop`
  (default `~/.config/autostart/`)
- macOS: `~/Library/LaunchAgents/com.myftp.tray.plist` (launchd, `RunAtLoad`)

## Behaviour worth knowing

- **No browser window opens on launch** - the server starts silently, and the
  browser only opens when you ask for it (menu item or left-click).
- **Restart myFTP** launches a new `tray.pyw` process with the current settings
  and exits the old one, so the icon never disappears. Use it after editing the
  scripts.
- **Exit** stops the server immediately - no confirmation dialog.
- If the port is already in use, **Start server** says so instead of failing
  silently; `run.bat` behaves the same way, and a second `serve.py` refuses to
  start when something already listens on the port.
- `ffmpeg` and `ffprobe` (used to decide whether a video needs converting) run
  without a console window, so no terminal flashes over the GUI.


