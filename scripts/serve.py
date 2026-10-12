#!/usr/bin/env python3
"""Serve any local folder over HTTP with in-browser previews.

Usage:
    python serve.py [FOLDER] [--port 8999]

Features:
    - Binds to 0.0.0.0 so phones/tablets/PCs on the same network can connect.
    - Directory listing with file sizes and media-type icons.
    - Images, videos, audio, PDFs and text files open directly in the browser.
    - Every request, warning and traceback is written to a daily rolling log
      (default logs/serve-debug.log next to this script; --log none disables it).

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version.  See LICENSE for details.

Copyright (C) 2026 rakeshmalik91
"""

import argparse
import hashlib
import html
import json
import logging
import mimetypes
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import traceback
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import TimedRotatingFileHandler

# All request/error diagnostics go here; the console stays clean.
LOG = logging.getLogger("my-ftp")
# layout:  <root>/scripts/serve.py  +  <root>/assets  +  <root>/static
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))          # scripts/
ROOT_DIR = os.path.dirname(SCRIPT_DIR)                          # project root
ASSETS_DIR = os.path.join(ROOT_DIR, "assets")
STATIC_DIR = os.path.join(ROOT_DIR, "static")
STATIC_URL = "/__static__/"
LOG_DIR = os.path.join(SCRIPT_DIR, "logs")
DEFAULT_LOG = os.path.join(LOG_DIR, "serve-debug.log")
VIEW_CONFIG = os.path.join(ASSETS_DIR, "view-config.json")
APP_ICON = os.path.join(ASSETS_DIR, "my-ftp.ico")
LOG_BACKUPS = 3  # days of logs kept
APP_VERSION = "1.0"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no console flash
SHARE_DIR_NAME = "SHARED"  # uploads land in <shared root>/SHARED/
UPLOAD_BASE = "/"         # every upload goes to <shared root>/SHARED/

SORT_COLUMNS = ("name", "size", "mtime")
SORT_ORDERS = ("asc", "desc")


def load_view_config():
    """Listing preferences remembered between sessions and shared by devices."""
    cfg = {"sort": "name", "order": "asc"}
    try:
        with open(VIEW_CONFIG, "r", encoding="utf-8") as f:
            stored = json.load(f)
        if stored.get("sort") in SORT_COLUMNS:
            cfg["sort"] = stored["sort"]
        if stored.get("order") in SORT_ORDERS:
            cfg["order"] = stored["order"]
    except (OSError, ValueError):
        pass
    return cfg


def save_view_config(cfg):
    try:
        with open(VIEW_CONFIG, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        return True
    except OSError:
        return False

# mimetypes misses some of these; module scripts need a JavaScript MIME type.
EXTRA_MIME = {
    ".mjs": "text/javascript",
    ".js": "text/javascript",
    ".css": "text/css",
    ".html": "text/html",
    ".svg": "image/svg+xml",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ico": "image/x-icon",
    ".wasm": "application/wasm",
}

# Awarding a comment here would be redundant: see setup_logging below.


def setup_logging(path):
    """Send every request line, warning and traceback to a daily rolling log.

    Logs roll at midnight and the last LOG_BACKUPS days are kept.
    """
    LOG.setLevel(logging.DEBUG)
    LOG.propagate = False
    for handler in list(LOG.handlers):
        LOG.removeHandler(handler)
        handler.close()
    handler = TimedRotatingFileHandler(path, when="midnight",
                                       backupCount=LOG_BACKUPS,
                                       encoding="utf-8")
    handler.suffix = "%Y-%m-%d"  # logs/serve-debug.log.2026-10-12
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)-7s %(message)s"))
    LOG.addHandler(handler)
    return path


def resolve_log_path(requested):
    """Use the asked-for path, falling back to the temp dir."""
    for candidate in (requested,
                      os.path.join(tempfile.gettempdir(), "my-ftp-debug.log")):
        try:
            parent = os.path.dirname(os.path.abspath(candidate))
            os.makedirs(parent, exist_ok=True)
            with open(candidate, "a", encoding="utf-8"):
                pass
            return candidate
        except OSError:
            continue
    return None

# Types the browser can render directly (served inline, never downloaded).
PREVIEWABLE = {
    # images
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp", ".ico", ".avif",
    # video
    ".mp4", ".webm", ".ogv", ".mov", ".m4v", ".mkv",
    # audio
    ".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac", ".opus",
    # documents
    ".pdf",
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp", ".ico", ".avif"}
VIDEO_EXTS = {".mp4", ".webm", ".ogv", ".mov", ".m4v", ".mkv", ".avi", ".flv",
              ".3gp", ".ts", ".m2ts", ".wmv", ".asf", ".rm", ".rmvb", ".vob"}
AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac", ".opus", ".wma",
              ".aiff", ".aif", ".alac", ".amr", ".mid", ".midi", ".ac3", ".dts"}

# Extensions that are text even though the content sniffing below might miss
# them (or that would be slow to sniff on huge files).
TEXT_EXT = {
    ".txt", ".text", ".md", ".markdown", ".rst", ".adoc", ".org", ".log",
    ".json", ".json5", ".jsonl", ".ndjson", ".xml", ".csv", ".tsv", ".psv",
    ".html", ".htm", ".xhtml", ".css", ".scss", ".sass", ".less",
    ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".vue", ".svelte",
    ".py", ".pyw", ".pyi", ".rb", ".pl", ".pm", ".php", ".java", ".kt",
    ".kts", ".scala", ".groovy", ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp",
    ".cs", ".go", ".rs", ".swift", ".m", ".mm", ".dart", ".lua", ".r", ".jl",
    ".ex", ".exs", ".erl", ".hs", ".ml", ".fs", ".fsx", ".vb", ".pas",
    ".sh", ".bash", ".zsh", ".fish", ".ps1", ".psm1", ".bat", ".cmd",
    ".sql", ".graphql", ".gql", ".proto", ".thrift", ".capnp",
    ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".properties",
    ".env", ".editorconfig", ".gitignore", ".gitattributes", ".gitmodules",
    ".dockerignore", ".makefile", ".mk", ".cmake", ".ninja", ".gradle",
    ".sbt", ".bazel", ".buck", ".gyp", ".tex", ".bib", ".cls", ".sty",
    ".srt", ".vtt", ".sub", ".ass", ".ssa", ".cue", ".m3u", ".m3u8", ".pls",
    ".nfo", ".diz", ".diff", ".patch", ".po", ".pot", ".strings", ".rc",
    ".manifest", ".csproj", ".vbproj", ".fsproj", ".sln", ".vcxproj",
    ".plist", ".desktop", ".service", ".timer", ".socket", ".reg", ".inf",
    ".url", ".torrent", ".metalink", ".ebuild", ".spec", ".dsc",
    ".http", ".rest", ".ipynb", ".rmd", ".qmd", ".tf", ".tfvars", ".hcl",
    ".avsc", ".fbs", ".star", ".bzl", ".just", ".envrc",
}

# Extensions that must never be sniffed as text.
BINARY_EXT = IMAGE_EXTS | VIDEO_EXTS | AUDIO_EXTS | {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods",
    ".odp", ".rtf", ".epub", ".mobi", ".azw3", ".zip", ".rar", ".7z", ".tar",
    ".gz", ".bz2", ".xz", ".zst", ".lz4", ".iso", ".img", ".dmg", ".cab",
    ".msi", ".exe", ".dll", ".so", ".dylib", ".bin", ".dat", ".db", ".sqlite",
    ".sqlite3", ".mdb", ".accdb", ".pyc", ".pyo", ".class", ".jar", ".war",
    ".o", ".obj", ".a", ".lib", ".wasm", ".ttf", ".otf", ".woff", ".woff2",
    ".eot", ".psd", ".ai", ".eps", ".indd", ".sketch", ".fig", ".blend",
    ".max", ".fbx", ".glb", ".gltf", ".stl", ".3ds", ".dae", ".mpq", ".pak",
    ".vcf", ".ics", ".p7s", ".asc", ".gpg", ".pgp", ".keystore", ".jks",
}

TEXT_CACHE = {}


def safe_upload_path(base, rel):
    """Join a client-supplied relative path onto base, staying inside base."""
    rel = urllib.parse.unquote(rel or "").replace("\\", "/")
    if not rel:
        return None
    parts = []
    for part in rel.split("/"):
        part = part.rstrip(" .")          # Windows dislikes trailing dots
        if not part or part in (".", ".."):
            return None
        if part[0] in "/\\" or ":" in part:
            return None
        if any(ch in part for ch in '<>|?*') or ord(part[0]) < 32:
            return None
        parts.append(part)
    dest = os.path.normpath(os.path.join(base, *parts))
    if not dest.startswith(base + os.sep):
        return None
    return dest


def _is_text_bytes(chunk):
    for encoding in ("utf-8", "cp1252"):
        try:
            text = chunk.decode(encoding)
        except UnicodeDecodeError:
            continue
        controls = sum(1 for ch in text
                       if ord(ch) < 32 and ch not in "\t\n\r\f\v")
        return controls <= len(text) // 20
    return False


