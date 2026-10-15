# Image Viewer

Full-bleed image viewer with zoom, pan, navigation, and support for camera raw formats.

## Overview

Images open in a dedicated viewer that steps through all images in the folder. The viewer preserves the listing's sort order and search filter.

The order is the listing's own, computed once by `ListingMixin.ordered_images`:
its sort, and for an image the day the shot was taken rather than the day it
was last written, so a folder of copied raw files walks in shot order.

## Supported Formats

| Format | Handling |
|--------|----------|
| JPEG, PNG, GIF (animated), WebP, AVIF, BMP, ICO, SVG | Served directly |
| Camera raw (ARW, DNG, CR2, NEF, ORF, PEF, RW2, SRW, 3FR, ...) | Embedded JPEG preview extracted |
| HEIC/HEIF, TIFF, PSD, JPEG 2000 | Decoded server-side (Pillow or ffmpeg) → JPEG |

## Navigation

| Action | Desktop | Touch |
|--------|---------|-------|
| Next image | Right arrow, click right side | Swipe left |
| Previous image | Left arrow, click left side | Swipe right |
| Close viewer | Escape, Back button | Back gesture, header back |
| Go to folder | Header breadcrumbs | Header breadcrumbs |

**URL format:** `/Photos/2026/#IMG_1234.jpg` (hash = current image)

## Zoom & Pan

| Action | Desktop | Touch |
|--------|---------|-------|
| Zoom in/out | Mouse wheel / trackpad pinch | Two-finger pinch |
| Zoom to 250% | Double click/tap | Double tap |
| Reset to fit | `0` key / Fit button | Double tap (when zoomed) |
| Pan | Drag (mouse) | One finger drag (when zoomed) |
| Zoom level UI | Corner bar with -, +, Fit | Corner bar with -, +, Fit |

Zoom resets to fit when navigating to next/previous image.

## Search Filter Persistence

**A search stays in force.** When a folder is filtered:
- Viewer arrows step through **only matched images**
- Counter shows `3 / 57` (matches / total)
- Opening a file from filtered listing carries the filter
- Opening a folder **starts fresh** (filter doesn't follow)

## Raw File Support

Camera raw files (ARW, DNG, CR2, NEF, etc.):
- Preview JPEG extracted from TIFF IFDs
- Viewer shows preview at **25% of sensor size**
- Details pane shows preview at **5% of sensor size**
- EXIF data read from TIFF IFDs (camera, lens, exposure, aperture, ISO, focal length, time taken)
- Sensor dimensions reported

**Save as JPG** button downloads full-size embedded preview as `NAME.jpg`.

## HEIC/TIFF/PSD Decoding

Server-side decoding priority:
1. **Pillow** (with `pillow-heif` for HEIC) - preferred
2. **ffmpeg** - fallback

Without either, raw files show "cannot be displayed" but EXIF still works.

## Caching

- Scaled copies cached under `%TEMP%\myftp-images`
- Each file decoded once per session
- Viewer sends one small request per image
- Leaving page drops pending requests (doesn't block navigation)

## Image Folder Detection

Listing switches to contact sheet (thumbnail grid) when:
- >70% of **bytes** below folder are images, OR
- >60% of **files** are images

Verdict cached in browser for 1 hour.

## Thumbnails in Contact Sheet

- Square thumbnails loaded on-demand as you scroll
- Raw files: embedded preview
- Videos: first frame (with play badge overlay)
- Folders: remain as rows (not thumbnails)
- Load 8 at a time to stay responsive

## Slideshow
**Play Slideshow** button in header (image folders only):

- Opens on the image the listing puts first, then auto-advances through the rest
- Interval: 3 seconds
- Respects sort order and search filter
- Keyboard: `Space` to pause/resume

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| `←` / `→` | Previous / Next image |
| `Space` | Pause/resume slideshow |
| `Esc` | Close viewer, return to folder |
| `+` / `-` / `0` | Zoom in / out / fit |
| `f` | Toggle fullscreen |

## Implementation

| File | Role |
|------|------|
| `static/image-viewer.js` | Viewer logic, zoom, navigation |
| `scripts/myftp/images.py` | Preview/thumbnail generation |
| `scripts/myftp/exif.py` | EXIF/TIFF parsing |
| `scripts/myftp/kinds.py` | Image type detection |
| `scripts/myftp/views.py` | Viewer HTML template |

## Server Endpoints

| Endpoint | Purpose |
|----------|---------|
| `/share/path/image.jpg` | Direct image |
| `?raw=1` | Raw file bytes (for download) |
| `?meta=1` | JSON metadata (dimensions, EXIF) |
| `?frame=1` | Video first frame (for video thumbnails) |

## Performance Notes

- Thumbnails load progressively (8 at a time)
- Navigation kills pending thumbnail requests
- Large raw folders (50MB+) stay light - only visible images decoded
- Cache prevents re-decoding on revisit