# Audio / Music Player

Persistent audio player with playlist, shuffle, visualizer, background playback, and minimize/restore.

## Overview

The music player is a **persistent component** in the SPA architecture (`#spa-persist`). The same `<audio>` element continues playing across all navigation.

## Music Folder Detection

A folder is treated as a music folder when:
- >95% of **bytes** below folder are audio, OR
- >95% of **files** are audio

Recursive walk, cached in browser `localStorage` for 1 hour (`?infer=1`).

## Playlist Buttons (in folder header)

| Button | Action |
|--------|--------|
| **Play All** | Opens playlist in folder order |
| **Shuffle and Play** | Opens playlist in shuffled order |

Both open as **popup** over folder listing (desktop) or **full-screen sheet** (mobile).

## Player UI

### Popup (Desktop)
- Draggable by title bar
- Backdrop dims listing (click backdrop or `Esc` to close/pause)
- Album art (follows track for compilations)
- Current track: name, path, position (`7 / 129`)
- Controls: Prev/Play/Pause/Next, Loop (off→all→one), Shuffle toggle
- Queue: scrollable, playing track highlighted, click to jump
- **Minimize button** folds queue only

### Minimized Bar (Desktop)
- Docks to bottom-left
- Shows: track name, play/pause, next, close
- Draggable
- Click to restore

### Sheet (Mobile)
- Nearly full-screen
- No backdrop, no close button (not modal)
- Swipe down or `Esc` to close

### Solo Track (File Page)
- Same popup, no backdrop, no close button
- Becomes playlist if navigated to folder

## Playback Persistence

| Scenario | Behavior |
|----------|----------|
| Navigate to other folder | Player **minimizes automatically**, keeps playing |
| Refresh page | Player restores **minimized**, resumes from `localStorage` |
| Share link with `?play=1&shuffle=1&seed=N&i=M` | Reproduces exact queue at exact track |
| Background tab / screen lock | `navigator.mediaSession` keeps audio alive (Android/iOS) |
| iOS visualizer | Silent twin element + watchdog resumes AudioContext |

## Shuffle & Seed

- Shuffles use **mulberry32** PRNG with seed
- Seed, position (`i=`), play/shuffle state written to URL via `replaceState`
- URL: `?play=1&shuffle=1&seed=123456&i=5`
- Refresh or share URL → same queue, same position

## Playlist Limits

- **1000 tracks max** (`MUSIC_TRACK_LIMIT`)
- Durations probed off-page via `?durations=1` (instant open)
- Queue built once per folder version, cached

## Visualizer (Desktop only)

- Spectrum bars using Web Audio Analyser
- Appears on first play (AudioContext gated by user gesture)
- Freezes on pause
- Hidden below 860px breakpoint (no AudioContext on mobile)

### iOS Visualizer Quirks
- iOS spends tap's audio permission on play, refuses AudioContext resume from same gesture
- Visualizer starts on **second tap** (after playback)
- Meter shows "Tap to start visualizer" until bars appear
- Blank meter = "Tap to start visualizer" (not silent)

## Background Playback

- `<audio>` element **never routed through Web Audio** (no context to suspend)
- `navigator.mediaSession` advertised:
  - Metadata (title, artist, album, artwork)
  - Play/pause state
  - Next/previous handlers
- Drives lock-screen controls on Android/iOS
- Prevents OS from suspending audio when tab backgrounded

## State Persistence (`localStorage`)

| Key | Content |
|-----|---------|
| `music-playlist` | Track list, shuffle seed, current index |
| `music-state` | Playing/paused, volume, loop mode, minimized |
| `music-folder` | Folder URL for context |

Restored on load → player opens minimized at last position.

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| `Space` | Play/Pause |
| `←` / `→` | Previous / Next track |
| `Shift+←` / `Shift+→` | Seek -10s / +10s |

## Cover Art

**Discovery order:**
1. `Folder.jpg`, `Cover.jpg`, `Front.png`, `AlbumArtSmall.jpg` (preferred names)
2. First image in folder
3. Skips formats browser can't paint (camera raw)

Shown in player (follows track) and details pane.

## Minimize/Restore Behavior

| Action | Result |
|--------|--------|
| Minimize button | Folds queue, shows compact bar |
| Click outside (non-minimized) | Minimizes (doesn't close) |
| Navigate to folder | Restores minimized |
| Click minimized bar | Restores full popup |
| `Esc` on popup | Closes (pauses) |
| `Esc` on minimized | Restores |

## Click Handling

| Scenario | Behavior |
|----------|----------|
| Play All / Shuffle in folder with open playlist | **Replaces** playlist, opens maximized |
| Single track from file page | Opens solo player (no backdrop) |
| Navigate from solo player | Becomes ordinary playlist, minimized |

## Implementation

| File | Role |
|------|------|
| `static/music-player.js` | Player logic, queue, visualizer, mediaSession |
| `scripts/myftp/media.py` | Audio metadata (ffprobe) |
| `scripts/myftp/folder-inference.js` | Music folder detection |
| `scripts/myftp/views.py` | Player HTML templates |
| `scripts/myftp/listing.py` | Duration probing (`?durations=1`) |

## Server Endpoints

| Endpoint | Purpose |
|----------|---------|
| `/share/path/track.mp3` | Audio stream (range requests supported) |
| `?raw=1` | Raw file bytes |
| `?meta=1` | JSON metadata (runtime, codec, bitrate, channels, sample rate) |
| `?durations=1` | All track durations in folder (for instant queue build) |
| `?infer=1` | Music folder detection |

## Audio Formats

| Format | Support |
|--------|---------|
| MP3, AAC, FLAC, OGG, Opus, WAV, M4A | Native (browser-dependent) |
| Others | May work if browser supports |

## Events & Hooks

```javascript
// Listen for player events
document.addEventListener('music-player:play', (e) => { ... });
document.addEventListener('music-player:pause', (e) => { ... });
document.addEventListener('music-player:track-change', (e) => { ... });
document.addEventListener('music-player:minimize', (e) => { ... });
document.addEventListener('music-player:restore', (e) => { ... });
```

## Debugging

```javascript
// Enable debug logging
localStorage.setItem('music-debug', '1');

// Inspect player state
console.log(window.musicPlayer.state);
```