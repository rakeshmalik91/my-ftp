"""Cross-platform hardening tests: the platform branches added for
Linux/macOS support, exercised from any host by patching sys.platform and
the environment the helpers read.

Covered here (the straightforward paths live in the feature test files):
per-platform config/log directories and their legacy fallbacks
(state.py, tray.pyw), separator-agnostic folder names, the tray autostart
command builder, cloudflared/emoji platform picks, upload reserved names,
LAN address discovery, ExifTool resolution, release tooling paths and
notes, packaging/build_release.py staging/archiving, and the GitHub
workflow / launcher sources themselves.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "scripts"))
sys.path.insert(0, os.path.join(REPO, "packaging"))

import test_tray                                      # noqa: E402
import build_release                                  # noqa: E402
import release_tools                                  # noqa: E402
from myftp import exif, kinds, net, state             # noqa: E402

tray = test_tray.tray

FAKE_HOME = "/home/tester"
REAL_PLATFORM = sys.platform


def slashed(path):
    return str(path).replace("\\", "/")


class PlatformConfigDirTests(unittest.TestCase):
    """state._user_config_dir / _frozen_log_dir for each platform."""

    def test_windows_keeps_the_historical_dot_dir(self):
        with mock.patch.object(state.sys, "platform", "win32"), \
                mock.patch.dict(os.environ, {"HOME": FAKE_HOME, "USERPROFILE": FAKE_HOME}):
            self.assertTrue(slashed(state._user_config_dir()).endswith(
                "/home/tester/.my-ftp"), state._user_config_dir())

    def test_macos_config_dir(self):
        with mock.patch.object(state.sys, "platform", "darwin"), \
                mock.patch.dict(os.environ, {"HOME": FAKE_HOME, "USERPROFILE": FAKE_HOME}):
            self.assertTrue(
                slashed(state._user_config_dir()).endswith(
                    "/home/tester/Library/Application Support/myFTP"))

    def test_linux_honours_xdg_config_home(self):
        with mock.patch.object(state.sys, "platform", "linux"), \
                mock.patch.dict(os.environ,
                                {"HOME": FAKE_HOME,
                                 "XDG_CONFIG_HOME": "/xdg-config"}):
            self.assertEqual(slashed(state._user_config_dir()),
                             "/xdg-config/my-ftp")

    def test_linux_defaults_under_dot_config(self):
        with mock.patch.object(state.sys, "platform", "linux"), \
                mock.patch.dict(os.environ, {"HOME": FAKE_HOME, "USERPROFILE": FAKE_HOME}):
            os.environ.pop("XDG_CONFIG_HOME", None)
            self.assertTrue(slashed(state._user_config_dir()).endswith(
                "/home/tester/.config/my-ftp"))

    def test_windows_frozen_log_dir_uses_localappdata(self):
        with mock.patch.object(state.sys, "platform", "win32"), \
                mock.patch.dict(os.environ,
                                {"LOCALAPPDATA": "/local-app-data"}):
            self.assertTrue(slashed(state._frozen_log_dir()).endswith(
                "/local-app-data/myFTP/logs"))

    def test_macos_frozen_log_dir(self):
        with mock.patch.object(state.sys, "platform", "darwin"), \
                mock.patch.dict(os.environ, {"HOME": FAKE_HOME, "USERPROFILE": FAKE_HOME}):
            self.assertTrue(slashed(state._frozen_log_dir()).endswith(
                "/home/tester/Library/Logs/myFTP"))

    def test_linux_frozen_log_dir_honours_xdg_state_home(self):
        with mock.patch.object(state.sys, "platform", "linux"), \
                mock.patch.dict(os.environ,
                                {"HOME": FAKE_HOME,
                                 "XDG_STATE_HOME": "/xdg-state"}):
            self.assertEqual(slashed(state._frozen_log_dir()),
                             "/xdg-state/my-ftp/logs")

    def test_tray_and_server_agree_on_the_dirs(self):
        # tray.pyw carries copies of the same helpers; the tunnel-state and
        # config files only work if both sides resolve identically.
        for platform_name in ("win32", "darwin", "linux"):
            with mock.patch.object(state.sys, "platform", platform_name), \
                    mock.patch.object(tray.sys, "platform", platform_name), \
                    mock.patch.dict(os.environ, {"HOME": FAKE_HOME, "USERPROFILE": FAKE_HOME}):
                os.environ.pop("XDG_CONFIG_HOME", None)
                os.environ.pop("XDG_STATE_HOME", None)
                self.assertEqual(slashed(state._user_config_dir()),
                                 slashed(tray._user_config_dir()),
                                 platform_name)
                self.assertEqual(slashed(state._frozen_log_dir()),
                                 slashed(tray._frozen_log_dir()),
                                 platform_name)


class LegacyConfigFallbackTests(unittest.TestCase):
    """A pre-XDG ~/.my-ftp config is still read on Linux/macOS."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-legacy-")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, path, payload):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f)

    def test_view_config_falls_back_to_the_legacy_home_dir(self):
        legacy = os.path.join(self.root, "legacy")
        self.write(os.path.join(legacy, "view-config.json"),
                   {"sort": "size", "order": "desc"})
        missing = os.path.join(self.root, "config", "view-config.json")
        with mock.patch.object(state, "VIEW_CONFIG", missing), \
                mock.patch.object(state, "DEFAULT_VIEW_CONFIG", missing), \
                mock.patch.object(state, "LEGACY_USER_CONFIG_DIR", legacy), \
                mock.patch.object(state, "LEGACY_VIEW_CONFIG",
                                  os.path.join(self.root, "assets.json")):
            self.assertEqual(state.load_view_config(),
                             {"sort": "size", "order": "desc",
                              "group": "auto"})

    def test_view_config_prefers_the_platform_dir_when_present(self):
        legacy = os.path.join(self.root, "legacy")
        self.write(os.path.join(legacy, "view-config.json"),
                   {"sort": "size", "order": "desc"})
        current = os.path.join(self.root, "config", "view-config.json")
        self.write(current, {"sort": "mtime", "order": "asc"})
        with mock.patch.object(state, "VIEW_CONFIG", current), \
                mock.patch.object(state, "DEFAULT_VIEW_CONFIG", current), \
                mock.patch.object(state, "LEGACY_USER_CONFIG_DIR", legacy), \
                mock.patch.object(state, "LEGACY_VIEW_CONFIG",
                                  os.path.join(self.root, "assets.json")):
            self.assertEqual(state.load_view_config(),
                             {"sort": "mtime", "order": "asc",
                              "group": "auto"})

    def test_tray_config_falls_back_to_the_legacy_home_dir(self):
        legacy = os.path.join(self.root, "legacy")
        self.write(os.path.join(legacy, "tray-config.json"),
                   {"port": 7777, "host": "127.0.0.1",
                    "shares": [{"name": "Games", "path": "/srv/Games"}]})
        missing = os.path.join(self.root, "config", "tray-config.json")
        with mock.patch.object(tray, "CONFIG_PATH", missing), \
                mock.patch.object(tray, "DEFAULT_CONFIG_PATH", missing), \
                mock.patch.object(tray, "LEGACY_USER_CONFIG_DIR", legacy), \
                mock.patch.object(
                    tray, "LEGACY_CONFIG_PATH",
                    os.path.join(self.root, "assets.json")):
            cfg = tray.load_config()
        self.assertEqual(cfg["port"], 7777)
        self.assertEqual(cfg["shares"],
                         [{"name": "Games", "path": "/srv/Games"}])


