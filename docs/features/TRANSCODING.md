# Transcoding

FFmpeg-based video transcoding for unsupported formats.

## Overview

When a video's container or codecs aren't universally browser-playable (e.g. MKV, AVI, WMV, FLV, HEVC/H.265, AC3, DTS), the server transcodes the video to an MP4 with `+faststart` (moov atom at the front) and caches it on disk.

Because browsers (such as iOS/WebKit and modern Chromium) require seekable byte-range requests for smooth playback, conversions are written to a cache file in `%TEMP%\myftp-converted\` rather than piped as fragmented streams. The player polls `?status=1` while the background worker converts the file, and once ready, streams it with full byte-range (`Accept-Ranges: bytes`) seek support.

## When Transcoding Triggers

**Native playback (no transcoding):**
- Container: MP4/M4V, WebM
- Video: H.264, VP8, VP9, AV1
- Audio: AAC, MP3, Opus, Vorbis, FLAC

**Transcoded:**
- HEVC/H.265 (common in 4K/HDR phone recordings and modern rips)
- Non-MP4 containers (MKV, AVI, WMV, FLV, MOV, TS)
- Legacy or unsupported video codecs (MPEG-2, DivX, XviD, VC-1)
- Unsupported audio codecs (AC3, E-AC3, DTS, TrueHD)

Detection is performed automatically via `ffprobe` when the video is requested.

## Hardware Acceleration & Encoder Selection

During server startup, the server automatically probes available FFmpeg encoders (`detect_h264_encoder()`) and validates single-frame hardware initialization to select the optimal H.264 encoder:

1. **NVIDIA NVENC (`h264_nvenc`)**: Fast GPU encode with `-preset fast -cq 28 -profile:v high -level 4.1 -pix_fmt yuv420p`.
2. **Intel QuickSync (`h264_qsv`)**: Low-overhead GPU encode with `-preset veryfast -global_quality 28 -profile:v high -level 4.1 -pix_fmt nv12`.
3. **AMD AMF (`h264_amf`)**: AMD GPU hardware encode with `-quality speed -rc cqp -qp_p 28 -qp_i 28 -profile:v high -level 4.1 -pix_fmt yuv420p`.
4. **CPU Fallback (`libx264`)**: High-compatibility software encode with `-preset ultrafast -crf 28 -profile:v high -level 4.1 -pix_fmt yuv420p`.

Manual encoder selection can also be forced with the `--video-encoder` CLI argument:
```bash
python scripts/serve.py --video-encoder h264_nvenc
```

If a GPU encoder fails during background conversion (e.g., driver reset, VRAM exhaustion), the background worker automatically logs a warning and falls back to CPU `libx264` to complete conversion safely.

## FFmpeg Command Generation

The server inspects audio and video streams with `ffprobe` (`probe_codecs(src)`). If a stream's codec is already web-safe, ffmpeg stream-copies it (`-c copy`) without re-encoding to preserve original quality and save CPU/GPU:

```python
# Video: stream-copy if web-safe, otherwise hardware-accelerated H.264 or libx264
if video_codec in WEB_SAFE_VIDEO_CODECS:
    cmd += ["-c:v", "copy"]
else:
    cmd += h264_encoder_args(encoder or H264_ENCODER)

# Audio: stream-copy if web-safe, otherwise 160k AAC
if audio_codec in WEB_SAFE_AUDIO_CODECS:
    cmd += ["-c:a", "copy"]
else:
    cmd += ["-c:a", "aac", "-b:a", "160k", "-ar", "48000"]

# +faststart places moov atom first for instant seeking
cmd += ["-movflags", "+faststart", "-f", "mp4", target + ".part"]
```

## Caching & Lifecycle

### Cache Storage
- **Location:** `%TEMP%\myftp-converted\` (`CONVERT_DIR`)
- **Key:** SHA-256 digest (first 20 hex characters) of:
  `abspath|mtime_ns|size` + `.mp4`
- **Cache Limit:** 8 GB (`CONVERT_CACHE_LIMIT = 8 * 1024 * 1024 * 1024`).
- **Atomic Renaming:** Files are written to `<target>.part` and atomically renamed to `<target>` on completion.
- **Eviction (`prune_convert_cache`):** When total size exceeds 8 GB, oldest files by access time (`st_atime`) are deleted until the cache is under the threshold.

### Background Conversion & Polling
1. Request arrives at `/share/path/video.mkv`.
2. Handler checks `conversion_ready(target)`. If ready, serves the file immediately via `send_file` with standard HTTP range requests (`206 Partial Content`).
3. If conversion is not ready, `start_conversion` spawns a background daemon thread tracked in `CONVERT_JOBS`.
4. The client video player polls `?status=1`:
   - `{"status": "ready"}` when finished.
   - `{"status": "converting", "progress": 0.45}` while in progress (estimated from partial file size vs source size).
   - `{"status": "error", "error": "..."}` if conversion failed.
5. Once ready, the player loads the transcoded stream with full seekbar seeking.

## Fallback

If transcoding fails (e.g. ffmpeg not found, corrupt input):
1. Error is logged in `serve-debug.log`.
2. Player falls back to attempting direct native playback of the original file.

## Requirements

- `ffmpeg` in server's `PATH`.
- `ffprobe` in `PATH` (for detection).
- Tested with FFmpeg 4.x, 5.x, 6.x, 7.x.

## Implementation

| File | Role |
|------|------|
| `scripts/myftp/transcode.py` | Process management, background threads, caching, LRU pruning |
| `scripts/myftp/media.py` | `ffprobe` detection, codec probing, web-safe codec sets |
| `scripts/myftp/handler.py` | Route handling (`send_transcode`), status polling, range streaming |
| `static/video-player.js` | Client-side polling UI, progress bar, fallback logic |

## Server Endpoints

| Endpoint | Method | Behavior |
|----------|--------|----------|
| `/share/path/video.mkv` | GET | Probes codecs → serves direct or renders player page |
| `?transcode=1` | GET | Serves converted MP4 from `%TEMP%\myftp-converted\` with byte ranges |
| `?transcode=1&status=1` | GET | Returns JSON conversion status (`ready`, `converting`, `error`) |
| `?raw=1` | GET | Always downloads/serves raw source file (no transcoding) |
| `?meta=1` | GET | Returns JSON stream metadata from `ffprobe` |