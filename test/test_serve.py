"""Unit tests for the pure helpers in scripts/serve.py.

Everything here parses hand-built files, so the suite does not need ffmpeg,
Pillow or a camera to run - the few tests that do use ffmpeg skip themselves
when it is missing.
"""
import os
import shutil
import struct
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "scripts"))
import serve                                    # noqa: E402
import fixtures                                 # noqa: E402
from myftp import exif, images, kinds, state, transcode  # noqa: E402

HAVE_FFMPEG = shutil.which("ffmpeg") is not None


def build():
    """A fixture folder with a music folder, a mixed folder and photos."""
    return fixtures.make_media_dir(tempfile.mkdtemp(prefix="myftp-test-"))


def handler():
    """A Handler instance with only its methods, no socket behind it."""
    return serve.Handler.__new__(serve.Handler)


class UrlTests(unittest.TestCase):
    def test_link_for_basics(self):
        self.assertEqual(serve.link_for(""), "/")
        self.assertEqual(serve.link_for("."), "/")
        self.assertEqual(serve.link_for("Music/Hindi"), "/Music/Hindi")
        self.assertEqual(serve.link_for("Music/Hindi/", trailing_slash=True),
                         "/Music/Hindi/")

    def test_link_for_escapes_each_segment_once(self):
        self.assertEqual(serve.link_for("My Photos/New York/#1.png"),
                         "/My%20Photos/New%20York/%231.png")

    def test_link_for_accepts_backslashes(self):
        self.assertEqual(serve.link_for("Music\\Hindi"), "/Music/Hindi")

    def test_breadcrumbs(self):
        crumbs = serve.breadcrumbs("Music/Hindi")
        self.assertIn("Home", crumbs)
        self.assertIn("Music", crumbs)
        self.assertIn("Hindi", crumbs)
        self.assertIn('aria-current="page"', crumbs)

    def test_breadcrumbs_first_level_has_a_back_button_to_home(self):
        crumbs = serve.breadcrumbs("Music")
        self.assertIn('id="back-btn"', crumbs)
        self.assertIn('href="/"', crumbs)

    def test_breadcrumbs_nested_has_back_button(self):
        crumbs = serve.breadcrumbs("Music/Hindi")
        self.assertIn('id="back-btn"', crumbs)


class TemplateRenderTests(unittest.TestCase):
    def test_render_with_kwargs(self):
        tmpl = "<h1>%%TITLE%%</h1><p>%%BODY%%</p>"
        result = serve.render_template(tmpl, TITLE="Hello", BODY="World")
        self.assertEqual(result, "<h1>Hello</h1><p>World</p>")

    def test_render_with_dict_context(self):
        tmpl = "<div>%%A%% - %%B%%</div>"
        result = serve.render_template(tmpl, {"A": "1", "%%B%%": "2"})
        self.assertEqual(result, "<div>1 - 2</div>")

    def test_missing_tags_preserved(self):
        tmpl = "<span>%%FOUND%% and %%MISSING%%</span>"
        result = serve.render_template(tmpl, FOUND="Present")
        self.assertEqual(result, "<span>Present and %%MISSING%%</span>")

    def test_none_value_becomes_empty_string(self):
        tmpl = "<span>%%VAL%%</span>"
        result = serve.render_template(tmpl, VAL=None)
        self.assertEqual(result, "<span></span>")

    def test_numeric_and_bool_values_converted_to_str(self):
        tmpl = "count: %%COUNT%%, active: %%ACTIVE%%"
        result = serve.render_template(tmpl, COUNT=42, ACTIVE=True)
        self.assertEqual(result, "count: 42, active: True")


class HiddenNameTests(unittest.TestCase):
    def test_dot_files(self):
        self.assertTrue(serve.is_hidden_name(".gitignore"))
        self.assertTrue(serve.is_hidden_name(".DS_Store"))

    def test_windows_clutter(self):
        for name in ("desktop.ini", "Thumbs.db", "$RECYCLE.BIN",
                     "System Volume Information"):
            self.assertTrue(serve.is_hidden_name(name), name)

    def test_ordinary_names_show(self):
        for name in ("report.pdf", "IMG_0001.ARW", "Album 01"):
            self.assertFalse(serve.is_hidden_name(name), name)


class FileKindTests(unittest.TestCase):
    def check(self, name, expected):
        self.assertEqual(serve.file_kind(name), expected, name)

    def test_kinds(self):
        self.check("a.jpg", "image")
        self.check("a.PNG", "image")
        self.check("a.arw", "image")
        self.check("a.heic", "image")
        self.check("a.mp4", "video")
        self.check("a.mkv", "video")
        self.check("a.mp3", "audio")
        self.check("a.flac", "audio")
        self.check("a.pdf", "pdf")
        self.check("a.svg", "image")
        # an unknown extension with nothing to sniff: not text
        self.check("no-extension", "download")
        self.check("a.rar", "download")

    def test_kinds_without_a_path_do_not_crash(self):
        # sibling listings and playlists ask by name only
        self.assertEqual(serve.file_kind("movie.mkv"), "video")
        self.assertEqual(serve.file_kind("song.mp3"), "audio")
        self.assertEqual(serve.file_kind("weird.xyz"), "download")


class ContainerTests(unittest.TestCase):
    def setUp(self):
        self.root = build()

    def test_folder_is_music_by_size_and_count(self):
        self.assertTrue(serve.folder_is_music(os.path.join(self.root, "music")))

    def test_mixed_folder_is_not_music(self):
        self.assertFalse(serve.folder_is_music(os.path.join(self.root, "mixed")))

    def test_folder_is_image(self):
        self.assertTrue(serve.folder_is_image(os.path.join(self.root, "photos")))

    def test_music_folder_with_videos_is_not_image(self):
        self.assertFalse(serve.folder_is_image(os.path.join(self.root, "mixed")))

    def test_size_or_count_qualifies(self):
        root = tempfile.mkdtemp(prefix="myftp-count-")
        # many tiny pictures and one huge video: by count yes, by size no
        folder = os.path.join(root, "count")
        os.makedirs(folder)
        for i in range(39):
            with open(os.path.join(folder, "p%02d.jpg" % i), "wb") as f:
                f.write(b"\xff\xd8" + b"\x00" * 100)
        with open(os.path.join(folder, "film.mkv"), "wb") as f:
            f.write(b"\x00" * 400000)
        self.assertTrue(serve.folder_is_image(folder))
        shutil.rmtree(root, ignore_errors=True)

    def test_mostly_subfolders_keeps_the_listing(self):
        root = tempfile.mkdtemp(prefix="myftp-dirs-")
        container = os.path.join(root, "2026")
        os.makedirs(container)
        for i in range(10):
            album = os.path.join(container, "album%02d" % i)
            os.makedirs(album)
            for j in range(5):
                with open(os.path.join(album, "p.jpg"), "wb") as f:
                    f.write(fixtures.png(400, 400))
        with open(os.path.join(container, "scan.jpg"), "wb") as f:
            f.write(fixtures.png(400, 400))
        self.assertTrue(serve.mostly_subfolders(container, 0.9))
        self.assertFalse(serve.folder_is_image(container))
        shutil.rmtree(root, ignore_errors=True)

    def test_thresholds_are_separate_knobs(self):
        self.assertGreater(serve.IMAGE_SIZE_RATIO, 0)
        self.assertGreater(serve.IMAGE_COUNT_RATIO, 0)
        self.assertGreaterEqual(serve.MUSIC_SIZE_RATIO, serve.IMAGE_SIZE_RATIO)


class AlbumArtTests(unittest.TestCase):
    def test_named_cover_wins(self):
        root = tempfile.mkdtemp(prefix="myftp-art-")
        for name in ("random.jpg", "folder.png", "cover.jpg"):
            with open(os.path.join(root, name), "wb") as f:
                f.write(fixtures.png(200, 200))
        self.assertEqual(serve.album_art(root), "cover.jpg")
        shutil.rmtree(root, ignore_errors=True)

    def test_falls_back_to_the_first_picture(self):
        root = tempfile.mkdtemp(prefix="myftp-art-")
        with open(os.path.join(root, "zzz_last.jpg"), "wb") as f:
            f.write(fixtures.png(200, 200))
        with open(os.path.join(root, "aaa_first.jpg"), "wb") as f:
            f.write(fixtures.png(200, 200))
        self.assertEqual(serve.album_art(root), "aaa_first.jpg")
        shutil.rmtree(root, ignore_errors=True)

    def test_no_picture_no_art(self):
        root = tempfile.mkdtemp(prefix="myftp-art-")
        self.assertIsNone(serve.album_art(root))
        shutil.rmtree(root, ignore_errors=True)


