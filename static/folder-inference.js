/* myFTP folder inference, cached in the browser.

   "What kind of folder is this - music, images, neither - and does it hold
   cover art?" needs a walk of the whole subtree, which is too slow to do
   while the listing renders. The answer comes from ?infer=1 and is kept in
   localStorage with an expiry, so the walk happens once per folder per hour
   instead of on every view - and the buttons, the grouping and the
   thumbnails appear straight away on the next visit.

   It runs once when a folder page loads, and the single-page router calls
   window.FolderInference.run() again after it swaps in a new folder. */
(function () {
  "use strict";

  var KEY = "myftp.infer.";
  var MODE_KEY = "myftp.tiles";        // auto | thumbnail | small
  var TTL = 60 * 60 * 1000;            // one hour

  /* The tile view the user chose: thumbnails for image folders (auto), or
     thumbnails everywhere (thumbnail), or small icons everywhere (small).
     Kept in localStorage so it survives a reload and is read before the
     first paint of every folder. */
  function thumbMode() {
    try {
      var mode = localStorage.getItem(MODE_KEY);
    } catch (err) {
      return "auto";
    }
    if (mode === "auto" || mode === "thumbnail" || mode === "small") {
      return mode;
    }
    return "auto";
  }

  /* Thumbnails still in flight, and the folder walk behind them. Both are
     dropped when a navigation starts: see stopWork. */
  var thumbJobs = [];
  var thumbsStopped = false;
  var inferAbort = null;

  /* A navigation makes every request of the outgoing page dead weight, and it
     is worse than wasted: with the browser's per-host connection cap, a folder
     of raw images holds every connection while it converts, so the navigation
     fetch queues behind it and clicking a folder or a crumb does nothing.
     Killing the work frees the connections, and the browser drops an in-flight
     image request the moment its src is taken away. */
  function stopWork() {
    thumbsStopped = true;
    thumbJobs.forEach(function (job) {
      if (job.done) return;                  // its pixels already arrived
      job.art.onload = job.art.onerror = null;
      job.art.src = "";                     // aborts the request in flight
    });
    thumbJobs = [];
    if (inferAbort) { inferAbort.abort(); inferAbort = null; }
  }

  /* Undo the thumbnail squares: back to the small icon tiles the server
     rendered. Used when the user picks small icons, and before re-applying
     a different mode, so tiles are never doubled up. */
  function clearThumbs() {
    var host = document.querySelector(".groups");
    if (!host) return;
    Array.prototype.forEach.call(
      host.querySelectorAll(".grid"), function (g) {
        g.classList.remove("thumbgrid");
      });
    Array.prototype.forEach.call(
      host.querySelectorAll(".tile.thumb"), function (tile) {
        tile.classList.remove("thumb", "folder", "pending");
        var art = tile.querySelector("img.thumb");
        if (art) art.remove();
        var badge = tile.querySelector(".vbadge");
        if (badge) badge.remove();
      });
    host.removeAttribute("data-thumbs");
  }

  /* An image folder reads better as a contact sheet than as rows, so every
     tile becomes the same square: pictures show the image, folders show their
     icon enlarged, videos show a frame - nothing mixes small icons with large
     thumbnails. The server scales any image, raw ones included, to a small
     size and pulls a frame for videos, so the tile only has to ask. */
  function makeThumbs() {
    /* small icons everywhere: strip any thumbnails and stop */
    if (thumbMode() === "small") { clearThumbs(); return; }
    var host = document.querySelector(".groups");
    if (!host) return;
    Array.prototype.forEach.call(host.querySelectorAll(".grid"), function (g) {
      g.classList.add("thumbgrid");
    });
    var jobs = [];
    Array.prototype.forEach.call(host.querySelectorAll(".tile"), function (tile) {
      tile.classList.add("thumb");
      if (tile.getAttribute("data-dir") === "1") {
        tile.classList.add("folder");      // same square, just the icon
        return;
      }
      var href = tile.getAttribute("href") || "";
      var kind = tile.getAttribute("data-kind");
      /* only images and videos have server-rendered thumbnails; sidecars
         and other files keep the same square card with their icon instead
         of triggering 400 errors on ?raw=1&thumb=1 */
      if (kind !== "image" && kind !== "video") {
        return;
      }
      /* each square is fitted to a fixed box: served whole if already small,
         capped otherwise, never a hazy percentage of a real photo. A video's
         square is one frame the server grabs with ffmpeg. */
      var src = href + (href.indexOf("?") === -1 ? "?" : "&")
        + (kind === "video" ? "raw=1&frame=1" : "raw=1&thumb=1");
      var art = document.createElement("img");
      art.className = "thumb";
      art.alt = "";
      art.decoding = "async";
      art.draggable = false;
      art.hidden = true;                   // shown once its pixels arrive
      var ticon = tile.querySelector(".ticon");
      tile.insertBefore(art, ticon);
      tile.classList.add("pending");
      jobs.push({ art: art, src: src, tile: tile });
      /* a play badge over the frame tells a video apart from a picture at a
         glance, which one still frame on its own does not */
      if (kind === "video") {
        var badge = document.createElement("span");
        badge.className = "vbadge";
        badge.setAttribute("aria-hidden", "true");
        badge.innerHTML = window.svgIcon ? window.svgIcon("play") : "";
        tile.appendChild(badge);
      }
    });
     /* Load the thumbnails a few at a time. A folder of hundreds of images
        used to open as many connections as there are tiles, which, with the
        browser's per-host connection cap, starved the app's own navigation
        fetch (clicking a folder or a crumb did nothing). A handful at a time
        bounds how many run together and starts the next once this one is
        done: the listing still fills in steadily, while the connections the
        rest of the app asks for - a hop, a duration probe, a details fetch -
        stay free instead of queueing behind a whole folder's thumbnails. */
     var BATCH = 4, at = 0;
     host.setAttribute("data-thumbs", "loading");
     function loadBatch() {
       if (thumbsStopped) return;          // navigated away: nothing to load
       if (at >= jobs.length) {
         host.removeAttribute("data-thumbs");
         var leftover = host.querySelectorAll(".tile.pending");
         for (var i = 0; i < leftover.length; i++)
           leftover[i].classList.remove("pending");
         thumbJobs = [];
         return;
       }
       var end = Math.min(at + BATCH, jobs.length);
       var remaining = end - at;
       var start = at;
       at = end;                         // advance; the next batch waits below
       for (var k = start; k < end; k++) {
         (function (job) {
           thumbJobs.push(job);
           job.done = false;
           job.art.onload = function () {
             if (thumbsStopped) return;
             job.done = true;
             job.art.hidden = false;
             job.tile.classList.remove("pending");
             if (--remaining === 0) loadBatch();
           };
           job.art.onerror = function () {
             if (thumbsStopped) return;
             job.done = true;
             job.art.hidden = true;
             job.tile.classList.remove("pending");
             if (--remaining === 0) loadBatch();
           };
           job.art.src = job.src;
         }(jobs[k]));
       }
     }
    loadBatch();
    document.dispatchEvent(new CustomEvent("folder-thumbed"));
  }

  function run() {
    /* a fresh page starts its own background work: a hop that arrived while
       this one was loading killed the previous page's, not this one's */
    thumbsStopped = false;
    thumbJobs = [];
    /* the page carries the version of the rules that produced its answers;
       a cached verdict from different rules is refetched, not trusted */
    var rules = (document.body.getAttribute("data-infer-version") || "") + "";
    var actions = document.getElementById("header-actions");
    var quick = document.getElementById("header-quick");
    if (!actions || !quick) return;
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
        if (!data || typeof data.music !== "boolean"
            || typeof data.image !== "boolean") return null;
        if (String(data.v) !== rules) return null;
        return Date.now() - (data.t || 0) > TTL ? null : data;
      } catch (err) {
        return null;
      }
    }

    function write(data) {
      try {
        var entry = {v: data.v, music: !!data.music, image: !!data.image,
                     t: Date.now()};
        localStorage.setItem(KEY + rel, JSON.stringify(entry));
      } catch (err) {}
    }

    function apply(data) {
    var music = !!(data && data.music);
    document.body.setAttribute("data-music", music ? "1" : "0");
    document.body.setAttribute("data-image", data && data.image ? "1" : "0");
    /* auto: image folders only; thumbnail: every folder; small: none */
    var mode = thumbMode();
    var want = mode === "thumbnail"
      || (mode === "auto" && data && data.image);
    if (want) makeThumbs();
    var hasQuery = !!(new URLSearchParams(location.search).get("q") || "").trim();
    if (music && !hasQuery) groupMusic();
    if (!music || document.getElementById("play-all-btn")) return;
    var all = document.createElement("a");
    all.className = "btn";
    all.id = "play-all-btn";
    all.href = "?play=1";
    all.title = "Play every audio file in this folder, in order";
    all.innerHTML = (window.svgIcon ? '<span class="mi">' + window.svgIcon("play") + '</span>' : "") + "Play All";
    var shuf = document.createElement("a");
    shuf.className = "btn";
    shuf.id = "play-shuffle-btn";
    shuf.href = "?play=1&shuffle=1";
    shuf.title = "Play every audio file in this folder, shuffled";
    shuf.innerHTML = (window.svgIcon ? '<span class="mi">' + window.svgIcon("shuffle") + '</span>' : "") + "Shuffle and Play";
    /* Play All and Shuffle and Play stay in the header itself, to the left of
       the search box; everything else is in the hamburger menu */
    var box = document.getElementById("folder-search");
    quick.insertBefore(all, box);
    quick.insertBefore(shuf, box);
  }

  /* A music folder is more useful grouped by what things are than by date:
     Folders, Music, Other files. The tiles are simply moved, so the listing
     keeps its sort order inside each group. */
  var GROUP_ORDER = ["Folders", "Music", "Other Files"];
  var GROUP_KEY = "myftp.groups";

  function groupMusic() {
    var host = document.querySelector(".groups");
    if (!host) return;
    var buckets = {"Folders": [], "Music": [], "Other Files": []};
    Array.prototype.slice.call(
      document.querySelectorAll(".tile")).forEach(function (tile) {
      if (tile.getAttribute("data-dir") === "1") {
        buckets["Folders"].push(tile);
      } else if (tile.getAttribute("data-kind") === "audio") {
        buckets["Music"].push(tile);
      } else {
        buckets["Other Files"].push(tile);
      }
    });
    while (host.firstChild) host.removeChild(host.firstChild);
    var hidden = [];
    try {
      hidden = JSON.parse(localStorage.getItem(GROUP_KEY) || "[]");
    } catch (err) {}
    var groups = [];
    GROUP_ORDER.forEach(function (label) {
      var items = buckets[label];
      if (!items.length) return;
      var block = document.createElement("details");
      block.className = "group";
      var summary = document.createElement("summary");
      var chev = document.createElement("span");
      chev.className = "chev";
      var name = document.createElement("span");
      name.className = "gname";
      name.textContent = label;
      var badge = document.createElement("span");
      badge.className = "gcount";
      badge.textContent = String(items.length);
      summary.appendChild(chev);
      summary.appendChild(name);
      summary.appendChild(badge);
      block.appendChild(summary);
      var grid = document.createElement("div");
      grid.className = "grid";
      items.forEach(function (tile) { grid.appendChild(tile); });
      block.appendChild(grid);
      block.open = hidden.indexOf(label) === -1;
      block.addEventListener("toggle", function () {
        var now = groups.filter(function (g) { return !g.open; })
          .map(function (g) {
            return g.querySelector(".gname").textContent;
          });
        try {
          localStorage.setItem(GROUP_KEY, JSON.stringify(now));
        } catch (err) {}
      });
      groups.push(block);
      host.appendChild(block);
    });
    if (!groups.length) {
      var empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "This folder is empty.";
      host.appendChild(empty);
    }
    document.dispatchEvent(new CustomEvent("folder-grouped"));
  }

  var cached = read();
  if (cached) {
    apply(cached);
    return;
  }
  var url = location.pathname
    + (location.search ? location.search + "&" : "?") + "infer=1";
  /* the walk can take a while on a big tree, and a navigation makes it
     worthless - one connection held for nothing */
  inferAbort = new AbortController();
  fetch(url, {signal: inferAbort.signal}).then(function (res) {
    return res.ok ? res.json() : null;
  }).then(function (data) {
    if (!data || typeof data.music !== "boolean"
        || typeof data.image !== "boolean") return;
    write(data);
    apply(data);
  }).catch(function () {});
  }

  /* Re-apply the chosen tile mode to the tiles already on screen: strip any
     thumbnails and build them again, so toggling the header button takes
     effect without reloading the folder. */
  function reapply() {
    var host = document.querySelector(".groups");
    if (!host) return;
    clearThumbs();
    var mode = thumbMode();
    var image = document.body.getAttribute("data-image") === "1";
    if (mode === "thumbnail" || (mode === "auto" && image)) makeThumbs();
  }

  window.FolderInference = { run: run, stop: stopWork, reapply: reapply };
  /* the router kills this page's background work before it navigates */
  if (window.MYFTP && window.MYFTP.onHopStart) window.MYFTP.onHopStart(stopWork);
  run();
})();
