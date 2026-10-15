# Video Player

Video player with transcoding, subtitle support, folder navigation, and touch-friendly controls.

## Overview

Videos open in a dedicated player page. The player is sized to 80% width × 70% height, centered, with controls underneath.

## Supported Formats

| Container/Codec | Playback |
|-----------------|----------|
| MP4/M4V/WebM + H.264/VP8/VP9/AV1 + AAC/MP3/Opus/Vorbis/FLAC | Native (browser) |
| HEVC, MKV, AVI, WMV, FLV, MOV, others | Transcoded to MP4 via ffmpeg |

## Transcoding

**Trigger:** Container/codecs not universally supported by browsers (MKV, AVI, WMV, HEVC, AC3, etc.).

**Architecture:**
- Converted in the background to an MP4 with `+faststart` (moov atom at front) and cached in `%TEMP%\myftp-converted\`
- Stream-copies audio/video if already web-safe (`-c copy`), otherwise encodes with ultrafast H.264 + AAC
- The player polls `?transcode=1&status=1` while converting and displays conversion progress
- Once ready, served with standard HTTP range requests (`Accept-Ranges: bytes`) enabling instant seekbar seeking
- 8 GB LRU cache limit automatically removes oldest converted files
- Requires `ffmpeg` and `ffprobe` on server `PATH`

## Subtitle Support

**Discovery order:**
1. `Movie.srt` / `Movie.vtt` / `Movie.ass` (same basename, case-insensitive)
2. `Movie.en.vtt` / `Movie.en.srt` (language suffix)
3. Sibling `subs/`, `sub/`, `subtitles/` folder with matching basename
4. Folder with single subtitle file used as-is

**Implementation:**
- SRT/VTT parsed in JavaScript
- Rendered as cue overlays on video
- `CC` button toggles visibility
- Consistent look across all devices
- Chapters and VTT styling NOT supported

## Navigation

| Action | Desktop | Touch |
|--------|---------|-------|
| Play/Pause | Space, K, click video, big button | Tap video, big button |
| Next video | `N`, `P`, ⏭️ button, right arrow | ⏭️ button |
| Previous video | `P`, `N`, ⏮️ button, left arrow | ⏮️ button |
| Seek ±30s | `J` / `L` (wasd-style) | Double tap left/right third |
| Seek ±10s | Double click left/right third | Double tap left/right third |
| Fullscreen | `F`, double tap center | Double tap center |
| Volume | `↑` / `↓`, `M` mute | Volume slider |
| Speed | `<` / `>` | Speed menu |
| Jump to % | `0`-`9` | - |

**Next/Previous:** Steps through all videos in folder (name order), wraps at ends. Respects search filter.

**Hidden when:** Only one video in folder. Hidden in fullscreen (video owns screen).

## Controls

- Auto-hide during playback (reappear on mouse move)
- Play/pause icon flashes as feedback
- Buffered range shown on seek bar
- Picture-in-Picture button
- Fullscreen button

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| `Space` / `K` | Play/Pause |
| `J` / `L` | -30s / +30s |
| `←` / `→` | -10s / +10s |
| `P` / `N` | Previous / Next video |
| `↑` / `↓` | Volume up/down |
| `M` | Mute toggle |
| `F` | Fullscreen toggle |
| `C` | Subtitles toggle |
| `0`-`9` | Jump to 0%-90% |
| `Home` / `End` | Start / End |

## Search Filter Persistence

**A search stays in force.** When folder is filtered:
- Next/Previous arrows step through **only matched videos**
- Opening video from filtered listing carries filter
- Opening folder starts fresh

## Touch Gestures

| Gesture | Action |
|---------|--------|
| Tap video | Play/Pause |
| Double tap left third | Seek -10s (« 10s ripple) |
| Double tap right third | Seek +10s (10s » ripple) |
| Double tap center | Toggle fullscreen |

## Video Thumbnails in Image Folders

- Server grabs frame at `?raw=1&frame=1`
- Play badge overlay distinguishes from images
- Only in contact sheet (image folder) view

## Implementation

| File | Role |
|------|------|
| `static/video-player.js` | Player logic, controls, navigation |
| `scripts/myftp/transcode.py` | FFmpeg transcoding |
| `scripts/myftp/subtitles.py` | Subtitle discovery, parsing |
| `scripts/myftp/media.py` | ffprobe metadata |
| `scripts/myftp/kinds.py` | Video type detection |
| `scripts/myftp/views.py` | Player HTML template |

## Server Endpoints

| Endpoint | Purpose |
|----------|---------|
| `/share/path/video.mp4` | Video stream (native or transcoded) |
| `?raw=1` | Raw file bytes |
| `?meta=1` | JSON metadata (runtime, dimensions, codecs, bitrate) |
| `?frame=1` | First frame as JPEG (thumbnail) |

## Error Handling

- Missing ffmpeg → JSON error logged, fallback to original
- Conversion failure → Fallback to original + "Convert with ffmpeg" button (legacy)
- Subtitle parse error → Silently ignored, CC button hidden

## Performance

- Transcoded stream starts playing immediately
- Seeking restarts conversion (no cache)
- Only one conversion per video at a time
- Conversion stops when navigating away