# Multi-Select & Batch Download

Select multiple files/folders and download as a single ZIP archive.

## Overview

Folder listings support multi-select for batch operations. Works with mouse/keyboard and touch.

## Selection Methods

### Desktop (Mouse + Keyboard)

| Action | Result |
|--------|--------|
| Click | Select single (clears previous) |
| `Ctrl`/`⌘` + Click | Toggle item in/out of selection |
| `Shift` + Click | Select range from last click to this click |
| Click blank space | Clear selection |

### Touch

| Gesture | Result |
|---------|--------|
| Tap | Select single (clears previous) |
| **Tap hold** (~400ms) | Enter selection mode, select that item |
| Tap (in selection mode) | Toggle item in/out |
| Drag (in selection mode) | Select range from start to current |
| Drag from blank space | Scroll (not select) |
| **Done** button | Exit selection mode |
| Tap blank space | Exit selection mode |
| `Esc` | Exit selection mode |

**Selection mode visual:** Items flash on hold, phone vibrates once. Browser long-press menu suppressed.

## Selection Bar

Appears at bottom when items selected:

| Element | Description |
|---------|-------------|
| Count | "N items selected" |
| **Download** | Download selected as `.zip` |
| **Clear** | Clear selection |
| **Done** (touch) | Exit selection mode |

## Batch Download

- Creates ZIP of **only selected items**
- Streams directly (not buffered in memory)
- Same archive format as header Download and Details panel
- Size confirmation dialog before starting
- Skips hidden files within selected folders
- Progress card counts the files the server adds while it streams (the archive
  has no size until it is done), polling `?zipprogress=<token>` against the
  `?zipjob=` token the download URL carries; the card is dragged out of the way
  by its title bar and closes itself once every file is in

## Per-Folder Scope

- Selection is **per folder**
- Navigating away **clears selection** (with listing)
- Each folder maintains independent selection state

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| `Ctrl`/`⌘` + `Click` | Toggle selection |
| `Shift` + `Click` | Range select |
| `Esc` | Clear selection / exit selection mode |
| `Ctrl`/`⌘` + `A` | Select all visible (not implemented) |

## Touch Details

### Tap Hold (~400ms)
- Enters selection mode
- Item flashes, phone vibrates
- Browser long-press menu stood down
- Original tap's `preventDefault` prevents click synthesis

### In Selection Mode
- Plain tap → toggle item
- Drag → range select (sweep from press start to finger position)
- Drag from blank space → scroll (preserved)
- Finger slide without hold → scrolls, no selection

### Exit Selection Mode
- **Done** button
- Tap blank space
- `Esc` key
- Navigate away

## Implementation

| File | Role |
|------|------|
| `static/select.js` | Selection logic, touch handling, range sweep |
| `static/listing.js` | Integration with listing, selection rendering |
| `scripts/myftp/handler.py` | `?zip=1` with file list parameter, `?zipprogress=` |

## Server Endpoint

```
GET /share/path/?zip=1&p=<virtual rel>&...&zipjob=<token>
Content-Type: application/zip   (chunked, streamed)
```

While that streams, `GET /share/path/?zipprogress=<token>` answers with
`{"bytes": <written to the socket>, "entries": <files added>}`, and 404 once the
archive is over - which is how the app's progress card knows the download
finished.

- Server streams ZIP with only listed files
- Paths relative to folder
- Folders included recursively
- The token is only a dictionary key, so it is dropped as soon as its archive
  ends and nothing is left behind to be reaped

## ZIP Format

- Same as header Download and Details panel
- Preserves directory structure
- No compression (store only) for speed
- Skips hidden files (dot files, Windows clutter)

## Size Confirmation

Before download starts:
- Calculates total size (HEAD requests)
- Shows confirmation dialog with total size
- User confirms or cancels

## Edge Cases

| Scenario | Behavior |
|----------|----------|
| Select folder + files | Folder recursed, files added |
| Select 1000+ items | Works (streamed) |
| Navigate during download | Download continues (background) |
| Cancel download | Stream aborted, partial file discarded |
| Empty selection | Download button disabled |

## Accessibility

- ARIA labels on selection checkboxes
- Selection count announced to screen readers
- Keyboard operable (Ctrl/Shift + click)
- Focus management in selection mode