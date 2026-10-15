# File Server / HTTP Share

The core HTTP file server that serves files and folders over the network. Built on Python's standard library `http.server` with custom routing and handlers.

## Overview

`scripts/serve.py` is the entry point. It uses the `scripts/myftp/` package which is split into modules by concern.

## Architecture

```
scripts/serve.py (entry point)
    │
    ▼
scripts/myftp/server.py     # CLI, server loop, signal handling
scripts/myftp/handler.py    # HTTP request routing, middleware
scripts/myftp/views.py      # HTML rendering, view handlers
scripts/myftp/pages.py      # Page templates (HTML strings)
scripts/myftp/state.py      # Path resolution, served folders, config
scripts/myftp/listing.py    # Directory listing, grouping, sorting
scripts/myftp/kinds.py      # File type detection, MIME types
scripts/myftp/media.py      # ffprobe integration, media metadata
scripts/myftp/exif.py       # EXIF/TIFF parsing, ExifTool
scripts/myftp/images.py     # Thumbnails/preview generation, sizes, date taken
scripts/myftp/subtitles.py  # Subtitle file discovery
scripts/myftp/transcode.py  # FFmpeg video transcoding
scripts/myftp/net.py        # Network utilities, IP discovery
```

## Served Folders

Multiple folders can be served simultaneously. Each gets a **unique name** that becomes the first URL path segment:

```
http://host:port/Photos/2026/IMG_1234.jpg
http://host:port/Docs/report.pdf
```

### Configuration

**Command line:**
```bash
python scripts/serve.py --share Photos="D:\Pictures" --share Docs="D:\Docs"
python scripts/serve.py --shares shares.json
```

**Tray app:** Configured in Preferences window, saved to `assets/tray-config.json`:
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

### Path Resolution

- Names must be unique, slash-free
- Paths can be on different drives
- Unavailable drives (unmounted) are **kept and marked unavailable** (red in UI)
- Files never move - served in place

## Request Routing

`handler.py` routes requests by path prefix:

| Path | Handler | Description |
|------|---------|-------------|
| `/` | `HomeHandler` | Folder list (home page) |
| `/<share>/` | `FolderHandler` | Folder listing |
| `/<share>/<path>` | `FileHandler` | File serving |
| `/__uploads__/` | `UploadHandler` | Upload endpoint |
| `/__static__/` | `StaticHandler` | Static assets (JS, CSS, PDF.js) |
| `?raw=1` | Raw file | Direct file bytes |
| `?zip=1` | Zip stream | Folder as zip |
| `?zipprogress=<tok>` | Zip progress | JSON: bytes, entries so far |
| `?meta=1` | JSON metadata | Media/EXIF info |
| `?infer=1` | Folder inference | Music/image folder detection |
| `?durations=1` | Durations | Audio track durations |
| `?frame=1` | Video frame | Thumbnail frame |

## Security

- **Directory traversal blocked** - `..` and absolute paths rejected
- **Served folder isolation** - Each share only sees its own files
- **Path sanitization** - Upload paths normalized, drive letters stripped
- **Range requests supported** - For video seeking, PDF streaming

## HTTP Features

| Feature | Implementation |
|---------|----------------|
| Range requests | `Range` header parsing, `206 Partial Content` |
| Chunked encoding | For transcoded video streams |
| Cache control | `no-store` for HTML, long-term for static |
| CORS | Not enabled (same-origin only) |
| Compression | Not implemented (files already compressed) |

## Server Loop

`server.py` runs a threaded HTTP server:
- `ThreadingHTTPServer` for concurrent requests
- Signal handling for graceful shutdown (SIGINT, SIGTERM)
- Port conflict detection (refuses to start if port busy)
- `--force` flag to override port check

## Entry Points

| Script | Use Case |
|--------|----------|
| `python scripts/serve.py` | Direct server start |
| `run.bat` | Serves `D:\Downloads` in console |
| `tray.bat` | Starts tray app (which starts server) |
| `stop.bat [PORT]` | Stops all servers on port |

## Configuration Files

| File | Purpose | Created By |
|------|---------|------------|
| `assets/tray-config.json` | Served folders, host, port, autostart | Tray app Preferences |
| `assets/view-config.json` | Default sort order | Web UI (remembered per browser) |

## Logs

All requests logged to `scripts/logs/serve-debug.log`:
```
2026-10-12 09:39:07,012 INFO    192.168.29.186 "GET /Photos/IMG.jpg HTTP/1.1" 200 - ua=Mozilla/5.0...
```

- Rolls at midnight
- Keeps 3 days
- Git-ignored

## LAN Access

Startup banner shows all reachable addresses:
```
Serving  D:\Downloads
  http://127.0.0.1:8999/
  http://192.168.29.83:8999/
```

Open LAN address on phone/tablet (same network). Windows Firewall prompts once for Python on private networks.

## Extending the Server

Add new endpoints in `handler.py`:
```python
class MyHandler(BaseHandler):
    def do_GET(self):
        if self.path.startswith('/api/my-endpoint'):
            self.handle_my_endpoint()
        else:
            super().do_GET()
```

Register in `server.py`:
```python
server = ThreadingHTTPServer((host, port), MyHandler)
```