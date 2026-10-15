# Details Panel

Side panel showing file metadata, preview, and actions for selected items.

## Overview

Opened via **Details button** in header (clipboard icon). Shows pane next to listing with selected file's info.

## Opening

| Action | Result |
|--------|--------|
| Header **Details** button | Opens pane |
| Double-click/tap entry | Opens file (pane open or not) |
| Single click/tap entry | Selects (highlights in pane) |
| Modifier click (Ctrl/Cmd/Shift) | Opens in new tab |
| Arrow keys (pane open) | Move selection |
| `Enter` (pane open) | Open selected |
| Pane **Open** button | Open selected |

## Content

### Metadata (all files)
- Name
- Type (icon + MIME type)
- Size (formatted)
- Created date
- Modified date
- Full path

### Preview
| File Type | Preview |
|-----------|---------|
| Image | Thumbnail (fitted 320px bounding box via `?raw=1&thumb=1`) |
| Video | `<video>` with controls and 5% seek keyframe poster (`?raw=1&frame=1`) |
| Audio | `<audio>` with controls |
| PDF | First page (PDF.js) + page count |
| Text | First ~50 lines |
| Folder | Folder icon or cover art |
| Other | Type icon |

### Actions
| Button | File Types | Action |
|--------|------------|--------|
| **Open** | All | Open in viewer/editor |
| **Download** | All | Raw file / folder as zip |
| **Save as JPG** | Camera raw, HEIC, TIFF | Full-size embedded preview as `.jpg` |

**Save as JPG** only appears for: ARW, DNG, CR2, NEF, ORF, PEF, RW2, SRW, 3FR, HEIC/HEIF, TIFF

### Media Metadata (`?meta=1`)

One request per file, cached for session:

| File Type | Rows Shown |
|-----------|------------|
| Video / Audio | Runtime, dimensions (video), video/audio codec, frame rate, channels, sample rate, bitrate, container |
| Image | Pixel dimensions, megapixels, EXIF block: camera, lens, exposure, aperture, ISO, focal length, time taken |
| PDF | Page count |

Source:
- Video/Audio: `ffprobe`
- Image: File headers (EXIF, TIFF IFDs)
- PDF: PDF.js

Missing values → row omitted.

## Camera Raw Specifics

- Sensor dimensions reported
- EXIF from TIFF IFDs (camera, lens, exposure, aperture, ISO, focal length, time taken)
- Preview from embedded JPEG (320px thumbnail in pane via `?raw=1&thumb=1`, 25% in viewer via `?raw=1&scale=0.25`)
- Orientation respected for portrait orientation displays

## Folder Selection

When folder selected:
- Shows folder metadata (name, path, created, modified)
- **Download** button → `?zip=1` (same as header), with the same progress card
- Cover art shown if present (`Folder.jpg`, `Cover.jpg`, etc.)

## Keyboard Navigation

| Key | Action |
|-----|--------|
| `↑` / `↓` | Previous / Next entry |
| `Enter` | Open selected |
| `Esc` | Close pane |

## Implementation

| File | Role |
|------|------|
| `static/details-panel.js` | Panel logic, metadata fetch, preview |
| `scripts/myftp/media.py` | ffprobe metadata |
| `scripts/myftp/exif.py` | EXIF/TIFF parsing |
| `scripts/myftp/images.py` | Preview generation |
| `scripts/myftp/views.py` | Panel HTML template |

## Server Endpoints

| Endpoint | Purpose |
|----------|---------|
| `?meta=1` | JSON metadata (media info, EXIF, PDF pages) |
| `?raw=1` | Raw file bytes (for download) |
| `?zip=1` | Folder as zip stream |
| `?zipprogress=<token>` | How far a streaming zip has got |

## Performance

- Metadata fetched on-demand (when selection changes)
- Cached in browser for session
- Preview images loaded lazily
- Panel stays mounted during navigation (SPA persist)

## Responsive

- Desktop: Side pane (30% width)
- Mobile: Bottom sheet (50% height, drag to expand)
- Closes automatically on very small screens