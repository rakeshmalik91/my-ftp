# Transcoding

FFmpeg-based video transcoding for unsupported formats.

## Overview

When a video's container/codecs aren't universally browser-playable, the server transcodes to MP4 (H.264 + AAC) on-the-fly and streams the result.

## When Transcoding Triggers

**Native playback (no transcoding):**
- Container: MP4/M4V, WebM
- Video: H.264, VP8, VP9, AV1
- Audio: AAC, MP3, Opus, Vorbis, FLAC

**Transcoded:**
- HEVC/H.265 (common in .mp4/.mkv from phones)
- MKV, AVI, WMV, FLV, MOV (non-MP4 containers)
- Other video codecs (MPEG-2, DivX, XviD, etc.)
- Other audio codecs (AC3, DTS, etc.)

Detection via `ffprobe` on first request.

## FFmpeg Command

```bash
ffmpeg -i <input> \
  -c:v libx264 -profile:v high -pix_fmt yuv420p \
  -c:a aac \
  -movflags frag_keyframe+empty_moov+default_base_moof \
  -f mp4 pipe:1
```

| Flag | Purpose |
|------|---------|
| `-c:v libx264` | H.264 video encoder |
| `-profile:v high` | High profile (wide compatibility) |
| `-pix_fmt yuv420p` | 4:2:0 chroma (required for hardware decode) |
| `-c:a aac` | AAC audio encoder |
| `-movflags frag_keyframe` | Fragmented MP4 (streamable) |
| `-movflags empty_moov` | MOOV at start (fast start) |
| `-movflags default_base_moof` | Base MOOF for fragments |
| `-f mp4 pipe:1` | MP4 to stdout |

## Streaming Behavior

- **Chunked transfer** (`Accept-Ranges: none`)
- **Playback starts immediately** (first fragments arrive)
- **Seeking restarts** conversion from new position
- **No caching** of transcoded output (stateless)

## Fallback

If transcoding fails:
1. Player falls back to original file
2. Error logged in `serve-debug.log`
3. "Convert with ffmpeg" button shown (legacy, may be removed)

## Requirements

- `ffmpeg` in server's `PATH`
- `ffprobe` in `PATH` (for detection)
- Tested with FFmpeg 4.x, 5.x, 6.x, 7.x

## Implementation

| File | Role |
|------|------|
| `scripts/myftp/transcode.py` | Transcode process management |
| `scripts/myftp/media.py` | ffprobe detection |
| `scripts/myftp/handler.py` | Route to transcode vs direct |
| `scripts/myftp/kinds.py` | Video type detection |

## Server Endpoints

| Endpoint | Behavior |
|----------|----------|
| `/share/path/video.mkv` | Probes → transcodes if needed → streams |
| `?raw=1` | Always raw file (no transcode) |
| `?meta=1` | ffprobe JSON (triggers probe) |

## Error Handling

| Error | Handling |
|-------|----------|
| ffmpeg not found | JSON error, fallback to raw, logged |
| ffmpeg crash | Fallback to raw, logged |
| Conversion stall | Timeout (30s), fallback, logged |
| Invalid input | Fallback to raw, logged |

## Performance

- **No caching** - each request starts fresh
- **Seeking = restart** - no resume capability
- **CPU intensive** - consider hardware acceleration (not implemented)
- **Memory** - streaming, low memory footprint

## Hardware Acceleration (Not Implemented)

Could add via `-hwaccel` flags:
```bash
# NVIDIA (NVENC)
-hwaccel cuda -c:v h264_nvenc

# Intel (QSV)
-hwaccel qsv -c:v h264_qsv

# AMD (AMF)
-hwaccel amf -c:v h264_amf

# Apple (VideoToolbox)
-hwaccel videotoolbox -c:v h264_videotoolbox
```

Would require detection and config option.

## Testing

```bash
# Test transcoding manually
ffmpeg -i input.mkv -c:v libx264 -profile:v high -pix_fmt yuv420p -c:a aac -f mp4 - | mpv -
```

## Monitoring

Check `serve-debug.log` for:
- `Transcoding started` - ffmpeg spawned
- `Transcoding failed` - error details
- `Falling back to original` - fallback triggered

## Limitations

- No resume/pause of transcode
- No quality selection (fixed H.264 High @ CRF default)
- No audio track selection (first audio track)
- No subtitle burn-in (subtitles handled separately in player)
- Single-threaded per request