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
import concurrent.futures
import hashlib
import html
import json
import logging
import mimetypes
import os
import shutil
import socket
import struct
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
LOG_DIR = os.path.join(ROOT_DIR, "logs")
DEFAULT_LOG = os.path.join(LOG_DIR, "serve-debug.log")
VIEW_CONFIG = os.path.join(ASSETS_DIR, "view-config.json")
APP_ICON = os.path.join(ASSETS_DIR, "my-ftp.ico")
LOG_BACKUPS = 3  # days of logs kept
APP_VERSION = "1.0"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no console flash
# ExifTool (vendored under lib/exif-tools) reads a raw file's embedded preview
# JPEG reliably across every camera format. It is preferred when present; the
# built-in TIFF reader below stays as a dependency-free fallback.
EXIFTOOL = os.path.join(ROOT_DIR, "lib", "exif-tools", "exiftool.exe")
if not os.path.isfile(EXIFTOOL):
    EXIFTOOL = shutil.which("exiftool") or ""
SHARE_DIR_NAME = "UPLOADS"  # default upload folder: <first served>/UPLOADS
# Every raster the browser wants small - the grid thumbnails, the details-pane
# preview and the album art - is re-encoded to a JPEG no wider than this box.
# Small photos keep their pixels (never shrunk) while large ones never stay
# large, and JPEG keeps the squares light.
THUMB_WIDTH = 320
# The upload folder is served under this hidden name and reachable at
# /__uploads__/ on every page, but it is deliberately absent from the tray's
# served-folder list and from the home page's served-folder tiles: it is not
# something the user mounted, it is where uploads land.
UPLOAD_SHARE_NAME = "__uploads__"
UPLOADS_LABEL = "Uploads"
UPLOAD_ICON = "\U0001F4E4"   # 📤 - the send icon, apart from the drive mark
SERVED_LABEL = "Folders"      # the home-page group of the served folders
# Bumped whenever the folder classification rules change: the browser keeps
# each folder's verdict for an hour, and this number is what tells it that the
# answer it has cached was produced by different rules and must be refetched.
INFER_VERSION = 2
# A folder whose files are almost all audio is a music folder: it gets Play
# All and Shuffle and Play in the header. It qualifies on either measure - a
# folder of many short tracks is music just as much as one with a few long
# lossless files next to its scans - so the two bars are separate knobs.
MUSIC_SIZE_RATIO = 0.95    # audio bytes below the folder
MUSIC_COUNT_RATIO = 0.95   # audio files below the folder
MUSIC_SCAN_LIMIT = 5000    # files walked before judging is given up
MUSIC_TRACK_LIMIT = 1000   # tracks built into a playlist at most
MUSIC_DURATION_WORKERS = 8  # ffprobe calls run in parallel off the page path
# An image folder shows a contact sheet instead of rows, on the same terms.
# The count bar sits lower than the size bar: a phone backup holds pictures
# next to a third as many videos, and those pictures are still mostly images.
IMAGE_SIZE_RATIO = 0.70    # image bytes below the folder
IMAGE_COUNT_RATIO = 0.60   # image files below the folder
IMAGE_DIR_RATIO = 0.90     # a folder this full of subfolders is not a contact
                           # sheet, however many pictures are deeper inside
IMAGE_CACHE = {}
MUSIC_CACHE = {}
# Cover art names people actually use, looked for in this order.
ART_NAMES = ("cover", "folder", "front", "album", "artwork", "coverart")
ART_CACHE = {}

# Served folders: a unique name for each one. URLs look like
# /<name>/<path inside that folder>, so every folder can be reached without
# moving the files themselves. Filled in main() from --share name=path.
SHARES = {}                # display name -> absolute folder
SHARE_LOOKUP = {}          # lower-case name -> display name
# served folders that are not mounted by the user: the uploads folder. They
# are reachable like any other share but never listed among the served folders
# on the home page, in About, or by the tray.
HIDDEN_SHARES = set()
UPLOAD_ROOT = None         # absolute path uploads land in (see main())
# served folders are not ordinary subfolders, so they get their own mark in
# the listings and the breadcrumbs
SHARE_ICON = "\U0001F5A5"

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

# Images every browser paints itself; animated GIF keeps its animation only
# when it is served as-is, so it is never re-encoded.
NATIVE_IMAGE_EXTS = {".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".apng", ".gif",
                     ".webp", ".avif", ".bmp", ".dib", ".ico", ".svg"}
# TIFF-based camera raw formats (Sony ARW, Adobe DNG, Canon CR2, Nikon NEF...).
# Browsers show none of them, but their TIFF IFDs carry a preview JPEG next to
# the real sensor size and the EXIF block, which the viewer and the details
# pane use.
RAW_IMAGE_EXTS = {".arw", ".dng", ".cr2", ".nef", ".nrw", ".orf", ".pef",
                  ".rw2", ".srw", ".sr2", ".3fr", ".erf", ".mef"}
# Images no browser understands: decoded on the server (Pillow, else ffmpeg)
# before they reach the page.
CONVERT_IMAGE_EXTS = {".heic", ".heif", ".hif", ".tif", ".tiff", ".psd",
                      ".xcf", ".j2k", ".jp2"}
# HEIF flavours need the optional pillow-heif plugin to decode.
HEIF_EXTS = {".heic", ".heif", ".hif"}
IMAGE_EXTS = NATIVE_IMAGE_EXTS | RAW_IMAGE_EXTS | CONVERT_IMAGE_EXTS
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
    if not path:
        return False                           # nothing to sniff yet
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
               "pagefile.sys", "hiberfil.sys",
               "$recycle.bin", "system volume information"}


def is_hidden_name(name):
    """True for dot files (and desktop.ini style system files)."""
    lowered = name.lower()
    return name.startswith(".") or lowered in HIDDEN_NAMES


# Folder view groups by modification date, newest first.
DATE_GROUPS = (
    ("today", "Today"),
    ("yesterday", "Yesterday"),
    ("week", "Last 7 Days"),
    ("month", "Last 1 Month"),
    ("quarter", "Last 3 Months"),
    ("days365", "Last 1 Year"),
    ("days730", "Last 2 Years"),
    ("years5", "Last 5 Years"),
    ("older", "Older"),
)


def date_group(mtime):
    """Bucket a file's modification time into one of the DATE_GROUPS keys."""
    try:
        age = (datetime.now().date() - datetime.fromtimestamp(mtime).date()).days
    except (OverflowError, OSError, ValueError):
        return "older"
    if age <= 0:
        return "today"
    if age == 1:
        return "yesterday"
    if age <= 7:
        return "week"
    if age <= 30:
        return "month"
    if age <= 90:
        return "quarter"
    if age <= 365:
        return "days365"
    if age <= 730:
        return "days730"
    if age <= 1825:                      # five years of days, as above
        return "years5"
    return "older"


def album_art(folder):
    """The cover art of a folder: cover.jpg, folder.png, front.webp...

    Anything the browser paints is fair game; formats that need decoding are
    skipped so the art never waits on a resize.
    """
    if not folder or not os.path.isdir(folder):
        return None
    key = _stat_key(folder)
    if key is None:
        return None
    cached = ART_CACHE.get(folder)
    if cached and cached[0] == key:
        return cached[1]
    found = None
    try:
        names = sorted(os.listdir(folder))
        picks = [n for n in names
                 if os.path.isfile(os.path.join(folder, n))
                 and os.path.splitext(n)[1].lower() in NATIVE_IMAGE_EXTS
                 and not is_hidden_name(n)]
        stemmed = {os.path.splitext(n)[0].lower(): n for n in picks}
        for want in ART_NAMES:
            for ext in ("", ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"):
                name = stemmed.get(want + ext)
                if name:
                    found = name
                    break
            if found:
                break
        if not found:
            # no named cover: fall back to the first picture in the folder
            for name in sorted(picks):
                if os.path.splitext(name)[0].lower().startswith(ART_NAMES):
                    found = name
                    break
            found = found or (picks[0] if picks else None)
    except OSError:
        found = None
    if len(ART_CACHE) > 512:
        ART_CACHE.clear()
    ART_CACHE[folder] = (key, found)
    return found


def music_tracks(path):
    """Every audio file below path, in path order, capped at MUSIC_TRACK_LIMIT.

    The cap keeps a playlist bounded: opening one must not turn into probing
    a whole library, and a thousand tracks is already many hours of music.
    """
    tracks = []
    try:
        for base, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if not is_hidden_name(d))
            for name in sorted(files):
                if is_hidden_name(name):
                    continue
                if os.path.splitext(name)[1].lower() not in AUDIO_EXTS:
                    continue
                tracks.append(os.path.join(base, name))
                if len(tracks) >= MUSIC_TRACK_LIMIT:
                    return tracks
    except OSError:
        return tracks
    return tracks


def cached_duration(path):
    """A track's length when ffprobe has already read it, else None."""
    info = ffprobe_info(path)
    return (info or {}).get("duration")


def folder_share(path, exts, ratios, cache, limit=MUSIC_SCAN_LIMIT):
    """True when the bytes or the count of matching files below path pass.

    `ratios` is a (size_ratio, count_ratio) pair. A ratio of None turns that
    measure off, so a caller can qualify a folder by size alone (a music
    library keeps its few big scans) or by either measure (an image folder can
    be many small files or a few huge raw ones).

    Only names and sizes are read, so a library-sized tree still takes
    milliseconds; the walk stops at `limit` files. The answer is cached per
    folder version, and the browser keeps it too (see static/
    folder-inference.js), so the listing itself never waits on it.
    """
    size_ratio, count_ratio = ratios
    key = _stat_key(path)
    if key is None:
        return False
    cached = cache.get(path)
    if cached and cached[0] == key:
        return cached[1]
    wanted_bytes = total_bytes = 0
    wanted_count = total_count = 0
    walked = 0
    try:
        for base, dirs, files in os.walk(path):
            dirs[:] = sorted(d for d in dirs if not is_hidden_name(d))
            for name in files:
                if is_hidden_name(name):
                    continue
                try:
                    size = os.path.getsize(os.path.join(base, name))
                except OSError:
                    continue
                total_bytes += size
                total_count += 1
                if os.path.splitext(name)[1].lower() in exts:
                    wanted_bytes += size
                    wanted_count += 1
                walked += 1
                if walked >= limit:
                    break
            if walked >= limit:
                break
    except OSError:
        total_bytes = 0
        total_count = 0
    verdict = False
    if total_bytes and size_ratio is not None:
        verdict = wanted_bytes / total_bytes > size_ratio
    if not verdict and total_count and count_ratio is not None:
        verdict = wanted_count / total_count > count_ratio
    if len(cache) > 256:
        cache.clear()
    cache[path] = (key, verdict)
    return verdict


def folder_is_music(path):
    """True when the bytes or the count of the files below path are audio."""
    return folder_share(path, AUDIO_EXTS,
                        (MUSIC_SIZE_RATIO, MUSIC_COUNT_RATIO), MUSIC_CACHE)


def mostly_subfolders(path, ratio):
    """True when a folder's own entries are overwhelmingly folders.

    Such a folder is a container - a year of albums, an event of days - and
    listing it as a contact sheet would show nothing but folder rows, so it
    keeps the ordinary listing even when deep inside it is all pictures.
    """
    try:
        names = [n for n in os.listdir(path) if not is_hidden_name(n)]
    except OSError:
        return False
    if not names:
        return False
    folders = sum(1 for n in names
                  if os.path.isdir(os.path.join(path, n)))
    return folders / len(names) > ratio


def folder_is_image(path):
    """True when the bytes or the count of the files below path are images.

    Such a folder is shown as a grid of thumbnails instead of rows, so a card
    of raw files reads like a contact sheet. A folder that is itself mostly
    subfolders never is one.
    """
    if mostly_subfolders(path, IMAGE_DIR_RATIO):
        return False
    return folder_share(path, IMAGE_EXTS,
                        (IMAGE_SIZE_RATIO, IMAGE_COUNT_RATIO), IMAGE_CACHE)


def crumb_query(path):
    """The part of a page's query its breadcrumbs carry on.

    The back button and the crumb links all lead back into a listing, and a
    listing remembers how you left it: the sort, its order and the live search.
    Carrying them means the back button lands you where you were, filtered the
    same way, instead of on the folder with the search thrown away. Anything
    else in the URL (a slideshow, a zip, a viewer flag) belongs to the page you
    are leaving, not to the one you are going back to.
    """
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query,
                                  keep_blank_values=True)
    keep = {}
    for key in ("sort", "order", "q"):
        value = (query.get(key) or [""])[0]
        if value:
            keep[key] = value
    return urllib.parse.urlencode(keep)


