"""Unit tests for scripts/myftp/exif.py: the TIFF reader and ExifTool.

The built-in reader is exercised against hand-built blocks in both byte
orders; the ExifTool side is exercised with its subprocess stubbed, so the
tag mapping, the caches and the fallbacks are tested whether or not the
program is installed.
"""
import os
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "scripts"))
import serve                                    # noqa: E402
import fixtures                                 # noqa: E402
from myftp import exif                          # noqa: E402


def build_tiff(ifd0, exif_entries=None, subifd=None, endian="little"):
    """A TIFF block in either byte order, values inline where they fit."""
    prefix = b"MM\x00\x2a" if endian == "big" else b"II\x2a\x00"
    tag_fmt = ">" if endian == "big" else "<"

    def pack_entry(tag, tcode, count):
        return struct.pack("%sHHI" % tag_fmt, tag, tcode, count)

    def pack_value(tcode, value):
        values = value if isinstance(value, tuple) else (value,)
        fmt = {3: "H", 4: "I", 2: "s", 5: "II", 10: "ii"}[tcode]
        count = (len(values) + 1) // 2 if tcode in (5, 10) else len(values)
        if tcode == 2:
            raw = value if isinstance(value, bytes) else \
                str(value).encode("ascii") + b"\x00"
            return len(raw), raw
        return count, struct.pack("%s%d%s" % ("<" if endian == "little"
                                             else ">", count, fmt), *values)

    entries = list(ifd0)
    extra = (1 if exif_entries is not None else 0) + (1 if subifd is not None
                                                     else 0)
    exif_at = 8 + 2 + 12 * (len(entries) + extra) + 4
    sub_at = exif_at + (2 + 12 * len(exif_entries) + 4
                        if exif_entries is not None else 0)
    if exif_entries is not None:
        entries.append((34665, 4, (exif_at,)))
    if subifd is not None:
        entries.append((330, 4, (sub_at,)))

    def block(items, links_at=0):
        body, blobs = b"", b""
        for tag, tcode, value in items:
            count, raw = pack_value(tcode, value)
            body += pack_entry(tag, tcode, count)
            if len(raw) <= 4:
                body += raw.ljust(4, b"\x00")
            else:
                body += struct.pack("%sI" % tag_fmt, links_at + len(blobs))
                blobs += raw + b"\x00"
        return (struct.pack("%sH" % tag_fmt, len(items)) + body
                + struct.pack("%sI" % tag_fmt, 0), blobs)

    # the blocks come first and every value blob after them, so the offsets
    # each one records are the ones the reader will find (measured with a
    # throw-away first pass, then written for real)
    head, blobs0 = block(entries)
    exif_block, blobs1 = ((b"", b"") if exif_entries is None
                          else block(exif_entries))
    sub_block, blobs2 = ((b"", b"") if subifd is None else block(subifd))
    blob_base = 8 + len(head) + len(exif_block) + len(sub_block)
    head, blobs0 = block(entries, blob_base)
    exif_block, blobs1 = ((b"", b"") if exif_entries is None
                          else block(exif_entries, blob_base + len(blobs0)))
    sub_block, blobs2 = ((b"", b"") if subifd is None
                         else block(subifd, blob_base + len(blobs0)
                                    + len(blobs1)))
    return (prefix + struct.pack(tag_fmt + "I", 8) + head + exif_block
            + sub_block + blobs0 + blobs1 + blobs2)


def reader_for(blob):
    def reader(offset, size):
        return blob[offset:offset + size]
    return reader


