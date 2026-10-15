"""What ffprobe knows: runtimes, codecs, and whether the browser can play it.

Everything here either reads a media file's metadata with ffprobe or formats
it for the details panel. One probe answers both the transcode decision and
the panel, and it is cached per file version so browsing a folder full of
videos stays fast.
"""
import json
import os
import shutil
import subprocess

from myftp.state import NO_WINDOW, _stat_key

# Containers and codecs every browser can play; anything else is converted
# with ffmpeg before it reaches the page.
WEB_SAFE_CONTAINERS = {".mp4", ".m4v", ".webm", ".ogv", ".ogg", ".mov"}
WEB_SAFE_VIDEO_CODECS = {"h264", "vp8", "vp9", "av1", "theora"}
WEB_SAFE_AUDIO_CODECS = {"aac", "mp3", "opus", "vorbis", "flac", "pcm_s16le"}

# Runtime, dimensions, bitrate... shown in the details panel. Cached per file
# version so browsing a folder full of videos stays fast.
INFO_CACHE = {}


def _int(value):
    """ffprobe reports numbers as strings; keep only the usable ones."""
    return _number(value, int)


def _number(value, cast=float):
    try:
        return cast(str(value).strip())
    except (TypeError, ValueError):
        return None


def _stream_rotation(stream):
    """Display rotation in degrees, when ffprobe reports one."""
    tags = stream.get("tags") or {}
    rotation = _int(tags.get("rotate"))
    if rotation is not None:
        return rotation % 360
    for side in stream.get("side_data_list") or []:
        value = _int(side.get("rotation"))
        if value is not None:
            return value % 360
    return None


def ffprobe_info(path):
    """Everything ffprobe knows about a file, or None when it cannot tell.

    Returns the container bitrate/duration plus the first video and audio
    streams, so both the transcode decision and the details panel can use one
    probe instead of several small ones.
    """
    key = _stat_key(path)
    if key is None:
        return None
    cached = INFO_CACHE.get(path)
    if cached and cached[0] == key:
        return cached[1]

    ffprobe = shutil.which("ffprobe")
    info = None
    if ffprobe:
        try:
            # Binary is deliberate: ffprobe writes the tags it found (which
            # for a non-ASCII title can be UTF-8) and decoding with the
            # console's cp1252 would raise instead of just skipping.
            out = subprocess.run(
                [ffprobe, "-v", "error", "-print_format", "json",
                 "-show_format", "-show_streams", path],
                capture_output=True, timeout=60, check=False,
                creationflags=NO_WINDOW).stdout
            text = out.decode("utf-8", "replace")
            # ffprobe prints "null" for a stream it could not read at all, and
            # that is the same answer as no JSON at all
            info = ffprobe_summary(json.loads(text) or {} if text.strip()
                                   else {})
        except (OSError, subprocess.SubprocessError, ValueError):
            info = None
    # Kept large on purpose: probing a whole playlist must not evict the
    # entries an earlier probe already paid for, or every replay re-runs them.
    if len(INFO_CACHE) > 4096:
        INFO_CACHE.clear()
    INFO_CACHE[path] = (key, info)
    return info


# ffprobe reports the container as a long name or a comma list; the panel
# shows the short form instead.
CONTAINER_NAMES = {
    "mov": "MP4", "mp4": "MP4", "m4v": "MP4", "webm": "WebM",
    "matroska": "Matroska (MKV)", "ogg": "Ogg", "mp3": "MP3", "flac": "FLAC",
    "wav": "WAV", "avi": "AVI", "asf": "WMV/ASF", "aiff": "AIFF",
    "mpegts": "MPEG-TS", "dsf": "DSD",
}


def container_name(fmt):
    """Short container name from ffprobe's format tags."""
    name = (fmt.get("format_name") or "").split(",")[0].strip()
    if name in CONTAINER_NAMES:
        return CONTAINER_NAMES[name]
    return (fmt.get("format_long_name") or name or "").strip()


