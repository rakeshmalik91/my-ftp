# Subtitle Support

Video subtitle discovery, parsing, and rendering.

## Overview

Subtitles are discovered automatically and rendered as cue overlays on the video player. Uses custom JavaScript parser (not browser `<track>`) for consistent cross-device rendering.

## Supported Formats

| Format | Extension | Parsing |
|--------|-----------|---------|
| SubRip | `.srt` | Full |
| WebVTT | `.vtt` | Full (styling ignored) |
| Advanced SubStation Alpha | `.ass` | Basic (text only, no styling) |

## Discovery Order

For video `Movie.mkv`, searched in order:

1. **Same directory, same basename:**
   - `Movie.srt`
   - `Movie.vtt`
   - `Movie.ass`
   - `Movie.en.srt` / `Movie.en.vtt` (language suffix)
   - Case-insensitive

2. **Sibling subtitle folders:**
   - `subs/Movie.srt`
   - `sub/Movie.srt`
   - `subtitles/Movie.srt`
   - Same language suffixes

3. **Single-file subtitle folder:**
   - Folder containing exactly one subtitle file → used as-is

## Rendering

- **JavaScript parser** (SRT/VTT) → cue objects
- **Overlay** `<div>` positioned over video
- **CSS styling** (consistent across devices)
- **CC button** in controls toggles visibility
- **No `<track>` element** - browser support inconsistent

## Features

| Feature | Support |
|---------|---------|
| Multiple subtitle tracks | First match only |
| Language selection | Not implemented (first match) |
| VTT styling | Ignored (plain text) |
| Chapters | Not supported |
| Positioning | Basic (bottom center) |
| Font size | Responsive (scales with video) |
| Text shadow | Yes (readability) |

## Subtitle Toggle

- **CC button** in control bar
- Shows/hides overlay
- State persists during session
- Keyboard: `C` key

## Implementation

| File | Role |
|------|------|
| `scripts/myftp/subtitles.py` | Discovery, file reading |
| `static/video-player.js` | Parsing (SRT/VTT), overlay rendering |
| `scripts/myftp/kinds.py` | Subtitle type detection |

## Server Endpoint

Subtitles served as static text files:
```
/share/path/Movie.srt
```

Video player fetches via `fetch()` when CC enabled.

## Parsing Details

### SRT
```
1
00:00:01,000 --> 00:00:04,000
Hello world

2
00:00:05,000 --> 00:00:08,000
Second line
```

### VTT
```
WEBVTT

00:00:01.000 --> 00:00:04.000
Hello world

00:00:05.000 --> 00:00:08.000
Second line
```

Both parsed to:
```javascript
[
  { start: 1.0, end: 4.0, text: "Hello world" },
  { start: 5.0, end: 8.0, text: "Second line" }
]
```

## Limitations

- **No styling** (colors, positioning, fonts from VTT/ASS ignored)
- **No chapters** (VTT chapters ignored)
- **Single track** (first match used)
- **No language menu** (auto-picks first)
- **ASS/SSA** - basic text extraction only

## Troubleshooting

| Issue | Cause | Fix |
|-------|-------|-----|
| Subtitles not showing | Wrong name/folder | Match basename exactly, check discovery order |
| Garbled text | Encoding | Save as UTF-8 |
| Out of sync | Wrong FPS/subtitle | Regenerate subtitle |
| CC button missing | No subtitle found | Check discovery, add .srt/.vtt |

## Customization

Overlay styles in `templates/_dialog.css` (`.subtitle-overlay`, `.subtitle-cue`).

To add language support: modify `subtitles.py` discovery to return all matches, add track selector in `video-player.js`.