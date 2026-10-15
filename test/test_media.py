"""Unit tests for scripts/myftp/media.py: what ffprobe knows.

ffprobe and ffmpeg are external programs, so the subprocess boundary is stubbed
here with the JSON ffprobe actually prints: the parsing, the fields the panel
shows and the transcode decision are then tested without either program being
installed, and identically on every machine.
"""
import json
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
from myftp import media, state                  # noqa: E402


class FakeProc:
    """What subprocess.run() hands back for a finished ffprobe."""

    def __init__(self, stdout=b"", returncode=0):
        self.stdout = stdout
        self.returncode = returncode


# the machine's real which, kept so a stubbed one can still answer for
# everything that is not ffprobe
_shutil_which = shutil.which


def _which_with_ffprobe(name, **kwargs):
    return "ffprobe" if name == "ffprobe" else _shutil_which(name, **kwargs)


def _which_without_ffprobe(name, **kwargs):
    return None if name == "ffprobe" else _shutil_which(name, **kwargs)


def payload_video():
    """ffprobe's JSON for a typical H.264/AAC movie."""
    return {
        "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2",
                   "format_long_name": "QuickTime / MOV",
                   "duration": "125.440000", "bit_rate": "2500000"},
        "streams": [
            {"codec_type": "video", "codec_name": "h264",
             "width": 1920, "height": 1080, "bit_rate": "2400000",
             "avg_frame_rate": "30000/1001", "r_frame_rate": "30/1",
             "tags": {}, "side_data_list": []},
            {"codec_type": "audio", "codec_name": "aac", "channels": 2,
             "channel_layout": "stereo", "sample_rate": "48000",
             "bit_rate": "128000", "tags": {}},
        ],
    }


def payload_audio():
    """ffprobe's JSON for an mp3 that carries its cover art as a video stream."""
    return {
        "format": {"format_name": "mp3", "duration": "214.5",
                   "bit_rate": "320000"},
        "streams": [
            {"codec_type": "video", "codec_name": "mjpeg",
             "disposition": {"attached_pic": 1}, "width": 600, "height": 600},
            {"codec_type": "audio", "codec_name": "mp3", "channels": 2,
             "channel_layout": "stereo", "sample_rate": "44100",
             "bit_rate": "320000"},
        ],
    }


