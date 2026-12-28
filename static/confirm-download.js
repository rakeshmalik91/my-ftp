/* myFTP download confirmation and zip progress.

   Every download - a folder as zip, the multi-selection, a single file, a raw
   "Save as JPG" - first shows a popup naming what is about to download and its
   total size (pulled from the server's ?sizecheck=1). Only on confirm is the
   real fetch started, so a stray click never dumps a huge archive.

   Downloads reach the browser in two ways, both funnelled through
   MYFTP.download: anchors tagged with data-mp-dl (server-rendered) and the
   panels' own Download buttons (which call it directly).

   A zip is not one file but a folder the server builds while it streams, so
   its size is not known until it is finished and the browser's own download
   bar has nothing to measure - which is why a click on a big folder used to
   look like nothing at all. The archive now reports how far it has got
   (?zipprogress=<token>, the same token its download URL carries as ?zipjob=)
   and this module draws the app's own bar over that: files added against the
   item count the size check already reported, plus the bytes written so far.
   The browser still takes the file itself, so a 30 GB folder costs no memory
   here. */
(function () {
  "use strict";

  var modal = null, nameEl = null, sizeEl = null, pending = null;
  /* the bar the zip's own progress poll drives */
  var barModal = null, barFill = null, barName = null, barStatus = null;
  var watch = null;
  var POLL_MS = 250;      // how often the server is asked how far it has got
  var MISS_LIMIT = 3;     // empty polls in a row before the watch gives up

  function human(n) {
    if (n === null || n === undefined || isNaN(n)) return "";
    var units = ["B", "KB", "MB", "GB", "TB"], i = 0;
    while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
    return n.toFixed(i ? 1 : 0) + " " + units[i];
  }

  function absolute(href) {
    try { return new URL(href, location.href).href; } catch (err) { return href; }
  }

  function probeUrl(url) {
    return url + (url.indexOf("?") === -1 ? "?" : "&") + "sizecheck=1";
  }

  /* the poll runs against the same folder URL the download came from, minus
     the zip itself: answering ?zipprogress must not start a second archive */
  function progressUrl(url, token) {
    var target;
    try {
      target = new URL(url, location.href);
      target.searchParams.delete("zip");
      target.searchParams.set("zipprogress", token);
    } catch (err) {
      return url + (url.indexOf("?") === -1 ? "?" : "&") + "zipprogress=" + token;
    }
    return target.href;
  }

  /* crypto.randomUUID is a secure-context API, and a LAN address served over
     plain http is not one, so the fallback is the common case here */
  function newToken() {
    if (window.crypto && window.crypto.randomUUID) {
      return window.crypto.randomUUID();
    }
    return String(Date.now()) + "-" + Math.random().toString(36).slice(2, 10);
  }

  function isZip(url) {
    return /[\?&]zip=1(&|$)/.test(url);
  }

  function build() {
    modal = document.createElement("div");
    modal.className = "dl-confirm";
    modal.hidden = true;
    modal.innerHTML =
      '<div class="dl-card" role="dialog" aria-modal="true" '
      + 'aria-label="Confirm download">'
      + '<div class="dl-head"><b>' + (window.svgIcon ? window.svgIcon("download") : "") + ' Download</b>'
      + '<button class="x" type="button" title="Cancel">' + (window.svgIcon ? window.svgIcon("x") : "") + '</button></div>'
      + '<div class="dl-body">'
      + '<p class="dl-row"><label>What</label><b class="dl-name"></b></p>'
      + '<p class="dl-row"><label>Size</label><b class="dl-sizeval">\u2026</b></p>'
      + '</div>'
      + '<div class="dl-actions">'
      + '<button class="btn" type="button" data-act="cancel">Cancel</button>'
      + '<button class="btn primary" type="button" data-act="go">Download</button>'
      + '</div></div>';
    document.body.appendChild(modal);
    nameEl = modal.querySelector(".dl-name");
    sizeEl = modal.querySelector(".dl-sizeval");
    modal.querySelector(".dl-head .x").onclick = hide;
    modal.querySelector('[data-act="cancel"]').onclick = hide;
    modal.querySelector('[data-act="go"]').onclick = go;
    modal.addEventListener("click", function (e) { if (e.target === modal) hide(); });
    buildBar();
  }

  /* the progress card is a status, not a dialog: the download it reports is
     already under way and the page stays usable behind it */
  function buildBar() {
    barModal = document.createElement("div");
    barModal.className = "dl-progress";
    barModal.hidden = true;
    barModal.innerHTML =
      '<div class="dl-prog-card" role="status" aria-live="polite" '
      + 'aria-label="Download progress">'
      + '<div class="dl-head"><b>' + (window.svgIcon ? window.svgIcon("package") : "") + ' Zipping\u2026</b>'
      + '<button class="x" type="button" title="Hide">' + (window.svgIcon ? window.svgIcon("x") : "") + '</button></div>'
      + '<div class="dl-body">'
      + '<p class="dl-row"><label>Name</label><b class="dl-prog-name"></b></p>'
      + '<div class="dl-bar"><div class="dl-bar-fill"></div></div>'
      + '<p class="dl-prog-status"></p>'
      + '</div></div>';
    document.body.appendChild(barModal);
    barName = barModal.querySelector(".dl-prog-name");
    barFill = barModal.querySelector(".dl-bar-fill");
    barStatus = barModal.querySelector(".dl-prog-status");
    barModal.querySelector(".dl-head .x").onclick = stopWatch;
    barModal.addEventListener("click", function (e) {
      if (e.target === barModal) stopWatch();
    });
    dragBar(barModal);
  }

  /* A zip can take a while and the card is a floating status, so it moves out
     of the way rather than sitting over the listing: dragged by its title bar
     the way the music player's popup is, desktop only - a phone's card is a
     sheet at the bottom with nowhere to go. */
  function dragBar(card) {
    var head = card.querySelector(".dl-head");
    var drag = null;
    if (!head) return;
    head.addEventListener("pointerdown", function (e) {
      if (!card || card.hidden) return;
      if (e.target.closest && e.target.closest("button")) return;
      if (window.innerWidth <= 860) return;      // a phone sheet stays put
      var box = card.getBoundingClientRect();
      /* anchor the card where it sits before it moves: the stylesheet centres
         it, and a transform would only fight the coordinates from here on */
      card.style.transform = "none";
      card.style.left = box.left + "px";
      card.style.top = box.top + "px";
      card.style.bottom = "auto";
      // the box is measured once: a card does not resize mid-drag
      drag = {dx: e.clientX - box.left, dy: e.clientY - box.top,
              w: box.width, h: box.height};
      card.classList.add("dragging");
      try { head.setPointerCapture(e.pointerId); } catch (err) {}
    });
    head.addEventListener("pointermove", function (e) {
      if (!drag) return;
      var x = Math.min(Math.max(0, e.clientX - drag.dx),
                       Math.max(0, window.innerWidth - drag.w));
      var y = Math.min(Math.max(0, e.clientY - drag.dy),
                       Math.max(0, window.innerHeight - drag.h));
      card.style.left = x + "px";
      card.style.top = y + "px";
    });
    function endDrag() {
      drag = null;
      card.classList.remove("dragging");
    }
    head.addEventListener("pointerup", endDrag);
    head.addEventListener("pointercancel", endDrag);
    /* a card left where it was by a smaller window is pulled back on screen,
       and a window that grows to phone width drops the drag anchoring so the
       stylesheet places the card again */
    window.addEventListener("resize", function () {
      if (card.hidden) return;
      if (window.innerWidth <= 860 || !card.style.left) return;
      var box = card.getBoundingClientRect();
      var x = Math.min(Math.max(0, parseFloat(card.style.left) || 0),
                       Math.max(0, window.innerWidth - box.width));
      var y = Math.min(Math.max(0, parseFloat(card.style.top) || 0),
                       Math.max(0, window.innerHeight - box.height));
      card.style.left = x + "px";
      card.style.top = y + "px";
    });
  }

  function hide() {
    if (modal) modal.hidden = true;
    pending = null;
  }

  function go() {
    var job = pending;
    hide();
    if (!job) return;
    var url = job.url, token = null;
    /* the token rides along with the file the browser takes, so the server
       knows which archive the poll that follows means */
    if (isZip(url)) {
      try {
        token = newToken();
        var target = new URL(url, location.href);
        target.searchParams.set("zipjob", token);
        url = target.href;
      } catch (err) { /* no token: the watch then simply gives up */ }
    }
    var a = document.createElement("a");
    a.href = url;
    a.download = "";
    document.body.appendChild(a);
    a.click();
    a.remove();
    /* the browser is streaming the file now: watch the server build it */
    if (isZip(job.url)) startWatch(url, job.name, job.files, token);
  }

  /* ---- zip progress ---------------------------------------------------- */

  function startWatch(url, name, total, token) {
    stopWatch();
    barName.textContent = name || "";
    barFill.style.width = "0%";
    barFill.classList.remove("indeterminate");
    barStatus.textContent = total
      ? "Starting\u2026" : "Starting\u2026 the archive is built as it streams";
    barModal.hidden = false;
    watch = {url: url, token: token, total: total || null, seen: false,
             misses: 0, timer: null};
    /* a phone set down to wait must not dim its screen and lock: the screen is
       held awake for exactly as long as this watch runs */
    window.MYFTP.keepAwake(true);
    /* the first poll waits a beat: the browser needs a moment to send the
       file's own request, and polling before it lands would read the silence
       as a finished archive */
    watch.timer = window.setTimeout(poll, POLL_MS);
  }

  function poll() {
    if (!watch) return;
    fetch(progressUrl(watch.url, watch.token), {cache: "no-store"})
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(draw)
      .catch(function () { draw(null); });
  }

  function draw(info) {
    if (!watch) return;
    if (info) {
      watch.seen = true;
      watch.misses = 0;
      var written = human(info.bytes);
      if (watch.total && info.entries !== undefined) {
        var pct = Math.min(100, Math.round(info.entries / watch.total * 100));
        barFill.classList.remove("indeterminate");
        barFill.style.width = pct + "%";
        barStatus.textContent = info.entries + " / " + watch.total
          + " files" + (written ? " \u00b7 " + written : "");
        /* every file is in, so the archive is finished: the card closes on
           that rather than waiting for the server to forget the token, and
           a completed download leaves no failed request behind it */
        if (info.entries >= watch.total) return stopWatch();
        watch.timer = window.setTimeout(poll, POLL_MS);
        return;
      }
      /* no item count to measure against: the bar runs without an end of its
         own and the bytes written carry the progress */
      barFill.classList.add("indeterminate");
      barStatus.textContent = "Building the archive"
        + (written ? " \u00b7 " + written + " written" : "");
    } else {
      /* An empty answer means the archive this token named is gone: either
         it finished, or the server never saw the request. A download that
         was seen and then vanished is done; one that never appeared is given
         a few more polls before the watch gives up on it. */
      if (watch.seen || ++watch.misses >= MISS_LIMIT) return stopWatch();
    }
    watch.timer = window.setTimeout(poll, POLL_MS);
  }

  function stopWatch() {
    if (watch && watch.timer !== null) window.clearTimeout(watch.timer);
    watch = null;
    /* the download is over - or no longer being watched - so the screen is
       free to dim again */
    window.MYFTP.keepAwake(false);
    if (barModal) barModal.hidden = true;
  }

  window.MYFTP.download = function (href, opts) {
    opts = opts || {};
    if (!modal) build();
    var url = absolute(href);
    modal.hidden = false;
    nameEl.textContent = opts.name || opts.label || url;
    sizeEl.textContent = "\u2026";
    pending = {url: url, name: opts.name || opts.label || "",
               files: null};
    if (opts.bytes != null) {
      sizeEl.textContent = human(opts.bytes);
      return;
    }
    fetch(probeUrl(url), { cache: "no-store" }).then(function (res) {
      return res.ok ? res.json() : null;
    }).then(function (info) {
      if (!pending || pending.url !== url) return;
      if (!info) { sizeEl.textContent = "unknown"; return; }
      /* the item count is what the bar measures files against, so it is
         kept for the moment Download is pressed */
      pending.files = (info && typeof info.files === "number") ? info.files : null;
      sizeEl.textContent = human(info.bytes)
        + (info.files ? " (" + info.files + " item" +
           (info.files === 1 ? "" : "s") + ")" : "");
    }).catch(function () {
      if (pending && pending.url === url) sizeEl.textContent = "unknown";
    });
  };

  /* Server-rendered download links: folder zip, viewer Download, Save as JPG.
     Captured before the browser's own handling so the confirm always wins. */
  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0
        || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    var a = e.target && e.target.closest ? e.target.closest("[data-mp-dl]") : null;
    if (!a) return;
    e.preventDefault();
    window.MYFTP.download(a.getAttribute("href"), {
      name: a.getAttribute("data-mp-name")
    });
  }, true);
})();