class BothBasenameTests(unittest.TestCase):
    """_both_basename splits on '/' and '\\' regardless of the host OS."""

    def test_windows_paths(self):
        self.assertEqual(tray._both_basename("D:\\Music\\Hindi"), "Hindi")
        self.assertEqual(tray._both_basename("D:\\Photos\\\\"), "Photos")
        self.assertEqual(tray._both_basename('  "D:\\Photos"  '), "Photos")

    def test_posix_paths(self):
        self.assertEqual(
            tray._both_basename("/home/tester/Downloads"), "Downloads")
        self.assertEqual(tray._both_basename("/home/tester/Downloads/"),
                         "Downloads")

    def test_mixed_separators(self):
        self.assertEqual(tray._both_basename("a/b\\c"), "c")
        self.assertEqual(tray._both_basename("folder"), "folder")

    def test_roots_read_as_empty(self):
        for path in ("", "/", "\\", "D:\\", "D:/", "D:"):
            self.assertEqual(tray._both_basename(path), "", path)

    def test_the_preferences_folder_name_uses_it(self):
        folder_name = tray.PreferencesDialog.folder_name
        self.assertEqual(folder_name("/home/tester/Photos/"), "Photos")
        self.assertEqual(folder_name("D:\\Games\\Halo"), "Halo")


