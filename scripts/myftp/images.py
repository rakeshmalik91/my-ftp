"""Images the browser cannot paint: previews, thumbnails and sizes.

Raw files hold a preview JPEG that any viewer can show, but fetching and
decoding the full preview for a whole folder listing would be wasteful, so
the viewer asks for a scaled copy: 25% of the sensor size on the viewer page
and 5% in the details pane. The scaled copy is cached next to the video
transcodes, so each file is only reduced once.
"""
import hashlib
import os
import shutil
import struct
import subprocess
import tempfile
import threading
from datetime import datetime

from myftp.exif import (EXIF_TAKEN, TIFF_ORIENTATION, exif_size_oriented,
                        exif_rows, exiftool_meta, exiftool_preview,
                        exiftool_tags, gif_size, bmp_size,
                        jpeg_size_and_exif, png_size, preview_jpeg,
                        tiff_ifds, tiff_number, tiff_size, tiff_text,
                        webp_size)
from myftp.kinds import (HEIF_EXTS, IMAGE_EXTS, NATIVE_IMAGE_EXTS,
                         RAW_IMAGE_EXTS)
from myftp import media
from myftp.state import NO_WINDOW, _stat_key

# Every raster the browser wants small - the grid thumbnails, the details-pane
# preview and the album art - is re-encoded to a JPEG no wider than this box.
# Small photos keep their pixels (never shrunk) while large ones never stay
# large, and JPEG keeps the squares light.
THUMB_WIDTH = 320
IMAGE_SCALE_VIEW = 0.25
IMAGE_CACHE_DIR = os.path.join(tempfile.gettempdir(), "myftp-images")
IMAGE_CACHE_LIMIT = 4 * 1024 * 1024 * 1024
VIDEO_THUMB_WIDTH = 320     # a frame grabs quicker and reads as a thumbnail
# Where in a video the grid's frame comes from, as a share of its runtime. The
# first frame is a poor cover: a title card, a fade up from black, a studio
# logo - all too common at 0:00, and none of it says anything about the file.
# A little way in is real footage, and it skips whatever the file opens on.
VIDEO_THUMB_SEEK_FRACTION = 0.05
# The EXIF Orientation values that need the pixels turned, and how: 1 (upright)
# and anything undefined mean "show as stored", so they are simply absent.
# Pillow decodes the stored pixels and reads this tag without ever applying
# it, which is why every thumbnail of a photo taken with the camera held at an
# angle would otherwise come out on its side.
TRANSPOSE_OF = {
    2: "FLIP_LEFT_RIGHT",
    3: "ROTATE_180",
    4: "FLIP_TOP_BOTTOM",
    5: "TRANSPOSE",
    6: "ROTATE_270",
    7: "TRANSVERSE",
    8: "ROTATE_90",
}
# ExifTool answers the Orientation tag in words rather than in the number the
# tag holds, so the words are what have to be read back. Each phrase is matched
# whole: "mirror horizontal" and "mirror horizontal and rotate 270 CW" are two
# different turns, and one starts with the other.
ORIENT_WORDS = (
    (1, "horizontal (normal)"),
    (2, "mirror horizontal"),
    (3, "rotate 180"),
    (4, "mirror vertical"),
    (5, "mirror horizontal and rotate 270 cw"),
    (6, "rotate 90 cw"),
    (7, "mirror horizontal and rotate 90 cw"),
    (8, "rotate 270 cw"),
)
# The Orientation values that swap the two axes: a quarter turn one way or the
# other, with or without a mirror. A file shown on its side is narrower than the
# pixels it is stored at.
ORIENT_SWAPS_AXES = frozenset({5, 6, 7, 8})
# How each turn is asked of ffmpeg, whose transpose filter numbers differ from
# the EXIF ones: 1 turns clockwise where EXIF 6 does, 2 counter-clockwise where
# EXIF 8 does, and the two that flip as well turn the other way round.
FFMPEG_ORIENT = {
    2: "hflip",
    3: "hflip,vflip",
    4: "vflip",
    5: "transpose=3",
    6: "transpose=1",
    7: "transpose=0",
    8: "transpose=2",
}
IMAGE_LOCKS = {}
IMAGE_LOCKS_GUARD = threading.Lock()
# A folder of many images fires one ?raw=1&scale per tile at once. Decoding a
# full-size image (or grabbing a video frame) is CPU-heavy, and letting them
# all run at once pegs every worker thread so the whole app - navigation, JS,
# other requests - stalls. This caps how many decodes run together; the rest
# wait their turn, so the server keeps serving and thumbnails trickle in.
IMAGE_SEMAPHORE = threading.BoundedSemaphore(
    max(1, (os.cpu_count() or 2) - 1))
