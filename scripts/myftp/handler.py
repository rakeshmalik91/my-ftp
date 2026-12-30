"""The HTTP handler: routing, byte ranges, uploads, zip and the media routes.

The pages themselves are rendered by the mixins from views.py; this module
is what turns a URL into a file and streams it, with byte ranges so a video
seeks without re-reading the whole file.
"""
import html
import json
import mimetypes
import os
import shutil
import traceback
import urllib.parse

from http.server import BaseHTTPRequestHandler

from myftp.images import (IMAGE_CACHE_DIR, IMAGE_SEMAPHORE, THUMB_WIDTH,
                          VIDEO_THUMB_SEEK_FRACTION, VIDEO_THUMB_WIDTH,
                          _ffmpeg_reduce, _image_cache_key, _image_lock,
                          _thumb_jpeg, _thumb_source, image_meta,
                          image_orientation, image_size, prune_image_cache,
                          scaled_image, video_thumb)
from myftp.kinds import (EXTRA_MIME, NATIVE_IMAGE_EXTS, PREVIEWABLE,
                         file_kind, human_size, is_hidden_name,
                         safe_upload_path)
from myftp.listing import INFER_VERSION, album_art, folder_is_image, \
    folder_is_music
from myftp.media import media_meta
from myftp.net import lan_addresses
from myftp.pages import crumb_query, link_for
from myftp import state
from myftp.state import (APP_ICON, APP_ICON_PNG, APP_TOUCH_ICON,
                         LOG, MANIFEST_FILE, STATIC_DIR, STATIC_URL,
                         _stat_key)
from myftp.transcode import (CONVERT_JOBS, CONVERT_LOCK, conversion_progress,
                             conversion_ready, conversion_target,
                             start_conversion)
from myftp.views import FileViewMixin, InfoMixin, ListingMixin, MusicMixin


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


class _ZipWriter:
    """Non-seekable wrapper so zipfile streams straight to the client."""

    def __init__(self, handler, job=None):
        self.handler = handler
        self.job = job
        self.count = 0

    def write(self, data):
        if not data:
            return 0
        self.handler.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
        self.count += len(data)
        if self.job is not None:
            self.job.bytes += len(data)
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


# One entry per archive the browser is taking right now, keyed by the token
# its download URL carries (?zipjob=). A zip is streamed, so its size is not
# known until it is finished and there is no content length for the browser's
# own download bar to watch: the app asks the server how far it has got
# instead. An entry is dropped the moment its archive ends, so nothing here
# outlives the download it describes.
ZIP_JOBS = {}
# a token is only ever a dictionary key, so it is kept short and plain
ZIP_TOKEN_MAX = 64


def zip_job_token(raw):
    """The ?zipjob= token, or "" when it is not usable as a key."""
    token = (raw or "")[:ZIP_TOKEN_MAX]
    return token if all(c.isalnum() or c in "-_" for c in token) else ""


class _ZipJob:
    """How far one streaming archive has got, for the progress poll."""

    def __init__(self):
        self.bytes = 0        # written to the socket so far
        self.entries = 0      # files added to the archive so far

    def as_json(self):
        return {"bytes": self.bytes, "entries": self.entries}