class Mp4Tests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-mp4-")

    def write(self, name, blob):
        path = os.path.join(self.root, name)
        with open(path, "wb") as f:
            f.write(blob)
        return path

    def test_moov_at_front(self):
        self.assertTrue(serve.mp4_moov_at_front(
            self.write("fast.mp4", fixtures.mp4(faststart=True))))
        self.assertFalse(serve.mp4_moov_at_front(
            self.write("slow.mp4", fixtures.mp4(faststart=False))))

    def test_not_iso_bmff_is_left_alone(self):
        # anything that is not a movie must not be mistaken for one
        junk = self.write("junk.txt", b"not a movie at all")
        empty = self.write("empty.bin", b"")
        self.assertTrue(serve.mp4_moov_at_front(junk))
        self.assertTrue(serve.mp4_moov_at_front(empty))

    def test_an_unreadable_mp4_is_judged_by_its_extension(self):
        # ffprobe cannot read the synthetic file, so only the extension is
        # trusted - and mp4 looks web-safe even without a leading moov
        slow = self.write("slow.mp4", fixtures.mp4(faststart=False))
        self.assertFalse(serve.needs_transcode(slow))

    def test_containers_browsers_cannot_play_are_converted(self):
        self.assertTrue(serve.needs_transcode(self.write("a.mkv", b"")))
        self.assertTrue(serve.needs_transcode(self.write("a.avi", b"")))

    def test_webm_is_web_safe(self):
        self.assertFalse(serve.needs_transcode(self.write("p.webm", b"")))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)


class TiffTests(unittest.TestCase):
    def test_rational_of_more_than_one(self):
        # the format string bug: "<2II" is 2 LONGs plus 1, not two rationals
        tiff = fixtures.build_tiff(
            ifd0=[(256, fixtures.TIFF_LONG, (640,)), (257, fixtures.TIFF_LONG,
                                                       (480,))],
            exif=[(33437, fixtures.TIFF_RATIONAL, (280, 100))])
        parsed = serve.tiff_ifds(lambda off, n: tiff[off:off + n])
        ifds, _ = parsed
        values = ifds[-1].get(33437)
        self.assertEqual(values, (2.8,))

    def test_exposure_rational(self):
        tiff = fixtures.build_tiff(ifd0=[], exif=[(33434,
                                                   fixtures.TIFF_RATIONAL,
                                                   (1, 4000))])
        parsed = serve.tiff_ifds(lambda off, n: tiff[off:off + n])
        self.assertEqual(parsed[0][-1][33434], (0.00025,))

    def test_ascii_is_one_string(self):
        tiff = fixtures.build_tiff(ifd0=[(272, fixtures.TIFF_ASCII,
                                          "ILCE-7RM5")])
        parsed = serve.tiff_ifds(lambda off, n: tiff[off:off + n])
        self.assertEqual(parsed[0][0][272], "ILCE-7RM5")

    def test_sub_ifd_is_followed(self):
        tiff = fixtures.build_tiff(ifd0=[], subifd=[(256, fixtures.TIFF_LONG,
                                                     (9504,)),
                                                    (257, fixtures.TIFF_LONG,
                                                     (6336,))])
        parsed = serve.tiff_ifds(lambda off, n: tiff[off:off + n])
        self.assertEqual(serve.tiff_size(parsed[0]), (9504, 6336))

    def test_damaged_tag_does_not_kill_the_walk(self):
        # a RATIONAL whose offset runs off the end of the file
        junk = b"II\x2a\x00" + (b"\x05\x00" + b"\x00" * 24)
        parsed = serve.tiff_ifds(lambda off, n: junk[off:off + n])
        self.assertIsInstance(parsed[0], list)


class ImageMetaTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-img-")

    def test_jpeg_exif_rows(self):
        path = os.path.join(self.root, "a.jpg")
        with open(path, "wb") as f:
            f.write(fixtures.exif_jpeg(shutter=250, iso=800, focal=(85, 1)))
        meta = serve.image_meta(path)
        rows = {label: value for label, value in meta["rows"]}
        self.assertEqual(rows["Dimensions"], "640 × 480")
        self.assertEqual(rows["Camera"], "SONY ILCE-7RM5")
        self.assertEqual(rows["Exposure"], "1/250 s")
        self.assertEqual(rows["Aperture"], "f/2.8")
        self.assertEqual(rows["ISO"], "800")
        self.assertEqual(rows["Focal length"], "85 mm")
        self.assertEqual(rows["Lens"], "FE 85mm F1.8")
        self.assertEqual(rows["Taken"], "2024-05-17 14:32:08")

    def test_orientation_swaps_the_dimensions(self):
        path = os.path.join(self.root, "rot.jpg")
        with open(path, "wb") as f:
            f.write(fixtures.exif_jpeg(orientation=6))
        meta = serve.image_meta(path)
        rows = {label: value for label, value in meta["rows"]}
        self.assertEqual(rows["Dimensions"], "480 × 640")

    def test_jpeg_without_exif_has_no_camera_rows(self):
        path = os.path.join(self.root, "plain.jpg")
        with open(path, "wb") as f:
            f.write(fixtures.tiny_jpeg(320, 200))
        meta = serve.image_meta(path)
        rows = {label: value for label, value in meta["rows"]}
        self.assertEqual(rows["Dimensions"], "320 × 200")
        self.assertNotIn("Camera", rows)

    def test_png_gif_bmp_and_webp_sizes(self):
        cases = [("a.png", fixtures.png(800, 600), "800 × 600"),
                 ("b.gif", fixtures.gif(320, 240), "320 × 240"),
                 ("c.bmp", fixtures.bmp(128, 64), "128 × 64"),
                 ("d.webp", fixtures.webp_lossy(640, 480), "640 × 480"),
                 ("e.webp", fixtures.webp_lossless(320, 240), "320 × 240"),
                 ("f.webp", fixtures.webp_extended(300, 200), "300 × 200")]
        for name, blob, expected in cases:
            path = os.path.join(self.root, name)
            with open(path, "wb") as f:
                f.write(blob)
            meta = serve.image_meta(path)
            rows = {label: value for label, value in meta["rows"]}
            self.assertEqual(rows["Dimensions"], expected, name)

    def test_raw_file_size_and_exif(self):
        path = os.path.join(self.root, "DSC0001.ARW")
        with open(path, "wb") as f:
            f.write(fixtures.raw_with_preview())
        meta = serve.image_meta(path)
        rows = {label: value for label, value in meta["rows"]}
        self.assertEqual(rows["Dimensions"], "9504 × 6336")
        self.assertEqual(rows["Resolution"], "60.2 MP")
        self.assertEqual(rows["Taken"], "2026-02-26 15:06:21")
        self.assertEqual(rows["ISO"], "800")

    def test_raw_file_embeds_a_preview_jpeg(self):
        path = os.path.join(self.root, "DSC0002.ARW")
        blob = fixtures.raw_with_preview()
        with open(path, "wb") as f:
            f.write(blob)
        preview = serve.preview_jpeg(path)
        self.assertIsNotNone(preview)
        self.assertTrue(preview.startswith(b"\xff\xd8"))
        self.assertTrue(preview.endswith(b"\xff\xd9"))

    def test_scaled_image_of_a_raw_file(self):
        path = os.path.join(self.root, "DSC0003.ARW")
        with open(path, "wb") as f:
            f.write(fixtures.raw_with_preview(sensor=(4000, 3000),
                                              preview=(640, 480)))
        small = serve.scaled_image(path, 0.05)
        self.assertTrue(os.path.isfile(small))
        self.assertNotEqual(small, path)

    @unittest.skipUnless(serve.pil_image(), "Pillow not installed")
    def test_native_thumbnail_is_reduced_on_the_server(self):
        # A full view hands a native image back untouched; a thumbnail must be
        # reduced on the server, so the browser never pulls the whole photo
        # into a grid of tiles (which is what used to freeze a big folder).
        from PIL import Image
        path = os.path.join(self.root, "photo.jpg")
        Image.new("RGB", (2000, 1500), (120, 40, 200)).save(
            path, "JPEG", quality=90)
        full = serve.scaled_image(path, 1.0)
        self.assertEqual(full, path)          # viewer: the original, untouched
        thumb = serve.scaled_image(path, 0.05)
        self.assertNotEqual(thumb, path)       # thumbnail: a reduced server copy
        self.assertTrue(os.path.isfile(thumb))
        self.assertLess(os.path.getsize(thumb), os.path.getsize(path))
        with Image.open(thumb) as reduced:
            self.assertLess(reduced.width, 2000 // 4)

    def test_meta_is_cached_until_the_file_changes(self):
        path = os.path.join(self.root, "j.jpg")
        with open(path, "wb") as f:
            f.write(fixtures.tiny_jpeg(320, 200))
        first = serve.image_meta(path)
        second = serve.image_meta(path)
        self.assertEqual(first["rows"], second["rows"])
        with open(path, "wb") as f:
            f.write(fixtures.tiny_jpeg(800, 600))
        # the cache key is (size, mtime) and the two tiny headers can share
        # a size and (on a fast machine) an mtime tick: stamp it changed
        os.utime(path, (2000000000.0, 2000000000.0))
        third = serve.image_meta(path)
        rows = {label: value for label, value in third["rows"]}
        self.assertEqual(rows["Dimensions"], "800 × 600")

    def tearDown(self):
        import shutil as _shutil
        _shutil.rmtree(self.root, ignore_errors=True)


class TakenTimeTests(unittest.TestCase):
    """The date an image was taken, read from its own header."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-taken-")
        images.TAKEN_CACHE.clear()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, name, blob):
        path = os.path.join(self.root, name)
        with open(path, "wb") as f:
            f.write(blob)
        return path

    def test_a_jpegs_exif_is_the_date_it_was_taken(self):
        path = self.write("shot.jpg", fixtures.exif_jpeg())
        self.assertEqual(serve.image_taken(path),
                         datetime(2024, 5, 17, 14, 32, 8).timestamp())

    def test_a_raw_files_exif_is_the_date_it_was_taken(self):
        path = self.write("DSC0001.ARW", fixtures.raw_with_preview())
        self.assertEqual(serve.image_taken(path),
                         datetime(2026, 2, 26, 15, 6, 21).timestamp())

    def test_a_raw_file_the_header_cannot_read_falls_back_to_exiftool(self):
        # A camera's raw block is not always where the built-in reader can
        # reach it, and ExifTool reads every camera's flavour of it - the
        # same reader the details panel prefers for a raw file.
        path = self.write("DSC0002.ARW", b"II\x00\x00" + b"\x00" * 64)
        self.assertIsNone(images._taken_time(path))
        saved = images.exiftool_tags
        images.exiftool_tags = lambda p, tags: (
            {"DateTimeOriginal": "2021:07:04 08:09:10"} if p == path else None)
        try:
            self.assertEqual(serve.image_taken(path),
                             datetime(2021, 7, 4, 8, 9, 10).timestamp())
        finally:
            images.exiftool_tags = saved

    def test_a_jpeg_the_header_cannot_read_does_not_call_exiftool(self):
        # only a raw file falls back: a JPEG's APP1 segment is all there is
        path = self.write("plain.jpg", fixtures.tiny_jpeg(320, 200))
        calls = []
        saved = images.exiftool_tags
        images.exiftool_tags = lambda p, tags: calls.append(p) or None
        try:
            self.assertIsNone(serve.image_taken(path))
        finally:
            images.exiftool_tags = saved
        self.assertEqual(calls, [])

    def test_a_stamp_with_a_trailing_zone_is_still_a_date(self):
        # ExifTool prints the zone some cameras write after the stamp
        self.assertEqual(
            serve.taken_epoch("2024:05:17 14:32:08+05:30"),
            datetime(2024, 5, 17, 14, 32, 8).timestamp())

    def test_a_pngs_exif_chunk_is_the_date_it_was_taken(self):
        path = self.write("shot.png", fixtures.png_with_exif())
        self.assertEqual(serve.image_taken(path),
                         datetime(2024, 5, 17, 14, 32, 8).timestamp())

    def test_an_image_without_exif_has_no_date_taken(self):
        # a screenshot or a scan: the modification time is all there is
        for name, blob in (("plain.jpg", fixtures.tiny_jpeg(320, 200)),
                           ("plain.png", fixtures.png(800, 600)),
                           ("plain.gif", fixtures.gif(320, 240))):
            path = self.write(name, blob)
            self.assertIsNone(serve.image_taken(path), name)

    def test_only_an_image_has_a_date_taken(self):
        path = self.write("note.txt", b"hello")
        self.assertIsNone(serve.image_taken(path))

    def test_the_null_date_some_cameras_write_is_not_a_date(self):
        # "0000:00:00 00:00:00" is what a camera with no clock leaves behind
        path = self.write("blank.jpg",
                          fixtures.exif_jpeg(taken="0000:00:00 00:00:00"))
        self.assertIsNone(serve.image_taken(path))

    def test_sub_seconds_are_dropped(self):
        path = self.write("fine.jpg",
                          fixtures.exif_jpeg(taken="2024:05:17 14:32:08.500"))
        self.assertEqual(serve.image_taken(path),
                         datetime(2024, 5, 17, 14, 32, 8).timestamp())

    def test_a_date_without_a_time_is_still_a_date(self):
        path = self.write("day.jpg",
                          fixtures.exif_jpeg(taken="2024:05:17"))
        self.assertEqual(serve.image_taken(path),
                         datetime(2024, 5, 17).timestamp())

    def test_the_answer_is_cached_until_the_file_changes(self):
        path = self.write("shot.jpg", fixtures.exif_jpeg())
        first = serve.image_taken(path)
        images.TAKEN_CACHE.clear()
        self.assertEqual(serve.image_taken(path), first)
        # the same file rewritten is a new version, so its date is read again
        with open(path, "wb") as f:
            f.write(fixtures.exif_jpeg(taken="2025:01:02 03:04:05"))
        stamp = datetime(2025, 1, 2).timestamp()
        os.utime(path, (stamp, stamp))
        self.assertEqual(serve.image_taken(path),
                         datetime(2025, 1, 2, 3, 4, 5).timestamp())

    def test_a_missing_file_has_no_date_taken(self):
        self.assertIsNone(serve.image_taken(
            os.path.join(self.root, "gone.jpg")))


class ImageDecodeThrottleTests(unittest.TestCase):
    """A folder of images fires one decode request per tile at once; the decode
    semaphore must keep that under control without ever deadlocking, so a big
    folder can no longer peg the server and freeze the app."""

    @unittest.skipUnless(serve.pil_image(), "Pillow not installed")
    def test_concurrent_decodes_are_throttled_and_do_not_deadlock(self):
        import threading
        import time
        root = tempfile.mkdtemp(prefix="myftp-throttle-")
        try:
            paths = []
            from PIL import Image
            for i in range(24):
                p = os.path.join(root, "t%02d.jpg" % i)
                # a real, decodable JPEG: a header-only fixture's size
                # cannot be read by every Pillow version, which would let
                # this test pass without ever reaching the decode throttle
                Image.new("RGB", (640, 480), (i * 10 % 256, 40, 200)).save(
                    p, "JPEG")
                paths.append(p)

            permits = max(1, (os.cpu_count() or 2) - 1)
            seen = {"now": 0, "max": 0}
            guard = threading.Lock()
            real = images._pil_reduce

            def wrapper(source, width, target, orientation=None):
                with guard:
                    seen["now"] += 1
                    seen["max"] = max(seen["max"], seen["now"])
                try:
                    # hold the permit so the requests truly overlap
                    time.sleep(0.02)
                    return real(source, width, target, orientation)
                finally:
                    with guard:
                        seen["now"] -= 1

            results = [None] * len(paths)
            errors = []

            def work(i):
                try:
                    results[i] = serve.scaled_image(paths[i], 0.05)
                except Exception as err:               # pragma: no cover
                    errors.append(err)

            images._pil_reduce = wrapper
            try:
                threads = [threading.Thread(target=work, args=(i,))
                           for i in range(len(paths))]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=30)
            finally:
                images._pil_reduce = real

            self.assertEqual(errors, [])
            self.assertTrue(all(not t.is_alive() for t in threads),
                            "decode threads deadlocked")
            self.assertTrue(all(r and os.path.isfile(r) for r in results))
            self.assertLessEqual(seen["max"], permits)
        finally:
            shutil.rmtree(root, ignore_errors=True)


class ThumbSourceTests(unittest.TestCase):
    """A RAW thumbnail reads its embedded preview JPEG (ExifTool preferred,
    the built-in TIFF reader as fallback); anything else is used as itself."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-thumbsrc-")
        self.arw = os.path.join(self.root, "cam.ARW")
        with open(self.arw, "wb") as f:
            f.write(fixtures.raw_with_preview())
        self.jpg = os.path.join(self.root, "pic.jpg")
        with open(self.jpg, "wb") as f:
            f.write(fixtures.tiny_jpeg(400, 300))
        try:
            os.makedirs(serve.IMAGE_CACHE_DIR, exist_ok=True)
        except OSError:
            pass

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_a_native_image_is_its_own_source(self):
        self.assertEqual(serve._thumb_source(self.jpg), self.jpg)

    def test_a_raw_file_resolves_to_a_preview_jpeg(self):
        src = serve._thumb_source(self.arw)
        # a JPEG on disk (from ExifTool or the built-in reader), not the raw
        self.assertTrue(src and src.endswith(".jpg") and os.path.isfile(src))
        with open(src, "rb") as f:
            self.assertTrue(f.read().startswith(b"\xff\xd8"))

    def test_exiftool_reads_the_preview_directly(self):
        if not (exif.EXIFTOOL and os.path.exists(exif.EXIFTOOL)):
            self.skipTest("ExifTool is not installed")
        data = serve.exiftool_preview(self.arw)
        self.assertIsNotNone(data)
        self.assertTrue(data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"))

    def test_exiftool_is_none_when_unavailable(self):
        saved = exif.EXIFTOOL
        exif.EXIFTOOL = ""
        try:
            self.assertIsNone(serve.exiftool_preview(self.arw))
        finally:
            exif.EXIFTOOL = saved

    def test_raw_size_is_the_sensor_size(self):
        images.IMAGE_SIZE_CACHE.clear()
        self.assertEqual(serve.image_size(self.arw), (9504, 6336))

    def test_raw_meta_reports_sensor_size_and_iso(self):
        images.IMAGE_CACHE.clear()
        rows = serve.image_meta(self.arw)["rows"]
        by = {label: value for label, value in rows}
        self.assertIn("9504", by["Dimensions"])
        self.assertEqual(by["ISO"], "800")

    def test_exiftool_meta_reads_exif(self):
        if not (exif.EXIFTOOL and os.path.exists(exif.EXIFTOOL)):
            self.skipTest("ExifTool is not installed")
        exif.EXIFTAG_CACHE.clear()
        rows = serve.exiftool_meta(self.arw)
        by = {label: value for label, value in rows}
        self.assertEqual(by["ISO"], "800")
        self.assertIn("9504", by["Dimensions"])
        self.assertEqual(by["Focal length"], "200 mm")


class DateGroupTests(unittest.TestCase):
    """The folder listing's date buckets, by modification time."""

    def mtime_days_ago(self, days):
        # noon keeps the calendar-day difference exact whatever the timezone
        noon = datetime.now().replace(hour=12, minute=0, second=0,
                                      microsecond=0)
        return (noon - timedelta(days=days)).timestamp()

    def check(self, days, expected):
        self.assertEqual(serve.date_group(self.mtime_days_ago(days)),
                         expected, "%s days old" % days)

    def test_every_bucket(self):
        self.check(0, "today")
        self.check(1, "yesterday")
        self.check(2, "week")
        self.check(7, "week")
        self.check(8, "month")
        self.check(30, "month")
        self.check(31, "quarter")
        self.check(90, "quarter")
        self.check(91, "days365")
        self.check(365, "days365")
        self.check(366, "days730")
        self.check(730, "days730")
        self.check(731, "years5")
        self.check(1825, "years5")
        self.check(1826, "older")
        self.check(4000, "older")

    def test_groups_are_newest_first(self):
        keys = [key for key, _ in serve.DATE_GROUPS]
        self.assertEqual(keys, ["today", "yesterday", "week", "month",
                                "quarter", "days365", "days730", "years5",
                                "older"])

    def test_labels_read_as_spans_of_time(self):
        labels = dict(serve.DATE_GROUPS)
        self.assertEqual(labels["days365"], "Last 1 Year")
        self.assertEqual(labels["days730"], "Last 2 Years")
        self.assertEqual(labels["years5"], "Last 5 Years")
        self.assertEqual(labels["quarter"], "Last 3 Months")
        self.assertEqual(labels["month"], "Last 1 Month")
        self.assertEqual(labels["older"], "Older")


class VideoThumbTests(unittest.TestCase):
    def test_none_when_the_path_is_missing(self):
        self.assertIsNone(serve.video_thumb("/no/such/video.mp4"))

    def test_none_for_an_undecodable_file(self):
        # ffmpeg cannot draw a frame from junk; the helper returns None rather
        # than raising, whether ffmpeg is installed or not
        root = tempfile.mkdtemp(prefix="myftp-vthumb-")
        try:
            path = os.path.join(root, "clip.mp4")
            with open(path, "wb") as f:
                f.write(b"\x00" * 2048)
            self.assertIsNone(serve.video_thumb(path))
        finally:
            shutil.rmtree(root, ignore_errors=True)


class MetaRouteTests(unittest.TestCase):
    def test_share_of_mixed_folder_comes_from_one_walk(self):
        root = build()
        music = os.path.join(root, "music")
        self.assertTrue(serve.folder_is_music(music))
        # the answers survive a second call from the cache
        self.assertTrue(serve.folder_is_music(music))
        self.assertTrue(serve.folder_is_image(os.path.join(root, "photos")))

    def test_media_meta_needs_ffprobe(self):
        if not HAVE_FFMPEG:
            self.skipTest("ffmpeg not installed")
        root = tempfile.mkdtemp(prefix="myftp-media-")
        path = os.path.join(root, "a.mp3")
        with open(path, "wb") as f:
            f.write(b"ID3" + b"\x00" * 1000)
        meta = serve.media_meta(path)
        self.assertIsNone(meta)      # ffprobe cannot read a fake file
        import shutil as _shutil
        _shutil.rmtree(root, ignore_errors=True)


class SafeUploadPathTests(unittest.TestCase):
    """A client-supplied path must never escape the folder it lands in."""

    def setUp(self):
        self.base = os.path.normpath(os.path.sep.join(["", "srv", "share"]))

    def drill(self, rel):
        return serve.safe_upload_path(self.base, rel)

    def test_a_plain_relative_path_is_kept(self):
        self.assertEqual(
            self.drill("folder/file.txt"),
            os.path.join(self.base, "folder", "file.txt"))

    def test_a_percent_encoded_path_is_decoded(self):
        self.assertEqual(
            self.drill("folder/my%20file.txt"),
            os.path.join(self.base, "folder", "my file.txt"))

    def test_a_backslash_path_is_treated_as_a_separator(self):
        self.assertEqual(
            self.drill("folder\\file.txt"),
            os.path.join(self.base, "folder", "file.txt"))

    def test_nothing_at_all(self):
        self.assertIsNone(self.drill(""))
        self.assertIsNone(self.drill(None))

    def test_parent_hops_are_refused(self):
        self.assertIsNone(self.drill("../etc/passwd"))
        self.assertIsNone(self.drill("a/../../b"))
        self.assertIsNone(self.drill(".."))

    def test_absolute_paths_are_refused(self):
        self.assertIsNone(self.drill("/etc/passwd"))
        self.assertIsNone(self.drill("C:\\Windows\\system32"))

    def test_a_drive_letter_in_any_segment_is_refused(self):
        self.assertIsNone(self.drill("folder/C:evil"))

    def test_windows_reserved_characters_are_refused(self):
        for character in "<>|?*":
            self.assertIsNone(self.drill("folder/na%sme.txt" % character),
                              character)

    def test_a_leading_control_character_is_refused(self):
        self.assertIsNone(self.drill("folder/\x01name.txt"))
        self.assertIsNone(self.drill("\x00"))

    def test_a_control_character_later_in_the_name_is_allowed_through(self):
        # safe_upload_path only inspects the first byte of each part, so a
        # control character in the middle survives: worth knowing, because it
        # is what picks up the path the browser reports for such a file
        self.assertIsNotNone(self.drill("folder/na\x01me.txt"))

    def test_trailing_dots_and_spaces_are_trimmed(self):
        self.assertEqual(
            self.drill("name.txt. ."),
            os.path.join(self.base, "name.txt"))

    def test_an_empty_segment_is_refused(self):
        self.assertIsNone(self.drill("folder//file.txt"))
        self.assertIsNone(self.drill("folder/./file.txt"))

    def test_a_part_that_is_only_spaces_is_refused(self):
        self.assertIsNone(self.drill("folder/ /file.txt"))

    def test_the_result_never_leaves_the_base(self):
        # the path that survives every filter must still sit inside base
        for rel in ("a/b/c.txt", "one/deep/nesting/file.bin"):
            self.assertTrue(self.drill(rel).startswith(self.base + os.sep))


class TextSniffingTests(unittest.TestCase):
    def test_empty_files_are_text(self):
        self.assertTrue(serve._is_text_bytes(b""))

    def test_plain_text_is_text(self):
        self.assertTrue(serve._is_text_bytes("hello there\nline two".encode()))

    def test_utf8_text_is_text(self):
        self.assertTrue(serve._is_text_bytes("na\u00efve caf\u00e9".encode()))

    def test_cp1252_bytes_are_still_text(self):
        self.assertTrue(serve._is_text_bytes(b"caf\xe9 na\xefve"))

    def test_a_nul_byte_means_binary(self):
        self.assertFalse(self.sniff(b"text\x00\x01\x02"))

    def test_real_binary_data_is_not_text(self):
        self.assertFalse(self.sniff(bytes(range(256)) * 4))

    def test_a_missing_file_is_not_text(self):
        self.assertFalse(serve.looks_like_text("/no/such/file.txt"))

    def test_no_path_at_all_is_not_text(self):
        self.assertFalse(serve.looks_like_text(""))
        self.assertFalse(serve.looks_like_text(None))

    def test_a_directory_is_not_text(self):
        self.assertFalse(serve.looks_like_text("."))

    def test_an_unchanged_file_is_answered_from_the_cache(self):
        root = tempfile.mkdtemp(prefix="myftp-sniff-")
        try:
            path = os.path.join(root, "note.txt")
            with open(path, "wb") as f:
                f.write(b"plain text\n")
            self.assertTrue(serve.looks_like_text(path))
            # a second sniff of the untouched file is the same answer, and the
            # cache holds it
            self.assertTrue(serve.looks_like_text(path))
            self.assertIn(path, kinds.TEXT_CACHE)
            self.assertEqual(kinds.TEXT_CACHE[path][1], True)
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_a_moved_mtime_forces_the_file_to_be_sniffed_again(self):
        # two writes can land in the same filesystem tick, so the mtime is set
        # by hand rather than left to chance
        root = tempfile.mkdtemp(prefix="myftp-sniff-")
        try:
            path = os.path.join(root, "note.txt")
            with open(path, "wb") as f:
                f.write(b"plain text\n")
            self.assertTrue(serve.looks_like_text(path))
            with open(path, "wb") as f:
                f.write(b"\x00\x01\x02\x03\x04\x05\x06\x07\x08\x09\x0a")
            future = datetime(2035, 1, 1, 12, 0, 0)
            stamp = (future - datetime(1970, 1, 1)).total_seconds()
            os.utime(path, (stamp, stamp))
            self.assertFalse(serve.looks_like_text(path))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_a_size_change_forces_the_file_to_be_sniffed_again(self):
        root = tempfile.mkdtemp(prefix="myftp-sniff-")
        try:
            path = os.path.join(root, "note.txt")
            with open(path, "wb") as f:
                f.write(b"plain text\n")
            self.assertTrue(serve.looks_like_text(path))
            # a different length is a different stat key, so the binary bytes
            # are sniffed rather than answered from the cache
            with open(path, "wb") as f:
                f.write(b"\x00\x01\x02\x03\x04\x05\x06\x07\x08\x09\x0a"
                        b"\x00\x00\x00")
            self.assertFalse(serve.looks_like_text(path))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def sniff(self, chunk):
        root = tempfile.mkdtemp(prefix="myftp-sniff-")
        path = os.path.join(root, "sample.bin")
        with open(path, "wb") as f:
            f.write(chunk)
        try:
            return serve.looks_like_text(path)
        finally:
            shutil.rmtree(root, ignore_errors=True)


class HumanSizeTests(unittest.TestCase):
    def test_bytes_stay_bytes(self):
        self.assertEqual(serve.human_size(0), "0 B")
        self.assertEqual(serve.human_size(512), "512 B")
        self.assertEqual(serve.human_size(1023), "1023 B")

    def test_each_unit(self):
        self.assertEqual(serve.human_size(1024), "1.0 KB")
        self.assertEqual(serve.human_size(1536), "1.5 KB")
        self.assertEqual(serve.human_size(1024 * 1024), "1.0 MB")
        self.assertEqual(serve.human_size(1024 ** 3), "1.0 GB")
        self.assertEqual(serve.human_size(1024 ** 4), "1.0 TB")

    def test_a_fractional_byte_amount_rounds(self):
        self.assertEqual(serve.human_size(1234.567), "1.2 KB")

    def test_the_ceil_is_a_terabyte(self):
        self.assertEqual(serve.human_size(1024 ** 5), "1024.0 TB")


class MimeOfTests(unittest.TestCase):
    def test_the_extra_types_the_browser_does_not_know(self):
        for extension in serve.EXTRA_MIME:
            self.assertEqual(serve.mime_of("file%s" % extension),
                             serve.EXTRA_MIME[extension], extension)

    def test_the_extension_is_case_insensitive(self):
        one = serve.mime_of("clip.MKV")
        self.assertEqual(one, serve.mime_of("clip.mkv"))
        self.assertTrue(one)

    def test_a_known_standard_type(self):
        self.assertEqual(serve.mime_of("plain.txt"), "text/plain")
        self.assertEqual(serve.mime_of("photo.jpg"), "image/jpeg")

    def test_an_unknown_extension(self):
        self.assertEqual(serve.mime_of("archive.zzzz"), "")


class CrumbQueryTests(unittest.TestCase):
    """Breadcrumbs carry a listing's state, nothing else."""

    def test_the_sort_order_and_search_ride_along(self):
        self.assertEqual(serve.crumb_query("/a/?sort=size&order=desc&q=img"),
                         "sort=size&order=desc&q=img")

    def test_a_viewer_flag_is_left_behind(self):
        self.assertEqual(serve.crumb_query("/a/b.mp4?raw=1&zip=1&slideshow=1"
                                           "&sort=name"), "sort=name")

    def test_blank_values_are_dropped(self):
        self.assertEqual(serve.crumb_query("/a/?q=&sort=&order=asc"),
                         "order=asc")

    def test_nothing_to_carry(self):
        self.assertEqual(serve.crumb_query("/a/"), "")
        self.assertEqual(serve.crumb_query("/a/?zip=1"), "")
        self.assertEqual(serve.crumb_query(""), "")

    def test_a_value_is_encoded_for_the_url(self):
        carried = serve.crumb_query("/a/?q=hello world&sort=name")
        self.assertIn("q=hello+world", carried)
        self.assertNotIn("hello world", carried)

    def test_only_the_first_of_each_key_is_kept(self):
        carried = serve.crumb_query("/a/?q=one&q=two&sort=name&sort=size")
        self.assertIn("q=one", carried)
        self.assertNotIn("q=two", carried)


class StatKeyTests(unittest.TestCase):
    def test_a_missing_file_has_no_key(self):
        self.assertIsNone(serve._stat_key("/no/such/file"))

    def test_a_real_file(self):
        root = tempfile.mkdtemp(prefix="myftp-stat-")
        try:
            path = os.path.join(root, "a.txt")
            with open(path, "wb") as f:
                f.write(b"hello")
            key = serve._stat_key(path)
            self.assertEqual(len(key), 2)
            self.assertEqual(key[1], 5)
            # the key changes when the file changes, so caches go stale
            with open(path, "wb") as f:
                f.write(b"hello world")
            self.assertNotEqual(key, serve._stat_key(path))
        finally:
            shutil.rmtree(root, ignore_errors=True)


class NumberTests(unittest.TestCase):
    def test_number_reads_the_usable_values(self):
        self.assertEqual(serve._number("12"), 12.0)
        self.assertEqual(serve._number(" 12.5 "), 12.5)
        self.assertEqual(serve._number(7, int), 7)
        self.assertEqual(serve._int("44100"), 44100)

    def test_number_gives_up_on_nonsense(self):
        self.assertIsNone(serve._number(""))
        self.assertIsNone(serve._number("abc"))
        self.assertIsNone(serve._number(None))
        self.assertIsNone(serve._int("n/a"))
        self.assertIsNone(serve._int(12.5))

    def test_number_takes_a_cast(self):
        self.assertEqual(serve._number("3", float), 3.0)
        self.assertIsNone(serve._number("3.5", int))


class StreamRotationTests(unittest.TestCase):
    def test_no_rotation(self):
        self.assertIsNone(serve._stream_rotation({}))
        self.assertIsNone(serve._stream_rotation({"tags": {}}))
        self.assertEqual(serve._stream_rotation({"tags": {"rotate": "0"}}), 0)
        self.assertIsNone(serve._stream_rotation({"tags": {"rotate": "n/a"}}))

    def test_the_rotate_tag(self):
        self.assertEqual(serve._stream_rotation({"tags": {"rotate": "90"}}), 90)
        self.assertEqual(serve._stream_rotation({"tags": {"rotate": 270}}), 270)

    def test_the_rotation_is_wrapped(self):
        self.assertEqual(serve._stream_rotation({"tags": {"rotate": "-90"}}), 270)
        self.assertEqual(serve._stream_rotation({"tags": {"rotate": "360"}}), 0)
        self.assertEqual(serve._stream_rotation({"tags": {"rotate": "450"}}), 90)

    def test_a_side_data_rotation_when_the_tag_is_absent(self):
        stream = {"side_data_list": [{"rotation": -90}]}
        self.assertEqual(serve._stream_rotation(stream), 270)
        self.assertEqual(
            serve._stream_rotation({"tags": {"rotate": "x"},
                                    "side_data_list": [{"rotation": 90}]}), 90)

    def test_an_unusable_rotation(self):
        self.assertIsNone(serve._stream_rotation({"tags": {"rotate": "n/a"}}))
        self.assertIsNone(serve._stream_rotation(
            {"tags": {}, "side_data_list": [{"rotation": "?"}]}))


class FormatterTests(unittest.TestCase):
    def test_runtime(self):
        self.assertEqual(serve.fmt_runtime(0), "")
        self.assertEqual(serve.fmt_runtime(None), "")
        self.assertEqual(serve.fmt_runtime(-1), "")
        self.assertEqual(serve.fmt_runtime(75), "1:15")
        self.assertEqual(serve.fmt_runtime(5), "0:05")
        self.assertEqual(serve.fmt_runtime(60), "1:00")
        self.assertEqual(serve.fmt_runtime(3600), "1:00:00")
        self.assertEqual(serve.fmt_runtime(3725), "1:02:05")
        self.assertEqual(serve.fmt_runtime(59.9), "0:59")

    def test_bitrate(self):
        self.assertEqual(serve.fmt_bitrate(0), "0 bps")
        self.assertEqual(serve.fmt_bitrate(128), "128 bps")
        self.assertEqual(serve.fmt_bitrate(1000), "1 kbps")
        self.assertEqual(serve.fmt_bitrate(128000), "128 kbps")
        self.assertEqual(serve.fmt_bitrate(1000000), "1.0 Mbps")
        self.assertEqual(serve.fmt_bitrate(2500000), "2.5 Mbps")

    def test_frame_rate(self):
        self.assertEqual(serve.fmt_frame_rate(25), "25 fps")
        self.assertEqual(serve.fmt_frame_rate(23.976), "23.98 fps")
        self.assertEqual(serve.fmt_frame_rate(30), "30 fps")
        self.assertEqual(serve.fmt_frame_rate(29.97), "29.97 fps")

    def test_sample_rate(self):
        self.assertEqual(serve.fmt_sample_rate(44100), "44.1 kHz")
        self.assertEqual(serve.fmt_sample_rate(48000), "48 kHz")
        self.assertEqual(serve.fmt_sample_rate(1000), "1 kHz")

    def test_number(self):
        self.assertEqual(serve.fmt_number(2), "2")
        self.assertEqual(serve.fmt_number(2.0), "2")
        self.assertEqual(serve.fmt_number(2.5), "2.5")
        self.assertEqual(serve.fmt_number(2.04), "2")
        self.assertEqual(serve.fmt_number(2.06), "2.1")

    def test_exposure(self):
        self.assertEqual(serve.fmt_exposure(2), "2 s")
        self.assertEqual(serve.fmt_exposure(1), "1 s")
        self.assertEqual(serve.fmt_exposure(0.5), "1/2 s")
        self.assertEqual(serve.fmt_exposure(0.001), "1/1000 s")

    def test_codec_name(self):
        self.assertEqual(serve.codec_name(None), "")
        self.assertEqual(serve.codec_name(""), "")
        self.assertEqual(serve.codec_name("h264"), serve.CODEC_NAMES["h264"])
        self.assertEqual(serve.codec_name("H264"), serve.CODEC_NAMES["h264"])
        # an unknown codec comes back upper case
        self.assertEqual(serve.codec_name("xyz"), "XYZ")

    def test_container_name(self):
        self.assertEqual(serve.container_name({"format_name": "mov,mp4,m4a"}),
                         serve.CONTAINER_NAMES["mov"])
        self.assertEqual(serve.container_name(
            {"format_name": "  matroska,webm "}),
            serve.CONTAINER_NAMES["matroska"])
        self.assertEqual(serve.container_name({}), "")
        self.assertEqual(
            serve.container_name({"format_name": "oddcontainer"}),
            "oddcontainer")
        self.assertEqual(
            serve.container_name({"format_name": "odd",
                                  "format_long_name": "an odd thing"}),
            "an odd thing")


class ParseRangeTests(unittest.TestCase):
    def test_a_normal_range(self):
        self.assertEqual(serve.parse_range("bytes=0-3", 100), (0, 3))
        self.assertEqual(serve.parse_range("bytes=10-19", 100), (10, 19))

    def test_an_open_ended_range(self):
        self.assertEqual(serve.parse_range("bytes=50-", 100), (50, 99))

    def test_a_range_past_the_end_is_clamped(self):
        self.assertEqual(serve.parse_range("bytes=90-500", 100), (90, 99))

    def test_a_suffix_range(self):
        self.assertEqual(serve.parse_range("bytes=-10", 100), (90, 99))
        self.assertEqual(serve.parse_range("bytes=-1", 100), (99, 99))

    def test_a_suffix_longer_than_the_file(self):
        self.assertEqual(serve.parse_range("bytes=-500", 100), (0, 99))

    def test_the_first_range_wins(self):
        self.assertEqual(serve.parse_range("bytes=0-3, 10-19", 100), (0, 3))

    def test_whitespace_is_forgiven(self):
        self.assertEqual(serve.parse_range("  bytes=0-3  ", 100), (0, 3))

    def test_nonsense(self):
        self.assertIsNone(serve.parse_range("", 100))
        self.assertIsNone(serve.parse_range("0-3", 100))
        self.assertIsNone(serve.parse_range("bytes=", 100))
        self.assertIsNone(serve.parse_range("bytes=abc-def", 100))
        self.assertIsNone(serve.parse_range("bytes=-abc", 100))
        self.assertIsNone(serve.parse_range("bytes=-", 100))
        self.assertIsNone(serve.parse_range("bytes=0", 100))

    def test_a_start_past_the_end(self):
        self.assertIsNone(serve.parse_range("bytes=100-199", 100))
        self.assertIsNone(serve.parse_range("bytes=200-", 100))

    def test_a_zero_length_suffix(self):
        self.assertIsNone(serve.parse_range("bytes=-0", 100))


class ZipJobTests(unittest.TestCase):
    """The token a zip download carries, and the job it names."""

    def setUp(self):
        self.saved = dict(serve.ZIP_JOBS)

    def tearDown(self):
        serve.ZIP_JOBS.clear()
        serve.ZIP_JOBS.update(self.saved)

    def socket(self, token=None):
        """a handler far enough built to stream one archive."""
        seen = []

        class Sink:
            """the socket: every chunk it is handed is one the job counts"""

            def __init__(self):
                self.data = b""

            def write(self, blob):
                job = serve.ZIP_JOBS.get(token) if token else None
                if job and job.bytes:
                    seen.append(dict(job.as_json()))
                self.data += blob

            def flush(self):
                pass

        handler = serve.Handler.__new__(serve.Handler)
        handler.wfile = Sink()
        handler.close_connection = False
        return handler, seen

    def test_a_plain_token_survives(self):
        self.assertEqual(serve.zip_job_token("abc123"), "abc123")
        self.assertEqual(serve.zip_job_token("a-b_c"), "a-b_c")

    def test_a_long_token_is_trimmed(self):
        self.assertEqual(serve.zip_job_token("x" * 500),
                         "x" * serve.ZIP_TOKEN_MAX)

    def test_rubbish_is_not_a_token(self):
        # a token is only ever a dictionary key, so nothing else gets in
        for raw in ("", None, "../etc/passwd", "a b", "tok=1", "a%00b"):
            self.assertEqual(serve.zip_job_token(raw), "", repr(raw))

    def test_a_fresh_job_reports_nothing_written(self):
        self.assertEqual(serve._ZipJob().as_json(),
                         {"bytes": 0, "entries": 0})

    def test_the_writer_streams_chunks_and_feeds_the_job(self):
        job = serve._ZipJob()
        sink = self.socket()[0]
        writer = serve._ZipWriter(sink, job)
        writer.write(b"12345")
        writer.write(b"")            # a zipfile close writes nothing
        writer.write(b"678")
        self.assertEqual(job.bytes, 8)
        self.assertEqual(writer.tell(), 8)
        # each write is one chunk, as the socket has always been fed
        self.assertEqual(sink.wfile.data, b"5\r\n12345\r\n" + b"3\r\n678\r\n")
        # a download with no token to feed reports nothing at all
        plain = serve._ZipWriter(self.socket()[0])
        plain.write(b"12345")
        self.assertEqual(plain.tell(), 5)
        self.assertEqual(plain.job, None)

    def test_the_writer_is_not_seekable_so_zipfile_streams(self):
        writer = serve._ZipWriter(self.socket()[0])
        self.assertFalse(writer.seekable())
        self.assertEqual(writer.tell(), 0)

    def test_the_job_counts_up_while_the_archive_streams(self):
        root = tempfile.mkdtemp(prefix="myftp-zipjob-")
        try:
            for name in ("a.bin", "b.bin"):
                with open(os.path.join(root, name), "wb") as f:
                    f.write(b"x" * 32)
            handler, seen = self.socket("tok")
            serve.Handler.send_folder_zip(handler, root, "Zip", "tok")
            # every file added and every byte written is counted as it goes
            self.assertTrue(seen)
            self.assertEqual(seen[-1]["entries"], 2)
            self.assertGreater(seen[-1]["bytes"], 0)
            # and the token stops meaning anything when the archive ends
            self.assertIsNone(serve.ZIP_JOBS.get("tok"))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_a_download_with_no_token_registers_nothing(self):
        root = tempfile.mkdtemp(prefix="myftp-zipjob-")
        try:
            with open(os.path.join(root, "a.bin"), "wb") as f:
                f.write(b"x" * 32)
            handler, seen = self.socket()
            serve.Handler.send_folder_zip(handler, root, "Zip", "")
            # a link followed without the app still works, and leaves nothing
            # behind to be reaped later
            self.assertEqual(serve.ZIP_JOBS, {})
            self.assertEqual(seen, [])
        finally:
            shutil.rmtree(root, ignore_errors=True)


class SubtitleLookupTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-subs-")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_a_matching_subtitle_beside_the_video(self):
        folder = self.root
        for name in ("Movie.mkv", "Movie.srt"):
            self.write(folder, name)
        self.assertEqual(serve.find_subtitle(
            os.path.join(folder, "Movie.mkv")), "Movie.srt")

    def test_the_match_ignores_case(self):
        self.write(self.root, "movie.MKV")
        self.write(self.root, "MOVIE.SRT")
        self.assertEqual(serve.find_subtitle(
            os.path.join(self.root, "movie.MKV")), "MOVIE.SRT")

    def test_a_language_tagged_subtitle(self):
        self.write(self.root, "Movie.mkv")
        self.write(self.root, "Movie.en.srt")
        self.assertEqual(serve.find_subtitle(
            os.path.join(self.root, "Movie.mkv")), "Movie.en.srt")

    def test_a_differently_named_subtitle_is_ignored(self):
        self.write(self.root, "Movie.mkv")
        self.write(self.root, "Other.srt")
        self.assertIsNone(serve.find_subtitle(
            os.path.join(self.root, "Movie.mkv")))

    def test_a_hidden_subtitle_is_ignored(self):
        self.write(self.root, "Movie.mkv")
        self.write(self.root, ".Movie.srt")
        self.assertIsNone(serve.find_subtitle(
            os.path.join(self.root, "Movie.mkv")))

    def test_a_subs_folder_with_one_subtitle(self):
        subs = os.path.join(self.root, "subs")
        self.write(self.root, "Movie.mkv")
        self.write(subs, "Movie.en.srt")
        self.assertEqual(serve.find_subtitle(
            os.path.join(self.root, "Movie.mkv")), "subs/Movie.en.srt")

    def test_a_subs_folder_with_an_ambiguous_pair(self):
        subs = os.path.join(self.root, "subs")
        self.write(self.root, "Movie.mkv")
        self.write(subs, "A.srt")
        self.write(subs, "B.srt")
        self.assertIsNone(serve.find_subtitle(
            os.path.join(self.root, "Movie.mkv")))

    def test_a_subs_folder_with_a_matching_name(self):
        subs = os.path.join(self.root, "subs")
        self.write(self.root, "Movie.mkv")
        self.write(subs, "Movie.srt")
        self.write(subs, "Other.srt")
        self.assertEqual(serve.find_subtitle(
            os.path.join(self.root, "Movie.mkv")), "subs/Movie.srt")

    def test_a_sub_folder_name(self):
        sub = os.path.join(self.root, "sub")
        self.write(self.root, "Movie.mkv")
        self.write(sub, "Movie.srt")
        self.assertEqual(serve.find_subtitle(
            os.path.join(self.root, "Movie.mkv")), "sub/Movie.srt")

    def test_no_subtitle_anywhere(self):
        self.write(self.root, "Movie.mkv")
        self.assertIsNone(serve.find_subtitle(
            os.path.join(self.root, "Movie.mkv")))

    def test_only_subtitle_gives_one_name_or_nothing(self):
        subs = os.path.join(self.root, "subs")
        self.write(subs, "Only.srt")
        self.assertEqual(serve._only_subtitle(subs), "Only.srt")
        self.write(subs, "Second.srt")
        self.assertIsNone(serve._only_subtitle(subs))
        self.assertIsNone(serve._only_subtitle(os.path.join(self.root, "gone")))

    def test_match_in_folder_with_a_missing_folder(self):
        self.assertIsNone(serve._match_in_folder(
            os.path.join(self.root, "not-there"), "movie"))

    def write(self, folder, name, content=b""):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "wb") as f:
            f.write(content)


class ConversionCacheTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-conv-")
        self.saved = (transcode.CONVERT_DIR, transcode.CONVERT_LOCK)
        transcode.CONVERT_DIR = os.path.join(self.root, "convert")
        os.makedirs(transcode.CONVERT_DIR, exist_ok=True)

    def tearDown(self):
        (transcode.CONVERT_DIR, transcode.CONVERT_LOCK) = self.saved
        shutil.rmtree(self.root, ignore_errors=True)

    def make_source(self):
        path = os.path.join(self.root, "clip.mkv")
        with open(path, "wb") as f:
            f.write(b"\x00" * 64)
        return path

    def test_the_target_is_named_after_the_file_and_its_version(self):
        src = self.make_source()
        target = serve.conversion_target(src)
        self.assertTrue(target.startswith(transcode.CONVERT_DIR))
        self.assertTrue(target.endswith(".mp4"))
        # the same file gives the same target, so the copy is reused
        self.assertEqual(target, serve.conversion_target(src))

    def test_a_changed_file_gets_a_new_target(self):
        src = self.make_source()
        first = serve.conversion_target(src)
        with open(src, "wb") as f:
            f.write(b"\x00" * 96)
        self.assertNotEqual(first, serve.conversion_target(src))

    def test_no_target_for_a_missing_file(self):
        self.assertIsNone(serve.conversion_target(
            os.path.join(self.root, "gone.mkv")))

    def test_ready_means_a_non_empty_file(self):
        self.assertFalse(serve.conversion_ready(""))
        self.assertFalse(serve.conversion_ready(None))
        self.assertFalse(serve.conversion_ready(
            os.path.join(transcode.CONVERT_DIR, "gone.mp4")))
        empty = os.path.join(transcode.CONVERT_DIR, "empty.mp4")
        open(empty, "wb").close()
        self.assertFalse(serve.conversion_ready(empty))
        full = os.path.join(transcode.CONVERT_DIR, "full.mp4")
        with open(full, "wb") as f:
            f.write(b"x")
        self.assertTrue(serve.conversion_ready(full))

    def test_progress_is_full_when_ready(self):
        src = self.make_source()
        target = os.path.join(transcode.CONVERT_DIR, "a.mp4")
        with open(target, "wb") as f:
            f.write(b"x")
        self.assertEqual(serve.conversion_progress(src, target), 1.0)

    def test_progress_comes_from_the_partial_file(self):
        src = self.make_source()
        with open(src, "wb") as f:
            f.write(b"\x00" * 100)
        target = os.path.join(transcode.CONVERT_DIR, "a.mp4")
        with open(target + ".part", "wb") as f:
            f.write(b"\x00" * 50)
        self.assertAlmostEqual(serve.conversion_progress(src, target), 0.5)

    def test_progress_never_quite_reaches_the_end(self):
        src = self.make_source()
        with open(src, "wb") as f:
            f.write(b"\x00" * 10)
        target = os.path.join(transcode.CONVERT_DIR, "a.mp4")
        with open(target + ".part", "wb") as f:
            f.write(b"\x00" * 10)
        self.assertEqual(serve.conversion_progress(src, target), 0.99)

    def test_progress_of_a_missing_source(self):
        self.assertEqual(
            serve.conversion_progress(os.path.join(self.root, "gone.mkv"),
                                      os.path.join(transcode.CONVERT_DIR, "a.mp4")),
            0.0)


class ViewConfigTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-viewcfg-")
        self.saved = state.VIEW_CONFIG
        state.VIEW_CONFIG = os.path.join(self.root, "view-config.json")

    def tearDown(self):
        state.VIEW_CONFIG = self.saved
        shutil.rmtree(self.root, ignore_errors=True)

    def write_config(self, text):
        with open(state.VIEW_CONFIG, "w", encoding="utf-8") as f:
            f.write(text)

    def test_the_defaults(self):
        self.assertEqual(serve.load_view_config(),
                         {"sort": "name", "order": "asc", "group": "auto"})

    def test_stored_values_are_used(self):
        self.write_config('{"sort": "size", "order": "desc"}')
        self.assertEqual(serve.load_view_config(),
                         {"sort": "size", "order": "desc", "group": "auto"})

    def test_an_unknown_column_is_refused(self):
        self.write_config('{"sort": "nonsense", "order": "asc"}')
        self.assertEqual(serve.load_view_config()["sort"], "name")

    def test_an_unknown_order_is_refused(self):
        self.write_config('{"sort": "name", "order": "sideways"}')
        self.assertEqual(serve.load_view_config()["order"], "asc")

    def test_broken_json_falls_back(self):
        self.write_config("{ not json")
        self.assertEqual(serve.load_view_config(),
                         {"sort": "name", "order": "asc", "group": "auto"})

    def test_a_missing_file_falls_back(self):
        os.remove(state.VIEW_CONFIG) if os.path.exists(state.VIEW_CONFIG) else None
        self.assertEqual(serve.load_view_config(),
                         {"sort": "name", "order": "asc", "group": "auto"})

    def test_save_round_trips(self):
        self.assertTrue(serve.save_view_config({"sort": "mtime",
                                                "order": "desc"}))
        self.assertEqual(serve.load_view_config(),
                         {"sort": "mtime", "order": "desc", "group": "auto"})

    def test_a_save_to_an_unreachable_place_fails_softly(self):
        state.VIEW_CONFIG = os.path.join(self.root, "a-directory")
        os.makedirs(state.VIEW_CONFIG)
        self.assertFalse(serve.save_view_config({"sort": "name"}))


