"""Unit tests for tray.pyw, the Windows tray app.

tray.pyw imports a Qt binding at module level, so a fake one is installed
before it is loaded: that keeps the pure logic - the config, the folder names,
the startup shortcut and the server control state - testable on any machine,
without a display and without PySide6 being installed at all.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
TRAY_PATH = os.path.join(REPO, "tray.pyw")

FAKE_BINDING = "PySide6"


class _AnyMeta(type):
    """Any attribute the code reaches for is a value it can call or ignore."""

    def __getattr__(cls, name):
        return _ANY


def _any(name):
    """A stand-in widget class: instantiable, every method a no-op."""
    return _AnyMeta(name, (), {
        "__init__": lambda self, *args, **kwargs: None,
        "__getattr__": lambda self, attr: _ANY_METHOD,
    })


def _ANY(*args, **kwargs):
    return None


_ANY.connect = _ANY
_ANY.timeout = _ANY
_ANY_METHOD = _ANY


def install_fake_qt():
    """Put a working-enough Qt binding in sys.modules for load_qt() to find."""
    if "PySide6.QtWidgets" in sys.modules:
        return
    qt_core = types.ModuleType("PySide6.QtCore")
    qt_gui = types.ModuleType("PySide6.QtGui")
    qt_widgets = types.ModuleType("PySide6.QtWidgets")

    class Qt:
        transparent = "transparent"
        NoPen = "nopen"
        AlignCenter = "aligncenter"
        Antialiasing = "antialias"

    class QUrl:
        def __init__(self, url=""):
            self.url = url

        @staticmethod
        def fromLocalFile(path):
            return QUrl("file://" + path)

    class QSystemTrayIcon(_any("QSystemTrayIcon")):
        Trigger = "trigger"
        DoubleClick = "doubleclick"
        Information = "information"
        Warning = "warning"

    class QDialog(_any("QDialog")):
        Accepted = "accepted"
        Rejected = "rejected"

    class QDialogButtonBox(_any("QDialogButtonBox")):
        Ok = "ok"
        Cancel = "cancel"

    qt_core.Qt = Qt
    qt_core.QUrl = QUrl
    qt_core.QTimer = _any("QTimer")
    qt_gui.QAction = _any("QAction")
    qt_gui.QColor = _any("QColor")
    qt_gui.QIcon = _any("QIcon")
    qt_gui.QPainter = _any("QPainter")
    qt_gui.QPixmap = _any("QPixmap")
    qt_gui.QFont = _any("QFont")
    qt_widgets.QSystemTrayIcon = QSystemTrayIcon
    qt_widgets.QDialog = QDialog
    qt_widgets.QDialogButtonBox = QDialogButtonBox
    for name in ("QApplication", "QCheckBox", "QComboBox", "QFileDialog",
                 "QFormLayout", "QHBoxLayout", "QLabel", "QLineEdit", "QMenu",
                 "QMessageBox", "QProgressBar", "QPushButton", "QScrollArea",
                 "QSizePolicy", "QSpinBox", "QVBoxLayout", "QWidget", "QFrame"):
        setattr(qt_widgets, name, _any(name))

    binding = types.ModuleType(FAKE_BINDING)
    binding.QtWidgets = qt_widgets
    binding.QtCore = qt_core
    binding.QtGui = qt_gui
    sys.modules[FAKE_BINDING] = binding
    sys.modules[FAKE_BINDING + ".QtWidgets"] = qt_widgets
    sys.modules[FAKE_BINDING + ".QtCore"] = qt_core
    sys.modules[FAKE_BINDING + ".QtGui"] = qt_gui


class FakeProc:
    """A server process the tray app can start, wait on and kill."""

    def __init__(self, running=True, kill=False):
        self.running = running
        self.kill_needed = kill
        self.terminated = False
        self.killed = False
        self.waits = []

    def poll(self):
        return None if self.running else 1

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        self.waits.append(timeout)
        if self.kill_needed and not self.killed:
            raise subprocess.TimeoutExpired(cmd="serve.py", timeout=timeout)
        self.running = False
        return 0

    def kill(self):
        self.killed = True
        self.running = False


def load_tray():
    """Load tray.pyw with the fake binding in place."""
    install_fake_qt()
    loader = importlib.machinery.SourceFileLoader("tray", TRAY_PATH)
    spec = importlib.util.spec_from_file_location("tray", TRAY_PATH,
                                                  loader=loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules["tray"] = module
    loader.exec_module(module)
    return module


tray = load_tray()

# log_error() writes into the repo's logs/ folder, which no test should ever
# touch; the messages are recorded here instead so the tests can read them
tray_errors = []
tray.log_error = lambda message, *args: tray_errors.append(message % args
                                                          if args else message)
# Keep tests isolated from the user's real tray-config.json
_test_cfg_dir = tempfile.mkdtemp(prefix="myftp-tray-test-")
tray.CONFIG_PATH = os.path.join(_test_cfg_dir, "tray-config.json")
tray.TUNNEL_STATE_FILE = os.path.join(_test_cfg_dir, "tunnel-url.json")


class FakeEdit:
    def __init__(self, text=""):
        self._text = text

    def text(self):
        return self._text

    def setText(self, value):
        self._text = value

    def setStyleSheet(self, value):
        pass

    def setFocus(self):
        pass


class FakeSpin:
    def __init__(self, value):
        self._value = value

    def value(self):
        return self._value


class FakeCheck:
    def __init__(self, checked):
        self._checked = checked

    def isChecked(self):
        return self._checked


def app(config=None):
    """A TrayApp with only its state, no Qt object behind it."""
    instance = tray.TrayApp.__new__(tray.TrayApp)
    defaults = {"shares": [], "port": 8999, "host": "0.0.0.0"}
    if config:
        defaults.update(config)
    instance.config = defaults
    instance.proc = None
    instance.tunnel_proc = None
    instance.tunnel_dialog = None
    instance._tunnel_lock = tray.threading.Lock()
    instance._tunnel_gen = 0
    instance._tunnel_thread = None
    instance.tunnel_provider = "cloudflare"
    instance.tunnel_state = "idle"
    instance.tunnel_progress = 0
    instance.tunnel_url = ""
    instance.tunnel_error = ""
    instance.tunnel_note = ""
    instance._last_running = False
    instance._last_tunnel_running = False
    instance.act_stop = types.SimpleNamespace(
        setEnabled=lambda value: None)
    instance.act_tunnel = types.SimpleNamespace(
        setText=lambda value: None)
    instance.notified = []
    instance.notify = lambda text, warning=False: instance.notified.append(
        (text, warning))
    return instance


class NormalizeSharesTests(unittest.TestCase):
    def test_a_plain_list_of_shares(self):
        self.assertEqual(
            tray.normalize_shares([{"name": "Games", "path": "D:\\Games"}]),
            [{"name": "Games", "path": "D:\\Games"}])

    def test_whitespace_and_quotes_are_stripped(self):
        self.assertEqual(
            tray.normalize_shares([{"name": " Games ", "path": '  "D:\\G" '}]),
            [{"name": "Games", "path": "D:\\G"}])

    def test_a_name_comes_from_the_path_when_missing(self):
        self.assertEqual(
            tray.normalize_shares([{"path": "D:\\Music\\Hindi"}]),
            [{"name": "Hindi", "path": "D:\\Music\\Hindi"}])

    def test_a_drive_root_gets_a_plain_name(self):
        self.assertEqual(
            tray.normalize_shares([{"path": "D:\\"}]),
            [{"name": "folder", "path": "D:\\"}])

    def test_trailing_separators_do_not_break_the_name(self):
        self.assertEqual(
            tray.normalize_shares([{"path": "D:\\Photos\\\\"}]),
            [{"name": "Photos", "path": "D:\\Photos\\\\"}])

    def test_names_are_unique_case_insensitively(self):
        out = tray.normalize_shares([{"name": "Games", "path": "D:\\G"},
                                      {"name": "games", "path": "D:\\g"},
                                      {"name": "GAMES", "path": "D:\\x"}])
        self.assertEqual([s["name"] for s in out], ["Games", "games2", "GAMES3"])

    def test_the_name_of_path_form(self):
        self.assertEqual(
            tray.normalize_shares(["Games=D:\\Games"]),
            [{"name": "Games", "path": "D:\\Games"}])

    def test_a_bare_path_is_a_share_named_after_itself(self):
        self.assertEqual(
            tray.normalize_shares(["D:\\Books"]),
            [{"name": "Books", "path": "D:\\Books"}])

    def test_a_path_holding_an_equals_sign_is_split(self):
        # a bare path string is the old "PATH" form: the first "=" wins, so a
        # path that contains one has to be given as a {name, path} pair (which
        # is what --share produces, and what the preferences dialog writes)
        self.assertEqual(
            tray.normalize_shares(["D:\\weird=name"]),
            [{"name": "D:\\weird", "path": "name"}])
        self.assertEqual(
            tray.normalize_shares([{"name": "Odd", "path": "D:\\weird=name"}]),
            [{"name": "Odd", "path": "D:\\weird=name"}])

    def test_an_empty_path_is_dropped(self):
        self.assertEqual(tray.normalize_shares([{"name": "x", "path": ""},
                                                 {"path": "  "},
                                                 None]), [])

    def test_nothing_at_all(self):
        self.assertEqual(tray.normalize_shares(None), [])
        self.assertEqual(tray.normalize_shares([]), [])

    def test_a_fallback_is_used_only_when_nothing_survived(self):
        fallback = "D:\\Downloads"
        self.assertEqual(
            tray.normalize_shares([], fallback),
            [{"name": "Downloads", "path": fallback}])
        self.assertEqual(
            [s["name"] for s in tray.normalize_shares(
                [{"path": "D:\\Music"}], fallback)],
            ["Music"])
        self.assertEqual(tray.normalize_shares([], None), [])

    def test_a_fallback_to_a_drive_root_is_still_named(self):
        self.assertEqual(
            tray.normalize_shares([], "D:\\"),
            [{"name": "folder", "path": "D:\\"}])


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-tray-")
        self.saved = tray.CONFIG_PATH
        tray.CONFIG_PATH = os.path.join(self.root, "tray-config.json")

    def tearDown(self):
        tray.CONFIG_PATH = self.saved
        shutil.rmtree(self.root, ignore_errors=True)

    def write_config(self, payload):
        with open(tray.CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(payload, f)

    def test_defaults_when_no_file_is_there(self):
        cfg = tray.load_config()
        self.assertEqual(cfg["port"], 8999)
        self.assertEqual(cfg["host"], "0.0.0.0")
        self.assertFalse(cfg["autostart"])
        self.assertFalse(cfg["openOnStart"])
        self.assertEqual(cfg["tunnel_provider"], "cloudflare")
        self.assertFalse(cfg["tunnel_enabled"])
        self.assertTrue(cfg["hide_logs_on_public"])
        self.assertIsNone(cfg["preferences_geometry"])
        self.assertIsNone(cfg["folder"])
        self.assertIsNone(cfg["upload_folder"])
        self.assertEqual(cfg["shares"], [{"name": "Downloads",
                                           "path": tray.DEFAULT_FOLDER}])

    def test_a_missing_config_falls_back_to_the_default_folder(self):
        # the tray has always defaulted to a Downloads folder (D:\Downloads
        # on Windows, ~/Downloads elsewhere), so a fresh install behaves
        # the same way it always has
        cfg = tray.load_config()
        self.assertEqual(cfg["shares"], [{"name": "Downloads",
                                           "path": tray.DEFAULT_FOLDER}])

    def test_stored_values_win(self):
        self.write_config({"port": 9123, "host": "127.0.0.1",
                           "autostart": True, "openOnStart": True,
                           "upload_folder": "D:\\Up",
                           "tunnel_provider": "serveo",
                           "tunnel_enabled": True,
                           "hide_logs_on_public": False,
                           "preferences_geometry": {
                               "x": 40, "y": 50, "width": 800, "height": 640}})
        cfg = tray.load_config()
        self.assertEqual(cfg["port"], 9123)
        self.assertEqual(cfg["host"], "127.0.0.1")
        self.assertTrue(cfg["autostart"])
        self.assertTrue(cfg["openOnStart"])
        self.assertEqual(cfg["upload_folder"], "D:\\Up")
        self.assertEqual(cfg["tunnel_provider"], "serveo")
        self.assertTrue(cfg["tunnel_enabled"])
        self.assertFalse(cfg["hide_logs_on_public"])
        self.assertEqual(cfg["preferences_geometry"],
                         {"x": 40, "y": 50, "width": 800, "height": 640})

    def test_bad_tunnel_and_geometry_values_fall_back(self):
        self.write_config({"tunnel_provider": "carrier-pigeon",
                           "preferences_geometry": {"x": "gone"}})
        cfg = tray.load_config()
        self.assertEqual(cfg["tunnel_provider"], "cloudflare")
        self.assertIsNone(cfg["preferences_geometry"])

    def test_a_null_value_does_not_clobber_the_default(self):
        self.write_config({"port": None, "host": None})
        cfg = tray.load_config()
        self.assertEqual(cfg["port"], 8999)
        self.assertEqual(cfg["host"], "0.0.0.0")

    def test_a_broken_file_falls_back_to_defaults(self):
        with open(tray.CONFIG_PATH, "w", encoding="utf-8") as f:
            f.write("{not json at all")
        self.assertEqual(tray.load_config()["port"], 8999)

    def test_an_unknown_key_is_ignored(self):
        self.write_config({"port": 9000, "nonsense": {"deep": 1}})
        self.assertEqual(tray.load_config()["port"], 9000)
        self.assertNotIn("nonsense", tray.load_config())

    def test_shares_are_normalized_on_the_way_in(self):
        self.write_config({"shares": [{"path": "D:\\Photos"},
                                       "Docs=D:\\Docs"]})
        self.assertEqual(tray.load_config()["shares"],
                         [{"name": "Photos", "path": "D:\\Photos"},
                          {"name": "Docs", "path": "D:\\Docs"}])

    def test_a_port_that_is_not_a_number_falls_back(self):
        self.write_config({"port": "not a port"})
        self.assertEqual(tray.load_config()["port"], 8999)

    def test_a_port_given_as_a_string_is_kept(self):
        self.write_config({"port": "8080"})
        self.assertEqual(tray.load_config()["port"], 8080)

    def test_save_round_trips(self):
        cfg = {"shares": [{"name": "G", "path": "D:\\G"}], "port": 7000,
               "upload_folder": "", "autostart": False}
        self.assertTrue(tray.save_config(cfg))
        with open(tray.CONFIG_PATH, "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["port"], 7000)

    def test_a_save_to_an_unreachable_place_fails_softly(self):
        tray.CONFIG_PATH = os.path.join(self.root, "a-directory")
        os.makedirs(tray.CONFIG_PATH)
        self.assertFalse(tray.save_config({"port": 1}))


class UploadFolderTests(unittest.TestCase):
    def test_it_defaults_to_the_first_share(self):
        cfg = {"shares": [{"path": "D:\\Music"},
                          {"path": "D:\\Other"}]}
        self.assertEqual(tray.default_upload_folder(cfg),
                         os.path.join("D:\\Music", "UPLOADS"))

    def test_a_trailing_separator_does_not_break_it(self):
        self.assertEqual(tray.default_upload_folder(
            {"shares": [{"path": "D:\\Music\\"}]}),
            os.path.join("D:\\Music", "UPLOADS"))

    def test_no_shares_no_uploads_folder(self):
        self.assertIsNone(tray.default_upload_folder({"shares": []}))
        self.assertIsNone(tray.default_upload_folder({}))

    def test_a_blank_share_path_is_skipped(self):
        cfg = {"shares": [{"path": ""}, {"path": "D:\\Music"}]}
        self.assertEqual(tray.default_upload_folder(cfg),
                         os.path.join("D:\\Music", "UPLOADS"))

    def test_the_preference_wins(self):
        cfg = {"shares": [{"path": "D:\\Music"}], "upload_folder": "D:\\Drop"}
        self.assertEqual(tray.upload_folder(cfg), "D:\\Drop")

    def test_a_blank_preference_falls_back(self):
        cfg = {"shares": [{"path": "D:\\Music"}], "upload_folder": "   "}
        self.assertEqual(tray.upload_folder(cfg),
                         os.path.join("D:\\Music", "UPLOADS"))
        cfg = {"shares": [{"path": "D:\\Music"}]}
        self.assertEqual(tray.upload_folder(cfg),
                         os.path.join("D:\\Music", "UPLOADS"))


class StartupShortcutTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-lnk-")
        self.saved_appdata = os.environ.get("APPDATA")
        self.saved = (tray.startup_lnk, tray.autostart_path,
                      tray.run_hidden, tray.warn)
        os.environ["APPDATA"] = self.root

    def tearDown(self):
        (tray.startup_lnk, tray.autostart_path,
         tray.run_hidden, tray.warn) = self.saved
        if self.saved_appdata is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = self.saved_appdata
        shutil.rmtree(self.root, ignore_errors=True)

    @unittest.skipUnless(sys.platform == "win32",
                         "the .lnk Startup shortcut is Windows-only")
    def test_it_lives_in_the_startup_folder(self):
        lnk = tray.startup_lnk()
        self.assertTrue(lnk.replace("/", "\\").endswith(
            "Microsoft\\Windows\\Start Menu\\Programs\\Startup"
            "\\my-ftp-tray.lnk"))

    @unittest.skipUnless(sys.platform == "win32",
                         "PowerShell .lnk creation is Windows-only")
    def test_enabling_writes_the_shortcut_through_powershell(self):
        calls = []
        tray.run_hidden = lambda cmd, timeout=60: calls.append((cmd, timeout))
        config = {"shares": [{"name": "Games", "path": "D:\\Games"}],
                  "host": "0.0.0.0", "port": 8999}
        self.assertTrue(tray.set_autostart(True, config))
        self.assertEqual(len(calls), 1)
        cmd, timeout = calls[0]
        self.assertEqual(cmd[:2], ["powershell", "-NoProfile"])
        self.assertEqual(timeout, 60)
        script = cmd[-1]
        self.assertIn("WScript.Shell", script)
        self.assertIn("CreateShortcut", script)
        self.assertIn("my-ftp-tray.lnk", script)
        self.assertIn("--share", script)
        self.assertIn('"Games=D:\\Games"', script)
        self.assertIn("--host 0.0.0.0", script)
        self.assertIn("--port 8999", script)

    def test_disabling_removes_the_file_and_runs_nothing(self):
        lnk = os.path.join(self.root, "my-ftp-tray.lnk")
        tray.autostart_path = lambda: lnk
        with open(lnk, "w", encoding="utf-8") as f:
            f.write("x")
        calls = []
        tray.run_hidden = lambda cmd, timeout=60: calls.append(cmd)
        self.assertTrue(tray.set_autostart(False, {"shares": []}))
        self.assertFalse(os.path.exists(lnk))
        self.assertEqual(calls, [])

    def test_disabling_when_there_is_no_shortcut_is_fine(self):
        lnk = os.path.join(self.root, "my-ftp-tray.lnk")
        tray.autostart_path = lambda: lnk
        calls = []
        tray.run_hidden = lambda cmd, timeout=60: calls.append(cmd)
        self.assertTrue(tray.set_autostart(False, {"shares": []}))
        self.assertEqual(calls, [])

    def test_a_shortcut_that_cannot_be_removed_is_reported(self):
        lnk = os.path.join(self.root, "my-ftp-tray.lnk")
        os.makedirs(lnk)                  # a directory cannot be os.remove'd
        tray.autostart_path = lambda: lnk
        warnings = []
        tray.warn = lambda parent, text, title="my-ftp": warnings.append(text)
        self.assertFalse(tray.set_autostart(False, {"shares": []}))
        self.assertEqual(len(warnings), 1)

    @unittest.skipUnless(sys.platform == "win32",
                         "PowerShell .lnk creation is Windows-only")
    def test_a_failed_powershell_run_is_reported(self):
        tray.warn = lambda parent, text, title="my-ftp": None

        def boom(cmd, timeout=60):
            raise OSError("no powershell")

        tray.run_hidden = boom
        self.assertFalse(tray.set_autostart(
            True, {"shares": [], "host": "0.0.0.0", "port": 8999}))

    @unittest.skipUnless(sys.platform == "win32",
                         "PowerShell .lnk creation is Windows-only")
    def test_every_share_is_passed_on_the_command_line(self):
        script = {}

        def capture(cmd, timeout=60):
            script["cmd"] = cmd[-1]
            return subprocess.CompletedProcess(cmd, 0)

        tray.run_hidden = capture
        tray.set_autostart(True, {"shares": [
            {"name": "A", "path": "D:\\A"}, {"name": "B", "path": "D:\\B"}],
            "host": "0.0.0.0", "port": 1234})
        self.assertIn('"A=D:\\A"', script["cmd"])
        self.assertIn('"B=D:\\B"', script["cmd"])


@unittest.skipIf(sys.platform == "win32",
                 "the .desktop/.plist login item is for Linux/macOS")
class PosixAutostartTests(unittest.TestCase):
    """set_autostart writes a launchd plist (macOS) or an XDG .desktop
    entry (Linux) instead of a Windows shortcut."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-autostart-")
        self.saved = tray.autostart_path
        self.item = os.path.join(self.root, "sub", "my-ftp-tray-item")
        tray.autostart_path = lambda: self.item

    def tearDown(self):
        tray.autostart_path = self.saved
        shutil.rmtree(self.root, ignore_errors=True)

    def test_the_path_matches_the_platform(self):
        tray.autostart_path = self.saved
        path = tray.autostart_path()
        if sys.platform == "darwin":
            self.assertTrue(path.replace(os.sep, "/").endswith(
                "Library/LaunchAgents/com.myftp.tray.plist"), path)
        else:
            self.assertTrue(path.replace(os.sep, "/").endswith(
                "autostart/my-ftp-tray.desktop"), path)

    def test_enabling_writes_the_login_item_with_the_shares(self):
        config = {"shares": [{"name": "Games", "path": "/srv/Games"}],
                  "host": "0.0.0.0", "port": 8999}
        self.assertTrue(tray.set_autostart(True, config))
        with open(self.item, "rb") as f:
            text = f.read().decode("utf-8", "replace")
        self.assertIn("--share", text)
        self.assertIn("Games=/srv/Games", text)
        self.assertIn("--port", text)
        self.assertIn("8999", text)

    def test_disabling_removes_the_login_item(self):
        config = {"shares": [], "host": "0.0.0.0", "port": 8999}
        self.assertTrue(tray.set_autostart(True, config))
        self.assertTrue(os.path.isfile(self.item))
        self.assertTrue(tray.set_autostart(False, config))
        self.assertFalse(os.path.exists(self.item))


