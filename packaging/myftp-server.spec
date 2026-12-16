# PyInstaller spec: the myFTP server (scripts/serve.py) as a console exe.
# Built by release.bat / release.sh into dist/pyi/myftp-server/ (onedir). The
# data folders are copied to the exe's own folder, which is what state.py
# resolves as the root in a frozen build: <exe dir>/static, /templates,
# /assets, /lib. The vendored lib/ tree is a Windows ExifTool build, so it
# is bundled on Windows only; Linux/macOS use a system exiftool on PATH.
import os
import sys

ROOT = os.path.normpath(os.path.join(SPECPATH, ".."))

datas = [
    (os.path.join(ROOT, "static"), "static"),
    (os.path.join(ROOT, "templates"), "templates"),
    (os.path.join(ROOT, "assets"), "assets"),
]
if sys.platform == "win32":
    datas.append((os.path.join(ROOT, "lib"), "lib"))

if sys.platform == "win32":
    ICON = os.path.join(ROOT, "assets", "my-ftp.ico")
elif sys.platform == "darwin":
    ICON = os.path.join(ROOT, "assets", "my-ftp.icns")
else:
    ICON = os.path.join(ROOT, "assets", "icon.png")

a = Analysis(
    [os.path.join(ROOT, "scripts", "serve.py")],
    pathex=[os.path.join(ROOT, "scripts")],
    binaries=[],
    datas=datas,
    # imported lazily inside images.pil_image(); name it explicitly so the
    # frozen server always bundles Pillow when it is installed at build time
    hiddenimports=["PIL.Image"],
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
    name="myftp-server",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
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
    name="myftp-server",
)
