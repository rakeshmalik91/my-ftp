/* myFTP music folder inference, cached in the browser.

   "Is this folder a music folder (and does it hold cover art)?" needs a walk
   of the whole subtree, which is too slow to do while the listing renders.
   The answer comes from ?infer=1 and is kept in localStorage with an expiry,
   so the walk happens once per folder per hour instead of on every view - and
   the buttons appear straight away on the next visit. */
(function () {
  "use strict";

  var KEY = "myftp.infer.";
  var TTL = 60 * 60 * 1000;                 // one hour
  var actions = document.getElementById("header-actions");
  if (!actions) return;
  /* only a folder listing has tiles to play: the home page lists the served
     folders themselves, and file pages have a viewer instead */
  var grid = document.querySelector(".grid");
  if (!grid || grid.classList.contains("homegrid")) return;

  var rel = decodeURIComponent(
      location.pathname.replace(/^\/+/, "").replace(/\/+$/, ""));
  if (!rel) return;

  function read() {
    try {
      var raw = localStorage.getItem(KEY + rel);
      if (!raw) return null;
      var data = JSON.parse(raw);
      if (!data || typeof data.music !== "boolean") return null;
      return Date.now() - (data.t || 0) > TTL ? null : data;
    } catch (err) {
      return null;
    }
  }

  function write(music) {
    try {
      localStorage.setItem(KEY + rel, JSON.stringify({t: Date.now(),
                                                      music: music}));
    } catch (err) {}
  }

  function apply(music) {
    document.body.setAttribute("data-music", music ? "1" : "0");
    if (!music || document.getElementById("play-all-btn")) return;
    var all = document.createElement("a");
    all.className = "btn";
    all.id = "play-all-btn";
    all.href = "?play=1";
    all.title = "Play every audio file in this folder, in order";
    all.textContent = "\u25B6\uFE0F Play All";
    var shuf = document.createElement("a");
    shuf.className = "btn";
    shuf.id = "play-shuffle-btn";
    shuf.href = "?play=1&shuffle=1";
    shuf.title = "Play every audio file in this folder, shuffled";
    shuf.textContent = "\u{1F500} Shuffle and Play";
    // next to the folder Download button, where they were before
    var zip = actions.querySelector('a[href="?zip=1"]');
    actions.insertBefore(all, zip ? zip.nextSibling : actions.firstChild);
    actions.insertBefore(shuf, all.nextSibling);
  }

  var cached = read();
  if (cached) {
    apply(cached.music);
    return;
  }
  var url = location.pathname
    + (location.search ? location.search + "&" : "?") + "infer=1";
  fetch(url).then(function (res) {
    return res.ok ? res.json() : null;
  }).then(function (data) {
    if (!data || typeof data.music !== "boolean") return;
    write(data.music);
    apply(data.music);
  }).catch(function () {});
})();
