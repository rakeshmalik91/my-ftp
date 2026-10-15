# Slideshow

Automatic image slideshow for image folders with configurable interval and keyboard/touch control.

## Overview

Available in **image folders only** (contact sheet view). Started via **Play Slideshow** button in header (left of search).

## Activation

- **Button:** "Play Slideshow" in header (image folders only)
- **Keyboard:** `S` key (when not in input)
- **URL:** `?slideshow=1` (auto-starts on load)

## Behavior

- Cycles through **all images** in folder
- **Opens on the image the listing puts first** (`ordered_images`), then keeps
  to that order - so a folder of copied raw files starts on the newest shot
  rather than on whichever name sorts first
- **Respects sort order** (Name / Size / Date)
- **Respects search filter** (only matched images)
- **Folders never mixed in**
- Interval: **3 seconds** per image
- Address bar and page title update with current image

## Controls

| Action | Desktop | Touch |
|--------|---------|-------|
| Pause/Resume | `Space`, click overlay | Tap overlay |
| Next | `→`, click right side | Swipe left |
| Previous | `←`, click left side | Swipe right |
| Exit | `Esc`, header back | Back gesture, header back |

## Overlay UI

Semi-transparent overlay with:
- Large play/pause button (center)
- Counter: `3 / 57`
- Previous/Next buttons (sides)
- Auto-hides after 3s of inactivity

## Search Filter Persistence

**A search stays in force.** Slideshow follows the filtered listing:
- Only matched images shown
- Counter reflects matches
- Exiting slideshow returns to filtered listing

## Implementation

| File | Role |
|------|------|
| `static/image-viewer.js` | Slideshow logic (reuses image viewer) |
| `static/listing.js` | Slideshow button, detection |
| `scripts/myftp/views.py` | `ordered_images`, slideshow template |
| `scripts/myftp/handler.py` | `?slideshow=1` redirect to the first image |

## Image Loading

- Uses same image loading as viewer
- Preloads next image during current display
- Raw/HEIC/TIFF decoded on-demand
- Cache in `%TEMP%\myftp-images` reused

## Exit Behavior

- Returns to folder listing (with sort & search preserved)
- Current image highlighted in listing
- Music player continues playing underneath

## Keyboard Shortcuts (Slideshow Active)

| Key | Action |
|-----|--------|
| `Space` | Pause/Resume |
| `←` / `→` | Previous / Next |
| `Esc` | Exit slideshow |
| `S` | Toggle slideshow |

## Touch Gestures (Slideshow Active)

| Gesture | Action |
|---------|--------|
| Tap overlay | Pause/Resume |
| Swipe left | Next |
| Swipe right | Previous |
| Back gesture | Exit |

## Configuration

No user configuration. Fixed 3-second interval.

## Performance

- Only current + next image in memory
- Previous image released
- Navigation away kills slideshow immediately
- No memory leak on long runs