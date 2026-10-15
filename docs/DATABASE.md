# Data Storage

myFTP has no database engine. All persistence is file-based: JSON config, a filesystem thumbnail cache, and browser `localStorage`.

## Storage Overview

```mermaid
graph TB
    subgraph Server["Server-Side (Filesystem)"]
        TrayConfig[~/.my-ftp/tray-config.json\nServed folders, host, port]
        ViewConfig[~/.my-ftp/view-config.json\nDefault sort]
        TempCache[%TEMP%\myftp-images/\nThumbnail cache 4GB LRU]
        TempConvert[%TEMP%\myftp-converted/\nTranscode cache 8GB LRU]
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
        StateMod[scripts/myftp/state.py\nRuntime state & SHARES]
        ImageCache[images.py / exif.py\nIMAGE_CACHE, TAKEN_CACHE]
        Jobs[transcode.py / handler.py\nCONVERT_JOBS, ZIP_JOBS]
        Semaphores[IMAGE_SEMAPHORE & Locks]
    end

    TrayConfig --> StateMod
    ViewConfig --> Browser
```

## JSON Config Files

Configuration files live in `<user-home>/.my-ftp/` (with automatic fallback to `assets/`), completely isolated from source code repositories and version control.

### `<user-home>/.my-ftp/tray-config.json`

Written by the tray app's Preferences window, read by `tray.pyw`. (Fallback: `assets/tray-config.json`).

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

**Legacy:** single `folder` string field → migrated to one share. Empty `shares` → defaults to `D:\Downloads`. Legacy file `assets/tray-config.json` is loaded if user-home config is absent.

### `<user-home>/.my-ftp/view-config.json`

Default listing sort. Browser `localStorage` overrides per device. (Fallback: `assets/view-config.json`).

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
| Key | `SHA256(abspath|mtime_ns|size|fit_width|orientation)[:20] + ".jpg"` |
| Content | Re-encoded JPEG (max 320px bounding box) |
| Invalidation | Automatic when file mtime, size, or fit dimension changes |
| Eviction | Automatic LRU eviction capped at 4 GB (`IMAGE_CACHE_LIMIT`) |
| Shared | All users and sessions |

```
myftp-images/
├── 3f2a9c1e7b8a4d2f0c1e.jpg   # image thumbnail (320px)
├── 8d1b04a9e2c6f1d8b3a7.jpg   # video 5% seek frame
└── c7e6f3d1a8b9e0f2c4d5.jpg   # decoded HEIC/TIFF
```

### Video Transcode Cache (`%TEMP%\myftp-converted\`)

| Property | Value |
|----------|-------|
| Key | `SHA256(abspath|mtime_ns|size)[:20] + ".mp4"` |
| Content | Faststart MP4 (stream-copy or ultrafast H.264 + AAC) |
| Invalidation | Automatic when source video mtime or size changes |
| Eviction | Automatic LRU eviction capped at 8 GB (`CONVERT_CACHE_LIMIT`) |
| Concurrency | Atomic write via `<hash>.mp4.part` → rename to `<hash>.mp4` |

```
myftp-converted/
├── 4b9a2c1e7d8f0a1e3b5c.mp4        # complete seekable MP4
└── 7d8f0a1e3b5c4b9a2c1e.mp4.part   # in-flight background conversion
```

### Uploads Folder

Set in tray Preferences (or `--uploads` CLI). Streamed directly to disk, paths sanitized (no `..`, no drive letters, no absolute paths). Served under `/__uploads__/`.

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
- Served folder map (`SHARES: name -> Path`) resolved from config/CLI at startup
- Case-insensitive share lookup (`SHARE_LOOKUP: lowercase_name -> original_name`)
- Logger instances and log paths
- Uploads folder root path (`UPLOAD_ROOT`)

Additional module-level caches:
- `IMAGE_CACHE`: Details panel EXIF rows and dimensions (per file version)
- `IMAGE_SIZE_CACHE`: Pixel dimensions (per file version)
- `TAKEN_CACHE`: Date taken read from image headers
- `CONVERT_JOBS`: Dictionary tracking active background video conversion threads
- `IMAGE_SEMAPHORE`: Bounded semaphore capping parallel image decodes to `cpu_count - 1`
- `ZIP_JOBS`: Active streaming zip job progress stats (`bytes`, `entries`)

State is rebuilt cleanly from filesystem files and config on each server start.

## Migrations & Backup

| Item | Backup Need | Notes |
|------|-------------|-------|
| `tray-config.json` | Yes | Only place served folders live |
| `view-config.json` | No | Regenerated from browser/defaults |
| Thumbnail cache | No | Regenerated on demand (%TEMP%) |
| Transcode cache | No | Regenerated on demand (%TEMP%) |
| `localStorage` | No | Per-device preference |
| Logs | No | Rotating, diagnostic only |

```bash
# Backup config
copy assets\tray-config.json assets\tray-config.json.bak

# Clear thumbnail & transcode caches
del /q %TEMP%\myftp-images\*.jpg
del /q %TEMP%\myftp-converted\*.mp4*
```

# Reset browser prefs
# In DevTools console:
localStorage.clear();
```

## Concurrency

- Config writes are atomic-ish (full file rewrite by tray Preferences only)
- Multiple browsers may hold divergent `localStorage` sort/playlist state
- Thumbnail cache is shared: concurrent writes to distinct keys, same key written once (idempotent)
- No locking needed - JSON config is single-writer (tray)