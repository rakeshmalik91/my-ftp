# The system tray app

[`tray.pyw`](../tray.pyw) runs the server from the Windows notification area.
It is a Qt app, so it needs one Qt binding:

```
pip install -r requirements.txt      # PySide6, or PyQt6/PyQt5/PySide2
pythonw tray.pyw [FOLDER] [--port 8999] [--host 0.0.0.0] [--icon FILE.ico]
```

or double-click [`tray.bat`](../tray.bat), which checks for Python and PySide6
first. Because it runs under `pythonw` there is no console window; failures go
to `scripts\logs\tray-debug.log` (see [USAGE.md](USAGE.md#log-files)).

Settings live in `assets\tray-config.json` and are re-read on every
start: folder, host, port, autostart and open-on-start. Command-line arguments
override them, and a missing or invalid folder falls back to `D:\Downloads`.

## Menu

Right-click the tray icon:

| Menu item | What it does |
| --- | --- |
| \U0001F310 Open in browser | opens the served folder in the default browser |
| \u25B6 Start server | starts `serve.py` |
| \u23F9 Stop server | stops it; the tray icon stays |
| \u2699 Preferences... | opens the preferences window (below) |
| \U0001F4DC Open debug log | opens `scripts\logs\serve-debug.log` |
| \u2139 About | version, copyright, co-author and licence |
| \U0001F504 Restart myFTP | stops this instance and starts a fresh one - use it after changing the code |
| \u2716 Exit | stops the server and closes the tray app, with no confirmation |

Left-clicking or double-clicking the icon opens the browser. While the server
runs, the tooltip shows the state, folder and port
(`myFTP running - D:\Downloads:8999`), and it is re-checked every second so an
externally stopped server is noticed.

Rows have emoji as real 16x16 icons, which keeps them aligned, with a blue
hover state and a darker pressed state; disabled rows stay dimmed.

## Preferences window

**Preferences...** opens a window with:

| Field | Notes |
| --- | --- |
| Served folder | text field plus **Browse...** (Qt folder picker) |
| Port | 1-65535 |
| Start with Windows | adds/removes a shortcut in the Startup folder |

Saving restarts the server when the folder or port changed. The folder must
exist, otherwise a message is shown and nothing is saved.

`Start with Windows` creates
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\my-ftp-tray.lnk`
pointing at `pythonw.exe tray.pyw <folder>`; unchecking it removes the shortcut.
The same setting is reported in the menu for convenience.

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


