"""Unit tests for scripts/myftp/server.py: the command line and the process.

main() is what `python serve.py` runs, so the two boundaries it has - the
socket it binds and the loop it serves on - are stubbed here and what is
checked is what it decided: the served folders, the uploads folder, the log,
the port refusal and the console it printed. The last two tests boot the real
process over a real port, which is the one part a stub cannot stand in for.
"""
import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SCRIPTS = os.path.join(REPO, "scripts")
SERVE_PY = os.path.join(SCRIPTS, "serve.py")
sys.path.insert(0, SCRIPTS)
import serve                                    # noqa: E402
from myftp import server as server_module        # noqa: E402
from myftp import state, transcode              # noqa: E402
from myftp.net import lan_addresses, port_in_use  # noqa: E402


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class MainCase(unittest.TestCase):
    """Run main() against a fake server, with a scratch folder and log."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-main-")
        self.log = os.path.join(self.root, "serve-debug.log")
        self.saved = (dict(state.SHARES), dict(state.SHARE_LOOKUP),
                      set(state.HIDDEN_SHARES), state.UPLOAD_ROOT,
                      state.MAX_UPLOAD_SIZE, transcode.H264_ENCODER,
                      server_module.Server, server_module.port_in_use,
                      server_module.lan_addresses,
                      (state.LOG.level, state.LOG.propagate,
                       list(state.LOG.handlers)), sys.argv)
        state.SHARES.clear()
        state.SHARE_LOOKUP.clear()
        state.HIDDEN_SHARES.clear()
        state.UPLOAD_ROOT = None
        state.MAX_UPLOAD_SIZE = None

    def tearDown(self):
        (shares, lookup, hidden, upload_root, max_upload, h264_encoder,
         server, port, lan, (level, propagate, handlers), argv) = self.saved
        state.SHARES.clear(); state.SHARES.update(shares)
        state.SHARE_LOOKUP.clear(); state.SHARE_LOOKUP.update(lookup)
        state.HIDDEN_SHARES.clear(); state.HIDDEN_SHARES.update(hidden)
        state.UPLOAD_ROOT = upload_root
        state.MAX_UPLOAD_SIZE = max_upload
        transcode.H264_ENCODER = h264_encoder
        server_module.Server = server
        server_module.port_in_use = port
        server_module.lan_addresses = lan
        state.LOG.setLevel(level)
        state.LOG.propagate = propagate
        for handler in list(state.LOG.handlers):
            if handler not in handlers:
                state.LOG.removeHandler(handler)
                handler.close()
        sys.argv = argv
        shutil.rmtree(self.root, ignore_errors=True)

    def run_main(self, argv, in_use=False, bind_error=None):
        """Run main(); returns (bound, stdout)."""
        bound = {}

        class FakeServer:
            def __init__(self, address, handler_class, **kwargs):
                bound["address"] = address
                bound["handler"] = handler_class
                bound["kwargs"] = kwargs
                if bind_error is not None:
                    raise bind_error

            def serve_forever(self):
                bound["served"] = True
                raise KeyboardInterrupt

            def server_close(self):
                bound["closed"] = True

        server_module.Server = FakeServer
        server_module.port_in_use = lambda host, port: in_use
        server_module.lan_addresses = lambda port: ["192.168.1.20"]
        sys.argv = ["serve.py"] + argv
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            serve.main()
        return bound, out.getvalue()

    def fails(self, argv, in_use=False, bind_error=None):
        """Run main() expecting it to stop before serving."""
        with self.assertRaises(SystemExit) as caught:
            self.run_main(argv, in_use=in_use, bind_error=bind_error)
        return str(caught.exception)


class ShareArgumentTests(MainCase):
    def share(self, argv):
        _, out = self.run_main(argv)
        return out

    def test_a_named_share(self):
        out = self.share(["--share", "Photos=%s" % self.root, "--log", "none"])
        self.assertEqual(state.SHARE_LOOKUP, {"photos": "Photos",
                                              "__uploads__": "__uploads__"})
        self.assertEqual(state.SHARES["Photos"], os.path.abspath(self.root))
        self.assertIn("  /Photos  ->  %s" % os.path.abspath(self.root), out)
        self.assertIn("http://127.0.0.1:8999/", out)
        self.assertIn("http://192.168.1.20:8999/", out)

    def test_a_folder_given_positionally_is_named_after_itself(self):
        folder = os.path.join(self.root, "My Music")
        os.makedirs(folder)
        out = self.share([folder, "--log", "none"])
        self.assertEqual(list(state.SHARES)[0], "My Music")
        self.assertIn("My Music", out)

    def test_max_upload_size_cli_option(self):
        folder = os.path.join(self.root, "folder")
        os.makedirs(folder)
        self.share([folder, "--max-upload", "1048576", "--log", "none"])
        self.assertEqual(state.MAX_UPLOAD_SIZE, 1048576)

    def test_threads_cli_option(self):
        folder = os.path.join(self.root, "folder")
        os.makedirs(folder)
        bound, _ = self.run_main([folder, "--threads", "32", "--log", "none"])
        self.assertEqual(bound.get("kwargs", {}).get("max_workers"), 32)

    def test_several_shares_are_listed_one_each(self):
        one = os.path.join(self.root, "one")
        two = os.path.join(self.root, "two")
        os.makedirs(one)
        os.makedirs(two)
        _, out = self.run_main(["--share", "One=%s" % one,
                                "--share", "Two=%s" % two, "--log", "none"])
        self.assertIn("  /One  ->  %s" % one, out)
        self.assertIn("  /Two  ->  %s" % two, out)

    def test_a_shares_file(self):
        one = os.path.join(self.root, "one")
        os.makedirs(one)
        path = os.path.join(self.root, "shares.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"One": one}, f)
        self.share(["--shares", path, "--log", "none"])
        self.assertEqual(state.SHARES["One"], one)

    def test_a_shares_file_that_cannot_be_read(self):
        message = self.fails(["--shares",
                              os.path.join(self.root, "gone.json")])
        self.assertIn("could not read", message)

    def test_a_shares_file_that_is_not_a_mapping(self):
        path = os.path.join(self.root, "shares.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(["not", "a", "mapping"], f)
        message = self.fails(["--shares", path])
        self.assertIn("must map names to folder paths", message)

    def test_a_share_without_a_name(self):
        message = self.fails(["--share", "just-a-path"])
        self.assertIn("expects NAME=PATH", message)

    def test_a_share_with_an_empty_part(self):
        for entry in ("=path", "name=", "="):
            message = self.fails(["--share", entry])
            self.assertIn("expects NAME=PATH", message, entry)

    def test_two_names_that_differ_only_by_case(self):
        message = self.fails(["--share", "A=%s" % self.root,
                              "--share", "a=%s" % self.root])
        self.assertIn("unique", message)

    def test_a_path_is_made_absolute(self):
        out = self.share(["--share", "Rel=.", "--log", "none"])
        self.assertEqual(state.SHARES["Rel"], os.path.abspath("."))
        self.assertIn("Press Ctrl+C to stop", out)

    def test_a_missing_folder_is_served_anyway(self):
        # a path that cannot even be created, so the warning really is about
        # the folder and not about a share the makedirs has just made
        blocked = os.path.join(self.root, "a-file", "no")
        with open(os.path.join(self.root, "a-file"), "wb") as f:
            f.write(b"x")
        _, out = self.run_main(["--share", "Gone=%s" % blocked, "--log",
                                "none"])
        self.assertNotIn("warning: could not create the uploads folder", out)
        self.assertIn("warning: /Gone -> %s is not available (missing folder)"
                      % blocked, out)
        self.assertEqual(state.SHARES["Gone"], blocked)


class UploadFolderTests(MainCase):
    def test_the_default_is_a_uploads_folder_inside_the_first_share(self):
        self.run_main(["--share", "Photos=%s" % self.root, "--log", "none"])
        self.assertEqual(state.UPLOAD_ROOT,
                        os.path.join(os.path.abspath(self.root), "UPLOADS"))
        # created lazily on first upload, not at startup
        self.assertFalse(os.path.exists(state.UPLOAD_ROOT))
        # and it is served, silently
        self.assertIn(state.UPLOAD_SHARE_NAME, state.SHARES)
        self.assertIn(state.UPLOAD_SHARE_NAME, state.HIDDEN_SHARES)
        self.assertEqual(state.SHARES[state.UPLOAD_SHARE_NAME],
                         state.UPLOAD_ROOT)

    def test_a_folder_given_with_upload(self):
        uploads = os.path.join(self.root, "drop")
        self.run_main(["--share", "Photos=%s" % self.root, "--log", "none",
                       "--upload", uploads])
        self.assertEqual(state.UPLOAD_ROOT, os.path.abspath(uploads))
        self.assertFalse(os.path.exists(uploads))

    def test_a_folder_that_cannot_be_created_is_only_a_warning(self):
        blocked = os.path.join(self.root, "a-file", "no")
        with open(os.path.join(self.root, "a-file"), "wb") as f:
            f.write(b"x")
        _, out = self.run_main(["--share", "Photos=%s" % self.root,
                                "--log", "none", "--upload", blocked])
        self.assertNotIn("warning: could not create the uploads folder", out)
        self.assertEqual(state.UPLOAD_ROOT, os.path.abspath(blocked))

    def test_the_uploads_folder_of_a_run_with_no_shares(self):
        # --shares with an empty mapping falls back to the current directory
        path = os.path.join(self.root, "empty.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({}, f)
        self.run_main(["--shares", path, "--log", "none"])
        self.assertEqual(state.UPLOAD_ROOT,
                         os.path.join(os.path.abspath("."), "UPLOADS"))

    def test_no_upload_disables_uploads_folder(self):
        self.run_main(["--share", "Photos=%s" % self.root, "--log", "none",
                       "--no-upload"])
        self.assertIsNone(state.UPLOAD_ROOT)
        self.assertNotIn(state.UPLOAD_SHARE_NAME, state.SHARES)
        self.assertFalse(os.path.exists(
            os.path.join(os.path.abspath(self.root), "UPLOADS")))


class BindTests(MainCase):
    def test_the_host_and_port_it_binds(self):
        port = free_port()
        bound, _ = self.run_main(["--share", "P=%s" % self.root, "--log",
                                  "none", "--host", "127.0.0.1",
                                  "--port", str(port)])
        self.assertEqual(bound["address"], ("127.0.0.1", port))
        self.assertIs(bound["handler"], serve.Handler)

    def test_the_default_binds_everything_on_8999(self):
        bound, _ = self.run_main(["--share", "P=%s" % self.root, "--log",
                                  "none"])
        self.assertEqual(bound["address"], ("0.0.0.0", 8999))

    def test_it_refuses_to_start_twice_on_one_port(self):
        message = self.fails(["--share", "P=%s" % self.root, "--log", "none"],
                             in_use=True)
        self.assertIn("already in use", message)

    def test_force_overrides_the_refusal(self):
        bound, out = self.run_main(["--share", "P=%s" % self.root, "--log",
                                    "none", "--force"], in_use=True)
        self.assertTrue(bound.get("served"))
        self.assertIn("Press Ctrl+C", out)

    def test_a_port_that_cannot_be_bound(self):
        message = self.fails(["--share", "P=%s" % self.root, "--log", "none"],
                             bind_error=OSError("address in use"))
        self.assertIn("could not bind", message)

    def test_a_stopped_server_closes_its_socket(self):
        bound, out = self.run_main(["--share", "P=%s" % self.root, "--log",
                                    "none"])
        self.assertTrue(bound.get("closed"))
        self.assertIn("Stopped.", out)


class LogArgumentTests(MainCase):
    def test_a_log_file_is_opened_and_written_to(self):
        self.run_main(["--share", "P=%s" % self.root, "--log", self.log])
        self.assertTrue(os.path.isfile(self.log))
        with open(self.log, "r", encoding="utf-8") as f:
            text = f.read()
        self.assertIn("Started serving", text)
        self.assertIn("Stopped by user", text)

    def test_the_log_file_it_chose_is_printed(self):
        _, out = self.run_main(["--share", "P=%s" % self.root, "--log",
                                self.log])
        self.assertIn("Debug log: %s" % self.log, out)

    def test_none_means_no_log_at_all(self):
        _, out = self.run_main(["--share", "P=%s" % self.root, "--log", "none"])
        self.assertFalse(os.path.isfile(self.log))
        self.assertEqual(state.LOG.handlers, [])
        self.assertNotIn("Debug log", out)

    def test_a_log_file_that_cannot_be_opened_falls_back(self):
        blocked = os.path.join(self.root, "a-file", "serve.log")
        with open(os.path.join(self.root, "a-file"), "wb") as f:
            f.write(b"x")
        _, out = self.run_main(["--share", "P=%s" % self.root, "--log",
                                blocked])
        # the temp dir is always there, so the server still logs somewhere
        self.assertTrue(state.LOG.handlers)


class LanAddressTests(unittest.TestCase):
    def test_a_port_nobody_listens_on(self):
        self.assertFalse(port_in_use("127.0.0.1", free_port()))

    def test_a_port_that_is_listened_on(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        try:
            self.assertTrue(port_in_use("127.0.0.1", server.getsockname()[1]))
        finally:
            server.close()

    def test_the_addresses_this_machine_answers_on(self):
        addrs = lan_addresses(8999)
        self.assertIsInstance(addrs, list)
        for addr in addrs:
            self.assertIsInstance(addr, str)
            self.assertFalse(addr.startswith("127."), addr)

    def test_an_address_is_never_listed_twice(self):
        addrs = lan_addresses(8999)
        self.assertEqual(len(addrs), len(set(addrs)))


class ServerErrorTests(unittest.TestCase):
    """An unhandled error is logged, never taken for a crash of the loop."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-srverr-")
        self.log = os.path.join(self.root, "serve-debug.log")
        state.setup_logging(self.log)

    def tearDown(self):
        for handler in list(state.LOG.handlers):
            state.LOG.removeHandler(handler)
            handler.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def read(self):
        with open(self.log, "r", encoding="utf-8") as f:
            return f.read()

    def test_an_error_from_a_request_reaches_the_log(self):
        server = server_module.Server.__new__(server_module.Server)
        try:
            raise ValueError("a connection broke")
        except ValueError:
            server.handle_error(None, ("127.0.0.1", 5001))
        text = self.read()
        self.assertIn("Unhandled server error from", text)
        self.assertIn("127.0.0.1", text)
        self.assertIn("ValueError: a connection broke", text)

    def test_no_log_file_means_no_output(self):
        for handler in list(state.LOG.handlers):
            state.LOG.removeHandler(handler)
            handler.close()
        server = server_module.Server.__new__(server_module.Server)
        server.handle_error(None, ("127.0.0.1", 5002))   # must do nothing
        self.assertEqual(self.read(), "")