class PreferencesValuesTests(unittest.TestCase):
    """The dialog's values(), read back without building any widget."""

    def dialog(self, rows, port=8999, upload="", autostart=False,
               upload_enabled=True, hide_logs=True, disable_upload=False):
        instance = tray.PreferencesDialog.__new__(tray.PreferencesDialog)
        instance.rows = rows
        instance.port_spin = FakeSpin(port)
        instance.upload_edit = FakeEdit(upload)
        instance.upload_enabled_box = FakeCheck(upload_enabled)
        instance.autostart_box = FakeCheck(autostart)
        instance.hide_logs_box = FakeCheck(hide_logs)
        instance.disable_upload_public_box = FakeCheck(disable_upload)
        return instance

    def row(self, name, path, enabled=True):
        # (layout, name edit, path edit, state label, enabled checkbox)
        return (None, FakeEdit(name), FakeEdit(path), None, FakeCheck(enabled))

    def test_a_row_needs_both_a_name_and_a_path(self):
        dialog = self.dialog([self.row("Games", "D:\\G")])
        self.assertEqual(dialog.values(),
                         {"shares": [{"name": "Games", "path": "D:\\G"}],
                          "port": 8999, "upload_folder": "",
                          "upload_enabled": True,
                          "autostart": False,
                          "hide_logs_on_public": True,
                          "disable_upload_on_public": False})

    def test_an_incomplete_row_is_left_out(self):
        dialog = self.dialog([self.row("", "D:\\G"),
                              self.row("Named", "   "),
                              self.row("Both", "D:\\B")])
        self.assertEqual(dialog.values()["shares"],
                         [{"name": "Both", "path": "D:\\B"}])

    def test_fields_are_stripped(self):
        dialog = self.dialog([self.row("  Games  ", "  D:\\G  ")],
                             upload="  D:\\Up  ")
        values = dialog.values()
        self.assertEqual(values["shares"],
                         [{"name": "Games", "path": "D:\\G"}])
        self.assertEqual(values["upload_folder"], "D:\\Up")

    def test_the_rest_of_the_form(self):
        dialog = self.dialog([self.row("G", "D:\\G")], port=7000,
                             upload="D:\\Up", autostart=True,
                             upload_enabled=False, hide_logs=False,
                             disable_upload=True)
        self.assertEqual(dialog.values(),
                         {"shares": [{"name": "G", "path": "D:\\G"}],
                          "port": 7000, "upload_folder": "D:\\Up",
                          "upload_enabled": False,
                          "autostart": True,
                          "hide_logs_on_public": False,
                          "disable_upload_on_public": True})

    def test_disabled_folder_keeps_its_flag(self):
        dialog = self.dialog([
            self.row("G", "D:\\G", enabled=True),
            self.row("H", "D:\\H", enabled=False),
        ])
        self.assertEqual(dialog.values()["shares"], [
            {"name": "G", "path": "D:\\G"},
            {"name": "H", "path": "D:\\H", "enabled": False},
        ])


