"""ffmpeg transcodes for containers the browser cannot decode.

iOS/WKWebView and some players cannot read a fragmented stream written on
the fly, so conversions are written to a cache file with +faststart (moov at
the front) and served like any other file, with byte ranges. The player polls
?status=1 while the conversion runs.
"""
import hashlib
import os
import subprocess
import tempfile
import threading

from myftp.media import WEB_SAFE_AUDIO_CODECS, WEB_SAFE_VIDEO_CODECS, \
    probe_codecs
from myftp.state import LOG, NO_WINDOW

CONVERT_DIR = os.path.join(tempfile.gettempdir(), "myftp-converted")
CONVERT_CACHE_LIMIT = 8 * 1024 * 1024 * 1024  # keep 8 GB of converted files
CONVERT_LOCK = threading.Lock()
CONVERT_JOBS = {}          # source path -> {"thread", "error"}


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


def convert_command(src, tmp, ffmpeg):
    """Stream-copy when only the container is wrong, re-encode otherwise."""
    video_codec, audio_codec = probe_codecs(src)
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", src,
           "-map", "0:v:0", "-map", "0:a:0?"]
    if video_codec in WEB_SAFE_VIDEO_CODECS:
        cmd += ["-c:v", "copy"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
                "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p"]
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


def start_conversion(src, target, ffmpeg):
    """Start converting src to target in the background if not already."""
    with CONVERT_LOCK:
        job = CONVERT_JOBS.get(src)
        if job and job.get("thread") and job["thread"].is_alive():
            return False
    tmp = target + ".part"
    cmd = convert_command(src, tmp, ffmpeg)

    def worker(src=src, target=target, tmp=tmp, cmd=cmd):
        error = ""
        try:
            os.makedirs(CONVERT_DIR, exist_ok=True)
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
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