# details-panel rows and image sizes, per file version
IMAGE_CACHE = {}
IMAGE_SIZE_CACHE = {}
# The date an image was taken, read from its own header, per file version
TAKEN_CACHE = {}
# EXIF's DateTimeOriginal, the way cameras write it: "2024:05:17 14:32:08".
# Some write only the date and a few write sub-seconds, so the stamp is
# trimmed to whole seconds and these three shapes are tried.
TAKEN_STAMP_FORMATS = ("%Y:%m:%d %H:%M:%S", "%Y:%m:%d %H:%M", "%Y:%m:%d")
# How much of a file is read to find the date taken. A JPEG's EXIF block
# sits in its first segment and a PNG's eXIf chunk follows its header, so a
# header-sized read always reaches both; a TIFF or raw file is read by
# offset instead, so its size never comes into it.
TAKEN_HEAD = 256 * 1024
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


def _image_cache_key(path, key, width, orientation=None):
    """Stable file name for a scaled copy of path at this width."""
    stamp = "%s|%d|%d|%s|%s" % (os.path.abspath(path), key[0], key[1], width,
                                 orientation or "")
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


def image_taken(path):
    """The epoch an image was taken, or None when it carries no such date.

    EXIF's DateTimeOriginal is the date the shutter opened, written by the
    camera rather than by the file system: a photo copied off a card, synced
    from a phone or renamed by hand keeps it while its modification time
    moves to the day of the copy. That is the date a listing should group
    and order a photo by, so it is read here for every image a listing shows.

    Only the file's own header is read - never a decode - and the answer is
    cached per file version, so grouping or sorting a whole folder of photos
    costs one header read per file the first time and nothing after that.
    None means the file carries no date taken (a screenshot, a scan, an
    image pasted together) or is not an image at all, and the caller keeps
    the file's modification time.
    """
    ext = os.path.splitext(path)[1].lower()
    if ext not in IMAGE_EXTS:
        return None
    key = _stat_key(path)
    if key is None:
        return None
    cached = TAKEN_CACHE.get(path)
    if cached and cached[0] == key:
        return cached[1]
    taken = _taken_time(path)
    if taken is None and ext in RAW_IMAGE_EXTS:
        # A camera's raw block is not always where the built-in reader can
        # reach it, and ExifTool reads every camera's flavour of it - the
        # same reader the details panel prefers for a raw file. Its tag
        # cache is shared with the panel, so a file whose panel has been
        # opened already costs nothing here.
        taken = taken_epoch((exiftool_tags(path, ["DateTimeOriginal"])
                             or {}).get("DateTimeOriginal"))
    if len(TAKEN_CACHE) > 4096:
        TAKEN_CACHE.clear()
    TAKEN_CACHE[path] = (key, taken)
    return taken


def _taken_time(path):
    """The date taken in a file's own header, or None."""
    taken = None
    try:
        with open(path, "rb") as f:
            head = f.read(TAKEN_HEAD)
            if head[:2] == b"\xff\xd8":
                # a JPEG keeps its EXIF in the APP1 segment, and the walk
                # stops at the scan, so the header is all there is to read
                _, ifds = jpeg_size_and_exif(head)
                taken = _taken_from_ifds(ifds)
            elif head[:4] in (b"II\x2a\x00", b"MM\x00\x2a"):
                # a TIFF or a camera raw file (ARW, DNG, CR2, NEF...): the
                # IFDs are reached by offset, so only the blocks that hold
                # a date are read, however large the file is
                def reader(offset, length):
                    f.seek(offset)
                    return f.read(length)
                parsed = tiff_ifds(reader)
                if parsed:
                    taken = _taken_from_ifds(parsed[0])
            else:
                parsed = _png_exif(head)
                if parsed:
                    taken = _taken_from_ifds(parsed[0])
    except (OSError, struct.error, ValueError, OverflowError):
        taken = None
    return taken


def taken_epoch(stamp):
    """An EXIF date stamp as an epoch, or None when it is not a date.

    The stamp is the camera's own clock with no zone of its own, so it is
    read as local time - the same clock the listing shows a modification
    time on. Sub-seconds and a trailing zone offset are dropped, and the
    null date a camera with no clock leaves behind is not a date at all.
    """
    if not stamp:
        return None
    stamp = stamp.strip()
    for candidate in (stamp, stamp[:19]):
        for fmt in TAKEN_STAMP_FORMATS:
            try:
                return datetime.strptime(candidate, fmt).timestamp()
            except ValueError:
                continue
            except (OSError, OverflowError):
                return None
    return None


