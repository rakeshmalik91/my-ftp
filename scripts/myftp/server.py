"""The server process: command line, binding and the serving loop.

main() is what `python serve.py` runs: it reads the served folders, decides
where uploads land, opens the debug log, refuses to start a second server on
a port that is already taken, and then serves.
"""
import argparse
import json
import os
import shutil
import sys
import threading
import traceback

from http.server import ThreadingHTTPServer

from myftp import state, transcode
from myftp.handler import Handler
from myftp.net import lan_addresses, port_in_use


class Server(ThreadingHTTPServer):
    daemon_threads = True
    DEFAULT_MAX_WORKERS = 64

    def __init__(self, server_address, RequestHandlerClass,
                 bind_and_activate=True, max_workers=None):
        self.max_workers = max_workers or self.DEFAULT_MAX_WORKERS
        self._thread_semaphore = threading.Semaphore(self.max_workers)
        super().__init__(server_address, RequestHandlerClass, bind_and_activate)

    def process_request(self, request, client_address):
        """Start a new thread to process the request, bounded by max_workers."""
        if hasattr(self, "_thread_semaphore"):
            self._thread_semaphore.acquire()
        try:
            t = threading.Thread(target=self._bounded_process_request_thread,
                                 args=(request, client_address))
            t.daemon = self.daemon_threads
            t.start()
        except Exception:
            if hasattr(self, "_thread_semaphore"):
                self._thread_semaphore.release()
            raise

    def _bounded_process_request_thread(self, request, client_address):
        """Execute request and ensure semaphore is released upon completion."""
        try:
            self.finish_request(request, client_address)
        except Exception:
            self.handle_error(request, client_address)
        finally:
            try:
                self.shutdown_request(request)
            finally:
                if hasattr(self, "_thread_semaphore"):
                    self._thread_semaphore.release()

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError,
                            ConnectionAbortedError)):
            return
        if state.LOG.handlers:
            state.LOG.error("Unhandled server error from %s\n%s",
                            client_address, traceback.format_exc())


