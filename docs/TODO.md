- image viewer
  - [ ] block double tap zoom on and around the left/right button for navigation

- video player
  - [ ] remove "convert with ffmpeg" button
  - [ ] verify if we use inbuilt subtitle

- audio player
  - [ ] BUG: on ipad chrome, while song is playing, minimized and came back, song is playing but no sound. pause/resume not working.
  - [ ] BUG: on ios, visualizer stops when i move to other tab or minimize browser, it never resumes again (dont remove visualizer, leave out if cant be fixed)
  - [ ] show total playlist runtime
  - [ ] keep playing audio playlist, even if i move to other folder. support for audio player minimize/restore.
  - [ ] keep playing audio playlist, minimize browser on android/ios
  - [ ] keep shuffle seed & current song index on url param, so that on refresh or share same playlist is played and starts where it was left
  - [ ] keep playlist snapshot and status in local storage, on next launch pick up from where it was left, minimized

- folder view & common
  - [ ] load downscaled images for thumbnails and details panel preview
  - [ ] reorder hamburger dropdown: Order by, Download, Upload, Share, Details (Rename to "Show/Hide Details Panel"), Logs, About
  - [ ] select multiple items with Ctrl or Shift. allow download only selected files
  - [ ] on Image folders show a Play Slideshow button in header, on left side of search input.

- test & refactor
  - [ ] harden tests for whole repo
