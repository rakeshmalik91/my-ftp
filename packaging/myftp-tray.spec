# PyInstaller spec: the myFTP tray app (tray.pyw) as a windowed exe.
# Built by release.bat / release.sh into dist/pyi/myftp-tray/ (onedir). The
# build script merges this with the server build into one folder (one shared
# _internal), because the tray starts the sibling myftp-server binary.
# `serve` is a hidden import: the About box reads APP_VERSION from it.
import os
import sys

ROOT = os.path.normpath(os.path.join(SPECPATH, ".."))

if sys.platform == "win32":
    ICON = os.path.join(ROOT, "assets", "my-ftp.ico")
elif sys.platform == "darwin":
    ICON = os.path.join(ROOT, "assets", "my-ftp.icns")
else:
    ICON = os.path.join(ROOT, "assets", "icon.png")

datas = [
    (os.path.join(ROOT, "assets"), "assets"),
]

a = Analysis(
    [os.path.join(ROOT, "tray.pyw")],
    pathex=[os.path.join(ROOT, "scripts")],
    binaries=[],
    datas=datas,
    # load_qt() imports the binding by name at runtime, which static
    # analysis cannot see - without these the frozen tray bundles no Qt
    # at all and dies with "No Qt binding found"
    hiddenimports=["serve", "PySide6", "PySide6.QtCore", "PySide6.QtGui",
                   "PySide6.QtWidgets"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="myftp-tray",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="myftp-tray",
)
