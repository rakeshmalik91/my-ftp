- image viewer
  - [x] block double tap zoom on and around the left/right button for navigation

- video player
  - [x] remove "convert with ffmpeg" button
  - [x] verify if we use inbuilt subtitle (no: own SRT/VTT parser + cue overlay, styled, toggleable - documented in USAGE.md)
- audio player
  - [ ] BUG: on ipad chrome, while song is playing, minimized and came back, song is playing but no sound. pause/resume not working.
  - [ ] BUG: on ios, visualizer stops when i move to other tab or minimize browser, it never resumes again (fixed: resume the AudioContext on visibilitychange - verify on device) --> not fixed, noticed the issue again when the screen dimmed while playing music
  - [x] show total playlist runtime
  - [x] keep playing audio playlist, even if i move to other folder
  - [ ] support for audio player minimize/restore. should be able to minimize the audio player, move to other folder and player should keep playing. once restored, should show current song, playlist status etc.
  - [ ] keep playing audio playlist, even on minimize browser on android/ios
  - [ ] keep shuffle seed & current song index on url param, so that on refresh or share same playlist is played and starts where it was left
  - [ ] keep playlist snapshot and status in local storage, on next launch pick up from where it was left, minimized
  - [x] BUG: having to click play button twice to make it play

- folder view & common
  - [x] load downscaled images for thumbnails and details panel preview
  - [x] reorder hamburger dropdown: Order by, Download, Upload, Share, Details (Rename to "Show/Hide Details Panel"), Logs, About
  - [ ] select multiple items with Ctrl or Shift. allow download only selected files
  - [x] on Image folders show a Play Slideshow button in header, on left side of search input.
  - [x] BUG: indent the hamburger menu items visually, icon/text spacing is not uniform

- test & refactor
  - [x] harden tests for whole repo (81 server + HTTP tests, 7 client tests; every prior bug from this session had a regression test added)
