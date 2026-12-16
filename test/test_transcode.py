"""Unit tests for scripts/myftp/transcode.py: the ffmpeg copies.

The conversion itself is a background thread running a program, so the two
boundaries it has - the probe that decides copy vs re-encode, and the process
it spawns - are stubbed here: what is tested is the command it builds, the
cache it keeps, and what the worker leaves behind on success and on failure.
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
from myftp import transcode                     # noqa: E402


def mp4_blob():
    return b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64


class ConvertCommandTests(unittest.TestCase):
    """convert_command: stream-copy when only the container is wrong."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-cmd-")
        self.saved_probe = transcode.probe_codecs
        self.saved_encoder = transcode.H264_ENCODER
        transcode.H264_ENCODER = "libx264"
        self.src = os.path.join(self.root, "clip.mkv")
        with open(self.src, "wb") as f:
            f.write(b"\x00" * 64)

    def tearDown(self):
        transcode.probe_codecs = self.saved_probe
        transcode.H264_ENCODER = self.saved_encoder
        shutil.rmtree(self.root, ignore_errors=True)

    def command(self, video, audio):
        transcode.probe_codecs = lambda path: (video, audio)
        return transcode.convert_command(self.src,
                                         os.path.join(self.root, "out.part"),
                                         "ffmpeg")

    def test_the_shape_every_command_has(self):
        cmd = self.command("h264", "aac")
        self.assertEqual(cmd[0], "ffmpeg")
        self.assertEqual(cmd[1:6], ["-y", "-hide_banner", "-loglevel", "error",
                                    "-i"])
        self.assertEqual(cmd[6], self.src)
        self.assertEqual(cmd[cmd.index("-map"):cmd.index("-map") + 4],
                         ["-map", "0:v:0", "-map", "0:a:0?"])
        self.assertTrue(cmd[-1].endswith(".part"))
        self.assertEqual(cmd[-5:-1], ["-movflags", "+faststart", "-f", "mp4"])

    def test_a_web_safe_pair_is_copied_through(self):
        cmd = self.command("h264", "aac")
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "copy")
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "copy")

    def test_an_exotic_pair_is_re_encoded(self):
        cmd = self.command("hevc", "ac3")
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "libx264")
        self.assertIn("-preset", cmd)
        self.assertIn("ultrafast", cmd)
        self.assertIn("-crf", cmd)
        self.assertIn("28", cmd)
        self.assertIn("high", cmd)
        self.assertIn("yuv420p", cmd)
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "aac")
        self.assertIn("160k", cmd)
        self.assertIn("48000", cmd)

    def test_only_the_video_needs_re_encoding(self):
        cmd = self.command("mpeg2video", "opus")
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "libx264")
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "copy")

    def test_only_the_audio_needs_re_encoding(self):
        cmd = self.command("vp9", "dts")
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "copy")
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "aac")

    def test_no_probe_at_all_re_encodes_everything(self):
        # nothing is known: a copy of an unknown stream is not playable
        cmd = self.command(None, None)
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "libx264")
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "aac")


class FakePopen:
    """A conversion process that writes its own output file, like ffmpeg."""

    def __init__(self, reply):
        self.reply = reply
        self.command = []
        self.kwargs = {}

    def __call__(self, cmd, **kwargs):
        self.command = cmd
        self.kwargs = kwargs
        return self

    def communicate(self, timeout=None):
        code, writes, err = self.reply
        target = self.command[-1]
        if writes:
            with open(target, "wb") as f:
                f.write(mp4_blob())
        return b"", err if code == 0 else (err or b"conversion failed")

    @property
    def returncode(self):
        return self.reply[0]


class StartConversionTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-conv-")
        self.saved = (transcode.CONVERT_DIR, transcode.probe_codecs,
                      transcode.subprocess.Popen, transcode.CONVERT_LOCK)
        transcode.CONVERT_DIR = os.path.join(self.root, "convert")
        transcode.probe_codecs = lambda path: ("h264", "aac")
        self.src = os.path.join(self.root, "clip.mkv")
        with open(self.src, "wb") as f:
            f.write(b"\x00" * 64)
        self.target = transcode.conversion_target(self.src)
        transcode.CONVERT_JOBS.clear()

    def tearDown(self):
        (transcode.CONVERT_DIR, transcode.probe_codecs,
         transcode.subprocess.Popen, transcode.CONVERT_LOCK) = self.saved
        transcode.CONVERT_JOBS.clear()
        shutil.rmtree(self.root, ignore_errors=True)

    def install(self, code=0, writes=True, err=b""):
        proc = FakePopen((code, writes, err))
        transcode.subprocess.Popen = proc
        return proc

    def join(self, source=None, timeout=30):
        job = transcode.CONVERT_JOBS.get(source or self.src)
        if job:
            job["thread"].join(timeout)
        return job

    def test_a_finished_conversion_is_moved_into_place(self):
        proc = self.install()
        transcode.start_conversion(self.src, self.target, "ffmpeg")
        job = self.join()
        self.assertFalse(job["thread"].is_alive())
        self.assertEqual(job["error"], "")
        self.assertTrue(os.path.isfile(self.target))
        self.assertFalse(os.path.isfile(self.target + ".part"))

    def test_the_job_answers_false_once_it_is_running(self):
        gate = threading.Event()
        proc = FakePopen((0, True, b""))

        def communicate(timeout=None):
            gate.wait(5)
            return FakePopen.communicate(proc, timeout)

        proc.communicate = communicate
        transcode.subprocess.Popen = proc
        self.assertTrue(transcode.start_conversion(
            self.src, self.target, "ffmpeg"))
        # a second request while the first is still converting is not another
        self.assertFalse(transcode.start_conversion(
            self.src, self.target, "ffmpeg"))
        gate.set()
        self.join()

    def test_a_failed_conversion_leaves_the_partial_behind_nowhere(self):
        proc = self.install(code=1, writes=True, err=b"moov atom not found")
        transcode.start_conversion(self.src, self.target, "ffmpeg")
        job = self.join()
        self.assertIn("moov atom not found", job["error"])
        self.assertFalse(os.path.isfile(self.target))
        self.assertFalse(os.path.isfile(self.target + ".part"))

    def test_a_conversion_that_cannot_start_is_recorded(self):
        def boom(cmd, **kwargs):
            raise OSError("ffmpeg is not executable")

        transcode.subprocess.Popen = boom
        transcode.start_conversion(self.src, self.target, "ffmpeg")
        job = self.join()
        self.assertIn("ffmpeg is not executable", job["error"])
        self.assertFalse(os.path.isfile(self.target))

    def test_a_second_try_after_a_failure_starts_again(self):
        transcode.subprocess.Popen = self.install(code=1)
        transcode.start_conversion(self.src, self.target, "ffmpeg")
        self.join()
        self.assertTrue(transcode.start_conversion(
            self.src, self.target, "ffmpeg"))
        self.join()

    def test_the_process_is_started_with_no_window(self):
        proc = self.install()
        transcode.start_conversion(self.src, self.target, "ffmpeg")
        self.join()
        import subprocess
        self.assertEqual(proc.kwargs.get("stdout"), subprocess.DEVNULL)


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-prune-")
        self.saved = (transcode.CONVERT_DIR, transcode.CONVERT_CACHE_LIMIT)
        transcode.CONVERT_DIR = os.path.join(self.root, "convert")
        os.makedirs(transcode.CONVERT_DIR)

    def tearDown(self):
        (transcode.CONVERT_DIR, transcode.CONVERT_CACHE_LIMIT) = self.saved
        shutil.rmtree(self.root, ignore_errors=True)

    def make(self, name, size, atime):
        path = os.path.join(transcode.CONVERT_DIR, name)
        with open(path, "wb") as f:
            f.write(b"\x00" * size)
        stamp = (atime, atime)
        os.utime(path, stamp)
        return path

    def test_the_oldest_go_first(self):
        transcode.CONVERT_CACHE_LIMIT = 500
        paths = [self.make("%d.mp4" % i, 200, 1000 + i) for i in range(4)]
        transcode.prune_convert_cache()
        left = sorted(os.listdir(transcode.CONVERT_DIR))
        self.assertEqual(left, ["1.mp4", "2.mp4", "3.mp4"])
        self.assertTrue(os.path.isfile(paths[-1]))

    def test_the_three_newest_are_always_kept(self):
        transcode.CONVERT_CACHE_LIMIT = 10        # far below anything
        self.make("a.mp4", 100, 1)
        self.make("b.mp4", 100, 2)
        self.make("c.mp4", 100, 3)
        transcode.prune_convert_cache()
        self.assertEqual(sorted(os.listdir(transcode.CONVERT_DIR)),
                         ["a.mp4", "b.mp4", "c.mp4"])

    def test_a_cache_under_the_limit_is_left_alone(self):
        transcode.CONVERT_CACHE_LIMIT = 10000
        self.make("a.mp4", 200, 1)
        transcode.prune_convert_cache()
        self.assertEqual(os.listdir(transcode.CONVERT_DIR), ["a.mp4"])

    def test_a_folder_that_is_not_there_is_not_an_error(self):
        transcode.CONVERT_DIR = os.path.join(self.root, "gone")
        transcode.prune_convert_cache()           # must simply return

    def test_pruning_stops_as_soon_as_it_is_under_the_limit(self):
        transcode.CONVERT_CACHE_LIMIT = 250
        for i in range(6):
            self.make("%d.mp4" % i, 100, 1000 + i)
        transcode.prune_convert_cache()
        # three oldest go, which is enough; the rest are left
        self.assertEqual(len(os.listdir(transcode.CONVERT_DIR)), 3)


class TargetTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-target-")
        self.saved = transcode.CONVERT_DIR
        transcode.CONVERT_DIR = os.path.join(self.root, "convert")
        self.src = os.path.join(self.root, "clip.mkv")
        with open(self.src, "wb") as f:
            f.write(b"\x00" * 64)

    def tearDown(self):
        transcode.CONVERT_DIR = self.saved
        shutil.rmtree(self.root, ignore_errors=True)

    def test_the_same_file_always_names_the_same_copy(self):
        first = transcode.conversion_target(self.src)
        self.assertEqual(first, transcode.conversion_target(self.src))
        self.assertTrue(first.endswith(".mp4"))
        self.assertTrue(first.startswith(transcode.CONVERT_DIR))
        self.assertIn("clip.mkv", self.src)

    def test_two_files_never_share_a_copy(self):
        other = os.path.join(self.root, "other.mkv")
        with open(other, "wb") as f:
            f.write(b"\x00" * 64)
        self.assertNotEqual(transcode.conversion_target(self.src),
                            transcode.conversion_target(other))

    def test_a_missing_file_has_no_copy(self):
        self.assertIsNone(transcode.conversion_target(
            os.path.join(self.root, "gone.mkv")))

    def test_a_directory_has_a_copy_name_too(self):
        # a directory has a stat, so it gets a name; the caller never asks
        target = transcode.conversion_target(self.root)
        self.assertTrue(target and target.endswith(".mp4"))