def breadcrumbs(rel, qs=""):
    """Back button + Home / folder / folder path buttons for the header.

    qs is what crumb_query() kept of the page's own query: it rides along on
    every crumb, so each of them opens that listing as you left it.
    """
    parts = []
    suffix = ("?" + qs) if qs else ""
    # virtual paths always use "/" and folders may have been built with os.sep
    pieces = [p for p in rel.replace(os.sep, "/").split("/") if p] \
        if rel not in (".", "") else []
    if pieces:
        parent = "/".join(pieces[:-1]) if len(pieces) > 1 else "."
        back_href = link_for(parent, trailing_slash=True) + suffix
        parts.append(
            '<a class="crumb back" id="back-btn" href="%s" title="Back">'
            '<span class="bicon">&#8592;</span></a>' % back_href)
    parts.append('<a class="crumb brand" href="/" title="Home">'
                 '<img class="logo" src="/my-ftp.ico" alt="myFTP">'
                 '<span>Home</span></a>')
    if pieces:
        sep = '<span class="csep">/</span>'
        for i, piece in enumerate(pieces):
            href = (link_for("/".join(pieces[:i + 1]), trailing_slash=True)
                    + suffix)
            # the hidden uploads folder reads as "Uploads", not its route name
            shown = UPLOADS_LABEL if piece == UPLOAD_SHARE_NAME else piece
            # the first level is a served folder, not an ordinary subfolder
            mark = (f'<span class="cicon">{UPLOAD_ICON}</span>'
                    if i == 0 and piece == UPLOAD_SHARE_NAME else
                    f'<span class="cicon">{SHARE_ICON}</span>'
                    if i == 0 and piece in SHARES else "")
            parts.append(sep)
            if i == len(pieces) - 1:
                parts.append('<span class="crumb current" '
                             f'aria-current="page">{mark}'
                             f'{html.escape(shown)}</span>')
            else:
                parts.append(f'<a class="crumb" href="{href}">{mark}'
                             f'{html.escape(shown)}</a>')
    return "".join(parts)


SUBTITLE_EXTS = (".srt", ".vtt", ".ass", ".ssa", ".sub")

# Containers and codecs every browser can play; anything else is converted
# with ffmpeg before it reaches the page.
WEB_SAFE_CONTAINERS = {".mp4", ".m4v", ".webm", ".ogv", ".ogg", ".mov"}
WEB_SAFE_VIDEO_CODECS = {"h264", "vp8", "vp9", "av1", "theora"}
WEB_SAFE_AUDIO_CODECS = {"aac", "mp3", "opus", "vorbis", "flac", "pcm_s16le"}

# Runtime, dimensions, bitrate... shown in the details panel. Cached per file
# version so browsing a folder full of videos stays fast.
INFO_CACHE = {}


def _stat_key(path):
    """(mtime, size) used to invalidate every metadata cache entry."""
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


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
            info = ffprobe_summary(json.loads(text) if text.strip() else {})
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
                    size = int.from_bytes(f.read(8), "big")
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


# ---- details panel metadata ----------------------------------------------
# Video/audio comes from ffprobe; images and camera raw files (ARW, DNG,
# CR2, ...) are read straight from their headers, so serve.py still needs no
# third-party module.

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


def fmt_number(value):
    return "%d" % value if abs(value - round(value)) < 0.05 else "%.1f" % value


def fmt_exposure(seconds):
    if seconds >= 1:
        return "%s s" % fmt_number(round(seconds, 2))
    return "1/%d s" % round(1 / seconds)


def codec_name(name):
    return CODEC_NAMES.get((name or "").lower(), (name or "").upper())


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


# TIFF field sizes; ASCII, RATIONAL and SRATIONAL need extra handling.
TIFF_TYPES = {1: ("B", 1), 2: ("s", 1), 3: ("H", 2), 4: ("I", 4), 5: ("II", 8),
              6: ("b", 1), 7: ("B", 1), 8: ("h", 2), 9: ("i", 4), 10: ("ii", 8),
              11: ("f", 4), 12: ("d", 8)}
# Pointers from one IFD to another: SubIFDs, EXIF, GPS and Interoperability.
TIFF_LINKS = (330, 34665, 34853, 40965)
TIFF_WIDTH, TIFF_HEIGHT = 256, 257
TIFF_ORIENTATION = 274
TIFF_EXIF_WIDTH, TIFF_EXIF_HEIGHT = 40962, 40963
TIFF_COMPRESSION, TIFF_STRIP_OFFSETS, TIFF_STRIP_COUNTS = 259, 273, 279
TIFF_JPEG_OFFSET, TIFF_JPEG_LENGTH = 513, 514
EXIF_MAKE, EXIF_MODEL, EXIF_SOFTWARE = 271, 272, 305
EXIF_EXPOSURE, EXIF_APERTURE, EXIF_ISO = 33434, 33437, 34855
EXIF_TAKEN = 36867
EXIF_FOCAL, EXIF_LENS = 37386, 42036
IMAGE_CACHE = {}
IMAGE_SIZE_CACHE = {}


def tiff_value(reader, endian, raw, tcode, count):
    """One TIFF entry: text as a string, rationals as floats, rest as numbers."""
    fmt, size = TIFF_TYPES.get(tcode, (None, 1))
    order = "little" if endian == "<" else "big"
    count = int(count)
    if count <= 0 or count > 4096:
        return None
    total = size * count
    if total > 4:                       # the value lives at an offset
        raw = reader(int.from_bytes(raw[:4], order), total)
        if len(raw) < total:
            return None
    if tcode == 2:                      # ASCII: one NUL terminated string
        return raw[:total].split(b"\x00")[0].decode("latin-1", "replace").strip()
    try:
        if tcode in (5, 10):            # RATIONAL / SRATIONAL
            pairs = struct.unpack("%s%dI" % (endian, count * 2), raw[:total])
            return tuple(a / b if b else None
                         for a, b in zip(pairs[0::2], pairs[1::2]))
        if fmt:
            return struct.unpack("%s%d%s" % (endian, count, fmt), raw[:total])
    except struct.error:
        return None                      # a broken tag must not stop the walk
    return raw[:min(total, 4)]          # unknown type: keep the raw bytes


def tiff_ifds(reader):
    """Every IFD of a TIFF stream as {tag: value}, following links once.

    JPEG EXIF lives in one IFD; raw files spread the image description, the
    thumbnail and the EXIF block over several IFDs, so all of them are walked.
    """
    header = reader(0, 8)
    if len(header) < 8:
        return None
    if header[:2] == b"II":
        endian, order = "<", "little"
    elif header[:2] == b"MM":
        endian, order = ">", "big"
    else:
        return None
    if int.from_bytes(header[2:4], order) != 42:        # classic TIFF only
        return None

    def walk(offset, seen, out):
        for _ in range(16):
            if offset <= 0 or offset in seen:
                return
            seen.add(offset)
            head = reader(offset, 2)
            if len(head) < 2:
                return
            count = int.from_bytes(head, order)
            if count > 1024:
                return
            block = reader(offset, 2 + 12 * count + 4)
            entries = {}
            for i in range(count):
                raw = block[2 + i * 12:2 + i * 12 + 12]
                if len(raw) < 12:
                    break
                value = tiff_value(reader, endian, raw[8:12],
                                   int.from_bytes(raw[2:4], order),
                                   int.from_bytes(raw[4:8], order))
                if value is not None:
                    entries[int.from_bytes(raw[0:2], order)] = value
            out.append(entries)
            offset = int.from_bytes(block[2 + 12 * count:6 + 12 * count],
                                    order)

    ifds, seen = [], set()
    walk(int.from_bytes(header[4:8], order), seen, ifds)
    for entries in list(ifds):
        for tag in TIFF_LINKS:
            value = entries.get(tag)
            if value is None:
                continue
            for sub in (value if isinstance(value, tuple) else (value,)):
                offset = sub[0] if isinstance(sub, tuple) else sub
                if isinstance(offset, (int, float)) and offset not in seen:
                    walk(int(offset), seen, ifds)
    return ifds, endian


def tiff_tag(ifds, tag):
    """First value found for a tag, searching every IFD."""
    for entries in ifds:
        value = entries.get(tag)
        if value is None or (isinstance(value, tuple) and not value):
            continue
        return value
    return None


def tiff_scalar(entries, tag):
    """First value of one IFD entry (tags always unpack to a tuple)."""
    value = entries.get(tag)
    if isinstance(value, tuple):
        value = value[0] if value else None
    return value


def tiff_number(ifds, tag):
    value = tiff_tag(ifds, tag)
    if isinstance(value, tuple):
        value = value[0] if value else None
    if isinstance(value, (int, float)):
        return value
    return None


def tiff_text(ifds, tag):
    value = tiff_tag(ifds, tag)
    return value if isinstance(value, str) and value else None


def tiff_size(ifds):
    """Image size: the EXIF pixel dimensions, else the largest IFD pair.

    Raw files keep a small preview in IFD0 and the real sensor data in a
    SubIFD, so the biggest width/height pair wins.
    """
    width = tiff_number(ifds, TIFF_EXIF_WIDTH)
    height = tiff_number(ifds, TIFF_EXIF_HEIGHT)
    if width and height:
        return width, height
    width = height = 0
    for entries in ifds:
        pair = [entries.get(TIFF_WIDTH), entries.get(TIFF_HEIGHT)]
        pair = [v[0] if isinstance(v, tuple) and v else None for v in pair]
        if pair[0] and pair[1] and pair[0] * pair[1] > width * height:
            width, height = pair
    return (width, height) if width and height else None


def png_size(head):
    if head[:8] == b"\x89PNG\r\n\x1a\n" and len(head) >= 24:
        return (int.from_bytes(head[16:20], "big"),
                int.from_bytes(head[20:24], "big"))
    return None


def gif_size(head):
    if head[:6] in (b"GIF87a", b"GIF89a") and len(head) >= 10:
        return (int.from_bytes(head[6:8], "little"),
                int.from_bytes(head[8:10], "little"))
    return None


def bmp_size(head):
    if head[:2] == b"BM" and len(head) >= 26:
        return (int.from_bytes(head[18:22], "little"),
                int.from_bytes(head[22:26], "little"))
    return None


