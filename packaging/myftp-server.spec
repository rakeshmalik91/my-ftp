# PyInstaller spec: the myFTP server (scripts/serve.py) as a console exe.
# Built by release.bat into dist\pyi\myftp-server\ (onedir). The data folders
# are copied to the exe's own folder, which is what state.py resolves as the
# root in a frozen build: <exe dir>\static, \templates, \assets, \lib.
import os

ROOT = os.path.normpath(os.path.join(SPECPATH, ".."))

datas = [
    (os.path.join(ROOT, "static"), "static"),
    (os.path.join(ROOT, "templates"), "templates"),
    (os.path.join(ROOT, "assets"), "assets"),
    (os.path.join(ROOT, "lib"), "lib"),
]

a = Analysis(
    [os.path.join(ROOT, "scripts", "serve.py")],
    pathex=[os.path.join(ROOT, "scripts")],
    binaries=[],
    datas=datas,
    hiddenimports=[],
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
    icon=os.path.join(ROOT, "assets", "my-ftp.ico"),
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
