"""EXIF and camera raw metadata: the built-in TIFF reader and ExifTool.

Images and camera raw files (ARW, DNG, CR2, ...) are read straight from their
headers here, so the server needs no third-party module to report their
dimensions and settings. ExifTool is used as well when it is installed: it
reads a raw file's settings and its embedded preview JPEG more reliably
across cameras than the built-in reader does.
"""
import os
import shutil
import struct
import subprocess
import sys

from myftp.state import DATA_ROOT, NO_WINDOW, _stat_key


def _find_exiftool():
    """The ExifTool to run, or "" when there is none.

    The vendored tree under lib/exif-tools is a Windows (Strawberry Perl)
    build: its exiftool.exe must never be executed on Linux/macOS. Off
    Windows an executable vendored `exiftool` script wins, then the one on
    PATH (apt libimage-exiftool-perl / brew exiftool). The built-in TIFF
    reader below stays as the dependency-free fallback either way.
    """
    tools_dir = os.path.join(DATA_ROOT, "lib", "exif-tools")
    if sys.platform == "win32":
        bundled = os.path.join(tools_dir, "exiftool.exe")
        if os.path.isfile(bundled):
            return bundled
    else:
        bundled = os.path.join(tools_dir, "exiftool")
        if os.path.isfile(bundled) and os.access(bundled, os.X_OK):
            return bundled
    return shutil.which("exiftool") or ""


# ExifTool reads a raw file's embedded preview JPEG reliably across every
# camera format. It is preferred when present; the built-in TIFF reader
# below stays as a dependency-free fallback.
EXIFTOOL = _find_exiftool()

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
            # an SRATIONAL's numerator and denominator are signed: a negative
            # exposure compensation must not read as an enormous positive one
            fmt = "I" if tcode == 5 else "i"
            pairs = struct.unpack("%s%d%s" % (endian, count * 2, fmt),
                                  raw[:total])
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


def fmt_number(value):
    return "%d" % value if abs(value - round(value)) < 0.05 else "%.1f" % value


def fmt_exposure(seconds):
    if seconds >= 1:
        return "%s s" % fmt_number(round(seconds, 2))
    return "1/%d s" % round(1 / seconds)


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


PREVIEW_CACHE = {}
EXIFTAG_CACHE = {}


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
