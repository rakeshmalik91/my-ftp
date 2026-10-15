"""my-ftp system tray app - control serve.py from the Windows tray.

Usage:
    pythonw tray.pyw [FOLDER] [--port 8999] [--host 0.0.0.0]

Requires PySide6:   pip install PySide6

Right-click the tray icon for:

    Open in browser / Start / Stop / Restart / Preferences... /
    Open debug log / Exit

Preferences (folder, port, start with Windows) live in the Preferences window;
they are stored in tray-config.json next to this file.

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version.  See LICENSE for details.

Copyright (C) 2026 rakeshmalik91
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import time
import traceback

# Ensure Windows toast notifications and taskbar identity display "myFTP" instead of "python"
if sys.platform == "win32":
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("myFTP")
    except Exception:
        pass

# layout:  <root>/tray.pyw  +  <root>/scripts/serve.py  +  <root>/assets
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))          # project root
SCRIPTS_DIR = os.path.join(SCRIPT_DIR, "scripts")
ASSETS_DIR = os.path.join(SCRIPT_DIR, "assets")
LOG_DIR = os.path.join(SCRIPT_DIR, "logs")
SERVE_PY = os.path.join(SCRIPTS_DIR, "serve.py")
USER_CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".my-ftp")
CONFIG_PATH = os.path.join(USER_CONFIG_DIR, "tray-config.json")
DEFAULT_CONFIG_PATH = CONFIG_PATH
LEGACY_CONFIG_PATH = os.path.join(ASSETS_DIR, "tray-config.json")
ICON_FILE = os.path.join(ASSETS_DIR, "my-ftp.ico")
TRAY_LOG = os.path.join(LOG_DIR, "tray-debug.log")
LOG_BACKUPS = 3  # days of logs kept

DEFAULT_FOLDER = "D:\\Downloads"

DEFAULT_CONFIG = {
    "shares": [],             # [{"name": ..., "path": ...}, ...]
    "folder": None,           # older single-folder config, merged into shares
    "upload_folder": None,    # uploads land here (default: first share/UPLOADS)
    "host": "0.0.0.0",
    "port": 8999,
    "autostart": False,
    "openOnStart": False,   # the browser is only opened on demand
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

def normalize_shares(shares, fallback_path=None):
    """Clean a [{name, path}] list: names unique, paths never empty."""
    out, seen = [], set()
    for item in (shares or []):
        if isinstance(item, str):
            name, sep, path = item.partition("=")
            if not sep:
                path, name = item, ""
        else:
            name = str((item or {}).get("name") or "")
            path = str((item or {}).get("path") or "")
        name, path = name.strip(), path.strip().strip('"')
        if not path:
            continue
        if not name:
            name = os.path.basename(path.rstrip("\\/")) or "folder"
        base = name
        count = 2
        while name.lower() in seen:
            name = "%s%d" % (base, count)
            count += 1
        seen.add(name.lower())
        out.append({"name": name, "path": path})
    if not out and fallback_path:
        name = os.path.basename(fallback_path.rstrip("\\/")) or "folder"
        out.append({"name": name, "path": fallback_path})
    return out


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    target = CONFIG_PATH
    if target == DEFAULT_CONFIG_PATH and not os.path.isfile(target) and os.path.isfile(LEGACY_CONFIG_PATH):
        target = LEGACY_CONFIG_PATH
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
    """Uploads default to the first served folder's UPLOADS subfolder."""
    for share in (cfg.get("shares") or []):
        path = (share.get("path") or "").strip().strip('"')
        if path:
            return os.path.join(path.rstrip("\\/"), "UPLOADS")
    return None


def upload_folder(cfg):
    """The folder uploads land in: the preference, or its default."""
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
    font = QtGui.QFont("Segoe UI Emoji")
    font.setPixelSize(max(8, size - 3))
    painter.setFont(font)
    painter.setPen(QColor("#e6e6e6"))
    painter.drawText(pm.rect(), Qt.AlignCenter, char)
    painter.end()
    return QIcon(pm)


def tray_icon():
    if os.path.isfile(ICON_FILE):
        return QIcon(ICON_FILE)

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
    return QIcon(pm)


# --------------------------------------------------------------------------
# start with Windows (shortcut in the Startup folder)
# --------------------------------------------------------------------------

def startup_lnk():
    base = os.path.join(os.environ.get("APPDATA", ""), "Microsoft",
                        "Windows", "Start Menu", "Programs", "Startup")
    return os.path.join(base, "my-ftp-tray.lnk")


