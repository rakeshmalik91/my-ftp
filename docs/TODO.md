# my-ftp
# TODO list

---

* Pick feature, enhancements, fixes from here.
* Commit after each features or set of fixes/enhancements, dont push
* Add latest changes at top
* Only for AGENTS: Do not add any new details here. only use this for checking/unchecking the TODO list. Or any correction, if required

---


### 2026-12-11

- [x] when public tunnel is on, share url buttons should copy with public url
- [x] create release with zip and msi. name release myftp-YYYY.MM.DD & tag YYYY.MM.DD. create a single batch script to compile, build, create release, tag and upload
- [x] make default height of settings window longer. on setting window resize spacing between components just are changing equally, should be handled correctly. should persist setting window size, position etc.
- [x] hide server logs on public url (make it configurable)
- [x] to check why public url stopped working after i added a new folder in setting. is it by design or bug? then we should at least restart the server & give a heads up as url would change
- [x] why does serveo public url mention "no download"? it allows download or not?
- [ ] to check why app crashed once while creating cloudflare tunnel - NOT REPRODUCED LATER
- [x] add "open in browser" button in public tunnel modal


### Older 

single page architecture
  - [x] convert the whole webapp to a single page so the audio player features work correctly: navigation fetches the next page and swaps only the changing region (#spa-view), while the player and the modals live in a persistent layer (#spa-persist), so the very same <audio> element keeps playing across folders/files, the address bar stays truthful on every state (folder, sort, order, q, play/shuffle/seed/i, file, viewer hash) via pushState/replaceState, and Back/Forward re-mount the right view. serve.py still renders complete pages, so cold load, refresh and shared links work; each view/list/dialog became a mount/unmount component (static/spa.js router + listing/image/video/pdf/text/music modules + delegated header/share/dialog/Details helpers).

- server layout
  - [x] split scripts/serve.py (3792 lines) into the scripts/myftp/ package, one module per concern: state (paths, logger, served folders), kinds, listing, media (ffprobe), exif (TIFF + ExifTool), images (previews/thumbnails), subtitles, transcode, pages (HTML/URL surface), views (the rendered pages, as Handler mixins), handler (HTTP plumbing), net, server (CLI + loop). serve.py stays the entry point and re-exports the public names, so `python serve.py`, `import serve` and the tray all work unchanged; the tests patch the module that owns the state they set.

- image viewer
  - [x] block double tap zoom on and around the left/right button for navigation

- video player
  - [x] remove "convert with ffmpeg" button
  - [x] verify if we use inbuilt subtitle (no: own SRT/VTT parser + cue overlay, styled, toggleable - documented in USAGE.md)

- audio player
  - [x] on solo track audio player no need to add background overlay (a single song is not a modal window: the backdrop is now tied to the solo flag as well as to minimized, so a song page never dims and a playlist still does - a solo player that rides along to another folder becomes an ordinary playlist again and dims once restored)
  - [x] BUG: on ipad chrome, while song is playing, minimized and came back, song is playing but no sound. pause/resume not working. (fixed: the playing element is no longer routed through Web Audio, so no context state can silence it - verify on device)
  - [x] BUG: on ios, visualizer stops when i move to other tab or minimize browser, it never resumes again (fixed: meter now runs on a silent twin element + a second-by-second watchdog that resumes its context, so screen dim / lock also recover - verify on device)
  - [x] BUG: on ios, visualizer starts only if i touch once (cannot be automated: iOS spends a tap's audio permission on the play it honours and refuses an AudioContext resume from that same gesture, so the meter can only come from the tap after playback. The meter paints "Tap to start visualizer" on itself until the bars take over - an earlier attempt at automation cost a second tap to play, which is why the graph is no longer opened from the play gesture)
  - [x] show total playlist runtime
  - [x] support for audio player minimize/restore. should be able to minimize the audio player, move to other folder and player should keep playing. once restored, should show current song, playlist status etc. minimize button only hides the song list from the popup and keeps the rest. (minimize only folds the queue away; a minimized window docks to the bottom-left corner as a compact bar and is still draggable, and the whole affordance is off on phones - there the player is already a compact sheet and only ever closes. BUG fixed: closing cleared state but the trailing pause event re-saved it and the player reappeared on the next page)
  - [x] moving to other folder should automatically trigger minimize. (a restored player always comes back minimized, on the page you walked to)
  - [x] clicking outside non minimized player should minimize it, not close it. 
  - [x] If playlist is open and i click Play All or Shuffle Play in a folder it should replace the playlist. (the folder's ?play=1 request overrides any running playlist and opens maximized - BUG fixed: it used to restore the old playlist instead)
  - [x] keep playlist snapshot and status in local storage, on next launch pick up from where it was left, minimized
  - [x] keep playing audio playlist, even on minimize browser on android/ios (the <audio> element is never routed through Web Audio and navigator.mediaSession is advertised - metadata, play/pause state and next/prev handlers - which is what stops Android/iOS from suspending the sound when the tab is backgrounded or the screen locks; it also drives the lock-screen controls - verify on device)
  - [x] keep shuffle seed & current song index on url param, so that on refresh or share same playlist is played and starts where it was left (shuffles run off a mulberry32 seed; the seed, the position (i=) and play/shuffle are written back into the folder URL with replaceState, so ?play=1&shuffle=1&seed=N&i=M reproduces the same queue at the same track on any device)
  - [x] BUG: having to click play button twice to make it play
  - [x] limit 1000 songs in a playlist, starting shuffle play from root folder takes forever (MUSIC_TRACK_LIMIT=1000; durations probed off-page via ?durations=1 so opening stays instant)

- folder view & common
  - [x] show in app progressbar while zipping for download
  - [x] for touch screen devices: keep screen live until download completes
  - [x] during any grouping/sorting, for any image file prioritize 'date taken' over 'last modified date'
  - [x] touch device: after select mode starts on tap hold, drag to select multiple at once (the sweep takes the whole range from the tile the press started on to the tile under the finger, the way Shift-click counts, so a drag from item 5 to item 10 takes 5,6,7,8,9,10 and not just its ends; the tiles stop panning while the mode is on - only a drag that starts on the folder's blank space still scrolls - because a browser otherwise takes the finger for a scroll, cancels the pointer mid-box and the sweep dies with it, so the move is held back while the box is being dragged; and the click a hold or a sweep grows out of is killed rather than merely swallowed, so a phone never follows the tile's link after the finger lifts)
  - [x] add a group last 365 days (DATE_GROUPS gains "Last 365 Days" between "Last 90 Days" and "Older")
  - [x] add a group last 730 days (DATE_GROUPS gains "Last 730 Days" between "Last 365 Days" and "Older")
  - [x] BUG: for folder, download button in details panel was downloading an html (a folder has no raw route: the pane asks for ?zip=1 now, the same archive the header button and the selection bar build)
  - [x] load downscaled images for thumbnails and details panel preview
  - [x] reorder hamburger dropdown: Order by, Download, Upload, Share, Details (Rename to "Show/Hide Details Panel"), Logs, About
  - [x] select multiple items with Ctrl or Shift. allow download only selected files
  - [x] Esc in image viewer goes back to the parent folder (with its sort and search, which the viewer now keeps in the address bar as it walks)
  - [x] the header's back button and every crumb retain the search of the previous folder (a listing's query rides along: the tiles, the crumbs and the viewer's URLs all carry it, so every way out of a folder lands on it still filtered)
  - [x] mapped Backspace to the back button (browsers dropped it; it stays out of the way while you type, and never moves past the first page of the session)
  - [x] video viewer gets left/right arrows like the image viewer (hidden in fullscreen, and hidden when the folder holds just one video)
  - [x] when a folder is filtered by search, left/right arrow still goes through items that are filtered out (fixed for all four walkers: the image viewer's arrows, the video player's arrows, the slideshow and the music queue's previous/next. A file opened out of a filtered listing carries that filter, and the viewer reads it back; a folder hop starts fresh. BUG fixed four times on the way: the viewer's raw URL gained a second ? and broke images; the first version only worked when the folder URL already had ?q= rather than when the search was typed after the page loaded; the audio queue was never filtered at all; and the real one the user hit - the search followed them into the folder they opened, matching none of its files and leaving the listing empty, because the folder tiles carried it too)
  - [x] renamed the date-group labels to spans of time - Last 1 Month / Last 3 Months / Last 1 Year / Last 2 Years - and added Last 5 Years
  - [x] BUG: navigation freezes during any processing such as video conversion, ARW folder thumbnail fetching (fixed: the browser's per-host connection cap meant the outgoing page's thumbnails held every connection while it converted, so the navigation fetch queued behind them - a hop now kills the pending thumbnails and folder walk before its own fetch goes out, thumbnails load 8 at a time, and the video player stops polling a conversion the moment you navigate away)
  - [x] for touch devices, implement multiple item selection by tap and hold (a press held past 400ms starts it, a plain tap then selects another item, and a Done button (plus blank space / Esc) leaves it again - the tap is answered from touchend, since a tile tap's preventDefault keeps some phones from ever synthesizing the click; a sliding finger scrolls instead of selecting; the browser's long-press menu stands down; and BUG fixed: the held first item stayed selected only until the finger lifted, because a phone takes the gesture over mid-press and the cancelled pointer was being read as "that was only a tap" - the hold now outlives its pointer)
  - [x] on Image folders show a Play Slideshow button in header, on left side of search input.
  - [x] BUG: indent the hamburger menu items visually, icon/text spacing is not uniform
  - [x] only for image folder, show video thumbnail. add some icon overlay on the video thumbnail to distinguish. (server grabs a frame at ?raw=1&frame=1; a play badge sits over the frame)
  - [x] BUG: some folders take way too long to response after click (a loading overlay now comes up 150ms into a hop and shows the folder it is waiting for; it hides the moment the page arrives, and stays up over the browser's own load when a hop falls back to one. It sits below the music player, which keeps playing and keeps its look while it waits)

- test & refactor
  - [x] harden tests for whole repo
  - [x] convert the whole webapp to single page architecture, so that the audio player features can be implemented correctly. (url params should be retained correctly on every state & actions history should be preserved for back/forward)
