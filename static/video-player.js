/* myFTP custom video player: own controls, SRT/VTT subtitles, and an ffmpeg
   transcode fallback for containers browsers cannot decode (mkv, mov, avi...).
   The page sets window.VP_SRC / window.VP_SUBS / window.VP_TRANSCODE /
   window.VP_NATIVE_SRC / window.VP_CONVERTED / window.VP_NAV.

   Single-page view component: mount() wires a freshly swapped <video>, the
   document listeners are bound once and no-op while it is not the active view,
   and unmount() stops and detaches the element so a later hop is silent. */
(function () {
  "use strict";

  var mounted = false;
  var closed = false;      // set the moment a hop starts, cleared on mount
  var video, wrap;
  var ui = {};
  var subsUrl, transcodeUrl, src, nativeSrc, startConverted;
  var cues = [], subsOn = false, transcoding = false, offset = 0, hideTimer = null;
  var leftHint = null, rightHint = null;
  var tapTimer = null, tapRatio = -1, tapAt = 0;
  var unlock = null;
  var hadMetadata = false, lastSeekAt = 0, seekRetries = 0, pendingResume = null;
  var seeking = false, retryTimer = 0, stallTimer = 0, converting = false;

  /* The player is a fixed 80% of the *visible* screen. On a phone that area
     shrinks as toolbars appear, and dvh units do not track it live, so the box
     is measured from window.visualViewport (falling back to the window) and
     re-measured as that changes - otherwise it spills under or past the
     browser chrome. */
  function fitVideo() {
    if (!mounted || !wrap) return;
    if (document.fullscreenElement || document.webkitFullscreenElement) {
      wrap.style.width = "";
      wrap.style.height = "";
      return;
    }
    var vv = window.visualViewport;
    var vw = vv ? vv.width : window.innerWidth;
    var vh = vv ? (vv.height + (vv.offsetTop || 0)) : window.innerHeight;
    wrap.style.width = Math.max(240, Math.floor(vw * 0.8)) + "px";
    wrap.style.height = Math.max(140, Math.floor(vh * 0.8)) + "px";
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
    if (ui.play) ui.play.innerHTML = window.svgIcon ? window.svgIcon(playing ? "pause" : "play") : "";
    if (playing) scheduleHide(); else reveal();
  }

  function flashPlayHint(playing) {
    var hint = document.getElementById("vp-playhint");
    if (!hint) return;
    hint.innerHTML = window.svgIcon ? window.svgIcon(playing ? "play" : "pause") : "";
    hint.classList.remove("show");
    void hint.offsetWidth;               // restart the animation
    hint.classList.add("show");
  }

  function toggle() {
    if (video.paused) {
      var p = video.play();
      if (p && p.catch) p.catch(function () {});
      flashPlayHint(true);
    } else {
      video.pause();
      flashPlayHint(false);
    }
  }

  function seekPctFromEvent(e) {
    var rect = ui.seek.getBoundingClientRect();
    return Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
  }
  function previewSeek(e) {
    var pct = seekPctFromEvent(e);
    var d = duration();
    if (ui.played) ui.played.style.width = (pct * 100) + "%";
    if (ui.handle) ui.handle.style.left = (pct * 100) + "%";
    if (ui.cur && d > 0) ui.cur.textContent = fmt(pct * d);
  }
  function seekFromEvent(e) {
    seekTo(seekPctFromEvent(e) * duration());
  }
  function seekTo(t) {
    t = Math.max(0, Math.min(duration() - 0.25, t));
    lastSeekAt = t;
    if (retryTimer) { clearTimeout(retryTimer); retryTimer = 0; }
    if (stallTimer) { clearTimeout(stallTimer); stallTimer = 0; }
    if (transcoding) {
      // the transcode stream cannot be seeked in place: restart from the point
      offset = t;
      loadSource(transcodeUrl + "&start=" + t, true);
      show("Seeking...");
      return;
    }
    video.currentTime = Math.max(0, t - offset);
  }

  function updateMute() {
    if (!ui.mute) return;
    var off = video.muted || video.volume === 0;
    ui.mute.innerHTML = window.svgIcon ? window.svgIcon(off ? "volume-off" : "volume") : "";
    if (ui.volume) ui.volume.value = String(video.muted ? 0 : video.volume);
  }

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

  /* ---- transcode fallback ------------------------------------------- */

  function loadSource(url, isTranscode) {
    src = url;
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
  }

  /* Converted videos are prepared server-side: iOS/WKWebView cannot read a
     fragmented stream, so the server writes a normal MP4 (faststart) first. */
  async function prepareConverted() {
    show("Preparing a playable copy, 0%");
    for (var attempt = 0; attempt < 900; attempt++) {
      /* a navigation away makes the whole wait pointless: polling the
         conversion then only holds a connection for nothing */
      if (closed) return null;
      var info = null;
      try {
        var res = await fetch(transcodeUrl + "&status=1", { cache: "no-store" });
        info = await res.json();
      } catch (err) {
        info = null;
      }
      if (closed) return null;
      if (info && info.error) {
        show(info.error);
        return null;
      }
      if (info && info.status === "ready") return transcodeUrl;
      var pct = info && typeof info.progress === "number"
        ? Math.round(info.progress * 100) : 0;
      show("Preparing a playable copy, " + pct + "%");
      await new Promise(function (r) { setTimeout(r, 500); });
    }
    show("Timed out while preparing the video.");
    return null;
  }

  async function startConvertedPlayback(resumeAt) {
    if (converting) return;
    converting = true;
    if (typeof resumeAt === "number") pendingResume = resumeAt;
    var ok = await prepareConverted();
    converting = false;
    if (closed) return;                     // the page is gone by now
    if (ok) {
      transcoding = false;                 // a normal, seekable file now
      wrap.classList.remove("transcoding", "error");
      loadSource(ok, false);
      show("Playing (converted copy)");
      return;
    }
    pendingResume = null;
    // fall back to the original so devices that can play it still do
    loadSource(nativeSrc || src, false);
  }

  /* ---- controls / fit ------------------------------------------------ */

  function reveal() { if (wrap) wrap.classList.remove("hide-ui"); }
  function scheduleHide() {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(function () {
      if (!video || !video.paused) wrap.classList.add("hide-ui");
    }, 2600);
  }

  function seekBy(seconds) {
    var target = position() + seconds;
    seekTo(target);
    flashHint(seconds < 0 ? leftHint : rightHint);
  }
  function flashHint(el) {
    if (!el) return;
    el.classList.remove("show");
    void el.offsetWidth;               // restart the animation
    el.classList.add("show");
  }

  /* The videos of this folder, as the listing showed them: a folder filtered
     by search keeps that filter, so the arrows step through the matches the
     search left behind, the way the listing's own name match does. */
  function videoList() {
    var list = (window.VP_NAV && window.VP_NAV.videos) || [];
    var term = "";
    try {
      term = (new URLSearchParams(location.search).get("q") || "").trim();
    } catch (err) { return list; }
    if (!term) return list;
    var needle = term.toLowerCase();
    var kept = list.filter(function (v) {
      return (v.name || "").toLowerCase().indexOf(needle) !== -1;
    });
    return kept.length ? kept : list;
  }

  /* the file being played, by name: what the arrows count from */
  function currentVideoName() {
    var src = (window.VP_SRC || "").split("?")[0];
    var name = src.split("/").pop();
    try { return decodeURIComponent(name); } catch (err) { return name; }
  }

  /* the next / previous video of the filtered folder */
  function stepVideo(delta) {
    var list = videoList();
    if (list.length < 2) return;
    var name = currentVideoName();
    var at = -1;
    for (var i = 0; i < list.length; i++) {
      if (list[i].name === name) { at = i; break; }
    }
    if (at === -1) return;
    window.MYFTP.navigate(
      list[(at + delta + list.length) % list.length].href, { push: true });
  }

  /* ---- mount / unmount ------------------------------------------------ */

  function mount() {
    video = document.getElementById("vp-video");
    wrap = document.getElementById("vplayer");
    if (!video || !wrap) { mounted = false; return; }
    mounted = true;
    closed = false;                     // this page is the current one again

    subsUrl = window.VP_SUBS || null;
    transcodeUrl = window.VP_TRANSCODE || null;
    nativeSrc = window.VP_NATIVE_SRC || null;
    src = window.VP_SRC;
    startConverted = !!window.VP_CONVERTED;
    cues = []; subsOn = false; offset = 0;
    tapTimer = null; tapRatio = -1; tapAt = 0;
    hadMetadata = false; lastSeekAt = 0; seekRetries = 0; pendingResume = null;
    seeking = false; converting = false;
    if (retryTimer) { clearTimeout(retryTimer); retryTimer = 0; }
    if (stallTimer) { clearTimeout(stallTimer); stallTimer = 0; }

    ui = {
      play: document.getElementById("vp-play"),
      back10: document.getElementById("vp-back10"),
      fwd10: document.getElementById("vp-fwd10"),
      prev: document.getElementById("vp-prev"),
      next: document.getElementById("vp-next"),
      arrowPrev: document.getElementById("vp-arrow-prev"),
      arrowNext: document.getElementById("vp-arrow-next"),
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
      status: document.getElementById("vp-status"),
      spinner: document.getElementById("vp-spinner"),
      overlay: document.getElementById("vp-subs-overlay"),
      bigplay: document.getElementById("vp-bigplay")
    };

    if (startConverted) {
      transcoding = true;
      wrap.classList.add("transcoding");
      show("Converting with ffmpeg, please wait...");
    } else {
      transcoding = false;
      wrap.classList.remove("transcoding", "error", "waiting");
    }

    ui.play && (ui.play.onclick = toggle);
    ui.bigplay && (ui.bigplay.onclick = toggle);
    ui.back10 && (ui.back10.onclick = function () { seekBy(-10); });
    ui.fwd10 && (ui.fwd10.onclick = function () { seekBy(10); });

    video.onplay = function () {
      setPlaying(true);
      if (ui.bigplay) ui.bigplay.hidden = true;
      disarmAutoplay();
    };
    video.onpause = function () {
      setPlaying(false);
    };
    video.onended = function () { setPlaying(false); reveal(); };
    video.onwaiting = function () { wrap.classList.add("waiting"); };
    video.onplaying = function () {
      seekRetries = 0;
      if (stallTimer) { clearTimeout(stallTimer); stallTimer = 0; }
      wrap.classList.remove("waiting", "error");
      show(transcoding ? "Playing (converted with ffmpeg)" : "");
    };
    video.oncanplay = function () {
      seekRetries = 0;
      if (stallTimer) { clearTimeout(stallTimer); stallTimer = 0; }
      wrap.classList.remove("waiting");
      if (ui.status && ui.status.textContent === "Buffering...") show("");
    };
    video.onseeked = function () {
      if (stallTimer) { clearTimeout(stallTimer); stallTimer = 0; }
      wrap.classList.remove("waiting");
      if (ui.status && ui.status.textContent === "Buffering...") show("");
    };
    video.ontimeupdate = function () {
      if (seeking || pendingResume !== null) return;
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
    };
    video.onprogress = function () {
      try {
        var b = video.buffered, d = duration();
        if (b.length && d > 0 && ui.buffered) {
          ui.buffered.style.width = Math.min(100, b.end(b.length - 1) / d * 100) + "%";
        }
      } catch (e) { /* ignore */ }
    };
    video.onloadedmetadata = function () {
      hadMetadata = true;
      var d = duration();
      if (ui.dur) ui.dur.textContent = (d && isFinite(d)) ? fmt(d) : "live";
      if (ui.volume) ui.volume.value = String(video.muted ? 0 : video.volume);
      updateMute();
      if (pendingResume !== null) {
        var resumeAt = pendingResume;
        pendingResume = null;
        video.currentTime = Math.max(0, resumeAt - offset);
        var attempt = video.play();
        if (attempt && attempt.catch) attempt.catch(function () {});
      }
    };
    video.onerror = function () {
      wrap.classList.remove("waiting");
      if (ui.bigplay) ui.bigplay.hidden = true;
      // A converted stream can still fail (ffmpeg missing, exotic input):
      // fall back to the original file so a device that can play it does.
      if (transcoding && nativeSrc && nativeSrc !== src) {
        wrap.classList.add("error");
        loadSource(nativeSrc, false);
        show("Converted playback failed, trying the original file...");
        return;
      }
      var code = video.error ? video.error.code : 0;
      var detail = video.error && video.error.message ? video.error.message : "";
      if (hadMetadata && seekRetries < 1 && (code === 2 || code === 3)) {
        seekRetries += 1;
        var baseAt = lastSeekAt || position();
        // On a decode error at an unbuffered seek point (e.g. misaligned audio
        // packet), nudge forward past the bad frame so the next keyframe decodes.
        var targetAt = code === 3
          ? Math.min(Math.max(0, duration() - 0.5), baseAt + 5)
          : baseAt;
        lastSeekAt = targetAt;
        pendingResume = targetAt;
        wrap.classList.remove("error");
        wrap.classList.add("waiting");
        show("Buffering...");
        if (retryTimer) clearTimeout(retryTimer);
        if (stallTimer) clearTimeout(stallTimer);
        retryTimer = setTimeout(function () {
          retryTimer = 0;
          if (!mounted || closed || !video) return;
          video.src = src;
          video.load();
          stallTimer = setTimeout(function () {
            stallTimer = 0;
            if (!mounted || closed || !video) return;
            if (code === 3 && transcodeUrl && !transcoding) {
              startConvertedPlayback(baseAt);
            } else {
              wrap.classList.remove("waiting");
              wrap.classList.add("error");
              show("Buffering timed out while seeking.");
            }
          }, 2000);
        }, 400);
        return;
      }
      if (hadMetadata && code === 3 && transcodeUrl && !transcoding) {
        wrap.classList.remove("error");
        wrap.classList.add("waiting");
        startConvertedPlayback(lastSeekAt || position());
        return;
      }
      wrap.classList.add("error");
      if (code === 2) {
        show("Network error while loading video.");
      } else if (code === 3) {
        show("Decode error" + (detail ? ": " + detail : " while playing video."));
      } else {
        show("This browser cannot play the file.");
      }
    };
    video.onloadstart = function () { wrap.classList.add("waiting"); };
    video.onclick = onVideoClick;

    if (ui.seek) {
      ui.seek.onpointerdown = function (e) {
        seeking = true;
        if (ui.seek.setPointerCapture) ui.seek.setPointerCapture(e.pointerId);
        previewSeek(e);
      };
      ui.seek.onpointermove = function (e) { if (seeking) previewSeek(e); };
      ui.seek.onpointerup = function (e) {
        if (!seeking) return;
        seeking = false;
        seekFromEvent(e);
      };
      ui.seek.onpointercancel = function () { seeking = false; };
    }
    if (ui.volume) ui.volume.oninput = function () {
      video.volume = parseFloat(ui.volume.value);
      video.muted = video.volume === 0;
      updateMute();
    };
    ui.mute && (ui.mute.onclick = function () {
      video.muted = !video.muted; updateMute();
    });
    if (ui.speed) ui.speed.onchange = function () {
      video.playbackRate = parseFloat(ui.speed.value);
      if (ui.speed.blur) ui.speed.blur();
    };
    ui.cc && (ui.cc.onclick = function () {
      if (!cues.length) return;
      subsOn = !subsOn;
      ui.cc.classList.toggle("on", subsOn);
      if (!subsOn && ui.overlay) { ui.overlay.textContent = ""; ui.overlay.hidden = true; }
      else renderCue(position());
    });

    if (subsUrl) loadSubtitles(subsUrl);

    /* Tap / click toggles playback; a double tap on the left or right third
       seeks 10s, and a double tap in the middle goes fullscreen. */
    leftHint = document.createElement("div");
    leftHint.className = "vp-seek-hint left";
    leftHint.textContent = "\u00AB 10s";
    rightHint = document.createElement("div");
    rightHint.className = "vp-seek-hint right";
    rightHint.textContent = "10s \u00BB";
    wrap.appendChild(leftHint);
    wrap.appendChild(rightHint);

    var DOUBLE_TAP_MS = 350;
    function onVideoClick(e) {
      var rect = video.getBoundingClientRect();
      var ratio = (e.clientX - rect.left) / Math.max(1, rect.width);
      var now = Date.now();
      if (tapTimer && Math.abs(ratio - tapRatio) < 0.3 && now - tapAt < DOUBLE_TAP_MS) {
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
    }

    ui.full && (ui.full.onclick = function () {
      if (document.fullscreenElement) {
        document.exitFullscreen();
      } else if (wrap.requestFullscreen) {
        wrap.requestFullscreen();
      } else if (video.webkitEnterFullscreen) {
        video.webkitEnterFullscreen();
      }
    });
    ui.pip && (ui.pip.onclick = function () {
      try {
        if (document.pictureInPictureElement) document.exitPictureInPicture();
        else if (video.requestPictureInPicture) video.requestPictureInPicture();
      } catch (e) { /* not supported */ }
    });
    ui.prev && (ui.prev.onclick = function () { stepVideo(-1); });
    ui.next && (ui.next.onclick = function () { stepVideo(1); });
    var manyVideos = videoList().length > 1;
    [ui.prev, ui.arrowPrev].forEach(function (btn) {
      if (!btn) return;
      btn.onclick = function () { stepVideo(-1); };
      btn.hidden = !manyVideos;
    });
    [ui.next, ui.arrowNext].forEach(function (btn) {
      if (!btn) return;
      btn.onclick = function () { stepVideo(1); };
      btn.hidden = !manyVideos;
    });

    wrap.onmousemove = function () { reveal(); scheduleHide(); };
    wrap.ontouchstart = function () { reveal(); scheduleHide(); };
    wrap.onmouseleave = function () {
      if (!video.paused) wrap.classList.add("hide-ui");
    };

    setPlaying(video.paused === false);

    if (startConverted && transcodeUrl) {
      wrap.classList.add("waiting");
      startConvertedPlayback();
    } else if (src) {
      /* loadSource also starts playback, which is what opening a video does */
      loadSource(src, false);
    }
    fitVideo();
  }

  function unmount() {
    mounted = false;
    disarmAutoplay();
    clearTimeout(hideTimer);
    if (retryTimer) { clearTimeout(retryTimer); retryTimer = 0; }
    if (stallTimer) { clearTimeout(stallTimer); stallTimer = 0; }
    pendingResume = null;
    seeking = false;
    converting = false;
    if (tapTimer) { clearTimeout(tapTimer); tapTimer = null; }
    if (leftHint && leftHint.parentNode) leftHint.parentNode.removeChild(leftHint);
    if (rightHint && rightHint.parentNode) rightHint.parentNode.removeChild(rightHint);
    if (video) {
      video.onplay = video.onpause = video.onended = video.onwaiting = null;
      video.onplaying = video.oncanplay = video.onseeked = video.ontimeupdate = null;
      video.onprogress = video.onloadedmetadata = video.onerror = null;
      video.onloadstart = video.onclick = null;
      try { video.pause(); } catch (e) {}
      video.removeAttribute("src");
      try { video.load(); } catch (e) {}
    }
    leftHint = rightHint = video = wrap = null;
    ui = {};
    cues = []; subsOn = false;
  }

  /* ---- global listeners, registered once ----------------------------- */

  document.addEventListener("keydown", function (e) {
    if (!mounted || !video) return;
    var t = e.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA"
              || t.tagName === "SELECT" || t.isContentEditable)) return;
    var d = duration();
    switch (e.key) {
      case " ": case "k": e.preventDefault(); toggle(); break;
      case "p": e.preventDefault(); stepVideo(-1); break;
      case "n": e.preventDefault(); stepVideo(1); break;
      case "ArrowLeft": e.preventDefault(); seekBy(-10); break;
      case "ArrowRight": e.preventDefault(); seekBy(10); break;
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

  /* the player's box is a fixed 80% of the screen; re-measure it when the
     visible area changes - window resize and a phone's dynamic toolbars */
  window.addEventListener("resize", function () { if (mounted) fitVideo(); });
  document.addEventListener("fullscreenchange", function () { if (mounted) fitVideo(); });
  document.addEventListener("webkitfullscreenchange", function () { if (mounted) fitVideo(); });
  if (window.visualViewport && window.visualViewport.addEventListener) {
    window.visualViewport.addEventListener("resize", function () {
      if (mounted) fitVideo();
    });
  }

  window.MYFTP.registerView("video", { mount: mount, unmount: unmount });

  /* A navigation makes a conversion wait pointless: the poll stops the moment
     a hop starts, before the navigation's own fetch, so it cannot hold a
     connection that fetch needs. */
  if (window.MYFTP.onHopStart) {
    window.MYFTP.onHopStart(function () { closed = true; });
  }
})();
