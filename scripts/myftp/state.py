"""Shared application state: the paths, the logger and the served folders.

Everything more than one module needs lives here, so there is exactly one
copy of it: the served folders the URLs are built from, the hidden uploads
folder uploads land in, the remembered listing preferences and the debug
log. serve.py fills the folder state in from the command line; the tests
set it directly.
"""
import json
import logging
import os
import subprocess
import sys
import tempfile
import urllib.parse
from logging.handlers import TimedRotatingFileHandler

# layout:  <root>/scripts/myftp/state.py  +  <root>/assets  +  <root>/static
# A frozen (PyInstaller) build has no scripts/ beside it: the exe's own
# folder is the root the static/templates/assets/lib folders sit in, and its
# logs go to the per-user log/state directory for the platform (under
# %LOCALAPPDATA%\myFTP\logs on Windows) because an install under Program
# Files is not writable by the user running the app. tray.pyw carries a
# copy of the two helpers below: keep them in sync.
FROZEN = bool(getattr(sys, "frozen", False))


def _user_config_dir():
    """Where tray-config.json / view-config.json / tunnel-url.json live.

    Windows keeps the historical ~/.my-ftp; Linux honours XDG_CONFIG_HOME
    (default ~/.config/my-ftp); macOS uses ~/Library/Application Support.
    A legacy ~/.my-ftp config from before this mapping is still read (see
    load_view_config) so an upgrade does not lose preferences.
    """
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        return os.path.join(home, ".my-ftp")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Application Support", "myFTP")
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return os.path.join(base, "my-ftp")


def _frozen_log_dir():
    """Log directory for a frozen build (not writable install locations)."""
    if sys.platform == "win32":
        return os.path.join(os.environ.get("LOCALAPPDATA")
                            or tempfile.gettempdir(), "myFTP", "logs")
    home = os.path.expanduser("~")
    if sys.platform == "darwin":
        return os.path.join(home, "Library", "Logs", "myFTP")
    base = (os.environ.get("XDG_STATE_HOME")
            or os.path.join(home, ".local", "state"))
    return os.path.join(base, "my-ftp", "logs")


PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))          # myftp/
SCRIPTS_DIR = os.path.dirname(PACKAGE_DIR)                        # scripts/
ROOT_DIR = (os.path.dirname(os.path.abspath(sys.executable)) if FROZEN
            else os.path.dirname(SCRIPTS_DIR))                    # project root
# data files (static/templates/assets/lib) travel inside PyInstaller's
# _internal folder in a frozen build, not beside the exe
DATA_ROOT = getattr(sys, "_MEIPASS", ROOT_DIR) if FROZEN else ROOT_DIR
ASSETS_DIR = os.path.join(DATA_ROOT, "assets")
STATIC_DIR = os.path.join(DATA_ROOT, "static")
STATIC_URL = "/__static__/"
LOG_DIR = _frozen_log_dir() if FROZEN else os.path.join(ROOT_DIR, "logs")
DEFAULT_LOG = os.path.join(LOG_DIR, "serve-debug.log")
USER_CONFIG_DIR = _user_config_dir()
LEGACY_USER_CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".my-ftp")
VIEW_CONFIG = os.path.join(USER_CONFIG_DIR, "view-config.json")
DEFAULT_VIEW_CONFIG = VIEW_CONFIG
LEGACY_VIEW_CONFIG = os.path.join(ASSETS_DIR, "view-config.json")
APP_ICON = os.path.join(ASSETS_DIR, "my-ftp.ico")
APP_ICON_PNG = os.path.join(ASSETS_DIR, "icon.png")
APP_TOUCH_ICON = os.path.join(ASSETS_DIR, "apple-touch-icon.png")
MANIFEST_FILE = os.path.join(ASSETS_DIR, "manifest.json")
LOG_BACKUPS = 3  # days of logs kept
DEFAULT_VERSION = "1.0"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no console flash


def _stamped_version(root):
    try:
        with open(os.path.join(root, "VERSION"), "r", encoding="utf-8") as f:
            return f.read().strip() or None
    except OSError:
        return None