class FolderNameTests(unittest.TestCase):
    def test_the_folder_own_name(self):
        self.assertEqual(
            tray.PreferencesDialog.folder_name("D:\\Games\\Halo"), "Halo")

    def test_quotes_and_spaces_and_separators(self):
        self.assertEqual(tray.PreferencesDialog.folder_name(
            '  "D:\\Photos"  '), "Photos")
        self.assertEqual(tray.PreferencesDialog.folder_name("D:\\Photos\\\\"),
                         "Photos")

    def test_a_bare_word_stays(self):
        self.assertEqual(tray.PreferencesDialog.folder_name("folder"), "folder")
        self.assertEqual(tray.PreferencesDialog.folder_name(""), "")


class TrayStateTests(unittest.TestCase):
    def test_nothing_running_with_no_process(self):
        self.assertFalse(app().running)

    def test_a_live_process_is_running(self):
        instance = app()
        instance.proc = FakeProc(running=True)
        self.assertTrue(instance.running)

    def test_an_exited_process_is_not(self):
        instance = app()
        instance.proc = FakeProc(running=False)
        self.assertFalse(instance.running)

    def test_the_tooltip_reads_the_state_and_the_port(self):
        instance = app({"shares": [{"name": "Games"}], "port": 8999})
        self.assertIn("my-ftp", instance._tip())
        self.assertIn("8999", instance._tip())
        self.assertIn("Games", instance._tip())
        self.assertIn("stopped", instance._tip())
        instance.proc = FakeProc(running=True)
        self.assertIn("running", instance._tip())

    def test_a_tooltip_with_no_folders(self):
        self.assertIn("(no folders)", app({})._tip())

    def test_no_shares_no_server(self):
        instance = app({"shares": []})
        self.assertFalse(instance.start_server(announce=False))
        self.assertEqual(len(instance.notified), 1)
        self.assertTrue(instance.notified[0][1])

    def test_a_missing_serve_py_is_reported(self):
        instance = app({"shares": [{"name": "G", "path": "D:\\G"}]})
        saved = tray.SERVE_PY
        tray.SERVE_PY = os.path.join(saved, "no-such-serve.py")
        try:
            self.assertFalse(instance.start_server(announce=False))
        finally:
            tray.SERVE_PY = saved
        self.assertTrue(instance.notified[0][1])

    def test_the_command_line_the_server_is_started_with(self):
        instance = app({"shares": [{"name": "Games", "path": "D:\\Games"}],
                        "host": "127.0.0.1", "port": 9123,
                        "upload_folder": "D:\\Up"})
        saved = (tray.subprocess.Popen, tray.SERVE_PY)
        tray.SERVE_PY = __file__          # a file that certainly exists
        started = {}

        def popen(cmd, **kwargs):
            started["cmd"] = cmd
            started["kwargs"] = kwargs
            return FakeProc()

        tray.subprocess.Popen = popen
        try:
            self.assertTrue(instance.start_server(announce=False))
        finally:
            (tray.subprocess.Popen, tray.SERVE_PY) = saved
        cmd = started["cmd"]
        self.assertEqual(cmd[0], sys.executable)
        self.assertEqual(cmd[2], "--share")
        self.assertEqual(cmd[3], "Games=D:\\Games")
        self.assertIn("--upload", cmd)
        self.assertIn("D:\\Up", cmd)
        self.assertIn("--host", cmd)
        self.assertIn("127.0.0.1", cmd)
        self.assertIn("--port", cmd)
        self.assertIn("9123", cmd)

    def test_starting_twice_keeps_the_one_server(self):
        instance = app({"shares": [{"name": "G", "path": "D:\\G"}]})
        instance.proc = FakeProc(running=True)
        saved = (tray.subprocess.Popen, tray.SERVE_PY)
        tray.SERVE_PY = __file__
        calls = []

        def popen(cmd, **kwargs):
            calls.append(cmd)
            return FakeProc()

        tray.subprocess.Popen = popen
        try:
            self.assertTrue(instance.start_server(announce=False))
        finally:
            (tray.subprocess.Popen, tray.SERVE_PY) = saved
        self.assertEqual(calls, [])

    def test_a_start_that_cannot_spawn_is_reported(self):
        instance = app({"shares": [{"name": "G", "path": "D:\\G"}]})
        saved = (tray.subprocess.Popen, tray.SERVE_PY)
        tray.SERVE_PY = __file__

        def popen(cmd, **kwargs):
            raise OSError("no such file")

        tray.subprocess.Popen = popen
        try:
            self.assertFalse(instance.start_server(announce=False))
        finally:
            (tray.subprocess.Popen, tray.SERVE_PY) = saved
        self.assertIsNone(instance.proc)
        self.assertTrue(instance.notified[-1][1])

    def test_stopping_terminates_and_waits(self):
        instance = app()
        proc = FakeProc(running=True)
        instance.proc = proc
        instance._after_state_change = lambda: None
        self.assertTrue(instance.stop_server(announce=False))
        self.assertTrue(proc.terminated)
        self.assertEqual(proc.waits, [5])
        self.assertIsNone(instance.proc)

    def test_stopping_a_stubborn_server_kills_it(self):
        instance = app()
        proc = FakeProc(running=True, kill=True)
        instance.proc = proc
        instance._after_state_change = lambda: None
        self.assertTrue(instance.stop_server(announce=False))
        self.assertTrue(proc.killed)
        self.assertEqual(proc.waits, [5, 5])

    def test_stopping_when_nothing_runs_is_harmless(self):
        instance = app()
        instance._after_state_change = lambda: None
        self.assertTrue(instance.stop_server(announce=False))
        self.assertEqual(instance.notified, [])

    def test_a_terminate_that_fails_does_not_raise(self):
        class Refusing(FakeProc):
            def terminate(self):
                raise OSError("access denied")

        instance = app()
        instance.proc = Refusing(running=True)
        instance._after_state_change = lambda: None
        self.assertTrue(instance.stop_server(announce=False))

    def test_the_port_check_sees_a_free_port(self):
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            free = s.getsockname()[1]
        instance = app({"port": free})
        self.assertFalse(instance.port_busy())

    def test_the_port_check_sees_a_taken_port(self):
        import socket
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        try:
            taken = server.getsockname()[1]
            instance = app({"port": taken})
            self.assertTrue(instance.port_busy())
        finally:
            server.close()

    def test_restarting_relaunches_the_tray_and_stops_the_server(self):
        instance = app({"shares": [{"name": "G", "path": "D:\\G"}],
                        "host": "0.0.0.0", "port": 8999})
        started = {}
        saved = tray.subprocess.Popen

        def popen(cmd, **kwargs):
            started["cmd"] = cmd
            return FakeProc()

        tray.subprocess.Popen = popen
        quit_calls = []
        saved_quit = tray.QApplication
        tray.QApplication = _any("QApplication")
        tray.QApplication.quit = staticmethod(lambda: quit_calls.append(1))
        try:
            instance.restart_app()
        finally:
            tray.subprocess.Popen = saved
            tray.QApplication = saved_quit
        self.assertIn("--port", started["cmd"])
        self.assertIn("8999", started["cmd"])
        self.assertIn("--host", started["cmd"])
        self.assertEqual(quit_calls, [1])

    def test_a_state_change_moves_the_tooltip_and_the_actions(self):
        instance = app()
        tips, others = [], []
        instance.setToolTip = lambda tip: tips.append(tip)
        instance._refresh_actions = lambda: others.append("actions")
        instance._after_state_change()
        self.assertEqual(tips, [instance._tip()])
        self.assertEqual(others, ["actions"])
        self.assertEqual(instance._last_running, False)

    def test_the_actions_follow_the_running_state(self):
        instance = app()
        states = []
        instance.act_stop = types.SimpleNamespace(
            setEnabled=lambda value: states.append(value))
        instance._refresh_actions()
        self.assertEqual(states, [False])
        instance.proc = FakeProc(running=True)
        instance._refresh_actions()
        self.assertEqual(states, [False, True])


