# Touch Support

Touch gestures and interactions for mobile/tablet devices.

## Overview

Full touch support across all views: listings, image viewer, video player, music player, PDF viewer, text editor.

## Touch Targets

- Minimum 44×44px (Apple/Google guidelines)
- Buttons spaced for thumb use
- No hover-only actions

## Listing View

| Gesture | Action |
|---------|--------|
| Tap | Select (with Details pane) / Open (without) |
| Double tap | Open |
| Tap hold (~400ms) | Enter multi-select mode |
| Swipe/drag | Scroll |
| Pull to refresh | Not implemented |

### Multi-Select (Touch)

**Enter:** Tap hold on item (~400ms)
- Item flashes
- Phone vibrates once (if supported)
- Browser long-press menu suppressed

**In Selection Mode:**
| Gesture | Action |
|---------|--------|
| Tap item | Toggle in/out |
| Drag (from item) | Range select (sweep from press start to finger) |
| Drag from blank space | Scroll (preserved) |
| **Done** button | Exit selection mode |
| Tap blank space | Exit selection mode |

**Range Sweep:** Selects all items from press-start tile to current finger tile (inclusive), like Shift-click.

## Image Viewer

| Gesture | Action |
|---------|--------|
| Swipe left | Next image |
| Swipe right | Previous image |
| Pinch (2 fingers) | Zoom in/out |
| Double tap | Zoom to 250% / reset to fit |
| Drag (1 finger, zoomed) | Pan |
| Tap (zoomed out) | No action (prevents accidental nav) |
| Back gesture / header back | Close viewer |

### Zoom Details

- **Mouse wheel** / trackpad pinch → zoom at pointer
- **Two-finger pinch** → zoom at midpoint
- **Double tap** → 250% at tap point / fit
- **Zoom bar** (corner): -, +, Fit buttons
- **Keyboard:** `+` / `-` / `0`
- **Reset:** On navigation to next/previous image

### Navigation Blocking

- Double tap on **left/right navigation zones** blocked for zoom
- Only center double tap zooms
- Prevents accidental zoom when navigating

## Video Player

| Gesture | Action |
|---------|--------|
| Tap video | Play/Pause |
| Double tap left third | Seek -10s (« 10s ripple) |
| Double tap right third | Seek +10s (10s » ripple) |
| Double tap center | Toggle fullscreen |
| Swipe (fullscreen) | System gesture (may exit fullscreen) |

### Controls

- Auto-hide during playback
- Reappear on tap
- Large touch targets
- Volume slider, speed menu, CC toggle, PiP, fullscreen

## Music Player

### Popup (Tablet) / Sheet (Phone)

| Gesture | Action |
|---------|--------|
| Drag title bar | Move popup (tablet) |
| Swipe down | Close sheet (phone) |
| Tap track | Jump to track |
| Tap play/pause | Play/Pause |
| Tap prev/next | Previous/Next |
| Tap minimize | Fold queue (tablet) |
| Tap minimized bar | Restore (tablet) |

### Mobile Sheet

- Nearly full-screen
- No backdrop
- No close button (swipe down or back gesture)
- Solo track: same sheet, no queue

## PDF Viewer

| Gesture | Action |
|---------|--------|
| Pinch | Zoom |
| Drag (1 finger) | Scroll |
| Double tap | Toggle fit-width |
| Swipe (page boundary) | Next/Previous page |

### Toolbar

- All buttons touch-friendly
- Page box tappable for keyboard input

## Text Editor

| Gesture | Action |
|---------|--------|
| Drag | Scroll |
| Tap | Place cursor (read-only) |
| Long press | Select word (browser default) |
| Pinch | Not supported (font size via buttons) |

## Slideshow

| Gesture | Action |
|---------|--------|
| Tap overlay | Pause/Resume |
| Swipe left | Next |
| Swipe right | Previous |
| Back gesture | Exit |

## Details Panel

### Desktop
- Side pane (30% width)