class TiffValueTests(unittest.TestCase):
    def reader_factory(self, chunks):
        def reader(offset, size):
            for start, data in chunks.items():
                if start <= offset < start + len(data):
                    return data[offset - start:offset - start + size]
            return b"\x00" * size
        return reader

    def test_a_short_ascii_string_stays_inline(self):
        value = serve.tiff_value(self.reader_factory({}), "<", b"AB\x00\x00",
                                 2, 2)
        self.assertEqual(value, "AB")

    def test_ascii_is_stripped(self):
        value = serve.tiff_value(self.reader_factory({}), "<",
                                 b" hi\x00\x00", 2, 3)
        self.assertEqual(value, "hi")

    def test_a_rational_becomes_a_float(self):
        # eight bytes per count never fits inline, so the bytes hold an offset
        packed = struct.pack("<II", 1, 2) + struct.pack("<II", 3, 4)
        reader = self.reader_factory({8: packed})
        raw = struct.pack("<I", 8)
        value = serve.tiff_value(reader, "<", raw, 5, 2)
        self.assertEqual(value, (0.5, 0.75))

    def test_a_rational_with_a_zero_denominator(self):
        packed = struct.pack("<II", 5, 0)
        reader = self.reader_factory({8: packed})
        value = serve.tiff_value(reader, "<", struct.pack("<I", 8), 5, 1)
        self.assertEqual(value, (None,))

    def test_a_number_tag_unpacks_inline(self):
        # up to four bytes stay inline: two 16-bit values fit
        value = serve.tiff_value(self.reader_factory({}), "<",
                                 struct.pack("<HH", 3, 7), 3, 2)
        self.assertEqual(value, (3, 7))

    def test_a_number_tag_too_big_for_inline_holds_an_offset(self):
        # six bytes of numbers cannot be inline, so the raw bytes are an offset
        raw = struct.pack("<HHH", 3, 7, 9)
        reader = self.reader_factory({int.from_bytes(raw[:4], "little"):
                                      struct.pack("<HHH", 1, 2, 3)})
        value = serve.tiff_value(reader, "<", raw, 3, 3)
        self.assertEqual(value, (1, 2, 3))

    def test_big_endian_numbers(self):
        value = serve.tiff_value(self.reader_factory({}), ">",
                                 struct.pack(">HH", 3, 7), 3, 2)
        self.assertEqual(value, (3, 7))

    def test_a_count_that_is_out_of_bounds(self):
        inline = struct.pack("<I", 1)
        self.assertIsNone(serve.tiff_value(self.reader_factory({}), "<",
                                           inline, 4, 0))
        self.assertIsNone(serve.tiff_value(self.reader_factory({}), "<",
                                           inline, 4, 99999))

    def test_an_unknown_type_keeps_its_raw_bytes(self):
        # an unknown type is one byte wide, so the bytes fit inline
        value = serve.tiff_value(self.reader_factory({}), "<",
                                 struct.pack("<I", 7), 99, 1)
        self.assertEqual(value, b"\x07")

    def test_a_value_that_lives_at_an_offset(self):
        # the four bytes hold an offset, and the real value is read from it
        raw = struct.pack("<I", 8) + b"junkbehind"
        reader = self.reader_factory({8: struct.pack("<HHH", 1, 2, 3)})
        value = serve.tiff_value(reader, "<", raw, 3, 3)
        self.assertEqual(value, (1, 2, 3))

    def test_an_offset_past_the_data(self):
        # a reader with nothing at that offset has too few bytes to work with
        short = lambda offset, size: b""
        value = serve.tiff_value(short, "<", struct.pack("<I", 4096), 3, 3)
        self.assertIsNone(value)

    def test_broken_packed_data(self):
        # a count that does not match the bytes available
        value = serve.tiff_value(self.reader_factory({}), "<",
                                 struct.pack("<HHH", 1, 2, 3), 3, 0)
        self.assertIsNone(value)


