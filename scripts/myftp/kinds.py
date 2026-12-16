"""What a file is: its kind, its name, its size, whether it is text.

The extension tables below decide what the browser is shown, what is
downloaded and what is sniffed as text, so they are all kept together here.
"""
import mimetypes
import os
import sys
import urllib.parse

# mimetypes misses some of these; module scripts need a JavaScript MIME type.
EXTRA_MIME = {
    ".mjs": "text/javascript",
    ".js": "text/javascript",
    ".css": "text/css",
    ".html": "text/html",
    ".json": "application/json",
    ".webmanifest": "application/manifest+json",
    ".svg": "image/svg+xml",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ico": "image/x-icon",
    ".wasm": "application/wasm",
    # video/image types some platforms' mime registries lack (notably
    # Windows), which would otherwise be served as application/octet-stream
    # and lose their inline playback
    ".mkv": "video/x-matroska",
    ".webp": "image/webp",
    ".avif": "image/avif",
}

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

# Windows device names: legal file names everywhere else, uncreatable there.
WINDOWS_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {
    "%s%d" % (prefix, n) for prefix in ("COM", "LPT") for n in range(1, 10)}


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
        # Windows device names (CON, NUL, COM1, ...) cannot be created as
        # files there at all; on Linux/macOS they are ordinary names, so
        # the check is win32-only.
        if sys.platform == "win32" and \
                part.split(".", 1)[0].upper() in WINDOWS_RESERVED_NAMES:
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
# Dot-prefixed names (.DS_Store, .Trash-*, .fseventsd, ...) are hidden by
# is_hidden_name already; the non-dot macOS junk is listed here, and the
# "Icon\r" entry is the literal macOS custom-folder-icon file name.
HIDDEN_NAMES = {"desktop.ini", "thumbs.db", "ehthumbs.db", "folder.htt",
                "pagefile.sys", "hiberfil.sys",
                "$recycle.bin", "system volume information",
                "icon\r", "network trash folder", "temporary items"}


def is_hidden_name(name):
    """True for dot files (and desktop.ini style system files)."""
    lowered = name.lower()
    return name.startswith(".") or lowered in HIDDEN_NAMES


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
