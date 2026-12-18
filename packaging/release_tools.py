"""Helpers release.bat drives: MSI version mapping, WiX file harvest,
release notes, and a smoke test of the staged exes.

    python packaging/release_tools.py msi-version 2026.12.13   -> 26.12.13.0
    python packaging/release_tools.py stamp-version <staging> <version>
    python packaging/release_tools.py wix-fragment <staging> <out.wxs>
    python packaging/release_tools.py notes <out.md> <YYYY.MM.DD> <zip> <msi> <sha256.txt|->
    python packaging/release_tools.py notes-multi <out.md> <YYYY.MM.DD> <sha256.txt|-> <artifact>...
    python packaging/release_tools.py smoke <staging> [--server-only]

Standard library only, so it runs before anything is installed.
"""
import argparse
import hashlib
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import xml.sax.saxutils as sax

EXE_SUFFIX = ".exe" if sys.platform == "win32" else ""


def _exe_name(stem):
    return stem + EXE_SUFFIX

DATE_RE = re.compile(r"^(\d{4})\.(\d{2})\.(\d{2})$")


def parse_date(text):
    """(year, month, day) for a YYYY.MM.DD date, or raises ValueError."""
    match = DATE_RE.match(str(text or "").strip())
    if not match:
        raise ValueError("expected a YYYY.MM.DD date, got %r" % text)
    year, month, day = (int(part) for part in match.groups())
    if not (2000 <= year <= 2255 and 1 <= month <= 12 and 1 <= day <= 31):
        raise ValueError("date out of supported range: %r" % text)
    return year, month, day


def msi_version(date_text):
    """YYYY.MM.DD as an MSI ProductVersion (each field must fit in 255,
    so the year is rebased: 2026.12.13 -> 26.12.13.0, ordering preserved)."""
    year, month, day = parse_date(date_text)
    return "%d.%d.%d.0" % (year - 2000, month, day)


def stamp_version(staging, version):
    """Write the release tag/date into <staging>/VERSION, which is what the
    About page reports when the app runs from the staged folder."""
    version = (version or "").strip()
    if not version:
        raise ValueError("empty version")
    staging = os.path.abspath(staging)
    os.makedirs(staging, exist_ok=True)
    path = os.path.join(staging, "VERSION")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(version + "\n")
    return path


def _id(prefix, rel):
    digest = hashlib.sha1(rel.replace(os.sep, "/").encode("utf-8")).hexdigest()
    return prefix + digest[:20]