class TiffAccessorTests(unittest.TestCase):
    """ifds is a list of IFD dicts, one dict per IFD, values already unpacked."""

    def test_scalar_of_a_tuple(self):
        self.assertEqual(serve.tiff_scalar({256: (1024, 768)}, 256), 1024)
        self.assertEqual(serve.tiff_scalar({256: ()}, 256), None)
        self.assertEqual(serve.tiff_scalar({}, 256), None)
        self.assertEqual(serve.tiff_scalar({256: "inline"}, 256), "inline")

    def test_number_reads_only_numeric_values(self):
        ifds = [{256: (1024, 768)}]
        self.assertEqual(serve.tiff_number(ifds, 256), 1024)
        self.assertIsNone(serve.tiff_number(ifds, 999))
        self.assertIsNone(serve.tiff_number([{256: ("wide",)}], 256))
        self.assertIsNone(serve.tiff_number([{256: ()}], 256))

    def test_text_reads_only_strings(self):
        # an ASCII tag unpacks to a bare string, not a tuple
        ifds = [{271: "Canon"}]
        self.assertEqual(serve.tiff_text(ifds, 271), "Canon")
        self.assertIsNone(serve.tiff_text(ifds, 272))
        self.assertIsNone(serve.tiff_text([{271: 7}], 271))
        self.assertIsNone(serve.tiff_text([{271: ("Canon",)}], 271))
        self.assertIsNone(serve.tiff_text([{271: (7,)}], 271))
        self.assertIsNone(serve.tiff_text([{271: ""}], 271))

    def test_tag_searches_every_ifd(self):
        self.assertEqual(serve.tiff_tag([{}, {256: (64,)}], 256), (64,))
        self.assertIsNone(serve.tiff_tag([{}, {}], 256))
        # an empty tuple means the tag was there but unreadable: keep looking
        self.assertEqual(serve.tiff_tag([{256: ()}, {256: (7,)}], 256),
                         (7,))

    def test_size_swaps_for_a_quarter_turn(self):
        for orientation in (5, 6, 7, 8):
            ifds = [{serve.TIFF_ORIENTATION: (orientation,)}]
            self.assertEqual(serve.exif_size_oriented(ifds, (100, 200)),
                             (200, 100), orientation)

    def test_size_stays_for_an_upright_photo(self):
        for orientation in (1, 2, 3, 4):
            ifds = [{serve.TIFF_ORIENTATION: (orientation,)}]
            self.assertEqual(serve.exif_size_oriented(ifds, (100, 200)),
                             (100, 200), orientation)

    def test_a_missing_orientation_is_upright(self):
        self.assertEqual(serve.exif_size_oriented([{}], (100, 200)),
                         (100, 200))
        self.assertEqual(
            serve.exif_size_oriented([{274: ("x",)}], (100, 200)),
            (100, 200))

    def test_nothing_to_swap(self):
        self.assertEqual(
            serve.exif_size_oriented([{serve.TIFF_ORIENTATION: (6,)}], (0, 0)),
            (0, 0))


