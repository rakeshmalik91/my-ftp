"""my-ftp system tray app - control serve.py from the system tray.

Usage:
    pythonw tray.pyw [FOLDER] [--port 8999] [--host 0.0.0.0]   (Windows)
    python3 tray.pyw [FOLDER] [--port 8999] [--host 0.0.0.0]   (Linux/macOS)

Requires PySide6:   pip install PySide6

Right-click the tray icon (menu-bar icon on macOS) for:

    Open in browser / Start / Stop / Restart / Preferences... /
    Open debug log / Exit

Preferences (folder, port, start at login) live in the Preferences window;
they are stored in tray-config.json in the per-user config directory (see
_user_config_dir below; ~/.my-ftp on Windows).

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version.  See LICENSE for details.

Copyright (C) 2026 rakeshmalik91
"""

import argparse
import http.client
import json
import logging
import os
import plistlib
import platform
import re
import shlex
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
import urllib.parse
import urllib.request

# Ensure Windows toast notifications and taskbar identity display "myFTP" instead of "python"
if sys.platform == "win32":
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("myFTP")
    except Exception:
        pass

# layout:  <root>/tray.pyw  +  <root>/scripts/serve.py  +  <root>/assets
# A frozen (PyInstaller) build has no tray.pyw/scripts beside it: the exe's
# own folder is the root, the server is the sibling myftp-server exe, and
# logs go to the per-user log directory for the platform (Program Files /
# /Applications are not writable). The two helpers below are copies of the
# ones in scripts/myftp/state.py - keep them in sync, the server reads the
# same config and tunnel-state files from the same places.
FROZEN = bool(getattr(sys, "frozen", False))


def _user_config_dir():
    """Where tray-config.json lives (see state.py:_user_config_dir)."""
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        return os.path.join(home, ".my-ftp")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support", "myFTP")
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return os.path.join(base, "my-ftp")


def _frozen_log_dir():
    """Log directory for a frozen build (see state.py:_frozen_log_dir)."""
    if sys.platform == "win32":
        return os.path.join(os.environ.get("LOCALAPPDATA")
                            or tempfile.gettempdir(), "myFTP", "logs")
    home = os.path.expanduser("~")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Logs", "myFTP")
    base = (os.environ.get("XDG_STATE_HOME")
            or os.path.join(home, ".local", "state"))
    return os.path.join(base, "my-ftp", "logs")


SCRIPT_DIR = (os.path.dirname(os.path.abspath(sys.executable)) if FROZEN
              else os.path.dirname(os.path.abspath(__file__)))    # project root
SCRIPTS_DIR = os.path.join(SCRIPT_DIR, "scripts")
# bundled data (the icon) sits in PyInstaller's _internal folder when frozen
DATA_ROOT = getattr(sys, "_MEIPASS", SCRIPT_DIR) if FROZEN else SCRIPT_DIR
ASSETS_DIR = os.path.join(DATA_ROOT, "assets")
LOG_DIR = _frozen_log_dir() if FROZEN else os.path.join(SCRIPT_DIR, "logs")
SERVE_PY = os.path.join(SCRIPTS_DIR, "serve.py")
SERVER_EXE = os.path.join(SCRIPT_DIR, "myftp-server.exe"
                          if sys.platform == "win32" else "myftp-server")
USER_CONFIG_DIR = _user_config_dir()
LEGACY_USER_CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".my-ftp")
CONFIG_PATH = os.path.join(USER_CONFIG_DIR, "tray-config.json")
DEFAULT_CONFIG_PATH = CONFIG_PATH
LEGACY_CONFIG_PATH = os.path.join(ASSETS_DIR, "tray-config.json")
if sys.platform == "win32":
    ICON_FILE = os.path.join(ASSETS_DIR, "my-ftp.ico")
elif sys.platform == "darwin" and os.path.isfile(
        os.path.join(ASSETS_DIR, "my-ftp.icns")):
    ICON_FILE = os.path.join(ASSETS_DIR, "my-ftp.icns")
else:
    ICON_FILE = os.path.join(ASSETS_DIR, "icon.png")
TRAY_LOG = os.path.join(LOG_DIR, "tray-debug.log")
LOG_BACKUPS = 3  # days of logs kept
TUNNEL_BIN_DIR = os.path.join(USER_CONFIG_DIR, "bin")
TUNNEL_URL_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")
SERVEO_URL_RE = re.compile(r"https://[a-zA-Z0-9.-]+\.(?:serveo\.net|serveousercontent\.com)")
TAILSCALE_URL_RE = re.compile(r"https://[a-zA-Z0-9.-]+\.ts\.net(?::\d+)?")
TAILSCALE_LOGIN_URL_RE = re.compile(r"https://login\.tailscale\.com/\S+")
TAILSCALE_WIN_INSTALLER_URL = (
    "https://pkgs.tailscale.com/stable/tailscale-setup-latest.exe")
TUNNEL_PROVIDERS = (
    ("cloudflare", "Cloudflare Quick Tunnel (HTTPS, 100 MB upload limit)"),
    # Serveo's own pitch is "no downloads" = no client software to install,
    # not blocked file downloads: files download through it like any tunnel
    # (browsing, streaming and downloads all work). What the free/anonymous
    # tunnel does limit is session length (10 minutes anonymous) and
    # bandwidth, and it shows a one-time browser warning page.
    ("serveo", "Serveo via SSH (HTTPS, downloads allowed, no 100 MB limit)"),
    ("tailscale", "Tailscale Funnel (HTTPS, stable URL)"),
    ("tailscale-serve", "Tailscale Serve (HTTPS, private tailnet)"),
)
# serve.py reads this to copy the public URL into Share buttons while a
# tunnel is active; the tray rewrites it on every tunnel state change.
TUNNEL_STATE_FILE = os.path.join(USER_CONFIG_DIR, "tunnel-url.json")

if sys.platform == "win32":
    DEFAULT_FOLDER = "D:\\Downloads"      # historical default, kept for existing installs
else:
    DEFAULT_FOLDER = os.path.join(os.path.expanduser("~"), "Downloads")

DEFAULT_CONFIG = {
    "shares": [],             # [{"name": ..., "path": ..., "enabled": True}, ...]
    "folder": None,           # older single-folder config, merged into shares
    "upload_folder": None,    # uploads land here (default: first share/UPLOADS)
    "upload_enabled": True,
    "host": "0.0.0.0",
    "port": 8999,
    "autostart": False,
    "openOnStart": False,   # the browser is only opened on demand
    "tunnel_provider": "cloudflare",
    "tunnel_enabled": False,        # restore the public tunnel on (re)start
    "hide_logs_on_public": True,    # no server logs via the public URL
    "disable_upload_on_public": False,  # no uploads via the public URL
    "preferences_geometry": None,   # {"x","y","width","height"} once resized
}

# pythonw has no console, so failures are recorded here instead of vanishing.
TLOG = logging.getLogger("my-ftp-tray")

BINDINGS = ("PySide6", "PyQt6", "PyQt5", "PySide2")


def load_qt():
    """Import the first available Qt binding."""
    errors = []
    for name in BINDINGS:
        try:
            if name.startswith("PySide"):
                module = __import__(name + ".QtWidgets", fromlist=["QtWidgets"])
                qtcore = __import__(name + ".QtCore", fromlist=["QtCore"])
                qtgui = __import__(name + ".QtGui", fromlist=["QtGui"])
                return name, module, qtcore, qtgui
            module = __import__(name + ".QtWidgets", fromlist=["QtWidgets"])
            qtcore = __import__(name + ".QtCore", fromlist=["QtCore"])
            qtgui = __import__(name + ".QtGui", fromlist=["QtGui"])
            return name, module, qtcore, qtgui
        except ImportError as exc:
            errors.append("%s: %s" % (name, exc))
    raise ImportError("No Qt binding found. Install one with:\n"
                      "    pip install PySide6\n" + "\n".join(errors))


QT_NAME, QtWidgets, QtCore, QtGui = load_qt()

QAction = QtGui.QAction
QApplication = QtWidgets.QApplication
QCheckBox = QtWidgets.QCheckBox
QColor = QtGui.QColor
QComboBox = QtWidgets.QComboBox
QDialog = QtWidgets.QDialog
QDialogButtonBox = QtWidgets.QDialogButtonBox
QFileDialog = QtWidgets.QFileDialog
QFormLayout = QtWidgets.QFormLayout
QHBoxLayout = QtWidgets.QHBoxLayout
QIcon = QtGui.QIcon
QPainter = QtGui.QPainter
QFont = QtGui.QFont
QLabel = QtWidgets.QLabel
QLineEdit = QtWidgets.QLineEdit
QMenu = QtWidgets.QMenu
QMessageBox = QtWidgets.QMessageBox
QPixmap = QtGui.QPixmap
QProgressBar = QtWidgets.QProgressBar
QPushButton = QtWidgets.QPushButton
QScrollArea = QtWidgets.QScrollArea
QSpinBox = QtWidgets.QSpinBox
QSystemTrayIcon = QtWidgets.QSystemTrayIcon
QVBoxLayout = QtWidgets.QVBoxLayout
QWidget = QtWidgets.QWidget
Qt = QtCore.Qt


# --------------------------------------------------------------------------
# configuration and logging
# --------------------------------------------------------------------------

def valid_tunnel_provider(value):
    """The named tunnel provider if it is one we offer, else Cloudflare."""
    return value if value in dict(TUNNEL_PROVIDERS) else "cloudflare"


def normalize_window_geometry(geo):
    """A Preferences-window geometry dict clamped to sane bounds, or None.

    Anything unusable (missing keys, text, an absurd size) reads as "no
    saved geometry", so a hand-edited or stale config can never wedge the
    window somewhere it cannot be recovered from.
    """
    if not isinstance(geo, dict):
        return None
    try:
        values = {key: int(geo[key]) for key in ("x", "y", "width", "height")}
    except (KeyError, TypeError, ValueError):
        return None
    if any(isinstance(geo[key], bool) for key in values):
        return None
    if not (80 <= values["width"] <= 10000
            and 80 <= values["height"] <= 10000):
        return None
    values["width"] = min(max(values["width"], 620), 3840)
    values["height"] = min(max(values["height"], 440), 2160)
    values["x"] = min(max(values["x"], -10000), 10000)
    values["y"] = min(max(values["y"], -10000), 10000)
    return values