def looks_like_text(path, size=512):
    """Sniff a file's first bytes, so any text file can be previewed."""
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        return False
    cached = TEXT_CACHE.get(path)
    if cached and cached[0] == key:
        return cached[1]
    try:
        with open(path, "rb") as f:
            chunk = f.read(size)
    except OSError:
        return False
    if not chunk:
        result = True                      # empty files read as text
    elif b"\x00" in chunk:
        result = False                     # a NUL byte means binary
    else:
        result = _is_text_bytes(chunk)
    if len(TEXT_CACHE) > 4096:
        TEXT_CACHE.clear()
    TEXT_CACHE[path] = (key, result)
    return result


def human_size(num):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024


def mime_of(path):
    ext = os.path.splitext(path)[1].lower()
    return EXTRA_MIME.get(ext) or mimetypes.guess_type(path)[0] or ""


# Windows shell metadata and other noise that is never worth browsing.
HIDDEN_NAMES = {"desktop.ini", "thumbs.db", "ehthumbs.db", "folder.htt",
                "pagefile.sys", "hiberfil.sys"}


def is_hidden_name(name):
    """True for dot files (and desktop.ini style system files)."""
    lowered = name.lower()
    return name.startswith(".") or lowered in HIDDEN_NAMES


SUBTITLE_EXTS = (".srt", ".vtt", ".ass", ".ssa", ".sub")

# Containers and codecs every browser can play; anything else is converted
# with ffmpeg before it reaches the page.
WEB_SAFE_CONTAINERS = {".mp4", ".m4v", ".webm", ".ogv", ".ogg", ".mov"}
WEB_SAFE_VIDEO_CODECS = {"h264", "vp8", "vp9", "av1", "theora"}
WEB_SAFE_AUDIO_CODECS = {"aac", "mp3", "opus", "vorbis", "flac", "pcm_s16le"}

PROBE_CACHE = {}


def probe_codecs(path):
    """Return (video_codec, audio_codec) via ffprobe, cached per file."""
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        return None, None
    cached = PROBE_CACHE.get(path)
    if cached and cached[0] == key:
        return cached[1], cached[2]
    video, audio = None, None
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            def probe(selector):
                return subprocess.run(
                    [ffprobe, "-v", "error", "-select_streams", selector,
                     "-show_entries", "stream=codec_name", "-of",
                     "csv=p=0", path],
                    capture_output=True, text=True, timeout=30, check=False,
                    creationflags=NO_WINDOW).stdout.strip().splitlines()

            first = probe("v:0")
            if first and first[0].strip():
                video = first[0].strip()
            first = probe("a:0")
            if first and first[0].strip():
                audio = first[0].strip()
        except (OSError, subprocess.SubprocessError):
            pass
    if len(PROBE_CACHE) > 256:
        PROBE_CACHE.clear()
    PROBE_CACHE[path] = (key, video, audio)
    return video, audio


def mp4_moov_at_front(path, scan_limit=32 * 1024 * 1024):
    """True when an MP4/MOV has its moov atom before the mdat.

    Files written without +faststart put moov at the end, and iOS then refuses
    to play them over HTTP until the whole file is downloaded.
    """
    try:
        with open(path, "rb") as f:
            header = f.read(16)
            if len(header) < 8:
                return True                      # cannot tell, assume fine
            if header[4:8] not in (b"ftyp", b"moov", b"free", b"skip",
                                   b"mdat", b"wide", b"styp"):
                return True                      # not an ISO-BMFF file
            size, kind = int.from_bytes(header[0:4], "big"), header[4:8]
            offset = 0
            while offset < scan_limit:
                if size == 1:                    # 64-bit size follows
                    ext = f.read(8)
                    size = int.from_bytes(ext[0:8], "big")
                    kind = f.read(4)
                    offset += 16
                elif size == 0:                  # extends to end of file
                    return False
                if kind == b"moov":
                    return True
                if kind == b"mdat":
                    return False
                if size < 8:
                    return True                  # malformed, do not guess
                f.seek(size - 8, os.SEEK_CUR)
                offset += size
                head = f.read(8)
                if len(head) < 8:
                    return True
                size, kind = int.from_bytes(head[0:4], "big"), head[4:8]
            return True
    except OSError:
        return True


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


SUBTITLE_EXTS = (".srt", ".vtt", ".ass", ".ssa", ".sub")
SUBTITLE_FOLDER_NAMES = ("subs", "sub", "subtitles")