class RunHiddenTests(unittest.TestCase):
    def test_it_runs_with_no_window_and_captures_output(self):
        result = tray.run_hidden([sys.executable, "-c", "print('hi')"])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), b"hi")
        self.assertEqual(result.stderr, b"")

    def test_the_timeout_is_honoured(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            tray.run_hidden([sys.executable, "-c",
                             "import time; time.sleep(5)"], timeout=1)


class TunnelTests(unittest.TestCase):
    def test_extract_tunnel_url_finds_trycloudflare_url(self):
        line = "2026-12-02T12:00:00Z INF |  https://hello-world-123.trycloudflare.com  |"
        self.assertEqual(
            tray.extract_tunnel_url(line),
            "https://hello-world-123.trycloudflare.com")
        self.assertIsNone(tray.extract_tunnel_url("INF Starting tunnel"))
        self.assertIsNone(tray.extract_tunnel_url(""))

    def test_extract_tunnel_url_finds_serveo_url(self):
        line = "Forwarding HTTP traffic from https://1e83ac8adeb44108-49-37-47-96.serveousercontent.com"
        self.assertEqual(
            tray.extract_tunnel_url(line, provider="serveo"),
            "https://1e83ac8adeb44108-49-37-47-96.serveousercontent.com")
        self.assertEqual(
            tray.extract_tunnel_url("Forwarding from https://abc.serveo.net", provider="serveo"),
            "https://abc.serveo.net")
        self.assertIsNone(tray.extract_tunnel_url("connecting...", provider="serveo"))

    def test_extract_tunnel_url_finds_tailscale_url(self):
        line = "https://my-pc.tail1234.ts.net/"
        self.assertEqual(
            tray.extract_tunnel_url(line, provider="tailscale"),
            "https://my-pc.tail1234.ts.net")
        line_port = "Available on the internet: https://box.tailab.ts.net:8443/path"
        self.assertEqual(
            tray.extract_tunnel_url(line_port, provider="tailscale"),
            "https://box.tailab.ts.net:8443")
        self.assertEqual(tray.valid_tunnel_provider("tailscale"), "tailscale")
        self.assertEqual(
            tray.extract_tunnel_url(line, provider="tailscale-serve"),
            "https://my-pc.tail1234.ts.net")
        self.assertEqual(tray.valid_tunnel_provider("tailscale-serve"), "tailscale-serve")
        self.assertIsNone(
            tray.extract_tunnel_url("Available on the internet:", provider="tailscale"))

    def test_switch_tunnel_provider_stops_old_and_starts_new(self):
        instance = app()
        instance.setToolTip = lambda _: None
        fake = FakeProc(running=True)
        instance.tunnel_proc = fake
        started = []
        instance.start_tunnel = lambda provider=None: started.append(provider) or True
        instance.switch_tunnel_provider("serveo")
        self.assertTrue(fake.terminated)
        self.assertEqual(instance.tunnel_provider, "serveo")
        self.assertEqual(started, ["serveo"])

    def test_tray_icon_updates_with_public_badge_when_tunnel_active(self):
        instance = app()
        icons = []
        saved_icon_fn = tray.tray_icon
        tray.tray_icon = lambda public=False: icons.append(public) or "icon"
        instance.setIcon = lambda icon: None
        instance.setToolTip = lambda tip: None
        try:
            instance._after_state_change()
            instance.tunnel_proc = FakeProc(running=True)
            instance._after_state_change()
            self.assertIn("PUBLIC", instance._tip())
        finally:
            tray.tray_icon = saved_icon_fn
        self.assertEqual(icons, [False, True])

    def test_download_url_matches_platform(self):
        url = tray.cloudflared_download_url()
        self.assertTrue(url.startswith("https://github.com/cloudflare/cloudflared/"))
        if sys.platform == "win32":
            self.assertIn("cloudflared-windows-", url)
            self.assertTrue(url.endswith(".exe"), url)
        elif sys.platform == "darwin":
            self.assertIn("cloudflared-darwin-", url)
        else:
            self.assertIn("cloudflared-linux-", url)

    def test_find_cloudflared_checks_bin_dir(self):
        tmp = tempfile.mkdtemp(prefix="myftp-cf-")
        saved_which = tray.shutil.which
        saved_dir = tray.TUNNEL_BIN_DIR
        try:
            tray.shutil.which = lambda _: None
            tray.TUNNEL_BIN_DIR = tmp
            self.assertIsNone(tray.find_cloudflared())
            exe = os.path.join(tmp, tray.cloudflared_exe_name())
            with open(exe, "wb") as f:
                f.write(b"fake")
            if sys.platform != "win32":
                os.chmod(exe, 0o755)   # find_cloudflared requires the exec bit
            self.assertEqual(tray.find_cloudflared(), exe)
        finally:
            tray.shutil.which = saved_which
            tray.TUNNEL_BIN_DIR = saved_dir
            shutil.rmtree(tmp, ignore_errors=True)

    def test_stop_tunnel_terminates_proc_and_resets_state(self):
        instance = app()
        instance.setToolTip = lambda _: None
        fake = FakeProc(running=True)
        instance.tunnel_proc = fake
        instance._set_tunnel_state(
            state="active", progress=100,
            url="https://abc-xyz.trycloudflare.com")
        instance.stop_tunnel(announce=True)
        self.assertTrue(fake.terminated)
        self.assertIsNone(instance.tunnel_proc)
        snap = instance.tunnel_snapshot()
        self.assertEqual(snap["state"], "stopped")
        self.assertEqual(snap["url"], "")
        self.assertEqual(snap["progress"], 0)
        self.assertEqual(instance.notified, [("Public tunnel stopped", False)])

    def test_stop_server_also_stops_running_tunnel(self):
        instance = app()
        instance.setToolTip = lambda _: None
        fake_srv = FakeProc(running=True)
        fake_tun = FakeProc(running=True)
        instance.proc = fake_srv
        instance.tunnel_proc = fake_tun
        instance.stop_server(announce=False)
        self.assertTrue(fake_srv.terminated)
        self.assertTrue(fake_tun.terminated)
        self.assertIsNone(instance.tunnel_proc)

    def test_tunnel_dialog_sync_ui_and_copy(self):
        instance = app()
        dlg = tray.TunnelDialog(instance)
        # Replace fake widgets with stateful stubs for verification
        status_text = []
        prog_state = {}
        copied_texts = []
        dlg.status_label = types.SimpleNamespace(
            setText=lambda t: status_text.append(t))
        dlg.progress = types.SimpleNamespace(
            setRange=lambda a, b: prog_state.update({"range": (a, b)}),
            setValue=lambda v: prog_state.update({"value": v}))
        dlg.url_edit = FakeEdit("")
        copy_state = {"enabled": False, "text": "Copy"}
        dlg.copy_btn = types.SimpleNamespace(
            setEnabled=lambda v: copy_state.update({"enabled": v}),
            setText=lambda t: copy_state.update({"text": t}))
        stop_state = {"enabled": False}
        dlg.stop_btn = types.SimpleNamespace(
            setEnabled=lambda v: stop_state.update({"enabled": v}))

        instance._set_tunnel_state(
            state="active", progress=100,
            url="https://demo-site.trycloudflare.com")
        dlg.sync_ui()
        self.assertEqual(prog_state, {"range": (0, 100), "value": 100})
        self.assertEqual(dlg.url_edit.text(), "https://demo-site.trycloudflare.com")
        self.assertTrue(copy_state["enabled"])
        self.assertTrue(stop_state["enabled"])

        saved_app = tray.QApplication
        tray.QApplication = _any("QApplication")
        tray.QApplication.clipboard = staticmethod(
            lambda: types.SimpleNamespace(setText=lambda t: copied_texts.append(t)))
        try:
            dlg._copy_url()
        finally:
            tray.QApplication = saved_app
        self.assertEqual(copied_texts, ["https://demo-site.trycloudflare.com"])
        self.assertEqual(copy_state["text"], "Copied!")

    def test_tunnel_dialog_sync_ui_all_states(self):
        instance = app()
        dlg = tray.TunnelDialog(instance)
        status_text = []
        prog_state = {}
        dlg.status_label = types.SimpleNamespace(
            setText=lambda t: status_text.append(t))
        dlg.progress = types.SimpleNamespace(
            setRange=lambda a, b: prog_state.update({"range": (a, b)}),
            setValue=lambda v: prog_state.update({"value": v}))
        dlg.url_edit = FakeEdit("")
        copy_state = {"enabled": False}
        dlg.copy_btn = types.SimpleNamespace(
            setEnabled=lambda v: copy_state.update({"enabled": v}),
            setText=lambda t: None)
        stop_state = {"enabled": False}
        dlg.stop_btn = types.SimpleNamespace(
            setEnabled=lambda v: stop_state.update({"enabled": v}))

        instance._set_tunnel_state(state="downloading", progress=45, url="", error="")
        dlg.sync_ui()
        self.assertIn("45%", status_text[-1])
        self.assertEqual(prog_state, {"range": (0, 100), "value": 45})
        self.assertFalse(copy_state["enabled"])
        self.assertTrue(stop_state["enabled"])

        instance._set_tunnel_state(state="connecting", progress=-1, url="", error="")
        dlg.sync_ui()
        self.assertEqual(prog_state["range"], (0, 0))
        self.assertTrue(stop_state["enabled"])

        instance._set_tunnel_state(state="error", progress=0, url="", error="boom")
        dlg.sync_ui()
        self.assertIn("boom", status_text[-1])
        self.assertFalse(stop_state["enabled"])

        instance._set_tunnel_state(state="stopped", progress=0, url="", error="")
        dlg.sync_ui()
        self.assertEqual(status_text[-1], "Tunnel stopped.")
        self.assertFalse(stop_state["enabled"])

    def test_show_tunnel_requires_running_server(self):
        instance = app()
        instance.start_server = lambda announce=True: False
        started = []
        instance.start_tunnel = lambda provider=None: started.append(provider)
        instance.show_tunnel()
        self.assertEqual(started, [])

    def test_disabled_shares_and_uploads_in_start_server(self):
        instance = app({
            "shares": [
                {"name": "A", "path": "D:\\A", "enabled": True},
                {"name": "B", "path": "D:\\B", "enabled": False},
            ],
            "upload_enabled": False,
            "port": 8999,
            "host": "0.0.0.0",
        })
        instance.port_busy = lambda: False
        instance.setToolTip = lambda _: None
        instance.setIcon = lambda _: None
        started = {}
        saved = tray.subprocess.Popen

        def popen(cmd, **kwargs):
            started["cmd"] = cmd
            return FakeProc()

        tray.subprocess.Popen = popen
        try:
            self.assertTrue(instance.start_server(announce=False))
        finally:
            tray.subprocess.Popen = saved
        self.assertIn("A=D:\\A", started["cmd"])
        self.assertNotIn("B=D:\\B", started["cmd"])
        self.assertIn("--no-upload", started["cmd"])
        self.assertNotIn("--upload", started["cmd"])
        self.assertIsNone(tray.upload_folder(instance.config))

    def test_all_shares_disabled_refuses_to_start(self):
        instance = app({
            "shares": [{"name": "A", "path": "D:\\A", "enabled": False}],
        })
        self.assertFalse(instance.start_server())
        self.assertEqual(len(instance.notified), 1)
        self.assertTrue(instance.notified[0][1])


class WindowGeometryTests(unittest.TestCase):
    def test_a_saved_geometry_round_trips(self):
        geo = {"x": 120, "y": 80, "width": 900, "height": 700}
        self.assertEqual(tray.normalize_window_geometry(geo), geo)

    def test_a_too_small_window_is_clamped_to_the_minimum(self):
        geo = tray.normalize_window_geometry(
            {"x": 0, "y": 0, "width": 300, "height": 200})
        self.assertEqual((geo["width"], geo["height"]), (620, 440))

    def test_unusable_geometries_read_as_none(self):
        for geo in (None, "680x580", {}, {"x": 1},
                    {"x": 0, "y": 0, "width": "wide", "height": 600},
                    {"x": 0, "y": 0, "width": True, "height": 600},
                    {"x": 0, "y": 0, "width": 99999, "height": 600}):
            self.assertIsNone(tray.normalize_window_geometry(geo), str(geo))

    def test_a_window_saved_on_a_gone_monitor_is_pulled_on_screen(self):
        geo = {"x": 5000, "y": 3000, "width": 800, "height": 600}
        pulled = tray.clamp_geometry_to_screen(geo, (0, 0, 1920, 1080))
        self.assertLessEqual(pulled["x"] + 100, 1920)
        self.assertLessEqual(pulled["y"] + 100, 1080)
        self.assertEqual((pulled["width"], pulled["height"]), (800, 600))

    def test_the_dialog_remembers_its_geometry_on_close(self):
        instance = tray.PreferencesDialog.__new__(tray.PreferencesDialog)
        instance.x = lambda: 33
        instance.y = lambda: 44
        instance.width = lambda: 812
        instance.height = lambda: 601
        instance._remember_geometry()
        self.assertEqual(instance.window_geometry,
                         {"x": 33, "y": 44, "width": 812, "height": 601})


class TunnelPersistenceTests(unittest.TestCase):
    def test_the_serveo_label_does_not_claim_downloads_are_blocked(self):
        label = dict(tray.TUNNEL_PROVIDERS)["serveo"]
        self.assertNotIn("no download,", label.lower())
        self.assertIn("downloads allowed", label)

    def test_a_provider_name_is_validated(self):
        self.assertEqual(tray.valid_tunnel_provider("serveo"), "serveo")
        self.assertEqual(tray.valid_tunnel_provider("bogus"), "cloudflare")
        self.assertEqual(tray.valid_tunnel_provider(None), "cloudflare")

    def test_the_tunnel_state_file_round_trips(self):
        tmp = tempfile.mkdtemp(prefix="myftp-tunstate-")
        saved = tray.TUNNEL_STATE_FILE
        tray.TUNNEL_STATE_FILE = os.path.join(tmp, "tunnel-url.json")
        try:
            self.assertTrue(tray.write_tunnel_state_file(
                "https://abc.trycloudflare.com", "cloudflare", True))
            with open(tray.TUNNEL_STATE_FILE, "r", encoding="utf-8") as f:
                stored = json.load(f)
            self.assertEqual(stored["url"], "https://abc.trycloudflare.com")
            self.assertEqual(stored["provider"], "cloudflare")
            self.assertTrue(stored["active"])
            # stopping clears the URL even if a stale one is handed in
            self.assertTrue(tray.write_tunnel_state_file("", "cloudflare",
                                                         False))
            with open(tray.TUNNEL_STATE_FILE, "r", encoding="utf-8") as f:
                stored = json.load(f)
            self.assertEqual(stored["url"], "")
            self.assertFalse(stored["active"])
        finally:
            tray.TUNNEL_STATE_FILE = saved
            shutil.rmtree(tmp, ignore_errors=True)

    def test_setting_the_state_publishes_the_active_url(self):
        instance = app()
        instance._set_tunnel_state(
            state="active", url="https://xyz.trycloudflare.com")
        with open(tray.TUNNEL_STATE_FILE, "r", encoding="utf-8") as f:
            stored = json.load(f)
        self.assertTrue(stored["active"])
        self.assertEqual(stored["url"], "https://xyz.trycloudflare.com")
        instance._set_tunnel_state(state="stopped", url="")
        with open(tray.TUNNEL_STATE_FILE, "r", encoding="utf-8") as f:
            stored = json.load(f)
        self.assertFalse(stored["active"])

    def test_starting_a_tunnel_remembers_it_was_wanted(self):
        instance = app({"shares": [{"name": "G", "path": "D:\\G"}],
                        "port": 8999})
        starts = []

        class FakeThread:
            def __init__(self, target=None, args=(), daemon=None):
                starts.append((target, args))

            def start(self):
                pass

        saved_thread = tray.threading.Thread
        tray.threading.Thread = FakeThread
        try:
            self.assertTrue(instance.start_tunnel("serveo"))
        finally:
            tray.threading.Thread = saved_thread
        self.assertTrue(instance.config["tunnel_enabled"])
        self.assertEqual(instance.config["tunnel_provider"], "serveo")
        self.assertEqual(len(starts), 1)

    def test_only_an_explicit_stop_forgets_the_tunnel(self):
        instance = app()
        instance.setIcon = lambda icon: None
        instance.setToolTip = lambda tip: None
        instance.tunnel_proc = FakeProc(running=True)
        instance.config["tunnel_enabled"] = True
        instance.stop_tunnel(announce=False)
        self.assertTrue(instance.config["tunnel_enabled"],
                        "an internal stop keeps the wanted state")
        instance.config["tunnel_enabled"] = True
        instance.tunnel_proc = FakeProc(running=True)
        instance.stop_tunnel(announce=True, forget=True)
        self.assertFalse(instance.config["tunnel_enabled"],
                         "the dialog's Stop button switches it off for good")

    def test_a_live_tunnel_is_announced_once_with_its_url(self):
        instance = app()
        instance._last_tunnel_state = "connecting"
        instance._set_tunnel_state(
            state="active", url="https://live.trycloudflare.com")
        instance._refresh_state()
        instance._refresh_state()
        announced = [text for text, _warn in instance.notified
                     if "live.trycloudflare.com" in text]
        self.assertEqual(len(announced), 1)

    def test_restarting_carries_a_live_tunnel_over(self):
        instance = app({"shares": [{"name": "G", "path": "D:\\G"}],
                        "host": "0.0.0.0", "port": 8999})
        instance.setIcon = lambda icon: None
        instance.setToolTip = lambda tip: None
        instance.proc = FakeProc(running=True)
        instance.tunnel_proc = FakeProc(running=True)
        instance._set_tunnel_state(
            state="active", url="https://old.trycloudflare.com")
        instance.port_busy = lambda: False
        relaunched = []
        saved_popen, saved_icon = tray.subprocess.Popen, tray.tray_icon
        tray.subprocess.Popen = lambda cmd, **kw: relaunched.append(cmd) \
            or FakeProc()
        tray.tray_icon = lambda public=False: "icon"
        try:
            instance.restart_app()
        finally:
            tray.subprocess.Popen, tray.tray_icon = saved_popen, saved_icon
        cfg = tray.load_config()
        self.assertTrue(cfg["tunnel_enabled"],
                        "the relaunched tray restores the tunnel")
        self.assertTrue(any("new URL" in text for text, _w
                            in instance.notified),
                        "the user is warned the public URL will change")
        self.assertEqual(len(relaunched), 1)

    def test_server_start_restores_a_wanted_tunnel(self):
        instance = app({"shares": [{"name": "G", "path": "D:\\G"}],
                        "host": "0.0.0.0", "port": 8999,
                        "tunnel_enabled": True})
        instance.setIcon = lambda icon: None
        instance.setToolTip = lambda tip: None
        instance.port_busy = lambda: False
        restored = []
        instance.start_tunnel = lambda provider=None: restored.append(True) \
            or True
        saved = (tray.subprocess.Popen, tray.SERVE_PY, tray.tray_icon)
        tray.SERVE_PY = __file__
        tray.tray_icon = lambda public=False: "icon"
        tray.subprocess.Popen = lambda cmd, **kw: FakeProc()
        try:
            self.assertTrue(instance.start_server(announce=False))
        finally:
            (tray.subprocess.Popen, tray.SERVE_PY,
             tray.tray_icon) = saved
        self.assertEqual(restored, [True])

    def test_the_hide_logs_choice_rides_on_the_server_command_line(self):
        instance = app({"shares": [{"name": "G", "path": "D:\\G"}],
                        "host": "0.0.0.0", "port": 8999,
                        "hide_logs_on_public": False})
        instance.setIcon = lambda icon: None
        instance.setToolTip = lambda tip: None
        instance.port_busy = lambda: False
        started = {}
        saved = (tray.subprocess.Popen, tray.SERVE_PY, tray.tray_icon)
        tray.SERVE_PY = __file__
        tray.tray_icon = lambda public=False: "icon"

        def popen(cmd, **kwargs):
            started["cmd"] = cmd
            return FakeProc()

        tray.subprocess.Popen = popen
        try:
            self.assertTrue(instance.start_server(announce=False))
        finally:
            (tray.subprocess.Popen, tray.SERVE_PY,
             tray.tray_icon) = saved
        self.assertIn("--show-logs-on-public", started["cmd"])

    def test_the_disable_upload_choice_rides_on_the_server_command_line(self):
        instance = app({"shares": [{"name": "G", "path": "D:\\G"}],
                        "host": "0.0.0.0", "port": 8999,
                        "disable_upload_on_public": True})
        instance.setIcon = lambda icon: None
        instance.setToolTip = lambda tip: None
        instance.port_busy = lambda: False
        started = {}
        saved = (tray.subprocess.Popen, tray.SERVE_PY, tray.tray_icon)
        tray.SERVE_PY = __file__
        tray.tray_icon = lambda public=False: "icon"

        def popen(cmd, **kwargs):
            started["cmd"] = cmd
            return FakeProc()

        tray.subprocess.Popen = popen
        try:
            self.assertTrue(instance.start_server(announce=False))
        finally:
            (tray.subprocess.Popen, tray.SERVE_PY,
             tray.tray_icon) = saved
        self.assertIn("--disable-upload-on-public", started["cmd"])

    def test_set_public_option_updates_config_and_tunnel_state_live(self):
        instance = app({"shares": [{"name": "G", "path": "D:\\G"}],
                        "hide_logs_on_public": True,
                        "disable_upload_on_public": False})
        instance.set_public_option("disable_upload_on_public", True)
        self.assertTrue(instance.config["disable_upload_on_public"])
        with open(tray.TUNNEL_STATE_FILE, "r", encoding="utf-8") as f:
            stored = json.load(f)
        self.assertTrue(stored["disable_upload_on_public"])
        self.assertTrue(stored["hide_logs_on_public"])


class TunnelDialogOpenTests(unittest.TestCase):
    def dialog_with(self, instance):
        dlg = tray.TunnelDialog(instance)
        open_state = {"enabled": None}
        dlg.open_btn = types.SimpleNamespace(
            setEnabled=lambda v: open_state.update({"enabled": v}),
            setText=lambda t: None, clicked=None)
        dlg.copy_btn = types.SimpleNamespace(
            setEnabled=lambda v: None, setText=lambda t: None)
        dlg.stop_btn = types.SimpleNamespace(setEnabled=lambda v: None)
        dlg.url_edit = FakeEdit("")
        dlg.status_label = types.SimpleNamespace(setText=lambda t: None)
        dlg.progress = types.SimpleNamespace(setRange=lambda a, b: None,
                                             setValue=lambda v: None)
        return dlg, open_state

    def test_open_in_browser_is_enabled_only_with_a_url(self):
        instance = app()
        dlg, open_state = self.dialog_with(instance)
        instance._set_tunnel_state(state="connecting", url="")
        dlg.sync_ui()
        self.assertFalse(open_state["enabled"])
        instance._set_tunnel_state(
            state="verifying", url="https://open-me.trycloudflare.com")
        dlg.sync_ui()
        self.assertFalse(open_state["enabled"],
                         "do not enable Open until the tunnel responds")
        instance._set_tunnel_state(
            state="active", url="https://open-me.trycloudflare.com")
        dlg.sync_ui()
        self.assertTrue(open_state["enabled"])

    def test_open_in_browser_opens_the_tunnel_url_and_closes_the_modal(self):
        instance = app()
        dlg, _state = self.dialog_with(instance)
        instance._set_tunnel_state(
            state="active", url="https://open-me.trycloudflare.com")
        dlg.sync_ui()
        hidden = []
        dlg.hide = lambda: hidden.append(True)
        opened = []
        saved_gui = getattr(tray.QtGui, "QDesktopServices", None)
        tray.QtGui.QDesktopServices = types.SimpleNamespace(
            openUrl=lambda url: opened.append(url.url))
        try:
            dlg._open_in_browser()
        finally:
            if saved_gui is None:
                del tray.QtGui.QDesktopServices
            else:
                tray.QtGui.QDesktopServices = saved_gui
        self.assertEqual(opened, ["https://open-me.trycloudflare.com"])
        self.assertEqual(hidden, [True],
                         "the modal closes once the browser has the URL")


class PreferencesTunnelWarningTests(unittest.TestCase):
    """Saving Preferences over a live tunnel restarts it (new URL): the user
    is warned first and can back out with nothing saved."""

    def fake_dialog(self, geometry):
        class FakeDialog:
            def __init__(self):
                self.window_geometry = geometry

            def exec(self):
                return tray.QDialog.Accepted

            def values(self):
                return {"shares": [{"name": "G", "path": "D:\\G"},
                                   {"name": "H", "path": "D:\\H"}],
                        "port": 8999, "upload_folder": "",
                        "upload_enabled": True, "autostart": False,
                        "hide_logs_on_public": True,
                        "disable_upload_on_public": False}

        return FakeDialog

    def run_save(self, confirm, geometry=None):
        instance = app({"shares": [{"name": "G", "path": "D:\\G"}],
                        "host": "0.0.0.0", "port": 8999,
                        "upload_enabled": True, "hide_logs_on_public": True})
        instance.setIcon = lambda icon: None
        instance.setToolTip = lambda tip: None
        instance.proc = FakeProc(running=True)
        instance.tunnel_proc = FakeProc(running=True)
        instance._confirm_tunnel_restart = lambda: confirm
        restarted = []
        instance.restart_app = lambda: restarted.append(True)
        saved = (tray.PreferencesDialog, tray.tray_icon)
        tray.PreferencesDialog = (
            lambda config, autostart_on, parent=None:
            self.fake_dialog(geometry)())
        tray.tray_icon = lambda public=False: "icon"
        try:
            instance.show_preferences()
        finally:
            tray.PreferencesDialog, tray.tray_icon = saved
        return instance, restarted

    def test_declining_the_warning_saves_nothing(self):
        instance, restarted = self.run_save(confirm=False)
        self.assertEqual(instance.config["shares"],
                         [{"name": "G", "path": "D:\\G"}],
                         "backing out leaves the old folders in place")
        self.assertEqual(restarted, [])

    def test_accepting_restarts_and_remembers_the_window(self):
        geometry = {"x": 10, "y": 20, "width": 800, "height": 620}
        instance, restarted = self.run_save(confirm=True, geometry=geometry)
        self.assertEqual(len(instance.config["shares"]), 2)
        self.assertEqual(restarted, [True])
        self.assertEqual(instance.config["preferences_geometry"], geometry)
        self.assertEqual(tray.load_config()["preferences_geometry"], geometry)




class TunnelReachabilityTests(unittest.TestCase):
    def test_probe_tunnel_url_accepts_origin_responses_and_rejects_5xx(self):
        class Resp:
            def __init__(self, status):
                self.status = status

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        saved = tray.urllib.request.urlopen
        try:
            tray.urllib.request.urlopen = lambda req, timeout=5: Resp(200)
            self.assertTrue(tray.probe_tunnel_url("https://a.trycloudflare.com"))

            def raise_530(req, timeout=5):
                raise tray.urllib.error.HTTPError(
                    req.full_url, 530, "Origin error", None, None)

            tray.urllib.request.urlopen = raise_530
            self.assertFalse(tray.probe_tunnel_url("https://a.trycloudflare.com"))

            def raise_403(req, timeout=5):
                raise tray.urllib.error.HTTPError(
                    req.full_url, 403, "Forbidden", None, None)

            tray.urllib.request.urlopen = raise_403
            self.assertTrue(tray.probe_tunnel_url("https://a.trycloudflare.com"))

            def raise_dns(req, timeout=5):
                raise tray.urllib.error.URLError("getaddrinfo failed")

            tray.urllib.request.urlopen = raise_dns
            self.assertFalse(tray.probe_tunnel_url("https://a.trycloudflare.com"))
        finally:
            tray.urllib.request.urlopen = saved

    def test_probe_tunnel_url_falls_back_to_doh_on_gaierror(self):
        saved_urlopen = tray.urllib.request.urlopen
        saved_doh = tray._resolve_via_doh
        saved_ip = tray._probe_url_via_ip
        saved_flush = tray._flush_dns_cache
        flushed = {"n": 0}
        try:
            def raise_gaierror(req, timeout=5):
                raise tray.urllib.error.URLError(
                    tray.socket.gaierror(11001, "getaddrinfo failed"))

            tray.urllib.request.urlopen = raise_gaierror
            tray._flush_dns_cache = lambda: flushed.__setitem__("n", flushed["n"] + 1)
            tray._resolve_via_doh = lambda host, timeout=5: "104.16.230.132"
            tray._probe_url_via_ip = lambda url, ip, timeout=10: ip == "104.16.230.132"
            self.assertTrue(tray.probe_tunnel_url("https://a.trycloudflare.com"))
            self.assertEqual(flushed["n"], 1)
        finally:
            tray.urllib.request.urlopen = saved_urlopen
            tray._resolve_via_doh = saved_doh
            tray._probe_url_via_ip = saved_ip
            tray._flush_dns_cache = saved_flush

    def test_wait_for_tunnel_ready_promotes_to_active_once_reachable(self):
        instance = app()
        gen = instance._tunnel_gen
        instance._set_tunnel_state(
            state="verifying", url="https://wait.trycloudflare.com", gen=gen)
        calls = {"n": 0}

        def fake_probe(url, timeout=5):
            calls["n"] += 1
            return calls["n"] >= 2

        saved = tray.probe_tunnel_url
        tray.probe_tunnel_url = fake_probe
        try:
            ok = instance._wait_for_tunnel_ready(
                "https://wait.trycloudflare.com", gen, "cloudflare",
                interval=0.0, timeout=2.0)
        finally:
            tray.probe_tunnel_url = saved
        self.assertTrue(ok)
        self.assertEqual(calls["n"], 2)
        snap = instance.tunnel_snapshot()
        self.assertEqual(snap["state"], "active")
        self.assertEqual(snap["url"], "https://wait.trycloudflare.com")


if __name__ == "__main__":
    unittest.main(verbosity=2)
