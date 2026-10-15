"""Binary fixtures for the tests, built by hand so nothing outside the
standard library is needed.

The hand-built files are smaller than real ones but exercise the same parser
paths: the TIFF IFD chain (with every value stored past the 4-byte inline
limit), a multi-count RATIONAL, an embedded preview JPEG inside a raw file,
and the ISO-BMFF box order that decides whether an MP4 needs converting.
"""
import os
import struct

TIFF_LONG, TIFF_SHORT, TIFF_RATIONAL, TIFF_ASCII = 4, 3, 5, 2


def _pack_value(tcode, value):
    """(count, raw bytes) for one TIFF value."""
    if tcode == TIFF_ASCII:
        raw = value if isinstance(value, bytes) else value.encode("ascii") + b"\x00"
        return len(raw), raw
    values = value if isinstance(value, tuple) else (value,)
    fmt = {TIFF_SHORT: "H", TIFF_LONG: "I", TIFF_RATIONAL: "II",
           10: "ii"}[tcode]
    count = (len(values) + 1) // 2 if tcode in (TIFF_RATIONAL, 10) else len(values)
    return count, struct.pack("<%d%s" % (count, fmt), *values)


def _write_ifd(entries, blob_at):
    """One IFD block plus its (separately stored) value blobs.

    Values longer than four bytes are copied to blobs that follow, which is
    where the parsers have to follow the recorded offset to find them.
    """
    body, blobs = b"", b""
    for tag, tcode, value in entries:
        count, raw = _pack_value(tcode, value)
        body += struct.pack("<HHI", tag, tcode, count)
        if len(raw) <= 4:
            body += raw.ljust(4, b"\x00")
        else:
            body += struct.pack("<I", blob_at + len(blobs))
            blobs += raw + b"\x00"
    return struct.pack("<H", len(entries)) + body + struct.pack("<I", 0), blobs


def build_tiff(ifd0, exif=None, subifd=None, jpeg=None):
    """Little-endian TIFF with IFD0 and optional EXIF and SubIFD chains.

    The IFD blocks come first, then the value blobs of each one in order, so
    a blob never lands on another IFD's block. jpeg=(offset, bytes) records a
    preview JPEG the way a raw file does, via the JPEGInterchangeFormat and
    JPEGInterchangeFormatLength tags.
    """
    ifd0 = list(ifd0)
    extra = (1 if exif is not None else 0) + (1 if subifd is not None else 0) \
        + (2 if jpeg is not None else 0)
    n0 = len(ifd0) + extra
    exif_at = 8 + 2 + 12 * n0 + 4
    sub_at = exif_at + (2 + 12 * len(exif) + 4 if exif is not None else 0)
    if exif is not None:
        ifd0.append((34665, TIFF_LONG, (exif_at,)))
    if subifd is not None:
        ifd0.append((330, TIFF_LONG, (sub_at,)))
    if jpeg is not None:
        offset, _ = jpeg
        ifd0.append((513, TIFF_LONG, (offset,)))
        ifd0.append((514, TIFF_LONG, (len(jpeg[1]),)))

    blocks = [2 + 12 * len(ifd0) + 4]
    if exif is not None:
        blocks.append(2 + 12 * len(exif) + 4)
    if subifd is not None:
        blocks.append(2 + 12 * len(subifd) + 4)
    blob_base = 8 + sum(blocks)

    ifd0_block, blobs0 = _write_ifd(ifd0, blob_base)
    exif_block, blobs1 = (b"", b"")
    if exif is not None:
        exif_block, blobs1 = _write_ifd(exif, blob_base + len(blobs0))
    sub_block, blobs2 = (b"", b"")
    if subifd is not None:
        sub_block, blobs2 = _write_ifd(subifd, blob_base + len(blobs0)
                                       + len(blobs1))
    assert len(ifd0_block) == blocks[0]
    if exif is not None:
        assert len(exif_block) == blocks[1]

    out = b"II\x2a\x00" + struct.pack("<I", 8)
    out += ifd0_block + exif_block + sub_block
    out += blobs0 + blobs1 + blobs2
    if jpeg is not None:
        out += jpeg[1]
    return out


