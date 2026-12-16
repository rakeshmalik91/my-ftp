"""Unit tests for scripts/myftp/images.py: previews, thumbnails and sizes.

Nothing here decodes a real photo: the decoders (Pillow, ffmpeg) are stubbed
where the point is what is cached, what is copied and what is handed over, and
real Pillow images are used only where a format has to be genuinely re-encoded.
"""
import os
import shutil
import struct
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "scripts"))
import serve                                    # noqa: E402
import fixtures                                 # noqa: E402
from myftp import exif, images, media            # noqa: E402

HAVE_PIL = images.pil_image() is not None


class CacheDirCase(unittest.TestCase):
    """Every test works in its own image cache, never in %TEMP%'s real one."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-imgs-")
        self.cache = os.path.join(self.root, "cache")
        os.makedirs(self.cache)
        self.saved = (images.IMAGE_CACHE_DIR, images.IMAGE_CACHE_LIMIT,
                      shutil.which, images.pil_open, images._pil_reduce,
                      images._ffmpeg_reduce, images.exiftool_preview,
                      images.preview_jpeg, images.exiftool_meta,
                      images.exiftool_tags)
        images.IMAGE_CACHE_DIR = self.cache
        images.IMAGE_CACHE_LIMIT = 4 * 1024 * 1024 * 1024
        images.IMAGE_LOCKS.clear()
        images.IMAGE_CACHE.clear()
        images.IMAGE_SIZE_CACHE.clear()
        images.TAKEN_CACHE.clear()
        exif.PREVIEW_CACHE.clear()
        exif.EXIFTAG_CACHE.clear()

    def tearDown(self):
        (images.IMAGE_CACHE_DIR, images.IMAGE_CACHE_LIMIT, shutil.which,
         images.pil_open, images._pil_reduce, images._ffmpeg_reduce,
         images.exiftool_preview, images.preview_jpeg, images.exiftool_meta,
         images.exiftool_tags) = self.saved
        images.IMAGE_LOCKS.clear()
        images.IMAGE_CACHE.clear()
        images.IMAGE_SIZE_CACHE.clear()
        images.TAKEN_CACHE.clear()
        exif.PREVIEW_CACHE.clear()
        exif.EXIFTAG_CACHE.clear()
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, name, blob):
        path = os.path.join(self.root, name)
        with open(path, "wb") as f:
            f.write(blob)
        return path

    def cache_file(self, name, blob=None):
        path = os.path.join(images.IMAGE_CACHE_DIR, name)
        if blob is not None:
            with open(path, "wb") as f:
                f.write(blob)
        return path


class CacheHelperTests(CacheDirCase):
    def test_one_lock_per_cache_file(self):
        one = images._image_lock("/x/a.jpg")
        two = images._image_lock("/x/a.jpg")
        self.assertIs(one, two)
        self.assertIsNot(one, images._image_lock("/x/b.jpg"))
        with one:                                # and it really is a lock
            self.assertFalse(one.acquire(blocking=False))

    def test_the_lock_table_is_not_grown_without_end(self):
        # a long browsing session must not accumulate a lock per file
        for i in range(200):
            images._image_lock("/x/%d.jpg" % i)
        images._image_lock("/x/one-more.jpg")
        self.assertLess(len(images.IMAGE_LOCKS), 200)

    def test_the_cache_key_names_the_file_and_its_version(self):
        first = images._image_cache_key("/p/a.jpg", (1000, 200), 320)
        self.assertEqual(first, images._image_cache_key(
            "/p/a.jpg", (1000, 200), 320))
        self.assertNotEqual(first, images._image_cache_key(
            "/p/a.jpg", (1001, 200), 320))
        self.assertNotEqual(first, images._image_cache_key(
            "/p/a.jpg", (1000, 200), 160))
        self.assertNotEqual(first, images._image_cache_key(
            "/p/b.jpg", (1000, 200), 320))

    def test_the_key_is_safe_as_a_file_name(self):
        key = images._image_cache_key("/p/a?b#c d.jpg", (1, 2), 3)
        self.assertNotIn("?", key)
        self.assertNotIn("/", key)
        self.assertEqual(len(key), 20)

    def test_pruning_removes_the_oldest_first(self):
        images.IMAGE_CACHE_LIMIT = 300
        for i in range(4):
            path = self.cache_file("%d.jpg" % i, b"\x00" * 100)
            stamp = (1000 + i, 1000 + i)
            os.utime(path, stamp)
        images.prune_image_cache()
        self.assertEqual(sorted(os.listdir(images.IMAGE_CACHE_DIR)),
                         ["1.jpg", "2.jpg", "3.jpg"])

    def test_a_cache_under_the_limit_is_left_alone(self):
        self.cache_file("a.jpg", b"\x00" * 100)
        images.prune_image_cache()
        self.assertEqual(os.listdir(images.IMAGE_CACHE_DIR), ["a.jpg"])

    def test_a_cache_that_is_not_there_is_not_an_error(self):
        images.IMAGE_CACHE_DIR = os.path.join(self.root, "gone")
        images.prune_image_cache()


class WriteTests(CacheDirCase):
    def test_the_write_lands_whole_or_not_at_all(self):
        target = self.cache_file("a.jpg")
        self.assertTrue(images._write_atomic(target, b"jpeg"))
        with open(target, "rb") as f:
            self.assertEqual(f.read(), b"jpeg")
        self.assertFalse(os.path.exists(target + ".part"))

    def test_a_write_to_an_impossible_place_fails_softly(self):
        a_file = os.path.join(self.root, "a-file")
        with open(a_file, "wb") as f:
            f.write(b"x")
        self.assertFalse(images._write_atomic(
            os.path.join(a_file, "b.jpg"), b"jpeg"))

    def test_a_copy_reuses_a_target_that_is_already_there(self):
        source = self.write("src.jpg", b"jpeg")
        target = self.cache_file("a.jpg")
        self.assertTrue(images._copy_file(source, target))
        self.assertTrue(images._copy_file(source, target))
        with open(target, "rb") as f:
            self.assertEqual(f.read(), b"jpeg")
        self.assertFalse(os.path.exists(target + ".part"))

    def test_a_copy_of_something_that_is_not_there(self):
        target = self.cache_file("a.jpg")
        self.assertFalse(images._copy_file(
            os.path.join(self.root, "gone.jpg"), target))
        self.assertFalse(os.path.exists(target))


class MetaTests(CacheDirCase):
    def test_a_png_keeps_its_size(self):
        path = self.write("pic.png", fixtures.png(800, 600))
        rows = {label: value for label, value in
                images.image_meta(path)["rows"]}
        self.assertEqual(rows["Dimensions"], "800 × 600")
        self.assertEqual(rows["Resolution"], "0.5 MP")

    def test_a_small_picture_reports_no_resolution(self):
        path = self.write("tiny.png", fixtures.png(200, 100))
        rows = {label: value for label, value in
                images.image_meta(path)["rows"]}
        self.assertEqual(rows["Dimensions"], "200 × 100")
        self.assertNotIn("Resolution", rows)      # under the megapixel bar

    def test_a_big_picture_reports_its_resolution(self):
        path = self.write("big.png", fixtures.png(4000, 3000))
        rows = {label: value for label, value in
                images.image_meta(path)["rows"]}
        self.assertEqual(rows["Dimensions"], "4000 × 3000")
        self.assertEqual(rows["Resolution"], "12.0 MP")

    def test_a_raw_file_reads_through_exiftool(self):
        path = self.write("cam.ARW", fixtures.raw_with_preview())
        images.exiftool_meta = lambda p: [["Dimensions", "9504 × 6336"],
                                          ["Taken", "2026-02-26 15:06:21"]]
        rows = {label: value for label, value in
                images.image_meta(path)["rows"]}
        self.assertEqual(rows["Dimensions"], "9504 × 6336")
        self.assertEqual(rows["Taken"], "2026-02-26 15:06:21")

    def test_a_raw_file_exiftool_cannot_read_falls_back(self):
        path = self.write("cam.ARW", fixtures.raw_with_preview())
        images.exiftool_meta = lambda p: None
        rows = {label: value for label, value in
                images.image_meta(path)["rows"]}
        self.assertEqual(rows["Dimensions"], "9504 × 6336")

    def test_a_file_nothing_can_read(self):
        self.assertIsNone(images.image_meta(
            self.write("junk.png", b"\x00" * 32)))

    def test_a_missing_file_has_no_meta(self):
        self.assertIsNone(images.image_meta(
            os.path.join(self.root, "gone.jpg")))

    def test_a_directory_is_not_an_image(self):
        self.assertIsNone(images.image_meta(self.root))

    def test_an_unchanged_file_is_answered_from_the_cache(self):
        path = self.write("pic.png", fixtures.png(800, 600))
        first = images.image_meta(path)
        # a second read must not re-open the file
        saved = images._image_meta
        calls = []

        def counted(p):
            calls.append(p)
            return saved(p)

        images._image_meta = counted
        try:
            self.assertEqual(images.image_meta(path), first)
        finally:
            images._image_meta = saved
        self.assertEqual(calls, [])

    def test_a_rewritten_file_is_read_again(self):
        path = self.write("pic.png", fixtures.png(800, 600))
        first = images.image_meta(path)
        os.utime(path, (2000000000.0, 2000000000.0))
        second = images.image_meta(path)
        self.assertEqual(first, second)           # same bytes, same answer


class TakenTests(CacheDirCase):
    def test_the_stamp_shapes(self):
        from datetime import datetime
        cases = {
            "2024:05:17 14:32:08": datetime(2024, 5, 17, 14, 32, 8),
            "2024:05:17 14:32": datetime(2024, 5, 17, 14, 32),
            "2024:05:17": datetime(2024, 5, 17),
            "2024:05:17 14:32:08.250": datetime(2024, 5, 17, 14, 32, 8),
            "2024:05:17 14:32:08+05:30": datetime(2024, 5, 17, 14, 32, 8),
            "  2024:05:17  ": datetime(2024, 5, 17),
        }
        for stamp, expected in cases.items():
            self.assertEqual(images.taken_epoch(stamp), expected.timestamp(),
                             stamp)

    def test_the_shapes_that_are_not_dates(self):
        for stamp in ("", None, "   ", "not a date", "0000:00:00 00:00:00",
                      "2024:13:45 99:99:99", "99999:05:17", "0000:00:00"):
            self.assertIsNone(images.taken_epoch(stamp), repr(stamp))

    def test_a_png_with_no_exif_chunk(self):
        self.assertIsNone(images._png_exif(fixtures.png(800, 600)))

    def test_a_png_whose_chunks_run_out(self):
        head = (fixtures.png(800, 600)[:8]
                + struct.pack(">I", 0) + b"IEND")
        self.assertIsNone(images._png_exif(head))

    def test_a_png_with_an_exif_chunk(self):
        blob = fixtures.png_with_exif(taken="2024:05:17 14:32:08")
        parsed = images._png_exif(blob)
        self.assertIsNotNone(parsed)
        self.assertEqual(exif.tiff_text(parsed[0], 36867),
                         "2024:05:17 14:32:08")

    def test_a_png_whose_exif_chunk_is_not_the_first(self):
        # a phone writes several chunks before its EXIF
        tiff = fixtures.build_tiff(
            ifd0=[], exif=[(36867, 2, "2025:01:02 03:04:05")])
        text = (struct.pack(">I", 3) + b"tEXt" + b"a\x00b"
                + struct.pack(">I", 0))
        head = (fixtures.png_with_exif()[:8] + text
                + struct.pack(">I", len(tiff)) + b"eXIf" + tiff
                + struct.pack(">I", 0))
        parsed = images._png_exif(head)
        self.assertIsNotNone(parsed)
        self.assertEqual(exif.tiff_text(parsed[0], 36867),
                         "2025:01:02 03:04:05")

    def test_a_png_with_a_chunk_too_big_for_the_head(self):
        head = fixtures.png(800, 600) + struct.pack(">I", 999999) + b"eXIf"
        self.assertIsNone(images._png_exif(head))

    def test_only_an_image_has_a_date_taken(self):
        path = self.write("note.txt", b"hello")
        self.assertIsNone(images.image_taken(path))


class ScaledImageTests(CacheDirCase):
    """The scaled copy: cache hits, the raw preview, and the give-up paths.

    The native size is passed in rather than read, so these exercise the cache
    and the reduce/copy/give-up chain without needing anything decodable.
    """

    NATIVE = (2000, 1500)

    def setUp(self):
        super().setUp()
        images.pil_open = lambda path: None
        images._pil_reduce = lambda source, width, target, o: False
        images._ffmpeg_reduce = lambda source, width, target, o: False
        self.png = self.write("pic.png", fixtures.png(2000, 1500))
        self.arw = self.write("cam.ARW", fixtures.raw_with_preview())

    def scale(self, path, amount=0.05):
        return images.scaled_image(path, amount, native_size=self.NATIVE)

    def target_for(self, path, width):
        key = images._image_cache_key(path, images._stat_key(path), width)
        return os.path.join(images.IMAGE_CACHE_DIR, key + ".jpg")

    def test_a_native_image_at_view_scale_is_itself(self):
        self.assertEqual(images.scaled_image(self.png, 1.0), self.png)
        self.assertEqual(images.scaled_image(self.png,
                                             images.IMAGE_SCALE_VIEW),
                         self.png)

    def test_a_cached_copy_is_handed_straight_back(self):
        target = self.target_for(self.png, 100)
        with open(target, "wb") as f:
            f.write(b"jpeg")
        self.assertEqual(self.scale(self.png), target)

    def test_pillow_reduces_and_the_copy_is_kept(self):
        built = []

        def reduce_with_pillow(source, width, target, orientation=None):
            built.append((source, width, target, orientation))
            with open(target + ".part", "wb") as f:
                f.write(b"jpeg")
            return True

        images._pil_reduce = reduce_with_pillow
        images._ffmpeg_reduce = lambda s, w, t, o: (_ for _ in ()).throw(
            AssertionError("Pillow worked, ffmpeg must not be asked"))
        target = self.target_for(self.png, 100)
        self.assertEqual(self.scale(self.png), target)
        self.assertEqual(built[0][0], self.png)
        self.assertEqual(built[0][1], 100)          # 5% of 2000
        with open(target, "rb") as f:
            self.assertEqual(f.read(), b"jpeg")

    def test_pillow_giving_up_falls_back_to_ffmpeg(self):
        images._pil_reduce = lambda s, w, t, o: False

        def reduce_with_ffmpeg(source, width, target, orientation=None):
            with open(target + ".part", "wb") as f:
                f.write(b"jpeg")
            return True

        images._ffmpeg_reduce = reduce_with_ffmpeg
        target = self.target_for(self.png, 100)
        self.assertEqual(self.scale(self.png), target)

    def test_a_picture_already_that_small_is_sent_whole(self):
        # nothing to shrink: the browser can paint this one as it is
        images._pil_reduce = lambda s, w, t, o: None
        self.assertEqual(self.scale(self.png), self.png)
        # a raw file's preview is copied instead, since a browser cannot
        # paint the raw file itself
        source = os.path.join(
            images.IMAGE_CACHE_DIR,
            images._image_cache_key(self.arw, images._stat_key(self.arw),
                                    0) + ".jpg")
        with open(source, "wb") as f:
            f.write(b"preview jpeg")
        result = self.scale(self.arw)
        self.assertTrue(result.endswith(".jpg"))
        with open(result, "rb") as f:
            self.assertEqual(f.read(), b"preview jpeg")

    def test_nothing_could_decode_it(self):
        # a format the browser cannot paint and no decoder could shrink: the
        # server has nothing to offer
        tiff = self.write("pic.tif", fixtures.png(800, 600))
        self.assertIsNone(images.scaled_image(tiff, 0.05,
                                              native_size=self.NATIVE))

    def test_a_native_image_nothing_could_decode_is_sent_whole(self):
        # the browser can still paint a png, even if the server could not
        # shrink it
        self.assertEqual(self.scale(self.png), self.png)

    def test_a_raw_file_hands_over_its_own_preview(self):
        def reduce(source, width, target, orientation=None):
            with open(target + ".part", "wb") as f:
                f.write(b"preview jpeg")
            return True

        images._pil_reduce = reduce
        target = self.target_for(self.arw, 100)
        self.assertEqual(self.scale(self.arw), target)
        with open(target, "rb") as f:
            self.assertEqual(f.read(), b"preview jpeg")

    def test_a_raw_file_whose_preview_cannot_be_read(self):
        images.exiftool_preview = lambda p: None
        images.preview_jpeg = lambda p: None
        self.assertIsNone(images.scaled_image(self.arw, 0.05,
                                              native_size=self.NATIVE))

    def test_a_raw_file_nothing_could_shrink_is_its_preview(self):
        # not even a copy fits: the preview JPEG itself is the answer
        source = os.path.join(
            images.IMAGE_CACHE_DIR,
            images._image_cache_key(self.arw, images._stat_key(self.arw),
                                    0) + ".jpg")
        with open(source, "wb") as f:
            f.write(b"preview jpeg")
        images._pil_reduce = lambda s, w, t, o: False
        images._ffmpeg_reduce = lambda s, w, t, o: False
        # the cache folder is made read-only, so no copy can be written and
        # the file the preview was read into is handed over instead
        os.chmod(images.IMAGE_CACHE_DIR, 0o500)
        try:
            result = images.scaled_image(self.arw, 0.05,
                                         native_size=self.NATIVE)
        finally:
            os.chmod(images.IMAGE_CACHE_DIR, 0o700)
        self.assertIn(result, (source, self.target_for(self.arw, 100)))

    def test_a_missing_file(self):
        self.assertIsNone(images.scaled_image(
            os.path.join(self.root, "gone.png"), 0.05))


class ThumbSourceTests(CacheDirCase):
    def setUp(self):
        super().setUp()
        self.arw = self.write("cam.ARW", fixtures.raw_with_preview())
        self.png = self.write("pic.png", fixtures.png(800, 600))

    def test_anything_but_a_raw_file_is_its_own_source(self):
        self.assertEqual(images._thumb_source(self.png), self.png)

    def test_a_raw_file_resolves_to_a_jpeg_on_disk(self):
        src = images._thumb_source(self.arw)
        self.assertTrue(src.endswith(".jpg"))
        with open(src, "rb") as f:
            self.assertTrue(f.read().startswith(b"\xff\xd8"))

    def test_a_raw_file_with_no_preview_at_all(self):
        images.exiftool_preview = lambda p: None
        images.preview_jpeg = lambda p: None
        self.assertIsNone(images._thumb_source(self.arw))


class ThumbJpegTests(CacheDirCase):
    """The grid thumbnail: re-encoded, never upscaled, cached."""

    def setUp(self):
        super().setUp()
        self.png = self.real_picture()
        self.target = os.path.join(images.IMAGE_CACHE_DIR, "t.jpg")

    def real_picture(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow not installed")
        path = os.path.join(self.root, "pic.png")
        Image.new("RGB", (800, 600), (200, 40, 90)).save(path, "PNG")
        return path

    def test_no_decoder_means_no_thumbnail(self):
        images.pil_open = lambda path: None
        self.assertFalse(images._thumb_jpeg(self.png, 320, self.target))
        self.assertFalse(os.path.exists(self.target + ".part"))

    def test_a_decoder_that_fails_half_way_leaves_nothing_behind(self):
        class Exploding:
            def __enter__(self):
                raise OSError("cannot decode")

            def __exit__(self, *args):
                return False

        images.pil_open = lambda path: Exploding()
        self.assertFalse(images._thumb_jpeg(self.png, 320, self.target))
        self.assertFalse(os.path.exists(self.target + ".part"))

    @unittest.skipUnless(HAVE_PIL, "Pillow not installed")
    def test_a_real_picture_becomes_a_small_jpeg(self):
        from PIL import Image
        made = images._thumb_jpeg(self.png, 320, self.target)
        self.assertTrue(made)
        with Image.open(self.target + ".part") as img:
            self.assertEqual(img.width, 320)


class VideoThumbTests(CacheDirCase):
    def test_no_ffmpeg_means_no_frame(self):
        clip = self.write("clip.mp4", fixtures.mp4())
        shutil.which = lambda name, **kw: None
        self.assertIsNone(images.video_thumb(clip))

    def test_a_missing_file(self):
        self.assertIsNone(images.video_thumb(
            os.path.join(self.root, "gone.mp4")))

    def test_a_file_ffmpeg_cannot_read(self):
        # a frame grab from junk writes nothing, so the answer is None
        junk = self.write("junk.mp4", b"\x00" * 64)
        shutil.which = lambda name, **kw: "/no/such/ffmpeg"
        self.assertIsNone(images.video_thumb(junk))


class OrientationTests(CacheDirCase):
    """The turn a file asks for, and what it does to the pixels.

    Pillow decodes the stored pixels and reads the Orientation tag without
    applying it, so without the transpose every thumbnail of a photo taken with
    the camera turned comes out on its side. The value is read with ExifTool,
    which answers in words, and by the built-in reader when it is not there.
    """

    def raw(self, orientation=6, name="cam.ARW"):
        return self.write(name, fixtures.raw_with_preview(
            orientation=orientation))

    def test_a_raw_files_quarter_turn(self):
        self.assertEqual(images.image_orientation(self.raw(6)), 6)

    def test_every_value_exiftool_spells_out(self):
        # ExifTool answers the tag in words, and each is a different turn. An
        # upright file needs no turn at all, so it reads as no answer.
        for value in range(1, 9):
            path = self.raw(value, "v%d.ARW" % value)
            self.assertEqual(images.image_orientation(path),
                             None if value == 1 else value, value)

    def test_an_upright_file_needs_no_turn(self):
        self.assertIsNone(images.image_orientation(self.raw(1)))

    def test_a_value_that_means_nothing(self):
        self.assertIsNone(images.image_orientation(self.raw(9)))

    def test_a_missing_file(self):
        self.assertIsNone(images.image_orientation(
            os.path.join(self.root, "gone.ARW")))

    def test_a_file_exiftool_cannot_read_falls_back_to_the_tiff(self):
        # the built-in reader parses the same tag out of the file itself
        for value in (3, 6, 8):
            path = self.raw(value, "builtin%d.ARW" % value)
            images.exiftool_tags = lambda p, tags: None
            self.assertEqual(images.image_orientation(path), value, value)

    def test_a_bare_number_reads_as_one(self):
        path = self.raw(6, "bare.ARW")
        images.exiftool_tags = lambda p, tags: {"Orientation": "6"}
        self.assertEqual(images.image_orientation(path), 6)

    def test_a_word_that_means_nothing(self):
        path = self.raw(6, "nonsense.ARW")
        images.exiftool_tags = lambda p, tags: {"Orientation": "sideways"}
        # ExifTool's answer is unusable, so the file's own tag is the answer
        self.assertEqual(images.image_orientation(path), 6)

    def test_the_answer_is_cached_per_file_version(self):
        path = self.raw(6)
        self.assertEqual(images.image_orientation(path), 6)
        first = images.ORIENT_CACHE[path][0]
        stamp = (2000000000.0, 2000000000.0)
        os.utime(path, stamp)
        self.assertEqual(images.image_orientation(path), 6)
        self.assertNotEqual(images.ORIENT_CACHE[path][0], first,
                            "a rewritten file is read again")
        self.assertEqual(images.ORIENT_CACHE[path][0], images._stat_key(path))

    def test_a_jpegs_tag_is_read_by_exiftool(self):
        # a JPEG carries its own tag: ExifTool reads it straight from the APP1,
        # where the built-in reader has nothing to parse (it reads TIFF files)
        path = self.write("turned.jpg", fixtures.exif_jpeg(orientation=8))
        self.assertEqual(images.image_orientation(path), 8)
        images.exiftool_tags = lambda p, tags: None
        self.assertIsNone(images.image_orientation(self.write(
            "turned2.jpg", fixtures.exif_jpeg(orientation=8))))


class OrientedPixelsTests(CacheDirCase):
    """What the transpose actually does to pixels, with a decoded image."""

    def setUp(self):
        super().setUp()
        try:
            from PIL import Image
        except ImportError:                     # pragma: no cover
            self.skipTest("Pillow not installed")
        self.Image = Image

    def make(self, size=(600, 400), orientation=None, name="pic.jpg"):
        """A real, decodable JPEG, optionally carrying an Orientation tag."""
        from PIL import Image
        path = os.path.join(self.root, name)
        image = Image.new("RGB", size, (200, 40, 90))
        if orientation is not None:
            exif = Image.Exif()
            exif[274] = orientation
            image.save(path, "JPEG", exif=exif)
        else:
            image.save(path, "JPEG")
        return path

    def shape_of(self, path, orientation=None):
        img = images.pil_open(path)
        img = images.oriented(img, orientation)
        try:
            return (img.width, img.height)
        finally:
            img.close()

    def test_a_quarter_turn_swaps_the_axes(self):
        path = self.make(orientation=6)
        self.assertEqual(self.shape_of(path), (400, 600))

    def test_the_other_way_swaps_them_back(self):
        path = self.make(orientation=8)
        self.assertEqual(self.shape_of(path), (400, 600))

    def test_an_upright_image_is_left_alone(self):
        path = self.make(orientation=1)
        self.assertEqual(self.shape_of(path), (600, 400))

    def test_an_image_with_no_tag_is_left_alone(self):
        path = self.make()
        self.assertEqual(self.shape_of(path), (600, 400))

    def test_the_files_own_value_stands_for_a_raws_preview(self):
        # a raw file's preview is stored uncorrected, so the file's own
        # orientation is what the pixels are turned by, even when the image
        # in hand carries nothing
        path = self.make()
        self.assertEqual(self.shape_of(path, orientation=6), (400, 600))

    def test_a_turn_that_is_not_a_number(self):
        path = self.make()
        for value in ("6", None, 1.5, [6]):
            self.assertEqual(self.shape_of(path, orientation=value),
                              (600, 400), value)

    def test_the_turn_is_applied_even_when_the_image_has_its_own(self):
        # the file's value is authoritative: a preview that claims to be
        # upright is still turned the way the raw file says
        path = self.make(orientation=1)
        self.assertEqual(self.shape_of(path, orientation=6), (400, 600))


class OrientedThumbTests(CacheDirCase):
    """The thumbnails and previews a portrait file produces."""

    def setUp(self):
        super().setUp()
        try:
            from PIL import Image
        except ImportError:                     # pragma: no cover
            self.skipTest("Pillow not installed")

    def real_picture(self, name, size, orientation=None):
        """A real, decodable JPEG, optionally carrying an Orientation tag."""
        from PIL import Image
        path = os.path.join(self.root, name)
        image = Image.new("RGB", size, (30, 140, 60))
        if orientation is None:
            image.save(path, "JPEG")
            return path
        exif = image.getexif()
        exif[274] = orientation
        image.save(path, "JPEG", exif=exif)
        return path

    def raw_with_real_preview(self, orientation, name="cam.ARW"):
        """A raw file whose embedded preview is a picture a decoder opens.

        The fixture's preview is a header only, so the raw's own path through
        the cache is exercised with one that decodes.
        """
        raw = self.write(name, fixtures.raw_with_preview(
            orientation=orientation))
        preview = self.real_picture("preview.jpg", (640, 480))
        with open(preview, "rb") as f:
            blob = f.read()
        images.exiftool_preview = lambda p: blob
        images.preview_jpeg = lambda p: blob
        return raw

    def test_a_portrait_raws_thumbnail_is_taller_than_wide(self):
        # the sensor size is read the way the file is shown, so the scaled
        # width comes from the side that faces the reader
        raw = self.write("cam.ARW",
                         fixtures.raw_with_preview(orientation=6))
        size = images.image_size(raw)
        self.assertEqual(size, (6336, 9504))
        preview = self.real_picture("held.jpg", (640, 480))
        target = os.path.join(images.IMAGE_CACHE_DIR, "thumb.jpg")
        self.assertTrue(images._thumb_jpeg(preview, 320, target, 6))
        from PIL import Image
        with Image.open(target + ".part") as made:
            self.assertGreater(made.height, made.width)
            self.assertLessEqual(made.width, 320)

    def test_a_portrait_raws_details_preview_is_taller_than_wide(self):
        # the pane asks for ?raw=1&scale=0.05, which is scaled_image
        raw = self.raw_with_real_preview(6)
        size = images.image_size(raw)
        made = images.scaled_image(raw, 0.05, native_size=size)
        self.assertTrue(made and made != raw)
        from PIL import Image
        with Image.open(made) as img:
            self.assertGreater(img.height, img.width)
            self.assertLessEqual(img.width, int(0.05 * size[0]) + 1)

    def test_an_unrotated_file_keeps_its_shape(self):
        raw = self.raw_with_real_preview(1)
        size = images.image_size(raw)
        self.assertEqual(size, (9504, 6336))
        made = images.scaled_image(raw, 0.05, native_size=size)
        from PIL import Image
        with Image.open(made) as img:
            self.assertGreater(img.width, img.height)

    def test_a_phone_photo_with_no_exiftool_is_still_turned(self):
        # the image's own tag is the turn when ExifTool cannot read it
        path = self.real_picture("phone.jpg", (600, 400), orientation=6)
        images.exiftool_tags = lambda p, tags: None
        target = os.path.join(images.IMAGE_CACHE_DIR, "phone-thumb.jpg")
        self.assertTrue(images._thumb_jpeg(path, 320, target))
        from PIL import Image
        with Image.open(target + ".part") as made:
            self.assertGreater(made.height, made.width)


class VideoThumbSeekTests(CacheDirCase):
    """Where in a video the grid's frame comes from.

    The first frame is a poor cover - a title card, a fade up from black, a
    studio logo - so the grab starts a little way in instead. ffmpeg and the
    probe behind the duration are stubbed here, which is what makes the exact
    command line assertable without either program installed.
    """

    def setUp(self):
        super().setUp()
        self.clip = self.write("clip.mp4", fixtures.mp4())
        self.commands = []
        # a name of its own: the parent's setUp keeps its own saved state
        self.saved_stubs = (media.cached_duration, images.subprocess.run,
                           shutil.which)
        images.subprocess.run = self.record

    def tearDown(self):
        (media.cached_duration, images.subprocess.run, shutil.which) = \
            self.saved_stubs
        media.INFO_CACHE.clear()
        super().tearDown()

    def record(self, cmd, **kwargs):
        """A stand-in ffmpeg: remembers the command, writes the frame."""
        self.commands.append((cmd, kwargs))
        with open(cmd[-1], "wb") as f:
            f.write(b"a jpeg")
        return type("Done", (), {"stdout": b"", "stderr": b"",
                                "returncode": 0})()

    def grab(self, duration):
        """Probe a fixed duration and grab the frame."""
        media.cached_duration = lambda path: duration
        shutil.which = lambda name, **kw: (
            "/fake/ffmpeg" if name == "ffmpeg" else None)
        return images.video_thumb(self.clip)

    def seek_of(self, command):
        return (command[command.index("-ss") + 1] if "-ss" in command
                else None)

    def test_the_frame_comes_from_five_percent_in(self):
        self.assertTrue(self.grab(200.0))
        self.assertEqual(len(self.commands), 1)
        self.assertEqual(self.seek_of(self.commands[0][0]), "10.000")

    def test_the_seek_is_a_keyframe_seek(self):
        # -ss before -i is what makes it jump rather than decode up to it,
        # which is the whole of the cost on a long file
        self.grab(120.0)
        command = self.commands[0][0]
        self.assertLess(command.index("-ss"), command.index("-i"),
                        "-ss belongs before -i")

    def test_a_duration_nobody_knows_takes_the_first_frame(self):
        # no probe answer, no idea where 5% is: the old behaviour stands
        self.grab(None)
        self.assertIsNone(self.seek_of(self.commands[0][0]))
        self.assertIn("-i", self.commands[0][0])

    def test_a_zero_duration_takes_the_first_frame(self):
        self.grab(0)
        self.assertIsNone(self.seek_of(self.commands[0][0]))

    def test_a_tiny_file_gets_a_tiny_seek_that_is_never_negative(self):
        self.grab(0.4)
        self.assertEqual(self.seek_of(self.commands[0][0]), "0.020")

    def test_a_long_file_seeks_a_long_way_in(self):
        self.grab(7200.0)                    # a two-hour film
        self.assertEqual(self.seek_of(self.commands[0][0]), "360.000")

    def test_the_rest_of_the_command_is_left_alone(self):
        self.grab(60.0)
        command = self.commands[0][0]
        self.assertEqual(command[:5],
                         ["/fake/ffmpeg", "-hide_banner", "-loglevel", "error",
                          "-y"])
        self.assertIn("-frames:v", command)
        self.assertEqual(command[command.index("-frames:v") + 1], "1")
        self.assertEqual(command[command.index("-vf") + 1], "scale=320:-1")
        self.assertEqual(command[command.index("-f") + 1], "image2")
        self.assertEqual(command[command.index("-c:v") + 1], "mjpeg")
        self.assertTrue(command[-1].endswith(".part"))
        self.assertEqual(command[command.index("-i") + 1], self.clip)

    def test_the_same_file_is_grabbed_once(self):
        first = self.grab(100.0)
        second = self.grab(100.0)
        self.assertEqual(first, second)
        self.assertEqual(len(self.commands), 1, "the cache answered the 2nd")

    def test_a_rewritten_file_is_grabbed_again(self):
        self.grab(100.0)
        stamp = (2000000000.0, 2000000000.0)
        os.utime(self.clip, stamp)
        self.grab(100.0)
        self.assertEqual(len(self.commands), 2)


class ImageSizeTests(CacheDirCase):
    """The size of a file: read from its header, or decoded as a last resort."""

    def real_png(self, name, size):
        """A PNG a decoder can really open (the fixtures are headers only)."""
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow not installed")
        path = os.path.join(self.root, name)
        Image.new("RGB", size, (10, 20, 30)).save(path, "PNG")
        return path

    def test_a_png(self):
        self.assertEqual(images.image_size(self.real_png("a.png", (800, 600))),
                         (800, 600))

    def test_a_raw_file_reads_its_sensor_size(self):
        self.assertEqual(images.image_size(
            self.write("cam.ARW", fixtures.raw_with_preview())),
            (9504, 6336))

    def test_a_raw_file_whose_tags_are_readable(self):
        images.exiftool_tags = lambda p, tags: {"ImageWidth": "3872",
                                                "ImageHeight": "2592"}
        self.assertEqual(images.image_size(
            self.write("cam.ARW", fixtures.raw_with_preview())),
            (3872, 2592))

    def test_a_raw_file_whose_tags_are_nonsense(self):
        images.exiftool_tags = lambda p, tags: {"ImageWidth": "wide",
                                                "ImageHeight": "tall"}
        # the built-in TIFF reader still answers
        self.assertEqual(images.image_size(
            self.write("cam.ARW", fixtures.raw_with_preview())),
            (9504, 6336))

    def test_a_file_nothing_can_read(self):
        images.pil_open = lambda path: None
        self.assertIsNone(images.image_size(
            self.write("junk.xyz", b"\x00" * 32)))

    def test_a_missing_file(self):
        self.assertIsNone(images.image_size(
            os.path.join(self.root, "gone.png")))

    def test_the_answer_is_cached_per_version(self):
        path = self.real_png("a.png", (800, 600))
        self.assertEqual(images.image_size(path), (800, 600))
        first = images.IMAGE_SIZE_CACHE.get(path)
        self.assertTrue(first)
        os.utime(path, (2000000000.0, 2000000000.0))
        images.image_size(path)
        self.assertNotEqual(images.IMAGE_SIZE_CACHE.get(path), first)


class PilOpenTests(unittest.TestCase):
    def setUp(self):
        self.saved = images.pil_image

    def tearDown(self):
        images.pil_image = self.saved

    def test_no_pillow_means_nothing_opens(self):
        images.pil_image = lambda: None
        self.assertIsNone(images.pil_open("anything.png"))

    def test_a_file_pillow_cannot_read(self):
        if not HAVE_PIL:
            self.skipTest("Pillow not installed")
        root = tempfile.mkdtemp(prefix="myftp-pil-")
        try:
            path = os.path.join(root, "junk.png")
            with open(path, "wb") as f:
                f.write(b"\x00" * 32)
            self.assertIsNone(images.pil_open(path))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_a_heif_file_without_the_plugin_stays_unreadable(self):
        if not HAVE_PIL:
            self.skipTest("Pillow not installed")
        root = tempfile.mkdtemp(prefix="myftp-heif-")
        try:
            path = os.path.join(root, "pic.heic")
            with open(path, "wb") as f:
                f.write(b"\x00" * 64)
            # pillow-heif is optional: without it the file is left to the
            # ffmpeg fallback rather than raising
            self.assertIsNone(images.pil_open(path))
        finally:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