class H264EncoderTests(unittest.TestCase):
    def setUp(self):
        self.saved_encoder = transcode.H264_ENCODER
        self.saved_run = transcode.subprocess.run

    def tearDown(self):
        transcode.H264_ENCODER = self.saved_encoder
        transcode.subprocess.run = self.saved_run

    def test_encoder_args_formats(self):
        nvenc = transcode.h264_encoder_args("h264_nvenc")
        self.assertIn("h264_nvenc", nvenc)
        self.assertIn("-cq", nvenc)

        qsv = transcode.h264_encoder_args("h264_qsv")
        self.assertIn("h264_qsv", qsv)
        self.assertIn("nv12", qsv)

        amf = transcode.h264_encoder_args("h264_amf")
        self.assertIn("h264_amf", amf)
        self.assertIn("-quality", amf)

        vt = transcode.h264_encoder_args("h264_videotoolbox")
        self.assertIn("h264_videotoolbox", vt)
        self.assertIn("-q:v", vt)

        x264 = transcode.h264_encoder_args("libx264")
        self.assertIn("libx264", x264)
        self.assertIn("ultrafast", x264)

    def test_convert_command_honors_explicit_encoder(self):
        cmd = transcode.convert_command("clip.mkv", "out.part", "ffmpeg",
                                        encoder="h264_nvenc")
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "h264_nvenc")

    def test_convert_command_honors_h264_encoder_module_state(self):
        transcode.H264_ENCODER = "h264_qsv"
        cmd = transcode.convert_command("clip.mkv", "out.part", "ffmpeg")
        self.assertEqual(cmd[cmd.index("-c:v") + 1], "h264_qsv")

    def test_detect_h264_encoder_prefers_nvenc(self):
        class DummyCompleted:
            def __init__(self, code, out=b""):
                self.returncode = code
                self.stdout = out

        def fake_run(cmd, **kwargs):
            if "-encoders" in cmd:
                return DummyCompleted(0, b"h264_nvenc h264_qsv h264_amf")
            if "h264_nvenc" in cmd:
                return DummyCompleted(0)
            return DummyCompleted(1)

        transcode.subprocess.run = fake_run
        enc = transcode.detect_h264_encoder("ffmpeg")
        self.assertEqual(enc, "h264_nvenc")
        self.assertEqual(transcode.H264_ENCODER, "h264_nvenc")

    def test_detect_h264_encoder_nvenc_fails_qsv_succeeds(self):
        class DummyCompleted:
            def __init__(self, code, out=b""):
                self.returncode = code
                self.stdout = out

        def fake_run(cmd, **kwargs):
            if "-encoders" in cmd:
                return DummyCompleted(0, b"h264_nvenc h264_qsv h264_amf")
            if "h264_nvenc" in cmd:
                return DummyCompleted(1)
            if "h264_qsv" in cmd:
                return DummyCompleted(0)
            return DummyCompleted(1)

        transcode.subprocess.run = fake_run
        enc = transcode.detect_h264_encoder("ffmpeg")
        self.assertEqual(enc, "h264_qsv")
        self.assertEqual(transcode.H264_ENCODER, "h264_qsv")

    def test_detect_h264_encoder_all_gpu_fail_fallback_libx264(self):
        class DummyCompleted:
            def __init__(self, code, out=b""):
                self.returncode = code
                self.stdout = out

        def fake_run(cmd, **kwargs):
            if "-encoders" in cmd:
                return DummyCompleted(0, b"h264_nvenc h264_qsv h264_amf")
            return DummyCompleted(1)

        transcode.subprocess.run = fake_run
        enc = transcode.detect_h264_encoder("ffmpeg")
        self.assertEqual(enc, "libx264")
        self.assertEqual(transcode.H264_ENCODER, "libx264")

    def test_detect_h264_encoder_missing_or_error(self):
        def fake_run(cmd, **kwargs):
            raise OSError("ffmpeg not found")

        transcode.subprocess.run = fake_run
        enc = transcode.detect_h264_encoder("missing_ffmpeg")
        self.assertEqual(enc, "libx264")


class FallbackConversionTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-fallback-")
        self.saved = (transcode.CONVERT_DIR, transcode.probe_codecs,
                      transcode.subprocess.Popen, transcode.CONVERT_LOCK,
                      transcode.H264_ENCODER)
        transcode.CONVERT_DIR = os.path.join(self.root, "convert")
        transcode.probe_codecs = lambda path: ("hevc", "aac")
        self.src = os.path.join(self.root, "clip.mkv")
        with open(self.src, "wb") as f:
            f.write(b"\x00" * 64)
        self.target = transcode.conversion_target(self.src)
        transcode.CONVERT_JOBS.clear()

    def tearDown(self):
        (transcode.CONVERT_DIR, transcode.probe_codecs,
         transcode.subprocess.Popen, transcode.CONVERT_LOCK,
         transcode.H264_ENCODER) = self.saved
        transcode.CONVERT_JOBS.clear()
        shutil.rmtree(self.root, ignore_errors=True)

    def test_gpu_failure_retries_and_succeeds_with_libx264(self):
        calls = []

        class SequentialPopen:
            def __init__(self, cmd, **kwargs):
                self.cmd = cmd
                self.kwargs = kwargs
                calls.append(cmd)

            def communicate(self, timeout=None):
                if "-c:v" in self.cmd and "h264_nvenc" in self.cmd:
                    # NVENC fails
                    return b"", b"NVENC initialization failed"
                # Fallback to libx264 succeeds and writes output
                target = self.cmd[-1]
                with open(target, "wb") as f:
                    f.write(mp4_blob())
                return b"", b""

            @property
            def returncode(self):
                if "-c:v" in self.cmd and "h264_nvenc" in self.cmd:
                    return 1
                return 0

        transcode.subprocess.Popen = SequentialPopen
        transcode.start_conversion(self.src, self.target, "ffmpeg",
                                   encoder="h264_nvenc")
        job = transcode.CONVERT_JOBS.get(self.src)
        if job:
            job["thread"].join(10)

        self.assertEqual(len(calls), 2)
        self.assertIn("h264_nvenc", calls[0])
        self.assertIn("libx264", calls[1])
        self.assertTrue(os.path.isfile(self.target))
        self.assertEqual(job["error"], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
