# File Listing & Navigation

Folder listing with date grouping, sorting, search, breadcrumbs, and folder inference.

## Overview

The listing is the primary view for browsing served folders. Supports multiple views: standard rows, contact sheet (image folders), and music folder playlist buttons.

## Date Grouping

Files grouped by the date they belong to, newest first:

| Group | Range |
|-------|-------|
| Today | Today |
| Yesterday | Yesterday |
| Last 7 Days | 2-7 days ago |
| Last 30 Days | 8-30 days ago |
| Last 90 Days | 31-90 days ago |
| Last 365 Days | 91-365 days ago |
| Last 730 Days | 366-730 days ago |
| Older | > 730 days |

**An image is grouped by the day it was taken**, not by the day it was last
modified: EXIF's `DateTimeOriginal` is the date the camera wrote into the file,
so a photo copied off a card or synced from a phone keeps it while its
modification time moves to the day of the copy. The date is read straight out
of the file's own header - a JPEG's APP1 segment, the IFDs of a TIFF or a camera
raw file (ARW, DNG, CR2, NEF...), a PNG's `eXIf` chunk - so nothing is decoded
and no subprocess runs, and it is cached per file version, so a folder costs one
header read per photo the first time and nothing after that. A camera raw file
whose block the built-in reader cannot reach falls back to ExifTool, the same
reader the details panel prefers, whose tag cache it shares. A file with no date
taken - a screenshot, a scan, an image pasted together, anything that is not an
image - keeps its modification time, and the details panel reports both.

Each group collapsible (click header). State **not remembered** between visits.

## Sorting

Header sort control (remembered in `localStorage` per browser):

| Field | Order |
|-------|-------|
| Name | A-Z / Z-A |
| Size | Smallest / Largest first |
| Date | Newest / Oldest first |

Default from `<user-home>/.my-ftp/view-config.json` (server-side), overridden by browser `localStorage`.

URL params: `?sort=size&order=desc`

Date sorts an image by the day it was taken and everything else by its
modification time, the same date its group is named after. The image viewer's
arrows and the image a slideshow opens on follow that same order
(`ListingMixin.ordered_images`), so a photo's place never depends on which of
them asks.

## Search

- Live filters as you type
- **Recursive in folders**: searching inside a folder matches files and subdirectories across all subdirectories below it
- **Grouped by path on search results**: search results group matching items by directory path (with the searched folder first, followed by subdirectories in alphabetical order), rather than by date
- **Lives in URL** (`?q=query`) - survives navigation
- Every way out of folder lands back on filtered listing:
  - Back button (←)
  - `Esc` from image viewer
  - `Backspace` anywhere
  - Browser Back button
- Opening a **file** from filtered listing carries filter to viewer
- Opening a **folder** starts fresh (filter doesn't follow)

## Layout

### Standard View (default)
- Multi-column grid
- Rows: icon + name + size (dimmed)
- Hover/focus tooltip: full name, size, modification date
- Folders first, then files (within each date group)
- Folders show empty size, keep trailing `/`
### Contact Sheet (Image Folders)
Triggered when folder is image-heavy:
- >70% of **bytes** are images, OR
- >60% of **files** are images

Grid of square thumbnails:
- Name overlaid at bottom
- Folders remain as rows
- Thumbnails load on scroll (8 at a time)
- Raw files: embedded preview
- Videos: first frame with play badge
- Verdict cached 1 hour in browser

## Hidden Files

Not listed (but reachable by direct URL):
- Dot files (`.env`, `.git/`, etc.)
- Windows clutter: `desktop.ini`, `Thumbs.db`, `$RECYCLE.BIN`, `System Volume Information`

## Header Actions

| Button | Action |
|--------|--------|
| **← Back** | Back to previous folder (with sort & search) |
| **Breadcrumbs** | Click any part to jump (`Home / Photos / 2026 / IMG.jpg`) |
| **Sort** | Name / Size / Date + reverse |
| **Search** | Live filter (in URL) |
| **Play Slideshow** | Image folders only |
| **Download** | Folder as `.zip` (not on Home), with a progress card |
| **About** | Version, served folder, address, Python, licence |
| **Logs** | Rolling log files popup |
| **Share** | Upload dialog |

## Breadcrumbs

Format: `Home / ShareName / Folder / Subfolder / file.ext`

- `Home` = folder list (one card per served folder)
- Share name from tray config
- File crumb prefixed by type icon
- Click any segment to navigate

## Folder Inference

Background detection for special folder types:

| Type | Detection | UI Change |
|------|-----------|-----------|
| Image folder | >70% bytes or >60% files are images | Contact sheet, Slideshow button |
| Music folder | >95% bytes or >95% files are audio | Play All / Shuffle buttons |

Requested via `?infer=1`, cached 1 hour in `localStorage`.

## Home Page

- One card per served folder
- Card: name, path, icon (desktop computer)
- Unavailable folders dimmed with "not available"
- "Uploads" tile in own group (if uploads folder configured)

## Unavailable Folders

Drive not connected:
- Kept in list (not removed)
- Shown dimmed with "not available"
- Opening shows message, not error
- Auto-recovers when drive mounts

## Download Folder as ZIP

- Streams zip (not fully buffered)
- Skips hidden files
- Same archive as header Download button and selection bar
- Header button not on Home page

## Keyboard Navigation

| Key | Action |
|-----|--------|
| `Enter` / `Double-click` | Open selected |
| `←` (Backspace) | Back to parent folder |
| `↑` / `↓` | Move selection (with Details pane open) |
| `Esc` | Close Details pane / clear search |
| `Ctrl+F` | Focus search |
| `/` | Focus search (when not in input) |

## Touch

| Gesture | Action |
|---------|--------|
| Tap | Select (with Details pane) / Open (without) |
| Double tap | Open |
| Tap hold (400ms) | Enter multi-select mode |
| Swipe | Scroll (in multi-select, drag selects range) |

## Implementation

| File | Role |
|------|------|
| `static/listing.js` | Listing rendering, interaction |
| `static/header.js` | Header, breadcrumbs, sort, search |
| `static/folder-inference.js` | Image/music folder detection |
| `scripts/myftp/listing.py` | Server-side listing, grouping, sorting |
| `scripts/myftp/kinds.py` | File type detection |
| `scripts/myftp/views.py` | Listing HTML template |

## Server Endpoints

| Endpoint | Purpose |
|----------|---------|
| `/share/path/` | Folder listing (HTML or SPA fragment) |
| `?sort=name&order=asc` | Sort override |
| `?q=query` | Search filter |
| `?infer=1` | Folder type detection (JSON) |
| `?zip=1` | Folder as zip stream |
| `?zipprogress=<token>` | How far a streaming zip has got (JSON) |

## Performance

- Loading overlay appears after 150ms for slow folders
- Thumbnails load 8 at a time
- Navigation kills pending requests from previous page
- Large folders: grouping/sorting done server-side