# Agent Context Index

Documentation map for `my-ftp` - a multi-folder HTTP file server with a rich web UI and a Windows tray app.

Use these links to load the right doc before changing code. Search this file first, then read the linked doc.

## Getting Started

| Doc                                | Read it when                                                                                       |
| ------------------------------------| ----------------------------------------------------------------------------------------------------|
| [USAGE.md](USAGE.md)               | Answering "how does the app work" - the full manual: CLI, web UI, every view                       |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Understanding how the pieces fit together - mermaid diagrams of routing, SPA, transcoding, modules |
| [DATABASE.md](DATABASE.md)         | Touching persistence - JSON config, thumbnail cache, `localStorage`, logs (no SQL)                 |
| [TODO.md](TODO.md)                 | Checking open work, known bugs, planned features                                                   |

## Feature Docs (`docs/features/`)

### Core

| Doc | Covers |
|-----|--------|
| [features/SERVER.md](features/SERVER.md) | `serve.py`, the `myftp/` package modules, request routing, security |
| [features/SPA.md](features/SPA.md) | Single Page App router, `#spa-view` / `#spa-persist`, history, URL state |
| [features/FILE_LISTING.md](features/FILE_LISTING.md) | Listing, date groups, sorting, search, breadcrumbs, folder inference |
| [features/CONFIG.md](features/CONFIG.md) | `tray-config.json`, `view-config.json`, CLI options, batch scripts |
| [features/LOGGING.md](features/LOGGING.md) | Log files, rotation, debug flags, troubleshooting |

### Viewers & Players

| Doc | Covers |
|-----|--------|
| [features/IMAGE_VIEWER.md](features/IMAGE_VIEWER.md) | Zoom, pan, raw/HEIC decode, next/prev, cached previews |
| [features/VIDEO_PLAYER.md](features/VIDEO_PLAYER.md) | Player controls, keyboard, prev/next, double-tap seek |
| [features/MUSIC_PLAYER.md](features/MUSIC_PLAYER.md) | Playlist, shuffle seed, visualizer, mediaSession, minimize/restore |
| [features/PDF_VIEWER.md](features/PDF_VIEWER.md) | Bundled PDF.js, lazy pages, `#page=N`, keyboard |
| [features/TEXT_EDITOR.md](features/TEXT_EDITOR.md) | Content-based text detection, 5 MB limit, search, font size |
| [features/SLIDESHOW.md](features/SLIDESHOW.md) | Auto-advance, sort/search respect, pause/resume |

### Media Processing

| Doc | Covers |
|-----|--------|
| [features/TRANSCODING.md](features/TRANSCODING.md) | ffmpeg to MP4, streamed chunks, seek restarts, fallback |
| [features/SUBTITLES.md](features/SUBTITLES.md) | Discovery order, SRT/VTT parsing, cue overlay |
| [features/EXIF_METADATA.md](features/EXIF_METADATA.md) | EXIF/TIFF IFDs, ffprobe fields, `?meta=1` |
| [features/THUMBNAILS.md](features/THUMBNAILS.md) | `%TEMP%` cache, lazy loading, 8-at-a-time, cancel on navigate |

### Interaction

| Doc | Covers |
|-----|--------|
| [features/DETAILS_PANEL.md](features/DETAILS_PANEL.md) | Metadata rows, previews, Save as JPG, folder zip |
| [features/MULTI_SELECT.md](features/MULTI_SELECT.md) | Ctrl/Shift-click, tap-hold, range sweep, batch zip |
| [features/SHARED_UPLOADS.md](features/SHARED_UPLOADS.md) | Upload dialog, `/__uploads__/`, path sanitisation |
| [features/TOUCH_SUPPORT.md](features/TOUCH_SUPPORT.md) | Gestures per view, breakpoints, iOS/Android quirks |

## Quick References

### Where things live

| Path | Contents |
|------|----------|
| `scripts/serve.py` | Entry point (re-exports the `myftp` package) |
| `scripts/myftp/` | Server package: `state`, `kinds`, `listing`, `media`, `exif`, `images`, `subtitles`, `transcode`, `pages`, `views`, `handler`, `net`, `server` |
| `tray.pyw`, `tray.bat` | Windows tray app (PySide6/PyQt) |
| `static/*.js` | `spa`, `header`, `listing`, `image-viewer`, `video-player`, `music-player`, `pdf-viewer`, `text-editor`, `share`, `select`, `details-panel`, `folder-inference`, `confirm-download`, `dialogs` |
| `templates/` | `folder`, `file`, `image`, `video`, `pdf`, `text`, `music`, `logs`, `about`, `share-modal`, `dialogs-modal`, `_thumbs`, `_music`, `_share`, `_dialog` |
| `assets/` | `tray-config.json`, `view-config.json`, `my-ftp.ico`, `screenshots/` |
| `test/` | `test_http`, `test_serve`, `test_tray`, `test_source_hygiene`, `client/` |
| `lib/exif-tools/` | Bundled `exiftool.exe` |
| `scripts/logs/` | `serve-debug.log`, `tray-debug.log` (git-ignored) |

### Commands

```bash
python scripts/serve.py --share Photos="D:\Pictures" --port 8999
python scripts/serve.py --shares shares.json
run.bat                       # serve D:\Downloads, console
stop.bat [PORT]               # stop all servers + tray
run_all_tests.bat             # full test suite
pythonw tray.pyw              # tray app, no console
```

### URL query surface

| Param                        | Effect                                    |
| ------------------------------| -------------------------------------------|
| `?sort=&order=`              | Listing sort                              |
| `?q=`                        | Search filter (rides along on navigation) |
| `?raw=1`                     | Raw file bytes                            |
| `?zip=1`                     | Folder/selection as zip                   |
| `?zipprogress=<token>`       | JSON: how far a streaming zip has got     |
| `?meta=1`                    | JSON metadata                             |
| `?infer=1`                   | Image/music folder detection              |
| `?durations=1`               | Audio track durations                     |
| `?frame=1`                   | Video first frame (JPEG)                  |
| `?play=1&shuffle=1&seed=&i=` | Reproduce a playlist at a position        |
| `?about`, `?logs`            | Full-page popups                          |

## Conventions to Respect

- When generating a commit message, generate short one-liner commit messages, prefixed by feat/fix/docs/test/refactor/chore/infra/perf etc. seperate multiple change by '+' symbol
- Serve complete HTML pages from `serve.py`; the SPA shell swaps `#spa-view` on client navigation while preserving `#spa-persist`.
- The music player lives in `#spa-persist` - never unmount the `<audio>` element.
- Search filters apply to files, not to folders; folder hops start fresh.
- Keep `sort`/`order` in the URL so Back/Forward restores the listing.
- Windows clutter (`desktop.ini`, `Thumbs.db`, `$RECYCLE.BIN`) stays listed out but reachable by direct URL.
- Config files are git-ignored and JSON; validate on write in the tray only.
- Tests patch the module that owns the state they set (see TODO.md "server layout").