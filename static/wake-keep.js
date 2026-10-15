/* myFTP keep the screen awake while a download runs.

   Zipping a whole folder takes minutes, and a phone set down on a desk dims
   its screen long before that: the user comes back to a locked phone and a
   download whose progress they cannot see. The screen is therefore asked to
   stay awake for exactly as long as the app is watching a download, and
   released the moment that is over.

   The Screen Wake Lock API is the right way to do it, but it exists only in a
   secure context - and this server is reached over plain http from every phone
   it is built for, where the API is not there at all. So: the API wherever a
   browser offers it (https, localhost) and a silent one-pixel looping video
   everywhere else, because a screen with a video playing on it does not dim,
   on iOS and on Android alike. */
(function () {
  "use strict";

  /* one black frame, muted, looping, shown nowhere: static/keep-awake.mp4.
     Only ever created where the Wake Lock API is missing. */
  var AWAKE_VIDEO = "/__static__/keep-awake.mp4";
  var lock = null;        // the Wake Lock sentinel, where a browser gave one
  var video = null;       // the muted clip, where none is to be had
  var wanted = false;     // something is asking the screen to stay awake
  var asking = false;     // a request is outstanding: the answer is not back

  function stopVideo() {
    if (!video) return;
    video.pause();
    video.remove();
    video = null;
  }

  function playVideo() {
    if (video) return;
    video = document.createElement("video");
    video.className = "dl-keep-awake";
    video.src = AWAKE_VIDEO;
    video.muted = true;                       // a muted clip needs no gesture
    video.loop = true;
    video.setAttribute("playsinline", "");    // iOS must not open it
    video.setAttribute("aria-hidden", "true");
    document.body.appendChild(video);
    /* a browser that refuses the autoplay leaves nothing to fall back to, so
       the clip is dropped rather than left silently doing nothing */
    var started = video.play();
    if (started && started.catch) started.catch(stop);
  }

  /* the screen is free to dim again: whatever is holding it is let go */
  function stop() {
    if (lock) {
      try { lock.release(); } catch (err) {}
      lock = null;
    }
    if (video) {
      video.pause();
      video.remove();
      video = null;
    }
  }

  function askLock() {
    /* the answer comes back as a promise, so a second ask while the first is
       still out there would hold two locks and only ever release one */
    if (asking) return;
    asking = true;
    navigator.wakeLock.request("display").then(function (sentinel) {
      asking = false;
      /* the download may have finished while the browser was answering: a
         lock nobody wants any more is let go the moment it lands */
      if (!wanted) {
        try { sentinel.release(); } catch (err) {}
        return;
      }
      lock = sentinel;
      /* the browser drops a lock on its own (battery saver, another app
         taking the screen): forget it, so the next visible page asks again */
      sentinel.addEventListener("release", function () { lock = null; });
    }).catch(function () {
      asking = false;
      /* no lock to hold - a hidden page cannot have one - and a muted clip is
         no substitute there either, so nothing more is tried */
    });
  }

  /* A lock lives only while the page is visible, and a download outlives the
     tab being put away: when the user comes back, the lock is asked for again
     for as long as the app still wants the screen. */
  function onVisible() {
    if (!wanted || document.visibilityState !== "visible") return;
    if ((lock && !lock.released) || asking) return;
    lock = null;
    askLock();
  }
  document.addEventListener("visibilitychange", onVisible);

  window.MYFTP.keepAwake = function (on) {
    wanted = !!on;
    if (!wanted) return stop();
    if (lock || video || asking) return;
    if (navigator.wakeLock) askLock();
    else playVideo();
  };
})();
