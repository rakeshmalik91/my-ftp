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
import tempfile
from logging.handlers import TimedRotatingFileHandler

# layout:  <root>/scripts/myftp/state.py  +  <root>/assets  +  <root>/static
PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))          # myftp/
SCRIPTS_DIR = os.path.dirname(PACKAGE_DIR)                        # scripts/
ROOT_DIR = os.path.dirname(SCRIPTS_DIR)                           # project root
ASSETS_DIR = os.path.join(ROOT_DIR, "assets")
STATIC_DIR = os.path.join(ROOT_DIR, "static")
STATIC_URL = "/__static__/"
LOG_DIR = os.path.join(ROOT_DIR, "logs")
DEFAULT_LOG = os.path.join(LOG_DIR, "serve-debug.log")
USER_CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".my-ftp")
VIEW_CONFIG = os.path.join(USER_CONFIG_DIR, "view-config.json")
DEFAULT_VIEW_CONFIG = VIEW_CONFIG
LEGACY_VIEW_CONFIG = os.path.join(ASSETS_DIR, "view-config.json")
APP_ICON = os.path.join(ASSETS_DIR, "my-ftp.ico")
APP_ICON_PNG = os.path.join(ASSETS_DIR, "icon.png")
APP_TOUCH_ICON = os.path.join(ASSETS_DIR, "apple-touch-icon.png")
MANIFEST_FILE = os.path.join(ASSETS_DIR, "manifest.json")
LOG_BACKUPS = 3  # days of logs kept
APP_VERSION = "1.0"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no console flash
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
UPLOAD_ICON = "\U0001F4E4"   # 📤 - the send icon, apart from the drive mark
SERVED_LABEL = "Folders"      # the home-page group of the served folders
# served folders are not ordinary subfolders, so they get their own mark in
# the listings and the breadcrumbs
SHARE_ICON = "\U0001F5A5"

SORT_COLUMNS = ("name", "size", "mtime")
SORT_ORDERS = ("asc", "desc")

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
    cfg = {"sort": "name", "order": "asc"}
    target = VIEW_CONFIG
    if target == DEFAULT_VIEW_CONFIG and not os.path.isfile(target) and os.path.isfile(LEGACY_VIEW_CONFIG):
        target = LEGACY_VIEW_CONFIG
    try:
        with open(target, "r", encoding="utf-8") as f:
            stored = json.load(f)
        if stored.get("sort") in SORT_COLUMNS:
            cfg["sort"] = stored["sort"]
        if stored.get("order") in SORT_ORDERS:
            cfg["order"] = stored["order"]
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


def _stat_key(path):
    """(mtime, size) used to invalidate every metadata cache entry."""
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None