def _match_in_folder(folder, base):
    """A subtitle inside folder whose name matches the video's basename."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return None
    for ext in SUBTITLE_EXTS:            # Movie.mkv -> Movie.srt
        for name in names:
            if name.lower() == base + ext:
                return name
    for name in names:                   # Movie.mkv -> Movie.en.srt
        lowered = name.lower()
        if not lowered.startswith(base + "."):
            continue
        if not lowered.endswith(SUBTITLE_EXTS):
            continue
        if is_hidden_name(name):
            continue
        return name
    return None


def _only_subtitle(folder):
    """The single subtitle file in a subs/ folder, or None when ambiguous."""
    try:
        names = [n for n in sorted(os.listdir(folder))
                 if n.lower().endswith(SUBTITLE_EXTS) and not is_hidden_name(n)]
    except OSError:
        return None
    return names[0] if len(names) == 1 else None


def find_subtitle(video_path):
    """Find a subtitle next to the video, or in a sibling subs/ / sub/ folder.

    Returns a path relative to the video's folder, e.g. `subs/Movie.en.srt`.
    """
    folder = os.path.dirname(video_path)
    base = os.path.splitext(os.path.basename(video_path))[0].lower()

    found = _match_in_folder(folder, base)
    if found:
        return found
    for name in SUBTITLE_FOLDER_NAMES:
        sub_dir = os.path.join(folder, name)
        if not os.path.isdir(sub_dir):
            continue
        found = _match_in_folder(sub_dir, base) or _only_subtitle(sub_dir)
        if found:
            return "%s/%s" % (name, found)
    return None


def section_buttons(active=""):
    """About / Logs / Share buttons shown at the top right of every page.

    About and Logs open in an in-page dialog; the full pages are still
    reachable at ?about and ?logs.
    """
    parts = []
    for key, label in (("about", "\u2139 About"), ("logs", "\U0001F4DC Logs")):
        cls = "btn active" if key == active else "btn"
        parts.append(f'<button class="{cls}" id="{key}-btn" type="button" '
                     f'aria-current="{"page" if key == active else "false"}">'
                     f'{label}</button>')
    parts.append('<button class="btn" id="share-btn" type="button" '
                 'title="Upload files or a folder to this folder\'s SHARED '
                 'directory">\U0001F4E4 Share</button>')
    return "\n  ".join(parts)


def file_kind(name, path=None):
    ext = os.path.splitext(name)[1].lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext == ".pdf":
        return "pdf"
    if ext in TEXT_EXT:
        return "text"
    if ext in BINARY_EXT:
        return "download"
    # unknown extension: decide from the file's contents
    if path and looks_like_text(path):
        return "text"
    if ext in PREVIEWABLE:
        return "file"
    return "download"


def link_for(rel_path, trailing_slash=False):
    """Build a URL path from a decoded relative path, escaping each segment once."""
    if rel_path in (".", ""):
        return "/"
    parts = [urllib.parse.quote(p) for p in rel_path.split(os.sep) if p]
    url = "/" + "/".join(parts)
    return url + "/" if trailing_slash else url


def parse_range(header, size):
    """Parse a single-range 'Range' header. Returns (start, end) or None."""
    header = header.strip()
    if not header.startswith("bytes="):
        return None
    spec = header[6:].split(",")[0].strip()
    if "-" not in spec:
        return None
    first, _, last = spec.partition("-")
    if first == "":  # suffix range: last N bytes
        try:
            length = int(last)
        except ValueError:
            return None
        if length <= 0:
            return None
        return max(0, size - length), size - 1
    try:
        start = int(first)
        end = int(last) if last else size - 1
    except ValueError:
        return None
    if start >= size:
        return None
    return start, min(end, size - 1)


# ---- ffmpeg transcode (browsers cannot decode some containers) ------
# iOS/WKWebView and some players cannot read a fragmented stream written on
# the fly, so conversions are written to a cache file with +faststart (moov at
# the front) and served like any other file, with byte ranges. The player polls
# ?status=1 while the conversion runs.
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


class Handler(BaseHTTPRequestHandler):
    root = os.getcwd()
    server_version = "FolderServer/1.0"

    # ---- helpers -------------------------------------------------------
    def resolve(self, url_path):
        """Map a URL path to a filesystem path inside self.root, or None."""
        path = urllib.parse.unquote(urllib.parse.urlsplit(url_path).path)
        path = path.lstrip("/")
        if not path:
            path = "."
        full = os.path.normpath(os.path.join(self.root, path))
        # Prevent directory traversal outside the shared root.
        if full != self.root and not full.startswith(self.root + os.sep):
            return None
        return full

    def send_error(self, code, message=None, explain=None):
        body = f"{code} - {html.escape(message or self.responses[code][0])}".encode()
        self.send_response(code, message)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path, inline=None, cache=None, download_name=None):
        ctype = EXTRA_MIME.get(os.path.splitext(path)[1].lower())
        ctype = ctype or mimetypes.guess_type(path)[0]
        ctype = ctype or "application/octet-stream"
        ext = os.path.splitext(path)[1].lower()
        if inline is None:
            inline = ext in PREVIEWABLE
        # Let the browser render it instead of downloading it.
        disp = "inline" if inline else "attachment"
        filename = download_name or os.path.basename(path)
        try:
            size = os.path.getsize(path)
            start, end = 0, size - 1
            status = 200
            extra = {}
            range_header = self.headers.get("Range")
            if range_header:
                parsed = parse_range(range_header, size)
                if parsed is None:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                start, end = parsed
                status = 206
                extra = {"Content-Range": f"bytes {start}-{end}/{size}"}
            length = end - start + 1
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            if cache:
                self.send_header("Cache-Control", cache)
            for key, value in extra.items():
                self.send_header(key, value)
            self.send_header(
                "Content-Disposition",
                f'{disp}; filename="{filename}"',
            )
            self.end_headers()
            if self.command == "HEAD":
                return
            with open(path, "rb") as f:
                f.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = f.read(min(1024 * 256, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except OSError:
            self.send_error(404, "File not found")

    # ---- listing page --------------------------------------------------
    def sort_state(self):
        """Sort state: an explicit ?sort=/?order= in the URL wins and is
        remembered, otherwise the last stored choice is used."""
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        requested_sort = (query.get("sort") or [None])[0]
        requested_order = (query.get("order") or [None])[0]
        stored = load_view_config()
        sort_key = requested_sort if requested_sort in SORT_COLUMNS else stored["sort"]
        order = (requested_order if requested_order in SORT_ORDERS
                 else stored["order"])
        if sort_key != stored["sort"] or order != stored["order"]:
            save_view_config({"sort": sort_key, "order": order})
        return sort_key, order

    def send_listing(self, dir_path, url_path):
        rel = os.path.relpath(dir_path, self.root)
        entries = []
        try:
            items = os.listdir(dir_path)
        except OSError:
            return self.send_error(403, "Permission denied")

        dirs = [i for i in items if os.path.isdir(os.path.join(dir_path, i))]
        files = [i for i in items if not os.path.isdir(os.path.join(dir_path, i))]

        # Windows folder metadata and dot files are never interesting here.
        dirs = [i for i in dirs if not is_hidden_name(i)]
        files = [i for i in files if not is_hidden_name(i)]

        sort_key, order = self.sort_state()
        stats = {}
        for name in dirs + files:
            try:
                stats[name] = (os.path.getsize(os.path.join(dir_path, name)),
                               os.path.getmtime(os.path.join(dir_path, name)))
            except OSError:
                stats[name] = (0, 0)

        def sort_key_fn(name):
            if sort_key == "size":
                return (stats[name][0], name.lower())
            if sort_key == "mtime":
                return (stats[name][1], name.lower())
            return (name.lower(),)

        # directories stay above files either way
        dirs.sort(key=sort_key_fn, reverse=(order == "desc"))
        files.sort(key=sort_key_fn, reverse=(order == "desc"))

        qs = "?sort=%s&order=%s" % (sort_key, order)

        def column(key, label):
            next_order = "asc" if (sort_key != key or order == "desc") else "desc"
            arrow = (" \u25B2" if order == "asc" else " \u25BC") if sort_key == key else ""
            return (f'<th class="sortable"><a href="?sort={key}&order={next_order}"'
                    f'>{label}{arrow}</a></th>')

        head = (f'<tr><th></th>{column("name", "Name")}'
                f'{column("size", "Size")}{column("mtime", "Modified")}</tr>')

        if url_path != "/":
            up = link_for(os.path.relpath(os.path.dirname(dir_path), self.root),
                         trailing_slash=True)
            entries.append(f'<tr><td></td><td><a href="{up}{qs}">.. (up)</a></td>'
                           '<td></td><td></td></tr>')
        for name in dirs:
            q = link_for(os.path.relpath(os.path.join(dir_path, name), self.root),
                        trailing_slash=True)
            mtime = datetime.fromtimestamp(stats[name][1]).strftime("%Y-%m-%d %H:%M")
            entries.append(
                f'<tr><td class="icon">\U0001F4C1</td><td class="name">'
                f'<a href="{q}{qs}">{html.escape(name)}</a></td>'
                f'<td></td><td>{mtime}</td></tr>')

        for name in files:
            try:
                size = human_size(stats[name][0])
                mtime = datetime.fromtimestamp(stats[name][1]).strftime("%Y-%m-%d %H:%M")
            except (OSError, OverflowError, ValueError):
                size, mtime = "?", "?"
            q = link_for(os.path.relpath(os.path.join(dir_path, name), self.root))
            icon = {"image": "\U0001F5BC", "video": "\U0001F3AC", "audio": "\U0001F3B5",
                    "pdf": "\U0001F4D8", "text": "\U0001F4C4",
                    "file": "\U0001F4C4", "download": "\U0001F4E6"}[
                        file_kind(name, os.path.join(dir_path, name))]
            entries.append(
                f'<tr><td class="icon">{icon}</td><td class="name">'
                f'<a href="{q}{qs}">{html.escape(name)}</a></td>'
                f'<td class="size">{size}</td><td>{mtime}</td></tr>')

        display = "/" if rel == "." else "/" + rel.replace(os.sep, "/")
        page = PAGE_TEMPLATE.replace("%%PATH%%", html.escape(display))
        page = page.replace("%%HEAD%%", head)
        page = page.replace("%%ROWS%%", "\n".join(entries))
        page = page.replace("%%TITLE%%", "myFTP - " + html.escape(display))
        page = page.replace("%%ACTIONS%%", section_buttons())
        page = page.replace("%%UPLOAD%%", UPLOAD_BASE)
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---- viewer page ---------------------------------------------------
    def send_viewer(self, rel_path):
        q = link_for(rel_path)
        raw = q + "?raw=1"
        full = os.path.join(self.root, rel_path)
        kind = file_kind(rel_path, full)
        media = ""
        if kind == "image":
            media = f'<img src="{q}?raw=1" alt="">'
        elif kind == "video":
            subtitle = find_subtitle(full)
            sub_url = (link_for(os.path.relpath(
                os.path.join(os.path.dirname(full), subtitle), self.root))
                + "?raw=1") if subtitle else ""
            # HEVC, mkv, avi, wmv... are played through ffmpeg instead of
            # relying on the browser (which usually cannot decode them).
            convert = needs_transcode(full) and shutil.which("ffmpeg") is not None
            src = f"{q}?raw=1&transcode=1" if convert else f"{q}?raw=1"
            media = VIDEO_TEMPLATE.replace("%%SRC%%", json.dumps(src))
            media = media.replace("%%SUBS%%", json.dumps(sub_url))
            media = media.replace("%%TRANSCODE%%",
                                  json.dumps(f"{q}?raw=1&transcode=1"))
            media = media.replace("%%NATIVE%%", json.dumps(f"{q}?raw=1"))
            media = media.replace("%%CONVERTED%%",
                                  "true" if convert else "false")
        elif kind == "audio":
            media = (f'<audio controls preload="metadata">'
                     f'<source src="{q}?raw=1"></audio>')
        elif kind == "pdf":
            # Rendered in-page with PDF.js (static/pdf-viewer.js). Phones and
            # tablets only paint page 1 of an <iframe>, and the native viewer
            # has no controls we can style, so we draw it ourselves.
            media = PDF_TEMPLATE.replace("%%PDFURL%%", json.dumps(f"{q}?raw=1"))
        elif kind == "text":
            media = f'<iframe class="text" src="{q}?raw=1"></iframe>'
        else:
            media = (f'<p>No preview for this file type.</p>'
                     f'<a class="btn" href="{raw}" download>Download</a>')

        up = link_for(
            os.path.relpath(os.path.dirname(os.path.join(self.root, rel_path)),
                            self.root), trailing_slash=True)
        open_btn = (f'<a class="btn" href="{raw}" target="_blank" rel="noopener">'
                    f'Open</a>' if kind == "pdf" else "")
        page = (VIEWER_TEMPLATE
                .replace("%%MEDIA%%", media)
                .replace("%%NAME%%", html.escape(rel_path))
                .replace("%%HREF%%", q)
                .replace("%%OPEN%%", open_btn)
                .replace("%%UP%%", up)
                .replace("%%ACTIONS%%", section_buttons())
                .replace("%%UPLOAD%%", UPLOAD_BASE)
                .replace("%%VCLASS%%",
                         " pdfview" if kind == "pdf"
                         else (" videoview" if kind == "video" else ""))
                .replace("%%BODYCLASS%%",
                         "pdf" if kind == "pdf"
                         else ("video" if kind == "video" else "")))
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---- static assets (PDF.js viewer) ---------------------------------
    def send_static(self, rel_path):
        rel_path = urllib.parse.unquote(rel_path).strip("/\\")
        full = os.path.normpath(os.path.join(STATIC_DIR, rel_path))
        if not full.startswith(STATIC_DIR + os.sep):
            return self.send_error(403, "Forbidden")
        if not os.path.isfile(full):
            return self.send_error(404, "Not found")
        return self.send_file(full, inline=True, cache="no-cache")

    # ---- about and debug logs ------------------------------------------
    def log_files(self):
        try:
            names = [n for n in os.listdir(LOG_DIR)
                     if os.path.isfile(os.path.join(LOG_DIR, n))
                     and n != ".gitkeep"]
        except OSError:
            return []
        entries = []
        for name in names:
            path = os.path.join(LOG_DIR, name)
            try:
                entries.append((name, os.path.getsize(path),
                                os.path.getmtime(path)))
            except OSError:
                continue
        entries.sort(key=lambda item: item[2], reverse=True)
        return entries

    def send_about(self, as_json=False):
        info = {
            "app": "myFTP",
            "version": APP_VERSION,
            "serving": self.root,
            "address": "http://%s:%d/" % (self.request_host(),
                                          self.server_port()),
            "python": sys.version.split()[0],
        }
        if as_json:
            return self.send_json(200, info)
        rows = [
            ("Version", info["version"]),
            ("Serving", info["serving"]),
            ("Address", info["address"]),
            ("Python", info["python"]),
            ("Interface", "standard library; PDF.js under static/"),
        ]
        items = "\n".join(
            f'<tr><th>{html.escape(k)}</th><td>{html.escape(str(v))}</td></tr>'
            for k, v in rows)
        page = (ABOUT_TEMPLATE
                .replace("%%BODY%%", items)
                .replace("%%ACTIONS%%", section_buttons("about"))
                .replace("%%UPLOAD%%", "/")
                .replace("%%NAME%%", "About"))
        return self.send_html(page, "myFTP - About")

    def send_logs(self, name=None, raw=False, download=False, files=False):
        if files:
            return self.send_json(200, {"files": [
                {"name": f, "size": s,
                 "modified": datetime.fromtimestamp(m).strftime("%Y-%m-%d %H:%M")}
                for f, s, m in self.log_files()]})
        if raw and name:
            path = self.resolve_log_file(name)
            if not path:
                return self.send_error(404, "No such log file")
            if download:
                return self.send_file(path, inline=False,
                                      cache="no-store")
            return self.send_file(path, inline=True, cache="no-store")

        entries = self.log_files()
        # An unknown or empty name just falls back to the newest log file.
        selected = (name if self.resolve_log_file(name)
                    else (entries[0][0] if entries else ""))
        links = []
        for fname, size, mtime in entries:
            stamp = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
            current = " class='current'" if fname == selected else ""
            links.append(f"<li{current}><a href=\"?logs={urllib.parse.quote(fname)}\">"
                         f"{html.escape(fname)}</a>"
                         f"<span class='meta'>{human_size(size)} &middot; {stamp}"
                         f"</span></li>")
        if not links:
            links.append("<li class='empty'>No log files yet - start the server "
                         "and reload.</li>")
        page = (LOGS_TEMPLATE
                .replace("%%FILES%%", "\n".join(links))
                .replace("%%NAME%%", html.escape(urllib.parse.quote(selected)))
                .replace("%%SELECTED%%", html.escape(selected or "no log file"))
                .replace("%%ACTIONS%%", section_buttons("logs"))
                .replace("%%UPLOAD%%", "/"))
        return self.send_html(page, "myFTP - Debug logs")

    def resolve_log_file(self, name):
        if not name or name != os.path.basename(name):
            return None
        full = os.path.join(LOG_DIR, name)
        if os.path.isfile(full):
            return full
        return None

    def send_transcode(self, path, query):
        """Hand out a browser-playable copy of a file the browser cannot read."""
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return self.send_json(501, {
                "error": "ffmpeg was not found on PATH, so this file cannot be "
                         "converted. Install ffmpeg or play another file."})
        target = conversion_target(path)
        if not target:
            return self.send_json(404, {"error": "file not found"})

        if conversion_ready(target):
            if (query.get("status") or [""])[0] == "1":
                return self.send_json(200, {"status": "ready"})
            # The converted copy is a normal MP4 with byte ranges, so it plays
            # and seeks like any local file (Safari/iOS included).
            if LOG.handlers:
                LOG.info("serving converted copy of %s",
                         os.path.basename(path))
            return self.send_file(target, download_name=os.path.basename(path))

        # not ready: make sure a conversion is running (idempotent)
        start_conversion(path, target, ffmpeg)

        with CONVERT_LOCK:
            error = CONVERT_JOBS.get(path, {}).get("error") or ""
        if error:
            return self.send_json(500, {
                "status": "error",
                "error": "ffmpeg could not convert this file: %s" % error[:200]})

        if LOG.handlers and (query.get("status") or [""])[0] != "quiet":
            LOG.info("converting %s for playback", os.path.basename(path))
        return self.send_json(202, {
            "status": "preparing",
            "progress": round(conversion_progress(path, target), 4)})

    def request_host(self):
        host = self.headers.get("Host") or "127.0.0.1"
        return host.split(":")[0]

    def server_port(self):
        return self.server.server_address[1]

    def send_html(self, page, title):
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---- routing -------------------------------------------------------
    def _do_get(self):
        url_path = urllib.parse.urlsplit(self.path).path
        if url_path == STATIC_URL or url_path.startswith(STATIC_URL):
            return self.send_static(url_path[len(STATIC_URL):])

        # ?about=1 and ?logs[=name][&raw=1] are served from anywhere, so they
        # cannot collide with a real file or folder name.
        # ?about and ?logs work anywhere and accept an empty value, so they
        # cannot collide with a real file or folder name.
        flags = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query,
                                      keep_blank_values=True)
        if "about" in flags:
            return self.send_about(
                as_json=bool((flags.get("json") or [""])[0]))
        if "logs" in flags:
            return self.send_logs(
                (flags.get("logs") or [""])[0],
                raw=bool((flags.get("raw") or [""])[0]),
                download=bool((flags.get("download") or [""])[0]),
                files=bool((flags.get("files") or [""])[0]))

        full = self.resolve(self.path)
        if full is None:
            return self.send_error(403, "Forbidden")
        if self.path.rstrip("/").endswith("/favicon.ico") or \
                os.path.basename(url_path).lower() == "my-ftp.ico":
            # Browsers ask for a favicon, and the pages use it as their logo.
            icon = APP_ICON
            if os.path.isfile(icon):
                return self.send_file(icon)
        if os.path.isdir(full):
            url_path = urllib.parse.urlsplit(self.path).path
            if not url_path.endswith("/"):
                self.send_response(302)
                self.send_header("Location", link_for(
                    os.path.relpath(full, self.root), trailing_slash=True))
                self.end_headers()
                return
            return self.send_listing(full, url_path)
        if not os.path.isfile(full):
            return self.send_error(404, "Not found")

        # ?raw=1 serves the file itself (used inside the viewer page).
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        if query.get("raw"):
            if query.get("transcode"):
                return self.send_transcode(full, query)
            return self.send_file(full)

        # PDFs render in-page with PDF.js on every device, so no client gets
        # redirected away to the native viewer.
        rel = os.path.relpath(full, self.root)
        return self.send_viewer(rel)

    # ---- debug logging -------------------------------------------------
    def log_request(self, code="-", size="-"):
        if not LOG.handlers:
            return
        LOG.info('%s "%s" %s %s ua=%s',
                 self.address_string(), self.requestline, code, size,
                 self.headers.get("User-Agent", "-") or "-")

    def log_error(self, fmt, *args):
        if not LOG.handlers:
            return
        LOG.warning(fmt % args)

    def log_message(self, fmt, *args):
        if not LOG.handlers:
            return
        LOG.info(fmt % args)

    def handle_uncaught(self, scope):
        if LOG.handlers:
            LOG.error("Unhandled error while serving %s\n%s",
                      scope, traceback.format_exc())

    def do_GET(self):
        try:
            self._do_get()
        except Exception:
            self.handle_uncaught(self.path)
            raise

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        try:
            self._do_post()
        except Exception:
            self.handle_uncaught(self.path)
            self.send_json(500, {"error": "internal error"})

    def send_json(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _do_post(self):
        """Upload a file to <shared root>/SHARED/<relative path>.

        The destination is always the SHARED folder of the folder being
        served, no matter which folder the upload was started from.
        """
        split = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(split.query)
        if not (query.get("share") or [""])[0]:
            return self.send_json(400, {"error": "missing ?share=<path>"})

        share_dir = os.path.normpath(os.path.join(self.root, SHARE_DIR_NAME))
        if not share_dir.startswith(self.root + os.sep):
            return self.send_json(403, {"error": "forbidden"})

        dest = safe_upload_path(share_dir, (query.get("share") or [""])[0])
        if dest is None:
            return self.send_json(400, {"error": "invalid file name"})
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
        except OSError as exc:
            return self.send_json(500, {"error": "cannot create folder: %s" % exc})

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.send_json(400, {"error": "bad Content-Length"})
        if length <= 0:
            return self.send_json(400, {"error": "empty upload"})

        written = 0
        try:
            with open(dest, "wb") as f:
                while written < length:
                    chunk = self.rfile.read(min(256 * 1024, length - written))
                    if not chunk:
                        break
                    f.write(chunk)
                    written += len(chunk)
        except OSError as exc:
            return self.send_json(500, {"error": "cannot write file: %s" % exc})

        if written != length:
            try:
                os.remove(dest)
            except OSError:
                pass
            return self.send_json(400, {"error": "incomplete upload"})

        rel = os.path.relpath(dest, self.root).replace(os.sep, "/")
        self.send_json(200, {"ok": True, "path": rel, "size": written})


ABOUT_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="/my-ftp.ico">
<title>myFTP - About</title>
<style>
:root{--bg:#0f1115;--card:#171a21;--fg:#e6e6e6;--muted:#8b93a3;--link:#6cb6ff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
     font:15px/1.5 system-ui,Segoe UI,Roboto,Helvetica,Arial,sans-serif}
 .topbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;
         padding:8px 14px;background:#171a21;border-bottom:1px solid #262b36}
 .topbar .brand{display:flex;align-items:center;gap:8px;color:#e6e6e6;
                text-decoration:none;white-space:nowrap}
 .topbar .brand:hover{text-decoration:none}
 .topbar .brand .logo{width:22px;height:22px;display:block;border-radius:5px}
 .topbar .wordmark{font-weight:700;font-size:15px;letter-spacing:.4px}
 .topbar .title{font-weight:600;word-break:break-all;flex:1 1 160px;min-width:0}
 .btn{color:var(--link);text-decoration:none;border:1px solid #2b3240;
       padding:4px 10px;border-radius:6px;font-size:13px;white-space:nowrap;
       background:#1d222c}
 .btn:hover{background:#252b37;text-decoration:none}
 .btn.active{color:#fff;background:#2563eb;border-color:#2563eb}
main{max-width:720px;margin:0 auto;padding:20px 16px 60px}
.card{background:var(--card);border:1px solid #262b36;border-radius:12px;
      padding:22px}
.card h1{margin:0 0 2px;font-size:22px}
.card h2{margin:22px 0 8px;font-size:13px;text-transform:uppercase;
         letter-spacing:.6px;color:var(--muted)}
.card p{margin:6px 0;color:#cbd5e1}
.card .small{color:var(--muted);font-size:13px}
table.info{width:100%;border-collapse:collapse}
table.info th{text-align:left;color:var(--muted);font-weight:500;padding:5px 8px 5px 0;
              white-space:nowrap;vertical-align:top;width:110px}
table.info td{padding:5px 0;word-break:break-all}
</style>
</head>
<body>
<header class="topbar">
 <a class="brand" href="/" title="Home">
  <img class="logo" src="/my-ftp.ico" alt="myFTP">
  <span class="wordmark">myFTP</span>
 </a>
 <span class="title">About</span>
 <span style="flex:1 1 auto"></span>
 %%ACTIONS%%
 <a class="btn" href="/" title="Home">\U0001F3E0 Home</a>
</header>
<main>
<div class="card">
 <h1>myFTP</h1>
 <p class="small">Serve any local folder over HTTP with in-browser previews.</p>

 <p><b>&copy; Rakesh 2026</b></p>
 <p>Co-authored by: Stepfun Step 5</p>

 <h2>Build</h2>
 <table class="info">
 %%BODY%%
 </table>

 <h2>Licence</h2>
 <p class="small">This program is free software: you can redistribute it and/or
 modify it under the terms of the GNU General Public License as published by
 the Free Software Foundation, either version 3 of the License, or (at your
 option) any later version. See the <code>LICENSE</code> file in the
 repository.</p>
</div>
</main>
</body>
</html>
"""

