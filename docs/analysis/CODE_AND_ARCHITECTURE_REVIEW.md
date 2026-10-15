# Repository Code & Architecture Review: `my-ftp`

**Document Version:** 1.0  
**Date:** October 2026  
**Repository:** [my-ftp](file:///d:/Projects/my-ftp)  
**Scope:** Complete repository codebase (`scripts/myftp/`, `static/`, `templates/`, `tray.pyw`, `test/`) and existing documentation (`docs/`, `docs/features/`).

---

## 1. Executive Summary & System Scorecard

`my-ftp` is a multi-folder HTTP file server, media streaming platform, and Single Page Application (SPA) with a native Windows system tray controller. It follows a zero-third-party-runtime-dependency philosophy for its core server, leveraging Python's standard library (`http.server`, `threading`, `subprocess`, `hashlib`, `mimetypes`) and vanilla JavaScript in the browser, while interfacing defensively with host binaries (`ffmpeg`, `exiftool`) and optional libraries (`Pillow`, `pillow-heif`, `PySide6`).

### System Scorecard

| Area | Grade | Summary & Findings |
| :--- | :---: | :--- |
| **System Architecture** | **A-** | Cohesive, highly responsive SPA hydration pattern; robust streaming and caching design; clean separation of persistent UI (`#spa-persist`) and swappable views (`#spa-view`). |
| **Code Quality & Craftsmanship** | **A-** | Idiomatic Python and clean vanilla JavaScript; thoughtful thread concurrency controls (`IMAGE_SEMAPHORE`, per-file locks); extensive error logging. |
| **Test Suite & Verification** | **A** | Exceptional test hygiene with 844 Python unit/integration tests and 149 client JS tests covering HTTP parsing, range requests, security traversal, and UI event flows. |
| **Security & Hardening** | **B+** | Strong path-traversal defenses (`split_url`, `safe_upload_path`); subprocess commands use argument lists (no `shell=True`). Lacks upload payload quotas and thread pool bounds. |
| **Documentation Accuracy** | **C+** | Well-written and beautifully structured, but **significant documentation drift** exists in core subsystems (transcoding pipeline, thumbnail caching, upload encoding, SPA routing mechanism). |

---

## 2. System Architecture & Design Patterns

```mermaid
graph TB
    subgraph Client["Client Browser (Vanilla JS Single Page App)"]
        Router["SPA Router (static/spa.js)<br/>DOMParser Swapping"]
        Persist["#spa-persist<br/>Persistent Audio, Overlays, Dialogs"]
        View["#spa-view<br/>Swappable Views (Listing, Media, Edit)"]
        Services["Client Services<br/>Select, Details, Confirm, Infer"]
    end

    subgraph Server["Server Engine (scripts/myftp/)"]
        HTTP["ThreadingHTTPServer (server.py)<br/>daemon_threads = True"]
        Handler["Handler (handler.py)<br/>Mixins: Info, Music, Listing, FileView"]
        State["State Management (state.py)<br/>SHARES, UPLOAD_ROOT, App Config"]
        Transcode["Transcoding Engine (transcode.py)<br/>+faststart MP4, 8GB LRU Cache"]
        Images["Image & Frame Engine (images.py)<br/>SEMAPHORE Throttle, 4GB LRU Cache"]
        Exif["Metadata & IFD Parser (exif.py)<br/>Direct IFD Read + ExifTool Fallback"]
        ListingMod["Directory Engine (listing.py)<br/>Date Grouping, Sort, Search"]
    end

    subgraph Host["Host Environment & External Tools"]
        FFmpeg["ffmpeg / ffprobe (PATH)"]
        ExifTool["exiftool.exe (lib/exif-tools/)"]
        Pillow["Pillow / pillow-heif (Optional)"]
        FS["Local Filesystem / Drives"]
    end

    Client <-->|HTTP / Range Requests| Handler
    Handler --> State
    Handler --> ListingMod
    Handler --> Images
    Handler --> Transcode
    Handler --> Exif
    Images --> Pillow
    Images --> FFmpeg
    Images --> ExifTool
    Transcode --> FFmpeg
    Exif --> ExifTool
    Handler --> FS
```

### 2.1 The Zero-Dependency Core Philosophy
The core server relies exclusively on the Python standard library. It does not introduce dependencies like Flask, FastAPI, Django, or a database engine (SQLite/PostgreSQL). Persistence is file-based:
- Configuration: JSON files (`assets/tray-config.json`, `assets/view-config.json`).
- Media Caching: Dedicated temporary directories (`%TEMP%\myftp-images`, `%TEMP%\myftp-converted`).
- Client State: Browser `localStorage` (sort order, group collapse states, 1-hour folder inference cache).

### 2.2 Server Mixin Architecture
The HTTP request handler in [`scripts/myftp/handler.py`](file:///d:/Projects/my-ftp/scripts/myftp/handler.py) avoids monolithic bloat by combining four domain-specific mixins:
```python
class Handler(InfoMixin, MusicMixin, ListingMixin, FileViewMixin, BaseHTTPRequestHandler):
```
- [`InfoMixin`](file:///d:/Projects/my-ftp/scripts/myftp/views.py#L35): Handles `?about` and `?logs` overlays and JSON diagnostic status.
- [`MusicMixin`](file:///d:/Projects/my-ftp/scripts/myftp/views.py#L85): Manages audio playlist rendering, duration extraction (`?durations=1`), and playback state.
- [`ListingMixin`](file:///d:/Projects/my-ftp/scripts/myftp/views.py#L198): Handles directory indexing, date-grouping (Today, Yesterday, Last 7d, etc.), cover art detection, and search filtering (`?q=`).
- [`FileViewMixin`](file:///d:/Projects/my-ftp/scripts/myftp/views.py#L398): Handles single-item viewers for images, videos, audio, PDF (bundled PDF.js), and text files.
- [`BaseHTTPRequestHandler`](file:///d:/Projects/my-ftp/scripts/myftp/handler.py#L123): Provides core HTTP parsing, byte-range slicing (`206 Partial Content`), streaming zip generation, and file uploads.

### 2.3 Single Page Application (SPA) Engine
The client router in [`static/spa.js`](file:///d:/Projects/my-ftp/static/spa.js) implements an uncommonly resilient architecture:
1. **Server-Side Rendered Base**: The server renders complete, standalone HTML documents for every route. A direct URL request, page refresh, or curl request works out-of-the-box.
2. **Client-Side Progressive Upgrade**: On page load, `spa.js` creates `#spa-persist` and `#spa-view` wrappers.
3. **DOMParser Swapping**: On link navigation, `spa.js` fetches the target URL via `fetch(url, { headers: { "X-Requested-With": "spa" } })`. It parses the response HTML via browser `DOMParser`, extracts `#spa-view` content, updates document chrome (classes, `<title>`, and dynamic stylesheets via `swapStyles`), adopts persistent modals into `#spa-persist`, and re-executes page-specific data scripts (`window.IMG_NAV`, `VP_SRC`, etc.).
4. **Persistent Elements**: Critical interactive components—most notably the `<audio>` element (`#music-pop`), mediaSession handlers, and upload/confirm modals—reside in `#spa-persist` and are **never unmounted** during navigation.

### 2.4 Desktop Tray Architecture
The Windows tray app [`tray.pyw`](file:///d:/Projects/my-ftp/tray.pyw) uses dynamic import binding across PySide6, PyQt6, PyQt5, and PySide2. It supervises `scripts/serve.py` as a decoupled subprocess with `CREATE_NO_WINDOW`, polls the socket to verify server readiness, synchronizes configuration with `assets/tray-config.json`, and registers Windows Startup shortcuts.

---

## 3. Component-by-Component Code Review

### 3.1 Server Request Lifecycle & Routing (`scripts/myftp/`)

#### [`handler.py`](file:///d:/Projects/my-ftp/scripts/myftp/handler.py)
- **Routing Implementation**: Implemented inside `_do_get` and `_do_post`. Dispatches via query flags (`?raw=1`, `?zip=1`, `?meta=1`, `?infer=1`, `?durations=1`, `?frame=1`, `?about`, `?logs`).
- **Byte Range Streaming (`send_file`)**: Robust implementation of RFC 7233 byte ranges via [`parse_range`](file:///d:/Projects/my-ftp/scripts/myftp/handler.py#L38). Supports suffix ranges (`bytes=-500`) and open-ended ranges (`bytes=1000-`), returning `206 Partial Content` with `Content-Range`. Essential for seeking in video/audio and lazy page loading in PDF.js.
- **Streaming ZIP Engine (`_zip_response`)**: Uses a custom non-seekable file-like wrapper `_ZipWriter` passing directly to standard library `zipfile.ZipFile`. Emits chunks to `wfile` in real time without buffering the entire archive in memory. Tracks progress (`bytes`, `entries`) in `_ZipJob` accessible via `?zipprogress=<token>`.
- **Upload Engine (`_do_post`)**: Accepts direct binary streams with `?share=<relative_path>`. Avoids multipart boundary parsing overhead. Validates path containment via `safe_upload_path`. Reads chunks of `min(256KB, remaining)` directly into disk. If client disconnects early, partial files are safely removed.

#### [`images.py`](file:///d:/Projects/my-ftp/scripts/myftp/images.py) & [`exif.py`](file:///d:/Projects/my-ftp/scripts/myftp/exif.py)
- **Concurrency Throttling**: Employs `IMAGE_SEMAPHORE = threading.BoundedSemaphore(max(1, cpu_count - 1))`. This prevents massive parallel grid thumbnail requests (e.g., 100 tiles loading at once) from saturating all server threads and locking up the UI.
- **RAW & Preview Pipeline**: Parses TIFF IFD structures natively in pure Python to extract embedded JPEG preview streams from Sony ARW, Canon CR2, Nikon NEF, DNG, etc. Falls back to bundled ExifTool.
- **EXIF Orientation**: Correctly reads EXIF orientation tags (1–8) and applies appropriate transposition transforms (e.g. `ROTATE_270`, `TRANSPOSE`, or ffmpeg `transpose=1`) so portrait/rotated images display correctly in grid thumbnails, viewer previews, and details panels.
- **Cache Eviction**: Implements LRU cache pruning (`prune_image_cache`) enforcing a 4 GB limit (`IMAGE_CACHE_LIMIT`).

#### [`transcode.py`](file:///d:/Projects/my-ftp/scripts/myftp/transcode.py) & [`media.py`](file:///d:/Projects/my-ftp/scripts/myftp/media.py)
- **Stream-Copy vs. Re-Encode**: Probes input codecs using `ffprobe`. If audio or video codec is already web-safe (`h264`, `vp8`, `vp9`, `av1` / `aac`, `mp3`, `opus`, `flac`), it passes `-c:v copy` or `-c:a copy` respectively, avoiding unnecessary CPU transcoding.
- **Faststart Caching**: When transcoding non-web formats (HEVC, MKV, AVI, WMV), ffmpeg encodes to a temporary file with `-movflags +faststart` placing the `moov` atom at the front. The file is saved to `%TEMP%\myftp-converted\` with an 8 GB LRU cap (`prune_convert_cache`). The web player polls `?status=1` until ready, then streams with full seek support.

#### [`listing.py`](file:///d:/Projects/my-ftp/scripts/myftp/listing.py) & [`kinds.py`](file:///d:/Projects/my-ftp/scripts/myftp/kinds.py)
- **Date Grouping**: Groups files intelligently into natural chronological buckets (`Today`, `Yesterday`, `Last 7 Days`, `Earlier This Month`, `Earlier This Year`, previous calendar years).
- **Hidden File Filtering**: Automatically excludes Windows system clutter (`desktop.ini`, `thumbs.db`, `$RECYCLE.BIN`, hidden dotfiles).

### 3.2 Client Architecture & Viewers (`static/`)

#### [`spa.js`](file:///d:/Projects/my-ftp/static/spa.js)
- Intercepts anchor clicks and history navigation (`popstate`).
- Replaces `<style>` dynamically on each navigation, preventing CSS style collisions between grid layouts and media viewers while preserving shell styles.
- Flushes and re-binds global event handlers and scripts.
- Graceful degradation: if any network error or non-HTML response occurs, cleanly falls back to native browser page navigation.

#### [`music-player.js`](file:///d:/Projects/my-ftp/static/music-player.js)
- Seamless audio player that survives page navigation.
- Integrates with `navigator.mediaSession` (metadata, lock-screen play/pause/prev/next controls).
- Supports seeded pseudo-random shuffle reproducibility (`?play=1&shuffle=1&seed=...&i=...`).
- Audio visualization engine rendering animated canvas visualizers.

#### [`video-player.js`](file:///d:/Projects/my-ftp/static/video-player.js) & [`image-viewer.js`](file:///d:/Projects/my-ftp/static/image-viewer.js)
- Full keyboard control maps (`Space`, `J`/`K`/`L`, arrows, `F` for fullscreen, `C` for subtitles).
- Touch gesture support: double-tap left/right for 10s/30s seek, pinch-to-zoom on images, swipe navigation.
- Client-side SRT/VTT parsing and cue overlay rendering without depending on buggy native `<track>` styling.

---

## 4. Security, Robustness & Hygiene Review

### 4.1 Path Traversal & File Isolation
- **Mechanism**: [`Handler.split_url()`](file:///d:/Projects/my-ftp/scripts/myftp/handler.py#L129) unquotes the URL, extracts the share prefix, maps to the physical filesystem root, normalizes the path via `os.path.normpath`, and strictly asserts:
  ```python
  if full not in (base, root) and not full.startswith(root + os.sep):
      return None, None
  ```
- **Evaluation**: Highly effective defense against `..` directory traversal and absolute path injection.
- **Upload Hardening**: [`safe_upload_path()`](file:///d:/Projects/my-ftp/scripts/myftp/kinds.py#L182) strips leading slashes and drive specifiers, replaces backslashes with forward slashes, and ensures destination paths reside strictly under `UPLOAD_ROOT`.

### 4.2 Subprocess Execution
- **Mechanism**: Calls to `ffmpeg`, `ffprobe`, and `exiftool` in `transcode.py`, `media.py`, `images.py`, and `exif.py` use explicit argument lists (e.g. `[ffmpeg, "-i", src, ...]`).
- **Evaluation**: Never uses `shell=True`. Windows console popups are suppressed cleanly using `startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW` (`NO_WINDOW`). No shell injection vulnerabilities detected.

### 4.3 Denial of Service & Resource Caps
- **Current Strengths**:
  - `IMAGE_SEMAPHORE` caps CPU-heavy image/video decodes to CPU core count minus 1.
  - Per-target locks (`_image_lock`, `CONVERT_LOCK`) prevent duplicate redundant processing of the same asset.
  - Automatic LRU cache eviction protects disk space (4 GB for images, 8 GB for transcoded videos).
- **Vulnerabilities / Gaps**:
  - **Thread-per-Request Concurrency**: `ThreadingHTTPServer` spawns an unbounded OS thread for each incoming connection. A burst of hundreds of simultaneous keep-alive HTTP connections can exhaust Python thread resources or file descriptors.
  - **Unbounded Upload Size**: `_do_post` accepts uploads of arbitrary length, limited only by available disk space. Malicious or accidental uploads can fill the host drive.
  - **Directory Walk Exhaustion**: Calling `?sizecheck=1` or `?zip=1` on a massive folder tree with millions of files executes a synchronous `os.walk` that blocks worker threads.

---

## 5. Comprehensive Documentation Audit

An in-depth review of existing repository documentation (`docs/` and `docs/features/`) revealed substantial architectural drift. The documentation frequently describes earlier iterations of the system that have since been re-architected.

### Documentation Discrepancy Matrix

| Document | Topic / Section | Documented Statement | Actual Implementation in Code | Severity |
| :--- | :--- | :--- | :--- | :---: |
| [`docs/ARCHITECTURE.md`](file:///d:/Projects/my-ftp/docs/ARCHITECTURE.md#L121) | Video Transcoding Pipeline | Claims ffmpeg streams chunked MP4 to stdout via pipe (`pipe:1`), `Accept-Ranges: none`, stateless with no caching, and seeking restarts ffmpeg. | Completely obsolete. [`transcode.py`](file:///d:/Projects/my-ftp/scripts/myftp/transcode.py) writes complete files to `%TEMP%\myftp-converted\` with `+faststart`. Client polls `?status=1`. Fully cached (8 GB LRU cap), and served with standard byte ranges (`Accept-Ranges: bytes`). | **High** |
| [`docs/features/TRANSCODING.md`](file:///d:/Projects/my-ftp/docs/features/TRANSCODING.md#L45) | Transcoding Architecture | Claims fragmented MP4 streaming over pipe, no caching, and restart on seek. Mentions a legacy "Convert with ffmpeg" button. | Same as above. Uses file-based transcode caching with stream-copy codec detection, ultrafast H.264 fallback, and status polling. | **High** |
| [`docs/features/SPA.md`](file:///d:/Projects/my-ftp/docs/features/SPA.md#L83) & [`AGENTS.md`](file:///d:/Projects/my-ftp/.agents/AGENTS.md#L72) | Server-Side Rendering & SPA Fetch | Claims the server checks header `X-SPA-Fetch: 1` and returns only the `#spa-view` HTML fragment. | `X-SPA-Fetch` is never checked by the server. Server always returns the full HTML document. [`spa.js`](file:///d:/Projects/my-ftp/static/spa.js#L287) sends `X-Requested-With: spa`, parses full HTML with `DOMParser`, and extracts `#spa-view` in JavaScript. | **High** |
| [`docs/features/THUMBNAILS.md`](file:///d:/Projects/my-ftp/docs/features/THUMBNAILS.md#L21) | Image Thumbnail Generation | Claims native images (JPEG/PNG) are served directly and browser scales them. | Server scales native images down to `THUMB_WIDTH = 320` via [`_send_fitted_jpeg`](file:///d:/Projects/my-ftp/scripts/myftp/handler.py#L514) to minimize network payload. | **Medium** |
| [`docs/features/THUMBNAILS.md`](file:///d:/Projects/my-ftp/docs/features/THUMBNAILS.md#L48) | Video Thumbnail Frame | Claims video thumbnail extracts first frame at `0:00`. | Uses [`VIDEO_THUMB_SEEK_FRACTION = 0.05`](file:///d:/Projects/my-ftp/scripts/myftp/images.py#L42) to extract frame at 5% of duration, skipping black frames/title cards. | **Medium** |
| [`docs/features/THUMBNAILS.md`](file:///d:/Projects/my-ftp/docs/features/THUMBNAILS.md#L75) | Thumbnail Caching & TTL | Claims cache key is 3-tuple (`path|mtime|size`), has no TTL, and browser cache uses `max-age=31536000` (1 year). | Cache key is 5-tuple (`path|mtime|size|width|orientation`). LRU cache cap of 4 GB is enforced. Server returns `Cache-Control: no-cache` for thumbnails. | **Medium** |
| [`docs/features/DETAILS_PANEL.md`](file:///d:/Projects/my-ftp/docs/features/DETAILS_PANEL.md#L34) | Details Panel Previews | Claims pane requests `?raw=1&scale=0.05` for images; video preview has no poster. | Details panel requests `?raw=1&thumb=1` (320px bounding box) and sets `poster="...&raw=1&frame=1"` on video elements. | **Medium** |
| [`docs/features/SHARED_UPLOADS.md`](file:///d:/Projects/my-ftp/docs/features/SHARED_UPLOADS.md#L64) | Upload Protocol | Claims uploads use `multipart/form-data` and route to `/__uploads__/`. | [`share.js`](file:///d:/Projects/my-ftp/static/share.js#L83) sends raw binary file bodies via `XHR.send(item.file)` with query `?share=<relative_path>`. Handler streams raw body against `Content-Length`. | **Medium** |
| [`docs/DATABASE.md`](file:///d:/Projects/my-ftp/docs/DATABASE.md#L83) | Storage & Caching Overview | Omits `%TEMP%\myftp-converted\` entirely. Claims `%TEMP%\myftp-images\` has no TTL/cleanup. | Missing video transcode cache (8 GB LRU limit) and misstates image cache lifecycle (4 GB LRU limit). | **Medium** |
| [`docs/features/SERVER.md`](file:///d:/Projects/my-ftp/docs/features/SERVER.md#L70) | Request Handler Classes | Lists separate classes: `HomeHandler`, `FolderHandler`, `FileHandler`, `UploadHandler`, `StaticHandler`. | No such classes exist. Implementation is a unified `Handler` class combining four mixins (`InfoMixin`, `MusicMixin`, `ListingMixin`, `FileViewMixin`). | **Low** |

---

## 6. Actionable Recommendations & Roadmap

### Priority 1: Documentation Reconciliation (Completed)
1. **[TRANSCODING.md](file:///d:/Projects/my-ftp/docs/features/TRANSCODING.md) & [ARCHITECTURE.md](file:///d:/Projects/my-ftp/docs/ARCHITECTURE.md)**:
   - Replaced fragmented pipe streaming description with the real file-based faststart caching pipeline (`CONVERT_DIR`, `?status=1` polling, byte-range serving, and 8 GB LRU eviction).
2. **[SPA.md](file:///d:/Projects/my-ftp/docs/features/SPA.md), [LOGGING.md](file:///d:/Projects/my-ftp/docs/features/LOGGING.md), & [AGENTS.md](file:///d:/Projects/my-ftp/.agents/AGENTS.md)**:
   - Corrected SPA client hydration: server serves complete HTML for all routes, and the client router uses `DOMParser` to extract view fragments and swap styles. Removed outdated `X-SPA-Fetch: 1` references.
3. **[THUMBNAILS.md](file:///d:/Projects/my-ftp/docs/features/THUMBNAILS.md) & [DATABASE.md](file:///d:/Projects/my-ftp/docs/DATABASE.md)**:
   - Documented the 5% video seek frame logic (`VIDEO_THUMB_SEEK_FRACTION`), the 5-tuple cache keys, 320px fitted image downscaling, and the 4 GB (image) / 8 GB (video) LRU eviction mechanisms.
4. **[DETAILS_PANEL.md](file:///d:/Projects/my-ftp/docs/features/DETAILS_PANEL.md), [VIDEO_PLAYER.md](file:///d:/Projects/my-ftp/docs/features/VIDEO_PLAYER.md), [SHARED_UPLOADS.md](file:///d:/Projects/my-ftp/docs/features/SHARED_UPLOADS.md), & [SERVER.md](file:///d:/Projects/my-ftp/docs/features/SERVER.md)**:
   - Updated details panel preview to `?raw=1&thumb=1` and video poster, aligned video player transcoding section, corrected upload documentation to raw streaming binary, and documented the unified `Handler` mixin architecture.

### Priority 2: Security & Resource Hardening
1. **Thread Pool Bounding (Completed)**:
   - Augmented `Server(ThreadingHTTPServer)` with a connection semaphore (`max_workers`, default 64) and `--threads` CLI argument.
   - Bounded concurrent worker thread creation to prevent OS thread exhaustion and connection flooding, while preserving daemon threads for clean shutdown.
   - Verified with unit tests in `test/test_server.py`.
2. **Upload Quotas & Disk Headroom (Completed)**:
   - Implemented upload size quota check (`state.MAX_UPLOAD_SIZE`, configured via `--max-upload <bytes>`) returning HTTP `413 Payload Too Large`.
   - Implemented filesystem headroom safety checks (`shutil.disk_usage(state.UPLOAD_ROOT).free < length + state.MIN_DISK_HEADROOM`) returning HTTP `507 Insufficient Storage` before accepting incoming payload streams.
   - Cleaned up partial files if OS-level write errors occur during transfer.
   - Verified with unit tests in `test/test_http.py` and `test/test_server.py`.
3. **Standard Security Headers (Completed)**:
   - Injected baseline security headers on all responses via [`Handler.end_headers()`](file:///d:/Projects/my-ftp/scripts/myftp/handler.py#L177):
     - `X-Content-Type-Options: nosniff`
     - `X-Frame-Options: SAMEORIGIN`
     - `Referrer-Policy: strict-origin-when-cross-origin`
   - Verified across regular, streaming, and error responses with unit tests in `test/test_http.py`.

### Priority 3: Architecture & Performance Enhancements
1. **HTTP Conditional Caching for Media (Completed)**:
   - Implemented conditional HTTP caching with `ETag` (derived from the 5-tuple cache key `abspath|mtime_ns|size|fit_width|orientation`) and `If-None-Match` in `send_file`, `_send_fitted_jpeg`, `send_scaled_image`, and `send_video_frame`.
   - Returns HTTP `304 Not Modified` with empty body on cache hits, avoiding unnecessary disk I/O, semaphore acquisition, and Pillow/FFmpeg resizing on repeat requests.
   - Automatically issues fresh ETags and HTTP 200 when source files are touched or modified.
   - Verified with unit tests in `test/test_http.py`.
2. **Template Modernization (Completed)**:
   - Replaced repetitive chained `.replace("%%TAG%%", ...)` across all HTML views with a single-pass compiled regex tokenizer `render_template(template, context=None, **kwargs)` in [`pages.py`](file:///d:/Projects/my-ftp/scripts/myftp/pages.py).
   - Eliminates intermediate string reallocations, normalizes tag keys, cleanly renders `None` as empty strings, preserves unpassed placeholder tags for layered templates, and is verified with unit tests in `test/test_serve.py`.
3. **Hardware-Accelerated Transcoding (Completed)**:
   - Probed and auto-detected available GPU hardware encoders (`h264_nvenc`, `h264_qsv`, `h264_amf`) with single-frame capability validation during server startup, falling back to CPU `libx264`.
   - Added `--video-encoder {auto,h264_nvenc,h264_qsv,h264_amf,libx264}` CLI flag to allow manual encoder overrides.
   - Built in automatic runtime fallback to CPU `libx264` if hardware GPU encoding encounters runtime driver or memory errors during background transcoding.
   - Verified with unit tests in `test/test_transcode.py`.
