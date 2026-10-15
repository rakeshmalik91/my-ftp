"""Unit tests for the pure helpers in scripts/serve.py.

Everything here parses hand-built files, so the suite does not need ffmpeg,
Pillow or a camera to run - the few tests that do use ffmpeg skip themselves
when it is missing.
"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "scripts"))
import serve                                    # noqa: E402
import fixtures                                 # noqa: E402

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
        third = serve.image_meta(path)
        rows = {label: value for label, value in third["rows"]}
        self.assertEqual(rows["Dimensions"], "800 × 600")

    def tearDown(self):
        import shutil as _shutil
        _shutil.rmtree(self.root, ignore_errors=True)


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
            for i in range(24):
                p = os.path.join(root, "t%02d.jpg" % i)
                with open(p, "wb") as f:
                    f.write(fixtures.tiny_jpeg(640, 480))
                paths.append(p)

            permits = max(1, (os.cpu_count() or 2) - 1)
            seen = {"now": 0, "max": 0}
            guard = threading.Lock()
            real = serve._pil_reduce

            def wrapper(source, width, target):
                with guard:
                    seen["now"] += 1
                    seen["max"] = max(seen["max"], seen["now"])
                try:
                    # hold the permit so the requests truly overlap
                    time.sleep(0.02)
                    return real(source, width, target)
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

            serve._pil_reduce = wrapper
            try:
                threads = [threading.Thread(target=work, args=(i,))
                           for i in range(len(paths))]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=30)
            finally:
                serve._pil_reduce = real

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
        if not (serve.EXIFTOOL and os.path.exists(serve.EXIFTOOL)):
            self.skipTest("ExifTool is not installed")
        data = serve.exiftool_preview(self.arw)
        self.assertIsNotNone(data)
        self.assertTrue(data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"))

    def test_exiftool_is_none_when_unavailable(self):
        saved = serve.EXIFTOOL
        serve.EXIFTOOL = ""
        try:
            self.assertIsNone(serve.exiftool_preview(self.arw))
        finally:
            serve.EXIFTOOL = saved

    def test_raw_size_is_the_sensor_size(self):
        serve.IMAGE_SIZE_CACHE.clear()
        self.assertEqual(serve.image_size(self.arw), (9504, 6336))

    def test_raw_meta_reports_sensor_size_and_iso(self):
        serve.IMAGE_CACHE.clear()
        rows = serve.image_meta(self.arw)["rows"]
        by = {label: value for label, value in rows}
        self.assertIn("9504", by["Dimensions"])
        self.assertEqual(by["ISO"], "800")

    def test_exiftool_meta_reads_exif(self):
        if not (serve.EXIFTOOL and os.path.exists(serve.EXIFTOOL)):
            self.skipTest("ExifTool is not installed")
        serve.EXIFTAG_CACHE.clear()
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


if __name__ == "__main__":
    unittest.main(verbosity=2)