def _git_tag(root):
    try:
        proc = subprocess.run(
            ["git", "describe", "--tags", "--abbrev=0"],
            cwd=root, capture_output=True, text=True, timeout=5,
            creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


def discover_version(root, frozen=False):
    """The release tag: a stamped VERSION file, else the checkout's tag."""
    return _stamped_version(root) or (None if frozen else _git_tag(root)) \
        or DEFAULT_VERSION


APP_VERSION = discover_version(ROOT_DIR, FROZEN)
# All request/error diagnostics go here; the console stays clean.
LOG = logging.getLogger("my-ftp")

# Served folders: a unique name for each one. URLs look like
# /<name>/<path inside that folder>, so every folder can be reached without
# moving the files themselves. Filled in main() from --share name=path.
SHARES = {}                # display name -> absolute folder
SHARE_LOOKUP = {}          # lower-case name -> display name
# served folders that are not mounted by the user: the uploads folder. They
# are reachable like any other share but never listed among the served folders
# on the home page, in About, or by the tray.
HIDDEN_SHARES = set()
UPLOAD_ROOT = None         # absolute path uploads land in (see main())
SHARE_DIR_NAME = "UPLOADS"  # default upload folder: <first served>/UPLOADS
# The upload folder is served under this hidden name and reachable at
# /__uploads__/ on every page, but it is deliberately absent from the tray's
# served-folder list and from the home page's served-folder tiles: it is not
# something the user mounted, it is where uploads land.
UPLOAD_SHARE_NAME = "__uploads__"
UPLOADS_LABEL = "Uploads"
from myftp.icons import svg_icon as _svg_icon
UPLOAD_ICON = _svg_icon("upload")   # send icon, apart from the drive mark
SERVED_LABEL = "Folders"      # the home-page group of the served folders
# served folders are not ordinary subfolders, so they get their own mark in
# the listings and the breadcrumbs
SHARE_ICON = _svg_icon("monitor")

SORT_COLUMNS = ("name", "size", "mtime", "type")
SORT_ORDERS = ("asc", "desc")
GROUP_MODES = ("auto", "type", "date")

# The public tunnel (tray-started cloudflared/Serveo) is a separate process,
# so it publishes its live URL here for serve.py to read: Share buttons then
# copy the tunnel URL instead of a LAN one, and a request that arrived through
# the tunnel can be told apart from one that came in over the LAN or loopback.
# The tray rewrites the file on every tunnel state change and clears it when
# the tunnel stops; serve.py only reads it (cached on the file's stamp).
TUNNEL_STATE_FILE = os.path.join(USER_CONFIG_DIR, "tunnel-url.json")
PUBLIC_BASE = ""             # explicit --public-base override, "" = none
HIDE_LOGS_ON_PUBLIC = True        # ?logs is refused on tunnel/public hosts
DISABLE_UPLOAD_ON_PUBLIC = False  # uploads refused on tunnel/public hosts
PUBLIC_TUNNEL_HOST_SUFFIXES = (".trycloudflare.com", ".serveo.net",
                               ".serveousercontent.com", ".ts.net")
_TUNNEL_FILE_CACHE = {"key": None, "url": "",
                      "hide_logs": None, "disable_upload": None}

# Upload quota and disk headroom constraints
MIN_DISK_HEADROOM = 50 * 1024 * 1024  # 50 MB minimum free disk headroom after upload
MAX_UPLOAD_SIZE = None                # None = unlimited, otherwise max upload size in bytes


def setup_logging(path):
    """Send every request line, warning and traceback to a daily rolling log.

    Logs roll at midnight and the last LOG_BACKUPS days are kept.
    """
    LOG.setLevel(logging.DEBUG)
    LOG.propagate = False
    for handler in list(LOG.handlers):
        LOG.removeHandler(handler)
        handler.close()
    handler = TimedRotatingFileHandler(path, when="midnight",
                                       backupCount=LOG_BACKUPS,
                                       encoding="utf-8")
    handler.suffix = "%Y-%m-%d"  # logs/serve-debug.log.2026-10-12
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)-7s %(message)s"))
    LOG.addHandler(handler)
    return path


def resolve_log_path(requested):
    """Use the asked-for path, falling back to the temp dir."""
    for candidate in (requested,
                      os.path.join(tempfile.gettempdir(), "my-ftp-debug.log")):
        try:
            parent = os.path.dirname(os.path.abspath(candidate))
            os.makedirs(parent, exist_ok=True)
            with open(candidate, "a", encoding="utf-8"):
                pass
            return candidate
        except OSError:
            continue
    return None


