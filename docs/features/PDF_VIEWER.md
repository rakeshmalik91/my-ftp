# PDF Viewer

Bundled PDF.js viewer with fluid scrolling, lazy page rendering, and full keyboard/touch support.

## Overview

PDFs render using a bundled [PDF.js](https://mozilla.github.io/pdf.js/) (`static/pdfjs/`), served from `/__static__/`. No external network requests.

## Features

- **Fluid view** - All pages in one scrolling column
- **Lazy rendering** - Only pages near viewport rendered
- **URL sync** - `#page=N` in URL follows scroll, updates on scroll
- **Toolbar** - Page back/next, page box, page count, zoom, fit-width, Native, Download
- **Keyboard** - Arrows, Space, PgUp/PgDn, `+/-`, `0` (fit), Home/End
- **Opens at 120% zoom**, never scrolls sideways
- **Double-width spreads** supported
- **Mobile** - Replaces native viewer (which only shows first page of embedded PDF)

## Toolbar Buttons

| Button | Action |
|--------|--------|
| ⏮️ / ⏭️ | Previous / Next PDF in the folder |
| ◀ / ▶ | Previous / Next page |
| Page box | Type page number, Enter to jump |
| Page count | Shows total pages |
| `-` / `+` | Zoom out / in |
| **Fit Width** | Zoom to container width |
| **Native** | Open in browser's native PDF viewer |
| **Download** | Download original PDF |

The prev/next PDF buttons only appear when the folder contains more than one PDF file. They navigate via SPA, preserving the listing's sort and search context.

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| `←` / `→` | Previous / Next page |
| `Space` / `PgDn` | Next page |
| `Shift+Space` / `PgUp` | Previous page |
| `Home` / `End` | First / Last page |
| `+` / `-` | Zoom in / out |
| `0` | Fit width |
| `↑` / `↓` | Scroll (when not at page boundary) |

## Touch Support

- Pinch to zoom
- Swipe/drag to scroll
- Double tap to toggle fit-width
- Toolbar stays accessible

## URL Structure

```
/share/path/document.pdf#page=5
```

- `#page=N` updates on scroll (debounced)
- Refresh or share link opens at correct page

## Implementation

| File | Role |
|------|------|
| `static/pdf-viewer.js` | PDF.js integration, rendering, toolbar |
| `static/pdfjs/` | Bundled PDF.js library |
| `scripts/myftp/kinds.py` | PDF type detection |
| `scripts/myftp/views.py` | Viewer HTML template |

## Server Endpoints

| Endpoint | Purpose |
|----------|---------|
| `/share/path/file.pdf` | PDF stream (range requests for lazy loading) |
| `?raw=1` | Raw file bytes (download) |
| `?meta=1` | JSON metadata (page count) |

## Error Handling

- PDF.js load failure → "Open PDF" link shown (falls back to native)
- Corrupted PDF → Error overlay with download link
- Large PDFs - only visible pages rendered, memory stays low

## Performance

- Pages rendered to canvas on-demand
- Off-screen pages unloaded
- Max 3 pages rendered at once (prev, current, next)
- Zoom changes trigger re-render of visible pages

## Configuration

PDF.js worker loaded from `/__static__/pdfjs/pdf.worker.min.mjs`

No server-side configuration needed.