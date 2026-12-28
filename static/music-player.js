/* myFTP music folder player: the whole folder is the queue.

   window.MUSIC_NAV = {tracks: [{name, rel, href, src, art, dur}], shuffle,
   folderArt, name} is rendered by serve.py from every audio file below the
   folder; moving to the next track only swaps the audio source, so the queue
   and the URL bar stay put.

   A playlist also outlives the page it started on: the queue, the position
   and the play/pause state are kept in localStorage, so walking to another
   folder keeps the music going and the player comes back - minimized - on the
   next page or the next launch. Closing the player clears the snapshot, so it
   never reappears once dismissed. A shuffled playlist is generated from a seed
   and the seed plus the position are written into the URL, so a refresh or a
   shared link starts the same listener at the same track. */
(function () {
  "use strict";

  var STATE_KEY = "myftp.music";              // localStorage
  var nav = window.MUSIC_NAV;
  var audio = document.getElementById("music-audio");
  var queue = document.getElementById("music-queue");
  var title = document.getElementById("music-title");
  var pathLine = document.getElementById("music-path");
  var count = document.getElementById("music-count");
  var total = document.getElementById("music-total");
  var hint = document.getElementById("music-hint");
  var closeBtn = document.getElementById("music-close");
  var pop = document.getElementById("music-pop");
  /* The search a listing was filtered with, read back the way the viewers read
     it: a case-folded substring match on the name, which is the listing's own
     rule. A queue whose matches have all gone is left whole rather than empty. */
  function searchFiltered(list) {
    var term = "";
    try {
      term = (new URLSearchParams(location.search).get("q") || "").trim();
    } catch (err) { return list; }
    if (!term) return list;
    term = term.toLowerCase();
    var kept = list.filter(function (t) {
      return (t.name || "").toLowerCase().indexOf(term) !== -1;
    });
    return kept.length ? kept : list;
  }

  var overlay = document.getElementById("mp-overlay");
  var art = document.getElementById("mp-art");
  var artIcon = document.getElementById("mp-articon");
  var bigPlay = document.getElementById("mp-bigplay");
  var prevBtn = document.getElementById("music-prev");
  var nextBtn = document.getElementById("music-next");
  var loopBtn = document.getElementById("music-loop");
  var shuffleBtn = document.getElementById("music-shuffle");
  var minBtn = document.getElementById("music-min");

  /* A running playlist also has to survive a page the server rendered without
     a player, so on those pages the popup is rebuilt and becomes the one live
     copy - the element is moved, never duplicated. The shell keeps one player
     for the whole session, so it is built whenever the current page has none
     and reused by every navigation. */
  var bootState = !audio ? readState() : null;
  if (!audio) {
    var host = document.createElement("div");
    host.className = "music-pop";
    host.id = "music-pop";
    host.setAttribute("role", "dialog");
    host.setAttribute("aria-modal", "false");
    host.setAttribute("aria-label", "Music player");
    host.innerHTML =
      '<div class="mp-head">'
      + '<span class="mp-icon" aria-hidden="true">' + (window.svgIcon ? window.svgIcon("music") : "") + '</span>'
      + '<span class="mp-title" id="music-folder-name"></span>'
      + '<button class="mp-min" id="music-min" type="button" '
      + 'title="Minimize: keep playing, hide the song list">' + (window.svgIcon ? window.svgIcon("minus") : "") + '</button>'
      + '<button class="mp-close" id="music-close" type="button" '
      + 'title="Close the player">' + (window.svgIcon ? window.svgIcon("x") : "") + '</button>'
      + '</div>'
      + '<div class="mp-now">'
      + '<div class="mp-artbox" id="mp-artbox">'
      + '<img class="mp-art" id="mp-art" alt="" hidden>'
      + '<span class="mp-articon" id="mp-articon" aria-hidden="true">'
      + (window.svgIcon ? window.svgIcon("music") : "") + '</span>'
      + '<button class="mp-bigplay" id="mp-bigplay" type="button" '
      + 'title="Play or pause">' + (window.svgIcon ? window.svgIcon("play") : "") + '</button>'
      + '</div>'
      + '<div class="mp-info">'
      + '<div class="mp-track" id="music-title">-</div>'
      + '<div class="mp-path" id="music-path"></div>'
      + '<audio class="music-audio" id="music-audio" controls '
      + 'preload="metadata"></audio>'
      + '<div class="mp-controls">'
      + '<button class="mbtn" id="music-prev" type="button" '
      + 'title="Previous track">' + (window.svgIcon ? window.svgIcon("skip-back") : "") + '</button>'
      + '<button class="mbtn" id="music-next" type="button" '
      + 'title="Next track">' + (window.svgIcon ? window.svgIcon("skip-forward") : "") + '</button>'
      + '<button class="mbtn" id="music-loop" type="button" '
      + 'title="Loop: off">' + (window.svgIcon ? window.svgIcon("repeat") : "") + '</button>'
      + '<button class="mbtn" id="music-shuffle" type="button" '
      + 'title="Shuffle the queue">' + (window.svgIcon ? window.svgIcon("shuffle") : "") + '</button>'
      + '<span class="music-count" id="music-count">0 / 0</span>'
      + '</div>'
      + '<p class="music-total" id="music-total" hidden></p>'
      + '<canvas class="mp-vis" id="mp-vis" hidden></canvas>'
      + '<p class="music-hint" id="music-hint" hidden>Press play to start - '
      + 'the browser blocks sound until you interact with the page.</p>'
      + '</div></div>'
      + '<ol class="music-queue" id="music-queue"></ol>';
    (document.body || document.documentElement).appendChild(host);
    audio = document.getElementById("music-audio");
    queue = document.getElementById("music-queue");
    title = document.getElementById("music-title");
    pathLine = document.getElementById("music-path");
    count = document.getElementById("music-count");
    total = document.getElementById("music-total");
    hint = document.getElementById("music-hint");
    closeBtn = document.getElementById("music-close");
    pop = document.getElementById("music-pop");
    overlay = document.getElementById("mp-overlay");
    art = document.getElementById("mp-art");
    artIcon = document.getElementById("mp-articon");
    bigPlay = document.getElementById("mp-bigplay");
    prevBtn = document.getElementById("music-prev");
    nextBtn = document.getElementById("music-next");
    loopBtn = document.getElementById("music-loop");
    shuffleBtn = document.getElementById("music-shuffle");
    minBtn = document.getElementById("music-min");
    var folderName = document.getElementById("music-folder-name");
    if (folderName && bootState && bootState.tracks && bootState.tracks.length) {
      folderName.textContent = bootState.title || "Music";
      nav = {tracks: bootState.tracks, shuffle: !!bootState.shuffled,
             name: bootState.title, folderArt: bootState.folderArt};
    }
  }
  if (!audio) return;

  /* A queue opened for this page walks the files the listing showed: a search
     in force keeps only its matches, exactly as the image and video viewers'
     arrows do. A saved queue that rode along on a page rendered without a
     player is left as it is - it is not this folder's playlist. */
  var fresh = !(bootState && bootState.tracks && bootState.tracks.length);
  var tracks = (nav && nav.tracks)
    ? (fresh ? searchFiltered(nav.tracks.slice()) : nav.tracks.slice())
    : [];
  var folderArt = (nav && nav.folderArt) || null;
  var order = tracks.map(function (_t, i) { return i; });  // play order
  var at = 0;                                             // position in order
  var playing = false;
  var dismissed = false;    // set when the player is closed: stop re-saving
  var shuffleSeed = null;   // the seed behind the shuffled order (null = none)
  var origin = null;        // the folder path that owns this playlist
  var solo = false;         // a single song: no close, no minimize, not modal
  var unlock = null;      // one-shot gesture that unlocks blocked autoplay
  var loopMode = 0;       // 0: no loop, 1: loop all, 2: loop one

  /* ---- state that outlives the page ------------------------------------- */

  /* The playlist's runtime endpoint stays bound to the folder that made the
     playlist, so walking to another folder keeps asking the right one. */
  var durationsUrl = nav && nav.durations ? nav.durations : null;

  function readState() {
    try {
      var raw = localStorage.getItem(STATE_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (err) {
      return null;
    }
  }

  function writeState() {
    /* A closed player must stay closed: audio.pause() fires a pause event
       after close() has cleared the snapshot, and without this guard that
       event would write it straight back and the player would reappear on
       the next page. */
    if (dismissed) return;
    try {
      localStorage.setItem(STATE_KEY, JSON.stringify({
        tracks: tracks,
        folderArt: folderArt,
        title: nav && nav.name,
        at: at,
        order: order,
        playing: playing,
        loop: loopMode,
        shuffled: !!shuffleBtn && shuffleBtn.classList.contains("on"),
        durations: durationsUrl,
        minimized: !!(pop && pop.classList.contains("minimized")),
        seed: shuffleSeed,
        origin: origin,
        solo: solo
      }));
    } catch (err) {}
  }

  /* The UI state that should not rewrite the snapshot of what is playing -
     minimized, seed, origin - is kept alongside it here. */
  function persistUi() {
    writeState();
  }

  function clearState() {
    try { localStorage.removeItem(STATE_KEY); } catch (err) {}
  }

  /* ---- playlist runtime ------------------------------------------------ */

  function fmtClock(seconds) {
    if (!seconds || seconds < 0) return null;
    var s = Math.round(seconds), h = Math.floor(s / 3600),
        m = Math.floor(s % 3600 / 60);
    return h ? h + "h " + m + "m" : (m ? m + " min" : s + "s");
  }

  /* The server sends a duration when ffprobe read one; the browser only knows
     the real number once the file has actually loaded, so measured durations
     replace the estimates as playback goes. */
  function durations() {
    return tracks.map(function (track) {
      var seconds = track.dur || track.duration || 0;
      return seconds > 0 ? seconds : 0;
    });
  }

  /* Everything played so far: the full length of the tracks before this one
     plus how far into the current track playback has reached. */
  function elapsedSeconds() {
    var known = durations();
    var e = 0;
    for (var j = 0; j < at; j++) e += (known[order[j]] || 0);
    var cur = known[order[at]] || 0;
    var pos = (audio && isFinite(audio.currentTime)) ? audio.currentTime : 0;
    e += (cur ? Math.min(pos, cur) : pos);
    return e;
  }

  function showTotal() {
    if (!total) return;
    var known = durations();
    var sum = known.reduce(function (a, b) { return a + b; }, 0);
    var missing = known.filter(function (d) { return !d; }).length;
    var parts = [];
    if (sum > 0) {
      // "1h 10m of 3h 15m", with the track count only when runtimes are
      // still arriving
      parts.push(fmtClock(elapsedSeconds()) + " of " + fmtClock(sum)
                 + (missing ? " (" + tracks.length + " tracks)" : ""));
    } else if (tracks.length) {
      parts.push(tracks.length + " tracks");
    }
    if (!parts.length) {
      total.hidden = true;
      return;
    }
    total.hidden = false;
    total.textContent = "Playlist: " + parts.join(" · ");
  }

  function rememberDuration(item, seconds) {
    if (!item || !seconds || seconds <= 0) return;
    item.duration = seconds;        // measured and better than the estimate
    showTotal();
  }

  /* The page carries a duration only for tracks that were already probed, so
     the rest are fetched here - one request for the whole playlist, after the
     player is open, which is what keeps opening a big folder instant. */
  function fetchDurations(url) {
    if (!url) return;
    fetch(url, { cache: "no-store" }).then(function (res) {
      return res.ok ? res.json() : null;
    }).then(function (data) {
      if (!data || !data.durations) return;
      var changed = false;
      tracks.forEach(function (track) {
        var seconds = data.durations[track.rel];
        if (seconds && !track.dur) { track.dur = seconds; changed = true; }
      });
      if (changed) showTotal();
      writeState();
    }).catch(function () {});
  }

  /* ---- shuffle seed, the URL and the OS media session --------------------
     The shuffled order is generated from a seed rather than from chance, and
     both the seed and the current position are written back into the URL, so
     a refresh, a shared link or a bookmark reopens the very same queue, at the
     very same track, instead of a different roll of the dice.

     The OS media session rides along the same edge case: on Android and iOS it
     is what lets an <audio> element keep playing when the tab is backgrounded
     or the screen is locked, and it hands the lock screen its play, pause and
     skip controls. */

  function numParam(name) {
    var value = new URLSearchParams(location.search).get(name);
    if (value == null) return null;
    var n = parseInt(value, 10);
    return isNaN(n) ? null : n;
  }

  function newSeed() {
    return 1 + Math.floor(Math.random() * 2147483646);
  }

  /* a tiny deterministic PRNG (mulberry32): same seed, same shuffle, always */
  function mulberry32(a) {
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  /* Fisher-Yates over a list of track indexes, driven by the seed so the
     shuffled order is the same on every browser for the same seed */
  function seededShuffle(list, seed) {
    var rng = mulberry32(seed);
    var out = list.slice();
    for (var i = out.length - 1; i > 0; i--) {
      var j = Math.floor(rng() * (i + 1));
      var t = out[i]; out[i] = out[j]; out[j] = t;
    }
    return out;
  }

  function folderOrder() {
    return tracks.map(function (_t, i) { return i; });
  }

  function syncUrl() {
    if (dismissed || !history.replaceState || !closeBtn) return;
    // Only the folder that owns the playlist carries these params: walking to
    // other folders leaves their own links clean.
    if (origin && decodeURI(location.pathname) !== decodeURI(origin)) return;
    var q = new URLSearchParams(location.search);
    if (shuffleBtn && shuffleBtn.classList.contains("on")) {
      q.set("shuffle", "1");
      q.set("seed", String(shuffleSeed || 1));
    } else {
      q.delete("shuffle");
      q.delete("seed");
    }
    /* play=1 turns the folder link into a playlist opener, so a reload or a
       shared link re-opens the player instead of a plain listing */
    q.set("play", "1");
    q.set("i", String(at));
    var next = location.pathname + (q.toString() ? "?" + q.toString() : "");
    if (next !== location.pathname + location.search) {
      history.replaceState(null, "", next);
    }
  }

  function setMediaMetadata(item) {
    var ms = navigator.mediaSession;
    if (!ms || !item || !window.MediaMetadata) return;
    try {
      var art = item.art || folderArt;
      ms.metadata = new window.MediaMetadata({
        title: item.name,
        artist: playlistName(),
        album: playlistName(),
        artwork: art ? [{src: art, sizes: "512x512", type: "image/*"}] : []
      });
    } catch (err) {}
  }

  function setPlaybackState(active) {
    var ms = navigator.mediaSession;
    if (!ms) return;
    try { ms.playbackState = active ? "playing" : "paused"; } catch (err) {}
  }

  function playlistName() {
    return (nav && nav.name) || "myFTP";
  }

  /* the lock screen / notification controls talk back through here */
  function installMediaSessionHandlers() {
    var ms = navigator.mediaSession;
    if (!ms || !ms.setActionHandler) return;
    var actions = {
      play: function () { audio.play().then(null, rejectAutoplay); },
      pause: function () { audio.pause(); },
      previoustrack: function () { prev(); },
      nexttrack: function () { next(); }
    };
    Object.keys(actions).forEach(function (name) {
      try { ms.setActionHandler(name, actions[name]); } catch (err) {}
    });
  }
  installMediaSessionHandlers();

  var LOOP_LABELS = [
    {icon: window.svgIcon ? window.svgIcon("repeat") : "", title: "Loop: off"},
    {icon: window.svgIcon ? window.svgIcon("repeat") : "", title: "Loop: all"},
    {icon: window.svgIcon ? window.svgIcon("repeat-one") : "", title: "Loop: one"}
  ];

  function showLoop() {
    if (!loopBtn) return;
    loopBtn.innerHTML = LOOP_LABELS[loopMode].icon;
    loopBtn.title = LOOP_LABELS[loopMode].title;
    loopBtn.classList.toggle("on", loopMode !== 0);
  }

  loopBtn && loopBtn.addEventListener("click", function () {
    loopMode = (loopMode + 1) % 3;
    showLoop();
    writeState();
  });

  /* cover art: the picture next to this song, or the album's own cover. Without
     one a note tile stands in, and the big button on it plays or pauses. */
  function showArt(url) {
    if (art) {
      if (!url) {
        art.hidden = true;
        art.removeAttribute("src");
      } else {
        art.hidden = false;
        if (art.getAttribute("src") !== url) art.src = url;
      }
    }
    if (artIcon) artIcon.hidden = !!url;
  }

  function setBigPlay(playing) {
    if (!bigPlay) return;
    bigPlay.innerHTML = window.svgIcon ? window.svgIcon(playing ? "pause" : "play") : "";
    bigPlay.title = playing ? "Pause" : "Play";
    bigPlay.setAttribute("aria-label", bigPlay.title);
  }

  /* The big button is the gesture that starts playback. When autoplay was
     refused, this click is also the unlock gesture - but iOS grants only one
     play() per gesture and the document-level listener would spend it on its
     own retry. So the button reuses the unlock handler instead of racing it,
     which is what stopped one click from ever being enough. */
  bigPlay && bigPlay.addEventListener("click", function () {
    if (audio.paused) {
      if (unlock) {
        unlock();                 // this click is the unlock: let it play
        return;
      }
      var attempt = audio.play();
      if (attempt && attempt.catch) attempt.catch(rejectAutoplay);
    } else {
      audio.pause();
    }
  });

  function close() {
    if (solo) return;                // a single song never closes itself
    dismissed = true;        // the pause that follows must not re-save state
    audio.pause();
    if (pop) pop.hidden = true;
    if (overlay) overlay.hidden = true;
    /* closing ends the playlist, so the next page starts fresh */
    clearState();
    /* closing also drops the ?play/?shuffle (and the seed/position) from the
       address bar, so the folder URL is what a bookmark or a reload gets */
    if (window.history && window.history.replaceState
        && /[?&](play|shuffle|seed|i)=/.test(location.search)) {
      var clean = new URLSearchParams(location.search);
      clean.delete("play");
      clean.delete("shuffle");
      clean.delete("seed");
      clean.delete("i");
      var search = clean.toString();
      window.history.replaceState(null, "",
                                  location.pathname + (search ? "?" + search : ""));
    }
  }

  /* Minimize is not close: the player keeps playing and only the song list
     folds away, so the music survives walking around the library.

     It is a desktop affordance: on a phone the player is already a compact
     sheet, so it never folds away - there it only ever closes. */
  function isWide() {
    return !!(window.matchMedia && window.matchMedia("(min-width: 861px)").matches);
  }

  /* A single song is opened on a dedicated page, so the player has nothing
     to get out of the way of: it is not modal, never minimizes (not via the
     button, not by clicking outside) and has no close/min controls. It only
     goes away when you leave the page. Not being modal also means no dim
     backdrop: there is nothing behind it to dim. */
  function applySolo() {
    if (pop) pop.classList.toggle("solo", solo);
    if (closeBtn) closeBtn.hidden = solo;
    if (minBtn) minBtn.hidden = solo;
    if (overlay) overlay.hidden = solo;
  }

  function setMinimized(minimized) {
    if (!pop) return;
    if (minimized && !isWide()) return;     // phones do not minimize
    pop.classList.toggle("minimized", minimized);
    if (minBtn) {
      minBtn.innerHTML = window.svgIcon ? window.svgIcon(minimized ? "chevron-up" : "minus") : "";
      minBtn.title = minimized
        ? "Restore: show the song list"
        : "Minimize: keep playing, hide the song list";
      minBtn.setAttribute("aria-label", minBtn.title);
    }
    /* A maximized player dims whatever is behind it; the docked minimized
       bar shows no backdrop, and neither does a single song. This is set on
       both directions so a minimize-then-restore brings the dim back with
       the queue. */
    if (overlay) overlay.hidden = minimized || solo;
    /* drop any drag anchoring so the stylesheet places the window: docked to
       the corner when minimized, centered when maximized */
    if (isWide()) {
      pop.style.transform = "";
      pop.style.left = "";
      pop.style.top = "";
      pop.style.right = "";
      pop.style.bottom = "";
      pop.style.margin = "";
    }
    persistUi();
  }

  minBtn && minBtn.addEventListener("click", function () {
    var minimized = !(pop && pop.classList.contains("minimized"));
    setMinimized(minimized);
  });

  /* A click outside an open, non-minimized player minimizes it, the way a
     tray window does - it never stops the music. A single song does not
     minimize, so it is ignored there. */
  document.addEventListener("pointerdown", function (e) {
    if (!pop || pop.hidden) return;
    if (pop.classList.contains("minimized")) return;
    if (solo) return;
    if (pop.contains(e.target)) return;
    setMinimized(true);
  });

  closeBtn && closeBtn.addEventListener("click", close);
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && pop && !pop.hidden && closeBtn) {
      close();               // no close button: a single song has nothing to go back to
    }
  });

  /* drag the popup around by its title bar (desktop only: on a phone it is a
     full-screen sheet) */
  var head = document.querySelector(".mp-head");
  var wide = isWide();
  var drag = null;
  if (head && wide) {
    head.addEventListener("pointerdown", function (e) {
      if (!pop || pop.hidden) return;
      if (e.target.closest && e.target.closest("button")) return;
      var box = pop.getBoundingClientRect();
      // drop the centring transform, then anchor the popup where it is so it
      // can be dragged from there
      pop.style.transform = "none";
      pop.style.left = box.left + "px";
      pop.style.top = box.top + "px";
      pop.style.right = "auto";
      pop.style.bottom = "auto";
      drag = { dx: e.clientX - box.left, dy: e.clientY - box.top };
      head.classList.add("dragging");
      try { head.setPointerCapture(e.pointerId); } catch (err) {}
    });
    head.addEventListener("pointermove", function (e) {
      if (!drag) return;
      var w = pop.offsetWidth, h = pop.offsetHeight;
      var x = Math.min(Math.max(0, e.clientX - drag.dx),
                       Math.max(0, window.innerWidth - w));
      var y = Math.min(Math.max(0, e.clientY - drag.dy),
                       Math.max(0, window.innerHeight - h));
      pop.style.left = x + "px";
      pop.style.top = y + "px";
    });
  function endDrag() {
    drag = null;
    head.classList.remove("dragging");
  }
  head.addEventListener("pointerup", endDrag);
  head.addEventListener("pointercancel", endDrag);
  }

  /* A rotated or resized window must never leave the popup off-screen, and
     shrinking below the phone breakpoint folds a minimized bar back into the
     sheet. Registered outside the (desktop-only) drag guard so it still reacts
     on a page that loaded at phone width. */
  window.addEventListener("resize", function () {
    if (!pop) return;
    if (!isWide()) {
      if (pop.classList.contains("minimized")) setMinimized(false);
      return;
    }
    if (!pop.style.left) return;      // still centred: nothing to do
    var w = pop.offsetWidth, h = pop.offsetHeight;
    var x = Math.min(Math.max(0, parseFloat(pop.style.left) || 0),
                     Math.max(0, window.innerWidth - w));
    var y = Math.min(Math.max(0, parseFloat(pop.style.top) || 0),
                     Math.max(0, window.innerHeight - h));
    pop.style.left = x + "px";
    pop.style.top = y + "px";
  });

  /* iOS never allows playback that was not asked for, so the element is
     paused without a promise and this stays silent unless a gesture comes
     first: arm the same unlock when play() reports nothing. */
  function play() {
    var started = audio.play();
    if (started && started.catch) {
      started.catch(rejectAutoplay);
    } else if (audio.paused) {
      setTimeout(rejectAutoplay, 0);
    }
  }

  function rejectAutoplay() {
    /* the browser blocks sound until the page is interacted with: say so, and
       start on the next tap, click or key press instead of stopping there */
    if (hint) hint.hidden = false;
    if (unlock) return;
    unlock = function () {
      disarmAutoplay();
      if (!audio.paused) return;
      var retry = audio.play();
      if (retry && retry.catch) retry.catch(function () {});
    };
    document.addEventListener("pointerdown", unlock, true);
    document.addEventListener("keydown", unlock, true);
    document.addEventListener("touchend", unlock, true);
    document.addEventListener("click", unlock, true);
  }

  function disarmAutoplay() {
    if (!unlock) return;
    document.removeEventListener("pointerdown", unlock, true);
    document.removeEventListener("keydown", unlock, true);
    document.removeEventListener("touchend", unlock, true);
    document.removeEventListener("click", unlock, true);
    unlock = null;                 // the first tap has started the track
  }

  function current() {
    return tracks[order[at]];
  }

  function mark() {
    if (!queue) return;
    var rows = queue.children;
    for (var i = 0; i < rows.length; i++) {
      var playing = Number(rows[i].dataset.track) === order[at];
      rows[i].classList.toggle("playing", playing);
    }
    var row = queue.children[at];
    if (row && row.scrollIntoView) {
      row.scrollIntoView({ block: "nearest" });
    }
  }

  /* The queue is drawn in the order the tracks will play, so row one is the
     next track and the numbers match what you hear - which also means a
     shuffled queue starts at the top instead of jumping somewhere random. */
  function renderQueue() {
    if (!queue) return;
    queue.innerHTML = "";
    order.forEach(function (trackIndex, position) {
      var track = tracks[trackIndex];
      var row = document.createElement("li");
      row.dataset.track = String(trackIndex);
      row.title = track.rel;
      var num = document.createElement("span");
      num.className = "qnum";
      num.textContent = String(position + 1);
      var name = document.createElement("span");
      name.className = "qname";
      name.textContent = track.name;
      var rel = document.createElement("span");
      rel.className = "qrel";
      rel.textContent = track.rel.split("/").slice(0, -1).join("/");
      row.appendChild(num);
      row.appendChild(name);
      row.appendChild(rel);
      row.addEventListener("click", function () {
        load(position, true);
      });
      queue.appendChild(row);
    });
    mark();
  }

  function load(i, autoplay) {
    at = (i + order.length) % order.length;
    var item = current();
    if (!item) return;
    audio.src = item.src;
    if (title) title.textContent = item.name;
    if (pathLine) pathLine.textContent = item.rel;
    if (count) count.textContent = (at + 1) + " / " + order.length;
    showArt(item.art || folderArt);
    /* The URL stays on the folder: pointing the address bar at each track
       would break the header's play buttons, whose links are relative. */
    mark();
    if (autoplay) {
      play();
    }
    writeState();
    /* the lock screen gets the track, and the address bar gets the position */
    setMediaMetadata(item);
    syncUrl();
  }

  function next() {
    if (unlock && playing) { unlock(); return; }   // let the gesture play
    load(at + 1, playing);
  }

  function prev() {
    if (unlock && playing) { unlock(); return; }
    load(at - 1, playing);
  }

  prevBtn && prevBtn.addEventListener("click", prev);
  nextBtn && nextBtn.addEventListener("click", next);
  audio.addEventListener("ended", function () {
    if (loopMode === 2) {
      load(at, true);                      // loop one: the same track again
      return;
    }
    if (loopMode === 0 && at + 1 >= order.length) {
      playing = false;                     // no loop: stop at the last track
      writeState();
      return;
    }
    load(at + 1, true);                    // wraps around for loop all
  });
  audio.addEventListener("play", function () {
    playing = true;
    if (hint) hint.hidden = true;      // sound started: no need to nudge
    disarmAutoplay();                  // nothing left to unlock
    setBigPlay(true);
    setPlaybackState(true);
    writeState();
  });
  audio.addEventListener("pause", function () {
    playing = false;
    setBigPlay(false);
    setPlaybackState(false);
    writeState();
  });
  /* the "X of Y" playlist line tracks how far in playback has reached */
  audio.addEventListener("timeupdate", showTotal);

  /* ---- visualizer ------------------------------------------------------
     The playing element is never routed through Web Audio. Routing it was
     the cause of the iPad bugs: iOS suspends an AudioContext whenever the
     page is hidden, the screen dims or a call comes in, and an element whose
     sound flows through a suspended context goes silent while still
     reporting itself as playing.

     Instead a twin of the same file feeds the analyser. The twin stays
     unmuted - a muted element routes silence into the graph, which the
     measurement below confirms - and is made inaudible by a gain of zero
     after the tap, so the meter has real data and the speakers have nothing.
     Sound now comes from the element itself, on the browser's normal media
     path, and survives whatever the context does. */
  var canvas = document.getElementById("mp-vis");
  var AudioCtx = window.AudioContext || window.webkitAudioContext;
  var audioCtx = null, analyser = null, freq = null, frame = null;
  var twin = null, srcNode = null;
  /* a level meter: green at the bottom, yellow in the middle, red on top */
  var METER = ["#22c55e", "#eab308", "#ef4444"];
  /* iOS spends a tap's audio permission on the play() it honours, so the meter
     can only come up on the tap after playback. It says so on itself until the
     bars take over. */
  var METER_NOTE = "Tap to start visualizer";

  function sizeCanvas() {
    if (!canvas) return;
    var box = canvas.getBoundingClientRect();
    if (!box.width || !box.height) return;
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(box.width * dpr);
    canvas.height = Math.round(box.height * dpr);
  }

  /* Waiting for the gesture that starts the graph: the meter shows the note
     on itself, and the loop keeps repainting it until the bars replace it.
     The font is scaled to the buffer, so it reads the same size whatever the
     device pixel ratio - and stays un-squeezed if the two ever disagree. */
  function drawMeterNote(ctx, w, h) {
    if (!w || !h) return;                  // no box on screen: nothing to say
    var box = canvas.getBoundingClientRect();
    var scale = box.height ? h / box.height : 1;
    if (scale < 1) scale = 1;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "#8b93a3";
    ctx.font = "500 " + Math.round(13 * scale)
             + "px system-ui, -apple-system, Segoe UI, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(METER_NOTE, w / 2, h / 2);
  }

  /* Every bin empty: the analyser is wired but no data ever reached it - a
     twin the browser refused to play after a refresh, say. The bars would sit
     flat with nothing to show for it. */
  function silent() {
    if (!freq) return true;
    for (var i = 0; i < freq.length; i++) {
      if (freq[i] > 0) return false;
    }
    return true;
  }

  function drawBars() {
    frame = requestAnimationFrame(drawBars);
    if (!canvas) return;
    var ctx = canvas.getContext("2d");
    var w = canvas.width, h = canvas.height;
    if (!analyser) {
      drawMeterNote(ctx, w, h);            // no graph yet: the note stands in
      return;
    }
    ctx.clearRect(0, 0, w, h);
    analyser.getByteFrequencyData(freq);
    if (silent()) {
      drawMeterNote(ctx, w, h);            // a blank meter: the note stands in
      return;
    }
    var bars = Math.max(16, Math.min(56, Math.round(w / 9)));
    var gap = Math.max(1, w / bars / 6);
    var bw = (w - gap * (bars - 1)) / bars;
    var third = h / 3;
    for (var i = 0; i < bars; i++) {
      // the top of the range is mostly empty for music, so sample from the
      // lower part of the bins
      var value = freq[Math.floor(i * (freq.length * 0.55) / bars)] / 255;
      var bh = Math.max(2, Math.round(value * (h - 2)));
      var x = i * (bw + gap);
      // three stacked segments: green, then yellow, then red on top
      var greenH = Math.min(bh, third);
      ctx.fillStyle = METER[0];
      ctx.fillRect(x, h - greenH, bw, greenH);
      if (bh > third) {
        var yellowH = Math.min(bh - third, third);
        ctx.fillStyle = METER[1];
        ctx.fillRect(x, h - third - yellowH, bw, yellowH);
      }
      if (bh > 2 * third) {
        var redH = bh - 2 * third;
        ctx.fillStyle = METER[2];
        ctx.fillRect(x, h - 2 * third - redH, bw, redH);
      }
    }
  }

  /* A fresh twin of the current file feeds the analyser while the playing
     element stays on the browser's own media path. It stays unmuted - a muted
     element routes silence - and is made inaudible by a zero gain after the
     tap, so the meter has real data and the speakers have nothing.

     The twin is rebuilt every time a track starts: on a brand-new element
     WebKit only feeds the analyser once that twin is actually playing, which
     is why a shuffled first track sat blank until the next song swapped the
     source in. Rebuilding on every play makes the first track take the exact
     path that already worked for the rest of the queue. */
  function makeAnalyser() {
    if (analyser || !audioCtx) return !!analyser;
    analyser = audioCtx.createAnalyser();
    analyser.fftSize = 256;
    analyser.smoothingTimeConstant = 0.75;
    freq = new Uint8Array(analyser.frequencyBinCount);
    return true;
  }

  function dropTwin() {
    if (srcNode) { try { srcNode.disconnect(); } catch (err) {} srcNode = null; }
    if (twin) {
      try { twin.pause(); } catch (err) {}
      twin = null;
    }
  }

  function rebuildTwin() {
    if (!audioCtx || audioCtx.state !== "running" || !audio.src) return false;
    if (!makeAnalyser()) return false;
    if (twin && twin.src === audio.src) {
      /* same track (a pause then resume): keep the existing tap, just keep
         the twin playing and the loop running */
      if (!frame) drawBars();
      if (!audio.paused && twin.paused) twin.play().catch(function () {});
      return true;
    }
    dropTwin();                          // a new track: a new twin and tap
    try {
      twin = new Audio();
      twin.preload = "auto";
      twin.volume = 1;                   // muted would route silence
      twin.muted = false;
      twin.src = audio.src;
      var node = audioCtx.createMediaElementSource(twin);
      node.connect(analyser);
      /* the twin's own way out is silent: the meter taps before the gain */
      var mute = audioCtx.createGain();
      mute.gain.value = 0;
      node.connect(mute);
      mute.connect(audioCtx.destination);
      srcNode = node;
    } catch (err) {
      twin = null;
      srcNode = null;                    // no graph, no bars, sound stays put
      return false;
    }
    sizeCanvas();
    if (!frame) drawBars();
    if (!audio.paused) twin.play().catch(function () {});
    return true;
  }

  /* Opens the context the meter draws from. Called from the play event, which
     is no gesture at all, and from reviveVisualizer, which is: iOS resumes a
     context only inside a user gesture, so the meter comes alive on the tap
     that follows playback rather than with it. */
  function openAudioContext() {
    if (!AudioCtx) return null;
    if (!audioCtx) {
      audioCtx = new AudioCtx();
      /* Only for tests: lets a test suspend the context the way iOS does
         when the screen dims, without touching the player's own graph. */
      window.__MP_AUDIOCTX = audioCtx;
    }
    if (audioCtx.state === "suspended") {
      var resumed = audioCtx.resume();
      if (resumed && resumed.catch) resumed.catch(function () {});
    }
    return audioCtx;
  }

  function startVisualizer() {
    if (!canvas || !AudioCtx) return;
    canvas.hidden = false;
    /* the canvas only has a box now that it is shown: size the buffer to it,
       or the CSS would stretch the default one and squeeze whatever is drawn */
    sizeCanvas();
    openAudioContext();
    var start = function () { rebuildTwin(); ensureLoop(); };
    if (audioCtx.state === "suspended") {
      /* no gesture behind this one (autoplay): the next tap resumes it. Until
         then the meter keeps repainting its note, which the bars replace. */
      ensureLoop();
      audioCtx.resume().then(start, function () {});
      return;
    }
    start();
  }

  /* drawBars reschedules itself and simply no-ops without an analyser, so this
     only makes sure it is running; it never doubles the loop. */
  function ensureLoop() {
    if (!frame) drawBars();
  }

  function stopVisualizer() {
    if (frame) {
      cancelAnimationFrame(frame);
      frame = null;
    }
    if (twin && !twin.paused) {
      try { twin.pause(); } catch (err) {}
    }
  }

  audio.addEventListener("play", startVisualizer);
  audio.addEventListener("pause", stopVisualizer);
  audio.addEventListener("ended", stopVisualizer);
  audio.addEventListener("loadedmetadata", function () {
    rememberDuration(current(), audio.duration);
  });
  window.addEventListener("resize", function () {
    sizeCanvas();                        // the note waits for a graph too
  });
  sizeCanvas();

  /* WebKit interrupts a context without any event at all when the page is
     hidden, the screen dims or the screen locks, and the meter can only come
     back when the context runs again. So the context is nudged on every way
     back into the page and, because dimming and locking often report nothing
     at all, also watched while something is playing. */
  function reviveVisualizer() {
    if (!audioCtx || !canvas || canvas.hidden) return;
    if (audioCtx.state === "suspended") {
      audioCtx.resume().then(function () {
        rebuildTwin();
        ensureLoop();
      }, function () {});
    } else {
      if (!audio.paused) rebuildTwin();
      ensureLoop();
    }
  }

  document.addEventListener("visibilitychange", function () {
    if (!document.hidden) reviveVisualizer();
  });
  window.addEventListener("pageshow", reviveVisualizer);
  window.addEventListener("focus", reviveVisualizer);
  var revivers = ["pointerdown", "touchend", "keydown"];
  revivers.forEach(function (type) {
    document.addEventListener(type, reviveVisualizer, true);
  });

  /* The watchdog: while the element is playing, the twin and its context are
     kept honest, so a meter that died with the screen comes back by itself.
     Nothing here can affect the sound, which no longer depends on it. */
  setInterval(function () {
    if (audio.paused || !audioCtx) return;
    if (audioCtx.state !== "running") {
      reviveVisualizer();
      return;
    }
    /* self-heal: if the draw loop or the tap died while music plays, rebuild
       and restart them even if nothing re-fired the normal events */
    if (!frame || !analyser || !srcNode) rebuildTwin();
    ensureLoop();
  }, 1000);

  shuffleBtn && shuffleBtn.addEventListener("click", function () {
    var currentTrack = tracks[order[at]];
    if (shuffleBtn.classList.contains("on")) {
      shuffleBtn.classList.remove("on");
      shuffleBtn.title = "Shuffle the queue";
      // back to the plain folder order, keeping the current track
      order = folderOrder();
      shuffleSeed = null;
      at = tracks.indexOf(currentTrack);
    } else {
      shuffleBtn.classList.add("on");
      shuffleBtn.title = "Play in folder order";
      shuffleSeed = newSeed();
      order = seededShuffle(folderOrder(), shuffleSeed);
      at = order.indexOf(tracks.indexOf(currentTrack));
    }
    if (count) count.textContent = (at + 1) + " / " + order.length;
    renderQueue();
    syncUrl();
  });

  /* keyboard: left/right change track, space play/pauses */
  document.addEventListener("keydown", function (e) {
    var tag = e.target && e.target.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (e.key === "ArrowRight") { e.preventDefault(); next(); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); prev(); }
    else if (e.key === " ") {
      e.preventDefault();
      if (audio.paused) { audio.play(); } else { audio.pause(); }
    }
  });

  /* A playlist already running (a previous launch, a folder you walked back
     to) continues where it left off, minimized, instead of restarting. */
  function restoreSaved(saved) {
    dismissed = false;
    tracks = saved.tracks;
    folderArt = saved.folderArt || null;
    loopMode = saved.loop || 0;
    origin = saved.origin || null;
    /* a restore happens on a page that had no music request of its own, so
       this is the playlist riding along, not a single song on its page */
    solo = false;
    applySolo();
    shuffleSeed = (saved.seed == null ? null : saved.seed);
    if (saved.shuffled) {
      if (shuffleSeed == null) shuffleSeed = newSeed();
      order = seededShuffle(folderOrder(), shuffleSeed);
      shuffleBtn && shuffleBtn.classList.add("on");
      shuffleBtn && (shuffleBtn.title = "Play in folder order");
    } else {
      order = folderOrder();
      shuffleSeed = null;
    }
    if (saved.durations) durationsUrl = saved.durations;
    renderQueue();
    showTotal();
    if (pop) pop.hidden = false;
    /* the backdrop is only there where closing is possible: a single song has
       nothing behind it to dim */
    if (overlay && !solo) overlay.hidden = false;
    load(saved.at || 0, !!saved.playing);
    fetchDurations(durationsUrl);
    /* Walking to this folder minimizes the player, so the list folds away and
       only the now-playing bar rides along until it is restored by hand. */
    setMinimized(true);
  }

  /* Play All / Shuffle and Play arrive as an explicit request: the server
     rendered this folder's tracks, so it takes over any playlist that was
     running and opens maximized - a click on those buttons always resets the
     player. A shuffled queue takes its seed from the URL (or rolls a fresh
     one) and its position is the URL's i. */
  function freshBoot() {
    /* The shell may have adopted a fresh popup/overlay after navigation (a page
       loaded without a player builds a host with no overlay, and the next
       music page's overlay is the real one). Rebind the nodes the controls and
       the dim backdrop act on, so clicking Shuffle and Play shows the overlay
       straight away - not only after a full reload. */
    pop = document.getElementById("music-pop");
    overlay = document.getElementById("mp-overlay");
    closeBtn = document.getElementById("music-close");
    minBtn = document.getElementById("music-min");
    nav = window.MUSIC_NAV;
    tracks = (nav && nav.tracks) ? searchFiltered(nav.tracks.slice()) : [];
    folderArt = (nav && nav.folderArt) || null;
    durationsUrl = (nav && nav.durations) || null;
    solo = !!(nav && nav.solo);
    applySolo();
    dismissed = false;
    origin = location.pathname;       // this folder owns the playlist
    var urlSeed = numParam("seed");
    var urlAt = numParam("i");
    if (nav && nav.shuffle) {
      shuffleSeed = (urlSeed == null ? newSeed() : urlSeed);
      order = seededShuffle(folderOrder(), shuffleSeed);
      shuffleBtn && shuffleBtn.classList.add("on");
      shuffleBtn && (shuffleBtn.title = "Play in folder order");
    } else {
      order = folderOrder();
      shuffleSeed = null;
      shuffleBtn && shuffleBtn.classList.remove("on");
      shuffleBtn && (shuffleBtn.title = "Shuffle the queue");
    }
    renderQueue();        // rows first: mark() highlights and scrolls them
    showTotal();
    if (pop) pop.hidden = false;
    /* the backdrop is only there where closing is possible: a single song has
       nothing behind it to dim */
    if (overlay && !solo) overlay.hidden = false;
    setBigPlay(false);
    load(urlAt == null ? 0 : urlAt, true);
    fetchDurations(durationsUrl);
    /* an explicit play (Play All / Shuffle, or a single song) opens the whole
       list, never minimized */
    setMinimized(false);
  }

  /* Decide what opens on a cold load: a playlist already running continues
     where it left off; a link to a folder's music (or a single song) starts
     that one fresh; with neither, the player stays hidden until one does. */
  function start() {
    var explicit = !!(window.MUSIC_NAV && window.MUSIC_NAV.tracks
                      && window.MUSIC_NAV.tracks.length
                      && window.MUSIC_NAV.durations);
    var saved = readState();
    if (!explicit && saved && saved.tracks && saved.tracks.length) {
      restoreSaved(saved);
      showLoop();
      syncUrl();
    } else if (window.MUSIC_NAV && window.MUSIC_NAV.tracks
               && window.MUSIC_NAV.tracks.length) {
      freshBoot();
      showLoop();
      syncUrl();
    } else {
      if (pop) pop.hidden = true;      // nothing to play yet
      if (overlay) overlay.hidden = true;
      showLoop();
    }
  }
  start();

  /* The single-page router calls this after every navigation. A page that
     carries a music request (Play All / Shuffle, or a song) starts that queue
     fresh; any other page leaves the playlist playing and merely docks it out
     of the way, unless the player is still on the very folder that owns it.
     The Play All / Shuffle buttons in the header are ordinary links now, so
     the router navigates to their ?play=1 URL and lands here - no hand-rolled
     same-page reset is needed any more. */
  function onNav() {
    var n = window.MUSIC_NAV;
    if (n && n.tracks && n.tracks.length) {
      freshBoot();
      return;
    }
    if (origin && decodeURI(location.pathname) !== decodeURI(origin)
        && pop && !pop.hidden && !pop.classList.contains("minimized")) {
      // left the page the playlist belongs to: a single song riding along
      // becomes a normal (restorable) bar again
      if (solo) { solo = false; applySolo(); }
      setMinimized(true);
    }
  }
  window.MUSICPOP = { onNav: onNav };
})();
