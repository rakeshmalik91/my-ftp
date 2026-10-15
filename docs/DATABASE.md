# Data Storage

myFTP has no database engine. All persistence is file-based: JSON config, a filesystem thumbnail cache, and browser `localStorage`.

## Storage Overview

```mermaid
graph TB
    subgraph Server["Server-Side (Filesystem)"]
        TrayConfig[assets/tray-config.json\nServed folders, host, port]
        ViewConfig[assets/view-config.json\nDefault sort]
        TempCache[%TEMP%\myftp-images/\nThumbnail cache]
        Logs[scripts/logs/\nserve-debug.log, tray-debug.log]
        Uploads[Uploads folder\nD:\...\UPLOADS]
    end

    subgraph Browser["Client-Side (localStorage)"]
        SortMem[Sort preference]
        GroupMem[Collapsed groups]
        InferenceMem[Folder inference cache]
        PlaylistMem[Music playlist & state]
        ShuffleSeed[Shuffle seed & position]
    end

    subgraph Memory["Server-Side (In-Memory)"]
        StateMod[scripts/myftp/state.py\nRuntime state]
        Servers[Served folder map]
        Logger[Logger instances]
    end

    TrayConfig --> StateMod
    ViewConfig --> Browser
```

## JSON Config Files

### `assets/tray-config.json`

Written by the tray app's Preferences window, read by both `tray.pyw` and `serve.py`.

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
| `shares` | array | `[{name, path}]` - unique names, no slashes |
| `host` | string | Bind address |
| `port` | integer | 1-65535 |
| `autostart` | boolean | Windows Startup shortcut |
| `openOnStart` | boolean | Open browser on start |
| `uploadsFolder` | string | Upload destination (blank = `<first share>\UPLOADS`) |

**Legacy:** single `folder` string field → migrated to one share. Empty `shares` → defaults to `D:\Downloads`.

### `assets/view-config.json`

Default listing sort. Browser `localStorage` overrides per device.

```json
{ "sort": "date", "order": "desc" }
```

### Sharing Config via CLI

```bash
python scripts/serve.py --shares shares.json   # {"Photos": "D:\\Pictures"}
python scripts/serve.py --share Photos="D:\Pictures"
```

## Filesystem Stores

### Thumbnail Cache (`%TEMP%\myftp-images\`)

| Property | Value |
|----------|-------|
| Key | SHA256(file path + mtime + size) |
| Value | JPEG bytes |
| Invalidation | Auto on mtime/size change |
| TTL | None (manual cleanup) |
| Shared | All users/sessions |

```
myftp-images/
├── 3f2a9c....jpg   # image thumbnail
├── 8d1b04....jpg   # video first frame
└── c7e6f3....jpg   # decoded HEIC/TIFF
```

### Uploads Folder

Set in tray Preferences. Streamed to disk, paths sanitized (no `..`, no drive letters, no absolute paths). Served under `/__uploads__/`.

### Logs (`scripts/logs/`)

| File | Contents |
|------|----------|
| `serve-debug.log` | Every request, transcode results, ffmpeg errors |
| `tray-debug.log` | Tray failures (`pythonw` has no console) |

Both roll at midnight, keep 3 days, git-ignored.

## Browser `localStorage`

Per-device, per-browser. No server sync.

| Key | Content | Expiry |
|-----|---------|--------|
| Sort preference | `{path: {sort, order}}` | Permanent |
| Collapsed date groups | `[{path: [group ids]}]` | Permanent |
| `infer:<folder>` | `{is_image, is_music, ts}` | 1 hour |
| `music-playlist` | `{tracks, seed, index}` | Permanent |
| `music-state` | `{playing, volume, loop, minimized}` | Permanent |
| `music-folder` | Folder URL for context | Permanent |

## In-Memory Runtime State

`scripts/myftp/state.py` holds:

- Served folder map (`name -> Path`) resolved from config/CLI at startup
- Logger instances and log paths
- Uploads folder path
- Cached probe results (per-request lifetime only)

Nothing is written to a database; state is rebuilt from config on each start.

## Migrations & Backup

| Item | Backup Need | Notes |
|------|-------------|-------|
| `tray-config.json` | Yes | Only place served folders live |
| `view-config.json` | No | Regenerated from browser/defaults |
| Thumbnail cache | No | Regenerated on demand |
| `localStorage` | No | Per-device preference |
| Logs | No | Rotating, diagnostic only |

```bash
# Backup config
copy assets\tray-config.json assets\tray-config.json.bak

# Clear thumbnail cache
del %TEMP%\myftp-images\*.jpg

# Reset browser prefs
# In DevTools console:
localStorage.clear();
```

## Concurrency

- Config writes are atomic-ish (full file rewrite by tray Preferences only)
- Multiple browsers may hold divergent `localStorage` sort/playlist state
- Thumbnail cache is shared: concurrent writes to distinct keys, same key written once (idempotent)
- No locking needed - JSON config is single-writer (tray)