class TiffWalkTests(unittest.TestCase):
    def parse(self, blob):
        return exif.tiff_ifds(reader_for(blob))

    def test_little_endian(self):
        blob = build_tiff([(271, 2, "SONY"), (272, 2, "ILCE-7RM5")])
        ifds, endian = self.parse(blob)
        self.assertEqual(endian, "<")
        self.assertEqual(exif.tiff_text(ifds, 271), "SONY")
        self.assertEqual(exif.tiff_text(ifds, 272), "ILCE-7RM5")

    def test_big_endian(self):
        blob = build_tiff([(271, 2, "SONY"), (272, 2, "ILCE-7RM5")],
                          endian="big")
        ifds, endian = self.parse(blob)
        self.assertEqual(endian, ">")
        self.assertEqual(exif.tiff_text(ifds, 271), "SONY")
        self.assertEqual(exif.tiff_text(ifds, 272), "ILCE-7RM5")

    def test_a_short_header_is_not_a_tiff(self):
        self.assertIsNone(exif.tiff_ifds(reader_for(b"II*\x00\x08")))

    def test_a_wrong_magic_number_is_not_a_tiff(self):
        blob = b"II" + struct.pack("<H", 43) + struct.pack("<I", 8)
        self.assertIsNone(exif.tiff_ifds(reader_for(blob)))
        blob = b"II" + struct.pack("<H", 42) + struct.pack("<I", 8)
        self.assertIsNone(exif.tiff_ifds(reader_for(b"II*\x00\x08\x00\x00")))
        self.assertIsNone(exif.tiff_ifds(reader_for(
            b"XX*\x00\x08\x00\x00\x00\x00\x00\x00")))

    def test_an_ifd_offset_of_zero_is_nothing(self):
        blob = b"II\x2a\x00" + struct.pack("<I", 0)
        ifds, _ = self.parse(blob)
        self.assertEqual(ifds, [])

    def test_an_ifd_past_the_end_stops_the_walk(self):
        blob = b"II\x2a\x00" + struct.pack("<I", 4096)
        ifds, _ = self.parse(blob)
        self.assertEqual(ifds, [])

    def test_a_count_that_cannot_be_right_stops_the_walk(self):
        # one IFD claiming a thousand entries in three bytes of file
        blob = b"II\x2a\x00" + struct.pack("<I", 8) + struct.pack("<H", 2000)
        ifds, _ = self.parse(blob)
        self.assertEqual(ifds, [])

    def test_an_ifd_that_points_at_itself_terminates(self):
        # a circular chain must not spin: the walk keeps its own ledger
        head = struct.pack("<H", 0) + struct.pack("<I", 8)
        blob = b"II\x2a\x00" + struct.pack("<I", 8) + head
        ifds, _ = self.parse(blob)
        self.assertEqual(ifds, [{}])

    def test_the_exif_ifd_is_followed(self):
        blob = build_tiff([(271, 2, "SONY")],
                          exif_entries=[(36867, 2, "2024:05:17 14:32:08"),
                                        (34855, 3, (800,))])
        ifds, _ = self.parse(blob)
        self.assertEqual(exif.tiff_text(ifds, 36867), "2024:05:17 14:32:08")
        self.assertEqual(exif.tiff_number(ifds, 34855), 800)

    def test_the_sub_ifd_is_followed(self):
        blob = build_tiff([], subifd=[(256, 4, (9504,)), (257, 4, (6336,))])
        ifds, _ = self.parse(blob)
        self.assertEqual(exif.tiff_size(ifds), (9504, 6336))

    def test_the_gps_ifd_is_followed_too(self):
        # GPS data lives in an IFD of its own, behind its own link tag
        gps = build_tiff([(1, 2, "N"), (2, 2, "W")])
        at = 8 + len(build_tiff([(34853, 4, (0,))]))
        blob = build_tiff([(34853, 4, (at,))]) + gps
        ifds, _ = self.parse(blob)
        self.assertEqual(len(ifds), 2)
        self.assertEqual(exif.tiff_text(ifds, 1), "N")
        self.assertEqual(exif.tiff_text(ifds, 2), "W")

    def test_a_link_at_an_offset_that_was_seen_is_not_walked_twice(self):
        blob = build_tiff([], subifd=[(256, 4, (100,))])
        ifds, _ = self.parse(blob)
        self.assertEqual(len(ifds), 2)

    def test_a_raw_file_keeps_its_size_in_the_sub_ifd(self):
        blob = fixtures.raw_with_preview(sensor=(3872, 2592))
        ifds, _ = self.parse(blob)
        self.assertEqual(exif.tiff_size(ifds), (3872, 2592))