def tiny_jpeg(width=640, height=480, marker_junk=b""):
    """A JPEG header with a real SOF0 but no scan data: enough for the size
    and EXIF parsers, which stop at the scan markers."""
    sof = (b"\xff\xc0" + struct.pack(">H", 17) + b"\x08"
           + struct.pack(">H", height) + struct.pack(">H", width) + b"\x03"
           + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01")
    return b"\xff\xd8" + marker_junk + sof + b"\xff\xd9"


def exif_jpeg(width=640, height=480, make="SONY", model="ILCE-7RM5",
              orientation=None, shutter=250, aperture=(28, 10), iso=800,
              focal=(85, 10), taken="2024:05:17 14:32:08", lens="FE 85mm F1.8",
              pixel_width=None):
    """A JPEG whose APP1 carries a TIFF EXIF block, like a camera's."""
    ifd0 = []
    if make:
        ifd0.append((271, TIFF_ASCII, make))
    if model:
        ifd0.append((272, TIFF_ASCII, model))
    if orientation is not None:
        ifd0.append((274, TIFF_SHORT, (orientation,)))
    exif = []
    if taken:
        exif.append((36867, TIFF_ASCII, taken))
    if shutter:
        exif.append((33434, TIFF_RATIONAL, (1, shutter)))
    if aperture:
        exif.append((33437, TIFF_RATIONAL, aperture))
    if iso:
        exif.append((34855, TIFF_SHORT, (iso,)))
    if focal:
        exif.append((37386, TIFF_RATIONAL, focal))
    if lens:
        exif.append((42036, TIFF_ASCII, lens))
    if pixel_width:
        exif.append((40962, TIFF_LONG, (pixel_width,)))
        exif.append((40963, TIFF_LONG, (pixel_height_of(pixel_width, width, height)),))
    tiff = build_tiff(ifd0, exif=exif if exif else None)
    app1 = b"Exif\x00\x00" + tiff
    return (b"\xff\xd8" + b"\xff\xe1" + struct.pack(">H", len(app1) + 2)
            + app1 + tiny_jpeg(width, height)[2:])


def pixel_height_of(pixel_width, width, height):
    return int(pixel_width * height / width)


def raw_with_preview(sensor=(9504, 6336), preview=(640, 480),
                     make="SONY", model="ILCE-7RM5", orientation=1):
    """A raw file: TIFF metadata plus a SubIFD holding the sensor size, and a
    preview JPEG recorded the way cameras record it."""
    preview_jpeg = tiny_jpeg(*preview)
    ifd0 = [(271, TIFF_ASCII, make), (272, TIFF_ASCII, model),
            (274, TIFF_SHORT, (orientation,))]
    exif = [(36867, TIFF_ASCII, "2026:02:26 15:06:21"),
            (34855, TIFF_SHORT, (800,)),
            (33434, TIFF_RATIONAL, (1, 320)),
            (33437, TIFF_RATIONAL, (56, 10)),
            (37386, TIFF_RATIONAL, (200, 1))]
    subifd = [(256, TIFF_LONG, (sensor[0],)), (257, TIFF_LONG, (sensor[1],))]
    # the header holds two more entries once the preview is recorded, so its
    # length is measured with them in place (minus the preview itself)
    offset = len(build_tiff(ifd0, exif=exif, subifd=subifd,
                            jpeg=(0, preview_jpeg))) - len(preview_jpeg)
    return build_tiff(ifd0, exif=exif, subifd=subifd,
                      jpeg=(offset, preview_jpeg))


def png(width=800, height=600):
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr
            + struct.pack(">I", 0) + b"\x00" * 64)


