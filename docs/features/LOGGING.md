# Logging & Debugging

Log files, debug output, and troubleshooting.

## Log Files

Both `serve.py` and `tray.pyw` log to `scripts/logs/`:

| File | Contents |
|------|----------|
| `serve-debug.log` | Every request (client IP, User-Agent), transcode results, ffmpeg errors |
| `tray-debug.log` | Tray-side failures (since `pythonw` shows no console) |

### Log Format

```
2026-10-12 09:39:07,012 INFO    192.168.29.186 "GET /Photos/IMG.jpg HTTP/1.1" 200 - ua=Mozilla/5.0 (iPad; CPU OS 26_6_2 ...)
```

Fields: timestamp, level, client IP, request line, status, bytes, user-agent.

### Rotation

- Rolls at **midnight**
- Keeps **3 days** (current + 2 previous)
- Naming: `serve-debug.log`, `serve-debug.log.2026-10-14`, etc.
- Git-ignored

### Log Levels

| Level | Used For |
|-------|----------|
| `INFO` | Normal requests, server start/stop |
| `WARNING` | Port in use, missing ffmpeg, decode fallback |
| `ERROR` | Transcode failures, path traversal attempts, exceptions |
| `DEBUG` | Verbose diagnostics (enabled via `--log` or config) |

## Accessing Logs

### Via Web UI
- **Logs button** in header → popup with log list
- Select file → auto-refresh (5s) follows tail
- **Raw** view (plain text)
- **Download** button

### Via Tray Menu
- **Open debug log** → opens `serve-debug.log` in default editor
- Tray failures only in `tray-debug.log`

### Direct File Access
```
scripts/logs/serve-debug.log
scripts/logs/tray-debug.log
```

## Debugging Server

### Enable Verbose Logging

```bash
# Custom log file
python scripts/serve.py --log debug.log

# Disable logging
python scripts/serve.py --log none
```

### Common Issues

| Symptom | Check |
|---------|-------|
| Port in use | `stop.bat` or change port |
| No thumbnails | Check `%TEMP%\myftp-images` permissions |
| Raw files not showing | Install Pillow + pillow-heif, or ffmpeg |
| Video not playing | Check ffmpeg in PATH, see transcode errors in log |
| Uploads failing | Check uploads folder permissions, disk space |
| Tray won't start | Check `tray-debug.log`, verify PySide6 installed |

### Debug Endpoints

| Endpoint | Purpose |
|----------|---------|
| `?meta=1` | File metadata (JSON) - verify ffprobe/exif |
| `?infer=1` | Folder type detection (JSON) |
| `?durations=1` | Audio durations (JSON) |
| `?frame=1` | Video first frame (JPEG) |

## Debugging Client (Browser)

### Console Logging

Enable debug flags in browser console:

```javascript
// SPA router debug
localStorage.setItem('spa-debug', '1');

// Music player debug
localStorage.setItem('music-debug', '1');

// Image viewer debug
localStorage.setItem('image-debug', '1');

// General app debug
localStorage.setItem('app-debug', '1');
```

### Inspect State

```javascript
// Current SPA route
console.log(router.currentRoute);

// Music player state
console.log(window.musicPlayer.state);

// Current folder listing
console.log(window.listingState);

// Image viewer state
console.log(window.imageViewerState);
```

### Network Tab

Filter for:
- `X-Requested-With: spa` - SPA navigation requests
- `?meta=1` - Metadata requests
- `?zip=1` - Zip downloads
- `?zipprogress=` - Zip progress polls
- `/__uploads__/` - Upload requests

## Debugging Tray App

### Console Mode (for debugging)

Run without `pythonw` to see console output:

```bash
python tray.pyw [args]
```

### Common Tray Issues

| Issue | Cause | Fix |
|-------|-------|-----|
| Icon not showing | PySide6 not installed | `pip install -r requirements.txt` |
| Server won't start | Port in use | `stop.bat` or change port |
| Preferences not saving | Config file permissions | Check `assets/` write access |
| Autostart not working | Shortcut creation failed | Run as admin once, or check Startup folder |

### Tray Log Location

`scripts/logs/tray-debug.log` (since `pythonw` hides console)

## Performance Profiling

### Server Timing

Add `Server-Timing` header (not implemented, but can be added to `handler.py`):

```python
self.send_header('Server-Timing', 'listing;dur=45, render;dur=12')
```

### Client Performance

```javascript
// Measure navigation time
const start = performance.now();
router.navigate(url).then(() => {
  console.log('Navigation took', performance.now() - start, 'ms');
});
```

## Testing

### Run Tests

```bash
python test/run_tests.py
```

### Test Coverage

| Test File | Coverage |
|-----------|----------|
| `test_http.py` | HTTP endpoints, routing |
| `test_serve.py` | Server logic, listing, transcoding |
| `test_tray.py` | Tray app, config |
| `test_source_hygiene.py` | Code style, imports |

### Manual Testing Checklist

- [ ] Cold load (direct URL)
- [ ] SPA navigation (Back/Forward)
- [ ] Music playback across navigation
- [ ] Image viewer zoom/pan
- [ ] Video transcoding (HEVC → MP4)
- [ ] Subtitle loading
- [ ] Folder download (ZIP)
- [ ] Multi-select download
- [ ] Upload (files + folder)
- [ ] Touch gestures (tap-hold, swipe)
- [ ] Unavailable folder handling

## Debugging Tips

1. **Check logs first** - most issues logged
2. **Use browser dev tools** - Network, Console, Application tabs
3. **Test with `python` not `pythonw`** - see tray output
4. **Verify ffmpeg** - `ffmpeg -version` in PATH
5. **Clear browser cache** - `localStorage`, service workers
6. **Check config files** - `<user-home>/.my-ftp/tray-config.json`, `view-config.json`