LOGS_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="/my-ftp.ico">
<title>myFTP - Debug logs</title>
<style>
:root{--bg:#0f1115;--card:#171a21;--fg:#e6e6e6;--muted:#8b93a3;--link:#6cb6ff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
     font:15px/1.5 system-ui,Segoe UI,Roboto,Helvetica,Arial,sans-serif}
 .topbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;
         padding:8px 14px;background:#171a21;border-bottom:1px solid #262b36}
 .topbar .brand{display:flex;align-items:center;gap:8px;color:#e6e6e6;
                text-decoration:none;white-space:nowrap}
 .topbar .brand:hover{text-decoration:none}
 .topbar .brand .logo{width:22px;height:22px;display:block;border-radius:5px}
 .topbar .wordmark{font-weight:700;font-size:15px;letter-spacing:.4px}
 .topbar .title{font-weight:600;word-break:break-all;flex:1 1 160px;min-width:0}
 .btn{color:var(--link);text-decoration:none;border:1px solid #2b3240;
       padding:4px 10px;border-radius:6px;font-size:13px;white-space:nowrap;
       background:#1d222c}
 .btn:hover{background:#252b37;text-decoration:none}
 .btn.active{color:#fff;background:#2563eb;border-color:#2563eb}
main{max-width:1100px;margin:0 auto;padding:20px 16px 40px}
.layout{display:flex;gap:16px;align-items:flex-start;flex-wrap:wrap}
.files{flex:0 0 300px;background:var(--card);border:1px solid #262b36;
       border-radius:12px;overflow:hidden}
.files h2{margin:0;padding:10px 14px;font-size:12px;letter-spacing:.6px;
          text-transform:uppercase;color:var(--muted);
          border-bottom:1px solid #262b36}
.files ul{list-style:none;margin:0;padding:6px}
.files li{margin:0}
.files li a{display:block;padding:7px 10px;border-radius:6px;color:var(--link);
            text-decoration:none;word-break:break-all;font-size:14px}
.files li a:hover{background:#1d222c}
.files li.current a{background:#2563eb;color:#fff}
.files li .meta{display:block;color:var(--muted);font-size:12px;padding:0 10px 7px}
.files li.current .meta{color:#dbeafe;padding-left:10px}
.files li.empty{color:var(--muted);padding:10px;font-size:14px}
.viewer{flex:1 1 420px;min-width:0;background:var(--card);
        border:1px solid #262b36;border-radius:12px;overflow:hidden}
.viewer .bar{display:flex;gap:8px;align-items:center;padding:8px 12px;
             border-bottom:1px solid #262b36;flex-wrap:wrap}
.viewer .name{font-weight:600;word-break:break-all;flex:1 1 160px;font-size:14px}
pre#logbox{margin:0;padding:12px;max-height:65vh;overflow:auto;
           font:12px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;
           white-space:pre-wrap;word-break:break-word;color:#cbd5e1}
</style>
</head>
<body>
<header class="topbar">
 <a class="brand" href="/" title="Home">
  <img class="logo" src="/my-ftp.ico" alt="myFTP">
  <span class="wordmark">myFTP</span>
 </a>
 <span class="title">Debug logs</span>
 <span style="flex:1 1 auto"></span>
 %%ACTIONS%%
 <a class="btn" href="/" title="Home">\U0001F3E0 Home</a>
</header>
<main>
<div class="layout">
 <div class="files">
  <h2>Log files</h2>
  <ul>
  %%FILES%%
  </ul>
 </div>
 <div class="viewer">
  <div class="bar">
   <span class="name">%%SELECTED%%</span>
   <a class="btn" id="refresh" href="?logs=%%NAME%%">Refresh</a>
   <a class="btn" href="?logs=%%NAME%%&raw=1" target="_blank" rel="noopener">Raw</a>
   <a class="btn" href="?logs=%%NAME%%&raw=1&download=1">Download</a>
  </div>
  <pre id="logbox">Loading...</pre>
 </div>
</div>
</main>
<script>
(function () {
  var box = document.getElementById("logbox");
  var url = "?logs=" + encodeURIComponent("%%NAME%%") + "&raw=1";
  var empty = !url || url.indexOf("logs=&") !== -1;
  if (empty) { box.textContent = "No log file selected."; return; }
  async function load() {
    try {
      var res = await fetch(url, { cache: "no-store" });
      var text = await res.text();
      var atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 40;
      box.textContent = text || "(empty)";
      if (atBottom) box.scrollTop = box.scrollHeight;
    } catch (err) {
      box.textContent = "Could not load the log: " + err;
    }
  }
  load();
  setInterval(load, 5000);
  var refresh = document.getElementById("refresh");
  if (refresh) refresh.addEventListener("click", function (e) { e.preventDefault(); load(); });
})();
</script>
</body>
</html>
"""

PAGE_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="/my-ftp.ico">
<title>%%TITLE%%</title>
<style>
:root{--bg:#0f1115;--card:#171a21;--fg:#e6e6e6;--muted:#8b93a3;--link:#6cb6ff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
     font:15px/1.5 system-ui,Segoe UI,Roboto,Helvetica,Arial,sans-serif}
 .topbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;
         padding:8px 14px;background:#171a21;border-bottom:1px solid #262b36}
 .topbar .brand{display:flex;align-items:center;gap:8px;color:#e6e6e6;
                text-decoration:none;white-space:nowrap}
 .topbar .brand:hover{text-decoration:none}
 .topbar .brand .logo{width:22px;height:22px;display:block;border-radius:5px}
 .topbar .wordmark{font-weight:700;font-size:15px;letter-spacing:.4px}
 .topbar .title{font-weight:600;word-break:break-all;flex:1 1 200px;
                min-width:0}
 .topbar .spacer{flex:1 1 auto}
 .btn{color:var(--link);text-decoration:none;border:1px solid #2b3240;
       padding:4px 10px;border-radius:6px;font-size:13px;white-space:nowrap;
       background:#1d222c}
 .btn:hover{background:#252b37;text-decoration:none}
main{max-width:900px;margin:0 auto;padding:16px 16px 60px}
table{width:100%;border-collapse:collapse;background:var(--card);
      border:1px solid #262b36;border-radius:10px;overflow:hidden}
td,th{padding:8px 10px;border-bottom:1px solid #22262f;text-align:left}
tr:last-child td{border-bottom:none}
a{color:var(--link);text-decoration:none}
a:hover{text-decoration:underline}
.name{word-break:break-all}
.size,.icon{color:var(--muted);white-space:nowrap;width:1%}
 th{color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase}
 th.sortable a{color:var(--muted);text-decoration:none;white-space:nowrap}
 th.sortable a:hover{color:var(--link);text-decoration:underline}
 </style>
 </head>
 <body>
 <header class="topbar">
  <a class="brand" href="/" title="Home">
   <img class="logo" src="/my-ftp.ico" alt="myFTP">
   <span class="wordmark">myFTP</span>
  </a>
   <span class="title">\U0001F4C2 %%PATH%%</span>
   <span class="spacer"></span>
   %%ACTIONS%%
   <a class="btn" href="/" title="Home">\U0001F3E0 Home</a>
  </header>
  <main>
  <table>
  %%HEAD%%
  %%ROWS%%
  </table>
 </main>
 </body>
</html>
"""

VIEWER_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="/my-ftp.ico">
<title>myFTP - %%NAME%%</title>
<style>
:root{--bg:#0f1115;--card:#171a21;--fg:#e6e6e6;--muted:#8b93a3;--link:#6cb6ff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);display:flex;flex-direction:column;
     min-height:100vh;font:15px/1.5 system-ui,Segoe UI,Roboto,Helvetica,Arial,sans-serif}
 .topbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;
         padding:8px 14px;background:#171a21;border-bottom:1px solid #262b36}
 .topbar .brand{display:flex;align-items:center;gap:8px;color:#e6e6e6;
                text-decoration:none;white-space:nowrap}
 .topbar .brand:hover{text-decoration:none}
 .topbar .brand .logo{width:22px;height:22px;display:block;border-radius:5px}
 .topbar .wordmark{font-weight:700;font-size:15px;letter-spacing:.4px}
 .topbar .title{font-weight:600;word-break:break-all;flex:1 1 160px;min-width:0}
 .btn{color:var(--link);text-decoration:none;border:1px solid #2b3240;
       padding:4px 10px;border-radius:6px;font-size:13px;white-space:nowrap;
       background:#1d222c}
 .btn:hover{background:#252b37;text-decoration:none}
 .viewer{flex:1;display:flex;align-items:center;justify-content:center;padding:16px}
 img{max-width:100%;max-height:calc(100vh - 90px);object-fit:contain}
 video{max-width:100%;max-height:calc(100vh - 90px);width:auto;background:#000}
 audio{width:min(600px,100%)}
 iframe.pdf{width:100%;height:calc(100vh - 90px);border:none;background:#fff}
 iframe.text{width:100%;height:calc(100vh - 90px);border:1px solid #262b36;
             background:#12151b;color:#e6e6e6;padding:8px}
 p{color:var(--muted)}
 a.biglink{color:var(--link);text-decoration:none;border:1px solid #2b3240;
           padding:12px 22px;border-radius:8px;font-size:17px;background:#1d222c;
           display:none}
 a.biglink:hover{background:#252b37}
 .viewer.wrap{flex-direction:column;justify-content:flex-start}
 /* PDF.js: full-width toolbar + scrolling stage, unlike the centred .viewer */
 .viewer.pdfview{display:flex;flex-direction:column;align-items:stretch;
                 padding:0;min-height:0}
 .pdf-toolbar{display:flex;align-items:center;gap:6px;flex-wrap:wrap;
              width:100%;box-sizing:border-box;
              padding:8px 16px;background:#171a21;border-bottom:1px solid #262b36}
 .pdf-toolbar[hidden]{display:none}
 .tbtn{background:#1d222c;color:var(--fg);border:1px solid #2b3240;
       border-radius:6px;padding:4px 10px;font-size:14px;cursor:pointer;line-height:1.4}
 .tbtn:hover{background:#252b37}
 .tbtn:disabled{opacity:.45;cursor:default}
 .tpage{width:52px;background:#12151b;color:var(--fg);border:1px solid #2b3240;
        border-radius:6px;padding:4px 6px;text-align:center;font-size:14px}
 .tsep,.tgap{color:var(--muted)}
 .tgap{flex:1 1 auto}
 .pdf-stage{flex:1 1 auto;display:flex;justify-content:center;
            overflow-y:auto;overflow-x:hidden;min-height:0;min-width:0;
            background:#0b0d11;padding:12px}
 #pdf-pages{display:flex;flex-direction:column;align-items:center;gap:14px;
            width:100%;max-width:100%;margin:0 auto}
 .pdf-page{position:relative;background:#fff;box-shadow:0 0 0 1px #262b36}
 .pdf-page canvas{display:block;width:100%;height:100%}
 .pdf-loading{color:var(--muted);padding:40px 0}
 .pdf-fallback{color:var(--fg);text-align:center;padding:40px 16px}
 .pdf-fallback[hidden]{display:none}
 .pdf-fallback a.biglink{display:inline-block;margin-top:12px}
 /* the fluid PDF view owns the whole viewport so the stage is what scrolls */
 body.pdf{height:100vh;overflow:hidden}
 /* video pages do the same: the player always fits under the header */
 body.video{height:100vh;overflow:hidden}
 .viewer.videoview{display:flex;padding:0;min-height:0;flex:1 1 auto}
 .viewer.videoview .vplayer{width:100%;height:100%;max-height:100%}
 </style>
  </head>
  <body class="%%BODYCLASS%%">
  <header class="topbar">
  <a class="brand" href="/" title="Home">
   <img class="logo" src="/my-ftp.ico" alt="myFTP">
   <span class="wordmark">myFTP</span>
  </a>
  <a class="btn" href="/" title="Home">\U0001F3E0 Home</a>
  <a class="btn" href="%%UP%%">\u2190 Back</a>
  <span class="title">%%NAME%%</span>
  %%OPEN%%
   <a class="btn" href="%%HREF%%?raw=1" download>Download</a>
   %%ACTIONS%%
   </header>
   <div class="viewer%%VCLASS%%">%%MEDIA%%</div>
 </body>
 </html>
"""

# In-page PDF viewer: toolbar + canvas, rendered by PDF.js (static/).
PDF_TEMPLATE = """
<div class="pdf-toolbar" id="pdf-toolbar">
 <button class="tbtn" id="pdf-prev" title="Previous page (Left arrow)">&#9664;</button>
 <input class="tpage" id="pdf-page" type="text" value="1" inputmode="numeric"
        title="Page number - press Enter">
 <span class="tsep">/</span><span id="pdf-total" title="Total pages">-</span>
 <button class="tbtn" id="pdf-next" title="Next page (Right arrow)">&#9654;</button>
 <span class="tgap"></span>
 <button class="tbtn" id="pdf-zoom-out" title="Zoom out (-)">&#8722;</button>
 <span class="tsep" id="pdf-zoom-label">100%</span>
 <button class="tbtn" id="pdf-zoom-in" title="Zoom in (+)">&#43;</button>
 <button class="tbtn" id="pdf-fit" title="Fit width (0)">Fit</button>
 <span class="tgap"></span>
 <button class="tbtn" id="pdf-native" title="Open in the native PDF viewer">Native</button>
 <button class="tbtn" id="pdf-download" title="Download">&#8681;</button>
</div>
<div class="pdf-stage" id="pdf-stage">
 <div class="pdf-loading" id="pdf-loading">Loading PDF&hellip;</div>
</div>
<div class="pdf-fallback" id="pdf-fallback" hidden>
 <p>The built-in PDF viewer could not be loaded.</p>
 <a class="biglink" href="%%PDFURL%%" target="_blank" rel="noopener">Open PDF</a>
</div>
<script>window.PDF_URL = %%PDFURL%%;</script>
<script src="/__static__/pdf-viewer.js"></script>
"""


def lan_addresses(port):
    addrs = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, port, socket.AF_INET):
            ip = info[4][0]
            if ip not in addrs and not ip.startswith("127."):
                addrs.append(ip)
    except OSError:
        pass
    return addrs


def port_in_use(host, port):
    """True if something on this machine is already listening on the port.

    Needed because on Windows SO_REUSEADDR lets a second server bind the same
    port and silently take over incoming connections.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if LOG.handlers:
            LOG.error("Unhandled server error from %s\n%s",
                      client_address, traceback.format_exc())


def main():
    parser = argparse.ArgumentParser(
        description="Serve a local folder with in-browser media previews.")
    parser.add_argument("folder", nargs="?", default=".",
                        help="Folder to share (default: current directory)")
    parser.add_argument("--host", default="0.0.0.0",
                        help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8999, help="Port (default: 8999)")
    parser.add_argument("--force", action="store_true",
                        help="Start even if the port already has a listener")
    parser.add_argument("--log", metavar="FILE", default=DEFAULT_LOG,
                        help="Debug log file (default: logs/serve-debug.log "
                             "next to serve.py, or 'none' to disable)")
    args = parser.parse_args()

    root = os.path.abspath(os.path.expanduser(args.folder))
    if not os.path.isdir(root):
        sys.exit(f"error: '{args.folder}' is not a directory")

    log_path = None
    if args.log.strip().lower() != "none":
        log_path = resolve_log_path(args.log)
        if log_path:
            setup_logging(log_path)
        else:
            print("warning: could not open a log file; running without one.")

    if port_in_use(args.host, args.port) and not args.force:
        sys.exit(f"error: port {args.port} is already in use by another server.\n"
                 f"       Close it (or run stop.bat, or pick --port N), then run again.\n"
                 f"       Use --force only if you know it is not a serve.py instance.")

    Handler.root = root
    try:
        server = Server((args.host, args.port), Handler)
    except OSError as exc:
        sys.exit(f"error: could not bind {args.host}:{args.port} - {exc}")

    addresses = [f"http://127.0.0.1:{args.port}/"] + [
        f"http://{ip}:{args.port}/" for ip in lan_addresses(args.port)]
    print(f"Serving  {root}")
    for url in addresses:
        print(f"  {url}")
    if len(addresses) == 1:
        print("  (no LAN IP found - other devices may not be reachable)")
    print("Press Ctrl+C to stop.\n")
    if log_path:
        print(f"Debug log: {log_path}\n")

    if LOG.handlers:
        LOG.info("Started serving %s on %s (pid %d)", root, ", ".join(addresses),
                 os.getpid())

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        if LOG.handlers:
            LOG.info("Stopped by user")
        print("\nStopped.")
    finally:
        server.server_close()


# --------------------------------------------------------------------------
# share dialog (upload files or a folder to <viewed folder>/SHARED/)
# --------------------------------------------------------------------------

SHARE_CSS = """
 /* share dialog */
 button.btn{font-family:inherit;font-size:13px;line-height:1.4;cursor:pointer;
           -webkit-appearance:none;appearance:none}
 /* custom video player */
 .vplayer{position:relative;width:100%;height:100%;background:#000;
          display:flex;align-items:center;justify-content:center;overflow:hidden;
          --accent:#2563eb}
 .vplayer video{max-width:100%;max-height:100%;width:100%;height:100%;
                object-fit:contain;background:#000}
 .vplayer.hide-ui{cursor:none}
 .vplayer.hide-ui .vp-controls{opacity:0;pointer-events:none;transform:translateY(6px)}
 .vp-controls{position:absolute;left:0;right:0;bottom:0;padding:6px 12px 10px;
              background:linear-gradient(transparent,rgba(0,0,0,.82));
              transition:opacity .18s,transform .18s;z-index:3}
 .vp-seek{position:relative;height:16px;display:flex;align-items:center;
          cursor:pointer;margin:0 2px 4px}
 .vp-seek::before{content:"";position:absolute;left:0;right:0;height:5px;
                  border-radius:99px;background:rgba(255,255,255,.28)}
 .vp-seek .vp-buffered,.vp-seek .vp-played{position:absolute;left:0;height:5px;
          border-radius:99px;pointer-events:none}
 .vp-seek .vp-buffered{background:rgba(255,255,255,.42);width:0}
 .vp-seek .vp-played{background:var(--accent);width:0}
 .vp-seek .vp-handle{position:absolute;top:50%;width:13px;height:13px;
          margin-left:-6.5px;border-radius:50%;background:#fff;
          transform:translateY(-50%);pointer-events:none;opacity:0;
          transition:opacity .15s}
 .vp-seek:hover .vp-handle,.vplayer.playing .vp-seek .vp-handle{opacity:1}
 .vp-row{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
 .vplayer .vp-btn{background:none;border:none;color:#fff;font-size:15px;
          line-height:1;padding:6px 8px;border-radius:6px;cursor:pointer;
          font-family:inherit}
 .vplayer .vp-btn:hover{background:rgba(255,255,255,.16)}
 .vplayer .vp-btn.on{color:#6cb6ff}
 .vplayer .vp-btn svg{display:block;fill:currentColor}
 .vplayer #vp-play{font-size:17px;padding:6px 10px}
 .vp-time{color:#e6e6e6;font-size:12.5px;padding:0 4px;white-space:nowrap;
          font-variant-numeric:tabular-nums}
 .vp-spacer{flex:1 1 auto}
 .vp-slider{-webkit-appearance:none;appearance:none;width:86px;height:4px;
          border-radius:99px;background:rgba(255,255,255,.32);cursor:pointer}
 .vp-slider::-webkit-slider-thumb{-webkit-appearance:none;width:12px;height:12px;
          border-radius:50%;background:#fff}
 .vp-slider::-moz-range-thumb{width:12px;height:12px;border:none;border-radius:50%;
          background:#fff}
 .vp-select{background:rgba(0,0,0,.55);color:#fff;border:1px solid rgba(255,255,255,.24);
          border-radius:6px;font-size:12.5px;padding:4px 6px;font-family:inherit}
 .vp-tag{background:var(--accent);color:#fff;border:none;border-radius:6px;
          font-size:12.5px;padding:5px 9px;cursor:pointer;font-family:inherit;
          white-space:nowrap}
 .vp-tag:hover{background:#1d4ed8}
 .vp-tag[hidden]{display:none}
 .vp-bigplay{position:absolute;inset:0;display:flex;align-items:center;
          justify-content:center;background:rgba(0,0,0,.25);z-index:2;border:none;
          cursor:pointer}
 .vp-bigplay span{width:74px;height:74px;border-radius:50%;background:rgba(0,0,0,.55);
          color:#fff;font-size:30px;display:flex;align-items:center;
          justify-content:center;padding-left:6px}
 .vp-bigplay[hidden]{display:none}
 .vp-status{position:absolute;top:12px;left:50%;transform:translateX(-50%);
          background:rgba(0,0,0,.66);color:#e6e6e6;font-size:13px;padding:6px 12px;
          border-radius:8px;z-index:4;max-width:80%;text-align:center;opacity:0;
          transition:opacity .2s}
 .vplayer:not(.waiting):not(.error) .vp-status{opacity:0}
 .vplayer.waiting .vp-status,.vplayer.error .vp-status{opacity:1}
 .vplayer.error .vp-status{color:#fca5a5}
 .vp-subtitle{position:absolute;left:0;right:0;bottom:78px;text-align:center;
          color:#fff;font-size:clamp(14px,2.6vw,26px);line-height:1.35;
          padding:0 8vw;pointer-events:none;z-index:2;white-space:pre-wrap;
          text-shadow:0 2px 6px #000,0 0 3px #000}
 .vplayer.has-subs .vp-subtitle[hidden]{display:none}
 .vp-spinner{position:absolute;top:50%;left:50%;width:38px;height:38px;
          margin:-19px 0 0 -19px;border:3px solid rgba(255,255,255,.25);
          border-top-color:#fff;border-radius:50%;z-index:2;opacity:0;
          transition:opacity .2s}
 .vplayer.waiting .vp-spinner{opacity:1;animation:vp-spin .8s linear infinite}
 @keyframes vp-spin{to{transform:rotate(360deg)}}
 .vplayer:fullscreen{padding:0}
 .share-modal{position:fixed;inset:0;background:rgba(5,7,10,.72);
              display:flex;align-items:center;justify-content:center;
              padding:16px;z-index:50}
 .share-modal[hidden]{display:none}
 .share-card{width:min(560px,100%);max-height:88vh;overflow:auto;
             background:#171a21;border:1px solid #2b3240;border-radius:14px;
             box-shadow:0 24px 60px rgba(0,0,0,.55)}
 .share-head{display:flex;align-items:center;gap:10px;padding:12px 16px;
             border-bottom:1px solid #262b36}
 .share-head b{flex:1 1 auto;font-size:15px}
 .share-head .x{background:none;border:none;color:var(--muted);font-size:20px;
                cursor:pointer;line-height:1;padding:2px 6px;border-radius:6px}
 .share-head .x:hover{background:#1d222c;color:#e6e6e6}
 .share-body{padding:16px}
 .share-body p.hint{margin:0 0 12px;color:var(--muted);font-size:13px}
 .share-body code{background:#12151b;border:1px solid #262b36;border-radius:4px;
                  padding:1px 5px;font-size:12px;color:#cbd5e1}
 .share-body .row{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px}
 .filebtn{display:inline-block;cursor:pointer;background:#1d222c;color:#e6e6e6;
          border:1px solid #2b3240;border-radius:6px;padding:7px 12px;
          font-size:13px}
 .filebtn:hover{background:#252b37}
 .filebtn input{display:none}
 .share-queue{list-style:none;margin:0 0 12px;padding:0;max-height:180px;
              overflow:auto;border:1px solid #262b36;border-radius:8px;
              background:#12151b}
 .share-queue li{padding:6px 10px;font-size:12.5px;color:#cbd5e1;
                 border-bottom:1px solid #1b1f27;word-break:break-all}
 .share-queue li:last-child{border-bottom:none}
 .share-queue li.ok::after{content:" \u2713";color:#4ade80}
 .share-queue li.fail::after{content:" \u2717";color:#f87171}
 .share-progress{height:6px;background:#12151b;border-radius:99px;
                 overflow:hidden;border:1px solid #262b36}
 .share-progress>div{height:100%;width:0;background:#2563eb;transition:width .2s}
 .share-status{margin-top:10px;font-size:13px;color:var(--muted);
               min-height:20px;word-break:break-word}
 .share-actions{display:flex;gap:10px;justify-content:flex-end;margin-top:14px}
 .share-actions .hidden{display:none}
"""

SHARE_MODAL = """
<div class="share-modal" id="share-modal" data-base="%%UPLOAD%%" hidden>
 <div class="share-card" role="dialog" aria-modal="true" aria-label="Share files">
  <div class="share-head">
   <b>\U0001F4E4 Share a file or folder</b>
   <button class="x" id="share-close" type="button" title="Close">&times;</button>
  </div>
  <div class="share-body">
   <p class="hint">Uploaded to <code id="share-target"></code></p>
   <div class="row">
    <label class="filebtn">Choose files
     <input type="file" id="share-files" multiple>
    </label>
    <label class="filebtn">Choose folder
     <input type="file" id="share-dir" webkitdirectory directory multiple>
    </label>
   </div>
   <ul class="share-queue" id="share-queue"></ul>
   <div class="share-progress"><div id="share-progress"></div></div>
   <div class="share-status" id="share-status">Nothing selected.</div>
   <div class="share-actions">
    <a class="btn hidden" id="share-open" href="#" target="_blank"
       rel="noopener">Open SHARED folder</a>
    <button class="btn" id="share-start" type="button" disabled>Upload</button>
   </div>
  </div>
 </div>
</div>
<script src="/__static__/share.js"></script>
"""

# About and Debug logs open over the current page instead of replacing it.
DIALOG_MODAL = """
<div class="dlg" id="about-dialog" hidden>
 <div class="dlg-card" role="dialog" aria-modal="true" aria-label="About">
  <div class="dlg-head">
   <b>\u2139 About myFTP</b>
   <button class="x" data-dlg-close type="button" title="Close">&times;</button>
  </div>
  <div class="dlg-body" id="about-body">Loading...</div>
 </div>
</div>

<div class="dlg" id="logs-dialog" hidden>
 <div class="dlg-card dlg-wide" role="dialog" aria-modal="true"
      aria-label="Debug logs">
  <div class="dlg-head">
   <b>\U0001F4DC Debug logs</b>
   <button class="x" data-dlg-close type="button" title="Close">&times;</button>
  </div>
  <div class="dlg-body">
   <div class="logs-layout">
    <div class="logs-files" id="logs-files"><p class="hint">Loading...</p></div>
    <div class="logs-view">
     <div class="logs-bar">
      <span class="name" id="logs-name">-</span>
      <a class="btn" id="logs-raw" href="#" target="_blank"
         rel="noopener">Raw</a>
      <a class="btn" id="logs-download" href="#">Download</a>
     </div>
     <pre id="logs-box">Loading...</pre>
    </div>
   </div>
  </div>
 </div>
</div>
<script src="/__static__/dialogs.js"></script>
"""

DIALOG_CSS = """
 /* the header stays put while the page scrolls */
 .topbar{position:sticky;top:0;z-index:20}
 /* iOS 100vh ignores the browser toolbars, which used to make the page
    scroll and push the header away on media pages */
 body.pdf,body.video{height:100dvh}
 html,body{overscroll-behavior:none}
 .pdf-stage,.vplayer,.viewer{overscroll-behavior:contain}
 /* folder view: the header stays put and the list scrolls underneath it, so
    the page itself never scrolls (the iOS toolbar cannot push it away) */
 body:not(.pdf):not(.video){height:100dvh;overflow:hidden;
                            display:flex;flex-direction:column}
 main{flex:1 1 auto;min-height:0;overflow-y:auto;width:100%;max-width:900px;
      margin:0 auto;padding:16px 16px 40px}
 /* in-page dialogs (About, Logs) */
 .dlg{position:fixed;inset:0;background:rgba(5,7,10,.72);display:flex;
      align-items:center;justify-content:center;padding:16px;z-index:60}
 .dlg[hidden]{display:none}
 .dlg-card{width:min(520px,100%);max-height:88vh;overflow:auto;
           background:#171a21;border:1px solid #2b3240;border-radius:14px;
           box-shadow:0 24px 60px rgba(0,0,0,.55);display:flex;
           flex-direction:column}
 .dlg-card.dlg-wide{width:min(880px,100%)}
 .dlg-head{display:flex;align-items:center;gap:10px;padding:12px 16px;
           border-bottom:1px solid #262b36}
 .dlg-head b{flex:1 1 auto;font-size:15px}
 .dlg-head .x{background:none;border:none;color:var(--muted);font-size:20px;
              cursor:pointer;line-height:1;padding:2px 6px;border-radius:6px}
 .dlg-head .x:hover{background:#1d222c;color:#e6e6e6}
 .dlg-body{padding:16px;overflow:auto}
 .about-row{display:flex;gap:10px;font-size:13.5px;padding:4px 0}
 .about-row span:first-child{color:var(--muted);min-width:84px}
 .about-row span:last-child{word-break:break-all;color:#cbd5e1}
 .logs-layout{display:flex;gap:14px;align-items:flex-start;flex-wrap:wrap}
 .logs-files{flex:0 0 240px;max-height:52vh;overflow:auto;background:#12151b;
             border:1px solid #262b36;border-radius:10px;padding:6px}
 .logs-files a{display:block;padding:6px 9px;border-radius:6px;color:var(--link);
               text-decoration:none;font-size:13px;word-break:break-all}
 .logs-files a:hover{background:#1d222c}
 .logs-files a.current{background:#2563eb;color:#fff}
 .logs-files .meta{display:block;color:var(--muted);font-size:11.5px;
                   padding:0 9px 6px}
 .logs-files a.current + .meta{color:#dbeafe}
 .logs-view{flex:1 1 380px;min-width:0;background:#12151b;
            border:1px solid #262b36;border-radius:10px;overflow:hidden}
 .logs-bar{display:flex;gap:8px;align-items:center;padding:8px 10px;
           border-bottom:1px solid #262b36;flex-wrap:wrap}
 .logs-bar .name{font-weight:600;font-size:13px;word-break:break-all;
                 flex:1 1 120px}
 pre#logs-box{margin:0;padding:12px;max-height:46vh;overflow:auto;
              font:12px/1.55 ui-monospace,SFMono-Regular,Consolas,monospace;
              white-space:pre-wrap;word-break:break-word;color:#cbd5e1}
 .dlg .btn{font-family:inherit}
 /* double-tap seek feedback in the video player */
 .vp-seek-hint{position:absolute;top:50%;transform:translateY(-50%);
               display:flex;align-items:center;justify-content:center;
               width:88px;height:88px;border-radius:50%;
               background:rgba(0,0,0,.45);color:#fff;font-size:15px;
               font-weight:600;opacity:0;pointer-events:none;z-index:3}
 .vp-seek-hint.show{animation:vpHint .6s ease-out}
 .vp-seek-hint.left{left:6%} .vp-seek-hint.right{right:6%}
 .vp-seek-hint.centre{left:50%;margin-left:-44px;font-size:34px}
  @keyframes vpHint{0%{opacity:0;transform:translateY(-50%) scale(.8)}
                    25%{opacity:1;transform:translateY(-50%) scale(1)}
                   100%{opacity:0;transform:translateY(-50%) scale(1)}}
"""

# The custom video player: <video> plus its own controls, subtitles and an
# ffmpeg transcode fallback for containers the browser cannot decode.
VIDEO_TEMPLATE = """
<div class="vplayer" id="vplayer">
 <video id="vp-video" playsinline preload="metadata"></video>
 <div class="vp-subtitle" id="vp-subs-overlay" hidden></div>
 <button class="vp-bigplay" id="vp-bigplay" type="button" title="Play">
  <span>&#9654;</span>
 </button>
 <div class="vp-spinner" id="vp-spinner"></div>
 <div class="vp-status" id="vp-status">Loading video...</div>
 <div class="vp-seek-hint centre" id="vp-playhint">&#9654;</div>
 <div class="vp-controls">
  <div class="vp-seek" id="vp-seek" role="slider" aria-label="Seek"
       aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" tabindex="0">
   <div class="vp-buffered" id="vp-buffered"></div>
   <div class="vp-played" id="vp-played"></div>
   <div class="vp-handle" id="vp-handle"></div>
  </div>
  <div class="vp-row">
   <button class="vp-btn" id="vp-play" type="button" title="Play/Pause (space)">&#9654;</button>
   <span class="vp-time"><span id="vp-cur">0:00</span> / <span id="vp-dur">0:00</span></span>
   <span class="vp-spacer"></span>
   <button class="vp-btn" id="vp-cc" type="button" title="Subtitles (c)">CC</button>
   <select class="vp-select" id="vp-speed" title="Playback speed">
    <option value="0.5">0.5x</option>
    <option value="0.75">0.75x</option>
    <option value="1" selected>1x</option>
    <option value="1.25">1.25x</option>
    <option value="1.5">1.5x</option>
    <option value="2">2x</option>
   </select>
   <button class="vp-btn" id="vp-mute" type="button" title="Mute (m)">&#128266;</button>
   <input class="vp-slider" id="vp-volume" type="range" min="0" max="1" step="0.05"
          value="1" title="Volume">
   <button class="vp-btn" id="vp-pip" type="button" title="Picture in picture">&#128447;</button>
   <button class="vp-btn" id="vp-full" type="button" title="Fullscreen (f)">&#9974;</button>
   <button class="vp-tag" id="vp-convert" type="button" hidden
           title="Convert with ffmpeg for browsers that cannot play this container">
    Convert with ffmpeg
   </button>
  </div>
 </div>
</div>
<script>
 window.VP_SRC = %%SRC%%;
 window.VP_SUBS = %%SUBS%% || null;
 window.VP_TRANSCODE = %%TRANSCODE%% || null;
 window.VP_NATIVE_SRC = %%NATIVE%% || null;
 window.VP_CONVERTED = %%CONVERTED%% === true;
</script>
<script src="/__static__/video-player.js"></script>
"""


def _with_share(template):
    return (template.replace("</style>", SHARE_CSS + DIALOG_CSS + "</style>", 1)
                    .replace("</body>",
                             SHARE_MODAL + DIALOG_MODAL + "</body>", 1))


for _name in ("PAGE_TEMPLATE", "VIEWER_TEMPLATE", "ABOUT_TEMPLATE",
              "LOGS_TEMPLATE"):
    globals()[_name] = _with_share(globals()[_name])


if __name__ == "__main__":
    main()