def webp_size(head):
    if len(head) < 16 or head[:4] != b"RIFF" or head[8:12] != b"WEBP":
        return None
    chunk = head[12:16]
    if chunk == b"VP8 " and len(head) >= 30:   # lossy: two 14-bit LE fields
        return (1 + (int.from_bytes(head[26:28], "little") & 0x3FFF),
                1 + (int.from_bytes(head[28:30], "little") & 0x3FFF))
    if chunk == b"VP8L" and len(head) >= 25:   # lossless: w/h packed in 4 bytes
        bits = int.from_bytes(head[21:25], "little")
        return ((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
    if chunk == b"VP8X" and len(head) >= 30:   # extended: two 3-byte fields
        return (1 + (head[24] | head[25] << 8 | head[26] << 16),
                1 + (head[27] | head[28] << 8 | head[29] << 16))
    return None


def jpeg_size_and_exif(head):
    """Width/height from the first SOF marker plus the EXIF IFDs."""
    i, size, ifds = 2, None, []
    while i + 4 <= len(head):
        if head[i] != 0xFF:
            break
        marker = head[i + 1]
        if marker == 0xFF:
            i += 1
            continue
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg = int.from_bytes(head[i + 2:i + 4], "big")
        if seg < 2:
            break
        payload = head[i + 4:i + 2 + seg]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9,
                      0xCA, 0xCB, 0xCD, 0xCE, 0xCF) and len(payload) >= 5:
            size = (int.from_bytes(payload[3:5], "big"),
                    int.from_bytes(payload[1:3], "big"))
        elif marker == 0xE1 and payload.startswith(b"Exif\x00\x00"):
            parsed = tiff_ifds(lambda off, n: payload[6:][off:off + n])
            if parsed:
                ifds = parsed[0]
        if marker == 0xDA:            # start of scan: metadata is over
            break
        i += 2 + seg
    return size, ifds


def exif_rows(ifds):
    """Camera settings as panel rows; empty when the file carries no EXIF."""
    if not ifds:
        return []
    rows = []
    taken = tiff_text(ifds, EXIF_TAKEN)
    if taken:
        rows.append(["Taken", taken.replace(":", "-", 2)])
    camera = tiff_text(ifds, EXIF_MODEL) or ""
    make = tiff_text(ifds, EXIF_MAKE) or ""
    if camera and make and camera.lower().startswith(make.lower()):
        rows.append(["Camera", camera])
    elif camera or make:
        rows.append(["Camera", (make + " " + camera).strip()])
    lens = tiff_text(ifds, EXIF_LENS)
    if lens:
        rows.append(["Lens", lens])
    exposure = tiff_number(ifds, EXIF_EXPOSURE)
    if exposure:
        rows.append(["Exposure", fmt_exposure(exposure)])
    aperture = tiff_number(ifds, EXIF_APERTURE)
    if aperture:
        rows.append(["Aperture", "f/%s" % fmt_number(aperture)])
    iso = tiff_number(ifds, EXIF_ISO)
    if iso:
        rows.append(["ISO", "%d" % round(iso)])
    focal = tiff_number(ifds, EXIF_FOCAL)
    if focal:
        rows.append(["Focal length", "%s mm" % fmt_number(focal)])
    software = tiff_text(ifds, EXIF_SOFTWARE)
    if software:
        rows.append(["Software", software])
    return rows


def exif_size_oriented(ifds, size):
    """Swap width/height when the EXIF orientation is a 90/270 degree turn."""
    orientation = tiff_number(ifds, TIFF_ORIENTATION) or 1
    if int(orientation) in (5, 6, 7, 8) and size:
        return size[1], size[0]
    return size


def _image_meta(path):
    if os.path.splitext(path)[1].lower() in RAW_IMAGE_EXTS:
        rows = exiftool_meta(path)
        if rows is not None:
            return {"rows": rows}
        # ExifTool could not read it: fall through to the built-in reader
    with open(path, "rb") as f:
        head = f.read(256 * 1024)
        ifds = ()
        size = (png_size(head) or gif_size(head) or bmp_size(head)
                or webp_size(head))
        if not size and head[:2] == b"\xff\xd8":
            size, ifds = jpeg_size_and_exif(head)
        if not size and head[:4] in (b"II\x2a\x00", b"MM\x00\x2a"):
            def reader(offset, length, f=f):
                f.seek(offset)
                return f.read(length)
            parsed = tiff_ifds(reader)
            if parsed:
                ifds, size = parsed[0], tiff_size(parsed[0])
        if not size:
            # HEIC and friends: Pillow can read the size from the header
            size = image_size(path)
        if not size:
            return None
        size = exif_size_oriented(ifds, size)
        rows = [["Dimensions", "%d × %d" % size]]
        megapixels = size[0] * size[1] / 1e6
        if megapixels >= 0.2:
            rows.append(["Resolution", "%.1f MP" % megapixels])
        rows.extend(exif_rows(ifds))
        return {"rows": rows}


def image_meta(path):
    """Dimensions and EXIF rows for an image or a camera raw file."""
    key = _stat_key(path)
    if key is None:
        return None
    cached = IMAGE_CACHE.get(path)
    if cached and cached[0] == key:
        return cached[1]
    try:
        meta = _image_meta(path)
    except (OSError, struct.error, ValueError, UnicodeDecodeError):
        meta = None
    if len(IMAGE_CACHE) > 512:
        IMAGE_CACHE.clear()
    IMAGE_CACHE[path] = (key, meta)
    return meta


# ---- images the browser cannot paint --------------------------------------
# Raw files hold a preview JPEG that any viewer can show, but fetching and
# decoding the full preview for a whole folder listing would be wasteful, so
# the viewer asks for a scaled copy: 25% of the sensor size on the viewer page
# and 5% in the details pane. The scaled copy is cached next to the video
# transcodes, so each file is only reduced once.

IMAGE_SCALE_VIEW = 0.25
IMAGE_CACHE_DIR = os.path.join(tempfile.gettempdir(), "myftp-images")
IMAGE_CACHE_LIMIT = 4 * 1024 * 1024 * 1024
VIDEO_THUMB_WIDTH = 320     # a frame grabs quicker and reads as a thumbnail
IMAGE_LOCKS = {}
IMAGE_LOCKS_GUARD = threading.Lock()
# A folder of many images fires one ?raw=1&scale per tile at once. Decoding a
# full-size image (or grabbing a video frame) is CPU-heavy, and letting them
# all run at once pegs every worker thread so the whole app - navigation, JS,
# other requests - stalls. This caps how many decodes run together; the rest
# wait their turn, so the server keeps serving and thumbnails trickle in.
IMAGE_SEMAPHORE = threading.BoundedSemaphore(
    max(1, (os.cpu_count() or 2) - 1))
PREVIEW_CACHE = {}
EXIFTAG_CACHE = {}
_PIL_IMAGE = None


def pil_image():
    """Pillow when it is installed (optional; ffmpeg is the fallback)."""
    global _PIL_IMAGE
    if _PIL_IMAGE is None:
        try:
            from PIL import Image
            _PIL_IMAGE = Image
        except Exception:                          # ImportError and friends
            _PIL_IMAGE = False
    return _PIL_IMAGE or None


def pil_open(path):
    """Open an image with Pillow, or None when it cannot be read.

    HEIF files need the pillow-heif plugin; its opener is registered with
    Pillow first. Without the plugin the file stays unreadable and the ffmpeg
    fallback (or the type icon) takes over.
    """
    image = pil_image()
    if image is None:
        return None
    if os.path.splitext(path)[1].lower() in HEIF_EXTS:
        try:
            import pillow_heif
        except ImportError:
            return None
        for method in ("register_heif_opener", "register_pillow_heif_opener"):
            register = getattr(pillow_heif, method, None)
            if register is not None:
                register()
                break
    try:
        return image.open(path)
    except Exception:
        return None


def _image_lock(target):
    """One build per cache file, even when tabs/viewers ask at once."""
    with IMAGE_LOCKS_GUARD:
        lock = IMAGE_LOCKS.get(target)
        if lock is None:
            lock = threading.Lock()
            if len(IMAGE_LOCKS) > 128:
                IMAGE_LOCKS.clear()
            IMAGE_LOCKS[target] = lock
    return lock


def _image_cache_key(path, key, width):
    """Stable file name for a scaled copy of path at this width."""
    stamp = "%s|%d|%d|%s" % (os.path.abspath(path), key[0], key[1], width)
    return hashlib.sha256(stamp.encode("utf-8", "replace")).hexdigest()[:20]


def prune_image_cache():
    """Drop the oldest scaled images once the cache grows past the limit."""
    try:
        entries = [(os.path.getmtime(os.path.join(IMAGE_CACHE_DIR, name)),
                    os.path.getsize(os.path.join(IMAGE_CACHE_DIR, name)),
                    name)
                   for name in os.listdir(IMAGE_CACHE_DIR)]
    except OSError:
        return
    total = sum(size for _, size, _ in entries)
    if total <= IMAGE_CACHE_LIMIT:
        return
    entries.sort()
    for _, size, name in entries:
        if total <= IMAGE_CACHE_LIMIT:
            break
        try:
            os.remove(os.path.join(IMAGE_CACHE_DIR, name))
            total -= size
        except OSError:
            continue


def _write_atomic(target, data):
    tmp = target + ".part"
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, target)
        return True
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def _copy_file(src, target):
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.isfile(target):
            return True
        tmp = target + ".part"
        shutil.copyfile(src, tmp)
        os.replace(tmp, target)
        return True
    except OSError:
        return False


def exiftool_preview(path):
    """The preview JPEG a raw file embeds, read with ExifTool.

    Thumbnails, previews and album art read a raw file through this - the
    embedded "5%" preview, never the full sensor frame - and it is what keeps a
    folder of camera files light. The caller (_send_fitted_jpeg) holds the
    image semaphore around it, so the browser's batches of 100 requests are
    bounded; the result is cached, and a raw with no extractable preview
    returns None so the caller can fall back.
    """
    key = _stat_key(path)
    if key is None or not EXIFTOOL:
        return None
    cached = PREVIEW_CACHE.get((EXIFTOOL, path))
    if cached and cached[0] == key:
        return cached[1]
    data = None
    try:
        proc = subprocess.run(
            [EXIFTOOL, "-b", "-PreviewImage", path],
            capture_output=True, timeout=120, check=False,
            creationflags=NO_WINDOW)
        out = proc.stdout
        # only a real JPEG is worth handing on to Pillow
        if out and out[:2] == b"\xff\xd8" and out[-2:] == b"\xff\xd9":
            data = out
    except OSError:
        data = None
    if len(PREVIEW_CACHE) > 256:
        PREVIEW_CACHE.clear()
    PREVIEW_CACHE[(EXIFTOOL, path)] = (key, data)
    return data


def exiftool_tags(path, tags):
    """Read the given tags from a file with ExifTool: {tag: value string}.

    `-f` forces one line per tag, so the values line up with the order asked
    and a missing tag shows up as "-" and is left out. Returns None only when
    ExifTool cannot run at all. Results are cached per file version, since
    several raw reads (size, EXIF) share one file.
    """
    if not EXIFTOOL:
        return None
    key = _stat_key(path)
    if key is None:
        return None
    cached = EXIFTAG_CACHE.get(path)
    if cached and cached[0] == key:
        # a superset taken earlier satisfies any smaller tag set
        have = cached[1]
        if have is None or all(tag in have for tag in tags):
            return have
    args = [EXIFTOOL, "-f", "-s3"]
    for tag in tags:
        args.append("-" + tag)
    args.append(path)
    try:
        proc = subprocess.run(args, capture_output=True, timeout=120,
                              check=False, creationflags=NO_WINDOW)
    except OSError:
        return None
    lines = proc.stdout.decode("utf-8", "replace").split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    values = {}
    for i, tag in enumerate(tags):
        value = lines[i].strip() if i < len(lines) else ""
        if value and value != "-":
            values[tag] = value
    if len(EXIFTAG_CACHE) > 256:
        EXIFTAG_CACHE.clear()
    EXIFTAG_CACHE[path] = (key, values)
    return values


def exiftool_meta(path):
    """Panel rows for a raw file, read with ExifTool: dimensions plus EXIF.

    A raw file's settings live in its EXIF strip, which the built-in TIFF
    reader parses but ExifTool reads more reliably across cameras. None when
    ExifTool could not give a usable size, so the caller falls back. """
    tags = exiftool_tags(path, [
        "ImageWidth", "ImageHeight", "Make", "Model", "Orientation",
        "DateTimeOriginal", "ExposureTime", "FNumber", "ISO", "FocalLength",
        "LensModel", "Lens", "Software"])
    if not tags:
        return None
    try:
        size = (int(tags.get("ImageWidth") or 0),
                int(tags.get("ImageHeight") or 0))
    except ValueError:
        return None
    if size[0] <= 0 or size[1] <= 0:
        return None
    # a 90/270 degree turn swaps the two axes
    orientation = tags.get("Orientation") or ""
    if "90" in orientation or "270" in orientation:
        size = (size[1], size[0])
    rows = [["Dimensions", "%d × %d" % size]]
    megapixels = size[0] * size[1] / 1e6
    if megapixels >= 0.2:
        rows.append(["Resolution", "%.1f MP" % megapixels])
    taken = tags.get("DateTimeOriginal")
    if taken:
        rows.append(["Taken", taken.replace(":", "-", 2)])
    make = tags.get("Make") or ""
    model = tags.get("Model") or ""
    if model and make and model.lower().startswith(make.lower()):
        rows.append(["Camera", model])
    elif make or model:
        rows.append(["Camera", (make + " " + model).strip()])
    lens = tags.get("LensModel") or tags.get("Lens")
    if lens:
        rows.append(["Lens", lens])
    if tags.get("ExposureTime"):
        rows.append(["Exposure", tags["ExposureTime"]])
    if tags.get("FNumber"):
        rows.append(["Aperture", "f/%s" % tags["FNumber"]])
    if tags.get("ISO"):
        rows.append(["ISO", tags["ISO"]])
    if tags.get("FocalLength"):
        focal = tags["FocalLength"].replace("mm", "").strip()
        try:
            focal = fmt_number(float(focal))
        except ValueError:
            pass
        rows.append(["Focal length", "%s mm" % focal])
    if tags.get("Software"):
        rows.append(["Software", tags["Software"]])
    return rows