def _taken_from_ifds(ifds):
    """The epoch an IFD chain's DateTimeOriginal holds, or None."""
    return taken_epoch(tiff_text(ifds, EXIF_TAKEN))


def _png_exif(head):
    """The TIFF IFDs a PNG keeps in an eXIf chunk, or None.

    A PNG that carries EXIF at all stores it as a bare TIFF block in one
    chunk named eXIf, right behind the header, so the same reader that
    parses a camera file's IFDs reads it.
    """
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    at = 8
    while at + 8 <= len(head):
        length = int.from_bytes(head[at:at + 4], "big")
        kind = head[at + 4:at + 8]
        if kind == b"eXIf":
            payload = head[at + 8:at + 8 + length]
            return tiff_ifds(lambda off, n, blob=payload: blob[off:off + n])
        if kind == b"IEND" or length > len(head):
            break
        at += 12 + length
    return None


def _transpose_of(orientation):
    """Pillow's transpose method for an Orientation value, or None."""
    if not isinstance(orientation, int):
        return None
    name = TRANSPOSE_OF.get(orientation)
    if not name:
        return None
    module = pil_image()
    # Pillow 9.1 moved these constants under Transpose
    methods = getattr(module, "Transpose", module)
    return getattr(methods, name, None)


def oriented(img, orientation=None):
    """The pixels of an open image, turned the way its EXIF says.

    Pillow decodes the stored pixels and reads the Orientation tag without
    applying it, so a photo a camera was held at an angle for comes out lying
    on its side in every thumbnail, preview and album art. A raw file's own
    value is what stands for the preview JPEG embedded inside it - a camera
    writes the preview uncorrected and records the turn on the file - so when
    `orientation` is given it wins over whatever the image carries itself.
    """
    if not orientation:
        try:
            orientation = img.getexif().get(TIFF_ORIENTATION)
        except Exception:
            orientation = None
    if isinstance(orientation, float) and orientation.is_integer():
        orientation = int(orientation)
    method = _transpose_of(orientation)
    if method is None:
        return img
    try:
        return img.transpose(method)
    except Exception:
        return img


ORIENT_CACHE = {}


def image_orientation(full):
    """The way an image wants to be shown, as an EXIF Orientation value.

    ExifTool reads the tag reliably across camera formats but answers in words;
    the built-in TIFF reader parses the same tag from the file itself and is
    what stands in when ExifTool is not installed. A missing, empty or
    shapeless answer counts as upright, which needs no transpose at all.
    """
    key = _stat_key(full)
    if key is None:
        return None
    cached = ORIENT_CACHE.get(full)
    if cached and cached[0] == key:
        return cached[1]
    value = None
    tags = exiftool_tags(full, ["Orientation"])
    if tags:
        words = (tags.get("Orientation") or "").strip().lower()
        # a tag some other tool answered with the bare number reads as is
        if words.isdigit():
            value = int(words)
        else:
            for number, name in ORIENT_WORDS:
                if words == name:
                    value = number
                    break
    if value is None:
        try:
            with open(full, "rb") as f:
                def reader(offset, length, handle=f):
                    handle.seek(offset)
                    return handle.read(length)
                parsed = tiff_ifds(reader)
                value = tiff_number(parsed[0], TIFF_ORIENTATION) if parsed \
                    else None
        except (OSError, struct.error, ValueError):
            value = None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if value not in TRANSPOSE_OF:
        value = None                      # upright, or a value that means nothing
    if len(ORIENT_CACHE) > 256:
        ORIENT_CACHE.clear()
    ORIENT_CACHE[full] = (key, value)
    return value


def _pil_reduce(source, width, target, orientation=None):
    """Resize source to width px wide with Pillow.

    The pixels are turned the way their EXIF says before the frame is measured,
    so a photo held at an angle comes out as it was meant to be seen rather
    than lying on its side. True when `target`.part now holds the shrunk
    image, None when the image is already that small, False when Pillow cannot
    help at all.
    """
    img = pil_open(source)
    if img is None:
        return False
    tmp = target + ".part"
    try:
        with img:
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img = oriented(img, orientation)
            if img.width <= width:
                return None                 # nothing to shrink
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


def _thumb_jpeg(source, width, target, orientation=None):
    """Re-encode an image to a JPEG no wider than `width`, never upscaling.

    The grid thumbnails, the details preview and the album art all use this:
    the light JPEG format keeps them small, and an image already at or under
    the width keeps its pixels instead of being shrunk. The orientation is
    applied before the size is measured, because a quarter turn swaps the axes.
    """
    img = pil_open(source)
    if img is None:
        return False
    tmp = target + ".part"
    try:
        with img:
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img = oriented(img, orientation)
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