### Mobile
- Bottom sheet (50% height)
- Drag handle to expand/collapse
- Swipe down to close
- Auto-closes on very small screens

## Header

### Hamburger Menu (Mobile)
- Tap to open
- Items: Order by, Download, Upload, Share, Show/Hide Details, Logs, About
- Tap outside to close

### Search
- Tap to focus
- Virtual keyboard handled
- Clear button (×) on input

### Breadcrumbs
- Horizontal scroll on overflow
- Tap any segment to navigate

## Keyboard Avoidance

- Viewport: `100dvh` (dynamic viewport height)
- iOS toolbar won't shift layout
- Inputs scroll into view
- No fixed positioning conflicts

## Screen While Downloading

A zip of a whole folder takes minutes, and a phone set down to wait dims and
locks long before that, hiding the progress it was watching.

- The app asks the screen to stay awake for as long as it is watching a
  download, and releases it the moment that is over
- The Screen Wake Lock API (`navigator.wakeLock`) is used wherever a browser
  has it - it needs a secure context, so https or localhost only
- Every plain-http LAN address this server is reached on is **not** a secure
  context, so on a phone the API is not there at all: a silent one-pixel
  looping video (`static/keep-awake.mp4`, `static/wake-keep.js`) is played
  instead, because a screen with a video on it does not dim
- The clip is 1x1px, almost transparent, behind the page, muted and looping:
  it shows nothing and is dropped when the download ends
- A lock the browser drops on its own (battery saver, another app taking the
  screen) is asked for again when the page comes back

## Vibration API

Used for feedback:
- Multi-select tap hold: 1 vibration
- Requires `navigator.vibrate` support
- Graceful degradation if unavailable

## Pointer Events

- Uses `pointerdown`/`pointermove`/`pointerup`
- Works for touch, mouse, pen
- `touch-action: manipulation` on buttons (disables double-tap zoom)

## iOS Specifics

### Visualizer
- AudioContext requires user gesture
- Play = first tap
- Visualizer = second tap
- Meter shows "Tap to start visualizer" until active

### Fullscreen
- `webkitRequestFullscreen` for video
- PiP: `webkitSetPresentationMode`

### Audio Session
- `navigator.mediaSession` for lock screen controls
- Metadata, play/pause, next/prev handlers

## Android Specifics

- MediaSession fully supported
- Background audio continues
- Picture-in-Picture API supported

## Responsive Breakpoints

| Breakpoint | Layout Change |
|------------|---------------|
| < 480px | Phone: compact headers, bottom sheets |
| 480-860px | Tablet: side panes, popups |
| > 860px | Desktop: full layout, visualizer |

## Testing Checklist

- [ ] iPhone Safari (iOS 15+)
- [ ] iPad Safari (iOS 15+)
- [ ] Android Chrome
- [ ] Android Firefox
- [ ] Windows touchscreen
- [ ] iPad with keyboard/trackpad
- [ ] Orientation change (portrait/landscape)
- [ ] Split view (iPad)
- [ ] Virtual keyboard open/close
- [ ] Long press selection
- [ ] Swipe navigation
- [ ] Pinch zoom
- [ ] Background audio (tab switch, screen lock)

## Debugging Touch

```javascript
// Log all touch events
document.addEventListener('touchstart', e => console.log('touchstart', e));
document.addEventListener('touchmove', e => console.log('touchmove', e));
document.addEventListener('touchend', e => console.log('touchend', e));

// Check pointer type
element.addEventListener('pointerdown', e => {
  console.log('pointerType:', e.pointerType); // 'touch' | 'mouse' | 'pen'
});
```

## Known Issues

| Issue | Status |
|-------|--------|
| iOS visualizer needs 2 taps | By design (iOS policy) |
| Android back gesture may close fullscreen | Browser behavior |
| Long press on link may show context menu | Suppressed in selection mode only |
| Pinch zoom on PDF may conflict with page swipe | Use double-tap for fit-width |