class FfprobeStubCase(unittest.TestCase):
    """A file, an ffprobe that exists, and a stubbed subprocess.run."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-probe-")
        self.saved_shutil = shutil.which
        self.saved_run = media.subprocess.run
        media.INFO_CACHE.clear()

    def tearDown(self):
        shutil.which = self.saved_shutil
        media.subprocess.run = self.saved_run
        media.INFO_CACHE.clear()
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, name, blob=b"\x00" * 32):
        path = os.path.join(self.root, name)
        with open(path, "wb") as f:
            f.write(blob)
        return path

    def stub_ffprobe(self, replies):
        """Answer ffprobe with `replies` (a list of stdout bytes, one per run).

        Returns the list the calls are appended to, so a test can see the
        command that was run and how many times the file was probed. ffprobe
        is reported present whether or not it is installed, and the run itself
        is stubbed, so the test needs neither the program nor the media.
        """
        shutil.which = _which_with_ffprobe
        calls = []

        def run(cmd, **kwargs):
            calls.append((cmd, kwargs))
            stdout = replies[min(len(calls) - 1, len(replies) - 1)]
            return FakeProc(stdout, 0)

        media.subprocess.run = run
        return calls


class SummaryTests(unittest.TestCase):
    """ffprobe_summary: the flattening step, with no subprocess at all."""

    def check(self, data):
        return media.ffprobe_summary(data)

    def test_a_movie(self):
        info = self.check(payload_video())
        self.assertEqual(info["container"], "MP4")
        self.assertEqual(info["duration"], 125)
        self.assertEqual(info["bit_rate"], 2500000)
        self.assertEqual(info["video_codec"], "h264")
        self.assertEqual((info["width"], info["height"]), (1920, 1080))
        self.assertAlmostEqual(info["frame_rate"], 30000 / 1001, places=9)
        self.assertEqual(info["video_bit_rate"], 2400000)
        self.assertEqual(info["audio_codec"], "aac")
        self.assertEqual(info["channels"], 2)
        self.assertEqual(info["channel_layout"], "stereo")
        self.assertEqual(info["sample_rate"], 48000)
        self.assertEqual(info["audio_bit_rate"], 128000)

    def test_nothing_at_all_is_none(self):
        self.assertIsNone(self.check({}))
        self.assertIsNone(self.check({"format": None, "streams": None}))

    def test_a_cover_picture_is_not_a_video_stream(self):
        # an mp3's album art is reported as a video stream, and a song's
        # "dimensions" are never useful
        info = self.check(payload_audio())
        self.assertIsNone(info["video_codec"])
        self.assertIsNone(info["width"])
        self.assertIsNone(info["frame_rate"])
        self.assertEqual(info["audio_codec"], "mp3")
        self.assertEqual(info["container"], "MP3")

    def test_a_video_with_no_audio(self):
        info = self.check({"format": {"duration": "10"},
                           "streams": [{"codec_type": "video",
                                        "codec_name": "vp9", "width": 640,
                                        "height": 480}]})
        self.assertEqual(info["audio_codec"], None)
        self.assertEqual((info["width"], info["height"]), (640, 480))

    def test_a_rotation_tag_swaps_the_axes(self):
        data = payload_video()
        data["streams"][0]["tags"] = {"rotate": "90"}
        info = self.check(data)
        self.assertEqual(info["rotation"], 90)
        self.assertEqual((info["width"], info["height"]), (1080, 1920))

    def test_a_side_data_rotation_swaps_the_axes_too(self):
        # newer ffmpeg reports the turn in side_data_list, not as a tag
        data = payload_video()
        data["streams"][0]["side_data_list"] = [{"rotation": -90}]
        info = self.check(data)
        self.assertEqual((info["width"], info["height"]), (1080, 1920))

    def test_a_rotation_with_no_dimensions_is_reported_but_swaps_nothing(self):
        data = payload_video()
        data["streams"][0].pop("width")
        data["streams"][0].pop("height")
        data["streams"][0]["tags"] = {"rotate": "180"}
        info = self.check(data)
        self.assertEqual(info["rotation"], 180)
        self.assertIsNone(info["width"])

    def test_an_unusable_rotation_is_ignored(self):
        data = payload_video()
        data["streams"][0]["tags"] = {"rotate": "n/a"}
        info = self.check(data)
        self.assertIsNone(info["rotation"])
        self.assertEqual((info["width"], info["height"]), (1920, 1080))

    def test_frame_rate_shapes(self):
        cases = [("25/1", 25.0), ("24000/1001", 24000 / 1001), ("30", None),
                 ("0/0", None), ("bogus", None), ("1/0", None), ("", None)]
        for value, expected in cases:
            data = payload_video()
            data["streams"][0]["avg_frame_rate"] = value
            data["streams"][0]["r_frame_rate"] = ""
            info = self.check(data)
            self.assertAlmostEqual(info["frame_rate"] or 0, expected or 0,
                                   places=6, msg=value)

    def test_a_non_numeric_field_is_dropped_not_fatal(self):
        data = payload_video()
        data["format"]["duration"] = "N/A"
        data["format"]["bit_rate"] = ""
        data["streams"][0]["width"] = "wide"
        info = self.check(data)
        self.assertIsNone(info["duration"])
        self.assertIsNone(info["bit_rate"])
        self.assertIsNone(info["width"])

    def test_a_missing_channel_layout_is_an_empty_string(self):
        data = payload_video()
        data["streams"][1].pop("channel_layout")
        self.assertEqual(self.check(data)["channel_layout"], "")

    def test_an_unknown_container_keeps_its_long_name(self):
        data = payload_video()
        data["format"]["format_name"] = "oddthing"
        data["format"]["format_long_name"] = "an odd thing"
        self.assertEqual(self.check(data)["container"], "an odd thing")

    def test_an_unknown_container_with_no_long_name_keeps_the_short_one(self):
        data = payload_video()
        data["format"]["format_name"] = "oddthing"
        data["format"].pop("format_long_name")
        self.assertEqual(self.check(data)["container"], "oddthing")


class FfprobeInfoTests(FfprobeStubCase):
    """ffprobe_info: the subprocess call, and the cache keyed by file version."""

    def test_the_command_asks_for_everything(self):
        path = self.write("clip.mp4")
        calls = self.stub_ffprobe([json.dumps(payload_video()).encode()])
        info = media.ffprobe_info(path)
        self.assertEqual(info["video_codec"], "h264")
        cmd, kwargs = calls[0]
        self.assertEqual(cmd[0], "ffprobe")
        self.assertIn("-show_format", cmd)
        self.assertIn("-show_streams", cmd)
        self.assertEqual(cmd[-1], path)
        self.assertEqual(kwargs.get("timeout"), 60)

    def test_an_unchanged_file_is_probed_once(self):
        path = self.write("clip.mp4")
        calls = self.stub_ffprobe([json.dumps(payload_video()).encode()])
        first = media.ffprobe_info(path)
        second = media.ffprobe_info(path)
        self.assertEqual(first, second)
        self.assertEqual(len(calls), 1)

    def test_a_rewritten_file_is_probed_again(self):
        path = self.write("clip.mp4")
        calls = self.stub_ffprobe([json.dumps(payload_video()).encode()])
        media.ffprobe_info(path)
        stamp = (2000000000.0, 2000000000.0)
        os.utime(path, stamp)                     # a new version, same bytes
        media.ffprobe_info(path)
        self.assertEqual(len(calls), 2)

    def test_output_that_is_not_json_is_no_information(self):
        path = self.write("clip.mp4")
        self.stub_ffprobe([b"this is not json"])
        self.assertIsNone(media.ffprobe_info(path))

    def test_empty_output_is_no_information(self):
        path = self.write("clip.mp4")
        self.stub_ffprobe([b"   "])
        self.assertIsNone(media.ffprobe_info(path))

    def test_a_failed_run_is_no_information(self):
        path = self.write("clip.mp4")
        calls = []
        shutil.which = _which_with_ffprobe

        def run(cmd, **kwargs):
            calls.append(cmd)
            raise OSError("ffprobe vanished")

        media.subprocess.run = run
        self.assertIsNone(media.ffprobe_info(path))
        self.assertEqual(len(calls), 1)

    def test_no_ffprobe_on_the_machine_is_no_information(self):
        path = self.write("clip.mp4")
        calls = []
        shutil.which = _which_without_ffprobe

        def run(cmd, **kwargs):
            calls.append(cmd)
            return FakeProc(b"{}", 0)

        media.subprocess.run = run
        self.assertIsNone(media.ffprobe_info(path))
        self.assertEqual(calls, [])                 # never even tried

    def test_a_missing_file_is_no_information(self):
        self.assertIsNone(media.ffprobe_info(
            os.path.join(self.root, "gone.mp4")))

    def test_a_huge_cache_is_dropped_rather_than_re_probing(self):
        # one answer per file: replaying a playlist must never re-run them
        path = self.write("clip.mp4")
        media.INFO_CACHE.clear()
        media.INFO_CACHE.update({"stale%d" % i: ((0, 0), None)
                                 for i in range(5000)})
        self.stub_ffprobe([json.dumps(payload_video()).encode()])
        media.ffprobe_info(path)
        self.assertLess(len(media.INFO_CACHE), 100)

    def test_probe_codecs_and_cached_duration_read_the_same_probe(self):
        path = self.write("clip.mp4")
        calls = self.stub_ffprobe([json.dumps(payload_video()).encode()])
        self.assertEqual(media.probe_codecs(path), ("h264", "aac"))
        self.assertEqual(media.cached_duration(path), 125)
        self.assertEqual(len(calls), 1)

    def test_a_file_nothing_knows_gives_no_codecs(self):
        path = self.write("junk.bin")
        self.stub_ffprobe([b"{}"])
        self.assertEqual(media.probe_codecs(path), (None, None))
        self.assertIsNone(media.cached_duration(path))


def _which_with_ffprobe(name, **kwargs):
    return "ffprobe" if name == "ffprobe" else _shutil_which(name, **kwargs)


class MediaMetaTests(FfprobeStubCase):
    """The details panel rows ffprobe's fields are turned into."""

    def setUp(self):
        super().setUp()
        self.saved_info = media.ffprobe_info
        self.saved_which = shutil.which
        shutil.which = _which_with_ffprobe
        media.subprocess.run = lambda cmd, **kw: FakeProc(
            json.dumps(payload_video()).encode(), 0)

    def tearDown(self):
        media.ffprobe_info = self.saved_info
        shutil.which = self.saved_which
        super().tearDown()

    def test_the_rows_of_a_movie(self):
        rows = {label: value for label, value in
                media.media_meta(self.write("clip.mp4"))["rows"]}
        self.assertEqual(rows["Runtime"], "2:05")
        self.assertEqual(rows["Dimensions"], "1920 × 1080")
        self.assertEqual(rows["Video codec"], "H.264")
        self.assertEqual(rows["Frame rate"], "29.97 fps")
        self.assertEqual(rows["Audio codec"], "AAC")
        self.assertEqual(rows["Channels"], "2 (stereo)")
        self.assertEqual(rows["Sample rate"], "48 kHz")
        self.assertEqual(rows["Bitrate"], "2.5 Mbps")
        self.assertEqual(rows["Container"], "MP4")

    def test_a_track_has_no_video_rows(self):
        # a song: the only stream is its album art, which is not a video
        media.subprocess.run = lambda cmd, **kw: FakeProc(
            json.dumps(payload_audio()).encode(), 0)
        rows = {label: value for label, value in
                media.media_meta(self.write("song.mp3"))["rows"]}
        self.assertNotIn("Dimensions", rows)
        self.assertNotIn("Video codec", rows)
        self.assertIn("Audio codec", rows)

    def test_a_missing_file_has_no_rows(self):
        self.assertIsNone(media.media_meta(
            os.path.join(self.root, "gone.mp4")))

    def test_a_file_ffprobe_cannot_read_has_no_rows(self):
        self.stub_ffprobe([b"{}"])
        self.assertIsNone(media.media_meta(self.write("junk.mp4")))