def set_autostart(enabled, config, parent=None):
    lnk = startup_lnk()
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
        warn(parent, "Could not reach the Startup folder: %s" % exc)
        return False
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.isfile(pythonw):
        pythonw = sys.executable
    args = ' '.join('--share "%s=%s"' % (share["name"], share["path"])
                    for share in config.get("shares") or [])
    args += ' --host %s --port %s' % (config["host"], config["port"])
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "$sh = New-Object -COMObject WScript.Shell; "
        "$sc = $sh.CreateShortcut('%s'); "
        "$sc.TargetPath = '%s'; "
        "$sc.Arguments = '\"%s\" %s'; "
        "$sc.WorkingDirectory = '%s'; "
        "$sc.Description = 'my-ftp tray server'; "
        "$sc.Save();" % (lnk.replace("'", "''"),
                         pythonw.replace("'", "''"),
                         os.path.abspath(__file__).replace("'", "''"),
                         args,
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

    def __init__(self, config, autostart_on, parent=None):
        super().__init__(parent)
        self.setWindowTitle("myFTP preferences")
        self.setWindowIcon(tray_icon())
        self.setMinimumWidth(620)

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
            picker.addLayout(self._share_row(share["name"], share["path"]))
        picker.addStretch(1)

        add_row = QPushButton("Add folder")
        add_row.clicked.connect(self.add_share)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setMinimumHeight(120)
        scroll.setMaximumHeight(220)
        holder = QWidget()
        holder.setLayout(picker)
        scroll.setWidget(holder)

        form = QFormLayout()
        form.setVerticalSpacing(8)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("Served folders:", scroll)
        form.addRow("", add_row)

        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(int(config["port"]))
        form.addRow("Port:", self.port_spin)

        # one uploads folder for the whole app; the browser shows it as an
        # "Uploads" tile on the home page, never as a served folder
        self.upload_edit = QLineEdit(
            config.get("upload_folder") or default_upload_folder(config) or "")
        self.upload_edit.setPlaceholderText(
            "blank = <first served folder>\\UPLOADS")
        self.upload_edit.setFixedHeight(self.ROW_HEIGHT)
        upload_browse = QPushButton("Browse...")
        upload_browse.setFixedHeight(self.ROW_HEIGHT)
        upload_browse.clicked.connect(lambda: self.browse(self.upload_edit))
        upload_row = QHBoxLayout()
        upload_row.setSpacing(6)
        upload_row.setContentsMargins(0, 0, 0, 0)
        upload_row.addWidget(self.upload_edit, 1)
        upload_row.addWidget(upload_browse)
        form.addRow("Uploads folder:", upload_row)

        self.autostart_box = QCheckBox("Start my-ftp with Windows")
        self.autostart_box.setChecked(bool(autostart_on))
        form.addRow("", self.autostart_box)

        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    ROW_HEIGHT = 26                 # one even height for every row

    @staticmethod
    def folder_name(path):
        """The name a folder gets by default: its own folder name."""
        path = path.strip().strip('"').rstrip("\\/")
        return os.path.basename(path) or path

    def _share_row(self, name="", path=""):
        row = QHBoxLayout()
        row.setSpacing(6)
        row.setContentsMargins(0, 0, 0, 0)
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
        row.addWidget(name_edit)
        row.addWidget(path_edit, 1)
        row.addWidget(state)
        row.addWidget(browse)
        row.addWidget(remove)
        self.rows.append((row, name_edit, path_edit, state))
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
        return {
            "shares": [
                {"name": name_edit.text().strip(),
                 "path": path_edit.text().strip()}
                for _, name_edit, path_edit, _state in self.rows
                if name_edit.text().strip() and path_edit.text().strip()
            ],
            "port": int(self.port_spin.value()),
            "upload_folder": self.upload_edit.text().strip(),
            "autostart": self.autostart_box.isChecked(),
        }


# --------------------------------------------------------------------------
# tray app
# --------------------------------------------------------------------------

class TrayApp(QSystemTrayIcon):
    def __init__(self, config):
        super().__init__()
        self.config = config
        self.proc = None
        self.setIcon(tray_icon())
        self.setToolTip(self._tip())
        self.activated.connect(self._on_activated)

        self.act_open = QAction(emoji_icon(chr(0x1F310)), "Open in browser", self)
        self.act_open.triggered.connect(self.open_browser)
        self.act_start = QAction(emoji_icon(chr(0x25B6) + chr(0xFE0F)), "Start server", self)
        self.act_start.triggered.connect(self.start_server)
        self.act_stop = QAction(emoji_icon(chr(0x23F9) + chr(0xFE0F)), "Stop server", self)
        self.act_stop.triggered.connect(self.stop_server)
        self.act_restart = QAction(emoji_icon(chr(0x1F504)), "Restart myFTP", self)
        self.act_restart.triggered.connect(self.restart_app)
        self.act_prefs = QAction(emoji_icon(chr(0x2699)), "Preferences...", self)
        self.act_prefs.triggered.connect(self.show_preferences)
        self.act_log = QAction(emoji_icon(chr(0x1F4DC)), "Open debug log", self)
        self.act_log.triggered.connect(self.open_log)
        self.act_about = QAction(emoji_icon(chr(0x2139) + chr(0xFE0F)), "About", self)
        self.act_about.triggered.connect(self.show_about)
        self.act_exit = QAction(emoji_icon(chr(0x274C)), "Exit", self)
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

    # ---- helpers -------------------------------------------------------
    def _tip(self):
        state = "running" if self.running else "stopped"
        names = ", ".join(share["name"] for share in self.config["shares"]) \
            or "(no folders)"
        return "my-ftp %s - %s (port %s)" % (state, names, self.config["port"])

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def _refresh_state(self):
        """Catch a server that exited on its own and refresh the tray."""
        running_now = self.running
        if running_now != self._last_running:
            self._after_state_change()

    def _refresh_actions(self):
        self.act_stop.setEnabled(self.running)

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
        if not os.path.isfile(SERVE_PY):
            self.notify("serve.py was not found next to tray.pyw", True)
            return False
        if not self.config["shares"]:
            self.notify("Add a folder in Preferences first", True)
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
        cmd = [sys.executable, SERVE_PY]
        for share in self.config["shares"]:
            cmd += ["--share", "%s=%s" % (share["name"], share["path"])]
        upload = upload_folder(self.config)
        if upload:
            cmd += ["--upload", upload]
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
            names = ", ".join("/" + share["name"]
                              for share in self.config["shares"])
            self.notify("Serving %s on port %d"
                        % (names, self.config["port"]))
        if self.config.get("openOnStart"):
            self.open_browser()
        self._after_state_change()
        return True

    def stop_server(self, announce=True):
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

    def restart_app(self):
        """Restart the whole tray app: stop this instance, launch a fresh one."""
        save_config(self.config)
        self.notify("Restarting my-ftp...")
        if self.running:
            self.stop_server(announce=False)
        # Give the operating system a moment to release the listening socket
        for _ in range(20):
            if not self.port_busy():
                break
            time.sleep(0.05)
        cmd = [sys.executable, os.path.abspath(__file__)]
        for share in self.config["shares"]:
            cmd += ["--share", "%s=%s" % (share["name"], share["path"])]
        # the relaunched tray reloads upload_folder from tray-config.json, so
        # no --upload here; only start_server talks to serve.py directly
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
        self.setToolTip(self._tip())
        self._refresh_actions()

    # ---- preferences ---------------------------------------------------
    def show_preferences(self):
        dialog = PreferencesDialog(self.config,
                                   os.path.exists(startup_lnk()),
                                   parent=None)
        if dialog.exec() != QDialog.Accepted:
            return
        new = dialog.values()
        shares = normalize_shares(new["shares"])
        if not shares:
            warn(None, "Add at least one folder to serve.")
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
        missing = [s["path"] for s in shares if not os.path.isdir(s["path"])]
        old = {s["name"] + "=" + s["path"] for s in self.config["shares"]}
        new_keys = {s["name"] + "=" + s["path"] for s in shares}
        changed = old != new_keys or any(
            new[k] != self.config.get(k) for k in ("port", "upload_folder"))
        self.config["shares"] = shares
        self.config.update({k: new[k] for k in ("port", "autostart",
                                                "upload_folder")})
        if not save_config(self.config):
            self.notify("Could not save tray-config.json", True)
        if new["autostart"] != os.path.exists(startup_lnk()):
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
            "Co-authored by: Stepfun Step 5"
            "<br><br>"
            "<span style='color:#8b93a3'>Licensed under the GNU GPL v3"
            ".</span>" % title)

    # ---- exit ----------------------------------------------------------
    def exit_app(self):
        # No confirmation: Exit simply stops the server and closes the tray.
        if self.running:
            self.stop_server(announce=False)
        QApplication.quit()


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run serve.py from the Windows system tray.")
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
                "name": os.path.basename(args.folder.rstrip("\\/"))
                or "folder",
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
            warn(None, "The Windows system tray is not available.")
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