class TrayPlatformPickTests(unittest.TestCase):
    """autostart_path, cloudflared URL, emoji font, _tray_command."""

    def test_autostart_path_linux_honours_xdg(self):
        with mock.patch.object(tray.sys, "platform", "linux"), \
                mock.patch.dict(os.environ,
                                {"XDG_CONFIG_HOME": "/xdg-config",
                                 "HOME": FAKE_HOME}):
            self.assertEqual(slashed(tray.autostart_path()),
                             "/xdg-config/autostart/my-ftp-tray.desktop")

    def test_autostart_path_linux_default(self):
        with mock.patch.object(tray.sys, "platform", "linux"), \
                mock.patch.dict(os.environ, {"HOME": FAKE_HOME, "USERPROFILE": FAKE_HOME}):
            os.environ.pop("XDG_CONFIG_HOME", None)
            self.assertTrue(slashed(tray.autostart_path()).endswith(
                "/home/tester/.config/autostart/my-ftp-tray.desktop"))

    def test_autostart_path_macos(self):
        with mock.patch.object(tray.sys, "platform", "darwin"), \
                mock.patch.dict(os.environ, {"HOME": FAKE_HOME, "USERPROFILE": FAKE_HOME}):
            self.assertTrue(slashed(tray.autostart_path()).endswith(
                "/home/tester/Library/LaunchAgents/com.myftp.tray.plist"))

    def test_autostart_path_windows_is_the_startup_lnk(self):
        with mock.patch.object(tray.sys, "platform", "win32"), \
                mock.patch.dict(os.environ, {"APPDATA": "/appdata"}):
            self.assertTrue(slashed(tray.autostart_path()).endswith(
                "/Microsoft/Windows/Start Menu/Programs/Startup/"
                "my-ftp-tray.lnk"))

    def test_cloudflared_url_per_platform(self):
        cases = (("win32", "amd64", "cloudflared-windows-amd64.exe"),
                 ("linux", "arm64", "cloudflared-linux-arm64"),
                 ("linux", "aarch64", "cloudflared-linux-arm64"),
                 ("linux", "armv7l", "cloudflared-linux-arm"),
                 ("linux", "i686", "cloudflared-linux-386"),
                 ("darwin", "arm64", "cloudflared-darwin-arm64"),
                 ("darwin", "x86_64", "cloudflared-darwin-amd64"))
        for platform_name, machine, tail in cases:
            with mock.patch.object(tray.sys, "platform", platform_name), \
                    mock.patch.object(tray.platform, "machine",
                                      lambda m=machine: m):
                url = tray.cloudflared_download_url()
            self.assertTrue(url.endswith("/" + tail),
                            "%s/%s -> %s" % (platform_name, machine, url))

    def test_find_cloudflared_off_windows_needs_the_exec_bit(self):
        root = tempfile.mkdtemp(prefix="myftp-cfbin-")
        candidate = os.path.join(root, "cloudflared")
        with open(candidate, "wb") as f:
            f.write(b"fake")
        try:
            with mock.patch.object(tray, "TUNNEL_BIN_DIR", root), \
                    mock.patch.object(tray.sys, "platform", "linux"), \
                    mock.patch.object(tray.shutil, "which",
                                      lambda _: None):
                # a stale download without the exec bit is not usable...
                with mock.patch.object(tray.os, "access",
                                       lambda p, m: False):
                    self.assertIsNone(tray.find_cloudflared())
                # ...but the same file is found once it is executable
                with mock.patch.object(tray.os, "access",
                                       lambda p, m: True):
                    self.assertEqual(tray.find_cloudflared(), candidate)
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_emoji_font_per_platform(self):
        seen = []

        class Recorder:
            def __init__(self, family):
                seen.append(family)

            def setPixelSize(self, size):
                pass

        cases = (("win32", "Segoe UI Emoji"),
                 ("darwin", "Apple Color Emoji"),
                 ("linux", "Noto Color Emoji"))
        for platform_name, family in cases:
            seen.clear()
            with mock.patch.object(tray.sys, "platform", platform_name), \
                    mock.patch.object(tray.QtGui, "QFont", Recorder):
                tray.emoji_icon("*")
            self.assertEqual(seen, [family], platform_name)

    def test_tray_command_from_source(self):
        config = {"shares": [{"name": "Games", "path": "/srv/Games"},
                             {"name": "Off", "path": "/srv/Off",
                              "enabled": False}],
                  "host": "127.0.0.1", "port": 9123}
        with mock.patch.object(tray, "FROZEN", False):
            cmd = tray._tray_command(config)
        self.assertEqual(cmd[0], sys.executable)
        self.assertTrue(cmd[1].endswith("tray.pyw"), cmd)
        self.assertIn("Games=/srv/Games", cmd)
        self.assertNotIn("Off=/srv/Off", cmd)
        self.assertEqual(cmd[-4:], ["--host", "127.0.0.1",
                                    "--port", "9123"])

    def test_tray_command_when_frozen(self):
        config = {"shares": [], "host": "0.0.0.0", "port": 8999}
        with mock.patch.object(tray, "FROZEN", True):
            cmd = tray._tray_command(config)
        self.assertEqual(cmd, [sys.executable, "--host", "0.0.0.0",
                               "--port", "8999"])


