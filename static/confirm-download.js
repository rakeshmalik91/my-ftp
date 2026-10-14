/* myFTP download confirmation.

   Every download - a folder as zip, the multi-selection, a single file, a raw
   "Save as JPG" - first shows a popup naming what is about to download and its
   total size (pulled from the server's ?sizecheck=1). Only on confirm is the
   real fetch started, so a stray click never dumps a huge archive.

   Downloads reach the browser in two ways, both funnelled through
   MYFTP.download: anchors tagged with data-mp-dl (server-rendered) and the
   panels' own Download buttons (which call it directly). */
(function () {
  "use strict";

  var modal = null, nameEl = null, sizeEl = null, pending = null;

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

  function build() {
    modal = document.createElement("div");
    modal.className = "dl-confirm";
    modal.hidden = true;
    modal.innerHTML =
      '<div class="dl-card" role="dialog" aria-modal="true" '
      + 'aria-label="Confirm download">'
      + '<div class="dl-head"><b>\uD83D\uDCE5 Download</b>'
      + '<button class="x" type="button" title="Cancel">&times;</button></div>'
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
  }

  function hide() {
    if (modal) modal.hidden = true;
    pending = null;
  }

  function go() {
    var job = pending;
    hide();
    if (!job) return;
    var a = document.createElement("a");
    a.href = job.url;
    a.download = "";
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  window.MYFTP.download = function (href, opts) {
    opts = opts || {};
    if (!modal) build();
    var url = absolute(href);
    modal.hidden = false;
    nameEl.textContent = opts.name || opts.label || url;
    sizeEl.textContent = "\u2026";
    pending = { url: url };
    if (opts.bytes != null) {
      sizeEl.textContent = human(opts.bytes);
      return;
    }
    fetch(probeUrl(url), { cache: "no-store" }).then(function (res) {
      return res.ok ? res.json() : null;
    }).then(function (info) {
      if (!pending || pending.url !== url) return;
      if (!info) { sizeEl.textContent = "unknown"; return; }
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