def main():
    parser = argparse.ArgumentParser(
        description="Serve local folders with in-browser media previews.")
    parser.add_argument("folder", nargs="?", default=None,
                        help="Folder to share, named after it (default: the "
                             "current directory; ignored when --share is used)")
    parser.add_argument("--share", action="append", default=[],
                        metavar="NAME=PATH",
                        help="Serve PATH under the name NAME; repeat for more "
                             "folders")
    parser.add_argument("--shares", metavar="FILE", default=None,
                        help="JSON file of {name: path} pairs to serve")
    parser.add_argument("--upload", metavar="PATH", default=None,
                        help="Folder uploads land in (default: the first "
                             "served folder/" + state.SHARE_DIR_NAME + ")")
    parser.add_argument("--no-upload", action="store_true",
                        help="Disable file uploads")
    parser.add_argument("--host", default="0.0.0.0",
                        help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8999, help="Port (default: 8999)")
    parser.add_argument("--force", action="store_true",
                        help="Start even if the port already has a listener")
    parser.add_argument("--threads", type=int, default=64,
                        help="Maximum concurrent worker threads (default: 64)")
    parser.add_argument("--max-upload", type=int, default=None,
                        help="Maximum upload file size in bytes (default: unlimited)")
    parser.add_argument("--video-encoder", default="auto",
                        choices=["auto", "h264_nvenc", "h264_qsv", "h264_amf",
                                 "h264_videotoolbox", "libx264"],
                        help="H.264 video encoder for transcode (default: auto; "
                             "auto prefers the platform GPU encoder: NVENC/QSV/AMF "
                             "on Windows, VideoToolbox on macOS)")
    parser.add_argument("--log", metavar="FILE", default=state.DEFAULT_LOG,
                        help="Debug log file (default: logs/serve-debug.log "
                             "next to serve.py, or 'none' to disable)")
    parser.add_argument("--public-base", metavar="URL", default="",
                        help="Base URL the Share buttons copy (default: the "
                             "active public tunnel URL, else the LAN address)")
    parser.add_argument("--hide-logs-on-public", dest="hide_logs_on_public",
                        action="store_true", default=True,
                        help="Hide the server logs when a page is opened "
                             "through the public tunnel URL (default)")
    parser.add_argument("--show-logs-on-public", dest="hide_logs_on_public",
                        action="store_false",
                        help="Show the server logs even on the public URL")
    parser.add_argument("--disable-upload-on-public",
                        dest="disable_upload_on_public",
                        action="store_true", default=False,
                        help="Disable uploads when a page or request comes "
                             "through the public tunnel URL")
    parser.add_argument("--allow-upload-on-public",
                        dest="disable_upload_on_public",
                        action="store_false",
                        help="Allow uploads on the public tunnel URL (default)")
    args = parser.parse_args()
    state.PUBLIC_BASE = args.public_base
    state.HIDE_LOGS_ON_PUBLIC = args.hide_logs_on_public
    state.DISABLE_UPLOAD_ON_PUBLIC = args.disable_upload_on_public

    shares = {}
    if args.shares:
        try:
            with open(args.shares, "r", encoding="utf-8") as f:
                shares = json.load(f)
        except (OSError, ValueError) as exc:
            sys.exit(f"error: could not read {args.shares}: {exc}")
        if not isinstance(shares, dict):
            sys.exit(f"error: {args.shares} must map names to folder paths")
    for entry in args.share:
        name, sep, path = entry.partition("=")
        if not sep or not name or not path:
            sys.exit(f"error: --share expects NAME=PATH, got '{entry}'")
        shares[name] = path
    if not shares:
        folder = os.path.abspath(os.path.expanduser(
            args.folder or "."))
        shares[os.path.basename(folder) or "folder"] = folder

    for name, path in list(shares.items()):
        real = os.path.abspath(os.path.expanduser(path))
        # names are unique per folder, each one its own top level URL
        shares[name] = real
    if len(set(n.lower() for n in shares)) != len(shares):
        sys.exit("error: served folder names must be unique")
    state.SHARES.update(shares)
    state.SHARE_LOOKUP.update({name.lower(): name for name in shares})

    # The uploads folder: one configurable destination for every upload,
    # defaulting to <first served folder>/UPLOADS. It is served silently under
    # a hidden name so it can be browsed (/__uploads__/) without showing up as
    # a mounted folder anywhere.
    if args.max_upload is not None:
        state.MAX_UPLOAD_SIZE = args.max_upload
    if args.no_upload:
        state.UPLOAD_ROOT = None
    else:
        if args.upload:
            upload_root = os.path.abspath(os.path.expanduser(args.upload))
        else:
            first = next(iter(state.SHARES.values()), None)
            upload_root = (os.path.join(first, state.SHARE_DIR_NAME) if first
                           else os.path.join(os.getcwd(), state.SHARE_DIR_NAME))
        state.UPLOAD_ROOT = upload_root
        state.SHARES[state.UPLOAD_SHARE_NAME] = upload_root
        state.SHARE_LOOKUP[state.UPLOAD_SHARE_NAME.lower()] = \
            state.UPLOAD_SHARE_NAME
        state.HIDDEN_SHARES.add(state.UPLOAD_SHARE_NAME)
        try:
            os.makedirs(upload_root, exist_ok=True)
        except OSError as exc:
            print("warning: could not create the uploads folder %s: %s"
                  % (upload_root, exc))

    # A folder that is not there right now (an unplugged drive) still gets
    # served: it shows on the home page marked "not available" and opens as
    # an "not available" page, so nothing has to be reconfigured when the
    # drive comes back.
    for name, path in state.SHARES.items():
        if not os.path.isdir(path):
            print("warning: /%s -> %s is not available (missing folder)"
                  % (name, path))

    log_path = None
    if args.log.strip().lower() != "none":
        log_path = state.resolve_log_path(args.log)
        if log_path:
            state.setup_logging(log_path)
        else:
            print("warning: could not open a log file; running without one.")

    if port_in_use(args.host, args.port) and not args.force:
        sys.exit(f"error: port {args.port} is already in use by another server.\n"
                 f"       Close it (stop.bat on Windows, stop.sh on Linux/macOS,\n"
                 f"       or pick --port N), then run again.\n"
                 f"       Use --force only if you know it is not a serve.py instance.")

    try:
        server = Server((args.host, args.port), Handler, max_workers=args.threads)
    except OSError as exc:
        sys.exit(f"error: could not bind {args.host}:{args.port} - {exc}")

    addresses = [f"http://127.0.0.1:{args.port}/"] + [
        f"http://{ip}:{args.port}/" for ip in lan_addresses(args.port)]
    if len(state.SHARES) == 1:
        print(f"Serving  {list(state.SHARES.values())[0]}")
    else:
        print("Serving")
        for name, path in state.SHARES.items():
            print(f"  /{name}  ->  {path}")
    for url in addresses:
        print(f"  {url}")
    if len(addresses) == 1:
        print("  (no LAN IP found - other devices may not be reachable)")
    print("Press Ctrl+C to stop.\n")
    if log_path:
        print(f"Debug log: {log_path}\n")

    ffmpeg = shutil.which("ffmpeg")
    detect_thread = None
    if ffmpeg and args.video_encoder == "auto":
        # Probe for a hardware encoder in the background: spawning ffmpeg
        # can take seconds on some platforms, and the socket is already
        # listening - first requests must be answered (with the libx264
        # fallback) instead of stalling in the backlog until it finishes.
        def _detect_encoder():
            encoder = transcode.detect_h264_encoder(ffmpeg)
            if state.LOG.handlers:
                state.LOG.info("Transcode H.264 video encoder: %s", encoder)

        detect_thread = threading.Thread(target=_detect_encoder,
                                         name="encoder-detect", daemon=True)
        detect_thread.start()
    elif ffmpeg:
        transcode.H264_ENCODER = args.video_encoder
        if state.LOG.handlers:
            state.LOG.info("Transcode H.264 video encoder: %s",
                           args.video_encoder)

    if state.LOG.handlers:
        state.LOG.info("Started serving %s on %s (pid %d)",
                       ", ".join("/%s->%s" % kv
                                 for kv in state.SHARES.items()),
                       ", ".join(addresses), os.getpid())

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        if state.LOG.handlers:
            state.LOG.info("Stopped by user")
        print("\nStopped.")
    finally:
        if detect_thread is not None:
            detect_thread.join(timeout=2)
        server.server_close()