class UploadPathPlatformTests(unittest.TestCase):
    """safe_upload_path: traversal everywhere, device names on win32 only."""

    def setUp(self):
        self.base = os.path.join(tempfile.gettempdir(), "myftp-uploads")

    def test_traversal_is_rejected_on_every_platform(self):
        for platform_name in ("win32", "linux", "darwin"):
            with mock.patch.object(kinds.sys, "platform", platform_name):
                for rel in ("../x.txt", "a/../../x.txt", "/abs.txt",
                            "a:b.txt", "..", ""):
                    self.assertIsNone(
                        kinds.safe_upload_path(self.base, rel),
                        "%s %r" % (platform_name, rel))

    def test_nested_upload_is_kept_inside_the_base(self):
        dest = kinds.safe_upload_path(self.base, "sub/dir/file.txt")
        self.assertIsNotNone(dest)
        self.assertTrue(dest.startswith(self.base))

    def test_windows_device_names_rejected_on_win32(self):
        with mock.patch.object(kinds.sys, "platform", "win32"):
            for rel in ("CON", "con.txt", "COM1", "lpt9.log", "NUL"):
                self.assertIsNone(kinds.safe_upload_path(self.base, rel), rel)
            self.assertIsNotNone(
                kinds.safe_upload_path(self.base, "console.txt"))
            self.assertIsNotNone(
                kinds.safe_upload_path(self.base, "com10.txt"))

    def test_device_names_are_ordinary_names_elsewhere(self):
        for platform_name in ("linux", "darwin"):
            with mock.patch.object(kinds.sys, "platform", platform_name):
                dest = kinds.safe_upload_path(self.base, "CON")
                self.assertIsNotNone(dest, platform_name)
                self.assertTrue(slashed(dest).endswith("/CON"))


class HiddenNameTests(unittest.TestCase):
    def test_macos_junk_is_hidden(self):
        for name in (".DS_Store", ".Trash-1000", ".fseventsd",
                     "Icon\r", "Network Trash Folder", "Temporary Items"):
            self.assertTrue(kinds.is_hidden_name(name), repr(name))

    def test_windows_junk_still_hidden(self):
        for name in ("desktop.ini", "Thumbs.db", "$RECYCLE.BIN"):
            self.assertTrue(kinds.is_hidden_name(name), name)

    def test_real_names_are_not_hidden(self):
        for name in ("Photos", "icon.png", "Temporary Items backup"):
            self.assertFalse(kinds.is_hidden_name(name), name)


class _FakeUDPSocket:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def settimeout(self, timeout):
        pass

    def connect(self, address):
        pass

    def getsockname(self):
        return ("10.9.8.7", 12345)