class TiffValueTests(unittest.TestCase):
    def reader_factory(self, chunks):
        def reader(offset, size):
            for start, data in chunks.items():
                if start <= offset < start + len(data):
                    return data[offset - start:offset - start + size]
            return b"\x00" * size
        return reader

    def test_an_ascii_tag_is_one_string(self):
        value = exif.tiff_value(reader_for(b"AB\x00\x00"), "<",
                                b"AB\x00\x00", 2, 2)
        self.assertEqual(value, "AB")

    def test_an_ascii_tag_past_the_four_byte_limit(self):
        blob = build_tiff([(42036, 2, "FE 85mm F1.8")])
        ifds, _ = exif.tiff_ifds(reader_for(blob))
        self.assertEqual(exif.tiff_text(ifds, 42036), "FE 85mm F1.8")

    def test_a_rational_pair_at_an_offset(self):
        packed = struct.pack("<II", 1, 2) + struct.pack("<II", 3, 4)
        reader = self.reader_factory({8: packed})
        value = exif.tiff_value(reader, "<", struct.pack("<I", 8), 5, 2)
        self.assertEqual(value, (0.5, 0.75))

    def test_a_rational_with_a_zero_denominator_reads_as_nothing(self):
        reader = self.reader_factory({8: struct.pack("<II", 5, 0)})
        value = exif.tiff_value(reader, "<", struct.pack("<I", 8), 5, 1)
        self.assertEqual(value, (None,))

    def test_an_srational_with_a_negative_value(self):
        reader = self.reader_factory({8: struct.pack("<ii", -1, 2)})
        value = exif.tiff_value(reader, "<", struct.pack("<I", 8), 10, 1)
        self.assertEqual(value, (-0.5,))

    def test_an_out_of_range_count_is_refused(self):
        inline = struct.pack("<I", 1)
        for count in (0, -1, 99999):
            self.assertIsNone(exif.tiff_value(self.reader_factory({}), "<",
                                              inline, 4, count), count)

    def test_a_value_whose_offset_runs_past_the_data(self):
        short = lambda offset, size: b""
        self.assertIsNone(exif.tiff_value(short, "<",
                                          struct.pack("<I", 4096), 3, 3))

    def test_an_offset_that_comes_back_short_is_refused(self):
        reader = self.reader_factory({8: struct.pack("<H", 1)})
        self.assertIsNone(exif.tiff_value(reader, "<",
                                          struct.pack("<I", 8), 3, 4))

    def test_an_unknown_type_keeps_its_raw_bytes(self):
        value = exif.tiff_value(self.reader_factory({}), "<",
                                struct.pack("<I", 7), 99, 1)
        self.assertEqual(value, b"\x07")

    def test_big_endian_numbers(self):
        value = exif.tiff_value(self.reader_factory({}), ">",
                                struct.pack(">HH", 3, 7), 3, 2)
        self.assertEqual(value, (3, 7))

    def test_a_packed_length_that_does_not_match(self):
        value = exif.tiff_value(self.reader_factory({}), "<",
                                struct.pack("<HHH", 1, 2, 3), 3, 0)
        self.assertIsNone(value)


