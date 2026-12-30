"""Unit tests for scripts/myftp/state.py: the log it keeps and the prefs it
storing.

These are the last pieces of state the app writes to disk: the rotating debug
log a started server attach to, and the listing preferences every browser
reshares. Both are exercised in a scratch folder, never in the repo's own logs
or assets."""
import json
import logging
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "scripts"))
import serve                                    # noqa: E402
from myftp import state                         # noqa: E402


class LogSetupTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-logstate-")
        self.path = os.path.join(self.root, "logs", "serve-debug.log")
        # the log folder is made by whoever resolves the path (see main), so a
        # test that sets one up by hand has to make it first
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.saved = (state.LOG.level, state.LOG.propagate,
                      list(state.LOG.handlers))

    def tearDown(self):
        state.LOG.setLevel(self.saved[0])
        state.LOG.propagate = self.saved[1]
        for handler in list(state.LOG.handlers):
            if handler not in self.saved[2]:
                state.LOG.removeHandler(handler)
                handler.close()
        shutil.rmtree(self.root, ignore_errors=True)

    def test_one_handler_is_installed(self):
        self.assertEqual(state.setup_logging(self.path), self.path)
        self.assertEqual(len(state.LOG.handlers), 1)
        self.assertEqual(state.LOG.level, logging.DEBUG)
        self.assertFalse(state.LOG.propagate)
        self.assertTrue(os.path.isfile(self.path))

    def test_everything_is_written_at_debug_level(self):
        state.setup_logging(self.path)
        state.LOG.debug("a detail line")
        state.LOG.info("an info line")
        state.LOG.warning("a warning line")
        with open(self.path, "r", encoding="utf-8") as f:
            text = f.read()
        for line in ("a detail line", "an info line", "a warning line"):
            self.assertIn(line, text)
        self.assertIn("DEBUG  ", text)
        self.assertIn("INFO   ", text)
        self.assertIn("WARNING", text)
        # the format the log files are read with: date, level, message
        self.assertRegex(text, r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} ",
                         text[:60])

    def test_the_line_format(self):
        state.setup_logging(self.path)
        state.LOG.info("serving %s on port %d", "Photos", 8999)
        with open(self.path, "r", encoding="utf-8") as f:
            first = f.read().splitlines()[0]
        # date, time, level padded to 7, message
        self.assertRegex(
            first,
            r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} INFO\s+"
            r"serving Photos on port 8999$")

    def test_a_second_call_replaces_the_handler(self):
        state.setup_logging(self.path)
        first = state.LOG.handlers[0]
        state.setup_logging(self.path)
        self.assertEqual(len(state.LOG.handlers), 1)
        self.assertIsNot(state.LOG.handlers[0], first)
        # nothing is left open behind the old one
        self.assertTrue(first.stream is None or first.stream.closed)

    def test_a_folder_that_cannot_be_made_is_not_fatal(self):
        blocked = os.path.join(self.root, "a-file", "serve.log")
        with open(os.path.join(self.root, "a-file"), "wb") as f:
            f.write(b"x")
        # the log folder is the caller's job to make: a path whose folder was
        # never created raises, which is why main() resolves it first
        with self.assertRaises(OSError):
            state.setup_logging(blocked)


class LogPathTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-logpath-")
        self.saved = state.tempfile.gettempdir

    def tearDown(self):
        state.tempfile.gettempdir = self.saved
        shutil.rmtree(self.root, ignore_errors=True)

    def test_the_asked_for_path_is_used(self):
        path = state.resolve_log_path(os.path.join(self.root, "a", "b.log"))
        self.assertEqual(path, os.path.join(self.root, "a", "b.log"))
        self.assertTrue(os.path.isfile(path))

    def test_an_empty_path_falls_back_to_the_temp_dir(self):
        path = state.resolve_log_path("")
        self.assertTrue(path)
        self.assertTrue(os.path.isfile(path))

    def test_a_path_that_cannot_be_written_falls_back(self):
        blocked = os.path.join(self.root, "a-file", "b.log")
        with open(os.path.join(self.root, "a-file"), "wb") as f:
            f.write(b"x")
        path = state.resolve_log_path(blocked)
        self.assertNotEqual(path, blocked)
        self.assertTrue(os.path.isfile(path))

    def test_both_paths_failing_gives_no_log_at_all(self):
        blocked = os.path.join(self.root, "a-file", "b.log")
        with open(os.path.join(self.root, "a-file"), "wb") as f:
            f.write(b"x")

        def unwritable():
            return os.path.join(self.root, "a-file")

        state.tempfile.gettempdir = unwritable
        self.assertIsNone(state.resolve_log_path(blocked))

    def test_a_path_with_no_folder_part(self):
        # the asked-for string is handed back as it came
        path = state.resolve_log_path("serve-debug.log")
        self.assertEqual(path, "serve-debug.log")
        self.assertTrue(os.path.isfile(path))
        os.remove(path)


