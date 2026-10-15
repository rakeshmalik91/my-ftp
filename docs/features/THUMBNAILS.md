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
| JPEG, PNG, WebP, AVIF, BMP, ICO | Direct (browser scales) |
| GIF (animated) | First frame |
| SVG | Direct (vector) |
| Camera Raw (ARW, DNG, CR2, NEF, etc.) | Embedded JPEG preview |
| HEIC/HEIF, TIFF, PSD, JPEG 2000 | Decoded server-side → JPEG |

### Raw File Preview

- Embedded JPEG from TIFF IFDs
- **Contact sheet:** ~250px square (from 25% sensor size)
- **Details pane:** ~100px (from 5% sensor size)
- **Image viewer:** 25% sensor size (full preview)

### HEIC/TIFF/PSD Decoding

**Priority:**
1. **Pillow** (+ `pillow-heif` for HEIC)
2. **ffmpeg** (fallback)

Decoded to JPEG, cached, served.

## Video Thumbnails

### First Frame

Endpoint: `?frame=1` on video URL

```bash
ffmpeg -i <video> -vframes 1 -f image2pipe -vcodec mjpeg pipe:1
```

- Single frame at position 0
- JPEG output
- Used in contact sheet (image folders with videos)

### Play Badge Overlay

- CSS overlay on video thumbnails in contact sheet
- Distinguishes from images
- SVG play icon, centered

## Caching

### Server-Side Cache

**Location:** `%TEMP%\myftp-images\`

```
myftp-images/
├── sha256_hash_1.jpg    # Image thumbnail
├── sha256_hash_2.jpg    # Video first frame
└── ...
```

- **Key:** SHA256 of file path + mtime + size
- **Invalidation:** Auto on mtime/size change
- **No TTL** - persists until manually cleared or disk full
- **Shared** across all users/sessions

### Browser Cache

- Standard HTTP caching (ETag, Last-Modified)
- `Cache-Control: max-age=31536000` (1 year) for thumbnails
- Thumbnails immutable (key includes mtime)

## Generation Pipeline

```
Client requests thumbnail
        │
        ▼
Server checks cache (%TEMP%\myftp-images\<hash>.jpg)
        │
        ├─▶ Hit → Serve cached JPEG
        │
        └─▶ Miss → Generate
                │
                ├─▶ Image: Pillow/ffmpeg decode → resize → JPEG
                ├─▶ Raw: Extract embedded preview → resize → JPEG
                └─▶ Video: ffmpeg -vframes 1 → JPEG
                │
                ▼
           Save to cache
                │
                ▼
           Serve JPEG
```

## Sizes

| Use Case | Size | Method |
|----------|------|--------|
| Contact sheet | 250×250 (CSS) | Browser downscale |
| Details pane | 200×200 max | Server resize |
| Image viewer | Full preview | Server decode (25% sensor) |
| Video frame | 320×180 | ffmpeg scale |

**Server generates** max 320px dimension; browser scales down via CSS.

## Concurrency Control

- **Max 8 concurrent** thumbnail generations
- Queue additional requests
- Prevents thundering herd on folder open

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