class HeaderTests(unittest.TestCase):
    """The image headers the size is read from."""

    def test_png(self):
        self.assertEqual(exif.png_size(fixtures.png(800, 600)), (800, 600))
        self.assertIsNone(exif.png_size(b"\x89PNG\r\n\x1a\n" + b"\x00" * 8))
        self.assertIsNone(exif.png_size(b"not a png"))

    def test_gif(self):
        self.assertEqual(exif.gif_size(fixtures.gif(320, 240)), (320, 240))
        self.assertIsNone(exif.gif_size(b"GIF89a"))
        self.assertEqual(exif.gif_size(b"GIF87a" + struct.pack("<HH", 3, 4)
                                       + b"\x00" * 4), (3, 4))

    def test_bmp(self):
        self.assertEqual(exif.bmp_size(fixtures.bmp(128, 64)), (128, 64))
        self.assertIsNone(exif.bmp_size(b"BM" + b"\x00" * 8))
        self.assertIsNone(exif.bmp_size(b"not a bmp at all"))

    def test_webp(self):
        self.assertEqual(exif.webp_size(fixtures.webp_lossy(640, 480)),
                         (640, 480))
        self.assertEqual(exif.webp_size(fixtures.webp_lossless(320, 240)),
                         (320, 240))
        self.assertEqual(exif.webp_size(fixtures.webp_extended(300, 200)),
                         (300, 200))
        self.assertIsNone(exif.webp_size(b"RIFF" + b"\x00" * 20))

    def test_webp_of_an_unknown_chunk(self):
        head = b"RIFF" + struct.pack("<I", 20) + b"WEBPANMF" + b"\x00" * 20
        self.assertIsNone(exif.webp_size(head))

    def test_a_jpegs_size(self):
        size, ifds = exif.jpeg_size_and_exif(
            fixtures.tiny_jpeg(640, 480))
        self.assertEqual(size, (640, 480))
        self.assertEqual(ifds, [])

    def test_a_progressive_jpeg(self):
        sof = (b"\xff\xc2" + struct.pack(">H", 17) + b"\x08"
               + struct.pack(">H", 300) + struct.pack(">H", 400) + b"\x03"
               + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01")
        size, ifds = exif.jpeg_size_and_exif(
            b"\xff\xd8" + sof + b"\xff\xd9")
        self.assertEqual(size, (400, 300))

    def test_the_marker_walk_skips_padding_and_restart_markers(self):
        sof = (b"\xff\xc1" + struct.pack(">H", 17) + b"\x08"
               + struct.pack(">H", 10) + struct.pack(">H", 20) + b"\x03"
               + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01")
        head = (b"\xff\xd8" + b"\xff\xd0\xff\xd1" + b"\xff\x01" + b"\xff\xff"
                + sof + b"\xff\xda" + b"\x00" * 8)
        size, _ = exif.jpeg_size_and_exif(head)
        self.assertEqual(size, (20, 10))

    def test_a_second_sof_after_the_scan_is_not_read(self):
        first = (b"\xff\xc0" + struct.pack(">H", 17) + b"\x08"
                 + struct.pack(">H", 10) + struct.pack(">H", 20) + b"\x03"
                 + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01")
        second = (b"\xff\xc0" + struct.pack(">H", 17) + b"\x08"
                  + struct.pack(">H", 999) + struct.pack(">H", 999) + b"\x03"
                  + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01")
        head = b"\xff\xd8" + first + b"\xff\xda\x00\x04\x00\x00" + second
        size, _ = exif.jpeg_size_and_exif(head)
        self.assertEqual(size, (20, 10))

    def test_an_app1_that_is_not_exif_is_ignored(self):
        head = (b"\xff\xd8" + b"\xff\xe1" + struct.pack(">H", 8)
                + b"XXXX\x00\x00")
        size, ifds = exif.jpeg_size_and_exif(head)
        self.assertIsNone(size)
        self.assertEqual(ifds, [])

    def test_a_segment_whose_length_is_nonsense_stops_the_walk(self):
        head = b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 1) + b"\x00" * 8
        size, ifds = exif.jpeg_size_and_exif(head)
        self.assertIsNone(size)

    def test_a_truncated_head_is_not_a_size(self):
        self.assertEqual(exif.jpeg_size_and_exif(b"\xff\xd8")[:1], (None,))
        self.assertEqual(exif.jpeg_size_and_exif(b"")[:1], (None,))


class RowTests(unittest.TestCase):
    def rows_of(self, blob):
        ifds, _ = exif.tiff_ifds(reader_for(blob))
        return {label: value for label, value in exif.exif_rows(ifds)}

    def test_nothing_gives_no_rows(self):
        self.assertEqual(exif.exif_rows([]), [])
        self.assertEqual(exif.exif_rows([{}]), [])

    def test_the_model_that_starts_with_the_make_is_the_camera(self):
        rows = self.rows_of(build_tiff([(271, 2, "Canon"),
                                        (272, 2, "Canon EOS 5D Mark IV")]))
        self.assertEqual(rows["Camera"], "Canon EOS 5D Mark IV")

    def test_two_different_names_are_joined(self):
        rows = self.rows_of(build_tiff([(271, 2, "NIKON CORPORATION"),
                                        (272, 2, "NIKON D850")]))
        self.assertEqual(rows["Camera"], "NIKON CORPORATION NIKON D850")

    def test_a_model_with_no_make(self):
        rows = self.rows_of(build_tiff([(272, 2, "ILCE-7RM5")]))
        self.assertEqual(rows["Camera"], "ILCE-7RM5")

    def test_the_software_row(self):
        rows = self.rows_of(build_tiff([(305, 2, "darktable 4.6")]))
        self.assertEqual(rows["Software"], "darktable 4.6")

    def test_the_settings_rows(self):
        rows = self.rows_of(build_tiff(
            [(271, 2, "SONY"), (272, 2, "ILCE-7RM5")],
            exif_entries=[(36867, 2, "2024:05:17 14:32:08"),
                          (33434, 5, (1, 4000)),
                          (33437, 5, (18, 10)),
                          (34855, 3, (640,)),
                          (37386, 5, (55, 1)),
                          (42036, 2, "FE 55mm F1.8")]))
        self.assertEqual(rows["Taken"], "2024-05-17 14:32:08")
        self.assertEqual(rows["Exposure"], "1/4000 s")
        self.assertEqual(rows["Aperture"], "f/1.8")
        self.assertEqual(rows["ISO"], "640")
        self.assertEqual(rows["Focal length"], "55 mm")
        self.assertEqual(rows["Lens"], "FE 55mm F1.8")

    def test_a_long_exposure(self):
        rows = self.rows_of(build_tiff([], exif_entries=[(33434, 5, (3, 1))]))
        self.assertEqual(rows["Exposure"], "3 s")

    def test_a_wide_open_aperture(self):
        # f/1.8 is one decimal already; f/3.55 reads as f/3.5
        rows = self.rows_of(build_tiff([], exif_entries=[(33437, 5, (71, 20))]))
        self.assertEqual(rows["Aperture"], "f/3.5")
        rows = self.rows_of(build_tiff([], exif_entries=[(33437, 5, (18, 10))]))
        self.assertEqual(rows["Aperture"], "f/1.8")

    def test_a_zero_setting_is_not_reported(self):
        # a camera that wrote 0 for "unknown" says nothing rather than "0"
        rows = self.rows_of(build_tiff([], exif_entries=[(33434, 5, (0, 1))]))
        self.assertNotIn("Exposure", rows)

    def test_the_size_orients_itself(self):
        blob = build_tiff([(274, 3, (6,))])
        ifds, _ = exif.tiff_ifds(reader_for(blob))
        self.assertEqual(exif.exif_size_oriented(ifds, (100, 200)), (200, 100))

    def test_a_size_with_no_orientation_stays(self):
        self.assertEqual(exif.exif_size_oriented([], (100, 200)), (100, 200))
        self.assertEqual(exif.exif_size_oriented([{274: ("six",)}],
                                                 (100, 200)), (100, 200))
        self.assertIsNone(exif.exif_size_oriented([{274: (6,)}], None))


class FormatTests(unittest.TestCase):
    def test_number(self):
        self.assertEqual(exif.fmt_number(2), "2")
        self.assertEqual(exif.fmt_number(2.0), "2")
        self.assertEqual(exif.fmt_number(2.04), "2")
        self.assertEqual(exif.fmt_number(2.06), "2.1")
        self.assertEqual(exif.fmt_number(1.8), "1.8")

    def test_exposure(self):
        self.assertEqual(exif.fmt_exposure(1), "1 s")
        self.assertEqual(exif.fmt_exposure(2), "2 s")
        self.assertEqual(exif.fmt_exposure(0.5), "1/2 s")
        self.assertEqual(exif.fmt_exposure(0.004), "1/250 s")
        self.assertEqual(exif.fmt_exposure(1.004), "1 s")

    def test_the_size_picks_the_largest_pair(self):
        # a raw file's IFD0 holds a tiny preview, its SubIFD the sensor
        ifds = [{256: (1616,), 257: (1080,)}, {256: (9504,), 257: (6336,)}]
        self.assertEqual(exif.tiff_size(ifds), (9504, 6336))
        self.assertIsNone(exif.tiff_size([{}]))
        self.assertIsNone(exif.tiff_size([{256: (10,)}]))


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-prev-")
        exif.PREVIEW_CACHE.clear()

    def tearDown(self):
        exif.PREVIEW_CACHE.clear()
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, name, blob):
        path = os.path.join(self.root, name)
        with open(path, "wb") as f:
            f.write(blob)
        return path

    def strip_based(self, datas):
        """A raw file whose preview is JPEG data held in strips.

        The strip offsets can only be known once the header is built, so the
        header is built once to measure it, and once for real - the way a
        camera's writer does.
        """
        tags = [(259, 3, (6,)), (273, 4, (0,) * len(datas)),
                (279, 4, (0,) * len(datas))]
        at = len(build_tiff(tags))
        offsets, counts = [], []
        for data in datas:
            offsets.append(at)
            counts.append(len(data))
            at += len(data)
        head = build_tiff([(259, 3, (6,)), (273, 4, tuple(offsets)),
                           (279, 4, tuple(counts))])
        assert len(head) == len(build_tiff(tags))
        return head + b"".join(datas)

    def test_a_cameras_preview(self):
        path = self.write("cam.ARW", fixtures.raw_with_preview())
        data = exif.preview_jpeg(path)
        self.assertTrue(data.startswith(b"\xff\xd8"))
        self.assertTrue(data.endswith(b"\xff\xd9"))

    def test_the_answer_is_cached(self):
        path = self.write("cam.ARW", fixtures.raw_with_preview())
        first = exif.preview_jpeg(path)
        calls = []
        saved = exif.tiff_ifds

        def counted(reader):
            calls.append(reader)
            return saved(reader)

        exif.tiff_ifds = counted
        try:
            self.assertEqual(exif.preview_jpeg(path), first)
        finally:
            exif.tiff_ifds = saved
        self.assertEqual(calls, [])

    def test_a_strip_based_raw_file(self):
        # an older camera only says "this strip is JPEG data"
        preview = fixtures.tiny_jpeg(640, 480)
        data = exif.preview_jpeg(
            self.write("old.ARW", self.strip_based([preview])))
        self.assertEqual(data, preview)

    def test_the_largest_span_wins(self):
        # one file can hold more than one JPEG: the biggest is the preview
        small = fixtures.tiny_jpeg(64, 64)
        big = fixtures.tiny_jpeg(640, 480)
        blob = (fixtures.raw_with_preview(preview=(64, 64)) + big)
        data = exif.preview_jpeg(self.write("two.ARW", blob))
        self.assertEqual(data, small)

    def test_a_file_with_no_preview(self):
        path = self.write("plain.ARW", build_tiff([(271, 2, "SONY")]))
        self.assertIsNone(exif.preview_jpeg(path))

    def test_data_that_is_not_a_jpeg(self):
        blob = self.strip_based([b"\x00" * 32])
        self.assertIsNone(exif.preview_jpeg(self.write("junk.ARW", blob)))

    def test_a_missing_file(self):
        self.assertIsNone(exif.preview_jpeg(
            os.path.join(self.root, "gone.ARW")))


class FakeProc:
    def __init__(self, stdout=b"", returncode=0):
        self.stdout = stdout
        self.returncode = returncode


class ExiftoolTagTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-tool-")
        self.path = os.path.join(self.root, "cam.ARW")
        with open(self.path, "wb") as f:
            f.write(fixtures.raw_with_preview())
        self.saved = (exif.EXIFTOOL, exif.subprocess.run)
        exif.EXIFTAG_CACHE.clear()
        exif.PREVIEW_CACHE.clear()

    def tearDown(self):
        (exif.EXIFTOOL, exif.subprocess.run) = self.saved
        exif.EXIFTAG_CACHE.clear()
        exif.PREVIEW_CACHE.clear()
        shutil.rmtree(self.root, ignore_errors=True)

    def stub(self, stdout=b"", error=None):
        calls = []

        def run(args, **kwargs):
            calls.append(args)
            if error is not None:
                raise error
            return FakeProc(stdout, 0)

        exif.subprocess.run = run
        return calls

    def test_no_exiftool_means_no_tags(self):
        exif.EXIFTOOL = ""
        self.assertIsNone(exif.exiftool_tags(self.path, ["ISO"]))

    def test_the_command_asks_for_each_tag_in_order(self):
        calls = self.stub(b"9504\n6336\n")
        tags = exif.exiftool_tags(self.path, ["ImageWidth", "ImageHeight"])
        self.assertEqual(tags, {"ImageWidth": "9504", "ImageHeight": "6336"})
        self.assertEqual(calls[0][1:-1],
                         ["-f", "-s3", "-ImageWidth", "-ImageHeight"])
        self.assertEqual(calls[0][-1], self.path)

    def test_a_dash_is_a_tag_that_is_not_there(self):
        self.stub(b"800\n-\n")
        tags = exif.exiftool_tags(self.path, ["ISO", "FNumber"])
        self.assertEqual(tags, {"ISO": "800"})

    def test_fewer_lines_than_tags(self):
        self.stub(b"800\n")
        tags = exif.exiftool_tags(self.path, ["ISO", "FNumber", "LensModel"])
        self.assertEqual(tags, {"ISO": "800"})

    def test_a_run_that_cannot_happen_is_no_tags(self):
        self.stub(error=OSError("no exiftool"))
        self.assertIsNone(exif.exiftool_tags(self.path, ["ISO"]))

    def test_the_answer_is_cached_per_file(self):
        calls = self.stub(b"800\n")
        self.assertEqual(exif.exiftool_tags(self.path, ["ISO"]), {"ISO": "800"})
        self.assertEqual(exif.exiftool_tags(self.path, ["ISO"]), {"ISO": "800"})
        self.assertEqual(len(calls), 1)

    def test_a_superset_satisfies_a_smaller_ask(self):
        self.stub(b"9504\n6336\n")
        first = exif.exiftool_tags(self.path, ["ImageWidth", "ImageHeight"])
        calls = self.stub(b"")
        self.assertEqual(exif.exiftool_tags(self.path, ["ImageWidth"]), first)

    def test_a_tag_that_was_never_read_is_asked_for(self):
        self.stub(b"9504\n6336\n")
        exif.exiftool_tags(self.path, ["ImageWidth", "ImageHeight"])
        calls = self.stub(b"800\n")
        self.assertEqual(exif.exiftool_tags(self.path, ["ISO"]), {"ISO": "800"})
        self.assertEqual(len(calls), 1)

    def test_a_rewritten_file_is_read_again(self):
        calls = self.stub(b"800\n")
        exif.exiftool_tags(self.path, ["ISO"])
        stamp = (2000000000.0, 2000000000.0)
        os.utime(self.path, stamp)
        exif.exiftool_tags(self.path, ["ISO"])
        self.assertEqual(len(calls), 2)

    def test_a_missing_file_has_no_tags(self):
        self.assertIsNone(exif.exiftool_tags(
            os.path.join(self.root, "gone.ARW"), ["ISO"]))


class ExiftoolMetaTests(ExiftoolTagTests):
    def meta(self, stdout):
        """exiftool_meta returns rows, the way image_meta() hands them on."""
        self.stub(stdout)
        return exif.exiftool_meta(self.path)

    def test_no_exiftool_is_no_meta(self):
        exif.EXIFTOOL = ""
        self.assertIsNone(exif.exiftool_meta(self.path))

    def test_a_camera_file(self):
        lines = [b"9504", b"6336", b"SONY", b"ILCE-7RM5", b"1",
                 b"2026:02:26 15:06:21", b"1/320", b"5.6", b"800", b"200 mm",
                 b"FE 200mm F2.8", b"", b"13.7.1"]
        rows = {label: value for label, value in self.meta(
            b"\n".join(lines) + b"\n")}
        self.assertEqual(rows["Dimensions"], "9504 × 6336")
        self.assertEqual(rows["Resolution"], "60.2 MP")
        self.assertEqual(rows["Taken"], "2026-02-26 15:06:21")
        # Sony's model does not repeat its make, so both are shown
        self.assertEqual(rows["Camera"], "SONY ILCE-7RM5")
        self.assertEqual(rows["Exposure"], "1/320")
        self.assertEqual(rows["Aperture"], "f/5.6")
        self.assertEqual(rows["ISO"], "800")
        self.assertEqual(rows["Focal length"], "200 mm")
        self.assertEqual(rows["Lens"], "FE 200mm F2.8")
        self.assertEqual(rows["Software"], "13.7.1")

    def test_a_turned_camera_swaps_its_dimensions(self):
        rows = {label: value for label, value in
                self.meta(b"4000\n3000\nSONY\nILCE\nRotate 90 CW\n")}
        self.assertEqual(rows["Dimensions"], "3000 × 4000")

    def test_a_upright_camera_keeps_its_dimensions(self):
        rows = {label: value for label, value in
                self.meta(b"4000\n3000\nSONY\nILCE\nHorizontal (normal)\n")}
        self.assertEqual(rows["Dimensions"], "4000 × 3000")

    def test_a_focal_length_that_is_not_a_number(self):
        # the tag asks for the number in mm; "50 mm" is kept as it came
        lines = [b"4000", b"3000", b"SONY", b"ILCE", b"1", b"", b"", b"", b"",
                 b"50 mm", b"", b"", b""]
        rows = {label: value for label, value in
                self.meta(b"\n".join(lines) + b"\n")}
        self.assertEqual(rows["Focal length"], "50 mm")

    def test_no_size_is_no_meta(self):
        self.assertIsNone(self.meta(b"\n"))
        self.assertIsNone(self.meta(b"-\n-\nSONY\nILCE\n"))
        self.assertIsNone(self.meta(b"wide\n3000\nSONY\nILCE\n"))


class ExiftoolPreviewTests(ExiftoolTagTests):
    def test_the_preview_is_read_straight_from_the_program(self):
        blob = fixtures.tiny_jpeg(640, 480)
        calls = self.stub(blob)
        data = exif.exiftool_preview(self.path)
        self.assertEqual(data, blob)
        self.assertIn("-PreviewImage", calls[0])

    def test_something_that_is_not_a_jpeg(self):
        self.stub(b"not a jpeg at all")
        self.assertIsNone(exif.exiftool_preview(self.path))

    def test_a_jpeg_that_was_truncated(self):
        blob = fixtures.tiny_jpeg(640, 480)
        self.stub(blob[:-2])
        self.assertIsNone(exif.exiftool_preview(self.path))

    def test_a_run_that_fails(self):
        self.stub(error=OSError("no exiftool"))
        self.assertIsNone(exif.exiftool_preview(self.path))

    def test_no_exiftool_is_no_preview(self):
        exif.EXIFTOOL = ""
        self.assertIsNone(exif.exiftool_preview(self.path))

    def test_a_missing_file(self):
        self.assertIsNone(exif.exiftool_preview(
            os.path.join(self.root, "gone.ARW")))

    def test_the_preview_is_cached_per_file(self):
        blob = fixtures.tiny_jpeg(640, 480)
        self.stub(blob)
        first = exif.exiftool_preview(self.path)
        calls = self.stub(blob)
        self.assertEqual(exif.exiftool_preview(self.path), first)
        self.assertEqual(len(calls), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