class LanAddressTests(unittest.TestCase):
    def test_primary_ip_comes_from_the_udp_socket(self):
        with mock.patch.object(net.socket, "socket",
                               lambda *args: _FakeUDPSocket()):
            self.assertEqual(net._primary_lan_ip(), "10.9.8.7")

    def test_the_primary_ip_is_the_lan_address(self):
        with mock.patch.object(net, "_primary_lan_ip",
                               lambda: "192.168.1.5"):
            self.assertEqual(net.lan_addresses(8999), ["192.168.1.5"])

    def test_hostname_resolution_is_never_used(self):
        # getaddrinfo(gethostname()) stalls for tens of seconds on some
        # macOS setups (mDNS) and lan_addresses runs on every listing
        # render; the routing-table answer must be the only lookup
        def forbidden(*args, **kwargs):
            raise AssertionError("hostname resolution must not be used")

        with mock.patch.object(net.socket, "getaddrinfo", forbidden), \
                mock.patch.object(net.socket, "gethostname", forbidden), \
                mock.patch.object(net, "_primary_lan_ip",
                                  lambda: "192.168.1.5"):
            self.assertEqual(net.lan_addresses(8999), ["192.168.1.5"])

    def test_no_route_gives_no_addresses(self):
        with mock.patch.object(net, "_primary_lan_ip", lambda: ""):
            self.assertEqual(net.lan_addresses(8999), [])

    def test_a_loopback_primary_is_not_a_lan_address(self):
        with mock.patch.object(net, "_primary_lan_ip",
                               lambda: "127.0.0.1"):
            self.assertEqual(net.lan_addresses(8999), [])


