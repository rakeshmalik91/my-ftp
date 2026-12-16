"""ffmpeg transcodes for containers the browser cannot decode.

iOS/WKWebView and some players cannot read a fragmented stream written on
the fly, so conversions are written to a cache file with +faststart (moov at
the front) and served like any other file, with byte ranges. The player polls
?status=1 while the conversion runs.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading

from myftp.media import WEB_SAFE_AUDIO_CODECS, WEB_SAFE_VIDEO_CODECS, \
    probe_codecs
from myftp.state import LOG, NO_WINDOW

CONVERT_DIR = os.path.join(tempfile.gettempdir(), "myftp-converted")
CONVERT_CACHE_LIMIT = 8 * 1024 * 1024 * 1024  # keep 8 GB of converted files
CONVERT_LOCK = threading.Lock()
CONVERT_JOBS = {}          # source path -> {"thread", "error"}

H264_ENCODER = "libx264"
# Hardware encoders per platform, most-preferred first. detect_h264_encoder
# 1-frame-probes each candidate, so an encoder the local ffmpeg/GPU cannot
# initialise is skipped harmlessly (VAAPI on Linux is intentionally absent:
# it needs an hwupload filter chain this code does not build yet).
if sys.platform == "darwin":
    GPU_ENCODERS = ("h264_videotoolbox", "h264_nvenc", "h264_qsv")
elif sys.platform == "win32":
    GPU_ENCODERS = ("h264_nvenc", "h264_qsv", "h264_amf")
else:                                   # Linux and everything else
    GPU_ENCODERS = ("h264_nvenc", "h264_qsv")


def h264_encoder_args(encoder):
    """FFmpeg video encoder arguments for the chosen H.264 encoder."""
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "fast", "-cq", "28",
                "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p"]
    if encoder == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "28",
                "-profile:v", "high", "-level", "4.1", "-pix_fmt", "nv12"]
    if encoder == "h264_amf":
        return ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp",
                "-qp_p", "28", "-qp_i", "28", "-profile:v", "high",
                "-level", "4.1", "-pix_fmt", "yuv420p"]
    if encoder == "h264_videotoolbox":
        # macOS hardware encoder: quality-based (-q:v), no preset/pix_fmt -
        # VideoToolbox negotiates its own pixel format from the input.
        return ["-c:v", "h264_videotoolbox", "-q:v", "65",
                "-profile:v", "high", "-level", "4.1"]
    return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
            "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p"]


def detect_h264_encoder(ffmpeg=None):
    """Detect available H.264 video encoder, preferring GPU over CPU.

    Checks ffmpeg for the platform GPU encoders (GPU_ENCODERS) and probes
    encoder initialization with a 1-frame dummy encode. Falls back to libx264.
    """
    global H264_ENCODER
    if not ffmpeg:
        ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        H264_ENCODER = "libx264"
        return H264_ENCODER

    try:
        proc = subprocess.run([ffmpeg, "-hide_banner", "-encoders"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=5, creationflags=NO_WINDOW)
        encoders_output = proc.stdout.decode("utf-8", "replace")
    except Exception:
        H264_ENCODER = "libx264"
        return H264_ENCODER

    for candidate in GPU_ENCODERS:
        if candidate not in encoders_output:
            continue
        try:
            probe_cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                         "-f", "lavfi", "-i", "color=c=black:s=256x256",
                         "-frames:v", "1"] + h264_encoder_args(candidate) + [
                         "-f", "null", "-"]
            res = subprocess.run(probe_cmd, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.PIPE, timeout=3,
                                 creationflags=NO_WINDOW)
            if res.returncode == 0:
                H264_ENCODER = candidate
                return candidate
        except Exception:
            continue

    H264_ENCODER = "libx264"
    return H264_ENCODER


def conversion_target(src):
    """Cache file name for a converted copy of src (stable per file version)."""
    try:
        st = os.stat(src)
    except OSError:
        return None
    key = "%s|%d|%d" % (os.path.abspath(src), st.st_mtime_ns, st.st_size)
    digest = hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()[:20]
    return os.path.join(CONVERT_DIR, digest + ".mp4")


def conversion_ready(target):
    try:
        return bool(target) and os.path.isfile(target) and os.path.getsize(target) > 0
    except OSError:
        return False


def conversion_progress(src, target):
    """Rough progress from the size of the partial file vs the original."""
    if conversion_ready(target):
        return 1.0
    try:
        partial = target + ".part"
        made = os.path.getsize(partial) if os.path.isfile(partial) else 0
        size = os.path.getsize(src)
    except OSError:
        return 0.0
    return min(0.99, made / max(1, size))


def convert_command(src, tmp, ffmpeg, encoder=None):
    """Stream-copy when only the container is wrong, re-encode otherwise."""
    video_codec, audio_codec = probe_codecs(src)
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", src,
           "-map", "0:v:0", "-map", "0:a:0?"]
    if video_codec in WEB_SAFE_VIDEO_CODECS:
        cmd += ["-c:v", "copy"]
    else:
        cmd += h264_encoder_args(encoder or H264_ENCODER)
    if audio_codec in WEB_SAFE_AUDIO_CODECS:
        cmd += ["-c:a", "copy"]
    else:
        cmd += ["-c:a", "aac", "-b:a", "160k", "-ar", "48000"]
    # +faststart puts the moov atom first, which is what players expect; the
    # format is explicit because the partial file does not end in .mp4.
    cmd += ["-movflags", "+faststart", "-f", "mp4", tmp]
    return cmd


def prune_convert_cache():
    """Delete the oldest converted files once the cache grows too big."""
    try:
        entries = []
        total = 0
        for name in os.listdir(CONVERT_DIR):
            path = os.path.join(CONVERT_DIR, name)
            try:
                st = os.stat(path)
            except OSError:
                continue
            entries.append((st.st_atime, st.st_size, path))
            total += st.st_size
        if total <= CONVERT_CACHE_LIMIT:
            return
        for _, size, path in sorted(entries)[:-3]:
            try:
                os.remove(path)
                total -= size
            except OSError:
                pass
            if total <= CONVERT_CACHE_LIMIT:
                break
    except OSError:
        return


def start_conversion(src, target, ffmpeg, encoder=None):
    """Start converting src to target in the background if not already."""
    with CONVERT_LOCK:
        job = CONVERT_JOBS.get(src)
        if job and job.get("thread") and job["thread"].is_alive():
            return False
    tmp = target + ".part"
    enc = encoder or H264_ENCODER
    cmd = convert_command(src, tmp, ffmpeg, encoder=enc)

    def worker(src=src, target=target, tmp=tmp, cmd=cmd, enc=enc):
        error = ""
        try:
            os.makedirs(CONVERT_DIR, exist_ok=True)
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE,
                                    creationflags=NO_WINDOW)
            _, err = proc.communicate()
            if proc.returncode != 0 and enc != "libx264":
                if LOG.handlers:
                    LOG.warning("Hardware transcode with %s failed for %s, falling back to libx264: %s",
                                enc, os.path.basename(src),
                                (err or b"").decode("utf-8", "replace").strip()[:200])
                if os.path.isfile(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                fallback_cmd = convert_command(src, tmp, ffmpeg, encoder="libx264")
                proc = subprocess.Popen(fallback_cmd, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.PIPE,
                                        creationflags=NO_WINDOW)
                _, err = proc.communicate()

            if proc.returncode == 0 and os.path.isfile(tmp):
                os.replace(tmp, target)
            elif os.path.isfile(tmp):
                os.remove(tmp)
            if proc.returncode != 0:
                error = (err or b"").decode("utf-8", "replace").strip()[:400]
        except OSError as exc:
            error = str(exc)
        with CONVERT_LOCK:
            CONVERT_JOBS[src]["error"] = error
        if error and LOG.handlers:
            LOG.error("conversion failed for %s: %s", os.path.basename(src),
                      error[:300])
        prune_convert_cache()

    with CONVERT_LOCK:
        CONVERT_JOBS[src] = {"thread": threading.Thread(target=worker,
                                                        daemon=True),
                             "error": ""}
        CONVERT_JOBS[src]["thread"].start()
    return True