def preview_jpeg(path):
    """The preview JPEG a raw file embeds, or None when it has none."""
    key = _stat_key(path)
    if key is None:
        return None
    cached = PREVIEW_CACHE.get(path)
    if cached and cached[0] == key:
        return cached[1]
    data = None
    try:
        with open(path, "rb") as f:
            def reader(offset, length):
                f.seek(offset)
                return f.read(length)
            parsed = tiff_ifds(reader)
            if parsed:
                spans = []
                for entries in parsed[0]:
                    offset = tiff_scalar(entries, TIFF_JPEG_OFFSET)
                    length = tiff_scalar(entries, TIFF_JPEG_LENGTH)
                    if offset and length:
                        spans.append((offset, length))
                        continue
                    # older files only say "this strip is JPEG data"
                    if tiff_scalar(entries, TIFF_COMPRESSION) in (6, 7):
                        strip = tiff_scalar(entries, TIFF_STRIP_OFFSETS)
                        if strip:
                            spans.append((strip, tiff_scalar(
                                entries, TIFF_STRIP_COUNTS) or 0))
                if spans:
                    offset, length = max(spans, key=lambda span: span[1])
                    f.seek(offset)
                    data = f.read(min(length, 64 * 1024 * 1024))
                    end = data.find(b"\xff\xd9")           # trim to the EOI
                    if data[:2] != b"\xff\xd8" or end < 0:
                        data = None
                    else:
                        data = data[:end + 2]
    except (OSError, struct.error, ValueError):
        data = None
    if len(PREVIEW_CACHE) > 64:
        PREVIEW_CACHE.clear()
    PREVIEW_CACHE[path] = (key, data)
    return data


def _pil_reduce(source, width, target):
    """Resize source to width px wide with Pillow.

    True when `target`.part now holds the shrunk image, None when the image is
    already that small, False when Pillow cannot help at all.
    """
    img = pil_open(source)
    if img is None:
        return False
    tmp = target + ".part"
    try:
        with img:
            if img.width <= width:
                return None                 # nothing to shrink
            # draft() lets JPEG decode at a reduced resolution (up to 1/8),
            # which is far cheaper than decoding full-size then shrinking -
            # the win for a folder of large edited photos
            try:
                img.draft("RGB", (width, 0))
            except Exception:
                pass
            img = img.convert("RGB") if img.mode not in ("RGB", "L") else img
            height = max(1, round(img.height * width / img.width))
            img = img.resize((width, height), pil_image().LANCZOS)
            img.save(tmp, "JPEG", quality=85, optimize=True, progressive=True)
        return os.path.isfile(tmp) and os.path.getsize(tmp) > 0
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def _thumb_jpeg(source, width, target):
    """Re-encode an image to a JPEG no wider than `width`, never upscaling.

    The grid thumbnails, the details preview and the album art all use this:
    the light JPEG format keeps them small, and an image already at or under
    the width keeps its pixels instead of being shrunk.
    """
    img = pil_open(source)
    if img is None:
        return False
    tmp = target + ".part"
    try:
        with img:
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            if img.width > width:
                # draft() decodes JPEG at a reduced resolution when it is large
                try:
                    img.draft("RGB", (width, 0))
                except Exception:
                    pass
                if img.width > width:
                    height = max(1, round(img.height * width / img.width))
                    img = img.resize((width, height), pil_image().LANCZOS)
            img.save(tmp, "JPEG", quality=85, optimize=True, progressive=True)
        return os.path.isfile(tmp) and os.path.getsize(tmp) > 0
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def _thumb_source(full):
    """A file Pillow can open for a thumbnail.

    A raw file (ARW, CR2, HEIC...) is never decoded to its sensor image here;
    the preview JPEG it embeds - the small "5%" copy cameras store next to the
    full one - is used as the source, which is what keeps a thumbnail light.
    ExifTool reads it first (reliable across every camera format) and the
    built-in TIFF reader is the dependency-free fallback; a raw with no preview
    gives back None so the caller can fall back further.
    """
    ext = os.path.splitext(full)[1].lower()
    if ext not in RAW_IMAGE_EXTS:
        return full
    data = exiftool_preview(full) or preview_jpeg(full)
    if not data:
        return None
    src = os.path.join(IMAGE_CACHE_DIR,
                       _image_cache_key(full, _stat_key(full), 0) + ".jpg")
    if os.path.isfile(src) or _write_atomic(src, data):
        return src
    return None