def png_with_exif(taken="2024:05:17 14:32:08", width=800, height=600):
    """A PNG whose EXIF sits in an eXIf chunk, the way phones write one.

    The chunk holds a bare TIFF block with DateTimeOriginal in its EXIF
    IFD, the same shape a camera file's block has.
    """
    tiff = build_tiff(ifd0=[], exif=[(36867, TIFF_ASCII, taken)])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr
            + struct.pack(">I", 0)
            + struct.pack(">I", len(tiff)) + b"eXIf" + tiff
            + struct.pack(">I", 0)
            + struct.pack(">I", 0) + b"IEND" + struct.pack(">I", 0))


def gif(width=320, height=240):
    return b"GIF89a" + struct.pack("<HH", width, height) + b"\x00" * 32


def bmp(width=128, height=64):
    return b"BM" + struct.pack("<I", 1000) + b"\x00" * 12 + \
        struct.pack("<ii", width, height) + b"\x00" * 28


def webp_lossy(width=640, height=480):
    """RIFF + VP8 chunk; the size sits in the key frame header."""
    data = b"\x00\x00\x00" + b"\x9d\x01\x2a" + struct.pack("<HH", width - 1,
                                                           height - 1)
    return (b"RIFF" + struct.pack("<I", len(data)) + b"WEBPVP8 "
            + struct.pack("<I", len(data)) + data)


def webp_lossless(width=320, height=240):
    data = b"\x2f" + struct.pack("<I", (width - 1) | ((height - 1) << 14))
    return (b"RIFF" + struct.pack("<I", len(data)) + b"WEBPVP8L"
            + struct.pack("<I", len(data)) + data)


def webp_extended(width=300, height=200):
    data = b"\x10\x00\x00\x00" + struct.pack("<I", width - 1)[:3] \
        + struct.pack("<I", height - 1)[:3]
    return (b"RIFF" + struct.pack("<I", len(data)) + b"WEBPVP8X"
            + struct.pack("<I", len(data)) + data)


def mp4(faststart=True, moov_payload=b"\x00\x00\x00\x10moov"):
    """An ISO-BMFF file whose only real content is the moov position."""
    mdat = b"\x00\x00\x00\x10mdat" + b"\x00" * 8
    ftyp = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 12
    if faststart:
        return ftyp + moov_payload + mdat
    return ftyp + mdat + moov_payload


def pdf(pages=2):
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R 5 0 R] /Count %d >>" % pages]
    objs += [b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
             b"<< >>"]
    objs += [b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n"
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref
    return out


def write_tree(root, files):
    """Create root/<name> = bytes for each {name: bytes} and return root."""
    os.makedirs(root, exist_ok=True)
    for name, blob in files.items():
        path = os.path.join(root, name.replace("/", os.sep))
        os.makedirs(os.path.dirname(path) or root, exist_ok=True)
        with open(path, "wb") as f:
            f.write(blob)
    return root


def make_media_dir(root):
    """A music folder (tracks plus a cover), a mixed folder and a photo
    folder, each small enough to parse quickly."""
    write_tree(os.path.join(root, "music"), {
        "01 one.mp3": b"ID3" + b"\x00" * 3000,
        "02 two.flac": b"fLaC" + b"\x00" * 3000,
        "cover.jpg": png(600, 600),
        "sub/03 three.mp3": b"ID3" + b"\x00" * 3000,
    })
    write_tree(os.path.join(root, "mixed"), {
        "a.jpg": png(100, 100),
        "b.mp4": mp4(),
        "c.mp3": b"ID3" + b"\x00" * 3000,
        "d.mp3": b"ID3" + b"\x00" * 3000,
        "film.mkv": b"\x00" * 2000000,
    })
    write_tree(os.path.join(root, "photos"), {
        "IMG_0001.ARW": raw_with_preview(),
        "IMG_0002.JPG": exif_jpeg(),
        "note.txt": b"hello",
        "trip/IMG_0003.ARW": raw_with_preview(sensor=(3872, 2592)),
    })
    return root