def clamp_geometry_to_screen(geo, screen):
    """Pull a saved geometry back onto `screen` (x, y, width, height).

    A window saved on a monitor that has since been unplugged would
    otherwise reopen off-screen; keep its size where it fits and move it
    inside the screen it belongs to (or the first screen there is).
    """
    geo = normalize_window_geometry(geo)
    if geo is None or not screen:
        return geo
    try:
        sx, sy, sw, sh = (int(v) for v in screen)
    except (TypeError, ValueError):
        return geo
    if sw <= 0 or sh <= 0:
        return geo
    geo["width"] = min(geo["width"], sw)
    geo["height"] = min(geo["height"], sh)
    geo["x"] = min(max(geo["x"], sx), sx + sw - 100)
    geo["y"] = min(max(geo["y"], sy), sy + sh - 100)
    return geo


def write_tunnel_state_file(url="", provider=None, active=False,
                            hide_logs_on_public=None,
                            disable_upload_on_public=None):
    """Publish the live tunnel state for serve.py (see TUNNEL_STATE_FILE).

    Written atomically (a temp file replaced into place) so the server never
    reads a half-written file. Failures are logged and swallowed: a tunnel
    that works but cannot publish its URL must not take the tray down.
    """
    payload = {"url": url or "", "provider": provider or "",
               "active": bool(active and url), "pid": os.getpid()}
    if hide_logs_on_public is not None:
        payload["hide_logs_on_public"] = bool(hide_logs_on_public)
    if disable_upload_on_public is not None:
        payload["disable_upload_on_public"] = bool(disable_upload_on_public)
    tmp = TUNNEL_STATE_FILE + ".tmp"
    try:
        os.makedirs(os.path.dirname(os.path.abspath(TUNNEL_STATE_FILE)),
                    exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        os.replace(tmp, TUNNEL_STATE_FILE)
        return True
    except OSError as exc:
        log_error("could not write tunnel state file: %s", exc)
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def _both_basename(path):
    """The last component of a path, splitting on BOTH '/' and '\\'.

    os.path.basename only splits on the host separator, so a config written
    on Windows ("D:\\Music\\Hindi") would name a share after the whole
    string on Linux/macOS (and vice versa). A bare drive root ("D:") or
    filesystem root reads as "" so callers fall back to a plain name.
    """
    trimmed = (path or "").strip().strip('"').rstrip("\\/")
    if not trimmed or re.fullmatch(r"[A-Za-z]:", trimmed):
        return ""
    parts = [part for part in re.split(r"[\\/]+", trimmed) if part]
    return parts[-1] if parts else ""


def normalize_shares(shares, fallback_path=None):
    """Clean a [{name, path, enabled}] list: names unique, paths never empty."""
    out, seen = [], set()
    for item in (shares or []):
        enabled = True
        if isinstance(item, str):
            name, sep, path = item.partition("=")
            if not sep:
                path, name = item, ""
        else:
            name = str((item or {}).get("name") or "")
            path = str((item or {}).get("path") or "")
            if item is not None and "enabled" in item:
                enabled = bool(item.get("enabled"))
        name, path = name.strip(), path.strip().strip('"')
        if not path:
            continue
        if not name:
            name = _both_basename(path) or "folder"
        base = name
        count = 2
        while name.lower() in seen:
            name = "%s%d" % (base, count)
            count += 1
        seen.add(name.lower())
        entry = {"name": name, "path": path}
        if not enabled:
            entry["enabled"] = False
        out.append(entry)
    if not out and fallback_path:
        name = _both_basename(fallback_path) or "folder"
        out.append({"name": name, "path": fallback_path})
    return out


def enabled_shares(cfg):
    """Return only shares that are enabled."""
    return [s for s in (cfg.get("shares") or []) if s.get("enabled", True)]


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    target = CONFIG_PATH
    if target == DEFAULT_CONFIG_PATH and not os.path.isfile(target):
        # a config from before the per-platform config dir existed, or the
        # copy shipped in assets/ by very old builds
        for candidate in (os.path.join(LEGACY_USER_CONFIG_DIR,
                                       "tray-config.json"),
                          LEGACY_CONFIG_PATH):
            if candidate != target and os.path.isfile(candidate):
                target = candidate
                break
    try:
        with open(target, "r", encoding="utf-8") as f:
            stored = json.load(f)
        for key in cfg:
            if stored.get(key) is not None:
                cfg[key] = stored[key]
    except (OSError, ValueError):
        pass
    cfg["shares"] = normalize_shares(cfg.get("shares"),
                                     cfg.get("folder") or DEFAULT_FOLDER)
    try:
        cfg["port"] = int(cfg["port"])
    except (TypeError, ValueError):
        cfg["port"] = DEFAULT_CONFIG["port"]
    cfg["tunnel_provider"] = valid_tunnel_provider(cfg.get("tunnel_provider"))
    cfg["tunnel_enabled"] = bool(cfg.get("tunnel_enabled"))
    cfg["hide_logs_on_public"] = bool(cfg.get("hide_logs_on_public", True))
    cfg["disable_upload_on_public"] = bool(
        cfg.get("disable_upload_on_public", False))
    cfg["preferences_geometry"] = normalize_window_geometry(
        cfg.get("preferences_geometry"))
    return cfg


def save_config(cfg):
    try:
        os.makedirs(os.path.dirname(os.path.abspath(CONFIG_PATH)), exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        return True
    except OSError:
        return False


def default_upload_folder(cfg):
    """Uploads default to the first enabled served folder's UPLOADS subfolder."""
    for share in (enabled_shares(cfg) or cfg.get("shares") or []):
        path = (share.get("path") or "").strip().strip('"')
        if path:
            return os.path.join(path.rstrip("\\/"), "UPLOADS")
    return None


def upload_folder(cfg):
    """The folder uploads land in: the preference, or its default (None if disabled)."""
    if not cfg.get("upload_enabled", True):
        return None
    chosen = (cfg.get("upload_folder") or "").strip().strip('"')
    return chosen or default_upload_folder(cfg)


def setup_tray_log():
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
    except OSError:
        return False
    TLOG.setLevel(logging.DEBUG)
    TLOG.propagate = False
    for handler in list(TLOG.handlers):
        TLOG.removeHandler(handler)
        handler.close()
    try:
        from logging.handlers import TimedRotatingFileHandler
        handler = TimedRotatingFileHandler(TRAY_LOG, when="midnight",
                                           backupCount=LOG_BACKUPS,
                                           encoding="utf-8")
        handler.suffix = "%Y-%m-%d"
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-7s %(message)s"))
        TLOG.addHandler(handler)
        return True
    except OSError:
        return False


def log_error(message, *args):
    if not TLOG.handlers:
        setup_tray_log()
    try:
        TLOG.error(message, *args)
    except Exception:
        pass


def emoji_icon(char, size=16):
    """Draw one emoji into a small pixmap so menu labels line up."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    if sys.platform == "win32":
        family = "Segoe UI Emoji"
    elif sys.platform == "darwin":
        family = "Apple Color Emoji"
    else:
        family = "Noto Color Emoji"
    font = QtGui.QFont(family)
    font.setPixelSize(max(8, size - 3))
    painter.setFont(font)
    painter.setPen(QColor("#e6e6e6"))
    painter.drawText(pm.rect(), Qt.AlignCenter, char)
    painter.end()
    return QIcon(pm)


def svg_menu_icon(name, fallback_char="", size=16, color="#e6e6e6"):
    """Render a named SVG icon from myftp.icons into a crisp QIcon.

    Falls back to emoji_icon if the Qt binding does not ship QtSvg or if
    myftp.icons cannot be imported (e.g. stripped test environments).
    """
    try:
        scripts_dir = os.path.join(SCRIPT_DIR, "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from myftp.icons import svg_document
        svg_bytes = svg_document(name, color=color, size=size * 2).encode("utf-8")
        qsvg = __import__(QT_NAME + ".QtSvg", fromlist=["QSvgRenderer"])
        renderer = qsvg.QSvgRenderer(QtCore.QByteArray(svg_bytes))
        if renderer.isValid():
            pm = QPixmap(size * 2, size * 2)
            pm.fill(Qt.transparent)
            painter = QPainter(pm)
            renderer.render(painter)
            painter.end()
            if hasattr(pm, "setDevicePixelRatio"):
                pm.setDevicePixelRatio(2.0)
            return QIcon(pm)
    except Exception:
        pass
    return emoji_icon(fallback_char or "?", size=size)


def tray_icon(public=False):
    if os.path.isfile(ICON_FILE):
        base = QIcon(ICON_FILE)
        if not public:
            return base
        size = 64
        pm = base.pixmap(size, size)
    else:
        size = 64
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.Antialiasing)
        m = size * 0.03
        painter.setBrush(QColor("#2563eb"))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(m, m, size - 2 * m, size - 2 * m,
                                size * 0.22, size * 0.22)
        inner = size * 0.06
        painter.setBrush(QColor("#1e40af"))
        painter.drawRoundedRect(inner, inner, size - 2 * inner, size - 2 * inner,
                                size * 0.18, size * 0.18)
        bar_w, bar_h = size * 0.62, size * 0.14
        bar_x = size * 0.19
        for y in (size * 0.26, size * 0.56):
            painter.setBrush(QColor("#ffffff"))
            painter.drawRoundedRect(bar_x, y, bar_w, bar_h, bar_h / 2, bar_h / 2)
        painter.setBrush(QColor("#4ade80"))
        painter.drawRoundedRect(bar_x + size * 0.08, size * 0.30,
                                size * 0.06, size * 0.06, 1, 1)
        painter.setBrush(QColor("#cbd5e1"))
        painter.drawRoundedRect(bar_x + size * 0.08, size * 0.60,
                                size * 0.06, size * 0.06, 1, 1)
        painter.setPen(QColor("#cbd5e1"))
        painter.drawLine(size * 0.52, size * 0.33, size * 0.72, size * 0.33)
        painter.drawLine(size * 0.52, size * 0.63, size * 0.72, size * 0.63)
        painter.end()
        if not public:
            return QIcon(pm)

    # Overlay a bright green "public" globe badge in the bottom-right corner
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing)
    bx, by, br = int(size * 0.72), int(size * 0.72), int(size * 0.26)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#171a21"))
    painter.drawEllipse(bx - br - 3, by - br - 3, (br + 3) * 2, (br + 3) * 2)
    painter.setBrush(QColor("#22c55e"))
    painter.drawEllipse(bx - br, by - br, br * 2, br * 2)
    painter.setPen(QColor("#ffffff"))
    painter.setBrush(Qt.transparent)
    painter.drawEllipse(bx - br + 4, by - br + 4, (br - 4) * 2, (br - 4) * 2)
    painter.drawLine(bx - br + 4, by, bx + br - 4, by)
    painter.drawLine(bx, by - br + 4, bx, by + br - 4)
    painter.end()
    return QIcon(pm)


# --------------------------------------------------------------------------
# start at login (Windows Startup shortcut / XDG autostart / launchd plist)
# --------------------------------------------------------------------------

def startup_lnk():
    """The Windows Startup-folder shortcut (Windows branch of autostart)."""
    base = os.path.join(os.environ.get("APPDATA", ""), "Microsoft",
                        "Windows", "Start Menu", "Programs", "Startup")
    return os.path.join(base, "my-ftp-tray.lnk")


def autostart_path():
    """The login item set_autostart() creates, wherever this platform keeps it."""
    if sys.platform == "win32":
        return startup_lnk()
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library",
                            "LaunchAgents", "com.myftp.tray.plist")
    base = os.environ.get("XDG_CONFIG_HOME") \
        or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "autostart", "my-ftp-tray.desktop")


def _tray_command(config):
    """How the tray itself is launched (frozen exe, or python + tray.pyw)."""
    if FROZEN:
        cmd = [sys.executable]
    else:
        cmd = [sys.executable, os.path.abspath(__file__)]
    for share in enabled_shares(config):
        cmd += ["--share", "%s=%s" % (share["name"], share["path"])]
    cmd += ["--host", str(config["host"]), "--port", str(config["port"])]
    return cmd


def set_autostart(enabled, config, parent=None):
    lnk = autostart_path()
    if not enabled:
        try:
            if os.path.exists(lnk):
                os.remove(lnk)
            return True
        except OSError as exc:
            warn(parent, "Could not remove the startup item: %s" % exc)
            return False
    try:
        os.makedirs(os.path.dirname(lnk), exist_ok=True)
    except OSError as exc:
        warn(parent, "Could not reach the folder for the startup item: %s"
             % exc)
        return False
    if sys.platform == "darwin":
        # launchd agent: an argument array, so no shell quoting anywhere
        log_file = os.path.join(LOG_DIR, "tray-autostart.log")
        payload = {
            "Label": "com.myftp.tray",
            "ProgramArguments": _tray_command(config),
            "WorkingDirectory": SCRIPT_DIR,
            "RunAtLoad": True,
            "ProcessType": "Background",
            "StandardOutPath": log_file,
            "StandardErrorPath": log_file,
        }
        try:
            with open(lnk, "wb") as f:
                f.write(plistlib.dumps(payload))
        except OSError as exc:
            warn(parent, "Could not add the startup item: %s" % exc)
            return False
        return True
    if sys.platform != "win32":
        # XDG autostart entry (Linux and other Unix desktops)
        lines = [
            "[Desktop Entry]",
            "Type=Application",
            "Version=1.0",
            "Name=myFTP Tray",
            "Comment=my-ftp tray server - serve local folders over HTTP",
            "Exec=" + shlex.join(_tray_command(config)),
            "Icon=" + os.path.join(ASSETS_DIR, "icon.png"),
            "Terminal=false",
            "Categories=Network;FileTransfer;",
            "X-GNOME-Autostart-enabled=true",
            "",
        ]
        try:
            with open(lnk, "w", encoding="utf-8", newline="\n") as f:
                f.write("\n".join(lines))
        except OSError as exc:
            warn(parent, "Could not add the startup item: %s" % exc)
            return False
        return True
    if FROZEN:
        # the shortcut points straight at the tray exe; the share/port
        # arguments are its command line
        target_path = sys.executable
        arg_prefix = ""
    else:
        target_path = os.path.join(os.path.dirname(sys.executable),
                                   "pythonw.exe")
        if not os.path.isfile(target_path):
            target_path = sys.executable
        arg_prefix = '"%s" ' % os.path.abspath(__file__).replace("'", "''")
    args = ' '.join('--share "%s=%s"' % (share["name"], share["path"])
                    for share in enabled_shares(config))
    args += ' --host %s --port %s' % (config["host"], config["port"])
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "$sh = New-Object -COMObject WScript.Shell; "
        "$sc = $sh.CreateShortcut('%s'); "
        "$sc.TargetPath = '%s'; "
        "$sc.Arguments = '%s%s'; "
        "$sc.WorkingDirectory = '%s'; "
        "$sc.Description = 'my-ftp tray server'; "
        "$sc.Save();" % (lnk.replace("'", "''"),
                         target_path.replace("'", "''"),
                         arg_prefix.replace("'", "''"),
                         args.replace("'", "''"),
                         SCRIPT_DIR.replace("'", "''")))
    try:
        run_hidden(["powershell", "-NoProfile", "-ExecutionPolicy",
                    "Bypass", "-Command", script], timeout=60)
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        warn(parent, "Could not add the startup item: %s" % exc)
        return False


def run_hidden(cmd, timeout=60):
    """Run a child process without flashing a console window over the GUI."""
    kwargs = {}
    creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if creation:
        kwargs["creationflags"] = creation
    return subprocess.run(cmd, timeout=timeout, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, **kwargs)


def warn(parent, text, title="myFTP"):
    QMessageBox.warning(parent, title, text)


# --------------------------------------------------------------------------
# preferences window
# --------------------------------------------------------------------------

class PreferencesDialog(QDialog):
    """Folder list (name -> folder), port and startup settings.

    Each row is one served folder: the name becomes its top level in the web
    UI, so every row needs both a name and a folder.
    """

    # first-open size, and the floor a shrunk window may not cross; every
    # component except the folder list keeps this height at any window size
    DEFAULT_WIDTH = 680
    DEFAULT_HEIGHT = 616
    MINIMUM_WIDTH = 620
    MINIMUM_HEIGHT = 516

    def __init__(self, config, autostart_on, parent=None):
        super().__init__(parent)
        self.setWindowTitle("myFTP preferences")
        self.setWindowIcon(tray_icon())
        self.setMinimumWidth(self.MINIMUM_WIDTH)
        self.setMinimumHeight(self.MINIMUM_HEIGHT)
        # reopen where the window was last closed, when that place is still
        # usable; the geometry is written back by done()/closeEvent below
        self.window_geometry = clamp_geometry_to_screen(
            normalize_window_geometry(config.get("preferences_geometry")),
            self._screen_rect())
        if self.window_geometry:
            self.resize(self.window_geometry["width"],
                        self.window_geometry["height"])
            self.move(self.window_geometry["x"], self.window_geometry["y"])
        else:
            self.resize(self.DEFAULT_WIDTH, self.DEFAULT_HEIGHT)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        self.rows = []
        picker = QVBoxLayout()
        # fixed spacing: rows are packed at the top instead of being stretched
        # apart by whatever height the scroll area happens to have
        picker.setSpacing(6)
        picker.setContentsMargins(0, 0, 0, 0)
        self.picker = picker
        for share in config["shares"]:
            picker.addLayout(self._share_row(
                share["name"], share["path"], share.get("enabled", True)))
        picker.addStretch(1)

        add_row = self._fixed_height(QPushButton("Add folder"))
        add_row.clicked.connect(self.add_share)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setMinimumHeight(160)
        # the folder list is the ONE part of this window that grows and
        # shrinks with it: every other row is a fixed height at a fixed
        # spacing, so resizing never spreads the components apart
        scroll.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                             QtWidgets.QSizePolicy.Expanding)
        self.scroll = scroll
        holder = QWidget()
        holder.setLayout(picker)
        scroll.setWidget(holder)

        # plain label + field rows at a fixed spacing (a QFormLayout hands
        # spare height to its fields, which is what used to stretch the gaps
        # between components whenever the window was resized)
        form = QVBoxLayout()
        form.setSpacing(8)
        form.setContentsMargins(0, 0, 0, 0)

        def add_field_row(label_text, field, top_aligned=False):
            row = QHBoxLayout()
            row.setSpacing(12)
            row.setContentsMargins(0, 0, 0, 0)
            label = QLabel(label_text)
            label.setFixedWidth(140)
            if top_aligned:
                label.setAlignment(getattr(Qt, "AlignTop", Qt.AlignCenter))
            row.addWidget(label)
            if isinstance(field, QHBoxLayout):
                row.addLayout(field, 1)
            else:
                row.addWidget(field, 1)
            form.addLayout(row)
            return row

        add_field_row("Served folders:", scroll, top_aligned=True)
        add_field_row("", add_row)

        self.port_spin = self._fixed_height(QSpinBox())
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(int(config["port"]))
        add_field_row("Port:", self.port_spin)

        # one uploads folder for the whole app; the browser shows it as an
        # "Uploads" tile on the home page, never as a served folder
        upload_on = bool(config.get("upload_enabled", True))
        self.upload_enabled_box = self._fixed_height(
            QCheckBox("Enable uploads"))
        self.upload_enabled_box.setChecked(upload_on)
        add_field_row("", self.upload_enabled_box)

        self.upload_edit = QLineEdit(
            config.get("upload_folder") or default_upload_folder(config) or "")
        self.upload_edit.setPlaceholderText(
            "blank = <first served folder>\\UPLOADS")
        self.upload_edit.setFixedHeight(self.ROW_HEIGHT)
        upload_browse = QPushButton("Browse...")
        upload_browse.setFixedHeight(self.ROW_HEIGHT)
        upload_browse.clicked.connect(lambda: self.browse(self.upload_edit))
        self.upload_edit.setEnabled(upload_on)
        upload_browse.setEnabled(upload_on)
        self.upload_enabled_box.toggled.connect(
            lambda on: (self.upload_edit.setEnabled(on),
                        upload_browse.setEnabled(on)))
        upload_row = QHBoxLayout()
        upload_row.setSpacing(6)
        upload_row.setContentsMargins(0, 0, 0, 0)
        upload_row.addWidget(self.upload_edit, 1)
        upload_row.addWidget(upload_browse)
        add_field_row("Uploads folder:", upload_row)

        self.autostart_box = self._fixed_height(
            QCheckBox("Start my-ftp with Windows" if sys.platform == "win32"
                      else "Start my-ftp at login"))
        self.autostart_box.setChecked(bool(autostart_on))
        add_field_row("", self.autostart_box)

        # the logs name local paths and every request; keep them off the
        # public tunnel URL unless this is unchecked (serve.py enforces it)
        self.hide_logs_box = self._fixed_height(QCheckBox(
            "Hide server logs on the public tunnel URL"))
        self.hide_logs_box.setChecked(
            bool(config.get("hide_logs_on_public", True)))
        add_field_row("", self.hide_logs_box)

        # optionally refuse uploads arriving over the public tunnel URL
        # while keeping LAN uploads working
        self.disable_upload_public_box = self._fixed_height(QCheckBox(
            "Disable uploads on the public tunnel URL"))
        self.disable_upload_public_box.setChecked(
            bool(config.get("disable_upload_on_public", False)))
        add_field_row("", self.disable_upload_public_box)

        layout.addLayout(form, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _fixed_height(self, widget):
        """One even row height, and a vertical size policy that refuses to
        grow when the window does."""
        widget.setFixedHeight(self.ROW_HEIGHT)
        widget.setSizePolicy(QtWidgets.QSizePolicy.Preferred,
                             QtWidgets.QSizePolicy.Fixed)
        return widget

    @staticmethod
    def _screen_rect():
        """(x, y, width, height) of the primary screen, or None."""
        try:
            screen = QApplication.primaryScreen()
            rect = screen.availableGeometry() if screen is not None else None
            if rect is None:
                return None
            values = (rect.x(), rect.y(), rect.width(), rect.height())
        except Exception:
            return None
        if all(isinstance(v, int) and not isinstance(v, bool) for v in values):
            return values
        return None

    def _remember_geometry(self):
        try:
            geo = {"x": self.x(), "y": self.y(),
                   "width": self.width(), "height": self.height()}
        except Exception:
            return
        normalized = normalize_window_geometry(geo)
        if normalized:
            self.window_geometry = normalized

    def done(self, result):
        self._remember_geometry()
        super().done(result)

    def closeEvent(self, event):
        self._remember_geometry()
        super().closeEvent(event)

    ROW_HEIGHT = 26                 # one even height for every row

    @staticmethod
    def folder_name(path):
        """The name a folder gets by default: its own folder name."""
        path = path.strip().strip('"').rstrip("\\/")
        return _both_basename(path) or path

    def _share_row(self, name="", path="", enabled=True):
        row = QHBoxLayout()
        row.setSpacing(6)
        row.setContentsMargins(0, 0, 0, 0)
        enabled_box = QCheckBox()
        enabled_box.setChecked(bool(enabled))
        enabled_box.setToolTip("Enable or disable serving this folder")
        name_edit = QLineEdit(name)
        name_edit.setPlaceholderText("Name (shown in the breadcrumb)")
        name_edit.setMaximumWidth(180)
        name_edit.setFixedHeight(self.ROW_HEIGHT)
        path_edit = QLineEdit(path)
        path_edit.setPlaceholderText("Folder path")
        path_edit.setFixedHeight(self.ROW_HEIGHT)
        state = QLabel()
        state.setFixedWidth(74)
        state.setFixedHeight(self.ROW_HEIGHT)
        browse = QPushButton("Browse...")
        browse.setFixedHeight(self.ROW_HEIGHT)
        browse.clicked.connect(
            lambda: self.browse(path_edit, name_edit))
        remove = QPushButton("Remove")
        remove.setFixedHeight(self.ROW_HEIGHT)
        remove.clicked.connect(lambda: self.remove_row(row, name_edit, path_edit))
        row.addWidget(enabled_box)
        row.addWidget(name_edit)
        row.addWidget(path_edit, 1)
        row.addWidget(state)
        row.addWidget(browse)
        row.addWidget(remove)
        self.rows.append((row, name_edit, path_edit, state, enabled_box))
        # a drive that is not connected is kept, only flagged
        path_edit.textChanged.connect(
            lambda: self._row_state(path_edit, state, name_edit))
        self._row_state(path_edit, state, name_edit)
        return row

    def _row_state(self, path_edit, state, name_edit=None):
        """Show whether a folder path is reachable right now, and fill in an
        empty name with the folder's own name."""
        path = path_edit.text().strip()
        if not path:
            state.setText("")
            state.setStyleSheet("")
            return
        if name_edit is not None and not name_edit.text().strip():
            name_edit.setText(self.folder_name(path))
        if os.path.isdir(path):
            state.setText("available")
            state.setStyleSheet("color:#4ade80;")
        else:
            state.setText("unavailable")
            state.setStyleSheet("color:#e05252;")

    def add_share(self):
        row = self._share_row()
        # new rows go above the trailing stretch, so spacing stays fixed
        self.picker.insertLayout(max(0, len(self.rows) - 1), row)
        row.itemAt(1).widget().setFocus()

    def remove_row(self, row, name_edit, path_edit):
        keep = [item for item in self.rows
                if name_edit not in item and path_edit not in item]
        self.rows = keep
        while row.count():
            item = row.takeAt(0)
            widget = item.widget()
            if widget:
                widget.setParent(None)
        self.picker.removeItem(row)     # the row itself goes too, gap and all

    def browse(self, path_edit, name_edit=None):
        folder = QFileDialog.getExistingDirectory(
            self, "Select the folder to serve", path_edit.text())
        if not folder:
            return
        path_edit.setText(folder)
        if name_edit is not None:
            # picking a folder names the row after it
            name_edit.setText(self.folder_name(folder))

    def values(self):
        shares = []
        for item in self.rows:
            name_edit, path_edit = item[1], item[2]
            enabled_box = item[4] if len(item) > 4 else None
            name = name_edit.text().strip()
            path = path_edit.text().strip()
            if name and path:
                entry = {"name": name, "path": path}
                if enabled_box is not None and not enabled_box.isChecked():
                    entry["enabled"] = False
                shares.append(entry)
        upload_box = getattr(self, "upload_enabled_box", None)
        hide_box = getattr(self, "hide_logs_box", None)
        disable_upload_box = getattr(self, "disable_upload_public_box", None)
        return {
            "shares": shares,
            "port": int(self.port_spin.value()),
            "upload_folder": self.upload_edit.text().strip(),
            "upload_enabled": (upload_box.isChecked()
                               if upload_box is not None else True),
            "autostart": self.autostart_box.isChecked(),
            "hide_logs_on_public": (hide_box.isChecked()
                                    if hide_box is not None else True),
            "disable_upload_on_public": (disable_upload_box.isChecked()
                                         if disable_upload_box is not None
                                         else False),
        }


# --------------------------------------------------------------------------
# public tunnel (Cloudflare Quick Tunnel)
# --------------------------------------------------------------------------

def cloudflared_exe_name():
    return "cloudflared.exe" if sys.platform == "win32" else "cloudflared"


def find_cloudflared():
    """Return the path to an existing cloudflared binary, or None."""
    found = shutil.which("cloudflared")
    if found:
        return found
    exe = cloudflared_exe_name()
    for candidate in (
        os.path.join(TUNNEL_BIN_DIR, exe),
        os.path.join(SCRIPT_DIR, "lib", "cloudflared", exe),
    ):
        # a leftover download that lost its executable bit (or was written
        # by something else) must not shadow a fresh download off-Windows
        if os.path.isfile(candidate) and (
                sys.platform == "win32" or os.access(candidate, os.X_OK)):
            return candidate
    return None


def cloudflared_download_url():
    """Official GitHub release URL for the current OS and architecture."""
    machine = (platform.machine() or "").lower()
    if "arm64" in machine or "aarch64" in machine:
        arch = "arm64"
    elif machine.startswith("arm"):
        arch = "arm"          # 32-bit Linux (cloudflared-linux-arm)
    elif machine in ("x86", "i386", "i686"):
        arch = "386"
    else:
        arch = "amd64"
    if sys.platform == "win32":
        os_name = "windows"
    elif sys.platform == "darwin":
        os_name = "darwin"
    else:
        os_name = "linux"
    suffix = ".exe" if sys.platform == "win32" else ""
    return ("https://github.com/cloudflare/cloudflared/releases/latest/"
            "download/cloudflared-%s-%s%s" % (os_name, arch, suffix))


def find_tailscale():
    """Return the path to an existing tailscale CLI binary, or None."""
    found = shutil.which("tailscale")
    if found:
        return found
    candidates = []
    if sys.platform == "win32":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        candidates += [
            os.path.join(pf, "Tailscale", "tailscale.exe"),
            os.path.join(pf86, "Tailscale", "tailscale.exe"),
        ]
    elif sys.platform == "darwin":
        candidates += [
            "/Applications/Tailscale.app/Contents/MacOS/Tailscale",
            "/opt/homebrew/bin/tailscale",
            "/usr/local/bin/tailscale",
        ]
    for candidate in candidates:
        if os.path.isfile(candidate) and (
                sys.platform == "win32" or os.access(candidate, os.X_OK)):
            return candidate
    return None


def extract_tunnel_url(line, provider="cloudflare"):
    """Extract a public tunnel URL from cloudflared, serveo, or tailscale output."""
    if not line:
        return None
    if provider == "serveo":
        match = SERVEO_URL_RE.search(line)
        return match.group(0) if match else None
    if provider in ("tailscale", "tailscale-serve"):
        match = TAILSCALE_URL_RE.search(line)
        return match.group(0) if match else None
    match = TUNNEL_URL_RE.search(line)
    return match.group(0) if match else None


def _flush_dns_cache():
    """Best-effort flush of the local Windows DNS cache after a lookup miss."""
    if sys.platform != "win32":
        return
    try:
        subprocess.run(
            ["ipconfig", "/flushdns"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        pass


def _resolve_via_doh(host, timeout=5):
    """Resolve an IPv4 address for host via Cloudflare DoH (by IP, no OS DNS)."""
    if not host:
        return None
    doh_url = "https://1.1.1.1/dns-query?name=%s&type=A" % urllib.parse.quote(host)
    req = urllib.request.Request(
        doh_url, method="GET",
        headers={"Accept": "application/dns-json", "User-Agent": "myFTP-probe"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        for ans in data.get("Answer") or ():
            if ans.get("type") == 1 and ans.get("data"):
                return str(ans["data"])
    except (urllib.error.URLError, OSError, ValueError):
        return None
    return None


def _probe_url_via_ip(url, ip, timeout=10):
    """Probe an HTTPS URL by connecting directly to ip with SNI and Host set."""
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname
    if not host or parsed.scheme != "https":
        return False
    path = parsed.path or "/"
    if parsed.query:
        path = "%s?%s" % (path, parsed.query)
    port = parsed.port or 443
    conn = None
    try:
        ctx = ssl.create_default_context()
        raw = socket.create_connection((ip, port), timeout=timeout)
        sock = ctx.wrap_socket(raw, server_hostname=host)
        conn = http.client.HTTPConnection(ip, port, timeout=timeout)
        conn.sock = sock
        conn.request("GET", path, headers={"Host": host, "User-Agent": "myFTP-probe"})
        resp = conn.getresponse()
        return resp.status < 500
    except (http.client.HTTPException, OSError, ValueError):
        return False
    finally:
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass


def probe_tunnel_url(url, timeout=10):
    """Return True once the public tunnel URL actually reaches our server.

    Cloudflare prints the trycloudflare.com URL before DNS propagation and
    edge registration finish, so hitting it immediately fails with DNS or
    5xx errors. A GET request to /?about=1&json=1 avoids listing folders
    while still proving the end-to-end route works (any status < 500 counts).

    If OS DNS fails with a real socket.gaierror on a trycloudflare.com host
    (common when Windows or an ISP resolver negatively caches an early
    NXDOMAIN), flush the local DNS cache and verify reachability via
    Cloudflare DoH (1.1.1.1) directly.
    """
    if not url:
        return False
    probe = url.rstrip("/") + "/?about=1&json=1"
    req = urllib.request.Request(
        probe, method="GET", headers={"User-Agent": "myFTP-probe"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", None)
            if status is None:
                status = resp.getcode()
            return (status or 200) < 500
    except urllib.error.HTTPError as exc:
        return exc.code < 500
    except urllib.error.URLError as exc:
        host = (urllib.parse.urlsplit(probe).hostname or "").lower()
        if (isinstance(exc.reason, socket.gaierror)
                and host.endswith(".trycloudflare.com")):
            _flush_dns_cache()
            ip = _resolve_via_doh(host, timeout=min(timeout, 5))
            if ip:
                return _probe_url_via_ip(probe, ip, timeout=timeout)
        return False
    except (OSError, ValueError):
        return False


class TunnelDialog(QDialog):
    """Dialog showing tunnel provider, progress, temporary URL, and stop."""

    def __init__(self, tray_app, parent=None):
        super().__init__(parent)
        self.tray = tray_app
        self.setWindowTitle("Public Tunnel")
        self.setWindowIcon(tray_icon())
        self.setMinimumWidth(500)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        provider_row = QHBoxLayout()
        provider_row.setSpacing(6)
        provider_row.addWidget(QLabel("Provider:"))
        self.provider_combo = QComboBox()
        for key, label in TUNNEL_PROVIDERS:
            self.provider_combo.addItem(label, key)
        idx = next((i for i, (k, _) in enumerate(TUNNEL_PROVIDERS)
                    if k == tray_app.tunnel_provider), 0)
        self.provider_combo.setCurrentIndex(idx)
        self.provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        provider_row.addWidget(self.provider_combo, 1)
        layout.addLayout(provider_row)

        self.status_label = QLabel("Starting tunnel...")
        self.status_label.setWordWrap(True)
        self._last_status = ""
        layout.addWidget(self.status_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(True)
        layout.addWidget(self.progress)

        url_row = QHBoxLayout()
        url_row.setSpacing(6)
        self.url_edit = QLineEdit()
        self.url_edit.setReadOnly(True)
        self.url_edit.setPlaceholderText("Waiting for temporary URL...")
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self._copy_url)
        self.open_btn = QPushButton("Open in browser")
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self._open_in_browser)
        url_row.addWidget(self.url_edit, 1)
        url_row.addWidget(self.copy_btn)
        url_row.addWidget(self.open_btn)
        layout.addLayout(url_row)

        # Public-tunnel safety toggles (same flags as in Preferences); kept
        # in sync live via tunnel-url.json so flipping one does not restart
        # the tunnel or rotate the temporary URL.
        cfg = getattr(tray_app, "config", {}) or {}
        self.hide_logs_box = QCheckBox(
            "Hide server logs on the public tunnel URL")
        self.hide_logs_box.setChecked(
            bool(cfg.get("hide_logs_on_public", True)))
        self.hide_logs_box.toggled.connect(
            lambda on: self._on_public_toggle("hide_logs_on_public", on))
        layout.addWidget(self.hide_logs_box)

        self.disable_upload_box = QCheckBox(
            "Disable uploads on the public tunnel URL")
        self.disable_upload_box.setChecked(
            bool(cfg.get("disable_upload_on_public", False)))
        self.disable_upload_box.toggled.connect(
            lambda on: self._on_public_toggle("disable_upload_on_public", on))
        layout.addWidget(self.disable_upload_box)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self._stop_tunnel)
        btn_row.addWidget(self.stop_btn)
        layout.addLayout(btn_row)

        self._copied_timer = QtCore.QTimer(self)
        self._copied_timer.setSingleShot(True)
        self._copied_timer.timeout.connect(lambda: self.copy_btn.setText("Copy"))

        self._poll_timer = QtCore.QTimer(self)
        self._poll_timer.setInterval(100)
        self._poll_timer.timeout.connect(self.sync_ui)
        self._poll_timer.start()
        self.sync_ui()
        self.adjustSize()

    def _on_public_toggle(self, key, checked):
        setter = getattr(self.tray, "set_public_option", None)
        if setter is not None:
            setter(key, bool(checked))

    def _on_provider_changed(self, index):
        provider = self.provider_combo.itemData(index)
        if not provider or provider == self.tray.tunnel_provider:
            return
        self.tray.switch_tunnel_provider(provider)
        self.sync_ui()

    def _copy_url(self):
        url = self.url_edit.text().strip()
        if not url:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(url)
        self.copy_btn.setText("Copied!")
        self._copied_timer.start(2000)

    def _open_in_browser(self):
        url = self.url_edit.text().strip()
        if url:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))
            self.hide()

    def _stop_tunnel(self):
        # the Stop button is the user switching the tunnel off, so it is
        # forgotten: a later restart must not bring it back on its own
        self.tray.stop_tunnel(announce=True, forget=True)
        self.hide()

    def closeEvent(self, event):
        self.hide()
        event.ignore()

    def sync_ui(self):
        snap = self.tray.tunnel_snapshot()
        st = snap["state"]
        prog = snap["progress"]
        url = snap["url"]
        err = snap["error"]
        prov = snap["provider"]
        bin_name = "tailscale" if prov in ("tailscale", "tailscale-serve") else "cloudflared"
        prov_name = {
            "serveo": "Serveo",
            "tailscale": "Tailscale",
            "tailscale-serve": "Tailscale Serve",
        }.get(prov, "Cloudflare")
        note = snap.get("note")
        if not isinstance(note, str):
            note = ""

        if st == "downloading":
            if note:
                status_text = note
            elif prog >= 0:
                status_text = "Downloading %s (%d%%)..." % (bin_name, prog)
            else:
                status_text = "Downloading %s..." % bin_name
        elif st == "connecting":
            status_text = note or ("Starting %s tunnel..." % prov_name)
        elif st == "verifying":
            status_text = note or (
                "Waiting for %s tunnel to become reachable..." % prov_name)
        elif st == "active":
            status_text = (
                "%s tunnel is active. Anyone with this temporary URL can "
                "access your shared folders:" % prov_name)
        elif st == "error":
            status_text = "Tunnel failed: %s" % (err or "unknown error")
        elif st == "stopped":
            status_text = "Tunnel stopped."
        else:
            status_text = "Ready."

        if status_text != getattr(self, "_last_status", None):
            self._last_status = status_text
            self.status_label.setText(status_text)
            self.adjustSize()

        if prog < 0:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 100)
            self.progress.setValue(prog)

        if self.url_edit.text() != url:
            self.url_edit.setText(url)
        self.copy_btn.setEnabled(bool(url) and st == "active")
        self.open_btn.setEnabled(bool(url) and st == "active")
        self.stop_btn.setEnabled(
            st in ("downloading", "connecting", "verifying", "active"))
        cfg = getattr(self.tray, "config", None)
        if isinstance(cfg, dict):
            for attr, key, default in (
                ("hide_logs_box", "hide_logs_on_public", True),
                ("disable_upload_box", "disable_upload_on_public", False),
            ):
                box = getattr(self, attr, None)
                if box is None:
                    continue
                want = bool(cfg.get(key, default))
                is_checked = getattr(box, "isChecked", None)
                if callable(is_checked) and is_checked() != want:
                    blocker = getattr(box, "blockSignals", None)
                    if callable(blocker):
                        blocker(True)
                    try:
                        box.setChecked(want)
                    finally:
                        if callable(blocker):
                            blocker(False)


# --------------------------------------------------------------------------
# tray app
# --------------------------------------------------------------------------

class TrayApp(QSystemTrayIcon):
    def __init__(self, config):
        super().__init__()
        self.config = config
        self.proc = None
        self.tunnel_proc = None
        self.tunnel_dialog = None
        self._tunnel_lock = threading.Lock()
        self._tunnel_gen = 0
        self._tunnel_thread = None
        self.tunnel_provider = valid_tunnel_provider(
            config.get("tunnel_provider"))
        self.tunnel_state = "idle"
        self.tunnel_progress = 0
        self.tunnel_url = ""
        self.tunnel_error = ""
        self.tunnel_note = ""
        self.setIcon(tray_icon())
        self.setToolTip(self._tip())
        self.activated.connect(self._on_activated)

        self.act_open = QAction(svg_menu_icon("globe", chr(0x1F310)), "Open in browser", self)
        self.act_open.triggered.connect(self.open_browser)
        self.act_tunnel = QAction(svg_menu_icon("link", chr(0x1F517)), "Public Tunnel...", self)
        self.act_tunnel.triggered.connect(self.show_tunnel)
        self.act_start = QAction(svg_menu_icon("play", chr(0x25B6) + chr(0xFE0F)), "Start server", self)
        self.act_start.triggered.connect(self.start_server)
        self.act_stop = QAction(svg_menu_icon("stop", chr(0x23F9) + chr(0xFE0F)), "Stop server", self)
        self.act_stop.triggered.connect(self.stop_server)
        self.act_restart = QAction(svg_menu_icon("refresh", chr(0x1F504)), "Restart myFTP", self)
        self.act_restart.triggered.connect(self.restart_app)
        self.act_prefs = QAction(svg_menu_icon("settings", chr(0x2699)), "Preferences...", self)
        self.act_prefs.triggered.connect(self.show_preferences)
        self.act_log = QAction(svg_menu_icon("scroll-text", chr(0x1F4DC)), "Open debug log", self)
        self.act_log.triggered.connect(self.open_log)
        self.act_about = QAction(svg_menu_icon("info", chr(0x2139) + chr(0xFE0F)), "About", self)
        self.act_about.triggered.connect(self.show_about)
        self.act_exit = QAction(svg_menu_icon("x", chr(0x274C)), "Exit", self)
        self.act_exit.triggered.connect(self.exit_app)

        menu = QMenu()
        menu.setStyleSheet(
            "QMenu{padding:4px;}"
            "QMenu::item{padding:5px 24px 5px 10px;margin:1px 4px;"
            "            border-radius:5px;}"
            "QMenu::item:selected{background-color:#2563eb;color:#ffffff;}"
            "QMenu::item:pressed{background-color:#1d4ed8;}"
            "QMenu::item:disabled{color:#6b7280;}"
            "QMenu::item:disabled:selected{background-color:#2b3240;color:#6b7280;}"
            "QMenu::separator{height:1px;margin:3px 8px;background:#2b3240;}")
        menu.addAction(self.act_open)
        menu.addAction(self.act_tunnel)
        menu.addSeparator()
        menu.addAction(self.act_start)
        menu.addAction(self.act_stop)
        menu.addSeparator()
        menu.addAction(self.act_prefs)
        menu.addAction(self.act_log)
        menu.addAction(self.act_about)
        menu.addSeparator()
        menu.addAction(self.act_restart)
        menu.addAction(self.act_exit)
        self.setContextMenu(menu)
        self._refresh_actions()

        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._refresh_state)
        self.timer.start()
        self._last_running = self.running
        self._last_tunnel_running = self.tunnel_running
        self._last_tunnel_state = self.tunnel_state
        # no tunnel is live in this fresh instance yet: clear any stale URL
        # a previous instance published, so Share never copies a dead link
        write_tunnel_state_file(
            "", self.tunnel_provider, False,
            hide_logs_on_public=self.config.get("hide_logs_on_public", True),
            disable_upload_on_public=self.config.get(
                "disable_upload_on_public", False))

    # ---- helpers -------------------------------------------------------
    def _tip(self):
        state = "running" if self.running else "stopped"
        if self.tunnel_running:
            state += ", PUBLIC"
        names = ", ".join(share["name"] for share in enabled_shares(self.config)) \
            or "(no folders)"
        return "my-ftp %s - %s (port %s)" % (state, names, self.config["port"])

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    @property
    def tunnel_running(self):
        return self.tunnel_proc is not None and self.tunnel_proc.poll() is None

    def _refresh_state(self):
        """Catch a server or tunnel that exited on its own and refresh the tray."""
        snap = self.tunnel_snapshot()
        if (snap["state"] == "active" and snap["url"]
                and getattr(self, "_last_tunnel_state", None) != "active"):
            # the moment a (possibly restarted) tunnel goes live, say so with
            # its new URL - after a restart the URL is never the old one
            self.notify("Public tunnel active: %s" % snap["url"])
        self._last_tunnel_state = snap["state"]
        if (self.running != self._last_running
                or self.tunnel_running != self._last_tunnel_running):
            self._after_state_change()

    def _refresh_actions(self):
        self.act_stop.setEnabled(self.running)
        if hasattr(self, "act_tunnel"):
            self.act_tunnel.setText(
                "Public Tunnel (Active)..." if self.tunnel_running
                else "Public Tunnel...")

    def notify(self, text, warning=False):
        self.showMessage("myFTP", text,
                         QSystemTrayIcon.Warning if warning
                         else QSystemTrayIcon.Information, 4000)

    def open_browser(self):
        url = "http://127.0.0.1:%d/" % self.config["port"]
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(url))

    def open_log(self):
        log = os.path.join(LOG_DIR, "serve-debug.log")
        if not os.path.isfile(log):
            self.notify("No debug log yet - start the server first", True)
            return
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(log))

    def _on_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            if self.running or self.start_server():
                self.open_browser()

    # ---- server control ------------------------------------------------
    def port_busy(self):
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            return s.connect_ex(("127.0.0.1", self.config["port"])) == 0

    def start_server(self, announce=True):
        if self.running:
            return True
        # frozen builds run the sibling server exe; source builds run
        # serve.py with this same interpreter
        server_target = SERVER_EXE if FROZEN else SERVE_PY
        if not os.path.isfile(server_target):
            self.notify("serve.py was not found next to tray.pyw", True)
            return False
        active_shares = enabled_shares(self.config)
        if not active_shares:
            self.notify("Enable at least one folder in Preferences first", True)
            return False
        if self.port_busy():
            # Give a recently stopped server a moment to release the port
            freed = False
            for _ in range(5):
                time.sleep(0.1)
                if not self.port_busy():
                    freed = True
                    break
            if not freed:
                self.notify("Port %d is already in use by another server."
                            % self.config["port"], True)
                return False
        cmd = [SERVER_EXE] if FROZEN else [sys.executable, SERVE_PY]
        for share in active_shares:
            cmd += ["--share", "%s=%s" % (share["name"], share["path"])]
        if not self.config.get("upload_enabled", True):
            cmd += ["--no-upload"]
        else:
            upload = upload_folder(self.config)
            if upload:
                cmd += ["--upload", upload]
        # hiding the logs on the public URL is the server default; only the
        # opt-out needs to ride along
        if not self.config.get("hide_logs_on_public", True):
            cmd += ["--show-logs-on-public"]
        # allowing uploads on the public URL is the server default; only the
        # opt-in disable flag needs to ride along
        if self.config.get("disable_upload_on_public", False):
            cmd += ["--disable-upload-on-public"]
        cmd += ["--host", self.config["host"],
                "--port", str(self.config["port"])]
        try:
            self.proc = subprocess.Popen(
                cmd, cwd=SCRIPT_DIR,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            log_error("could not start server: %s", exc)
            self.notify("Could not start the server: %s" % exc, True)
            self.proc = None
            return False
        if announce:
            names = ", ".join("/" + share["name"] for share in active_shares)
            self.notify("Serving %s on port %d"
                        % (names, self.config["port"]))
        if self.config.get("openOnStart"):
            self.open_browser()
        self._after_state_change()
        # a tunnel the user left on comes back with the server (after a tray
        # restart it gets a NEW URL, which _refresh_state announces); an
        # explicit Stop in the tunnel dialog clears this flag instead
        if self.config.get("tunnel_enabled") and not self.tunnel_running:
            self.start_tunnel()
        return True

    def stop_server(self, announce=True):
        self.stop_tunnel(announce=False)
        if self.running:
            try:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=5)
            except OSError as exc:
                log_error("could not stop server: %s", exc)
            if announce:
                self.notify("Server stopped")
        self.proc = None
        self._after_state_change()
        return True

    # ---- public tunnel -------------------------------------------------
    def tunnel_snapshot(self):
        with self._tunnel_lock:
            return {
                "provider": self.tunnel_provider,
                "state": self.tunnel_state,
                "progress": self.tunnel_progress,
                "url": self.tunnel_url,
                "error": self.tunnel_error,
                "note": (self.tunnel_note
                         if isinstance(getattr(self, "tunnel_note", ""), str)
                         else ""),
            }

    def _set_tunnel_state(self, state=None, progress=None, url=None,
                          error=None, note=None, gen=None):
        with self._tunnel_lock:
            if gen is not None and gen != self._tunnel_gen:
                return False
            if state is not None:
                self.tunnel_state = state
            if progress is not None:
                self.tunnel_progress = progress
            if url is not None:
                self.tunnel_url = url
            if error is not None:
                self.tunnel_error = error
            if note is not None:
                self.tunnel_note = note
            live_url = self.tunnel_url if self.tunnel_state == "active" else ""
            provider = self.tunnel_provider
        # publish only on a state/URL change, not on every progress tick of a
        # cloudflared download; serve.py reads this file for its Share bases
        if state is not None or url is not None:
            write_tunnel_state_file(
                live_url, provider, bool(live_url),
                hide_logs_on_public=self.config.get(
                    "hide_logs_on_public", True),
                disable_upload_on_public=self.config.get(
                    "disable_upload_on_public", False))
        return True

    def set_public_option(self, key, value):
        """Update a public-tunnel safety toggle live without restarting the
        tunnel or rotating the temporary URL."""
        self.config[key] = bool(value)
        if not save_config(self.config):
            self.notify("Could not save tray-config.json", True)
        snap = self.tunnel_snapshot()
        live_url = snap["url"] if snap["state"] == "active" else ""
        write_tunnel_state_file(
            live_url, snap["provider"], bool(live_url),
            hide_logs_on_public=self.config.get("hide_logs_on_public", True),
            disable_upload_on_public=self.config.get(
                "disable_upload_on_public", False))

    def show_tunnel(self):
        if not self.running and not self.start_server():
            return
        if self.tunnel_dialog is None:
            self.tunnel_dialog = TunnelDialog(self)
        snap = self.tunnel_snapshot()
        if not self.tunnel_running and snap["state"] not in (
                "downloading", "connecting", "verifying"):
            self.start_tunnel()
        self.tunnel_dialog.sync_ui()
        self.tunnel_dialog.show()
        self.tunnel_dialog.raise_()
        self.tunnel_dialog.activateWindow()

    def switch_tunnel_provider(self, provider):
        self.stop_tunnel(announce=False)
        self.tunnel_provider = provider
        self.start_tunnel(provider)

    def start_tunnel(self, provider=None):
        if provider:
            self.tunnel_provider = valid_tunnel_provider(provider)
        if self.tunnel_running:
            return True
        # remember the tunnel is wanted, so a tray restart (Preferences
        # save, Restart myFTP) brings it back instead of dropping the
        # public URL silently; only the dialog's Stop button forgets it
        self.config["tunnel_enabled"] = True
        self.config["tunnel_provider"] = self.tunnel_provider
        save_config(self.config)
        write_tunnel_state_file(
            "", self.tunnel_provider, False,
            hide_logs_on_public=self.config.get("hide_logs_on_public", True),
            disable_upload_on_public=self.config.get(
                "disable_upload_on_public", False))
        with self._tunnel_lock:
            self._tunnel_gen += 1
            gen = self._tunnel_gen
            self.tunnel_state = "connecting"
            self.tunnel_progress = -1
            self.tunnel_url = ""
            self.tunnel_error = ""
            self.tunnel_note = ""
        self._tunnel_thread = threading.Thread(
            target=self._run_tunnel,
            args=(int(self.config["port"]), self.tunnel_provider, gen),
            daemon=True)
        self._tunnel_thread.start()
        self._refresh_actions()
        return True

    def _download_file(self, url, dest, gen):
        tmp = dest + ".tmp"
        req = urllib.request.Request(url, headers={"User-Agent": "myFTP"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                with open(tmp, "wb") as f:
                    while gen == self._tunnel_gen:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        f.write(chunk)
                        done += len(chunk)
                        if total > 0:
                            pct = min(99, int(done * 100 / total))
                            self._set_tunnel_state(progress=pct, gen=gen)
            if gen != self._tunnel_gen:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                return None
            os.replace(tmp, dest)
            return dest
        except Exception as exc:
            try:
                if os.path.isfile(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            raise exc

    def _download_cloudflared(self, gen):
        self._set_tunnel_state(state="downloading", progress=0, note="", gen=gen)
        os.makedirs(TUNNEL_BIN_DIR, exist_ok=True)
        dest = os.path.join(TUNNEL_BIN_DIR, cloudflared_exe_name())
        out = self._download_file(cloudflared_download_url(), dest, gen)
        if out and sys.platform != "win32":
            os.chmod(out, 0o755)
        return out

    def _install_tailscale(self, gen):
        """Download and launch the official Tailscale installer on Windows."""
        if sys.platform != "win32":
            raise RuntimeError(
                "tailscale was not found (install from "
                "https://tailscale.com/download and sign in)")
        self._set_tunnel_state(
            state="downloading", progress=0, note="", gen=gen)
        os.makedirs(TUNNEL_BIN_DIR, exist_ok=True)
        dest = os.path.join(TUNNEL_BIN_DIR, "tailscale-setup.exe")
        out = self._download_file(TAILSCALE_WIN_INSTALLER_URL, dest, gen)
        if gen != self._tunnel_gen or not out:
            return None
        self._set_tunnel_state(
            state="connecting", progress=-1,
            note="Installing Tailscale (complete the installer prompt)...",
            gen=gen)
        try:
            proc = subprocess.Popen([out])
            while proc.poll() is None:
                if gen != self._tunnel_gen:
                    return None
                time.sleep(0.5)
        finally:
            try:
                if os.path.isfile(out):
                    os.remove(out)
            except OSError:
                pass
        # wait briefly for the service/binary path to settle after install
        deadline = time.monotonic() + 15.0
        while gen == self._tunnel_gen:
            exe = find_tailscale()
            if exe:
                return exe
            if time.monotonic() >= deadline:
                break
            time.sleep(0.5)
        raise RuntimeError(
            "Tailscale installation did not complete (please install from "
            "https://tailscale.com/download and try again)")

    def _ensure_tailscale_signed_in(self, exe, gen):
        """Run `tailscale up` if needed, opening the browser login URL once."""
        creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            st = subprocess.run(
                [exe, "status", "--json"], capture_output=True, text=True,
                timeout=10, creationflags=creation)
            if st.returncode == 0 and st.stdout:
                data = json.loads(st.stdout)
                if data.get("BackendState") == "Running":
                    return True
        except (OSError, subprocess.SubprocessError, ValueError):
            pass

        self._set_tunnel_state(
            state="connecting", progress=-1,
            note="Waiting for Tailscale sign-in in your browser...",
            gen=gen)
        opened = set()
        proc = subprocess.Popen(
            [exe, "up"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            creationflags=creation)
        try:
            if proc.stdout:
                for line in proc.stdout:
                    if gen != self._tunnel_gen:
                        proc.terminate()
                        return False
                    match = TAILSCALE_LOGIN_URL_RE.search(line)
                    if match:
                        login_url = match.group(0).rstrip(".,)")
                        if login_url not in opened:
                            opened.add(login_url)
                            try:
                                webbrowser.open(login_url)
                            except Exception:
                                pass
                            self._set_tunnel_state(
                                state="connecting", progress=-1,
                                note=("Sign in to Tailscale in your browser "
                                      "to continue..."),
                                gen=gen)
            rc = proc.wait()
            return rc == 0 and gen == self._tunnel_gen
        except Exception:
            try:
                proc.terminate()
            except OSError:
                pass
            return False

    def _run_tunnel(self, port, provider, gen):
        try:
            if provider == "serveo":
                exe = shutil.which("ssh")
                if not exe:
                    if sys.platform == "win32":
                        hint = ("install the OpenSSH client (Settings > "
                                "Apps > Optional features)")
                    else:
                        hint = "install openssh (brew/apt/dnf)"
                    raise RuntimeError(
                        "ssh was not found on PATH (%s)" % hint)
                cmd = [
                    exe,
                    "-o", "StrictHostKeyChecking=no",
                    "-o", "UserKnownHostsFile=" + os.devnull,
                    "-o", "ServerAliveInterval=30",
                    "-o", "ExitOnForwardFailure=yes",
                    "-T",
                    "-R", "80:127.0.0.1:%d" % port,
                    "serveo.net",
                ]
            elif provider in ("tailscale", "tailscale-serve"):
                exe = find_tailscale() or self._install_tailscale(gen)
                if gen != self._tunnel_gen or not exe:
                    return
                if not self._ensure_tailscale_signed_in(exe, gen):
                    if gen == self._tunnel_gen:
                        raise RuntimeError(
                            "Tailscale sign-in did not complete")
                    return
                subcmd = "serve" if provider == "tailscale-serve" else "funnel"
                cmd = [exe, subcmd, str(port)]
            else:
                exe = find_cloudflared() or self._download_cloudflared(gen)
                cmd = [exe, "tunnel", "--url", "http://127.0.0.1:%d" % port,
                       "--no-autoupdate"] if exe else None
            if gen != self._tunnel_gen or not exe or not cmd:
                return
            self._set_tunnel_state(
                state="connecting", progress=-1, note="", gen=gen)
            creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=creation)
            if gen != self._tunnel_gen:
                try:
                    proc.terminate()
                except OSError:
                    pass
                return
            self.tunnel_proc = proc
            last_err = ""
            verifying_url = ""
            probe_started = False
            opened_consent = set()
            if proc.stdout:
                for line in proc.stdout:
                    if gen != self._tunnel_gen:
                        break
                    if provider in ("tailscale", "tailscale-serve"):
                        consent = TAILSCALE_LOGIN_URL_RE.search(line)
                        if consent:
                            curl = consent.group(0).rstrip(".,)")
                            if curl not in opened_consent:
                                opened_consent.add(curl)
                                try:
                                    webbrowser.open(curl)
                                except Exception:
                                    pass
                                feat = ("Serve" if provider == "tailscale-serve"
                                        else "Funnel")
                                self._set_tunnel_state(
                                    state="connecting", progress=-1,
                                    note=("Enable Tailscale %s in your "
                                          "browser to continue..." % feat),
                                    gen=gen)
                    found = extract_tunnel_url(line, provider=provider)
                    if found and found != verifying_url:
                        verifying_url = found
                        self._set_tunnel_state(
                            state="verifying", progress=-1,
                            url=found, error="", note="", gen=gen)
                        if provider != "cloudflare":
                            probe_started = True
                            threading.Thread(
                                target=self._wait_for_tunnel_ready,
                                args=(found, gen, provider),
                                daemon=True).start()
                    elif (provider == "cloudflare" and verifying_url
                          and not probe_started
                          and "Registered tunnel connection" in line):
                        # Wait until cloudflared actually registers its edge
                        # connection before the first DNS lookup so Windows
                        # does not cache a premature NXDOMAIN.
                        probe_started = True
                        threading.Thread(
                            target=self._wait_for_tunnel_ready,
                            args=(verifying_url, gen, provider, 3.0, 300.0, 3.0),
                            daemon=True).start()
                    elif "ERR" in line or "ERROR" in line or "failed" in line.lower():
                        last_err = line.strip()
            rc = proc.wait()
            if gen == self._tunnel_gen:
                snap = self.tunnel_snapshot()
                if snap["state"] != "active":
                    msg = last_err or ("%s exited with code %s" % (provider, rc))
                    self._set_tunnel_state(state="error", progress=0,
                                           error=msg, gen=gen)
                else:
                    self._set_tunnel_state(state="stopped", progress=0,
                                           url="", gen=gen)
        except Exception as exc:
            if gen == self._tunnel_gen:
                log_error("tunnel failed: %s", exc)
                self._set_tunnel_state(state="error", progress=0,
                                       error=str(exc), gen=gen)

    def stop_tunnel(self, announce=True, forget=False):
        # forget=True is only the tunnel dialog's Stop button ("off, and
        # stay off"); internal stops (server stop, provider switch, tray
        # restart) keep the wanted state so the tunnel can come back
        if forget:
            self.config["tunnel_enabled"] = False
            self.config["tunnel_provider"] = self.tunnel_provider
            save_config(self.config)
        with self._tunnel_lock:
            self._tunnel_gen += 1
        proc = self.tunnel_proc
        self.tunnel_proc = None
        was_running = proc is not None and proc.poll() is None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            except OSError as exc:
                log_error("could not stop tunnel: %s", exc)
        self._set_tunnel_state(
            state="stopped", progress=0, url="", error="", note="")
        if announce and was_running:
            self.notify("Public tunnel stopped")
        self._after_state_change()
        return True

    def _wait_for_tunnel_ready(self, url, gen, provider,
                               interval=2.0, timeout=300.0,
                               initial_delay=0.0):
        """Poll the assigned tunnel URL until it is reachable, then mark it
        active. Stops early if the tunnel is stopped or replaced."""
        if initial_delay > 0:
            end_delay = time.monotonic() + initial_delay
            while gen == self._tunnel_gen and time.monotonic() < end_delay:
                time.sleep(0.25)
        deadline = time.monotonic() + timeout
        while gen == self._tunnel_gen:
            if probe_tunnel_url(url, timeout=10):
                self._set_tunnel_state(state="active", progress=100,
                                       url=url, error="", gen=gen)
                return True
            if time.monotonic() >= deadline:
                if gen == self._tunnel_gen:
                    self._set_tunnel_state(
                        state="error", progress=0, url="",
                        error=("%s tunnel URL did not become reachable "
                               "within %ds" % (provider, int(timeout))),
                        gen=gen)
                return False
            time.sleep(interval)
        return False

    def _tunnel_wanted(self):
        """True when a tunnel is live or on its way up right now."""
        return (self.tunnel_running
                or self.tunnel_snapshot()["state"]
                in ("downloading", "connecting", "verifying", "active"))

    def restart_app(self):
        """Restart the whole tray app: stop this instance, launch a fresh one.

        A wanted tunnel is carried over in the saved config, so the fresh
        instance starts it again - with a new URL, which is announced when
        it goes live. (This used to drop the tunnel entirely: saving
        Preferences while the public URL was up looked like the URL had
        simply broken.)
        """
        want_tunnel = self._tunnel_wanted()
        if want_tunnel:
            self.config["tunnel_enabled"] = True
            self.config["tunnel_provider"] = self.tunnel_provider
        save_config(self.config)
        if want_tunnel:
            self.notify("Restarting my-ftp - the public tunnel will "
                        "restart with a new URL")
        else:
            self.notify("Restarting my-ftp...")
        if self.running:
            self.stop_server(announce=False)
        # Give the operating system a moment to release the listening socket
        for _ in range(20):
            if not self.port_busy():
                break
            time.sleep(0.05)
        cmd = ([sys.executable] if FROZEN
               else [sys.executable, os.path.abspath(__file__)])
        # the relaunched tray reloads shares (including disabled ones) and
        # upload_enabled from tray-config.json; only host/port ride along
        cmd += ["--host", self.config["host"], "--port", str(self.config["port"])]
        try:
            subprocess.Popen(cmd, cwd=SCRIPT_DIR,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            log_error("could not restart my-ftp: %s", exc)
            self.notify("Could not restart my-ftp: %s" % exc, True)
            return
        QApplication.quit()

    def _after_state_change(self):
        self._last_running = self.running
        self._last_tunnel_running = self.tunnel_running
        self._last_tunnel_state = self.tunnel_snapshot()["state"]
        self.setIcon(tray_icon(public=self.tunnel_running))
        self.setToolTip(self._tip())
        self._refresh_actions()

    # ---- preferences ---------------------------------------------------
    def _confirm_tunnel_restart(self):
        """Heads-up before a save that restarts a live tunnel (new URL)."""
        answer = QMessageBox.question(
            None, "myFTP",
            "Saving these preferences restarts the server and the public "
            "tunnel.\n\nThe public URL will change, so anyone using the "
            "current link will need the new one.\n\nRestart now with the "
            "new settings?")
        return answer == QMessageBox.Yes

    def show_preferences(self):
        dialog = PreferencesDialog(self.config,
                                   os.path.exists(autostart_path()),
                                   parent=None)
        result = dialog.exec()
        # the window's size/position are remembered even on Cancel
        geometry = getattr(dialog, "window_geometry", None)
        if geometry:
            self.config["preferences_geometry"] = geometry
            save_config(self.config)
        if result != QDialog.Accepted:
            return
        new = dialog.values()
        shares = normalize_shares(new["shares"])
        if not shares:
            warn(None, "Add at least one folder to serve.")
            return
        if not enabled_shares({"shares": shares}):
            warn(None, "Enable at least one folder to serve.")
            return
        names = [s["name"].lower() for s in shares]
        if len(set(names)) != len(names):
            warn(None, "Each served folder needs a unique name.")
            return
        bad = [s["name"] for s in shares
               if "/" in s["name"] or "\\" in s["name"]]
        if bad:
            warn(None, "Folder names cannot contain slashes: %s"
                 % ", ".join(bad))
            return
        # A folder that is not there right now (an unplugged drive) is kept
        # and shown as unavailable; it starts working when the drive is back.
        missing = [s["path"] for s in enabled_shares({"shares": shares})
                   if not os.path.isdir(s["path"])]
        old = {(s["name"], s["path"], s.get("enabled", True))
               for s in self.config["shares"]}
        new_keys = {(s["name"], s["path"], s.get("enabled", True))
                    for s in shares}
        changed = old != new_keys or any(
            new[k] != self.config.get(k)
            for k in ("port", "upload_folder", "upload_enabled"))
        public_changed = any(
            new[k] != self.config.get(k)
            for k in ("hide_logs_on_public", "disable_upload_on_public"))
        # a save that restarts the server also restarts a live tunnel, and
        # the tunnel comes back on a NEW public URL: warn first, and let
        # the user back out without anything being saved
        if changed and self.running and self._tunnel_wanted():
            if not self._confirm_tunnel_restart():
                return
        self.config["shares"] = shares
        self.config.update({k: new[k] for k in ("port", "autostart",
                                                "upload_folder",
                                                "upload_enabled",
                                                "hide_logs_on_public",
                                                "disable_upload_on_public")})
        if not save_config(self.config):
            self.notify("Could not save tray-config.json", True)
        if public_changed or changed:
            snap = self.tunnel_snapshot()
            live_url = snap["url"] if snap["state"] == "active" else ""
            write_tunnel_state_file(
                live_url, snap["provider"], bool(live_url),
                hide_logs_on_public=self.config.get(
                    "hide_logs_on_public", True),
                disable_upload_on_public=self.config.get(
                    "disable_upload_on_public", False))
        if new["autostart"] != os.path.exists(autostart_path()):
            set_autostart(new["autostart"], self.config)
        if changed and self.running:
            self.restart_app()
        else:
            self._after_state_change()
        if missing:
            self.notify("Preferences saved - %d folder(s) unavailable right "
                        "now: %s" % (len(missing), ", ".join(missing)), True)
        else:
            self.notify("Preferences saved")

    # ---- about ---------------------------------------------------------
    def show_about(self):
        try:
            import serve
            version = getattr(serve, "APP_VERSION", "")
        except Exception:
            version = ""
        title = "myFTP" + ((" " + version) if version else "")
        QMessageBox.about(
            None, "About " + title,
            "<b style='font-size:14pt'>%s</b><br>"
            "Serve any local folder over HTTP with in-browser previews."
            "<br><br>"
            "&copy; Rakesh 2026<br>"
            "Co-authored by: Stepfun Step 5<br>"
            "Meta Muse Ember 1.1"
            "<br><br>"
            "<span style='color:#8b93a3'>Licensed under the GNU GPL v3"
            ".</span>" % title)

    # ---- exit ----------------------------------------------------------
    def exit_app(self):
        # No confirmation: Exit simply stops the server and closes the tray.
        self.stop_tunnel(announce=False)
        if self.running:
            self.stop_server(announce=False)
        QApplication.quit()


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run serve.py from the system tray (menu bar on macOS).")
    parser.add_argument("folder", nargs="?", default=None,
                        help="Folder to serve, named after it "
                             "(default: tray-config.json)")
    parser.add_argument("--share", action="append", default=[],
                        metavar="NAME=PATH",
                        help="Serve PATH under NAME; repeat for more folders")
    parser.add_argument("--port", type=int, default=None, help="Port (default 8999)")
    parser.add_argument("--host", default=None, help="Bind address (default 0.0.0.0)")
    args = parser.parse_args(argv)

    setup_tray_log()
    try:
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("myFTP")
            except Exception:
                pass
        app = QApplication(sys.argv[:1])
        app.setApplicationName("myFTP")
        app.setApplicationDisplayName("myFTP")
        app.setQuitOnLastWindowClosed(False)
        app.setWindowIcon(tray_icon())

        config = load_config()
        # command-line folders override the stored list, otherwise every
        # restart would append a second copy of each share to the config
        cli_shares = []
        for entry in args.share:
            name, sep, path = entry.partition("=")
            if sep and name and path:
                cli_shares.append({"name": name, "path": path})
        if args.folder:
            cli_shares.append({
                "name": _both_basename(args.folder) or "folder",
                "path": args.folder})
        if cli_shares:
            config["shares"] = cli_shares
        config["shares"] = normalize_shares(config["shares"])
        if args.port:
            config["port"] = args.port
        if args.host:
            config["host"] = args.host
        save_config(config)

        if not QSystemTrayIcon.isSystemTrayAvailable():
            warn(None, "The system tray (menu bar) is not available.")
            return 1

        tray = TrayApp(config)
        tray.show()
        tray.start_server(announce=False)
        return app.exec()
    except SystemExit:
        raise
    except Exception:
        log_error("startup failed:\n%s", traceback.format_exc())
        raise


if __name__ == "__main__":
    sys.exit(main())
