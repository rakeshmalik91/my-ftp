# Text Editor

In-page editor for text files with line numbers, search, and keyboard-friendly navigation.

## Overview

Text files open in a dedicated editor page. The page itself never scrolls - only the editor area does.

## Supported Formats

Detected by **content**, not just extension:

| Extensions | Examples |
|------------|----------|
| Plain text | `.txt`, `.log`, `.md`, `.csv` |
| Code | `.py`, `.js`, `.ts`, `.java`, `.cpp`, `.cs`, `.go`, `.rs`, `.php`, `.rb`, `.sh`, `.bat`, `.ps1` |
| Config | `.json`, `.yaml`, `.yml`, `.toml`, `.ini`, `.cfg`, `.conf`, `.env` |
| Markup | `.html`, `.xml`, `.css`, `.scss`, `.less` |
| Subtitles | `.srt`, `.vtt`, `.ass` |
| Build | `Makefile`, `CMakeLists.txt`, `Dockerfile` |
| Any file with text content | Detected via MIME sniffing |

## Features

- **Line numbers** in gutter
- **Monospace font**
- **Live line/character count** in status bar
- **Word-wrap toggle**
- **Font size** (A-/A+ buttons)
- **Copy** (entire content)
- **Download** (original file)
- **Search** (Ctrl+F) - match count, next/prev, Esc to close
- **Read-only** (no editing)
- **Keyboard friendly** - all actions accessible via keyboard
- **Page never scrolls** - only editor area scrolls

## Size Limit

Files **> 5 MB** are not loaded into editor:
- Status line shows "File too large for editor"
- **Download** button still fetches full file
- Direct URL with `?raw=1` works for any size

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| `Ctrl+F` / `Cmd+F` | Open search |
| `Enter` | Next match |
| `Shift+Enter` | Previous match |
| `Esc` | Close search |
| `↑` / `↓` | Line up/down |
| `PgUp` / `PgDn` | Page up/down |
| `Home` / `End` | Line start/end |
| `Ctrl+Home` / `Ctrl+End` | File start/end |
| `Ctrl+A` | Select all |
| `Ctrl+C` | Copy (via Copy button) |
| `+` / `-` | Font size up/down |
| `W` | Toggle word wrap |

## Search

- Case-insensitive
- Matches highlighted in editor
- Match count shown
- Next/Previous buttons + Enter/Shift+Enter
- Esc closes search, clears highlights

## Implementation

| File | Role |
|------|------|
| `static/text-editor.js` | Editor logic, search, keyboard |
| `scripts/myftp/kinds.py` | Text type detection (content-based) |
| `scripts/myftp/views.py` | Editor HTML template |

## Server Endpoints

| Endpoint | Purpose |
|----------|---------|
| `/share/path/file.txt` | Editor page |
| `?raw=1` | Raw file bytes (for download/copy) |
| `?meta=1` | JSON metadata (size, line count - if small) |

## Content Detection

Server checks first 8 KB:
- Valid UTF-8 → text
- High null byte ratio → binary
- Otherwise → text if mostly printable ASCII/UTF-8

## Performance

- Large files (>5MB): editor not loaded, direct download
- Small files: loaded fully into textarea
- No syntax highlighting (plain text only)
- Search runs in browser (fast for <5MB)

## Accessibility

- ARIA labels on all controls
- Focus management (search input focused on open)
- High contrast mode compatible
- Screen reader friendly (line numbers announced)