class ExiftoolResolutionTests(unittest.TestCase):
    """_find_exiftool: the bundled Windows build only runs on Windows."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="myftp-exiftool-")
        tools = os.path.join(self.root, "lib", "exif-tools")
        os.makedirs(tools)
        for name in ("exiftool.exe", "exiftool"):
            path = os.path.join(tools, name)
            with open(path, "wb") as f:
                f.write(b"fake")
            os.chmod(path, 0o755)
        self.tools = tools

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def find(self, platform_name, which):
        with mock.patch.object(exif, "DATA_ROOT", self.root), \
                mock.patch.object(exif.sys, "platform", platform_name), \
                mock.patch.object(exif.shutil, "which",
                                  lambda name: which):
            return exif._find_exiftool()

    def test_windows_prefers_the_bundled_exe(self):
        found = self.find("win32", "/usr/bin/exiftool")
        self.assertTrue(slashed(found).endswith("lib/exif-tools/exiftool.exe"),
                        found)

    def test_posix_never_runs_the_bundled_exe(self):
        for platform_name in ("linux", "darwin"):
            found = self.find(platform_name, "")
            self.assertFalse(found.endswith("exiftool.exe"), found)

    def test_posix_uses_the_bundled_script_when_executable(self):
        for platform_name in ("linux", "darwin"):
            found = self.find(platform_name, "")
            self.assertTrue(
                slashed(found).endswith("lib/exif-tools/exiftool"), found)
            self.assertFalse(found.endswith(".exe"), found)

    def test_posix_falls_back_to_path(self):
        bundled = os.path.join(self.tools, "exiftool")
        os.remove(bundled)
        found = self.find("linux", "/usr/bin/exiftool")
        self.assertEqual(found, "/usr/bin/exiftool")

    def test_no_exiftool_anywhere_gives_empty(self):
        os.remove(os.path.join(self.tools, "exiftool"))
        self.assertEqual(self.find("linux", ""), "")


class ReleaseToolsPlatformTests(unittest.TestCase):
    def test_exe_name_suffix(self):
        # EXE_SUFFIX is fixed at import from the host platform
        host_suffix = ".exe" if REAL_PLATFORM == "win32" else ""
        self.assertEqual(release_tools.EXE_SUFFIX, host_suffix)
        with mock.patch.object(release_tools, "EXE_SUFFIX", ".exe"):
            self.assertEqual(release_tools._exe_name("myftp-tray"),
                             "myftp-tray.exe")
        with mock.patch.object(release_tools, "EXE_SUFFIX", ""):
            self.assertEqual(release_tools._exe_name("myftp-tray"),
                             "myftp-tray")

    def test_smoke_profile_paths_per_platform(self):
        cases = {
            "win32": (".my-ftp/tray-config.json",
                      "AppData/Local/myFTP/logs/tray-debug.log"),
            "darwin": ("Library/Application Support/myFTP/tray-config.json",
                       "Library/Logs/myFTP/tray-debug.log"),
            "linux": (".config/my-ftp/tray-config.json",
                      ".local/state/my-ftp/logs/tray-debug.log"),
        }
        for platform_name, (config_tail, log_tail) in cases.items():
            with mock.patch.object(release_tools.sys, "platform",
                                   platform_name):
                config, log = release_tools._smoke_profile_paths("/home/u")
            self.assertTrue(slashed(config).endswith("/" + config_tail),
                            (platform_name, config))
            self.assertTrue(slashed(log).endswith("/" + log_tail),
                            (platform_name, log))

    def test_artifact_descriptions(self):
        cases = (
            ("my-ftp-2026.12.16-windows-x64.msi", "Windows installer"),
            ("my-ftp-2026.12.16-windows-x64.zip", "Windows portable"),
            ("my-ftp-2026.12.16-linux-x64.tar.gz", "Linux portable"),
            ("my-ftp-2026.12.16-macos-arm64.tar.gz", "macOS portable"),
            ("something.bin", "portable build"),
        )
        for name, tail in cases:
            self.assertIn(tail, release_tools._artifact_description(name),
                          name)

    def test_notes_without_checksums_or_msi(self):
        notes = release_tools.release_notes_multi(
            "2026.12.16", ["my-ftp-2026.12.16-linux-x64.tar.gz"], None)
        self.assertIn("my-ftp-2026.12.16-linux-x64.tar.gz", notes)
        self.assertIn("Linux portable", notes)
        self.assertNotIn("SHA-256", notes)
        self.assertNotIn(".msi", notes)

    def test_legacy_notes_skip_a_missing_msi(self):
        notes = release_tools.release_notes(
            "2026.12.16", "myftp-2026.12.16.zip", "-", None)
        self.assertIn("myftp-2026.12.16.zip", notes)
        self.assertNotIn("`-`", notes)

    def test_smoke_server_only_still_reports_both_missing_exes(self):
        failures = release_tools.smoke(
            os.path.join(tempfile.gettempdir(), "myftp-no-such-stage"),
            server_only=True)
        self.assertEqual(len(failures), 2)
        self.assertTrue(all("missing" in f for f in failures))


class BuildReleaseTests(unittest.TestCase):
    """packaging/build_release.py: naming, staging, archiving, checksums."""

    def test_archive_names_per_platform(self):
        cases = (("win32", "AMD64", "my-ftp-2026.12.16-windows-x64.zip"),
                 ("linux", "x86_64", "my-ftp-2026.12.16-linux-x64.tar.gz"),
                 ("linux", "aarch64", "my-ftp-2026.12.16-linux-arm64.tar.gz"),
                 ("darwin", "arm64", "my-ftp-2026.12.16-macos-arm64.tar.gz"),
                 ("darwin", "x86_64", "my-ftp-2026.12.16-macos-x64.tar.gz"))
        for platform_name, machine, expected in cases:
            with mock.patch.object(build_release.sys, "platform",
                                   platform_name), \
                    mock.patch.object(build_release.platform, "machine",
                                      lambda m=machine: m):
                self.assertEqual(
                    build_release.archive_name("2026.12.16"), expected,
                    platform_name)

    def test_sha256_of_known_bytes(self):
        root = tempfile.mkdtemp(prefix="myftp-sha-")
        path = os.path.join(root, "data.bin")
        with open(path, "wb") as f:
            f.write(b"abc")
        self.assertEqual(
            build_release.sha256_of(path),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
        shutil.rmtree(root, ignore_errors=True)

    def _fake_root(self, tray=True, server=True):
        root = tempfile.mkdtemp(prefix="myftp-buildroot-")
        suffix = build_release.EXE_SUFFIX
        for stem, present in (("myftp-server", server),
                              ("myftp-tray", tray)):
            folder = os.path.join(root, "dist", "pyi", stem, "_internal")
            os.makedirs(folder)
            with open(os.path.join(folder, stem + "-data.txt"), "w") as f:
                f.write(stem)
            if present:
                with open(os.path.join(root, "dist", "pyi", stem,
                                       stem + suffix), "wb") as f:
                    f.write(b"exe")
        for name in ("LICENSE", "README.md", "run.sh"):
            with open(os.path.join(root, name), "w") as f:
                f.write(name)
        return root

    def test_stage_merges_both_builds_and_stamps_the_version(self):
        root = self._fake_root()
        stage_dir = os.path.join(root, "staged")
        suffix = build_release.EXE_SUFFIX
        try:
            with mock.patch.object(build_release, "ROOT", root):
                build_release.stage(stage_dir, "2026.12.16")
            for stem in ("myftp-server", "myftp-tray"):
                self.assertTrue(os.path.isfile(
                    os.path.join(stage_dir, stem + suffix)), stem)
                self.assertTrue(os.path.isfile(os.path.join(
                    stage_dir, "_internal", stem + "-data.txt")), stem)
            with open(os.path.join(stage_dir, "VERSION")) as f:
                self.assertEqual(f.read().strip(), "2026.12.16")
            self.assertTrue(os.path.isfile(
                os.path.join(stage_dir, "LICENSE")))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_stage_refuses_a_missing_exe(self):
        root = self._fake_root(tray=False)
        try:
            with mock.patch.object(build_release, "ROOT", root):
                with self.assertRaises(SystemExit):
                    build_release.stage(os.path.join(root, "staged"),
                                        "2026.12.16")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_write_archive_round_trips(self):
        root = tempfile.mkdtemp(prefix="myftp-archive-")
        stage_dir = os.path.join(root, "myftp")
        os.makedirs(os.path.join(stage_dir, "sub"))
        with open(os.path.join(stage_dir, "VERSION"), "w") as f:
            f.write("2026.12.16\n")
        with open(os.path.join(stage_dir, "sub", "file.txt"), "w") as f:
            f.write("x")
        archive = os.path.join(root, "out.archive")
        try:
            build_release.write_archive(stage_dir, archive)
            if zipfile.is_zipfile(archive):
                names = zipfile.ZipFile(archive).namelist()
            else:
                names = tarfile.open(archive).getnames()
            cleaned = [name.replace("\\", "/") for name in names]
            self.assertTrue(any(n.endswith("myftp/VERSION") for n in cleaned),
                            cleaned)
            self.assertTrue(
                any(n.endswith("myftp/sub/file.txt") for n in cleaned),
                cleaned)
        finally:
            shutil.rmtree(root, ignore_errors=True)


class VersionResolutionTests(unittest.TestCase):
    """state.discover_version: the release tag the About page reports."""

    def test_a_stamped_version_file_wins(self):
        root = tempfile.mkdtemp(prefix="myftp-version-")
        try:
            with open(os.path.join(root, "VERSION"), "w") as f:
                f.write("2026.12.16\n")
            self.assertEqual(state.discover_version(root), "2026.12.16")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_a_source_checkout_falls_back_to_the_git_tag(self):
        root = tempfile.mkdtemp(prefix="myftp-version-")
        try:
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(
                ["git", "-c", "user.name=test",
                 "-c", "user.email=test@example.com",
                 "commit", "--allow-empty", "-q", "-m", "init"],
                cwd=root, check=True)
            subprocess.run(["git", "tag", "2026.12.16"], cwd=root, check=True)
            self.assertEqual(state.discover_version(root), "2026.12.16")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_a_stamped_version_beats_the_tag(self):
        root = tempfile.mkdtemp(prefix="myftp-version-")
        try:
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            subprocess.run(
                ["git", "-c", "user.name=test",
                 "-c", "user.email=test@example.com",
                 "commit", "--allow-empty", "-q", "-m", "init"],
                cwd=root, check=True)
            subprocess.run(["git", "tag", "2026.12.16"], cwd=root, check=True)
            with open(os.path.join(root, "VERSION"), "w") as f:
                f.write("2026.12.13\n")
            self.assertEqual(state.discover_version(root), "2026.12.13")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_no_version_and_no_tag_falls_back_to_the_default(self):
        root = tempfile.mkdtemp(prefix="myftp-version-")
        try:
            if shutil.which("git"):
                # a repo with no commits/tags still has no tag to report
                subprocess.run(["git", "init", "-q"], cwd=root, check=False)
            self.assertEqual(state.discover_version(root),
                             state.DEFAULT_VERSION)
            self.assertEqual(state.discover_version(root, frozen=True),
                             state.DEFAULT_VERSION)
        finally:
            shutil.rmtree(root, ignore_errors=True)


class WorkflowAndLauncherSourceTests(unittest.TestCase):
    """The automation files themselves: matrix, guards, replace step."""

    def read(self, relative):
        with open(os.path.join(REPO, relative), "r", encoding="utf-8") as f:
            return f.read()

    def test_no_tabs_in_workflow_yaml(self):
        for name in ("ci.yml", "release.yml"):
            self.assertNotIn("\t", self.read(".github/workflows/" + name),
                             name)

    def test_no_node20_era_action_versions(self):
        # actions on the Node 20 runtime are deprecated and force-run on
        # Node 24 with warnings; keep every action on a Node 24 major
        retired = ("actions/checkout@v4", "actions/setup-python@v5",
                   "actions/setup-node@v4", "actions/upload-artifact@v4",
                   "actions/download-artifact@v4")
        for name in ("ci.yml", "release.yml"):
            text = self.read(".github/workflows/" + name)
            for token in retired:
                self.assertNotIn(token, text, "%s in %s" % (token, name))

    def test_ci_matrix_and_steps(self):
        text = self.read(".github/workflows/ci.yml")
        for token in ("windows-latest", "ubuntu-latest", "macos-latest",
                      '"3.10"', '"3.11"', '"3.12"',
                      "test/run_tests.py", "QT_QPA_PLATFORM",
                      "actions/setup-python@v7"):
            self.assertIn(token, text)

    def test_release_workflow_guards_and_replace(self):
        text = self.read(".github/workflows/release.yml")
        for token in ("workflow_dispatch",
                      "YYYY.MM.DD", "my-ftp-", "windows-latest",
                      "ubuntu-latest", "macos-latest",
                      "gh release delete", "--cleanup-tag",
                      "gh release create", "--server-only-smoke",
                      "candle", "light"):
            self.assertIn(token, text)
        self.assertNotIn("refusing to overwrite", text)
        self.assertNotIn("Fail if this date was already released", text)

    def test_release_scripts_stamp_and_check_the_tag_version(self):
        batch = self.read("release.bat")
        self.assertIn("stamp-version", batch)
        self.assertIn("%TAG%", batch)
        workflow = self.read(".github/workflows/release.yml")
        self.assertIn("dist/stage/myftp/VERSION", workflow)
        self.assertIn('= "$RELEASE_DATE"', workflow)

    def test_specs_pick_icons_and_lib_per_platform(self):
        server = self.read("packaging/myftp-server.spec")
        tray_spec = self.read("packaging/myftp-tray.spec")
        for text in (server, tray_spec):
            self.assertIn('sys.platform == "win32"', text)
            self.assertIn("my-ftp.icns", text)
            self.assertIn("icon.png", text)
        self.assertIn('datas.append((os.path.join(ROOT, "lib"), "lib"))',
                      server)
        self.assertTrue(os.path.isfile(
            os.path.join(REPO, "assets", "my-ftp.icns")))

    def test_posix_launchers_exist_and_are_well_formed(self):
        for name in ("run.sh", "tray.sh", "stop.sh", "run_all_tests.sh",
                     "release.sh", "run.command", "tray.command"):
            text = self.read(name)
            self.assertTrue(text.startswith("#!/bin/sh"), name)
            self.assertIn("\n", text)
        self.assertIn("PySide6", self.read("tray.sh"))
        self.assertIn("pgrep", self.read("stop.sh"))
        self.assertIn("serve.py", self.read("run.sh"))
        self.assertIn("build_release.py", self.read("release.sh"))

    @unittest.skipUnless(shutil.which("sh"), "needs a POSIX shell")
    def test_posix_launcher_syntax(self):
        for name in ("run.sh", "tray.sh", "stop.sh", "run_all_tests.sh",
                     "release.sh", "run.command", "tray.command"):
            proc = subprocess.run(
                ["sh", "-n", os.path.join(REPO, name)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0,
                             "%s: %s" % (name, proc.stderr))

    @unittest.skipIf(sys.platform == "win32",
                     "executable bits are a POSIX concept")
    def test_posix_launchers_are_executable(self):
        for name in ("run.sh", "tray.sh", "stop.sh", "release.sh"):
            path = os.path.join(REPO, name)
            self.assertTrue(os.access(path, os.X_OK), name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
