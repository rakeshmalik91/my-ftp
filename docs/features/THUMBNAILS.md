# Thumbnail Generation

On-demand thumbnail and preview generation for images and videos.

## Overview

Thumbnails generated on-demand, cached on server filesystem, served via `?frame=1` (video) or direct image requests.

## Image Thumbnails

### Contact Sheet (Image Folders)

- Square thumbnails (CSS `aspect-ratio: 1`)
- Loaded on scroll (8 at a time via IntersectionObserver)
- Progressive loading - fills in as you scroll

### Sources by Format

| Format | Thumbnail Source |
|--------|------------------|
| JPEG, PNG, WebP, AVIF, BMP, ICO | Re-encoded / fitted to 320px JPEG (cached in `%TEMP%\myftp-images\`) |
| GIF (animated) | First frame |
| SVG | Direct (vector) |
| Camera Raw (ARW, DNG, CR2, NEF, etc.) | Embedded JPEG preview extracted via TIFF IFD / ExifTool, transposed by EXIF orientation |
| HEIC/HEIF, TIFF, PSD, JPEG 2000 | Decoded server-side via Pillow/ffmpeg → fitted to 320px JPEG |

### Raw File Preview

- Embedded preview JPEG parsed directly from TIFF IFDs in pure Python (falling back to ExifTool)
- **EXIF Orientation:** Tag values 1–8 are respected with transpose transforms (`ROTATE_90`, `ROTATE_270`, `TRANSPOSE`, etc.) so portrait shots display upright
- **Contact sheet & Details pane:** Fitted to 320px bounding box (`THUMB_WIDTH = 320`, via `?raw=1&thumb=1`)
- **Image viewer:** Scaled to 25% of sensor size (`IMAGE_SCALE_VIEW = 0.25`, via `?raw=1&scale=0.25`)

### HEIC/TIFF/PSD Decoding

**Priority:**
1. **Pillow** (+ `pillow-heif` for HEIC)
2. **ffmpeg** (fallback)

Decoded to JPEG, cached, served.

## Video Thumbnails

### Keyframe at 5% of Duration

Endpoint: `?frame=1` or `?raw=1&frame=1` on video URL

```bash
ffmpeg -ss <duration * 0.05> -i <video> -frames:v 1 -vf scale='min(320,iw)':-2 -q:v 3 pipe:1
```

- **Seek Position:** `VIDEO_THUMB_SEEK_FRACTION = 0.05` (5% into runtime). Grabbing a frame at 0:00 frequently captures black screens, studio logos, or opening titles; seeking a little way in extracts representative footage.
- **Scaling:** Scaled to 320px width (`VIDEO_THUMB_WIDTH = 320`).
- **Details Panel:** Used directly as the `poster` attribute for `<video>` previews.
- **Contact Sheet:** Used for video tiles inside image folders.

### Play Badge Overlay

- CSS overlay on video thumbnails in contact sheet
- Distinguishes from images
- SVG play icon, centered

## Caching

### Server-Side Cache

**Location:** `%TEMP%\myftp-images\` (`IMAGE_CACHE_DIR`)

```
myftp-images/
├── 3f2a9c1e7b8a4d2f0c1e.jpg    # Image thumbnail (320px)
├── 8d1b04a9e2c6f1d8b3a7.jpg    # Video 5% seek frame
└── c7e6f3d1a8b9e0f2c4d5.jpg    # Decoded HEIC/TIFF
```

- **Key:** SHA256 of `abspath|mtime_ns|size|fit_width|orientation` (first 20 hex characters) + `.jpg`.
- **Invalidation:** Auto on mtime, size, or target dimension change.
- **Eviction (`prune_image_cache`):** Enforces an LRU cache limit of 4 GB (`IMAGE_CACHE_LIMIT = 4 * 1024 * 1024 * 1024`). When the folder exceeds 4 GB, oldest files by access time (`st_atime`) are removed.
- **Shared:** Across all users and sessions.

### Browser Cache & HTTP Conditional Validation

- Served with `ETag: "<hash>"` and `Cache-Control: no-cache`.
- **Conditional Validation (`If-None-Match`):** On repeat folder visits, the browser sends `If-None-Match: "<hash>"`. The server checks the 5-tuple hash (`abspath|mtime_ns|size|fit_width|orientation`) and immediately returns `304 Not Modified` with an empty response body, skipping disk reads, locks, and Pillow/FFmpeg resizing entirely.
- If the source file is modified or its orientation changes, the 5-tuple hash changes and the server delivers the fresh thumbnail with HTTP 200 and the new `ETag`.

## Generation Pipeline

```
Client requests thumbnail (?raw=1&thumb=1 or ?raw=1&frame=1)
        │
        ▼
Server checks cache (%TEMP%\myftp-images\<hash>.jpg)
        │
        ├─▶ Hit → Serve cached JPEG immediately
        │
        └─▶ Miss → Acquire IMAGE_SEMAPHORE & _image_lock(target)
                │
                ├─▶ Image: Pillow/ffmpeg decode → fit to 320px → JPEG
                ├─▶ Raw: Extract IFD preview → transpose orientation → fit to 320px → JPEG
                └─▶ Video: ffmpeg seek 5% duration → scale 320px → JPEG
                │
                ▼
            Save to <target>.part → Atomic replace <target>
                │
                ▼
            prune_image_cache() (enforce 4 GB limit)
                │
                ▼
            Serve JPEG
```

## Sizes

| Use Case | Size | Method |
|----------|------|--------|
| Contact sheet | 250×250 (CSS) | Scaled from 320px server thumbnail |
| Details pane | 320px box max | Server thumbnail (`?raw=1&thumb=1`) |
| Image viewer | 25% sensor size | Server decode (`?raw=1&scale=0.25`) |
| Video frame | 320px width | ffmpeg seek + scale (`?raw=1&frame=1`) |

## Concurrency Control

- **`IMAGE_SEMAPHORE`:** Capped at `max(1, cpu_count - 1)` concurrent decodes. Heavy Pillow/ExifTool/ffmpeg jobs queue, ensuring remaining worker threads stay responsive for browsing and navigation.
- **Per-Target Lock (`_image_lock`):** Duplicate requests for the same image wait on a file-specific lock so the frame is decoded only once.

## Navigation Cleanup

- Leaving folder → **cancel pending** thumbnail requests
- `AbortController` on fetch
- Server cancels ffmpeg/Pillow processes
- Prevents blocking navigation

## Implementation

| File | Role |
|------|------|
| `scripts/myftp/images.py` | Thumbnail/preview generation, cache |
| `static/listing.js` | Contact sheet lazy loading |
| `static/image-viewer.js` | Viewer preview requests |
| `static/details-panel.js` | Pane preview requests |

## Server Endpoints

| Endpoint | Purpose |
|----------|---------|
| `/share/path/image.jpg` | Direct image (browser scales) |
| `?frame=1` | Video first frame (JPEG) |
| `?raw=1` | Raw file (for download) |

## Error Handling

| Error | Handling |
|-------|----------|
| Decode failed | Placeholder icon, log error |
| ffmpeg missing | Placeholder, log warning |
| Cache write failed | Serve anyway, log warning |
| Timeout (10s) | Cancel, placeholder |

## Performance

- **Lazy loading** - only visible thumbnails requested
- **Batch size 8** - limits concurrent connections
- **Cache hit** - ~5ms (disk read)
- **Cache miss** - ~50-500ms (decode)
- **Navigation** - kills pending, instant response

## Clearing Cache

```bash
# Manual clear
del %TEMP%\myftp-images\*.jpg

# Or via Python
import shutil
shutil.rmtree(os.path.expandvars(r'%TEMP%\myftp-images'))
```

## Configuration

No user configuration. Automatic.

## Monitoring

Check `serve-debug.log` for:
- `Thumbnail cache hit/miss`
- `Generating thumbnail for <file>`
- `Thumbnail generation failed`