def _ffmpeg_reduce(src, width, target, orientation=None):
    """Resize with ffmpeg into `target`; True on success.

    The fallback for a file Pillow cannot open. It turns the pixels with a
    transpose filter as well, so the fallback shows a photo at an angle the
    same way the Pillow path does.
    """
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    tmp = target + ".part"
    try:
        turn = FFMPEG_ORIENT.get(orientation)
        filter = "scale=%d:-1" % max(1, width)
        if turn:
            filter += "," + turn
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                        "-i", src, "-vf", filter,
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
    # a photo a camera was held at an angle for: the turn the file asks for,
    # applied to whatever decode the rest of this function makes
    orientation = image_orientation(path)
    width = int(scale * native_size[0]) if native_size else 0
    target = os.path.join(IMAGE_CACHE_DIR,
                          _image_cache_key(path, key, width, orientation) + ".jpg")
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
                shrunk = _pil_reduce(source, width, target, orientation)
                if shrunk is None:
                    # already small enough to hand over as it is - except that a
                    # raw file's preview is stored uncorrected, so a turned one
                    # has to be re-encoded rather than copied byte for byte
                    if orientation:
                        shrunk = _thumb_jpeg(source, width, target,
                                             orientation)
                    elif decodable:
                        shrunk = _copy_file(source, target)
                elif not shrunk:
                    shrunk = _ffmpeg_reduce(source, width, target, orientation)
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
        if decodable and os.path.isfile(source):
            # the cache copy could not be written (e.g. the cache folder is
            # not writable): hand over the extracted preview itself rather
            # than nothing - it is already a browser-paintable JPEG on disk
            return source
        # a native image that could not be reduced still shows, full-size
        return path if ext in NATIVE_IMAGE_EXTS else None


def video_thumb(path, width=VIDEO_THUMB_WIDTH):
    """One frame of a video as a small JPEG, for the image grid.

    The frame is taken a fraction of the way into the file, not from its very
    start: the opening is too often a black title card or a studio logo, which
    says nothing about what the video holds. Lives in the same cache as the
    scaled images, keyed by width, so a folder scrolls smoothly after the first
    pass and costs one ffmpeg call per file version. None means ffmpeg could
    not produce a frame.
    """
    key = _stat_key(path)
    if key is None:
        return None
    target = os.path.join(IMAGE_CACHE_DIR,
                          ("v%d_" % int(VIDEO_THUMB_SEEK_FRACTION * 100)
                           if VIDEO_THUMB_SEEK_FRACTION else "v")
                          + _image_cache_key(path, key, width) + ".jpg")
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
                # -ss before -i is a keyframe seek: it jumps straight there
                # instead of decoding everything up to it, which is the whole
                # of the cost on a long file
                seek = []
                duration = media.cached_duration(path)
                if duration:
                    at = max(0.0, duration * VIDEO_THUMB_SEEK_FRACTION)
                    seek = ["-ss", "%.3f" % at]
                subprocess.run(
                    [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
                    + seek
                    + ["-i", path, "-vf", "scale=%d:-1" % max(1, width),
                       "-frames:v", "1", "-f", "image2",
                       "-c:v", "mjpeg", tmp],
                    capture_output=True, timeout=120, check=False,
                    creationflags=NO_WINDOW)
                if not (os.path.isfile(tmp) and os.path.getsize(tmp) > 0) and seek:
                    if os.path.isfile(tmp):
                        os.remove(tmp)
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
    """(width, height) of an image, decoding as little as possible.

    The size is the one the file is *shown* at, not the one its pixels are
    stored at: a photo a camera was held at an angle for is swapped, exactly as
    the thumbnails and the details rows are.
    """
    ext = os.path.splitext(path)[1].lower()
    key = _stat_key(path)
    if key is None:
        return None
    cached = IMAGE_SIZE_CACHE.get(path)
    if cached and cached[0] == key:
        return cached[1]
    size = None
    if ext in RAW_IMAGE_EXTS:
        tags = exiftool_tags(path, ["ImageWidth", "ImageHeight",
                                    "Orientation"])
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
    if size and image_orientation(path) in ORIENT_SWAPS_AXES:
        size = (size[1], size[0])
    if len(IMAGE_SIZE_CACHE) > 256:
        IMAGE_SIZE_CACHE.clear()
    IMAGE_SIZE_CACHE[path] = (key, size)
    return size