def load_view_config():
    """Listing preferences remembered between sessions and shared by devices."""
    cfg = {"sort": "name", "order": "asc", "group": "auto"}
    target = VIEW_CONFIG
    if target == DEFAULT_VIEW_CONFIG and not os.path.isfile(target):
        # a config written before the per-platform config dir existed, or
        # the copy shipped in assets/ by very old builds
        for candidate in (os.path.join(LEGACY_USER_CONFIG_DIR,
                                       "view-config.json"),
                          LEGACY_VIEW_CONFIG):
            if candidate != target and os.path.isfile(candidate):
                target = candidate
                break
    try:
        with open(target, "r", encoding="utf-8") as f:
            stored = json.load(f)
        if stored.get("sort") in SORT_COLUMNS:
            cfg["sort"] = stored["sort"]
        if stored.get("order") in SORT_ORDERS:
            cfg["order"] = stored["order"]
        if stored.get("group") in GROUP_MODES:
            cfg["group"] = stored["group"]
    except (OSError, ValueError):
        pass
    return cfg


def save_view_config(cfg):
    try:
        os.makedirs(os.path.dirname(os.path.abspath(VIEW_CONFIG)), exist_ok=True)
        with open(VIEW_CONFIG, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
        return True
    except OSError:
        return False


def normalize_public_base(url):
    """A usable share base ('https://<host>/') from a tunnel URL, or ''."""
    try:
        parts = urllib.parse.urlsplit(str(url or "").strip())
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    return "%s://%s/" % (parts.scheme, parts.netloc)


def is_public_tunnel_host(host):
    """True when a bare hostname is a public-tunnel domain (any port)."""
    host = str(host or "").strip().lower().split(":")[0].strip("[]")
    if host in ("trycloudflare.com", "serveo.net", "serveousercontent.com",
                "ts.net"):
        return True
    return host.endswith(PUBLIC_TUNNEL_HOST_SUFFIXES)


def _read_tunnel_state():
    """Read and cache TUNNEL_STATE_FILE on its (mtime_ns, size) stamp."""
    try:
        st = os.stat(TUNNEL_STATE_FILE)
    except OSError:
        _TUNNEL_FILE_CACHE.update({
            "key": None, "url": "",
            "hide_logs": None, "disable_upload": None,
        })
        return _TUNNEL_FILE_CACHE
    key = (TUNNEL_STATE_FILE, st.st_mtime_ns, st.st_size)
    if _TUNNEL_FILE_CACHE.get("key") == key:
        return _TUNNEL_FILE_CACHE
    url = ""
    hide_logs = None
    disable_upload = None
    try:
        with open(TUNNEL_STATE_FILE, "r", encoding="utf-8") as f:
            stored = json.load(f)
        if isinstance(stored, dict):
            if stored.get("active"):
                url = normalize_public_base(stored.get("url"))
            if isinstance(stored.get("hide_logs_on_public"), bool):
                hide_logs = stored["hide_logs_on_public"]
            if isinstance(stored.get("disable_upload_on_public"), bool):
                disable_upload = stored["disable_upload_on_public"]
    except (OSError, ValueError):
        url = ""
        hide_logs = None
        disable_upload = None
    _TUNNEL_FILE_CACHE.update({
        "key": key, "url": url,
        "hide_logs": hide_logs, "disable_upload": disable_upload,
    })
    return _TUNNEL_FILE_CACHE


def public_tunnel_base():
    """The live public tunnel URL ('https://<host>/'), or '' when none is on.

    An explicit --public-base wins; otherwise the tray's tunnel-state file is
    read (cached on its stamp, so a page render costs one stat). A file that
    says the tunnel is not active reads as no tunnel, whatever URL it holds.
    """
    override = normalize_public_base(PUBLIC_BASE)
    if override:
        return override
    return _read_tunnel_state()["url"]


def hide_logs_on_public():
    """Whether server logs are hidden on the public tunnel URL.

    A live value published by the tray in tunnel-url.json wins over the
    startup flag so toggling it in the Public Tunnel dialog takes effect
    without restarting the tunnel.
    """
    live = _read_tunnel_state()["hide_logs"]
    return HIDE_LOGS_ON_PUBLIC if live is None else live


def disable_upload_on_public():
    """Whether uploads are disabled on the public tunnel URL.

    A live value published by the tray in tunnel-url.json wins over the
    startup flag so toggling it in the Public Tunnel dialog takes effect
    without restarting the tunnel.
    """
    live = _read_tunnel_state()["disable_upload"]
    return DISABLE_UPLOAD_ON_PUBLIC if live is None else live


def _stat_key(path):
    """(mtime, size) used to invalidate every metadata cache entry."""
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None
