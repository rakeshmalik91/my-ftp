/* myFTP custom video player: own controls, SRT/VTT subtitles, and an ffmpeg
   transcode fallback for containers browsers cannot decode (mkv, mov, avi...).
   The page sets window.VP_SRC / window.VP_SUBS / window.VP_TRANSCODE. */
(function () {
  "use strict";

  var video = document.getElementById("vp-video");
  var wrap = document.getElementById("vplayer");
  if (!video || !wrap) return;

  var subsUrl = window.VP_SUBS || null;
  var transcodeUrl = window.VP_TRANSCODE || null;
  var src = window.VP_SRC;
  // the server already picked the ffmpeg stream for a file the browser cannot
  // decode (HEVC, mkv, avi, ...)
  var startConverted = !!window.VP_CONVERTED;

  var ui = {
    play: document.getElementById("vp-play"),
    prev: document.getElementById("vp-prev"),
    next: document.getElementById("vp-next"),
    seek: document.getElementById("vp-seek"),
    buffered: document.getElementById("vp-buffered"),
    played: document.getElementById("vp-played"),
    handle: document.getElementById("vp-handle"),
    cur: document.getElementById("vp-cur"),
    dur: document.getElementById("vp-dur"),
    mute: document.getElementById("vp-mute"),
    volume: document.getElementById("vp-volume"),
    speed: document.getElementById("vp-speed"),
    subs: document.getElementById("vp-subs"),
    cc: document.getElementById("vp-cc"),
    pip: document.getElementById("vp-pip"),
    full: document.getElementById("vp-full"),
    convert: document.getElementById("vp-convert"),
    status: document.getElementById("vp-status"),
    spinner: document.getElementById("vp-spinner"),
    overlay: document.getElementById("vp-subs-overlay"),
    bigplay: document.getElementById("vp-bigplay")
  };

  var cues = [], subsOn = false, transcoding = false, offset = 0, hideTimer = null;

  if (startConverted) {
    transcoding = true;
    wrap.classList.add("transcoding");
    show("Converting with ffmpeg, please wait...");
  }

  /* ---- helpers ------------------------------------------------------- */

  function fmt(t) {
    if (!isFinite(t) || t < 0) t = 0;
    var s = Math.floor(t % 60), m = Math.floor(t / 60) % 60, h = Math.floor(t / 3600);
    var pad = function (n) { return (n < 10 ? "0" : "") + n; };
    return (h ? h + ":" + pad(m) : m) + ":" + pad(s);
  }

  function position() { return video.currentTime + offset; }
  function duration() {
    return (video.duration && isFinite(video.duration) ? video.duration : 0) + offset;
  }

  function show(msg) { if (ui.status) ui.status.textContent = msg; }

  /* ---- controls ------------------------------------------------------ */

  /* The browser blocks sound until the page has been interacted with, so an
     autoplay refusal is retried on the first click, key press or tap instead
     of leaving the viewer waiting for the play button. */
  var unlock = null;

  function disarmAutoplay() {
    if (!unlock) return;
    document.removeEventListener("pointerdown", unlock, true);
    document.removeEventListener("keydown", unlock, true);
    document.removeEventListener("touchend", unlock, true);
    document.removeEventListener("click", unlock, true);
    unlock = null;
  }

  function armAutoplay() {
    if (unlock) return;
    unlock = function () {
      disarmAutoplay();
      var retry = video.play();
      if (retry && retry.catch) retry.catch(function () {});
    };
    document.addEventListener("pointerdown", unlock, true);
    document.addEventListener("keydown", unlock, true);
    document.addEventListener("touchend", unlock, true);
    document.addEventListener("click", unlock, true);
  }

  function setPlaying(playing) {
    wrap.classList.toggle("playing", playing);
    wrap.classList.toggle("paused", !playing);
    if (ui.play) ui.play.innerHTML = playing ? "&#10074;&#10074;" : "&#9654;";
    if (playing) scheduleHide(); else reveal();
  }

  function flashPlayHint(playing) {
    var hint = document.getElementById("vp-playhint");
    if (!hint) return;
    hint.textContent = playing ? "\u25B6" : "\u23F8";
    hint.classList.remove("show");
    void hint.offsetWidth;               // restart the animation
    hint.classList.add("show");
  }

  function toggle() {
    if (video.paused) { var p = video.play(); if (p && p.catch) p.catch(function () {}); }
    else video.pause();
  }

  ui.play && ui.play.addEventListener("click", toggle);
  ui.bigplay && ui.bigplay.addEventListener("click", toggle);

  video.addEventListener("play", function () {
    setPlaying(true);
    flashPlayHint(true);
    if (ui.bigplay) ui.bigplay.hidden = true;   // gone for good once started
    disarmAutoplay();                            // no retry needed any more
  });
  video.addEventListener("pause", function () {
    setPlaying(false);
    flashPlayHint(false);
  });
  video.addEventListener("ended", function () { setPlaying(false); reveal(); });
  video.addEventListener("waiting", function () { wrap.classList.add("waiting"); });
  video.addEventListener("playing", function () {
    wrap.classList.remove("waiting", "error");
    show(transcoding ? "Playing (converted with ffmpeg)" : "");
  });
  video.addEventListener("canplay", function () { wrap.classList.remove("waiting"); });

  video.addEventListener("timeupdate", function () {
    var d = duration(), pos = position();
    if (ui.cur) ui.cur.textContent = fmt(pos);
    if (ui.dur && d && isFinite(d)) ui.dur.textContent = fmt(d);
    else if (ui.dur) ui.dur.textContent = "live";
    if (d > 0) {
      var pct = Math.min(100, pos / d * 100);
      if (ui.played) ui.played.style.width = pct + "%";
      if (ui.handle) ui.handle.style.left = pct + "%";
      if (ui.seek) ui.seek.setAttribute("aria-valuenow", String(Math.floor(pos)));
    }
    if (subsOn) renderCue(pos);
  });

  video.addEventListener("progress", function () {
    try {
      var b = video.buffered, d = duration();
      if (b.length && d > 0 && ui.buffered) {
        ui.buffered.style.width = Math.min(100, b.end(b.length - 1) / d * 100) + "%";
      }
    } catch (e) { /* ignore */ }
  });

  video.addEventListener("loadedmetadata", function () {
    var d = duration();
    if (ui.dur) ui.dur.textContent = (d && isFinite(d)) ? fmt(d) : "live";
    if (ui.volume) ui.volume.value = String(video.muted ? 0 : video.volume);
    updateMute();
  });

  /* ---- seeking ------------------------------------------------------- */

  function seekFromEvent(e) {
    var rect = ui.seek.getBoundingClientRect();
    var pct = (e.clientX - rect.left) / rect.width;
    seekTo(pct * duration());
  }

  function seekTo(t) {
    t = Math.max(0, Math.min(duration() - 0.25, t));
    if (transcoding) {
      // the transcode stream cannot be seeked in place: restart from the point
      offset = t;
      loadSource(transcodeUrl + "&start=" + t, true);
      show("Seeking...");
      return;
    }
    video.currentTime = Math.max(0, t - offset);
  }

  if (ui.seek) {
    var dragging = false;
    ui.seek.addEventListener("pointerdown", function (e) {
      dragging = true; ui.seek.setPointerCapture(e.pointerId); seekFromEvent(e);
    });
    ui.seek.addEventListener("pointermove", function (e) { if (dragging) seekFromEvent(e); });
    ui.seek.addEventListener("pointerup", function () { dragging = false; });
  }

  /* ---- volume / speed ------------------------------------------------ */

  if (ui.volume) ui.volume.addEventListener("input", function () {
    video.volume = parseFloat(ui.volume.value);
    video.muted = video.volume === 0;
    updateMute();
  });

  function updateMute() {
    if (!ui.mute) return;
    var off = video.muted || video.volume === 0;
    ui.mute.innerHTML = off ? "&#128263;" : "&#128266;";
    if (ui.volume) ui.volume.value = String(video.muted ? 0 : video.volume);
  }

  ui.mute && ui.mute.addEventListener("click", function () {
    video.muted = !video.muted; updateMute();
  });

  if (ui.speed) ui.speed.addEventListener("change", function () {
    video.playbackRate = parseFloat(ui.speed.value);
  });

  /* ---- subtitles ----------------------------------------------------- */

  function parseTime(value) {
    var m = value.match(/(\d+):(\d{2}):(\d{2})[.,](\d{1,3})/);
    if (!m) return 0;
    return +m[1] * 3600 + +m[2] * 60 + +m[3] + +m[4] / 1000;
  }

  function parseSubtitles(text) {
    var out = [], blocks = text.replace(/\r/g, "").split(/\n\n+/);
    for (var i = 0; i < blocks.length; i++) {
      var lines = blocks[i].split("\n");
      var start = 0;
      while (start < lines.length && !lines[start].match(/-->/)) start++;
      if (start >= lines.length) continue;
      var times = lines[start].split("-->");
      var body = lines.slice(start + 1).join("\n").trim();
      if (!body) continue;
      out.push({ start: parseTime(times[0]), end: parseTime(times[1] || times[0]),
                 text: body.replace(/<[^>]+>/g, "") });
    }
    return out;
  }

  function renderCue(pos) {
    if (!ui.overlay) return;
    var text = "";
    for (var i = 0; i < cues.length; i++) {
      if (pos >= cues[i].start && pos <= cues[i].end) { text = cues[i].text; break; }
    }
    if (ui.overlay.textContent !== text) {
      ui.overlay.textContent = text;
      ui.overlay.hidden = !text;
    }
  }

  function loadSubtitles(url) {
    return fetch(url, { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error("http " + r.status);
      return r.text();
    }).then(function (text) {
      cues = parseSubtitles(text);
      subsOn = cues.length > 0;
      if (ui.cc) {
        ui.cc.classList.toggle("on", subsOn);
        ui.cc.title = subsOn
          ? "Subtitles: " + cues.length + " cues (click to hide)"
          : "No subtitles found";
      }
      wrap.classList.toggle("has-subs", cues.length > 0);
      if (subsOn) show(cues.length + " subtitle cues loaded");
      return cues.length;
    }).catch(function () {
      cues = []; subsOn = false;
      if (ui.cc) ui.cc.classList.remove("on");
      return 0;
    });
  }

  ui.cc && ui.cc.addEventListener("click", function () {
    if (!cues.length) return;
    subsOn = !subsOn;
    ui.cc.classList.toggle("on", subsOn);
    if (!subsOn && ui.overlay) { ui.overlay.textContent = ""; ui.overlay.hidden = true; }
    else renderCue(position());
  });

  if (subsUrl) loadSubtitles(subsUrl);

  /* ---- transcode fallback ------------------------------------------- */

  function loadSource(url, isTranscode) {
    transcoding = !!isTranscode;
    wrap.classList.toggle("transcoding", transcoding);
    video.src = url;
    var attempt = video.play();
    if (attempt && attempt.catch) {
      attempt.catch(function () { armAutoplay(); });
    } else if (video.paused) {
      /* iOS refuses without a gesture and reports nothing: arm from the fact
         that the element stayed paused */
      setTimeout(armAutoplay, 0);
    }
    if (ui.convert) ui.convert.hidden = isTranscode || !transcodeUrl;
  }

  /* Converted videos are prepared server-side: iOS/WKWebView cannot read a
     fragmented stream, so the server writes a normal MP4 (faststart) first. */
  async function prepareConverted() {
    show("Preparing a playable copy, 0%");
    for (var attempt = 0; attempt < 900; attempt++) {
      var info = null;
      try {
        var res = await fetch(transcodeUrl + "&status=1", { cache: "no-store" });
        info = await res.json();
      } catch (err) {
        info = null;
      }
      if (info && info.error) {
        show(info.error);
        return null;
      }
      if (info && info.status === "ready") return transcodeUrl;
      var pct = info && typeof info.progress === "number"
        ? Math.round(info.progress * 100) : 0;
      show("Preparing a playable copy, " + pct + "%");
      await new Promise(function (r) { setTimeout(r, 2000); });
    }
    show("Timed out while preparing the video.");
    return null;
  }

  async function startConvertedPlayback() {
    var ok = await prepareConverted();
    if (ok) {
      transcoding = false;                 // a normal, seekable file now
      wrap.classList.remove("transcoding");
      loadSource(ok, false);
      show("Playing (converted copy)");
      if (ui.convert) ui.convert.hidden = true;
      return;
    }
    // fall back to the original so devices that can play it still do
    loadSource(window.VP_NATIVE_SRC || src, false);
  }

  ui.convert && ui.convert.addEventListener("click", function () {
    if (!transcodeUrl) return;
    wrap.classList.add("waiting");
    show("Preparing a playable copy...");
    startConvertedPlayback();
  });

  video.addEventListener("error", function () {
    wrap.classList.remove("waiting");
    wrap.classList.add("error");
    if (ui.bigplay) ui.bigplay.hidden = true;
    // A converted stream can still fail (ffmpeg missing, exotic input): fall
    // back to the original file so a device that can play it still does.
    if (transcoding && window.VP_NATIVE_SRC && window.VP_NATIVE_SRC !== src) {
      loadSource(window.VP_NATIVE_SRC, false);
      show("Converted playback failed, trying the original file...");
      return;
    }
    if (transcodeUrl && !transcoding) {
      if (ui.convert) ui.convert.hidden = false;
      show("This browser cannot play the file. Try \u201CConvert with ffmpeg\u201D.");
    } else {
      show("This browser cannot play the file.");
    }
  });

  video.addEventListener("loadstart", function () { wrap.classList.add("waiting"); });

  /* Give the player a definite pixel box: iOS/WKWebView refuses to play a
     video whose layout box is sized by percentages inside flex items. The
  /* Fit the player into 80% of the available width and 70% of the available
     height (of the space under the header), so it is never cut off. */
  var WIDTH_FRACTION = 0.8;
  var HEIGHT_FRACTION = 0.7;

  function fitVideo() {
    var parent = wrap.parentElement;
    var prect = parent ? parent.getBoundingClientRect() : null;
    var width = (prect && prect.width) || window.innerWidth;
    var height = (prect && prect.height) || Math.max(120, window.innerHeight - 96);
    wrap.style.width = Math.max(200, Math.round(width * WIDTH_FRACTION)) + "px";
    wrap.style.height = Math.max(120, Math.round(height * HEIGHT_FRACTION)) + "px";
  }

  function refit() {
    if (fitVideo._raf) cancelAnimationFrame(fitVideo._raf);
    fitVideo._raf = requestAnimationFrame(fitVideo);
  }

  fitVideo();
  window.addEventListener("resize", refit);
  window.addEventListener("orientationchange", refit);
  video.addEventListener("loadedmetadata", refit);
  document.addEventListener("fullscreenchange", refit);

  /* Tap / click on the video toggles playback; a double tap on the left or
     right third seeks 10s, and a double tap in the middle goes fullscreen. */
  var leftHint = document.createElement("div");
  leftHint.className = "vp-seek-hint left";
  leftHint.textContent = "\u00AB 10s";
  var rightHint = document.createElement("div");
  rightHint.className = "vp-seek-hint right";
  rightHint.textContent = "10s \u00BB";
  wrap.appendChild(leftHint);
  wrap.appendChild(rightHint);

  function flashHint(el) {
    el.classList.remove("show");
    void el.offsetWidth;               // restart the animation
    el.classList.add("show");
  }

  function seekBy(seconds) {
    var target = position() + seconds;
    seekTo(target);
    flashHint(seconds < 0 ? leftHint : rightHint);
  }

  var tapTimer = null, tapRatio = -1, tapAt = 0;
  var DOUBLE_TAP_MS = 350;

  video.addEventListener("click", function (e) {
    var rect = video.getBoundingClientRect();
    var ratio = (e.clientX - rect.left) / Math.max(1, rect.width);
    var now = Date.now();
    if (tapTimer && Math.abs(ratio - tapRatio) < 0.3 && now - tapAt < DOUBLE_TAP_MS) {
      // second tap: treat as a double tap
      clearTimeout(tapTimer);
      tapTimer = null;
      tapRatio = -1;
      if (ratio < 0.35) seekBy(-10);
      else if (ratio > 0.65) seekBy(10);
      else if (ui.full) ui.full.click();
      return;
    }
    tapRatio = ratio;
    tapAt = now;
    tapTimer = setTimeout(function () {
      tapTimer = null;
      tapRatio = -1;
      toggle();
    }, DOUBLE_TAP_MS);
  });

  if (startConverted && transcodeUrl) {
    wrap.classList.add("waiting");
    startConvertedPlayback();
  } else if (src) {
    /* loadSource also starts playback, which is what opening a video does */
    loadSource(src, false);
    refit();
  }

  /* ---- fullscreen / pip --------------------------------------------- */

  ui.full && ui.full.addEventListener("click", function () {
    if (document.fullscreenElement) {
      document.exitFullscreen();
    } else if (wrap.requestFullscreen) {
      wrap.requestFullscreen();
    } else if (video.webkitEnterFullscreen) {
      video.webkitEnterFullscreen();
    }
  });

  ui.pip && ui.pip.addEventListener("click", function () {
    try {
      if (document.pictureInPictureElement) document.exitPictureInPicture();
      else if (video.requestPictureInPicture) video.requestPictureInPicture();
    } catch (e) { /* not supported */ }
  });

  /* ---- auto-hiding controls ----------------------------------------- */

  function reveal() { wrap.classList.remove("hide-ui"); }

  function scheduleHide() {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(function () {
      if (!video.paused) wrap.classList.add("hide-ui");
    }, 2600);
  }

  wrap.addEventListener("mousemove", function () { reveal(); scheduleHide(); });
  wrap.addEventListener("touchstart", function () { reveal(); scheduleHide(); },
                        { passive: true });
  wrap.addEventListener("mouseleave", function () {
    if (!video.paused) wrap.classList.add("hide-ui");
  });

  /* ---- next / previous video in this folder ---------------------------- */

  /* The server hands the folder's videos in name order; stepping loads the
     next page, which re-probes the file, so a container that needs ffmpeg
     still gets the right source. */
  function videoList() {
    return (window.VP_NAV && window.VP_NAV.videos) || [];
  }

  function stepVideo(delta) {
    var nav = window.VP_NAV;
    var list = videoList();
    if (!nav || list.length < 2) return;
    var i = (nav.index + delta + list.length) % list.length;
    window.location.href = list[i].href;
  }

  ui.prev && ui.prev.addEventListener("click", function () { stepVideo(-1); });
  ui.next && ui.next.addEventListener("click", function () { stepVideo(1); });
  var manyVideos = videoList().length > 1;
  if (ui.prev) ui.prev.hidden = !manyVideos;
  if (ui.next) ui.next.hidden = !manyVideos;

  /* ---- keyboard ------------------------------------------------------ */

  document.addEventListener("keydown", function (e) {
    var t = e.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" ||
              t.tagName === "SELECT" || t.isContentEditable)) return;
    var d = duration();
    switch (e.key) {
      case " ": case "k": e.preventDefault(); toggle(); break;
      case "p": e.preventDefault(); stepVideo(-1); break;
      case "n": e.preventDefault(); stepVideo(1); break;
      case "ArrowLeft": e.preventDefault(); seekTo(position() - 10); break;
      case "ArrowRight": e.preventDefault(); seekTo(position() + 10); break;
      case "j": seekTo(position() - 30); break;
      case "l": seekTo(position() + 30); break;
      case "ArrowUp": e.preventDefault(); video.volume = Math.min(1, video.volume + 0.05); break;
      case "ArrowDown": e.preventDefault(); video.volume = Math.max(0, video.volume - 0.05); break;
      case "m": video.muted = !video.muted; break;
      case "f": ui.full && ui.full.click(); break;
      case "c": ui.cc && ui.cc.click(); break;
      default:
        if (e.key >= "0" && e.key <= "9") seekTo(d * (+e.key / 10));
    }
    if (ui.volume) ui.volume.value = String(video.muted ? 0 : video.volume);
    updateMute();
  });

  setPlaying(video.paused === false);
})();