def fetch(url, timeout=30):
    with urllib.request.urlopen(url, timeout=timeout) as res:
        return res.status, res.read()


class BootTests(unittest.TestCase):
    """The real process, over a real port: what a stub cannot stand in for."""

    def boot(self, argv):
        proc = subprocess.Popen(
            [sys.executable, "-u", SERVE_PY] + argv,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return proc

    def stop(self, proc):
        proc.terminate()
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:              # pragma: no cover
            proc.kill()
            proc.wait(timeout=30)

    def wait_until_listening(self, proc, port):
        """Poll the port with bare connects until the subprocess binds.

        Polling with connect_ex (instead of full HTTP fetches with a 10s
        timeout) keeps this fast even when the subprocess is slow to
        start - on macOS CI a spawned serve.py can take tens of seconds
        to answer its first request for environment reasons alone.
        """
        deadline = time.time() + 90
        while time.time() < deadline:
            if proc.poll() is not None:
                return False
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.25)
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    return True
            time.sleep(0.1)
        return False

    def fetch_when_ready(self, url):
        """Fetch, retrying briefly: answering can lag the listen socket."""
        last_error = None
        for _ in range(50):
            try:
                return fetch(url, 30)
            except Exception as err:
                last_error = err
                time.sleep(0.2)
        raise last_error

    def test_server_starts_and_answers(self):
        root = tempfile.mkdtemp(prefix="myftp-boot-")
        port = free_port()
        with open(os.path.join(root, "note.txt"), "wb") as f:
            f.write(b"hello")
        # bound to every address (the default), as a phone would see it
        proc = self.boot(["--share", "Stuff=%s" % root, "--port", str(port),
                          "--log", "none"])
        try:
            url = "http://127.0.0.1:%d/" % port
            self.assertTrue(self.wait_until_listening(proc, port),
                            "the server never started listening")
            status, body = self.fetch_when_ready(url)
            self.assertEqual(status, 200)
            self.assertIn("/Stuff", body.decode("utf-8"))
            status, body = fetch(url + "Stuff/note.txt?raw=1", 30)
            self.assertEqual(status, 200)
            self.assertEqual(body, b"hello")
        finally:
            self.stop(proc)

    def test_a_second_server_on_the_same_port_refuses(self):
        root = tempfile.mkdtemp(prefix="myftp-boot2-")
        port = free_port()
        first = self.boot(["--share", "Stuff=%s" % root, "--port", str(port),
                           "--log", "none"])
        try:
            # wait until the first one is really listening
            self.assertTrue(self.wait_until_listening(first, port))
            second = self.boot(["--share", "Stuff=%s" % root, "--port",
                                str(port), "--log",
                                "none"])
            try:
                out, _ = second.communicate(timeout=60)
            finally:
                if second.poll() is None:
                    self.stop(second)
            self.assertNotEqual(second.returncode, 0)
            self.assertIn("already in use", out)
        finally:
            self.stop(first)
        shutil.rmtree(root, ignore_errors=True)

    def test_a_default_run_serves_the_working_directory(self):
        root = tempfile.mkdtemp(prefix="myftp-boot3-")
        port = free_port()
        with open(os.path.join(root, "a.txt"), "wb") as f:
            f.write(b"hi")
        proc = subprocess.Popen(
            [sys.executable, "-u", SERVE_PY, "--port", str(port),
             "--log", "none"],
            cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True)
        try:
            name = os.path.basename(root)
            self.assertTrue(self.wait_until_listening(proc, port),
                            "the server never started listening")
            status, body = self.fetch_when_ready(
                "http://127.0.0.1:%d/" % port)
            self.assertEqual(status, 200)
            self.assertIn(name, body.decode("utf-8"))
            # the uploads folder is created lazily on the first upload
            self.assertFalse(os.path.exists(os.path.join(root, "UPLOADS")))
        finally:
            self.stop(proc)
        shutil.rmtree(root, ignore_errors=True)


class ServerBoundingTests(unittest.TestCase):
    def test_server_bounds_concurrent_threads_with_semaphore(self):
        s = server_module.Server(("127.0.0.1", 0), serve.Handler, max_workers=2)
        self.assertEqual(s.max_workers, 2)
        self.assertTrue(s._thread_semaphore.acquire())
        self.assertTrue(s._thread_semaphore.acquire())
        self.assertFalse(s._thread_semaphore.acquire(blocking=False))
        s._thread_semaphore.release()
        self.assertTrue(s._thread_semaphore.acquire(blocking=False))
        s._thread_semaphore.release()
        s._thread_semaphore.release()
        s.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
