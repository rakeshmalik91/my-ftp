# Share / Uploads

File and folder upload functionality with progress tracking and dedicated uploads folder.

## Overview

The **Share** button opens a dialog for uploading files or folders to a central **Uploads** folder.

## Uploads Folder

- **Single destination** for entire app
- Configured in Tray Preferences (defaults to `<first served folder>\UPLOADS`)
- Served silently under `/__uploads__/`
- Browsable in app (shows as "Uploads" tile on Home page)
- **Never** listed in served folders (tray or About dialog)

## Upload Dialog

| Feature | Description |
|---------|-------------|
| **Choose files** | Standard file picker, multiple selection |
| **Choose folder** | Folder picker (preserves internal structure) |
| **Per-file progress** | Progress bar per file |
| **Result link** | Clickable link to uploaded file when complete |

## Upload Process

1. User selects files/folder
2. Each file streamed directly to disk
3. Paths sanitized:
   - No `..` traversal
   - No absolute paths
   - No drive letters
   - Result confined to Uploads folder
4. Progress updated via streaming response
5. On completion: link to file in `/__uploads__/`

## Security

- **Path sanitization** prevents directory escape
- **No overwrite protection** - existing files overwritten
- **No size limit** (limited by disk space)
- **No file type restriction**

## Folder Upload

- Recursive walk of selected folder
- Internal structure preserved
- Each file uploaded individually with progress
- Empty folders created

## Implementation

| File | Role |
|------|------|
| `static/share.js` | Upload dialog, progress, file handling |
| `scripts/myftp/handler.py` | Upload endpoint (`/__uploads__/`) |
| `scripts/myftp/state.py` | Uploads folder resolution |

## Server Endpoints

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `<folder_url>?share=<rel_path>` | POST | Stream raw binary file bytes directly to destination |
| `/__uploads__/path/to/file` | GET | Serve uploaded file |
| `/__uploads__/` | GET | Listing (browsable) |

## Configuration

**Tray Preferences:**
- Uploads folder path (blank = `<first share>\UPLOADS`)

**Command line:**
```bash
python scripts/serve.py --uploads "D:\Uploads"
```

## UI Integration

- **Share button** in header (always visible)
- **Uploads tile** on Home page (own group)
- Browsable like any folder (thumbnails, download, etc.)

## Error Handling

| Error | Handling |
|-------|----------|
| Path escape attempt | Rejected, error logged |
| Disk full | Partial upload cleaned up, error shown |
| Permission denied | Error shown, upload stopped |
| Network interrupt | Partial file remains, can retry |

## Progress Streaming

- Direct binary streaming (raw body written chunk-by-chunk to disk without multipart parsing overhead)
- Server writes chunks directly to disk (`min(256 * 1024, remaining)`)
- Client tracks progress events via `XMLHttpRequest.upload.onprogress`
- No buffering in memory; partial files removed on disconnect or failure

## Cleanup

- No automatic cleanup
- Manual deletion via file browser (Delete not implemented in UI)
- Or delete directly on server filesystem

## Limitations

- No resume/pause (would require chunked upload protocol)
- No duplicate detection
- No queue management (parallel uploads)
- No virus scanning