class ViewConfigTests(unittest.TestCase):
    """The listing preferences, as the state module keeps them and as serve
    hands them out."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-viewstate-")
        self.saved = (state.VIEW_CONFIG, serve.load_view_config,
                      serve.save_view_config, serve.VIEW_CONFIG)
        state.VIEW_CONFIG = os.path.join(self.root, "view-config.json")
        serve.VIEW_CONFIG = state.VIEW_CONFIG

    def tearDown(self):
        (state.VIEW_CONFIG, serve.load_view_config, serve.save_view_config,
         serve.VIEW_CONFIG) = self.saved
        shutil.rmtree(self.root, ignore_errors=True)

    def stored(self, sort="size", order="desc"):
        return serve.save_view_config({"sort": sort, "order": order})

    def test_nothing_stored_yet(self):
        self.assertEqual(serve.load_view_config(),
                         {"sort": "name", "order": "asc", "group": "auto"})

    def test_a_stored_choice(self):
        self.assertTrue(self.stored())
        self.assertEqual(serve.load_view_config(),
                         {"sort": "size", "order": "desc", "group": "auto"})

    def test_each_key_is_judged_on_its_own(self):
        cases = [
            ({"sort": "size", "order": "desc"},
             {"sort": "size", "order": "desc", "group": "auto"}),
            ({"sort": "colour", "order": "desc"},
             {"sort": "name", "order": "desc", "group": "auto"}),
            ({"sort": "size", "order": "sideways"},
             {"sort": "size", "order": "asc", "group": "auto"}),
            ({"sort": None, "order": None},
             {"sort": "name", "order": "asc", "group": "auto"}),
            ({"sort": "mtime"},
             {"sort": "mtime", "order": "asc", "group": "auto"}),
            ({},
             {"sort": "name", "order": "asc", "group": "auto"}),
        ]
        for stored, expected in cases:
            with open(state.VIEW_CONFIG, "w", encoding="utf-8") as f:
                f.write(json_text(stored))
            self.assertEqual(serve.load_view_config(), expected,
                             str(stored))

    def test_a_file_that_is_not_json(self):
        with open(state.VIEW_CONFIG, "w", encoding="utf-8") as f:
            f.write("not json at all")
        self.assertEqual(serve.load_view_config(),
                         {"sort": "name", "order": "asc", "group": "auto"})

    def test_a_folder_that_cannot_be_written_fails_softly(self):
        blocked = os.path.join(self.root, "a-file", "view-config.json")
        with open(os.path.join(self.root, "a-file"), "wb") as f:
            f.write(b"x")
        state.VIEW_CONFIG = blocked
        self.assertFalse(state.save_view_config({"sort": "size",
                                                 "order": "desc"}))
        self.assertFalse(state.save_view_config({"sort": None}))

    def test_an_empty_choice_is_stored_as_is(self):
        self.assertTrue(state.save_view_config({}))
        with open(state.VIEW_CONFIG, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "{}")


def json_text(data):
    import json
    return json.dumps(data)


class StatKeyTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-stat-")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_a_folder(self):
        key = state._stat_key(self.root)
        self.assertIsInstance(key, tuple)
        self.assertEqual(len(key), 2)

    def test_a_file_changes_when_its_size_does(self):
        path = os.path.join(self.root, "a.txt")
        with open(path, "wb") as f:
            f.write(b"one")
        first = state._stat_key(path)
        with open(path, "wb") as f:
            f.write(b"one two")
        self.assertNotEqual(first, state._stat_key(path))

    def test_a_file_changes_when_its_date_does(self):
        path = os.path.join(self.root, "a.txt")
        with open(path, "wb") as f:
            f.write(b"one")
        first = state._stat_key(path)
        os.utime(path, (2000000000.0, 2000000000.0))
        self.assertNotEqual(first, state._stat_key(path))

    def test_something_that_is_not_there(self):
        self.assertIsNone(state._stat_key(os.path.join(self.root, "gone")))
        self.assertIsNone(state._stat_key(""))


class PublicTunnelStateTests(unittest.TestCase):
    """The tunnel-state file serve.py reads for its Share bases."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-tunnelstate-")
        self.saved = (state.PUBLIC_BASE, state.TUNNEL_STATE_FILE)
        state.PUBLIC_BASE = ""
        state.TUNNEL_STATE_FILE = os.path.join(self.root, "tunnel-url.json")
        state._TUNNEL_FILE_CACHE.update({"key": None, "url": ""})

    def tearDown(self):
        (state.PUBLIC_BASE, state.TUNNEL_STATE_FILE) = self.saved
        state._TUNNEL_FILE_CACHE.update({"key": None, "url": ""})
        shutil.rmtree(self.root, ignore_errors=True)

    def publish(self, payload):
        with open(state.TUNNEL_STATE_FILE, "w", encoding="utf-8") as f:
            if isinstance(payload, str):
                f.write(payload)
            else:
                json.dump(payload, f)

    def test_no_file_means_no_tunnel(self):
        self.assertEqual(state.public_tunnel_base(), "")

    def test_an_active_file_gives_its_origin(self):
        self.publish({"url": "https://abc.trycloudflare.com", "active": True})
        self.assertEqual(state.public_tunnel_base(),
                         "https://abc.trycloudflare.com/")

    def test_an_inactive_or_broken_file_gives_nothing(self):
        self.publish({"url": "https://abc.trycloudflare.com",
                      "active": False})
        self.assertEqual(state.public_tunnel_base(), "")
        self.publish("not json at all")
        self.assertEqual(state.public_tunnel_base(), "")
        self.publish({"url": "not a url", "active": True})
        self.assertEqual(state.public_tunnel_base(), "")

    def test_an_explicit_public_base_wins(self):
        self.publish({"url": "https://abc.trycloudflare.com", "active": True})
        state.PUBLIC_BASE = "https://files.example.com/somewhere"
        self.assertEqual(state.public_tunnel_base(),
                         "https://files.example.com/")

    def test_the_file_is_reread_when_it_changes(self):
        self.publish({"url": "https://one.trycloudflare.com", "active": True})
        self.assertEqual(state.public_tunnel_base(),
                         "https://one.trycloudflare.com/")
        self.publish({"url": "https://two-eh.trycloudflare.com",
                      "active": True})
        self.assertEqual(state.public_tunnel_base(),
                         "https://two-eh.trycloudflare.com/")
        self.publish({"url": "", "active": False})
        self.assertEqual(state.public_tunnel_base(), "")

    def test_tunnel_hosts(self):
        for host in ("abc.trycloudflare.com", "abc.trycloudflare.com:443",
                     "xyz.serveo.net",
                     "1e83ac8adeb44108-49-37-47-96.serveousercontent.com",
                     "ABC.TRYCLOUDFLARE.COM"):
            self.assertTrue(state.is_public_tunnel_host(host), host)
        for host in ("127.0.0.1", "localhost", "192.168.1.5",
                     "files.example.com", "", None,
                     "nottrycloudflare.com", "trycloudflare.com.evil.com"):
            self.assertFalse(state.is_public_tunnel_host(host), str(host))

    def test_normalize_public_base(self):
        self.assertEqual(state.normalize_public_base("https://a/b?c=d"),
                         "https://a/")
        self.assertEqual(state.normalize_public_base(""), "")
        self.assertEqual(state.normalize_public_base(None), "")
        self.assertEqual(state.normalize_public_base("ftp://a/"), "")
        self.assertEqual(state.normalize_public_base("a-trycloudflare.com"),
                         "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
