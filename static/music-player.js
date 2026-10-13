/* myFTP music folder player: the whole folder is the queue.

   window.MUSIC_NAV = {tracks: [{name, rel, href, src}], shuffle} is
   rendered by serve.py from every audio file below the folder; moving to
   the next track only swaps the audio source, so the queue and the URL bar
   stay put. */
(function () {
  "use strict";

  var nav = window.MUSIC_NAV;
  var audio = document.getElementById("music-audio");
  var queue = document.getElementById("music-queue");
  var title = document.getElementById("music-title");
  var pathLine = document.getElementById("music-path");
  var count = document.getElementById("music-count");
  var hint = document.getElementById("music-hint");
  var closeBtn = document.getElementById("music-close");
  var pop = document.getElementById("music-pop");
  var overlay = document.getElementById("mp-overlay");
  var art = document.getElementById("mp-art");
  var artIcon = document.getElementById("mp-articon");
  var bigPlay = document.getElementById("mp-bigplay");
  var prevBtn = document.getElementById("music-prev");
  var nextBtn = document.getElementById("music-next");
  var loopBtn = document.getElementById("music-loop");
  var shuffleBtn = document.getElementById("music-shuffle");
  if (!nav || !nav.tracks || !nav.tracks.length || !audio) return;

  var tracks = nav.tracks.slice();
  var folderArt = nav.folderArt || null;
  var order = tracks.map(function (_t, i) { return i; });  // play order
  var at = 0;                                             // position in order
  var playing = false;
  var unlock = null;      // one-shot gesture that unlocks blocked autoplay
  var loopMode = 0;       // 0: no loop, 1: loop all, 2: loop one

  var LOOP_LABELS = [
    {icon: "&#8635;", title: "Loop: off"},
    {icon: "&#128257;", title: "Loop: all"},
    {icon: "&#128258;", title: "Loop: one"}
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
    bigPlay.innerHTML = playing ? "&#10074;&#10074;" : "&#9654;";
    bigPlay.title = playing ? "Pause" : "Play";
    bigPlay.setAttribute("aria-label", bigPlay.title);
  }

  bigPlay && bigPlay.addEventListener("click", function () {
    if (audio.paused) {
      var attempt = audio.play();
      if (attempt && attempt.catch) attempt.catch(function () {});
    } else {
      audio.pause();
    }
  });

  function close() {
    audio.pause();
    if (pop) pop.hidden = true;
    if (overlay) overlay.hidden = true;
    /* closing also drops the ?play/?shuffle from the address bar, so the
       folder URL is what a bookmark or a reload gets */
    if (window.history && window.history.replaceState
        && /[?&]play=/.test(location.search)) {
      var clean = new URLSearchParams(location.search);
      clean.delete("play");
      clean.delete("shuffle");
      var search = clean.toString();
      window.history.replaceState(null, "",
                                  location.pathname + (search ? "?" + search : ""));
    }
  }

  closeBtn && closeBtn.addEventListener("click", close);
  overlay && closeBtn && overlay.addEventListener("click", close);
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && pop && !pop.hidden && closeBtn) {
      close();               // no close button: a single song has nothing to go back to
    }
  });

  /* drag the popup around by its title bar (desktop only: on a phone it is a
     full-screen sheet) */
  var head = document.querySelector(".mp-head");
  var wide = window.matchMedia && window.matchMedia("(min-width: 861px)").matches;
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

  /* a rotated or resized window must never leave the popup off-screen */
  window.addEventListener("resize", function () {
    if (!pop || !pop.style.left) return;      // still centred: nothing to do
    var w = pop.offsetWidth, h = pop.offsetHeight;
    var x = Math.min(Math.max(0, parseFloat(pop.style.left) || 0),
                     Math.max(0, window.innerWidth - w));
    var y = Math.min(Math.max(0, parseFloat(pop.style.top) || 0),
                     Math.max(0, window.innerHeight - h));
    pop.style.left = x + "px";
    pop.style.top = y + "px";
  });
  }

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

  function shuffleOrder() {
    for (var i = order.length - 1; i > 0; i--) {
      var j = Math.floor(Math.random() * (i + 1));
      var t = order[i]; order[i] = order[j]; order[j] = t;
    }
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
  }

  function next() { load(at + 1, playing); }
  function prev() { load(at - 1, playing); }

  prevBtn && prevBtn.addEventListener("click", prev);
  nextBtn && nextBtn.addEventListener("click", next);
  audio.addEventListener("ended", function () {
    if (loopMode === 2) {
      load(at, true);                      // loop one: the same track again
      return;
    }
    if (loopMode === 0 && at + 1 >= order.length) {
      playing = false;                     // no loop: stop at the last track
      return;
    }
    load(at + 1, true);                    // wraps around for loop all
  });
  audio.addEventListener("play", function () {
    playing = true;
    if (hint) hint.hidden = true;      // sound started: no need to nudge
    disarmAutoplay();                  // nothing left to unlock
    setBigPlay(true);
  });
  audio.addEventListener("pause", function () {
    playing = false;
    setBigPlay(false);
  });

  /* ---- visualizer ------------------------------------------------------
     The audio element is routed through an analyser, which can only be set up
     once a click has let the AudioContext start: wiring it while the context
     is suspended would silence the element. So the graph is built lazily on
     the first successful play. */
   var canvas = document.getElementById("mp-vis");
  var AudioCtx = window.AudioContext || window.webkitAudioContext;
  var audioCtx = null, analyser = null, freq = null, frame = null, wired = false;
  /* a level meter: green at the bottom, yellow in the middle, red on top */
  var METER = ["#22c55e", "#eab308", "#ef4444"];

  function sizeCanvas() {
    if (!canvas) return;
    var box = canvas.getBoundingClientRect();
    if (!box.width || !box.height) return;
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(box.width * dpr);
    canvas.height = Math.round(box.height * dpr);
  }

  function drawBars() {
    frame = requestAnimationFrame(drawBars);
    if (!analyser || !canvas) return;
    var ctx = canvas.getContext("2d");
    var w = canvas.width, h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    analyser.getByteFrequencyData(freq);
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

  /* The element is only connected once the context is really running: while a
     context is suspended the element's sound flows nowhere, which is exactly
     what a browser that has not seen a gesture yet has (iOS most of all). So
     the graph is wired on the first play where that is allowed, and otherwise
     from the tap that starts the track - iOS never lets a context start
     without one. */
  function wireAnalyser() {
    if (wired || !audioCtx || audioCtx.state !== "running") return false;
    try {
      var node = audioCtx.createMediaElementSource(audio);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 256;
      analyser.smoothingTimeConstant = 0.75;
      freq = new Uint8Array(analyser.frequencyBinCount);
      node.connect(analyser);
      analyser.connect(audioCtx.destination);
    } catch (err) {
      analyser = null;                  // no graph, no bars, sound stays put
      return false;
    }
    wired = true;
    sizeCanvas();
    if (!frame) drawBars();
    return true;
  }

  function startVisualizer() {
    if (!canvas || !AudioCtx) return;
    canvas.hidden = false;
    if (!audioCtx) audioCtx = new AudioCtx();
    if (audioCtx.state === "suspended") {
      /* wait for the gesture: the tap that starts playback resumes it */
      audioCtx.resume().then(function () { wireAnalyser(); },
                             function () {});
      return;
    }
    wireAnalyser();
  }

  function stopVisualizer() {
    if (frame) {
      cancelAnimationFrame(frame);
      frame = null;
    }
  }

  audio.addEventListener("play", startVisualizer);
  audio.addEventListener("pause", stopVisualizer);
  audio.addEventListener("ended", stopVisualizer);
  window.addEventListener("resize", function () {
    if (wired) sizeCanvas();
  });
  sizeCanvas();

  /* a tap on iOS is the only thing that lets the context start, so the graph
     is wired straight from that gesture whenever the play event left it
     suspended */
  var visualizerGesture = function () {
    startVisualizer();
    document.removeEventListener("pointerdown", visualizerGesture, true);
    document.removeEventListener("keydown", visualizerGesture, true);
    document.removeEventListener("touchend", visualizerGesture, true);
    document.removeEventListener("click", visualizerGesture, true);
  };
  document.addEventListener("pointerdown", visualizerGesture, true);
  document.addEventListener("keydown", visualizerGesture, true);
  document.addEventListener("touchend", visualizerGesture, true);
  document.addEventListener("click", visualizerGesture, true);

  shuffleBtn && shuffleBtn.addEventListener("click", function () {
    if (shuffleBtn.classList.contains("on")) {
      shuffleBtn.classList.remove("on");
      shuffleBtn.title = "Shuffle the queue";
      // back to the plain folder order, keeping the current track
      var track = tracks[order[at]];
      order = tracks.map(function (_t, i) { return i; });
      at = tracks.indexOf(track);
    } else {
      shuffleBtn.classList.add("on");
      shuffleBtn.title = "Play in folder order";
      var currentTrack = tracks[order[at]];
      order = tracks.map(function (_t, i) { return i; });
      shuffleOrder();
      at = order.indexOf(tracks.indexOf(currentTrack));
    }
    if (count) count.textContent = (at + 1) + " / " + order.length;
    renderQueue();
  });

  // the queue: click a row to play it
  if (queue) {
    renderQueue();
  }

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

  if (nav.shuffle) {
    shuffleOrder();
    shuffleBtn && shuffleBtn.classList.add("on");
  }
  showLoop();
  renderQueue();          // rows first: mark() highlights and scrolls them
  if (pop) pop.hidden = false;
  /* the backdrop is only there where closing is possible: a single song has
     nothing behind it to dim */
  if (overlay && closeBtn) overlay.hidden = false;
  setBigPlay(false);
  load(0, true);

  /* The header buttons reload the folder page to open the popup - but a click
     on a link to the very same URL does not reload, so after closing the
     popup the buttons would do nothing. Reopen and reshuffle by hand. */
  ["play-all-btn", "play-shuffle-btn"].forEach(function (id) {
    var btn = document.getElementById(id);
    if (!btn) return;
    btn.addEventListener("click", function (e) {
      var here = location.pathname + location.search;
      var there = new URL(btn.getAttribute("href"), location.href);
      if (there.pathname !== location.pathname
          || (there.search || "") !== (location.search || "")) {
        return;                       // a different folder: let it navigate
      }
      e.preventDefault();
      if (pop) pop.hidden = false;
      if (overlay) overlay.hidden = false;
      if (id === "play-shuffle-btn" && !shuffleBtn.classList.contains("on")) {
        shuffleBtn.click();
      }
      load(0, true);
    });
  });
})();