class MoovTests(unittest.TestCase):
    """mp4_moov_at_front: the atom walk that decides iOS can stream it."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-moov-")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, name, blob):
        path = os.path.join(self.root, name)
        with open(path, "wb") as f:
            f.write(blob)
        return path

    def box(self, kind, payload=b"", size=None):
        size = len(payload) + 8 if size is None else size
        return struct.pack(">I", size) + kind + payload

    def test_a_real_faststart_file(self):
        self.assertTrue(media.mp4_moov_at_front(
            self.write("fast.mp4", fixtures.mp4(faststart=True))))

    def test_a_real_slowstart_file(self):
        self.assertFalse(media.mp4_moov_at_front(
            self.write("slow.mp4", fixtures.mp4(faststart=False))))

    def test_a_sixty_four_bit_size_is_followed(self):
        # a big mdat declares its size in 64 bits; the walk has to step over
        # the whole of it to find what follows
        wide = (struct.pack(">I", 1) + b"ftyp"
                + struct.pack(">Q", 32) + b"\x00" * 16)
        moov = self.box(b"moov")
        mdat = self.box(b"mdat", b"\x00" * 8)
        self.assertTrue(media.mp4_moov_at_front(
            self.write("wide.mp4", wide + moov + mdat)))
        self.assertFalse(media.mp4_moov_at_front(
            self.write("wide2.mp4", wide + mdat + moov)))

    def test_a_box_that_runs_to_the_end_of_the_file(self):
        # size 0 means "to the end", so nothing can follow it
        tail = struct.pack(">I", 0) + b"free" + b"\x00" * 8 + self.box(b"moov")
        self.assertTrue(media.mp4_moov_at_front(self.write("free.mp4", tail)))

    def test_a_malformed_size_is_left_alone(self):
        tiny = self.write("tiny.mp4", struct.pack(">I", 4) + b"ftyp")
        self.assertTrue(media.mp4_moov_at_front(tiny))

    def test_a_truncated_header_is_left_alone(self):
        path = self.write("short.mp4", b"\x00\x00\x00")
        self.assertTrue(media.mp4_moov_at_front(path))
        empty = self.write("empty.mp4", b"")
        self.assertTrue(media.mp4_moov_at_front(empty))

    def test_a_box_that_is_not_a_movie_is_left_alone(self):
        path = self.write("junk.txt", b"not a movie at all, just text")
        self.assertTrue(media.mp4_moov_at_front(path))

    def test_a_path_that_cannot_be_read_is_left_alone(self):
        self.assertTrue(media.mp4_moov_at_front(self.root))   # a directory
        self.assertTrue(media.mp4_moov_at_front(
            os.path.join(self.root, "gone.mp4")))

    def test_neither_atom_within_the_scan_is_left_alone(self):
        path = self.write("deep.mp4", b"free" * 20000)
        self.assertTrue(media.mp4_moov_at_front(path, scan_limit=1024))

    def test_the_scan_reaches_further_when_asked(self):
        head = struct.pack(">I", 40000) + b"free" + b"\x00" * (40000 - 8)
        moov = self.box(b"moov")
        path = self.write("far.mp4", head + moov)
        self.assertTrue(media.mp4_moov_at_front(path, scan_limit=64 * 1024))


class NeedsTranscodeTests(unittest.TestCase):
    """needs_transcode: the decision, from a probe it is handed."""

    def setUp(self):
        self.saved = media.probe_codecs
        self.saved_moov = media.mp4_moov_at_front
        self.root = tempfile.mkdtemp(prefix="myftp-need-")

    def tearDown(self):
        (media.probe_codecs, media.mp4_moov_at_front) = (self.saved,
                                                         self.saved_moov)
        shutil.rmtree(self.root, ignore_errors=True)

    def decide(self, name, video="h264", audio="aac", faststart=True):
        media.probe_codecs = lambda path: (video, audio)
        media.mp4_moov_at_front = lambda path, **kw: faststart
        path = os.path.join(self.root, name)
        with open(path, "wb") as f:
            f.write(b"\x00" * 8)
        return media.needs_transcode(path)

    def test_a_web_safe_file_is_left_alone(self):
        self.assertFalse(self.decide("a.mp4"))
        self.assertFalse(self.decide("b.mov"))
        self.assertFalse(self.decide("c.webm", video="vp9", audio="opus"))
        self.assertFalse(self.decide("d.m4v"))

    def test_a_container_the_browser_cannot_read(self):
        self.assertTrue(self.decide("a.mkv"))
        self.assertTrue(self.decide("a.avi"))

    def test_an_unusual_codec_is_converted(self):
        self.assertTrue(self.decide("a.mp4", video="hevc"))
        self.assertTrue(self.decide("a.mp4", video="vp8", audio="ac3"))

    def test_an_mp4_with_its_moov_at_the_end(self):
        self.assertTrue(self.decide("a.mp4", faststart=False))
        self.assertTrue(self.decide("a.mov", faststart=False))

    def test_a_webm_is_never_judged_by_its_moov(self):
        self.assertFalse(self.decide("a.webm", video="vp9",
                                     audio="opus", faststart=False))

    def test_no_probe_means_the_extension_decides(self):
        media.probe_codecs = lambda path: (None, None)
        for name, expected in (("a.mp4", False), ("a.webm", False),
                               ("a.mkv", True), ("a.avi", True),
                               ("a.ogv", False), ("a.MKV", True)):
            path = os.path.join(self.root, name)
            with open(path, "wb") as f:
                f.write(b"\x00")
            self.assertEqual(media.needs_transcode(path), expected, name)

    def test_a_probe_of_only_a_video_is_played_as_is(self):
        self.assertFalse(self.decide("a.webm", video="vp9", audio=None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