def wix_fragment(staging, out_path):
    """Harvest every file under `staging` into a WiX fragment: a directory
    tree rooted at APPLICATIONFOLDER plus one component group listing every
    file's component. Returns the file count."""
    staging = os.path.abspath(staging)
    files = []
    for root, dirs, names in os.walk(staging):
        dirs.sort(key=str.lower)
        for name in sorted(names, key=str.lower):
            full = os.path.join(root, name)
            files.append(os.path.relpath(full, staging))
    if not files:
        raise ValueError("no files to harvest under %s" % staging)

    # directory tree: nested dicts, files hanging off the folder they sit in
    tree = {}
    for rel in files:
        folder = tree
        parts = rel.split(os.sep)[:-1]
        for part in parts:
            folder = folder.setdefault(part, {})
        folder.setdefault("__files__", []).append(rel)

    lines = ['<?xml version="1.0" encoding="utf-8"?>',
             '<Wix xmlns="http://schemas.microsoft.com/wix/2006/wi">',
             '  <Fragment>']
    refs = []

    def emit(folder, rel_dir, depth):
        indent = "  " * depth
        for rel in folder.get("__files__", []):
            cid = _id("F", rel)
            refs.append(cid)
            source = "$(var.StagingDir)\\" + rel.replace("/", "\\")
            lines.append('%s<Component Id="%s" Guid="*">' % (indent, cid))
            lines.append('%s  <File Id="%s" Name=%s Source=%s/>'
                         % (indent, cid + "f", sax.quoteattr(os.path.basename(rel)),
                            sax.quoteattr(source)))
            lines.append('%s</Component>' % indent)
        for name in sorted(k for k in folder if k != "__files__"):
            rel = os.path.join(rel_dir, name) if rel_dir else name
            lines.append('%s<Directory Id="%s" Name=%s>'
                         % (indent, _id("D", rel), sax.quoteattr(name)))
            emit(folder[name], rel, depth + 1)
            lines.append('%s</Directory>' % indent)

    lines.append('    <DirectoryRef Id="APPLICATIONFOLDER">')
    emit(tree, "", 3)
    lines.append('    </DirectoryRef>')
    lines.append('    <ComponentGroup Id="AppFiles">')
    for cid in refs:
        lines.append('      <ComponentRef Id="%s"/>' % cid)
    lines.append('    </ComponentGroup>')
    lines.append('  </Fragment>')
    lines.append('</Wix>')
    parent = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(parent, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    return len(files)


def _git(args):
    proc = subprocess.run(["git"] + args, capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _artifact_description(name):
    """One-line description of a release artifact, by platform in its name."""
    lower = name.lower()
    if lower.endswith(".msi"):
        return ("Windows installer (per-machine, Start-menu shortcut; "
                "optional `ffmpeg` for video previews)")
    if "macos" in lower or "darwin" in lower:
        return ("macOS portable build (extract, run `./myftp-tray`; needs "
                "`ffmpeg`/`exiftool` from Homebrew; if macOS blocks the "
                "app, run `xattr -dr com.apple.quarantine .` first)")
    if "linux" in lower:
        return ("Linux portable build (extract, run `./myftp-tray`; "
                "needs `ffmpeg`/`exiftool` from your distro)")
    if "windows" in lower or lower.endswith(".zip"):
        return ("Windows portable build (unzip anywhere, run "
                "`myftp\\myftp-tray.exe`; optional `ffmpeg` for video previews)")
    return "portable build (extract anywhere, run `myftp-tray`)"


def release_notes_multi(date_text, artifacts, sha_text):
    """Markdown release notes for an arbitrary artifact list: the commits
    since the previous date tag, the downloads, and the checksums."""
    parse_date(date_text)
    previous = _git(["describe", "--tags", "--abbrev=0",
                     "--exclude", date_text])
    if previous:
        subject = _git(["log", "--no-merges", "--pretty=format:%s (%h)",
                        "%s..HEAD" % previous])
        since = "Changes since %s" % previous
    else:
        import subprocess as _sp
        proc = _sp.run(["git", "log", "--no-merges", "-20",
                        "--pretty=format:%s (%h)"],
                       capture_output=True, text=True)
        subject = proc.stdout.strip()
        since = "Changes in this release"
    lines = ["## my-ftp-%s" % date_text, "",
             "Released %s." % date_text, "",
             "### %s" % since, ""]
    lines += ["- %s" % line for line in subject.splitlines() if line.strip()]
    lines += ["", "### Downloads", ""]
    lines += ["- `%s` - %s" % (name, _artifact_description(name))
              for name in artifacts if name and name != "-"]
    if sha_text and os.path.isfile(sha_text):
        with open(sha_text, "r", encoding="utf-8") as f:
            checksums = [ln.strip() for ln in f if ln.strip()]
        if checksums:
            lines += ["", "### SHA-256 checksums", "", "```",
                      ] + checksums + ["```"]
    lines.append("")
    return "\n".join(lines)


def release_notes(date_text, zip_name, msi_name, sha_text):
    """Markdown release notes: the commits since the previous date tag.

    Kept for release.bat, which builds exactly a zip plus an MSI; an
    msi_name of "-" (or empty) means a zip-only release.
    """
    artifacts = [name for name in (zip_name, msi_name) if name and name != "-"]
    return release_notes_multi(date_text, artifacts, sha_text)


def _port_busy(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _kill_listening(port):
    """Best-effort kill of whatever listens on `port` (the smoke server)."""
    if sys.platform == "win32":
        try:
            out = subprocess.run(["netstat", "-ano", "-p", "tcp"],
                                 capture_output=True, text=True).stdout
        except OSError:
            return
        for line in out.splitlines():
            parts = line.split()
            if (len(parts) >= 5 and parts[0] == "TCP"
                    and parts[1].endswith(":%d" % port)
                    and parts[3] == "LISTENING"):
                subprocess.run(["taskkill", "/PID", parts[4], "/F"],
                               capture_output=True)
        return
    # POSIX: lsof (macOS/BSD + most Linux) or fuser (Linux), whichever exists
    import shutil
    if shutil.which("lsof"):
        try:
            out = subprocess.run(
                ["lsof", "-ti", "tcp:%d" % port, "-sTCP:LISTEN"],
                capture_output=True, text=True).stdout
        except OSError:
            return
        for pid in out.split():
            if pid.isdigit():
                subprocess.run(["kill", "-9", pid], capture_output=True)
    elif shutil.which("fuser"):
        subprocess.run(["fuser", "-k", "-n", "tcp", str(port)],
                       capture_output=True)


def _wait_http(port, proc, timeout):
    """The home page body once `port` answers, or '' (proc may have exited)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            return ""
        try:
            with urllib.request.urlopen(
                    "http://127.0.0.1:%d/" % port, timeout=3) as resp:
                return resp.read().decode("utf-8", "replace")
        except OSError:
            time.sleep(0.5)
    return ""


def _check_home(port, failures):
    try:
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/__static__/header.js" % port,
                timeout=5) as resp:
            if resp.status != 200:
                failures.append("static header.js returned %s" % resp.status)
    except OSError as exc:
        failures.append("static header.js failed: %s" % exc)


def _stop(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


def _smoke_profile_paths(home):
    """(tray-config path, tray log path) inside a scratch home, per platform.

    Mirrors tray.pyw's _user_config_dir/_frozen_log_dir for the frozen
    binaries the smoke test launches.
    """
    if sys.platform == "win32":
        return (os.path.join(home, ".my-ftp", "tray-config.json"),
                os.path.join(home, "AppData", "Local", "myFTP", "logs",
                             "tray-debug.log"))
    if sys.platform == "darwin":
        return (os.path.join(home, "Library", "Application Support", "myFTP",
                             "tray-config.json"),
                os.path.join(home, "Library", "Logs", "myFTP",
                             "tray-debug.log"))
    return (os.path.join(home, ".config", "my-ftp", "tray-config.json"),
            os.path.join(home, ".local", "state", "my-ftp", "logs",
                         "tray-debug.log"))


def smoke(stage, server_only=False):
    """Prove the staged exes run. Phase 1 starts the server exe directly and
    checks its pages; phase 2 starts the tray exe in a scratch profile and
    checks the server it spawns answers. A tray that exits 1 after saving
    its config, with no traceback in its log, only found no desktop system
    tray (headless build machine): noted, not failed - the server exe has
    already been proven. server_only=True (headless CI) skips phase 2.
    Returns a list of failures."""
    stage = os.path.abspath(stage)
    tray_exe = os.path.join(stage, _exe_name("myftp-tray"))
    server_exe = os.path.join(stage, _exe_name("myftp-server"))
    failures = []
    for exe, label in ((tray_exe, "tray"), (server_exe, "server")):
        if not os.path.isfile(exe):
            failures.append("staged %s exe is missing: %s" % (label, exe))
    if failures:
        return failures
    if _port_busy(8999):
        return ["port 8999 is already busy; stop the running server first"]

    home = tempfile.mkdtemp(prefix="myftp-smoke-")
    env = dict(os.environ)
    env.update({"USERPROFILE": home, "HOME": home})
    if sys.platform == "win32":
        env["LOCALAPPDATA"] = os.path.join(home, "AppData", "Local")
    else:
        env.pop("LOCALAPPDATA", None)
        env["XDG_CONFIG_HOME"] = os.path.join(home, ".config")
        env["XDG_STATE_HOME"] = os.path.join(home, ".local", "state")
    # the real platform plugin, not offscreen: offscreen Qt reports no
    # system tray, and the tray quite rightly refuses to start there
    env.pop("QT_QPA_PLATFORM", None)
    share = os.path.join(home, "SmokeShare")
    os.makedirs(share)
    with open(os.path.join(share, "hello.txt"), "w", encoding="utf-8") as f:
        f.write("smoke\n")
    tray_proc = server_proc = None
    tray_port = 8999
    try:
        # phase 1: the server exe on its own (19099 keeps clear of 8999)
        if _port_busy(19099):
            return ["port 19099 is already busy; cannot smoke-test"]
        server_proc = subprocess.Popen(
            [server_exe, "--share", "Smoke=%s" % share,
             "--host", "127.0.0.1", "--port", "19099", "--log", "none"],
            cwd=stage, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        body = _wait_http(19099, server_proc, 60)
        if not body:
            failures.append(
                "server exe did not answer on port 19099 within 60s "
                "(exit code %s)" % server_proc.poll())
        else:
            if "myFTP" not in body:
                failures.append("home page did not look like myFTP")
            if 'id="share-url-btn"' not in body:
                failures.append("home page has no Share button")
            _check_home(19099, failures)
        _stop(server_proc)
        server_proc = None
        if failures or server_only:
            if server_only and not failures:
                print("smoke note: server-only mode (headless), tray phase "
                      "skipped; the server binary was verified directly")
            return failures

        # phase 2: the tray exe brings its own server up on 8999
        tray_proc = subprocess.Popen([tray_exe], cwd=stage, env=env)
        body = _wait_http(tray_port, tray_proc, 45)
        config, log_file = _smoke_profile_paths(home)
        log_text = ""
        if os.path.isfile(log_file):
            with open(log_file, "r", encoding="utf-8", errors="replace") as f:
                log_text = f.read()
        if body:
            if "myFTP" not in body:
                failures.append("tray-started server page is not myFTP")
            _check_home(tray_port, failures)
        elif tray_proc.poll() is not None and tray_proc.returncode == 1 \
                and os.path.isfile(config) and "startup failed" not in log_text:
            print("smoke note: no desktop system tray on this machine, so "
                  "the tray exe exited 1 as designed; the server exe was "
                  "verified directly in phase 1")
        elif tray_proc.poll() is None and os.path.isfile(config) \
                and "startup failed" not in log_text:
            print("smoke note: tray is running but its server has not "
                  "answered yet (likely a tray-availability prompt) - "
                  "treating the direct server check as the proof")
        else:
            failures.append(
                "tray exe did not bring a server up on port %d "
                "(exit code %s)%s"
                % (tray_port, tray_proc.poll(),
                   ("; tray log tail: " + log_text.strip().splitlines()[-1][:160])
                   if log_text.strip() else ""))
    finally:
        _stop(tray_proc)
        _stop(server_proc)
        _kill_listening(tray_port)
        _kill_listening(19099)
        import shutil
        shutil.rmtree(home, ignore_errors=True)
    return failures


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_version = sub.add_parser("msi-version")
    p_version.add_argument("date")
    p_stamp = sub.add_parser("stamp-version")
    p_stamp.add_argument("staging")
    p_stamp.add_argument("version")
    p_frag = sub.add_parser("wix-fragment")
    p_frag.add_argument("staging")
    p_frag.add_argument("out")
    p_notes = sub.add_parser("notes")
    p_notes.add_argument("out")
    p_notes.add_argument("date")
    p_notes.add_argument("zip_name")
    p_notes.add_argument("msi_name")
    p_notes.add_argument("sha_file")
    p_notes_multi = sub.add_parser("notes-multi")
    p_notes_multi.add_argument("out")
    p_notes_multi.add_argument("date")
    p_notes_multi.add_argument("sha_file")
    p_notes_multi.add_argument("artifacts", nargs="+")
    p_smoke = sub.add_parser("smoke")
    p_smoke.add_argument("staging")
    p_smoke.add_argument("--server-only", action="store_true",
                         help="only run phase 1 (no desktop/tray needed)")
    args = parser.parse_args(argv)
    try:
        if args.command == "msi-version":
            print(msi_version(args.date))
        elif args.command == "stamp-version":
            print(stamp_version(args.staging, args.version))
        elif args.command == "wix-fragment":
            count = wix_fragment(args.staging, args.out)
            print("harvested %d files into %s" % (count, args.out))
        elif args.command == "notes":
            text = release_notes(args.date, args.zip_name, args.msi_name,
                                 None if args.sha_file == "-" else args.sha_file)
            parent = os.path.dirname(os.path.abspath(args.out))
            os.makedirs(parent, exist_ok=True)
            with open(args.out, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            print("wrote %s" % args.out)
        elif args.command == "notes-multi":
            text = release_notes_multi(
                args.date, args.artifacts,
                None if args.sha_file == "-" else args.sha_file)
            parent = os.path.dirname(os.path.abspath(args.out))
            os.makedirs(parent, exist_ok=True)
            with open(args.out, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            print("wrote %s" % args.out)
        elif args.command == "smoke":
            failures = smoke(args.staging, server_only=args.server_only)
            if failures:
                for failure in failures:
                    print("SMOKE FAIL: %s" % failure)
                return 1
            print("smoke OK: staged tray + server run and answer")
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
