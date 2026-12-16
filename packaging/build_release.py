"""Cross-platform release build (Windows, Linux, macOS) - stdlib only.

    python3 packaging/build_release.py [--date YYYY.MM.DD] [--skip-tests]
                                       [--skip-smoke] [--server-only-smoke]

Compile-checks, runs the test suite, builds the PyInstaller server + tray
pair, stages one merged folder (VERSION stamped with the release date),
smoke-tests the staged binaries, then writes the archive + SHA-256 file:

    dist/my-ftp-YYYY.MM.DD-windows-x64.zip          (+ .sha256.txt)
    dist/my-ftp-YYYY.MM.DD-linux-x64.tar.gz         (+ .sha256.txt)
    dist/my-ftp-YYYY.MM.DD-macos-arm64.tar.gz       (+ .sha256.txt)

The .msi stays Windows-only and stays with release.bat (WiX); the GitHub
release workflow calls the same steps per-OS. Nothing is tagged or
uploaded here.
"""
import argparse
import hashlib
import importlib.util
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import zipfile
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import release_tools  # noqa: E402

EXE_SUFFIX = ".exe" if sys.platform == "win32" else ""


def platform_tag():
    """('<os>', '<arch>') for artifact names, e.g. ('linux', 'x64')."""
    machine = (platform.machine() or "").lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    if sys.platform == "win32":
        return "windows", arch
    if sys.platform == "darwin":
        return "macos", arch
    return "linux", arch


def archive_name(release_date):
    os_name, arch = platform_tag()
    ext = ".zip" if sys.platform == "win32" else ".tar.gz"
    return "my-ftp-%s-%s-%s%s" % (release_date, os_name, arch, ext)


def run(cmd):
    print("+ " + " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def ensure_build_tools():
    if importlib.util.find_spec("PyInstaller") is None:
        run([sys.executable, "-m", "pip", "install", "PyInstaller"])
    if importlib.util.find_spec("PySide6") is None:
        run([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"])
    if importlib.util.find_spec("PIL") is None:
        # bundled into the frozen server by PyInstaller (image previews);
        # without it the release silently loses Pillow-backed thumbnails
        run([sys.executable, "-m", "pip", "install", "Pillow"])
    if importlib.util.find_spec("pillow_heif") is None:
        # optional HEIF/HEIC decoding, likewise bundled when present
        run([sys.executable, "-m", "pip", "install", "pillow-heif"])


def stage(stage_dir, release_date):
    """Merge the two PyInstaller onedir builds into one runnable folder."""
    stage_dir = os.path.abspath(stage_dir)
    if os.path.isdir(stage_dir):
        shutil.rmtree(stage_dir)
    for built in ("dist/pyi/myftp-server", "dist/pyi/myftp-tray"):
        src = os.path.join(ROOT, built)
        shutil.copytree(src, stage_dir, dirs_exist_ok=True)
    for name in ("LICENSE", "README.md"):
        shutil.copy2(os.path.join(ROOT, name), os.path.join(stage_dir, name))
    # POSIX launchers travel with the build so an unpacked tarball runs.
    if sys.platform != "win32":
        for name in ("run.sh", "tray.sh", "stop.sh", "run.command",
                     "tray.command"):
            path = os.path.join(ROOT, name)
            if os.path.isfile(path):
                shutil.copy2(path, os.path.join(stage_dir, name))
    if sys.platform.startswith("linux"):
        desktop = os.path.join(HERE, "my-ftp-tray.desktop")
        if os.path.isfile(desktop):
            shutil.copy2(desktop, os.path.join(stage_dir,
                                               "my-ftp-tray.desktop"))
    for stem in ("myftp-tray", "myftp-server"):
        exe = os.path.join(stage_dir, stem + EXE_SUFFIX)
        if not os.path.isfile(exe):
            raise SystemExit("staged %s is missing: %s" % (stem, exe))
        if sys.platform != "win32":
            os.chmod(exe, 0o755)
    with open(os.path.join(stage_dir, "VERSION"), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(release_date + "\n")


def write_archive(stage_dir, archive_path):
    """zip on Windows, tar.gz elsewhere (tar keeps the executable bits)."""
    if sys.platform == "win32":
        with zipfile.ZipFile(archive_path, "w",
                             zipfile.ZIP_DEFLATED) as zf:
            for root, _dirs, names in os.walk(stage_dir):
                for name in sorted(names):
                    full = os.path.join(root, name)
                    arc = os.path.join("myftp", os.path.relpath(full, stage_dir))
                    zf.write(full, arc)
    else:
        with tarfile.open(archive_path, "w:gz") as tf:
            tf.add(stage_dir, arcname="myftp")


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=None,
                        help="release date YYYY.MM.DD (default: today)")
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--skip-smoke", action="store_true")
    parser.add_argument("--server-only-smoke", action="store_true",
                        help="smoke-test the server binary only (headless)")
    args = parser.parse_args(argv)

    release_date = args.date or date.today().strftime("%Y.%m.%d")
    release_tools.parse_date(release_date)  # validate before building
    dist = os.path.join(ROOT, "dist")
    os.makedirs(dist, exist_ok=True)

    if not args.skip_tests:
        run([sys.executable, "-m", "compileall", "-q",
             "scripts", "tray.pyw", "packaging"])
        run([sys.executable, "-u", os.path.join("test", "run_tests.py")])
    else:
        print("tests skipped (--skip-tests)")

    ensure_build_tools()

    for spec, work in (("packaging/myftp-server.spec", "build/server"),
                       ("packaging/myftp-tray.spec", "build/tray")):
        run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
             "--workpath", work, "--distpath", "dist/pyi", spec])

    stage_dir = os.path.join(dist, "stage", "myftp")
    stage(stage_dir, release_date)
    print("staged %s" % stage_dir)

    if not args.skip_smoke:
        server_only = args.server_only_smoke or sys.platform != "win32" \
            and not os.environ.get("DISPLAY")
        failures = release_tools.smoke(stage_dir, server_only=server_only)
        if failures:
            for failure in failures:
                print("SMOKE FAIL: %s" % failure)
            return 1
        print("smoke OK")

    archive = archive_name(release_date)
    archive_path = os.path.join(dist, archive)
    if os.path.isfile(archive_path):
        os.remove(archive_path)
    write_archive(stage_dir, archive_path)
    sha_path = archive_path + ".sha256.txt"
    with open(sha_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("%s  %s\n" % (sha256_of(archive_path), archive))
    print("wrote %s" % archive_path)
    print("wrote %s" % sha_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