class SharedThemeTests(unittest.TestCase):
    """The CSS every full page carries, including the scrollbar theme.

    The app has one dark theme, so a browser must not draw its own light grey
    scrollbars over it: load_template() assembles the shared bundle that gives
    them the page's colours, in all three engines' spellings.
    """

    PAGES = ("folder.html", "file.html", "about.html", "logs.html")

    def rendered(self, name):
        return serve.load_template(name)

    def test_every_page_carries_the_scrollbar_theme(self):
        for name in self.PAGES:
            html = self.rendered(name)
            self.assertIn("scrollbar-color", html, name)
            self.assertIn("color-scheme:dark", html, name)
            self.assertIn("::-webkit-scrollbar-track", html, name)

    def test_all_three_engines_are_covered(self):
        html = self.rendered("folder.html")
        # colour-scheme lets the browser draw it, scrollbar-color is the
        # standard property, the -webkit pseudo-elements are the older engines
        for rule in ("html{color-scheme:dark}",
                     "scrollbar-color:#3a4152 #12151b",
                     "::-webkit-scrollbar{width:10px;height:10px}",
                     "::-webkit-scrollbar-thumb:hover",
                     "::-webkit-scrollbar-corner"):
            self.assertIn(rule, html, rule)

    def test_the_track_matches_the_darkest_surface(self):
        # the scrollbar track is not a new colour: it is the shade the tiles,
        # the page and the group counters already use
        html = self.rendered("folder.html")
        track = html.split("::-webkit-scrollbar-track{background:")[1]
        self.assertEqual(track.split("}")[0], "#12151b")

    def test_the_thumb_reads_as_a_control_and_not_as_text(self):
        html = self.rendered("folder.html")
        thumb = html.split("::-webkit-scrollbar-thumb{background:")[1]
        thumb = thumb.split(";")[0]
        track = html.split("::-webkit-scrollbar-track{background:")[1]
        track = track.split("}")[0]
        # each channel is lighter than the track it sits on - so the thumb
        # reads as a control to grab - and darker than the muted text colour,
        # so it never glares the way a light theme's scrollbar does
        for channel in (1, 3, 5):
            self.assertGreater(int(thumb[channel:channel + 2], 16),
                               int(track[channel:channel + 2], 16),
                               "channel " + thumb[channel:channel + 2])
            self.assertLess(int(thumb[channel:channel + 2], 16), 0x8b,
                            "channel " + thumb[channel:channel + 2])

    def test_a_partial_page_keeps_its_own_template(self):
        # the viewer fragments are inserted into a full page, so they inherit
        # the theme from it and carry none of their own
        for name in ("image.html", "music.html", "video.html", "pdf.html",
                     "text.html"):
            html = serve._read_template(name)
            self.assertNotIn("<style>", html, name)
            self.assertNotIn("scrollbar-color", html, name)

    def test_a_fragment_inherits_the_theme_of_the_page_it_sits_in(self):
        # the image viewer sits inside a folder or a file page, so the scrollbar
        # theme it needs is the page's
        page = serve.PAGE_TEMPLATE.replace("%%MEDIA%%",
                                          serve.IMAGE_TEMPLATE)
        self.assertIn("scrollbar-color", page)
        viewer = serve.VIEWER_TEMPLATE.replace("%%MEDIA%%",
                                               serve.IMAGE_TEMPLATE)
        self.assertIn("scrollbar-color", viewer)

    def test_the_theme_marches_with_the_assembly_it_joined(self):
        # the theme is added *to* the shared bundle, not instead of it: every
        # component partial is still in there, in one style element
        html = self.rendered("folder.html")
        self.assertEqual(html.count("<style>"), 1)
        for selector in ("sel-bar", "copy-toast", "mp-overlay",
                         "tile.thumb"):
            self.assertIn(selector, html, selector)

    def test_the_theme_comes_first_in_the_bundle(self):
        # a component partial may override a theme detail, so the theme leads
        self.assertIn("::-webkit-scrollbar-thumb:hover{background:#4a5468}",
                      self.rendered("folder.html"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