class Handler(InfoMixin, MusicMixin, ListingMixin, FileViewMixin,
              BaseHTTPRequestHandler):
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
        # a backslash is a separator in a URL path on every platform (it is
        # how Windows-style links and traversal attempts arrive); without
        # this, "..\\..\\x" is one odd filename on Linux/macOS instead of
        # the escape it is on Windows
        path = path.replace("\\", "/").lstrip("/")
        if not path:
            return "", None
        name, _, rest = path.partition("/")
        real = state.SHARE_LOOKUP.get(name.lower())
        if real is None:
            return None, None
        base = state.SHARES[real]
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
        for name, base in state.SHARES.items():
            # a share can be a whole drive, whose path already ends in a
            # separator - see split_url
            root = base.rstrip("/\\")
            if full == base:
                return name
            if full.startswith(root + os.sep):
                return "%s/%s" % (name, os.path.relpath(full, base)
                                  .replace(os.sep, "/"))
        return ""

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        super().end_headers()

    def send_error(self, code, message=None, explain=None):
        body = f"{code} - {html.escape(message or self.responses[code][0])}".encode()
        self.send_response(code, message)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_file(self, path, inline=None, cache=None, download_name=None, etag=None):
        quoted_etag = f'"{etag.strip(chr(34))}"' if etag else None
        if quoted_etag:
            inm = self.headers.get("If-None-Match")
            if inm:
                client_tags = [t.strip() for t in inm.split(",")]
                raw_client = [t.strip('"').removeprefix("W/") for t in client_tags]
                raw_etag = etag.strip('"')
                if ("*" in client_tags or
                        quoted_etag in client_tags or
                        f"W/{quoted_etag}" in client_tags or
                        raw_etag in raw_client):
                    self.send_response(304)
                    self.send_header("ETag", quoted_etag)
                    if cache:
                        self.send_header("Cache-Control", cache)
                    self.end_headers()
                    return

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
            if quoted_etag:
                self.send_header("ETag", quoted_etag)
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

    # ---- folder download (zip) ------------------------------------------
    def _zip_response(self, base, add_entries, token=""):
        """Stream a zip of whatever `add_entries(zf)` adds, named after `base`.

        With a ?zipjob= token the archive says how far it has got while it
        streams - see ZIP_JOBS - so the app can draw a bar over work the
        browser's own download box cannot see.
        """
        import zipfile
        job = None
        if token:
            job = _ZipJob()
            ZIP_JOBS[token] = job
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
            ZIP_JOBS.pop(token, None)
            return
        self.wfile.flush()
        self.close_connection = True
        sent = 0
        try:
            writer = _ZipWriter(self, job)
            with zipfile.ZipFile(writer, "w", zipfile.ZIP_DEFLATED) as zf:
                sent = add_entries(zf, job)
            self.wfile.write(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            # the archive is over, so the token stops meaning anything: the
            # poll that comes back empty reads that as a finished download
            if token:
                ZIP_JOBS.pop(token, None)
        if LOG.handlers:
            LOG.info("zipped %d entries from %s", sent, base)

    def send_folder_zip(self, dir_path, rel, token=""):
        base = os.path.basename(rel) or os.path.basename(
            os.path.normpath(dir_path)) or "root"

        def add(zf, job):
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
                        if job is not None:
                            job.entries = sent
                    except OSError:
                        continue
            return sent

        self._zip_response(base, add, token)

    def send_paths_zip(self, paths, base, token=""):
        """?zip=1&p=<virtual rel>&... - zip only the chosen items (files or
        whole folders), each under its own name; a folder keeps its subtree.
        Paths are resolved against the served folders, so nothing outside them
        can be pulled in."""
        base = base or "selection"

        def add(zf, job):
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
                                if job is not None:
                                    job.entries = sent
                            except OSError:
                                continue
                elif os.path.isfile(full):
                    try:
                        zf.write(full, arcname=os.path.basename(full))
                        sent += 1
                        if job is not None:
                            job.entries = sent
                    except OSError:
                        continue
            return sent

        self._zip_response(base, add, token)

    def send_zip_progress(self, token):
        """?zipprogress=<token> - how far the streaming archive has got.

        The zip's size is not known until it is done, so the app polls this
        while the browser takes the file and draws its own bar over the
        answer. A token with no archive behind it - the zip it named has
        finished, or it never started - is 404, which is what "done" looks
        like from out here.
        """
        job = ZIP_JOBS.get(token)
        if job is None:
            return self.send_json(404, {"error": "no such zip"})
        return self.send_json(200, job.as_json())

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
            key = _stat_key(full)
            orientation = image_orientation(full)
            native_size = image_size(full)
            width = int(scale * native_size[0]) if native_size else 0
            etag = _image_cache_key(full, key, width, orientation) if key else None
            path = scaled_image(full, scale)
        except (TypeError, ValueError):
            return self.send_error(400, "bad scale")
        if path is None:
            return self.send_json(501, {
                "error": "this image cannot be decoded on the server; "
                         "install Pillow or ffmpeg"})
        return self.send_file(path, inline=True, cache="no-cache", etag=etag)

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
        if not key:
            return self.send_error(404, "File not found")
        orientation = image_orientation(full)
        etag = _image_cache_key(full, key, fit, orientation)
        target = os.path.join(IMAGE_CACHE_DIR, etag + ".jpg")

        inm = self.headers.get("If-None-Match")
        if inm and os.path.isfile(target):
            quoted_etag = f'"{etag}"'
            client_tags = [t.strip() for t in inm.split(",")]
            raw_client = [t.strip('"').removeprefix("W/") for t in client_tags]
            if "*" in client_tags or quoted_etag in client_tags or etag in raw_client:
                self.send_response(304)
                self.send_header("ETag", quoted_etag)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                return

        if os.path.isfile(target):
            return self.send_file(target, inline=True, cache="no-cache", etag=etag)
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
                                               cache="no-cache", etag=etag)
                    # the file's own turn, applied to the thumbnail: a raw
                    # file's preview is stored uncorrected
                    made = _thumb_jpeg(source, fit, target, orientation)
                    if not made:
                        made = _ffmpeg_reduce(source, fit, target, orientation)
                    if made and os.path.isfile(target + ".part"):
                        os.replace(target + ".part", target)
                        prune_image_cache()
                        return self.send_file(target, inline=True,
                                               cache="no-cache", etag=etag)
                    # could not be resized: hand over the closest paintable
                    # source (a raw's preview, or the native file itself)
                    return self.send_file(source, inline=True, cache="no-cache", etag=etag)
        # no decodable raster (SVG, a raw with no preview): the original
        return self.send_file(full, inline=True, cache="no-cache", etag=etag)

    # ---- a video frame for the thumbnail grid ---------------------------
    def send_video_frame(self, full):
        """?raw=1&frame=1 - one frame of a video as a small JPEG.

        Only used inside an image folder, where the grid shows everything as
        a thumbnail rather than mixing squares with icons.
        """
        if file_kind(os.path.basename(full), full) != "video":
            return self.send_json(400, {"error": "not a video file"})
        key = _stat_key(full)
        etag = None
        if key:
            etag = (("v%d_" % int(VIDEO_THUMB_SEEK_FRACTION * 100)
                     if VIDEO_THUMB_SEEK_FRACTION else "v")
                    + _image_cache_key(full, key, VIDEO_THUMB_WIDTH))
        path = video_thumb(full)
        if path is None:
            return self.send_json(501, {"error": "ffmpeg is needed for a "
                                                "video thumbnail"})
        return self.send_file(path, inline=True, cache="no-cache", etag=etag)

    # ---- static assets (PDF.js viewer) ---------------------------------
    def send_static(self, rel_path):
        rel_path = urllib.parse.unquote(rel_path).strip("/\\")
        full = os.path.normpath(os.path.join(STATIC_DIR, rel_path))
        if not full.startswith(STATIC_DIR + os.sep):
            return self.send_error(403, "Forbidden")
        if not os.path.isfile(full):
            return self.send_error(404, "Not found")
        return self.send_file(full, inline=True, cache="no-cache")

    # ---- transcode route ------------------------------------------------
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
        """Base URL a Share button copies: the public tunnel URL when a
        tunnel is on, else the LAN address other devices can reach."""
        return self.share_base()[0]

    def share_base(self):
        """(base URL, is_public) for the Share buttons on this request.

        The order matters. An active public tunnel (the tray's tunnel file,
        or an explicit --public-base) always wins, so a link copied on the
        owner's machine works anywhere, not just on the LAN. A request that
        arrived through a public-tunnel host keeps that host. Only then does
        the LAN address apply.
        """
        public = state.public_tunnel_base()
        if public:
            return public, True
        host = self.request_host()
        if state.is_public_tunnel_host(host):
            proto = (self.headers.get("X-Forwarded-Proto") or "https") \
                .split(",")[0].strip().lower()
            if proto not in ("http", "https"):
                proto = "https"
            return "%s://%s/" % (proto, host), True
        port = self.server_port()
        lan = (lan_addresses(port) or ["127.0.0.1"])[0]
        return "http://%s:%d/" % (lan, port), False

    def request_is_public(self):
        """True when this request arrived through the public tunnel (or an
        explicit public base), as opposed to loopback / the LAN."""
        hosts = [self.request_host()]
        forwarded = self.headers.get("X-Forwarded-Host") or ""
        if forwarded:
            hosts.append(forwarded.split(",")[0].strip())
        if any(state.is_public_tunnel_host(h) for h in hosts):
            return True
        public = state.public_tunnel_base()
        if not public:
            return False
        public_host = urllib.parse.urlsplit(public).hostname or ""
        return any(h.split(":")[0].strip("[]").lower() == public_host
                   for h in hosts if h)

    def logs_visible(self):
        """Whether the Logs button/route may show for this request: logs are
        hidden on the public URL unless that hiding was turned off."""
        return not (state.hide_logs_on_public() and self.request_is_public())

    def uploads_allowed(self):
        """Whether uploads are accepted and shown for this request: disabled
        on the public URL when that toggle is turned on."""
        return bool(state.UPLOAD_ROOT) and not (
            state.disable_upload_on_public() and self.request_is_public())

    def send_html(self, page, title):
        body = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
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
            if not self.logs_visible():
                # the logs name local paths and every request anyone made;
                # on the public URL they stay off (and '?logs' is refused,
                # not just unlinked) unless hiding was turned off
                if (flags.get("files") or [""])[0]:
                    return self.send_json(403, {
                        "error": "Logs are hidden on the public URL"})
                return self.send_error(403, "Logs are hidden on the public URL")
            return self.send_logs(
                (flags.get("logs") or [""])[0],
                raw=bool((flags.get("raw") or [""])[0]),
                download=bool((flags.get("download") or [""])[0]),
                files=bool((flags.get("files") or [""])[0]))

        # Browsers ask for a favicon or app icons, and every page uses them
        # as its logo; they are app assets, so they are served before any
        # folder lookup. Only the path of the URL matters: anything the query
        # had in it is a browser asking for the same icon a second time ("?v=2"),
        # not a folder name.
        icon_name = os.path.basename(url_path).lower()
        if icon_name in ("favicon.ico", "my-ftp.ico"):
            if os.path.isfile(APP_ICON):
                return self.send_file(APP_ICON)
            return self.send_error(404, "Not found")
        if icon_name in ("apple-touch-icon.png", "apple-touch-icon-precomposed.png") or (
                icon_name.startswith("apple-touch-icon") and icon_name.endswith(".png")):
            touch_icon = APP_TOUCH_ICON if os.path.isfile(APP_TOUCH_ICON) else APP_ICON_PNG
            if os.path.isfile(touch_icon):
                return self.send_file(touch_icon)
            return self.send_error(404, "Not found")
        if icon_name == "icon.png":
            if os.path.isfile(APP_ICON_PNG):
                return self.send_file(APP_ICON_PNG)
            return self.send_error(404, "Not found")
        if url_path.lower() == "/robots.txt":
            body = b"User-agent: *\nDisallow: /\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return
        if icon_name in ("manifest.json", "site.webmanifest"):
            if os.path.isfile(MANIFEST_FILE):
                return self.send_file(MANIFEST_FILE, inline=True)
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
            if folder_query.get("zipprogress"):
                # asked before the zip itself, so a URL that still carries
                # both answers the poll instead of starting a second archive
                return self.send_zip_progress(zip_job_token(
                    (folder_query.get("zipprogress") or [""])[0]))
            if folder_query.get("zip"):
                # download the whole folder as a zip archive, or just the
                # selected items when the browser asks for them by path
                token = zip_job_token(
                    (folder_query.get("zipjob") or [""])[0])
                chosen = folder_query.get("p") or []
                if chosen:
                    return self.send_paths_zip(
                        chosen, os.path.basename(rel) or "selection", token)
                return self.send_folder_zip(full, rel, token)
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
                images = self.ordered_images(full)
                if images:
                    # the slideshow starts on the image the listing puts
                    # first, carrying the listing it was started from: a
                    # search in force then stays in force for the arrows,
                    # which walk what it left behind
                    qs = crumb_query(self.path)
                    self.send_response(302)
                    self.send_header(
                        "Location", link_for(self.rel_of(
                            os.path.join(full, images[0])))
                        + "?slideshow=1" + (("&" + qs) if qs else ""))
                    self.end_headers()
                    return
            return self.send_listing(full, rel, query=search)
        if not os.path.isfile(full):
            # a folder that is simply not mounted reads as "not available"
            name = rel.split("/", 1)[0]
            if name in state.SHARES and rel == name:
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
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except Exception:
            self.handle_uncaught(self.path)
            raise

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        try:
            self._do_post()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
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
        if self.command != "HEAD":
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
        """Upload a file into the uploads folder (state.UPLOAD_ROOT), preserving the
        relative path the file was dropped with, so a whole folder keeps its
        structure. The destination is the one configured uploads folder, not
        something tied to the page the upload was started from.
        """
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        if not (query.get("share") or [""])[0]:
            return self.refuse(400, "missing ?share=<path>")
        if not state.UPLOAD_ROOT:
            return self.refuse(400, "no uploads folder is set")
        if not self.uploads_allowed():
            return self.refuse(403, "uploads are disabled on the public URL")

        dest = safe_upload_path(state.UPLOAD_ROOT, (query.get("share") or [""])[0])
        if dest is None:
            return self.refuse(400, "invalid file name")

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.refuse(400, "bad Content-Length")
        if length <= 0:
            return self.refuse(400, "empty upload")

        if state.MAX_UPLOAD_SIZE is not None and length > state.MAX_UPLOAD_SIZE:
            return self.refuse(413, "upload exceeds maximum allowed size (%s)"
                               % human_size(state.MAX_UPLOAD_SIZE))

        try:
            probe_dir = state.UPLOAD_ROOT
            while not os.path.exists(probe_dir):
                parent = os.path.dirname(probe_dir)
                if parent == probe_dir:
                    break
                probe_dir = parent
            usage = shutil.disk_usage(probe_dir)
            headroom = getattr(state, "MIN_DISK_HEADROOM", 50 * 1024 * 1024)
            if usage.free < length + headroom:
                return self.refuse(507, "insufficient disk space")
        except OSError:
            pass

        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
        except OSError as exc:
            return self.refuse(500, "cannot create folder: %s" % exc)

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
            try:
                os.remove(dest)
            except OSError:
                pass
            return self.send_json(500, {"error": "cannot write file: %s" % exc})

        if written != length:
            try:
                os.remove(dest)
            except OSError:
                pass
            return self.send_json(400, {"error": "incomplete upload"})

        rel = self.rel_of(dest)
        self.send_json(200, {"ok": True, "path": rel, "size": written})