def _ffmpeg_reduce(src, width, target):
    """Resize with ffmpeg into `target`; True on success."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    tmp = target + ".part"
    try:
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                        "-i", src, "-vf", "scale=%d:-1" % max(1, width),
                        "-frames:v", "1", tmp],
                       capture_output=True, timeout=180, check=True,
                       creationflags=NO_WINDOW)
        ok = os.path.isfile(tmp) and os.path.getsize(tmp) > 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if not ok:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return ok


def scaled_image(path, scale=1.0, native_size=None):
    """A browser-paintable version of an image at `scale` of its own size.

    A full-view request (the viewer, IMAGE_SCALE_VIEW or larger) hands a native
    format straight back - the browser scales that itself. A small request - a
    thumbnail or a preview - is always reduced on the server to a cached JPEG,
    native formats included, so the browser never downloads a full-size photo
    just to shrink it into a tile (which used to freeze a folder of them).
    Raw files hand out their embedded preview JPEG shrunk towards the scaled
    sensor size; anything else is decoded with Pillow, else ffmpeg. The result
    is cached, so each file version is only decoded once. None means the
    server cannot show this file at all.
    """
    ext = os.path.splitext(path)[1].lower()
    if ext in NATIVE_IMAGE_EXTS and scale >= IMAGE_SCALE_VIEW:
        return path
    key = _stat_key(path)
    if key is None:
        return None
    if native_size is None:
        native_size = image_size(path)
    width = int(scale * native_size[0]) if native_size else 0
    target = os.path.join(IMAGE_CACHE_DIR,
                          _image_cache_key(path, key, width) + ".jpg")
    if os.path.isfile(target):
        return target
    with _image_lock(target):
        if os.path.isfile(target):
            return target
        # only the decode is throttled: a cache hit above never reaches here,
        # so re-loading an already-seen folder stays instant
        with IMAGE_SEMAPHORE:
            if ext in RAW_IMAGE_EXTS:
                # the preview JPEG is the source of truth for raw files: read
                # with ExifTool first, falling back to the built-in reader
                source = os.path.join(
                    IMAGE_CACHE_DIR, _image_cache_key(path, key, 0) + ".jpg")
                if not os.path.isfile(source):
                    data = exiftool_preview(path) or preview_jpeg(path)
                    if not data:
                        return None            # no preview: nothing to show
                    if not _write_atomic(source, data):
                        return None
                decodable = True
            else:
                source, decodable = path, False
            if width:
                shrunk = _pil_reduce(source, width, target)
                if shrunk is None:
                    shrunk = _copy_file(source, target) if decodable else False
                elif not shrunk:
                    shrunk = _ffmpeg_reduce(source, width, target)
            else:
                shrunk = _copy_file(source, target) if decodable else False
            if not shrunk and decodable:
                # nothing could decode it into a smaller copy: for a raw file
                # the preview itself is still the best version there is
                shrunk = _copy_file(source, target)
        if shrunk:
            if os.path.isfile(target + ".part"):
                os.replace(target + ".part", target)
            prune_image_cache()
            return target
        # a native image that could not be reduced still shows, full-size
        return path if ext in NATIVE_IMAGE_EXTS else None


def video_thumb(path, width=VIDEO_THUMB_WIDTH):
    """One frame of a video as a small JPEG, for the image grid.

    Lives in the same cache as the scaled images, keyed by width, so a folder
    scrolls smoothly after the first pass and costs one ffmpeg call per file
    version. None means ffmpeg could not produce a frame.
    """
    key = _stat_key(path)
    if key is None:
        return None
    target = os.path.join(IMAGE_CACHE_DIR,
                          "v" + _image_cache_key(path, key, width) + ".jpg")
    if os.path.isfile(target):
        return target
    with _image_lock(target):
        if os.path.isfile(target):
            return target
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return None
        tmp = target + ".part"        # ffmpeg is told the muxer explicitly
        try:
            os.makedirs(IMAGE_CACHE_DIR, exist_ok=True)
            with IMAGE_SEMAPHORE:     # one frame grab a machine core at a time
                subprocess.run(
                    [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                     "-i", path, "-vf", "scale=%d:-1" % max(1, width),
                     "-frames:v", "1", "-f", "image2",
                     "-c:v", "mjpeg", tmp],
                    capture_output=True, timeout=120, check=False,
                    creationflags=NO_WINDOW)
            if os.path.isfile(tmp) and os.path.getsize(tmp) > 0:
                os.replace(tmp, target)
                prune_image_cache()
                return target
            if os.path.isfile(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return None


def image_size(path):
    """(width, height) of an image, decoding as little as possible."""
    ext = os.path.splitext(path)[1].lower()
    key = _stat_key(path)
    if key is None:
        return None
    cached = IMAGE_SIZE_CACHE.get(path)
    if cached and cached[0] == key:
        return cached[1]
    size = None
    if ext in RAW_IMAGE_EXTS:
        tags = exiftool_tags(path, ["ImageWidth", "ImageHeight"])
        if tags:
            try:
                w = int(tags.get("ImageWidth") or 0)
                h = int(tags.get("ImageHeight") or 0)
                if w > 0 and h > 0:
                    size = (w, h)
            except ValueError:
                size = None
        if not size:
            try:
                with open(path, "rb") as f:
                    def reader(offset, length):
                        f.seek(offset)
                        return f.read(length)
                    parsed = tiff_ifds(reader)
                    size = tiff_size(parsed[0]) if parsed else None
            except (OSError, struct.error, ValueError):
                size = None
    if not size:
        img = pil_open(path)
        if img is not None:
            try:
                with img:
                    size = (img.width, img.height)
            except Exception:
                size = None
    if len(IMAGE_SIZE_CACHE) > 256:
        IMAGE_SIZE_CACHE.clear()
    IMAGE_SIZE_CACHE[path] = (key, size)
    return size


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


def section_buttons(active="", lan_base=""):
    """About / Logs / Upload / Share buttons shown in the header menu.

    About and Logs open in an in-page dialog; the full pages are still
    reachable at ?about and ?logs. Upload opens the upload dialog and Share
    copies a link that uses the LAN address, so it works on other devices.

    The order matches the folder template's menu: Download, Upload, Share,
    Details, Logs, About.
    """
    parts = []
    parts.append('<button class="btn" id="upload-btn" type="button" '
                 'title="Upload files or a folder into the SHARED '
                 'directory"><span class="mi">\U0001F4E4</span>'
                 '<span class="btn-text">Upload</span></button>')
    parts.append(f'<button class="btn" id="share-url-btn" type="button" '
                 f'title="Copy a link other devices can open" '
                 f'data-base="{html.escape(lan_base)}">'
                 f'<span class="mi">\U0001F517</span>'
                 f'<span class="btn-text">Share</span></button>')
    for key, label in (("logs", "\U0001F4DC Logs"),
                       ("about", "\u2139\uFE0F About")):
        cls = "btn active" if key == active else "btn"
        icon, _, text = label.partition(" ")
        parts.append(f'<button class="{cls}" id="{key}-btn" type="button" '
                     f'aria-current="{"page" if key == active else "false"}">'
                     f'<span class="mi">{icon}</span>'
                     f'<span class="btn-text">{text.strip()}</span></button>')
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
    parts = [urllib.parse.quote(p)
             for p in rel_path.replace(os.sep, "/").split("/") if p]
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


def sibling_videos(full_path, rel_path, qs=""):
    """Every video next to this one, in name order, for the player arrows.

    qs carries the listing the file was opened from (sort, order, search) the
    way the image arrows' URLs do, so stepping to another video keeps the way
    back to that listing - filtered as you left it - intact.
    """
    dir_path = os.path.dirname(full_path)
    folder = ("%s/" % os.path.dirname(rel_path)).replace("\\", "/")
    name = os.path.basename(full_path)
    try:
        names = sorted((f for f in os.listdir(dir_path)
                        if not is_hidden_name(f)
                        and os.path.isfile(os.path.join(dir_path, f))),
                       key=lambda n: n.lower())
    except OSError:
        names = [name]
    videos = [n for n in names if file_kind(n) == "video"]
    if name not in videos:
        videos.insert(0, name)       # keep the playing file reachable
    suffix = ("?" + qs) if qs else ""
    return {"index": videos.index(name),
            "videos": [{"name": n, "href": link_for(folder + n) + suffix}
                       for n in videos]}


class Handler(BaseHTTPRequestHandler):
    root = os.getcwd()
    server_version = "FolderServer/1.0"

    # ---- helpers -------------------------------------------------------
    def split_url(self, url_path):
        """Map a URL path to (virtual path, filesystem path).

        The first segment is always a served folder name, so the browser sees
        /Pictures/2024 while the file stays where it is on disk. The home page
        (an empty path) has no filesystem path: it lists the served folders.
        Either is None when the path is outside every served folder.
        """
        path = urllib.parse.unquote(urllib.parse.urlsplit(url_path).path)
        path = path.lstrip("/")
        if not path:
            return "", None
        name, _, rest = path.partition("/")
        real = SHARE_LOOKUP.get(name.lower())
        if real is None:
            return None, None
        base = SHARES[real]
        # a share can be a whole drive ("S:\"), which already ends in a
        # separator - comparing against the stripped root keeps that a plain
        # directory too
        root = base.rstrip("/\\")
        rest = rest.rstrip("/")
        if not rest:
            return real, base
        full = os.path.normpath(os.path.join(base, rest))
        # Prevent directory traversal outside the served folder.
        if full not in (base, root) and not full.startswith(root + os.sep):
            return None, None
        return "%s/%s" % (real, rest.replace(os.sep, "/")), full

    def resolve(self, url_path):
        """Filesystem path for a URL, or None (outside every share, or the
        home page, which itself is not a folder)."""
        return self.split_url(url_path)[1]

    def rel_of(self, full):
        """Virtual path of a filesystem path: Share/sub/path."""
        for name, base in SHARES.items():
            # a share can be a whole drive, whose path already ends in a
            # separator - see split_url
            root = base.rstrip("/\\")
            if full == base:
                return name
            if full.startswith(root + os.sep):
                return "%s/%s" % (name, os.path.relpath(full, base)
                                  .replace(os.sep, "/"))
        return ""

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
        # only persist an explicit choice, so a fresh install stays untouched
        if requested_sort and (sort_key != stored["sort"] or order != stored["order"]):
            save_view_config({"sort": sort_key, "order": order})
        return sort_key, order

    def send_listing(self, dir_path, rel, unavailable=False, music_popup=False,
                      shuffle=False, query=""):
        """Render a folder listing.

        dir_path is None for the home page, which lists the served folders
        themselves (the folder names are the entries, shown as folders). A
        folder that is not mounted right now (an unplugged drive) gets a
        short page saying so instead of an error. music_popup opens the
        playlist of a music folder as a popup on top of this same listing,
        and query is the live search term.
        """
        home = dir_path is None
        sort_key, order = self.sort_state()
        if unavailable or (not home and not os.path.isdir(dir_path)):
            # nothing to zip or upload into while the folder is gone
            return self._send_folder_page(
                rel, sort_key, order,
                '<p class="empty">This folder is not available right now - the '
                'drive it lives on is probably not connected. It shows up again '
                'as soon as the drive is back.</p>',
                plain=True)

        try:
            items = ([n for n in SHARES if n not in HIDDEN_SHARES]
                     if home else os.listdir(dir_path))
        except OSError:
            return self.send_error(403, "Permission denied")

        if home:
            # the home page lists the served folders themselves
            dirs, files = list(items), []
        else:
            dirs = [i for i in items
                    if os.path.isdir(os.path.join(dir_path, i))]
            files = [i for i in items
                     if not os.path.isdir(os.path.join(dir_path, i))]

        # Windows folder metadata and dot files are never interesting here.
        dirs = [i for i in dirs if not is_hidden_name(i)]
        files = [i for i in files if not is_hidden_name(i)]

        sort_key, order = self.sort_state()
        stats = {}
        for name in dirs + files:
            if home:
                try:
                    stats[name] = (0, os.path.getmtime(SHARES[name]))
                except OSError:
                    stats[name] = (0, 0)
                continue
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
        ordered = dirs + files
        qs = "?sort=%s&order=%s" % (sort_key, order)
        # A file opened out of a filtered listing carries that filter in its own
        # URL: the viewer reads it back to know which files the listing showed,
        # which is what its arrows walk, and every way back to the listing lands
        # on it still filtered. A folder does not - walking into one opens a
        # fresh listing, and a search inherited from the parent would only hide
        # everything in it (the parent matched on folder names the child's files
        # do not carry).
        qs_file = qs
        if query:
            qs_file += "&q=" + urllib.parse.quote(query, safe="")

        if home:
            # the root page groups its two kinds of card: the served folders,
            # and apart from them the uploads folder
            tiles = [self._home_tile(name, link_for(name, trailing_slash=True)
                                     + qs, SHARES[name],
                                     not os.path.isdir(SHARES[name]),
                                     stats[name]) for name in ordered]
            blocks = [self._home_group(SERVED_LABEL, tiles)
                      if tiles else
                      '<p class="empty">No folders are being served.</p>']
            uploads = self._uploads_block(qs)
            if uploads:
                blocks.append(uploads)
            groups_html = "\n".join(blocks)
            return self._send_folder_page(rel, sort_key, order, groups_html,
                                          plain=True)

        # group by modification date, newest group first
        groups = {}
        for name in ordered:
            try:
                key = date_group(stats[name][1])
            except (OverflowError, OSError, ValueError):
                key = "older"
            groups.setdefault(key, []).append(name)

        blocks = []
        for key, label in DATE_GROUPS:
            names = groups.get(key)
            if not names:
                continue
            tiles = []
            for name in names:
                full = os.path.join(dir_path, name) if not home else None
                is_dir = True if home else os.path.isdir(full)
                q = link_for("%s/%s" % (rel, name) if rel else name,
                             trailing_slash=is_dir)
                size = "" if is_dir else human_size(stats[name][0])
                icon = (SHARE_ICON if home else
                        ("\U0001F4C1" if is_dir else
                        {"image": "\U0001F5BC", "video": "\U0001F3AC",
                         "audio": "\U0001F3B5", "pdf": "\U0001F4D8",
                         "text": "\U0001F4C4", "file": "\U0001F4C4",
                         "download": "\U0001F4E6"}[file_kind(name, full)]))
                try:
                    when = datetime.fromtimestamp(stats[name][1]).strftime(
                        "%Y-%m-%d %H:%M")
                except (OverflowError, OSError, ValueError):
                    when = "?"
                tiles.append(self._tile(
                    name=name, href=f"{q}{qs_file if not is_dir else qs}",
                    icon=icon, size=size, when=when,
                    kind="folder" if is_dir else file_kind(name, full),
                    full=full, is_dir=is_dir, stats=stats[name],
                    unavailable=(home and not os.path.isdir(SHARES[name]))))
            blocks.append(
                '<details class="group" open>\n'
                f' <summary><span class="chev"></span>'
                f'<span class="gname">{label}</span>'
                f'<span class="gcount">{len(names)}</span></summary>\n'
                ' <div class="grid">\n' + "\n".join(tiles) + '\n </div>\n'
                '</details>')

        groups_html = "\n".join(blocks) if blocks else \
            '<p class="empty">This folder is empty.</p>'
        # an image folder gets a slideshow button in front of the search box;
        # it plays the folder's images, one every few seconds
        slideshow = ("" if home or not os.path.isdir(dir_path)
                     or not folder_is_image(dir_path) else
                     '<a class="btn slideshow-btn" href="?slideshow=1" '
                     'title="Play every image in this folder as a slideshow">'
                     '<span class="mi">\u25B6</span>'
                     '<span class="btn-text">Play Slideshow</span></a>')
        return self._send_folder_page(rel, sort_key, order, groups_html,
                                      plain=home,
                                      music_popup=self.music_popup_html(
                                          dir_path, shuffle) if music_popup
                                      else "", query=query,
                                      slideshow=slideshow)

    def _send_folder_page(self, rel, sort_key, order, groups_html,
                          plain=False, music_popup="", query="", slideshow=""):
        """Fill the folder template around an already built grid.

        plain=True drops the folder-only actions (zip download, upload): the
         home page and a folder that is not available have neither, and
         music_popup carries the playlist popup over the listing. query is the
         live search term, which only lives in the URL - the listing itself is
         always complete, so a browser reload keeps the filter. slideshow is
         the image folder's slideshow button.
        """
        display = "/" if not rel else "/" + rel
        crumbs = breadcrumbs(rel, crumb_query(self.path))
        zip_btn = ("" if plain else
                   '<a class="btn" href="?zip=1" data-mp-dl data-mp-name="%s" '
                   'title="Download this whole folder as a zip archive">'
                   '<span class="mi">\U0001F4E5</span>'
                   '<span class="btn-text">Download whole folder as Zip</span></a>'
                   % html.escape(os.path.basename(rel.rstrip("/")) or "Home",
                                 quote=True))
        search_box = ("" if plain else
                      '<input class="fsearch" id="folder-search" type="search" '
                      f'value="{html.escape(query, quote=True)}" '
                      'placeholder="\U0001F50D Search" '
                      'title="Filter this folder (Esc clears)" '
                      'autocomplete="off" spellcheck="false">')
        opts = "".join(
            f'<option value="{k}"{" selected" if k == sort_key else ""}>{lab}</option>'
            for k, lab in (("name", "Name"), ("size", "Size"), ("mtime", "Date")))
        sort_box = (
            '<span class="sortbox" title="Sort">'
            # arrow first so it lines up with the other menu icons
            f'<a class="sortdir" id="sort-dir" '
            f'href="?sort={sort_key}&order={"desc" if order == "asc" else "asc"}" '
            f'title="Reverse order">'
            f'{"\U0001F53C" if order == "asc" else "\U0001F53D"}</a>'
            f'<span class="sortlabel">Order by</span>'
            f'<select class="sortsel" id="sort-key" aria-label="Sort by">{opts}</select>'
            '</span>')
        page = PAGE_TEMPLATE.replace("%%PATH%%", html.escape(display))
        page = page.replace("<body>",
                            '<body data-infer-version="%d">' % INFER_VERSION)
        page = page.replace("%%CRUMBS%%", crumbs)
        page = page.replace("%%GROUPS%%", groups_html)
        page = page.replace("%%TITLE%%", "myFTP - " + html.escape(display))
        page = page.replace("%%ACTIONS%%", section_buttons(lan_base=self.lan_base()))
        page = page.replace("%%FOLDERDL%%", zip_btn)
        page = page.replace("%%MUSICPOP%%", music_popup)
        page = page.replace("%%SORTBOX%%", sort_box)
        page = page.replace("%%SEARCH%%", search_box)
        page = page.replace("%%SLIDESHOW%%", slideshow)
        # uploads always land in the one (hidden) uploads folder
        page = page.replace("%%UPLOAD%%", "/" + UPLOAD_SHARE_NAME)
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---- folder download (zip) ------------------------------------------
    class _ZipWriter:
        """Non-seekable wrapper so zipfile streams straight to the client."""

        def __init__(self, handler):
            self.handler = handler
            self.count = 0

        def write(self, data):
            if not data:
                return 0
            self.handler.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
            self.count += len(data)
            return len(data)

        def flush(self):
            try:
                self.handler.wfile.flush()
            except (OSError, ValueError):
                pass

        def seekable(self):
            return False

        def tell(self):
            return self.count

    def _zip_response(self, base, add_entries):
        """Stream a zip of whatever `add_entries(zf)` adds, named after `base`."""
        import zipfile
        try:
            self.wfile.write(
                b"HTTP/1.1 200 OK\r\n"
                b"Server: %s\r\n"
                b"Date: %s\r\n"
                b"Content-Type: application/zip\r\n"
                b'Content-Disposition: attachment; filename="%s.zip"\r\n'
                b"Cache-Control: no-store\r\n"
                b"Transfer-Encoding: chunked\r\n"
                b"Connection: close\r\n"
                b"\r\n" % (self.version_string().encode("latin-1"),
                           self.date_time_string().encode("latin-1"),
                           urllib.parse.quote(base or "folder")
                           .encode("ascii", "ignore") or b"folder"))
        except OSError:
            return
        self.wfile.flush()
        self.close_connection = True
        sent = 0
        try:
            writer = self._ZipWriter(self)
            with zipfile.ZipFile(writer, "w", zipfile.ZIP_DEFLATED) as zf:
                sent = add_entries(zf)
            self.wfile.write(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        if LOG.handlers:
            LOG.info("zipped %d entries from %s", sent, base)

    def send_folder_zip(self, dir_path, rel):
        base = os.path.basename(rel) or os.path.basename(
            os.path.normpath(dir_path)) or "root"

        def add(zf):
            sent = 0
            for root, dirnames, filenames in os.walk(dir_path):
                dirnames[:] = sorted(
                    d for d in dirnames if not is_hidden_name(d))
                for name in sorted(filenames):
                    if is_hidden_name(name):
                        continue
                    full = os.path.join(root, name)
                    if not os.path.isfile(full):
                        continue
                    arc = "%s/%s" % (
                        base,
                        os.path.relpath(full, dir_path)
                        .replace(os.sep, "/"))
                    try:
                        zf.write(full, arcname=arc)
                        sent += 1
                    except OSError:
                        continue
            return sent

        self._zip_response(base, add)

    def send_paths_zip(self, paths, base):
        """?zip=1&p=<virtual rel>&... - zip only the chosen items (files or
        whole folders), each under its own name; a folder keeps its subtree.
        Paths are resolved against the served folders, so nothing outside them
        can be pulled in."""
        base = base or "selection"

        def add(zf):
            sent = 0
            for rel in paths:
                r, full = self.split_url("/" + rel.lstrip("/"))
                if r is None or full is None:
                    continue
                if os.path.isdir(full):
                    name = os.path.basename(full.rstrip("/\\"))
                    for root, dirnames, filenames in os.walk(full):
                        dirnames[:] = sorted(
                            d for d in dirnames if not is_hidden_name(d))
                        for fname in sorted(filenames):
                            if is_hidden_name(fname):
                                continue
                            one = os.path.join(root, fname)
                            if not os.path.isfile(one):
                                continue
                            arc = name + "/" + os.path.relpath(
                                one, full).replace(os.sep, "/")
                            try:
                                zf.write(one, arcname=arc)
                                sent += 1
                            except OSError:
                                continue
                elif os.path.isfile(full):
                    try:
                        zf.write(full, arcname=os.path.basename(full))
                        sent += 1
                    except OSError:
                        continue
            return sent

        self._zip_response(base, add)

    # ---- download confirmation: what a download would total --------------
    def _size_of_paths(self, rels):
        """(bytes, files) across a set of virtual paths; folders count their
        whole subtree, hidden names skipped, nothing outside the shares."""
        total, count = 0, 0
        for rel in rels:
            r, full = self.split_url("/" + rel.lstrip("/"))
            if r is None or full is None:
                continue
            if os.path.isdir(full):
                for root, dirnames, filenames in os.walk(full):
                    dirnames[:] = [d for d in dirnames
                                   if not is_hidden_name(d)]
                    for name in filenames:
                        if is_hidden_name(name):
                            continue
                        one = os.path.join(root, name)
                        try:
                            if os.path.isfile(one):
                                total += os.path.getsize(one)
                                count += 1
                        except OSError:
                            continue
            else:
                try:
                    if os.path.isfile(full):
                        total += os.path.getsize(full)
                        count += 1
                except OSError:
                    continue
        return total, count

    def send_sizecheck(self, full, query=None):
        """?sizecheck=1 - the total size a matching download would produce, so
        the confirm popup can show it. Same targets as the zip: one file, a
        whole folder, or the p=... selection."""
        paths = (query.get("p") if query else None) or []
        if paths:
            total, count = self._size_of_paths(paths)
        elif os.path.isdir(full):
            total, count = self._size_of_paths([self.rel_of(full)])
        elif os.path.isfile(full):
            try:
                total, count = os.path.getsize(full), 1
            except OSError:
                total, count = 0, 0
        else:
            total, count = 0, 0
        self.send_json(200, {"bytes": total, "files": count})

    # ---- details panel metadata -----------------------------------------
    def send_file_meta(self, full):
        """JSON metadata for the details panel: runtime, dimensions, EXIF.

        Rows arrive preformatted, the same way the listing already ships
        sizes and dates, so the panel only has to render them.
        """
        name = os.path.basename(full)
        kind = file_kind(name, full)
        meta = None
        if kind in ("video", "audio"):
            meta = media_meta(full)
        elif kind == "image":
            meta = image_meta(full)
        art = None
        # cover art: a song has it next to itself, a folder inside itself
        if os.path.isdir(full):
            art_folder = full
        elif kind == "audio":
            art_folder = os.path.dirname(full)
        else:
            art_folder = None
        art_name = album_art(art_folder)
        art = None
        if art_name:
            # fitted to the pane's box, never shrunk if already small
            art = link_for(self.rel_of(os.path.join(art_folder, art_name))) \
                + "?raw=1&thumb=1"
        self.send_json(200, {"kind": kind, "meta": meta or {"rows": []},
                             "art": art})

    # ---- download a raw image as JPEG -----------------------------------
    def send_jpeg(self, full):
        """?jpg=1 saves a camera raw / HEIC / TIFF file as a JPEG.

        A raw file is never decoded to the sensor image here: its embedded
        preview is the best quality the server can give without a raw
        engine, and it is the same JPEG the viewer and the pane already
        use - only at full size.
        """
        name = os.path.basename(full)
        ext = os.path.splitext(name)[1].lower()
        if ext in NATIVE_IMAGE_EXTS:
            return self.send_json(400, {
                "error": "this file is already an image the browser shows"})
        if file_kind(name, full) != "image":
            return self.send_json(400, {"error": "not an image file"})
        path = scaled_image(full, 1.0)
        if path is None:
            return self.send_json(501, {
                "error": "this image cannot be decoded on the server; "
                         "install Pillow or ffmpeg"})
        jpg_name = os.path.splitext(name)[0] + ".jpg"
        return self.send_file(path, inline=False, cache="no-cache",
                              download_name=jpg_name)

    # ---- scaled images (raw, HEIC, TIFF, ...) ---------------------------
    def send_scaled_image(self, full, scale, fit=None):
        """?raw=1&scale=0.25 - an image version the browser can paint.

        Formats the browser shows itself are served untouched; everything
        else (camera raw, HEIC, TIFF, PSD...) is reduced to a share of its
        own size, which is what keeps a folder of raw files light.

        With fit set (?raw=1&thumb=1) the image becomes a JPEG no wider than
        the box but is never upscaled, so a small photo keeps its pixels while
        a large one never stays large. Something the server cannot decode at
        all (an SVG) is handed back as it is.
        """
        if file_kind(os.path.basename(full), full) != "image":
            return self.send_json(400, {"error": "not an image file"})
        try:
            if fit is not None:
                return self._send_fitted_jpeg(full, fit)
            scale = float(scale)
            if not 0.01 <= scale <= 1.0:
                return self.send_error(400, "scale must be between 0.01 and 1")
            path = scaled_image(full, scale)
        except (TypeError, ValueError):
            return self.send_error(400, "bad scale")
        if path is None:
            return self.send_json(501, {
                "error": "this image cannot be decoded on the server; "
                         "install Pillow or ffmpeg"})
        return self.send_file(path, inline=True, cache="no-cache")

    def _send_fitted_jpeg(self, full, fit):
        """Serve a JPEG no wider than `fit` px, never upscaled, cached.

        Thumbnails, details previews and album art all come through here: an
        image already at or under the box keeps its pixels (only re-encoded),
        a larger one is reduced to fit, and JPEG keeps every square light.
        A camera raw file is read through the preview JPEG it embeds (that is
        the "5% of the file" the browser can actually paint), then fitted the
        same way. Something with no decodable raster at all - an SVG, or a raw
        with no preview - is sent back as itself. """
        key = _stat_key(full)
        target = os.path.join(IMAGE_CACHE_DIR,
                              _image_cache_key(full, key, fit) + ".jpg")
        if os.path.isfile(target):
            return self.send_file(target, inline=True, cache="no-cache")
        # A cache hit above never reaches here, so a re-opened folder stays
        # instant; the exiftool read (a raw file's preview) and the Pillow
        # resize below are bounded together here, so the browser's batches of
        # 100 requests never flood the machine.
        with IMAGE_SEMAPHORE:
            try:
                os.makedirs(IMAGE_CACHE_DIR, exist_ok=True)
            except OSError:
                pass
            source = _thumb_source(full)
            if source is not None:
                with _image_lock(target):
                    if os.path.isfile(target):
                        return self.send_file(target, inline=True,
                                              cache="no-cache")
                    made = _thumb_jpeg(source, fit, target)
                    if made and os.path.isfile(target + ".part"):
                        os.replace(target + ".part", target)
                        prune_image_cache()
                        return self.send_file(target, inline=True,
                                              cache="no-cache")
                    # could not be resized: hand over the closest paintable
                    # source (a raw's preview, or the native file itself)
                    return self.send_file(source, inline=True, cache="no-cache")
        # no decodable raster (SVG, a raw with no preview): the original
        return self.send_file(full, inline=True, cache="no-cache")

    # ---- a video frame for the thumbnail grid ---------------------------
    def send_video_frame(self, full):
        """?raw=1&frame=1 - one frame of a video as a small JPEG.

        Only used inside an image folder, where the grid shows everything as
        a thumbnail rather than mixing squares with icons.
        """
        if file_kind(os.path.basename(full), full) != "video":
            return self.send_json(400, {"error": "not a video file"})
        path = video_thumb(full)
        if path is None:
            return self.send_json(501, {"error": "ffmpeg is needed for a "
                                                "video thumbnail"})
        return self.send_file(path, inline=True, cache="no-cache")

    # ---- viewer page ---------------------------------------------------
    def send_viewer(self, rel_path, full):
        q = link_for(rel_path)
        raw = q + "?raw=1"
        kind = file_kind(rel_path, full)
        media = ""
        popup = ""
        if kind == "image":
            # raw formats hand out their own preview JPEG scaled down;
            # the arrows walk through every image in this folder
            media = IMAGE_TEMPLATE
            media = media.replace("%%SRC%%", html.escape(
                f"{q}?raw=1&scale={IMAGE_SCALE_VIEW}"))
            media = media.replace("%%ALT%%", html.escape(rel_path))
            nav = self.sibling_images(full, rel_path)
            # arriving from the folder's Slideshow button: play each image for
            # a few seconds (the viewer auto-advances)
            if urllib.parse.parse_qs(
                    urllib.parse.urlsplit(self.path).query).get("slideshow"):
                nav["slideshow"] = True
            media = media.replace("%%NAV%%", json.dumps(
                nav).replace("<", "\\u003c"))
        elif kind == "video":
            subtitle = find_subtitle(full)
            sub_url = (link_for(os.path.join(
                os.path.dirname(rel_path), subtitle).replace(os.sep, "/"))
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
            media = media.replace("%%NAV%%", json.dumps(
                sibling_videos(full, rel_path,
                               crumb_query(self.path))).replace("<", "\\u003c"))
        elif kind == "audio":
            # one song plays in the same popup player as a whole folder
            media = ""
            popup = self.music_popup_html(os.path.dirname(full), only=full)
        elif kind == "pdf":
            # Rendered in-page with PDF.js (static/pdf-viewer.js). Phones and
            # tablets only paint page 1 of an <iframe>, and the native viewer
            # has no controls we can style, so we draw it ourselves.
            media = PDF_TEMPLATE.replace("%%PDFURL%%", json.dumps(f"{q}?raw=1"))
        elif kind == "text":
            media = (TEXT_TEMPLATE
                     .replace("%%EDSRC%%", json.dumps(f"{q}?raw=1"))
                     .replace("%%EDNAME%%", json.dumps(rel_path)))
        else:
            media = (f'<p>No preview for this file type.</p>'
                     f'<a class="btn" href="{raw}" download '
                     f'data-mp-dl data-mp-name="{html.escape(os.path.basename(rel_path), quote=True)}"'
                     f'>Download</a>')

        open_btn = (f'<a class="btn" href="{raw}" target="_blank" rel="noopener">'
                    f'Open</a>' if kind == "pdf" else "")
        # raw, HEIC and TIFF images get a JPEG save next to the plain
        # download, since they are the formats no computer shows by default
        ext = os.path.splitext(rel_path)[1].lower()
        jpg_btn = (f'<a class="btn" href="{q}?jpg=1" download data-mp-dl '
                   f'data-mp-name="{html.escape(os.path.basename(rel_path), quote=True)}" '
                   f'title="Save {html.escape(os.path.basename(rel_path))} '
                   f'as a JPEG"><span class="mi">\U0001F5BC\uFE0F</span>'
                   f'<span class="btn-text">Save as JPG</span></a>'
                   if kind == "image" and ext not in NATIVE_IMAGE_EXTS else "")
        # same breadcrumbs as the folder view: Home / ... / this file
        crumbs = breadcrumbs(rel_path, crumb_query(self.path))
        icon = {"image": "\U0001F5BC", "video": "\U0001F3AC",
                "audio": "\U0001F3B5", "pdf": "\U0001F4D8", "text": "\U0001F4C4",
                "file": "\U0001F4C4", "download": "\U0001F4E6"}[kind]
        crumbs = crumbs.replace(
            '<span class="crumb current" aria-current="page">',
            '<span class="crumb current" aria-current="page">'
            f'<span class="cicon">{icon}</span>')
        page = (VIEWER_TEMPLATE
                .replace("%%MEDIA%%", media)
                .replace("%%NAME%%", html.escape(rel_path))
                .replace("%%HREF%%", q)
                .replace("%%OPEN%%", open_btn + jpg_btn)
                .replace("%%CRUMBS%%", crumbs)
                .replace("%%ACTIONS%%", section_buttons(lan_base=self.lan_base()))
                # uploads always land in the one (hidden) uploads folder
                .replace("%%UPLOAD%%", "/" + UPLOAD_SHARE_NAME)
                .replace("%%MUSICPOP%%", popup)
                .replace("%%VCLASS%%",
                         " pdfview" if kind == "pdf"
                         else (" videoview" if kind == "video"
                               else (" imgview" if kind == "image"
                                     else (" editview" if kind == "text" else ""))))
                .replace("%%BODYCLASS%%",
                          "pdf" if kind == "pdf"
                          else ("video" if kind == "video"
                                else ("image" if kind == "image"
                                      else ("text" if kind == "text" else "")))))
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---- music player popup ----------------------------------------------
    def music_popup_html(self, dir_path, shuffle=False, only=None):
        """The playlist popup markup, shown on top of the current page.

        A whole folder is the queue; `only` plays a single audio file instead
        (the file page uses it, so opening a song uses the same player).

        Tracks are always sent in folder order: the browser shuffles them from
        a seed it keeps in the URL, so the same ?shuffle=1&seed=... link
        always produces the same queue on any device.

        Durations are only carried when a track has been probed before - one
        ffprobe per track would hold a big folder's page for minutes. The
        missing ones are fetched right after, from ?durations=1, which runs
        them off the page path.
        """
        tracks = [only] if only else music_tracks(dir_path)
        nav = []
        for path in tracks:
            href = link_for(self.rel_of(path))
            art_name = album_art(os.path.dirname(path))
            probed = INFO_CACHE.get(path)
            dur = None
            if probed and probed[0] == _stat_key(path):
                dur = (probed[1] or {}).get("duration")
            nav.append({
                "name": os.path.basename(path),
                "rel": self.rel_of(path),
                "href": href,
                "src": href + "?raw=1",
                "art": (link_for(self.rel_of(
                    os.path.join(os.path.dirname(path), art_name)))
                    + "?raw=1&thumb=1") if art_name else None,
                "dur": dur,
            })
        folder_art = album_art(dir_path)
        name = (os.path.basename((only or dir_path).rstrip("\\/")) or "music")
        # a single song has nothing else on the page to go back to, so it gets
        # no close button
        close = ("" if only else
                 '<button class="mp-close" id="music-close" type="button" '
                 'title="Close the player">&times;</button>')
        return (MUSIC_TEMPLATE
                .replace("%%NAME%%", html.escape(name))
                .replace("%%CLOSE%%", close)
                .replace("%%NAV%%", json.dumps(
                    {"tracks": nav, "solo": bool(only),
                     "shuffle": bool(shuffle),
                     "folderArt": (link_for(self.rel_of(
                         os.path.join(dir_path, folder_art)))
                         + "?raw=1&thumb=1") if folder_art else None,
                     "durations": None if only else
                     link_for(self.rel_of(dir_path),
                              trailing_slash=True) + "?durations=1"})
                    .replace("<", "\\u003c")))

    # ---- playlist runtimes ----------------------------------------------
    def send_durations(self, full):
        """?durations=1 - {relative path: seconds} for a folder's tracks.

        This is what the playlist uses to show its total runtime, and it runs
        off the page path: the popup opens at once with the tracks it has and
        the missing lengths arrive here, one ffprobe per track but a handful at
        a time so a large folder does not block anything.
        """
        tracks = music_tracks(full)
        missing = [p for p in tracks if not cached_duration(p)]
        if missing:
            with concurrent.futures.ThreadPoolExecutor(
                    max_workers=MUSIC_DURATION_WORKERS) as pool:
                list(pool.map(ffprobe_info, missing))
        out = {}
        for path in tracks:
            info = ffprobe_info(path)
            if info and info.get("duration"):
                out[self.rel_of(path)] = info["duration"]
        return self.send_json(200, {"durations": out})

    # ---- image viewer navigation ----------------------------------------
    def sibling_images(self, full_path, rel_path):
        """Every image next to this one, in listing order, for the arrows.
        Each entry carries the page URL and the viewer URL (already scaled),
        so moving to the next image is a src swap, not a page load. Folders
        and hidden files never appear.
        """
        name = os.path.basename(full_path)
        dir_path = os.path.dirname(full_path)
        rel_dir = (os.path.dirname(rel_path) + "/").replace("//", "")
        try:
            files = [f for f in os.listdir(dir_path)
                     if not is_hidden_name(f)
                     and os.path.isfile(os.path.join(dir_path, f))]
        except OSError:
            files = [name]
        sort_key, order = self.sort_state()
        stats = {}
        for f in files:
            try:
                stats[f] = (os.path.getsize(os.path.join(dir_path, f)),
                            os.path.getmtime(os.path.join(dir_path, f)))
            except OSError:
                stats[f] = (0, 0)

        def sort_key_fn(f):
            if sort_key == "size":
                return (stats[f][0], f.lower())
            if sort_key == "mtime":
                return (stats[f][1], f.lower())
            return (f.lower(),)

        files.sort(key=sort_key_fn, reverse=(order == "desc"))
        images = [f for f in files if file_kind(f) == "image"]
        if name not in images:
            images.insert(0, name)       # keep the current file reachable
        at = images.index(name)
        nav = []
        # the listing this file was opened from rides along: the viewer writes
        # these URLs into the address bar as you walk the images, and the back
        # button, Escape and Backspace all land back on that listing - with its
        # sort and its search - rather than on the folder stripped of them
        qs = crumb_query(self.path)
        suffix = ("?" + qs) if qs else ""
        # the viewer URL joins with & once the entry carries the listing query,
        # or the second ? would swallow the scale into one meaningless value
        raw_q = ("&" if suffix else "?") + f"raw=1&scale={IMAGE_SCALE_VIEW}"
        for f in images:
            href = link_for(rel_dir + f) + suffix
            nav.append({
                "name": f,
                "href": href,
                "src": f"{href}{raw_q}",
            })
        return {"images": nav, "index": at}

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

    @staticmethod
    def _home_tile(name, href, path, unavailable, stats, icon=None):
        """The home page card for one served folder: icon, name, its path.

        It keeps the `tile` class and the same data-* attributes as a listing
        row, so the details pane works the same way here.
        """
        size_bytes, mtime = stats
        try:
            when = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
        except (OverflowError, OSError, ValueError):
            when = "?"
        state = "not available" if unavailable else path
        cls = "tile hometile unavailable" if unavailable else "tile hometile"
        attrs = " ".join([
            f'class="{cls}" href="{href}" data-name="{html.escape(name)}"',
            f'data-kind="folder" data-type="folder"',
            f'data-size="{size_bytes}" data-created="?"',
            f'data-modified="{html.escape(when)}" data-dir="1"',
            f'data-href="{href}"'])
        return (f'<a {attrs} title="{html.escape(name)} - '
                f'{html.escape(state)}">'
                f'<span class="ticon">{icon or SHARE_ICON}</span>'
                f'<span class="tname">{html.escape(name)}</span>'
                f'<span class="tsize">{html.escape(state)}</span></a>')

    @staticmethod
    def _home_group(label, tiles_html):
        """A collapsed-open titled group of home-page cards, the same shape as
        the dated groups a folder listing uses."""
        parts = [p for p in tiles_html if p]
        return ('<details class="group" open>\n'
                '<summary><span class="chev"></span>'
                f'<span class="gname">{html.escape(label)}</span>'
                f'<span class="gcount">{len(parts)}</span></summary>\n'
                '<div class="grid homegrid">\n' + "\n".join(parts) + '\n</div>\n'
                '</details>')

    def _uploads_block(self, qs):
        """The home page's separate 'Uploads' group: one tile that opens the
        upload folder. Uploads land here (see _do_post), so it is a destination
        rather than a mounted folder - hence its own group and a send icon
        instead of the drive mark."""
        name = UPLOADS_LABEL
        href = "/" + UPLOAD_SHARE_NAME + "/" + qs
        available = UPLOAD_ROOT is not None and os.path.isdir(UPLOAD_ROOT)
        try:
            entries = ([n for n in os.listdir(UPLOAD_ROOT)
                        if not is_hidden_name(n)]
                       if available else [])
        except OSError:
            entries = []
        stats = (0, os.path.getmtime(UPLOAD_ROOT)) if available else (0, 0)
        tile = self._home_tile(name, href, UPLOAD_ROOT or "", not available,
                               stats, icon=UPLOAD_ICON)
        return self._home_group(UPLOADS_LABEL, [tile])

    @staticmethod
    def _tile(name, href, icon, size, when, kind, full, is_dir, stats,
              unavailable=False):
        """One entry in the grouped icon grid, carrying its details as data-*."""
        size_bytes, mtime = stats
        try:
            created = datetime.fromtimestamp(os.path.getctime(full)).strftime(
                "%Y-%m-%d %H:%M") if full else "?"
        except (OSError, OverflowError, ValueError, TypeError):
            created = "?"
        try:
            modified = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")
        except (OverflowError, OSError, ValueError):
            modified = "?"
        if unavailable:
            modified = "not available"
        try:
            ctype = (mime_of(full) if full else
                     ("folder" if is_dir else "unknown"))
        except OSError:
            ctype = "unknown"
        cls = "tile unavailable" if unavailable else "tile"
        note = " - not available" if unavailable else ""
        attrs = " ".join([
            f'class="{cls}" href="{href}" data-name="{html.escape(name)}"',
            f'data-kind="{kind}" data-type="{html.escape(ctype)}"',
            f'data-size="{size_bytes}" data-created="{created}"',
            f'data-modified="{modified}" data-dir="{1 if is_dir else 0}"',
            f'data-href="{href}"'])
        return (f'<a {attrs} title="{html.escape(name)}{note} - {size} - '
                f'{modified}">'
                f'<span class="ticon">{icon}</span>'
                f'<span class="tname">{html.escape(name)}{note}</span>'
                f'<span class="tsize">{size}</span></a>')

    def send_about(self, as_json=False):
        serving = "  ".join("%s=%s" % (name, path)
                            for name, path in SHARES.items()
                            if name not in HIDDEN_SHARES) or "(none)"
        info = {
            "app": "myFTP",
            "version": APP_VERSION,
            "serving": serving,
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
                .replace("%%ACTIONS%%", section_buttons("about", lan_base=self.lan_base()))
                .replace("%%UPLOAD%%", "")
                .replace("%%MUSICPOP%%", "")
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
                .replace("%%ACTIONS%%", section_buttons("logs", lan_base=self.lan_base()))
                .replace("%%MUSICPOP%%", "")
                .replace("%%UPLOAD%%", ""))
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

    def lan_base(self):
        """Base URL other devices on the network can reach, e.g. with a LAN IP."""
        port = self.server_port()
        host = (lan_addresses(port) or ["127.0.0.1"])[0]
        return "http://%s:%d/" % (host, port)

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

        # Browsers ask for a favicon, and every page uses it as its logo; it
        # is an app asset, so it is served before any folder lookup.
        if self.path.rstrip("/").endswith("/favicon.ico") or \
                os.path.basename(url_path).lower() == "my-ftp.ico":
            if os.path.isfile(APP_ICON):
                return self.send_file(APP_ICON)
            return self.send_error(404, "Not found")

        rel, full = self.split_url(self.path)
        if rel is None:
            return self.send_error(403, "Forbidden")
        if full is None:
            # the home page: the list of served folders
            return self.send_listing(None, "")
        # the folder and file branches share one parsed query: a folder that
        # is not there right now (a drive that is not connected) still wants
        # the search term it was opened with
        folder_query = urllib.parse.parse_qs(
            urllib.parse.urlsplit(self.path).query, keep_blank_values=True)
        search = (folder_query.get("q") or [""])[0]
        if os.path.isdir(full):
            url_path = urllib.parse.urlsplit(self.path).path
            if folder_query.get("sizecheck"):
                return self.send_sizecheck(full, folder_query)
            if folder_query.get("zip"):
                # download the whole folder as a zip archive, or just the
                # selected items when the browser asks for them by path
                chosen = folder_query.get("p") or []
                if chosen:
                    return self.send_paths_zip(
                        chosen, os.path.basename(rel) or "selection")
                return self.send_folder_zip(full, rel)
            if folder_query.get("meta"):
                # the details pane asks about folders too, for their cover art
                return self.send_file_meta(full)
            if folder_query.get("infer"):
                # "what kind of folder is this, and does it have cover art" is
                # a walk the browser caches for itself (see folder-inference.js)
                art_name = album_art(full)
                return self.send_json(200, {
                    "rel": rel,
                    "v": INFER_VERSION,
                    "music": folder_is_music(full),
                    "image": folder_is_image(full),
                    "art": (link_for(self.rel_of(os.path.join(
                        full, art_name))) + "?raw=1&scale=0.05")
                    if art_name else None,
                })
            if url_path and not url_path.endswith("/"):
                # a folder keeps its query when it gains the trailing slash,
                # so ?play=1, ?durations=1 and ?q=... all survive the hop
                target = link_for(rel, trailing_slash=True)
                if folder_query:
                    target += "?" + urllib.parse.urlencode(
                        {k: v if isinstance(v, list) else [v]
                         for k, v in folder_query.items()}, doseq=True)
                self.send_response(302)
                self.send_header("Location", target)
                self.end_headers()
                return
            if folder_query.get("play"):
                # a music folder: the playlist opens as a popup on this
                # same listing, rather than navigating to another page
                return self.send_listing(full, rel, music_popup=True,
                                          shuffle=bool(
                                              (folder_query.get("shuffle")
                                               or [""])[0]), query=search)
            if folder_query.get("durations"):
                # runtimes for a playlist's tracks, off the page path
                return self.send_durations(full)
            if folder_query.get("slideshow"):
                # an image folder: its first image opens the viewer, whose
                # arrows already walk the whole folder
                first = next((os.path.join(full, f)
                              for f in sorted(os.listdir(full))
                              if file_kind(f) == "image"
                              and os.path.isfile(os.path.join(full, f))),
                             None)
                if first:
                    # the slideshow starts on the first image, carrying the
                    # listing it was started from: a search in force then stays
                    # in force for the arrows, which walk what it left behind
                    qs = crumb_query(self.path)
                    self.send_response(302)
                    self.send_header(
                        "Location", link_for(self.rel_of(first))
                        + "?slideshow=1" + (("&" + qs) if qs else ""))
                    self.end_headers()
                    return
            return self.send_listing(full, rel, query=search)
        if not os.path.isfile(full):
            # a folder that is simply not mounted reads as "not available"
            name = rel.split("/", 1)[0]
            if name in SHARES and rel == name:
                return self.send_listing(full, rel, unavailable=True,
                                         query=search)
            return self.send_error(404, "Not found")

        # ?raw=1 serves the file itself (used inside the viewer page).
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        if query.get("sizecheck"):
            return self.send_sizecheck(full)
        if query.get("raw"):
            if query.get("transcode"):
                return self.send_transcode(full, query)
            # ?raw=1&scale=0.25 hands out an image sized for the page
            if (query.get("scale") or [""])[0]:
                return self.send_scaled_image(full, query["scale"][0])
            # ?raw=1&thumb=1 fits a JPEG to the thumbnail box, same rule
            if (query.get("thumb") or [""])[0] == "1":
                return self.send_scaled_image(full, 1.0, fit=THUMB_WIDTH)
            # ?raw=1&frame=1 hands out one frame of a video, for the grid
            if (query.get("frame") or [""])[0] == "1":
                return self.send_video_frame(full)
            return self.send_file(full)

        # ?meta=1 answers the details panel instead of showing the viewer.
        if (query.get("meta") or [""])[0] == "1":
            return self.send_file_meta(full)

        # ?jpg=1 downloads a raw/HEIC/TIFF file as a JPEG.
        if (query.get("jpg") or [""])[0] == "1":
            return self.send_jpeg(full)

        # ?play=1 belongs to the folder listing: pointing it at a track (a
        # stale address bar, or a link to a song) gives the playlist of the
        # folder it lives in instead of the single-file viewer.
        if query.get("play"):
            folder = link_for(os.path.dirname(rel).replace(os.sep, "/"),
                              trailing_slash=True)
            self.send_response(302)
            self.send_header("Location", folder + "?play=1"
                             + ("&shuffle=1" if query.get("shuffle") else ""))
            self.end_headers()
            return

        # PDFs render in-page with PDF.js on every device, so no client gets
        # redirected away to the native viewer.
        return self.send_viewer(rel, full)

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

    def drain_request(self):
        """Read and throw away the request body.

        An error answered with the body still unread closes the connection
        with data pending in it, and Windows turns that into a reset: the
        client loses the very response it was sent, and a refused upload
        reads as a failed one rather than as the JSON error.
        """
        try:
            left = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return
        while left > 0:
            chunk = self.rfile.read(min(256 * 1024, left))
            if not chunk:
                break
            left -= len(chunk)

    def refuse(self, code, message):
        """Answer an upload error, once the body has been read past."""
        self.drain_request()
        return self.send_json(code, {"error": message})

    def _do_post(self):
        """Upload a file into the uploads folder (UPLOAD_ROOT), preserving the
        relative path the file was dropped with, so a whole folder keeps its
        structure. The destination is the one configured uploads folder, not
        something tied to the page the upload was started from.
        """
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        if not (query.get("share") or [""])[0]:
            return self.refuse(400, "missing ?share=<path>")
        if not UPLOAD_ROOT:
            return self.refuse(400, "no uploads folder is set")

        dest = safe_upload_path(UPLOAD_ROOT, (query.get("share") or [""])[0])
        if dest is None:
            return self.refuse(400, "invalid file name")
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
        except OSError as exc:
            return self.refuse(500, "cannot create folder: %s" % exc)

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.refuse(400, "bad Content-Length")
        if length <= 0:
            return self.refuse(400, "empty upload")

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

        rel = self.rel_of(dest)
        self.send_json(200, {"ok": True, "path": rel, "size": written})


# --------------------------------------------------------------------------
# templates: the HTML/CSS lives in templates/ so it can be edited on its own
# --------------------------------------------------------------------------

TEMPLATES_DIR = os.path.join(ROOT_DIR, "templates")


def _read_template(name):
    with open(os.path.join(TEMPLATES_DIR, name), "r", encoding="utf-8") as f:
        return f.read()


def load_template(name, full_page=True):
    """Read a template, injecting the shared CSS and modal fragments."""
    html = _read_template(name)
    if full_page:
        shared = (_read_template("_share.css") + _read_template("_dialog.css")
                  + _read_template("_music.css") + _read_template("_thumbs.css"))
        if "</style>" in html:
            html = html.replace("</style>", shared + "</style>", 1)
        if "</body>" in html:
            modals = (_read_template("share-modal.html")
                      + _read_template("dialogs-modal.html"))
            html = html.replace("</body>", modals + "</body>", 1)
    return html


PAGE_TEMPLATE = load_template("folder.html")
VIEWER_TEMPLATE = load_template("file.html")
ABOUT_TEMPLATE = load_template("about.html")
LOGS_TEMPLATE = load_template("logs.html")
IMAGE_TEMPLATE = _read_template("image.html")
MUSIC_TEMPLATE = _read_template("music.html")
VIDEO_TEMPLATE = _read_template("video.html")
PDF_TEMPLATE = _read_template("pdf.html")
TEXT_TEMPLATE = _read_template("text.html")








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
        description="Serve local folders with in-browser media previews.")
    parser.add_argument("folder", nargs="?", default=None,
                        help="Folder to share, named after it (default: the "
                             "current directory; ignored when --share is used)")
    parser.add_argument("--share", action="append", default=[],
                        metavar="NAME=PATH",
                        help="Serve PATH under the name NAME; repeat for more "
                             "folders")
    parser.add_argument("--shares", metavar="FILE", default=None,
                        help="JSON file of {name: path} pairs to serve")
    parser.add_argument("--upload", metavar="PATH", default=None,
                        help="Folder uploads land in (default: the first "
                             "served folder/" + SHARE_DIR_NAME + ")")
    parser.add_argument("--host", default="0.0.0.0",
                        help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8999, help="Port (default: 8999)")
    parser.add_argument("--force", action="store_true",
                        help="Start even if the port already has a listener")
    parser.add_argument("--log", metavar="FILE", default=DEFAULT_LOG,
                        help="Debug log file (default: logs/serve-debug.log "
                             "next to serve.py, or 'none' to disable)")
    args = parser.parse_args()

    shares = {}
    if args.shares:
        try:
            with open(args.shares, "r", encoding="utf-8") as f:
                shares = json.load(f)
        except (OSError, ValueError) as exc:
            sys.exit(f"error: could not read {args.shares}: {exc}")
        if not isinstance(shares, dict):
            sys.exit(f"error: {args.shares} must map names to folder paths")
    for entry in args.share:
        name, sep, path = entry.partition("=")
        if not sep or not name or not path:
            sys.exit(f"error: --share expects NAME=PATH, got '{entry}'")
        shares[name] = path
    if not shares:
        folder = os.path.abspath(os.path.expanduser(
            args.folder or "."))
        shares[os.path.basename(folder) or "folder"] = folder

    for name, path in list(shares.items()):
        real = os.path.abspath(os.path.expanduser(path))
        # names are unique per folder, each one its own top level URL
        shares[name] = real
    if len(set(n.lower() for n in shares)) != len(shares):
        sys.exit("error: served folder names must be unique")
    SHARES.update(shares)
    SHARE_LOOKUP.update({name.lower(): name for name in shares})

    # The uploads folder: one configurable destination for every upload,
    # defaulting to <first served folder>/UPLOADS. It is served silently under
    # a hidden name so it can be browsed (/__uploads__/) without showing up as
    # a mounted folder anywhere.
    global UPLOAD_ROOT
    if args.upload:
        upload_root = os.path.abspath(os.path.expanduser(args.upload))
    else:
        first = next(iter(SHARES.values()), None)
        upload_root = (os.path.join(first, SHARE_DIR_NAME) if first
                       else os.path.join(os.getcwd(), SHARE_DIR_NAME))
    UPLOAD_ROOT = upload_root
    SHARES[UPLOAD_SHARE_NAME] = upload_root
    SHARE_LOOKUP[UPLOAD_SHARE_NAME.lower()] = UPLOAD_SHARE_NAME
    HIDDEN_SHARES.add(UPLOAD_SHARE_NAME)
    try:
        os.makedirs(upload_root, exist_ok=True)
    except OSError as exc:
        print("warning: could not create the uploads folder %s: %s"
              % (upload_root, exc))

    # A folder that is not there right now (an unplugged drive) still gets
    # served: it shows on the home page marked "not available" and opens as
    # an "not available" page, so nothing has to be reconfigured when the
    # drive comes back.
    for name, path in SHARES.items():
        if not os.path.isdir(path):
            print("warning: /%s -> %s is not available (missing folder)"
                  % (name, path))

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

    try:
        server = Server((args.host, args.port), Handler)
    except OSError as exc:
        sys.exit(f"error: could not bind {args.host}:{args.port} - {exc}")

    addresses = [f"http://127.0.0.1:{args.port}/"] + [
        f"http://{ip}:{args.port}/" for ip in lan_addresses(args.port)]
    if len(SHARES) == 1:
        print(f"Serving  {list(SHARES.values())[0]}")
    else:
        print("Serving")
        for name, path in SHARES.items():
            print(f"  /{name}  ->  {path}")
    for url in addresses:
        print(f"  {url}")
    if len(addresses) == 1:
        print("  (no LAN IP found - other devices may not be reachable)")
    print("Press Ctrl+C to stop.\n")
    if log_path:
        print(f"Debug log: {log_path}\n")

    if LOG.handlers:
        LOG.info("Started serving %s on %s (pid %d)",
                 ", ".join("/%s->%s" % kv for kv in SHARES.items()),
                 ", ".join(addresses), os.getpid())

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        if LOG.handlers:
            LOG.info("Stopped by user")
        print("\nStopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
