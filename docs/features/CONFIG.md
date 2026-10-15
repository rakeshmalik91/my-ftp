# Configuration & Settings

Configuration files for tray app and web UI, plus command-line options.

## Configuration Files

Config files reside in `<user-home>/.my-ftp/` (e.g. `C:\Users\<user>\.my-ftp\` on Windows, `~/.my-ftp/` on Linux/macOS) so user configuration is decoupled from the project repository and persists across updates. Legacy files inside `assets/` are automatically checked as a fallback.

### `<user-home>/.my-ftp/tray-config.json` (Tray App)

Used by `tray.pyw`. Re-read on every start. (Fallback: `assets/tray-config.json`).

```json
{
  "shares": [
    { "name": "Photos", "path": "D:\\Pictures" },
    { "name": "Docs", "path": "D:\\Documents" }
  ],
  "host": "0.0.0.0",
  "port": 8999,
  "autostart": false,
  "openOnStart": false,
  "uploadsFolder": ""
}
```

| Field | Type | Description |
|-------|------|-------------|
| `shares` | array | Served folders: `name` (unique, no slashes) + `path` |
| `host` | string | Bind address (`0.0.0.0` = all interfaces) |
| `port` | integer | Port (1-65535) |
| `autostart` | boolean | Create Windows Startup shortcut |
| `openOnStart` | boolean | Open browser on tray start |
| `uploadsFolder` | string | Uploads destination (blank = `<first share>\UPLOADS`) |

**Legacy support:** Single `folder` entry picked up as one share named after it. Empty `shares` falls back to `D:\Downloads`. Legacy configs in `assets/tray-config.json` are automatically loaded if the user-home config is absent.

**Command-line override:** All settings can be overridden via CLI args.

### `<user-home>/.my-ftp/view-config.json` (Web UI)

Used by `serve.py` for default sort order. (Fallback: `assets/view-config.json`).

```json
{
  "sort": "date",
  "order": "desc"
}
```

| Field | Type | Values |
|-------|------|--------|
| `sort` | string | `name`, `size`, `date` |
| `order` | string | `asc`, `desc` |

**Browser override:** Per-browser `localStorage` takes precedence. URL params (`?sort=size&order=asc`) override both.

## Tray Preferences Window

Accessible via **Preferences...** in tray menu.

| Field | Notes |
|-------|-------|
| Served folders | Row per folder: name + path + available flag + Browse... |
| Add folder | Adds new row |
| Remove | Removes selected row |
| Port | 1-65535 |
| Uploads folder | Blank = `<first share>\UPLOADS` |
| Start with Windows | Creates/removes Startup shortcut |

**Save behavior:** Restarts server if folder, port, or uploads folder changed.

**Validation:**
- Each row: unique name, no slashes, path required
- Unavailable paths (unmounted drives) **kept and marked red** (not rejected)
- Tray notes count of unavailable folders after save

**Startup shortcut:**
- `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\my-ftp-tray.lnk`
- Points to `pythonw.exe tray.pyw --share "Name=Path" ...`
- Unchecking removes shortcut

## Command Line Options

### `scripts/serve.py`

```bash
python scripts/serve.py [FOLDER] [--host 0.0.0.0] [--port 8999]
                 [--force] [--log FILE]
                 [--share NAME=PATH]...
                 [--shares FILE.json]
                 [--uploads PATH]
```

| Option | Description |
|--------|-------------|
| `FOLDER` | Single folder to share (default: cwd) |
| `--host` | Bind address (default: `0.0.0.0`) |
| `--port` | Port (default: `8999`) |
| `--force` | Start even if port in use |
| `--log` | Log file (default: `scripts/logs/serve-debug.log`), or `none` |
| `--share` | Add served folder (repeatable) |
| `--shares` | JSON file with `{"Name": "Path"}` |
| `--uploads` | Uploads folder path |

### `tray.pyw`

```bash
pythonw tray.pyw [FOLDER] [--share NAME=PATH]... [--port 8999] [--host 0.0.0.0]
```

Same options as `serve.py` (tray passes them to server).

### Windows Batch Scripts

| Script | Action |
|--------|--------|
| `run.bat` | Serves `D:\Downloads` on port 8999 in console |
| `stop.bat [PORT]` | Stops all servers + tray on port, reports if free |
| `tray.bat` | Checks Python/PySide6, starts `tray.pyw` |
| `scripts/icon.py` | Regenerates `my-ftp.ico` and `docs/icon.png` |

## Environment Variables

None required. All config via files/CLI.

## Priority Order (Highest Wins)

1. Command-line arguments
2. `tray-config.json` / `view-config.json`
3. Built-in defaults

## Migration

- Old single-folder `tray-config.json` auto-migrated
- `view-config.json` created on first sort change
- No breaking changes between versions

## File Locations

| File | Location | Git Ignored |
|------|----------|-------------|
| `tray-config.json` | `<user-home>/.my-ftp/` (fallback: `assets/`) | External to repo / Yes |
| `view-config.json` | `<user-home>/.my-ftp/` (fallback: `assets/`) | External to repo / Yes |
| Logs | `logs/` / `scripts/logs/` | Yes |
| Temp images | `%TEMP%\myftp-images` | N/A (OS temp) |

## Resetting Config

Delete config files → recreated with defaults on next start.