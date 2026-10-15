"""Unit tests for scripts/myftp/listing.py: what kind of folder this is.

Only names and sizes are read here, so the tests build small real folders and
force the thresholds they want to catch: the separate size and count bars, the
walk limits, the caches keyed by folder version, and the cover-art names.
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
from myftp import listing, state                # noqa: E402


class FolderShareTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-share-")
        self.saved = (listing.MUSIC_SCAN_LIMIT, listing.MUSIC_TRACK_LIMIT)
        listing.MUSIC_CACHE.clear()
        listing.IMAGE_INFER_CACHE.clear()

    def tearDown(self):
        (listing.MUSIC_SCAN_LIMIT, listing.MUSIC_TRACK_LIMIT) = self.saved
        listing.MUSIC_CACHE.clear()
        listing.IMAGE_INFER_CACHE.clear()
        shutil.rmtree(self.root, ignore_errors=True)

    def make(self, name, files):
        """root/<name>/<file> = bytes, for {file: bytes}."""
        folder = os.path.join(self.root, name)
        os.makedirs(folder, exist_ok=True)
        for fname, blob in files.items():
            with open(os.path.join(folder, fname), "wb") as f:
                f.write(blob)
        return folder

    def test_by_count(self):
        folder = self.make("count", {"a.mp3": b"x" * 10, "b.mp3": b"x" * 10,
                                     "c.mp3": b"x" * 10, "d.mp3": b"x" * 10,
                                     "e.txt": b"x" * 10})
        self.assertTrue(listing.folder_share(
            folder, serve.AUDIO_EXTS, (None, 0.6), {}, limit=5000))

    def test_by_size(self):
        # four tiny tracks next to one huge video: by bytes no, by count yes
        folder = self.make("size", {"a.mp3": b"x" * 10, "b.mp3": b"x" * 10,
                                    "c.mp3": b"x" * 10, "d.mp3": b"x" * 10,
                                    "film.mkv": b"x" * 10000})
        self.assertTrue(listing.folder_share(
            folder, serve.AUDIO_EXTS, (None, 0.6), {}))
        self.assertFalse(listing.folder_share(
            folder, serve.AUDIO_EXTS, (0.99, None), {}))

    def test_the_size_bar_is_strictly_over(self):
        folder = self.make("half", {"a.mp3": b"x" * 50, "b.txt": b"x" * 50})
        self.assertTrue(listing.folder_share(
            folder, serve.AUDIO_EXTS, (0.49, None), {}))
        self.assertFalse(listing.folder_share(
            folder, serve.AUDIO_EXTS, (0.5, None), {}))

    def test_an_empty_folder_is_nothing(self):
        folder = self.make("empty", {})
        self.assertFalse(listing.folder_share(
            folder, serve.AUDIO_EXTS, (0.5, 0.5), {}))

    def test_a_folder_that_is_not_there(self):
        self.assertFalse(listing.folder_share(
            os.path.join(self.root, "gone"), serve.AUDIO_EXTS, (0.5, 0.5),
            {}))

    def test_a_file_is_not_a_folder(self):
        path = os.path.join(self.root, "a-file")
        with open(path, "wb") as f:
            f.write(b"x")
        self.assertFalse(listing.folder_share(
            path, serve.AUDIO_EXTS, (0.5, 0.5), {}))

    def test_the_walk_stops_at_the_limit(self):
        # two pictures pass the count bar; the third file would not
        folder = self.make("limit", {"a.jpg": fixtures.png(50, 50),
                                     "b.jpg": fixtures.png(50, 50),
                                     "c.txt": b"x", "d.txt": b"x"})
        self.assertTrue(listing.folder_share(
            folder, serve.IMAGE_EXTS, (None, 0.5), {}, limit=2))
        self.assertFalse(listing.folder_share(
            folder, serve.IMAGE_EXTS, (None, 0.5), {}, limit=4))

    def test_the_answer_is_cached_per_folder_version(self):
        folder = self.make("cached", {"a.mp3": b"x" * 10, "b.mp3": b"x" * 10})
        cache = {}
        first = listing.folder_share(folder, serve.AUDIO_EXTS, (0.99, 0.99),
                                     cache)
        self.assertTrue(first)
        key = listing._stat_key(folder)
        self.assertEqual(cache[folder][0], key)
        # a file added to the folder is a new version, so it is judged again
        with open(os.path.join(folder, "c.txt"), "wb") as f:
            f.write(b"x" * 1000)
        # the clock ticks too coarsely for this to be left to chance
        stamp = (2000000000.0, 2000000000.0)
        os.utime(folder, stamp)
        self.assertFalse(listing.folder_share(
            folder, serve.AUDIO_EXTS, (0.99, 0.99), cache))

    def test_the_cache_does_not_grow_without_end(self):
        for i in range(300):
            listing.folder_share(os.path.join(self.root, "gone%d" % i),
                                 serve.AUDIO_EXTS, (0.5, 0.5), listing.
                                 MUSIC_CACHE)
        self.assertLessEqual(len(listing.MUSIC_CACHE), 260)

    def test_hidden_names_are_not_counted(self):
        folder = self.make("hidden", {"a.mp3": b"x" * 10,
                                      "desktop.ini": b"x" * 1000,
                                      ".git": b"x" * 1000})
        self.assertTrue(listing.folder_share(
            folder, serve.AUDIO_EXTS, (0.4, 0.4), {}))


class FolderKindTests(unittest.TestCase):
    def setUp(self):
        self.root = fixtures.make_media_dir(tempfile.mkdtemp(
            prefix="myftp-kinds-"))
        self.saved = (dict(listing.MUSIC_CACHE),
                      dict(listing.IMAGE_INFER_CACHE))
        listing.MUSIC_CACHE.clear()
        listing.IMAGE_INFER_CACHE.clear()

    def tearDown(self):
        listing.MUSIC_CACHE.clear()
        listing.IMAGE_INFER_CACHE.update(self.saved[0])
        listing.IMAGE_INFER_CACHE.clear()
        listing.IMAGE_INFER_CACHE.update(self.saved[1])
        shutil.rmtree(self.root, ignore_errors=True)

    def test_the_music_folder(self):
        self.assertTrue(serve.folder_is_music(os.path.join(self.root,
                                                           "music")))

    def test_the_photo_folder(self):
        self.assertTrue(serve.folder_is_image(os.path.join(self.root,
                                                           "photos")))

    def test_the_mixed_folder_is_neither(self):
        mixed = os.path.join(self.root, "mixed")
        self.assertFalse(serve.folder_is_music(mixed))
        self.assertFalse(serve.folder_is_image(mixed))

    def test_a_folder_that_is_not_there_is_neither(self):
        gone = os.path.join(self.root, "gone")
        self.assertFalse(serve.folder_is_music(gone))
        self.assertFalse(serve.folder_is_image(gone))

    def test_a_folder_of_subfolders_is_not_a_contact_sheet(self):
        container = os.path.join(self.root, "2026")
        os.makedirs(container)
        for i in range(10):
            album = os.path.join(container, "album%02d" % i)
            os.makedirs(album)
            for j in range(5):
                with open(os.path.join(album, "p.jpg"), "wb") as f:
                    f.write(fixtures.png(400, 400))
        with open(os.path.join(container, "scan.jpg"), "wb") as f:
            f.write(fixtures.png(400, 400))
        self.assertFalse(serve.folder_is_image(container))

    def test_the_verdict_survives_a_second_call(self):
        photos = os.path.join(self.root, "photos")
        self.assertTrue(serve.folder_is_image(photos))
        self.assertTrue(serve.folder_is_image(photos))


class MusicTrackTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-tracks-")
        self.saved = listing.MUSIC_TRACK_LIMIT
        listing.MUSIC_TRACK_LIMIT = 1000

    def tearDown(self):
        listing.MUSIC_TRACK_LIMIT = self.saved
        shutil.rmtree(self.root, ignore_errors=True)

    def make(self, name, files):
        folder = os.path.join(self.root, name)
        os.makedirs(folder, exist_ok=True)
        for fname, blob in files.items():
            path = os.path.join(folder, fname.replace("/", os.sep))
            os.makedirs(os.path.dirname(path) or folder, exist_ok=True)
            with open(path, "wb") as f:
                f.write(blob)
        return folder

    def names(self, folder):
        return [os.path.relpath(p, folder).replace(os.sep, "/")
                for p in serve.music_tracks(folder)]

    def test_every_track_in_path_order(self):
        folder = self.make("music", {"01 one.mp3": b"ID3", "02 two.flac": b"f",
                                     "cover.jpg": fixtures.png(10, 10),
                                     "sub/03 three.mp3": b"ID3"})
        self.assertEqual(self.names(folder),
                         ["01 one.mp3", "02 two.flac", "sub/03 three.mp3"])

    def test_the_cap_keeps_the_queue_bounded(self):
        listing.MUSIC_TRACK_LIMIT = 3
        folder = self.make("many", {"%02d.mp3" % i: b"ID3" for i in range(10)})
        self.assertEqual(len(serve.music_tracks(folder)), 3)

    def test_hidden_files_and_folders_are_skipped(self):
        folder = self.make("hidden", {"a.mp3": b"ID3", ".a.mp3": b"ID3",
                                      ".hidden/b.mp3": b"ID3",
                                      "desktop.ini": b"x"})
        self.assertEqual(self.names(folder), ["a.mp3"])

    def test_a_folder_that_is_not_there(self):
        self.assertEqual(serve.music_tracks(
            os.path.join(self.root, "gone")), [])


class MostlySubfoldersTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-dirs-")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def make(self, folders=0, files=0):
        """A fresh folder holding <folders> subfolders and <files> files."""
        folder = os.path.join(self.root, "c%02d" % len(os.listdir(self.root)))
        os.makedirs(folder)
        for i in range(folders):
            os.makedirs(os.path.join(folder, "d%02d" % i))
        for i in range(files):
            with open(os.path.join(folder, "f%02d.txt" % i), "wb") as f:
                f.write(b"x")
        return folder

    def test_nine_folders_of_ten(self):
        self.assertTrue(serve.mostly_subfolders(self.make(9, 1), 0.85))
        self.assertFalse(serve.mostly_subfolders(self.make(9, 1), 0.95))

    def test_an_empty_folder(self):
        self.assertFalse(serve.mostly_subfolders(self.make(), 0.5))

    def test_a_folder_of_files(self):
        self.assertFalse(serve.mostly_subfolders(self.make(0, 10), 0.5))

    def test_a_folder_that_is_not_there(self):
        self.assertFalse(serve.mostly_subfolders(
            os.path.join(self.root, "gone"), 0.5))

    def test_clutter_does_not_count(self):
        # desktop.ini and a .git folder are not entries, so nine folders of
        # ten entries still reads as a container
        folder = self.make(9, 1)
        with open(os.path.join(folder, "desktop.ini"), "wb") as f:
            f.write(b"x")
        os.makedirs(os.path.join(folder, ".git"))
        self.assertTrue(serve.mostly_subfolders(folder, 0.85))


class AlbumArtTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-art-")
        listing.ART_CACHE.clear()

    def tearDown(self):
        listing.ART_CACHE.clear()
        shutil.rmtree(self.root, ignore_errors=True)

    def make(self, files):
        folder = os.path.join(self.root, "a%02d" % len(os.listdir(self.root)))
        os.makedirs(folder, exist_ok=True)
        for name, blob in files.items():
            with open(os.path.join(folder, name), "wb") as f:
                f.write(blob)
        return folder

    def test_the_named_covers(self):
        for name in serve.ART_NAMES:
            folder = self.make({name + ".jpg": fixtures.png(10, 10),
                                "zzz_last.jpg": fixtures.png(10, 10)})
            self.assertEqual(serve.album_art(folder), name + ".jpg", name)
            listing.ART_CACHE.clear()
    def test_a_cover_with_another_extension(self):
        folder = self.make({"front.webp": b"RIFF" + b"\x00" * 40})
        self.assertEqual(serve.album_art(folder), "front.webp")

    def test_a_cover_found_before_the_first_picture(self):
        folder = self.make({"aaa.jpg": fixtures.png(10, 10),
                            "folder.png": fixtures.png(10, 10)})
        self.assertEqual(serve.album_art(folder), "folder.png")

    def test_a_named_cover_that_hides_a_picture(self):
        folder = self.make({"cover.jpg": fixtures.png(10, 10),
                            "cover.txt": b"not a picture"})
        self.assertEqual(serve.album_art(folder), "cover.jpg")

    def test_the_first_picture_when_no_cover_is_named(self):
        folder = self.make({"zzz.jpg": fixtures.png(10, 10),
                            "aaa.png": fixtures.png(10, 10)})
        self.assertEqual(serve.album_art(folder), "aaa.png")

    def test_clutter_and_hidden_files_are_skipped(self):
        folder = self.make({"desktop.ini": b"x", ".cover.jpg": b"x",
                            ".git": b"x"})
        self.assertIsNone(serve.album_art(folder))

    def test_a_picture_that_needs_decoding_is_skipped(self):
        folder = self.make({"cover.arw": fixtures.raw_with_preview(),
                            "a.jpg": fixtures.png(10, 10)})
        self.assertEqual(serve.album_art(folder), "a.jpg")

    def test_no_pictures_at_all(self):
        folder = self.make({})
        self.assertIsNone(serve.album_art(folder))

    def test_a_folder_that_is_not_there(self):
        self.assertIsNone(serve.album_art(os.path.join(self.root, "gone")))
        self.assertIsNone(serve.album_art(None))

    def test_the_answer_is_cached_until_the_folder_changes(self):
        folder = self.make({"a.jpg": fixtures.png(10, 10)})
        self.assertEqual(serve.album_art(folder), "a.jpg")
        with open(os.path.join(folder, "cover.jpg"), "wb") as f:
            f.write(fixtures.png(10, 10))
        stamp = (2000000000.0, 2000000000.0)
        os.utime(folder, stamp)
        self.assertEqual(serve.album_art(folder), "cover.jpg")


class DateGroupEdgeTests(unittest.TestCase):
    def group_of(self, mtime):
        return serve.date_group(mtime)

    def test_a_file_from_the_future_is_today(self):
        tomorrow = datetime.now() + timedelta(days=1)
        self.assertEqual(self.group_of(tomorrow.timestamp()), "today")

    def test_a_stamp_nothing_can_read(self):
        for mtime in (0, -1, 1e30, float("inf") if False else 2 ** 62):
            self.assertEqual(self.group_of(mtime), "older", mtime)


if __name__ == "__main__":
    unittest.main(verbosity=2)
