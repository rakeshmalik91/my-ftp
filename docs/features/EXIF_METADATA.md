# EXIF / Metadata Extraction

Media metadata extraction for images (EXIF), video/audio (ffprobe), and PDFs.

## Overview

Metadata fetched on-demand via `?meta=1` endpoint, cached in browser for session.

## Image Metadata (EXIF)

### Sources

| Format | Source |
|--------|--------|
| JPEG | EXIF segment |
| TIFF | EXIF IFD |
| Camera Raw (ARW, DNG, CR2, NEF, etc.) | TIFF IFDs (embedded) |
| HEIC/HEIF | EXIF in HEIF container |
| PNG | Text chunks (limited) |
| WebP | EXIF chunk |

### Extraction

**Priority:**
1. **Pillow** (with `pillow-heif` for HEIC) - preferred
2. **ExifTool** (via `lib/exif-tools/exiftool.exe`) - fallback
3. **ffmpeg** - last resort

### Fields Extracted

| Category | Fields |
|----------|--------|
| **Dimensions** | Width, height, megapixels |
| **Camera** | Make, model |
| **Lens** | Model, focal length (35mm equiv) |
| **Exposure** | Shutter speed, aperture (f-number), ISO |
| **Focal Length** | Actual, 35mm equivalent |
| **Date/Time** | DateTimeOriginal, DateTimeDigitized, DateTime |
| **GPS** | Latitude, longitude, altitude (if present) |
| **Sensor** | Width/height (raw files) |

### Camera Raw Specifics

- **Sensor dimensions** from TIFF IFD
- **Embedded preview** JPEG extracted (for thumbnails/viewer)
- **EXIF from preview** used if main IFD missing
- Preview at **25% sensor size** (viewer), **5%** (details pane)

### Save as JPG

Downloads **full-size embedded preview** as `NAME.jpg` (raw files only).

### Date Taken in the Listing

`image_taken(path)` in `scripts/myftp/images.py` reads only
`DateTimeOriginal` - no dimensions, no rows - and is what a listing's date
groups and Date sort order an image by. It reads the file's own header and
never decodes, so it is cheap enough to run over a whole folder, and it is
cached per file version like every other per-file answer:

| Format | Where the date is read from |
|--------|-----------------------------|
| JPEG | APP1 segment (the walk stops at the scan) |
| TIFF / camera raw (ARW, DNG, CR2, NEF...) | IFDs, by offset |
| PNG | `eXIf` chunk |
| other | not read: the file keeps its modification time |

A camera raw file whose block the built-in reader cannot reach falls back to
ExifTool, sharing its tag cache with the details panel, so a file whose panel
has been opened already costs nothing.

## Video/Audio Metadata (ffprobe)

### Source

`ffprobe -v quiet -print_format json -show_format -show_streams`

### Fields Extracted

| Category | Fields |
|----------|--------|
| **Container** | Format name, duration, bitrate, size |
| **Video Stream** | Codec, profile, level, width, height, frame rate, bitrate, pixel format, rotation |
| **Audio Stream** | Codec, profile, channels, channel layout, sample rate, bitrate, language |
| **Subtitle Stream** | Codec, language (if present) |

### Displayed in Details Pane

| File Type | Rows |
|-----------|------|
| Video | Runtime, dimensions, video codec, audio codec, frame rate, bitrate, container |
| Audio | Runtime, audio codec, channels, sample rate, bitrate, container |

## PDF Metadata

### Source

PDF.js (`pdfDocument.getMetadata()`)

### Fields

- Page count
- Title, author, subject, creator, producer (if in metadata)
- Creation/modification dates (if in metadata)

## Implementation

| File | Role |
|------|------|
| `scripts/myftp/exif.py` | EXIF/TIFF parsing, ExifTool wrapper |
| `scripts/myftp/media.py` | ffprobe wrapper, metadata normalization |
| `scripts/myftp/images.py` | Preview extraction, `image_taken` |
| `scripts/myftp/kinds.py` | Type detection for routing |

## Server Endpoint

```
GET /share/path/file.jpg?meta=1
```

Returns JSON:
```json
{
  "type": "image",
  "width": 6000,
  "height": 4000,
  "megapixels": 24,
  "exif": {
    "Make": "Sony",
    "Model": "ILCE-7M4",
    "ExposureTime": "1/125",
    "FNumber": 2.8,
    "ISOSpeedRatings": 100,
    "FocalLength": "35mm",
    "DateTimeOriginal": "2026:03:15 14:30:22"
  }
}
```

## Caching

- **Browser:** Session cache (Map in memory)
- **Server:** No cache (fast enough, EXIF in file headers)
- **ExifTool:** Process spawn per request (could be optimized)

## Dependencies

| Tool | Purpose | Required |
|------|---------|----------|
| Pillow | Primary EXIF/image decode | Yes |
| pillow-heif | HEIC support | Optional |
| ExifTool | Fallback, raw formats | Optional (bundled) |
| ffmpeg | Video/audio metadata, fallback | Yes |

## ExifTool (Bundled)

Located at `lib/exif-tools/exiftool.exe` (Windows).

Used when:
- Pillow fails
- Format not supported by Pillow
- Raw formats with complex TIFF structures

Invoked as:
```bash
exiftool.exe -json -n -G1 <file>
```

## Missing Values

- Missing EXIF tags → omitted from response
- No EXIF at all → empty `exif` object
- ffprobe stream missing → omitted

## Performance

- EXIF: ~10-50ms per file (header read)
- ffprobe: ~50-200ms per file (full probe)
- Parallel requests for multiple files
- Details pane fetches one at a time on selection

## Troubleshooting

| Issue | Cause | Fix |
|-------|-------|-----|
| No EXIF for raw | Pillow can't read format | Install pillow-heif, or check ExifTool |
| Wrong orientation | EXIF Orientation tag | Viewer auto-rotates (not in details) |
| GPS missing | Not in EXIF | Camera setting |
| ffprobe slow | Network drive, large file | Local files only |