def ffprobe_summary(data):
    """Flatten ffprobe JSON into the fields the rest of the app needs."""
    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    # a cover picture embedded in an mp3/flac shows up as a video stream, and
    # reporting its "dimensions" for a song is never useful
    video = next((s for s in streams
                  if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")),
                 None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not fmt and not video and not audio:
        return None
    width = _int((video or {}).get("width"))
    height = _int((video or {}).get("height"))
    rotation = _stream_rotation(video) if video else None
    if rotation in (90, 270) and width and height:
        width, height = height, width
    frame_rate = None
    if video:
        for field in ("avg_frame_rate", "r_frame_rate"):
            value = str(video.get(field) or "")
            if "/" in value:
                num, _, den = value.partition("/")
                try:
                    num, den = float(num), float(den)
                    if den:
                        frame_rate = num / den
                        break
                except ValueError:
                    pass
    duration = _number(fmt.get("duration"))
    if duration is None and video:
        duration = _number(video.get("duration"))
    if duration is None and audio:
        duration = _number(audio.get("duration"))
    return {
        "container": container_name(fmt),
        "duration": int(duration) if duration is not None else None,
        "bit_rate": _int(fmt.get("bit_rate")),
        "video_codec": (video or {}).get("codec_name"),
        "width": width,
        "height": height,
        "rotation": rotation,
        "frame_rate": frame_rate,
        "video_bit_rate": _int((video or {}).get("bit_rate")),
        "audio_codec": (audio or {}).get("codec_name"),
        "channels": _int((audio or {}).get("channels")),
        "channel_layout": (audio or {}).get("channel_layout") or "",
        "sample_rate": _int((audio or {}).get("sample_rate")),
        "audio_bit_rate": _int((audio or {}).get("bit_rate")),
    }


def probe_codecs(path):
    """Return (video_codec, audio_codec) via ffprobe, cached per file."""
    info = ffprobe_info(path)
    if not info:
        return None, None
    return info.get("video_codec"), info.get("audio_codec")


def mp4_moov_at_front(path, scan_limit=64 * 1024 * 1024):
    """True when an MP4/MOV has its moov atom before the mdat.

    Files written without +faststart put moov at the end, and iOS then refuses
    to play them over HTTP until the whole file is downloaded.
    """
    try:
        with open(path, "rb") as f:
            offset = 0
            while offset < scan_limit:
                header = f.read(8)
                if len(header) < 8:
                    return True                  # truncated: do not guess
                size = int.from_bytes(header[0:4], "big")
                kind = header[4:8]
                if kind == b"moov":
                    return True
                if kind == b"mdat":
                    return False
                if size == 1:                    # 64-bit size follows
                    # the box's own 16-byte header is already read, so the
                    # rest of it is 8 bytes less than the size it declared
                    size = int.from_bytes(f.read(8), "big") - 8
                elif size == 0:                  # extends to end of file
                    return True                  # a box-sized moov is absent
                if size < 8:
                    return True                  # malformed, do not guess
                f.seek(size - 8, os.SEEK_CUR)
                offset += size
    except OSError:
        return True                              # cannot tell, assume fine
    return True                                  # no moov/mdat within the scan


def needs_transcode(path):
    """True when the browser is unlikely to decode this file natively."""
    video, audio = probe_codecs(path)
    if video is None:
        # ffprobe missing or failed: trust the extension only.
        ext = os.path.splitext(path)[1].lower()
        return ext not in WEB_SAFE_CONTAINERS
    ext = os.path.splitext(path)[1].lower()
    if ext not in WEB_SAFE_CONTAINERS:
        return True
    if video.lower() not in WEB_SAFE_VIDEO_CODECS:
        return True
    if audio and audio.lower() not in WEB_SAFE_AUDIO_CODECS:
        return True
    # MP4/MOV with the moov atom at the end: stream-copy with faststart so
    # every browser (iOS especially) can play it progressively.
    if ext in (".mp4", ".m4v", ".mov") and not mp4_moov_at_front(path):
        return True
    return False


CODEC_NAMES = {
    "h264": "H.264", "hevc": "HEVC", "vp8": "VP8", "vp9": "VP9", "av1": "AV1",
    "mpeg4": "MPEG-4", "mpeg2video": "MPEG-2", "theora": "Theora",
    "prores": "ProRes", "dnxhd": "DNxHD", "rawvideo": "Raw video",
    "aac": "AAC", "mp3": "MP3", "opus": "Opus", "vorbis": "Vorbis",
    "flac": "FLAC", "alac": "ALAC", "pcm_s16le": "PCM", "pcm_s24le": "PCM",
    "ac3": "Dolby Digital", "eac3": "Dolby Digital Plus", "dts": "DTS",
    "amr_nb": "AMR", "wmav2": "WMA",
}


def fmt_runtime(seconds):
    """75 -> 1:15, 3725 -> 1:02:05."""
    if not seconds or seconds < 0:
        return ""
    total = int(seconds)
    s, m, h = total % 60, total // 60 % 60, total // 3600
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


def fmt_bitrate(bps):
    if bps >= 1000000:
        return "%.1f Mbps" % (bps / 1000000.0)
    if bps >= 1000:
        return "%.0f kbps" % (bps / 1000.0)
    return "%d bps" % bps


def fmt_frame_rate(rate):
    return ("%.2f" % rate).rstrip("0").rstrip(".") + " fps"


def fmt_sample_rate(hz):
    return "%.4g kHz" % (hz / 1000.0)


def codec_name(name):
    return CODEC_NAMES.get((name or "").lower(), (name or "").upper())


def cached_duration(path):
    """A track's length when ffprobe has already read it, else None."""
    info = ffprobe_info(path)
    return (info or {}).get("duration")


def media_meta(path):
    """Details panel rows for a video or audio file."""
    info = ffprobe_info(path)
    if not info:
        return None
    rows = []
    if info["duration"]:
        rows.append(["Runtime", fmt_runtime(info["duration"])])
    if info["width"] and info["height"]:
        rows.append(["Dimensions", "%d × %d" % (info["width"], info["height"])])
    if info["video_codec"]:
        rows.append(["Video codec", codec_name(info["video_codec"])])
        if info["frame_rate"]:
            rows.append(["Frame rate", fmt_frame_rate(info["frame_rate"])])
    if info["audio_codec"]:
        rows.append(["Audio codec", codec_name(info["audio_codec"])])
        channels = info["channels"] or 0
        if channels:
            layout = info["channel_layout"]
            rows.append(["Channels", "%d%s" % (
                channels, " (%s)" % layout if layout else "")])
        if info["sample_rate"]:
            rows.append(["Sample rate", fmt_sample_rate(info["sample_rate"])])
    bitrate = info["bit_rate"] or info["video_bit_rate"] or info["audio_bit_rate"]
    if bitrate:
        rows.append(["Bitrate", fmt_bitrate(bitrate)])
    if info["container"]:
        rows.append(["Container", info["container"]])
    return {"rows": rows}
