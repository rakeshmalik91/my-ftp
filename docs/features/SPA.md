# Single Page Application (SPA) Architecture

The entire web application has been converted to a Single Page Architecture to enable persistent audio playback across navigation. This document describes the architecture, components, and how state is managed.

## Overview

The SPA architecture allows the audio player to continue playing while users navigate between folders, view files, and interact with the application. The key insight is that the `<audio>` element must persist in the DOM across page transitions.

## Architecture Components

### Persistent Layer (`#spa-persist`)

Elements that persist across all navigation:
- **Audio Player** (`#music-player`) - The `<audio>` element and its controls
- **Modals/Dialogs** - Share dialog, confirmation dialogs, details panel
- **Header** - Navigation breadcrumbs, sort controls, search, action buttons

### Swappable View (`#spa-view`)

The main content area that gets replaced on navigation:
- Folder listings
- Image viewer
- Video player
- PDF viewer
- Text editor
- Music playlist popup
- About/Logs popups

## Router (`static/spa.js`)

The router handles all navigation without full page reloads:

```javascript
// Core router functions
router.navigate(url, { replace: false })  // Push new state
router.replace(url)                        // Replace current state
router.back()                              // Go back in history
router.forward()                           // Go forward in history
```

### URL State Management

All application state is encoded in the URL:

| State | URL Parameter | Example |
|-------|---------------|---------|
| Current folder | path | `/Photos/2026/` |
| Sort field | `sort` | `?sort=date` |
| Sort order | `order` | `&order=desc` |
| Search query | `q` | `&q=vacation` |
| Music playback | `play`, `shuffle`, `seed`, `i` | `?play=1&shuffle=1&seed=12345&i=5` |
| Image viewer | hash | `#IMG_1234.jpg` |

### History Handling

- **pushState** for new navigation (user clicks link, submits form)
- **replaceState** for internal state updates (sort change, search, playback position)
- **popstate** event handler restores the correct view on Back/Forward

## View Modules

Each view is a mount/unmount component in `static/spa.js`:

| Module | Mount Function | Unmount Function | Handles |
|--------|----------------|------------------|---------|
| `listing` | `mountListing()` | `unmountListing()` | Folder listings |
| `image` | `mountImageViewer()` | `unmountImageViewer()` | Image viewer |
| `video` | `mountVideoPlayer()` | `unmountVideoPlayer()` | Video player |
| `pdf` | `mountPdfViewer()` | `unmountPdfViewer()` | PDF viewer |
| `text` | `mountTextEditor()` | `unmountTextEditor()` | Text editor |
| `music` | `mountMusicPlayer()` | `unmountMusicPlayer()` | Music playlist |
| `about` | `mountAbout()` | `unmountAbout()` | About popup |
| `logs` | `mountLogs()` | `unmountLogs()` | Logs popup |

## Server-Side Rendering

`serve.py` still renders complete HTML pages for:
- Cold loads (direct URL access)
- Page refreshes
- Shared links
- SEO/social meta tags

The server detects SPA requests via `X-SPA-Fetch: 1` header and returns only the `#spa-view` fragment.

## Navigation Flow

```
User clicks link
      │
      ▼
router.navigate() called with URL
      │
      ├─▶ fetch(URL, { headers: { 'X-SPA-Fetch': '1' } })
      │
      ├─▶ Server returns #spa-view fragment
      │
      ├─▶ Unmount current view module
      │
      ├─▶ Replace #spa-view innerHTML
      │
      ├─▶ Mount new view module
      │
      ├─▶ Update header breadcrumbs, sort, search
      │
      └─▶ pushState/replaceState updates URL
```

## Audio Player Persistence

The audio player (`#music-player`) lives in `#spa-persist` and is **never unmounted**:

```html
<div id="spa-persist">
  <div id="music-player">...</div>
  <div id="modals">...</div>
</div>
<div id="spa-view">...</div>
```

This ensures:
- Same `<audio>` element across all pages
- Playback continues uninterrupted
- `MediaSession` API works for lock-screen controls
- No re-initialization of Web Audio context

## State Restoration

On `popstate` (Back/Forward):
1. Router fetches the target URL fragment
2. Determines view type from response
3. Unmounts current view
4. Mounts target view
5. Restores scroll position (stored in `sessionStorage`)

## Benefits

1. **Persistent Audio** - Music keeps playing during navigation
2. **Fast Navigation** - Only content fragment fetched
3. **Truthful URL** - Address bar always reflects state
4. **Working History** - Back/Forward restores exact state
5. **Shareable Links** - URLs capture full app state
6. **Refresh Safe** - Server renders full page on reload

## Implementation Files

| File | Role |
|------|------|
| `static/spa.js` | Router, view mounting, history management |
| `static/header.js` | Persistent header, breadcrumbs, actions |
| `static/music-player.js` | Persistent audio player |
| `scripts/myftp/views.py` | Server-side view rendering |
| `scripts/myftp/pages.py` | HTML page templates |
| `scripts/myftp/handler.py` | SPA fragment detection |

## Debugging

Enable SPA debug logging:
```javascript
localStorage.setItem('spa-debug', '1');
```

Check current route state:
```javascript
console.log(router.currentRoute);
```