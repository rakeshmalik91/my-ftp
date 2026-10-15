/* myFTP details pane for the folder view: preview + metadata, selection
   instead of navigation while it is open.

   The pane lives inside a folder listing, so the single-page router mounts it
   when a folder is swapped in and unmounts it otherwise. Its panel element and
   buttons are re-resolved on every mount; the document-level listeners (tile
   select, keyboard, touch) are registered exactly once and no-op while it is
   not mounted. */
(function () {
  "use strict";

  var KEY = "myftp.panel";

  var panel, preview, nameEl, typeEl, sizeEl, createdEl, modifiedEl, pathEl;
  var openBtn, downloadBtn, jpgBtn, toggleBtn, closeBtn, emptyEl, rowsEl, pathRow;
  var coarse = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;
  var selected = null;
  var selectToken = 0;          // drops metadata for a stale selection
  var metaCache = {};           // ?meta=1 answers, per file URL
  var mounted = false;

  /* The formats a browser paints itself: everything else in the image family
     (raw, HEIC, TIFF, PSD...) is what "Save as JPG" is offered for. */
  var NATIVE_IMAGE_EXTS = {
    jpg: 1, jpeg: 1, jpe: 1, jfif: 1, png: 1, apng: 1, gif: 1, webp: 1,
    avif: 1, bmp: 1, dib: 1, ico: 1, svg: 1
  };

  function isOpen() { return panel && !panel.hidden; }

  function setOpen(open) {
    if (!panel) return;
    panel.hidden = !open;
    document.body.classList.toggle("panel-open", open);
    if (toggleBtn) {
      toggleBtn.classList.toggle("active", open);
      toggleBtn.setAttribute("aria-pressed", open ? "true" : "false");
    }
    try { localStorage.setItem(KEY, open ? "1" : "0"); } catch (e) {}
    if (open && !selected) selectFirst();
  }

  function human(bytes) {
    if (bytes === "" || bytes === null || bytes === undefined) return "-";
    bytes = Number(bytes);
    if (isNaN(bytes)) return "-";
    if (bytes < 1024) return bytes + " bytes";
    var units = ["KB", "MB", "GB", "TB"];
    var value = bytes / 1024, i = 0;
    while (value >= 1024 && i < units.length - 1) { value /= 1024; i++; }
    return value.toFixed(value < 10 ? 2 : 1) + " " + units[i] + " (" +
      bytes.toLocaleString() + " bytes)";
  }

  function clearDetails() {
    selected = null;
    if (emptyEl) emptyEl.hidden = false;
    if (preview) preview.innerHTML = "";
    if (openBtn) openBtn.disabled = true;
    if (downloadBtn) downloadBtn.disabled = true;
    if (jpgBtn) { jpgBtn.disabled = true; jpgBtn.hidden = true; }
    /* Every row a file filled in goes back to the placeholder the page renders
       it with, so nothing of the last picked item is left on screen. */
    var holder = rowsEl || panel;
    var rows = holder.querySelectorAll(".dp-value");
    for (var i = 0; i < rows.length; i++) rows[i].textContent = "-";
    clearMetaRows();
    /* Name has no placeholder of its own: it is simply blank again. */
    if (nameEl) nameEl.textContent = "";
    var tiles = document.querySelectorAll(".tile.selected");
    for (var j = 0; j < tiles.length; j++) tiles[j].classList.remove("selected");
  }

  /* ---- media metadata rows (runtime, dimensions, EXIF, PDF pages) ---- */

  function clearMetaRows() {
    if (!rowsEl) return;
    var rows = rowsEl.querySelectorAll(".dp-meta-row");
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].parentNode) rows[i].parentNode.removeChild(rows[i]);
    }
  }

  function addMetaRow(label, value) {
    if (!rowsEl || !label || !value) return;
    var rows = rowsEl.querySelectorAll(".dp-meta-row");
    for (var i = 0; i < rows.length; i++) {
      var span = rows[i].firstChild;
      if (span && span.textContent === label) {
        rows[i].lastChild.textContent = value;   // keep one row per label
        return;
      }
    }
    var row = document.createElement("div");
    row.className = "dp-row dp-meta-row";
    var name = document.createElement("span");
    name.textContent = label;
    var val = document.createElement("b");
    val.className = "dp-value";
    val.textContent = value;
    row.appendChild(name);
    row.appendChild(val);
    // media details sit below Name/Type/Size/Created/Modified, above Path
    if (pathRow && pathRow.parentNode === rowsEl) rowsEl.insertBefore(row, pathRow);
    else rowsEl.appendChild(row);
  }

  function metaUrl(href) {
    return href + (href.indexOf("?") === -1 ? "?meta=1" : "&meta=1");
  }

  function applyMeta(meta, token) {
    if (token !== selectToken || !meta) return;
    var rows = meta.rows || [];
    for (var i = 0; i < rows.length; i++) {
      if (rows[i] && rows[i].length === 2) addMetaRow(rows[i][0], rows[i][1]);
    }
    showArt(meta.art);
  }

  /* cover art from the song's (or the open folder's) own cover image */
  function showArt(url) {
    if (!preview) return;
    var art = preview.querySelector(".dp-art");
    if (!url) {
      if (art && art.parentNode) art.parentNode.removeChild(art);
      return;
    }
    if (!art) {
      art = document.createElement("img");
      art.className = "dp-art";
      art.alt = "";
      art.onerror = function () {
        if (art.parentNode) art.parentNode.removeChild(art);
      };
      preview.insertBefore(art, preview.firstChild);
    }
    if (art.getAttribute("src") !== url) art.src = url;
  }

  function loadMeta(tile, token) {
    var kind = tile.dataset.kind;
    /* folders are only asked about for their cover art */
    if (kind !== "image" && kind !== "video" && kind !== "audio"
        && kind !== "folder") return;
    var url = metaUrl(tile.dataset.href || "");
    var cached = metaCache[url];
    if (cached) { applyMeta(cached, token); return; }
    fetch(url).then(function (res) {
      return res.ok ? res.json() : null;
    }).then(function (data) {
      if (!data) return;
      /* the cover art sits next to the rows in the answer */
      var meta = data.meta || {};
      meta.art = data.art || null;
      metaCache[url] = meta;
      applyMeta(meta, token);
    }).catch(function () {});
  }

  /* PDF page one drawn on a canvas with the bundled PDF.js. */
  function previewPdf(href, token) {
    if (!preview) return;
    var raw = href + (href.indexOf("?") === -1 ? "?raw=1" : "&raw=1");
    var box = document.createElement("div");
    box.className = "dp-pdf";
    var canvas = document.createElement("canvas");
    box.appendChild(canvas);
    preview.appendChild(box);
    return import("/__static__/pdfjs/pdf.min.mjs").then(function (pdfjs) {
      if (pdfjs.GlobalWorkerOptions) {
        pdfjs.GlobalWorkerOptions.workerSrc =
          "/__static__/pdfjs/pdf.worker.min.mjs";
      }
      return pdfjs.getDocument({ url: raw }).promise;
    }).then(function (doc) {
      if (token !== selectToken) { doc.destroy(); return; }
      addMetaRow("Pages", doc.numPages.toLocaleString());
      return doc.getPage(1).then(function (page) {
        if (token !== selectToken) return;
        var base = page.getViewport({ scale: 1 });
        var width = (preview.clientWidth || 280) - 24;
        var viewport = page.getViewport({
          scale: Math.max(0.05, Math.min(1.5, width / base.width)) });
        var dpr = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.floor(viewport.width * dpr);
        canvas.height = Math.floor(viewport.height * dpr);
        canvas.style.width = Math.floor(viewport.width) + "px";
        canvas.style.height = Math.floor(viewport.height) + "px";
        var ctx = canvas.getContext("2d");
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        return page.render({ canvasContext: ctx, viewport: viewport }).promise;
      });
    }).catch(function () {
      if (token === selectToken && box.parentNode) {
        box.parentNode.removeChild(box);
      }
    });
  }

  function select(tile) {
    if (!tile) return;
    var prev = document.querySelectorAll(".tile.selected");
    for (var i = 0; i < prev.length; i++) prev[i].classList.remove("selected");
    tile.classList.add("selected");
    selected = tile;
    var token = ++selectToken;

    if (emptyEl) emptyEl.hidden = true;
    if (nameEl) nameEl.textContent = tile.dataset.name || "";
    var isDir = tile.dataset.dir === "1";
    if (typeEl) typeEl.textContent = tile.dataset.type || "-";
    if (sizeEl) sizeEl.textContent = isDir ? "-" : human(tile.dataset.size);
    if (createdEl) createdEl.textContent = tile.dataset.created || "-";
    if (modifiedEl) modifiedEl.textContent = tile.dataset.modified || "-";
    if (pathEl) {
      pathEl.textContent = decodeURIComponent(tile.dataset.href || "").split("?")[0];
    }
    clearMetaRows();
    if (preview) {
      preview.innerHTML = "";
      var href = tile.dataset.href || "";
      var kind = tile.dataset.kind;
      var icon = tile.querySelector(".ticon");
      if (kind === "image") {
        /* Preview via thumb=1: the server fits a JPEG to its box and never
           upscales, so a small photo stays sharp and a large one stays light;
           raw/HEIC are decoded server-side either way. */
        var img = document.createElement("img");
        img.alt = "";
        img.src = href + (href.indexOf("?") === -1 ? "?raw=1" : "&raw=1")
          + "&thumb=1";
        img.onerror = function () {
          if (img.parentNode) img.parentNode.removeChild(img);
          if (icon && preview) {
            var big = document.createElement("span");
            big.className = "dp-icon";
            big.textContent = icon.textContent;
            preview.insertBefore(big, preview.firstChild);
          }
        };
        preview.appendChild(img);
      } else if (kind === "video") {
        var vid = document.createElement("video");
        var base = href + (href.indexOf("?") === -1 ? "?raw=1" : "&raw=1");
        vid.src = base;
        vid.poster = base + "&frame=1";
        vid.controls = true;
        vid.preload = "metadata";
        preview.appendChild(vid);
      } else if (kind === "audio") {
        var aud = document.createElement("audio");
        aud.src = href + (href.indexOf("?") === -1 ? "?raw=1" : "&raw=1");
        aud.controls = true;
        aud.preload = "metadata";
        preview.appendChild(aud);
      } else if (kind === "pdf") {
        previewPdf(href, token);
      } else if (icon) {
        var big = document.createElement("span");
        big.className = "dp-icon";
        big.textContent = icon.textContent;
        preview.appendChild(big);
      }
      var ext = (tile.dataset.name || "").split(".").pop();
      if (ext && ext !== tile.dataset.name) {
        var badge = document.createElement("span");
        badge.className = "dp-ext";
        badge.textContent = "." + ext.toLowerCase();
        preview.appendChild(badge);
      }
    }
    loadMeta(tile, token);
    if (openBtn) {
      openBtn.disabled = false;
      openBtn.textContent = isDir ? "Open folder" : "Open";
    }
    if (downloadBtn) downloadBtn.disabled = false;
    /* the JPG save only exists for image files the browser cannot show:
       camera raw, HEIC, TIFF, PSD... anything else never sees the button */
    if (jpgBtn) {
      var pic = ((tile.dataset.name || "").split(".").pop() || "").toLowerCase();
      var show = !isDir && tile.dataset.kind === "image"
        && !NATIVE_IMAGE_EXTS[pic];
      jpgBtn.hidden = !show;
      jpgBtn.disabled = !show;
    }
  }

  function selectFirst() {
    var tiles = document.querySelectorAll(".tile");
    for (var i = 0; i < tiles.length; i++) {
      if (tiles[i].offsetParent !== null) { select(tiles[i]); return; }
    }
    clearDetails();
  }

  function openSelected() {
    if (selected) window.MYFTP.navigate(selected.dataset.href, { push: true });
  }

  function openTile(tile) {
    if (tile) window.MYFTP.navigate(tile.dataset.href, { push: true });
  }

  /* tile hrefs already carry the sort query, so parameters are appended
     with & when one is there */
  function fileUrl(param) {
    var href = (selected && selected.dataset.href) || "";
    return href + (href.indexOf("?") === -1 ? "?" : "&") + param;
  }

  /* ---- document-level listeners, registered exactly once ------------- */

  // the search hides tiles the folder does not show: drop a hidden selection
  document.addEventListener("folder-filter", function () {
    if (mounted && selected && selected.hidden) clearDetails();
  });

  /* Items open on a double click or tap, whether or not the pane is open,
     so a single click only ever selects. */
  document.addEventListener("click", function (e) {
    if (!mounted) return;
    var tile = e.target.closest ? e.target.closest(".tile") : null;
    if (!tile) return;
    // let new tab / new window shortcuts through untouched
    if (e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    if (isOpen()) select(tile);
  });

  /* While a touch selection is being built, a double tap toggles items
     instead of opening one (the multiple selection owns the gesture). */
  function touchSelecting() {
    return !!(window.MYFTP.touchSelecting && window.MYFTP.touchSelecting());
  }

  /* Desktop: double click opens the tile. */
  document.addEventListener("dblclick", function (e) {
    if (!mounted) return;
    var tile = e.target && e.target.closest ? e.target.closest(".tile") : null;
    if (!tile) return;
    if (e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    if (isOpen()) select(tile);
    if (!touchSelecting()) openTile(tile);
  });

  /* Touch: mobile browsers do not always emit dblclick, so detect a quick
     double tap on the same tile by hand. A single tap selects, never
     navigates, so preventDefault on every tap that lands on a tile. */
  var lastTap = { time: 0, index: -1 };
  var tileList = function () {
    return Array.prototype.slice.call(
      document.querySelectorAll(".grid .tile"));
  };
  document.addEventListener("touchend", function (e) {
    if (!mounted) return;
    if (e.changedTouches.length !== 1) return;
    var target = e.target;
    var tile = target && target.closest ? target.closest(".tile") : null;
    if (!tile) return;
    e.preventDefault();
    var index = tileList().indexOf(tile);
    var now = Date.now();
    if (lastTap.index === index && now - lastTap.time < 400) {
      lastTap.time = 0;
      lastTap.index = -1;
      if (isOpen()) select(tile);
      if (!touchSelecting()) openTile(tile);
      return;
    }
    lastTap.time = now;
    lastTap.index = index;
    if (isOpen()) select(tile);
  }, { passive: false });

  /* keyboard: arrows move the selection, Enter opens */
  document.addEventListener("keydown", function (e) {
    if (!mounted || !isOpen()) return;
    var tag = e.target.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    /* the music popup owns the keys while it is open */
    var pop = document.getElementById("music-pop");
    if (pop && !pop.hidden
        && (e.key === "ArrowDown" || e.key === "ArrowRight"
            || e.key === "ArrowUp" || e.key === "ArrowLeft"
            || e.key === " " || e.key === "Enter")) return;
    /* the arrows walk what the listing shows: a tile the search hid - and
       with it, the group the search emptied - is not a stop, exactly as
       selectFirst only ever picks a rendered tile */
    var tiles = Array.prototype.filter.call(
      document.querySelectorAll(".grid .tile"),
      function (tile) { return tile.offsetParent !== null; });
    var at = tiles.indexOf(selected);
    if (e.key === "ArrowDown" || e.key === "ArrowRight") {
      e.preventDefault();
      select(tiles[Math.min(tiles.length - 1, at + 1)]);
    } else if (e.key === "ArrowUp" || e.key === "ArrowLeft") {
      e.preventDefault();
      select(tiles[Math.max(0, at - 1)]);
    } else if (e.key === "Enter") {
      e.preventDefault();
      openSelected();
    }
    /* Escape deliberately does nothing here: the pane stays put */
  });

  /* ---- mount / unmount ------------------------------------------------ */

  function mount() {
    panel = document.getElementById("details-panel");
    if (!panel) { mounted = false; return; }
    mounted = true;
    selected = null;
    preview = document.getElementById("dp-preview");
    nameEl = document.getElementById("dp-name");
    typeEl = document.getElementById("dp-type");
    sizeEl = document.getElementById("dp-size");
    createdEl = document.getElementById("dp-created");
    modifiedEl = document.getElementById("dp-modified");
    pathEl = document.getElementById("dp-path");
    openBtn = document.getElementById("dp-open");
    downloadBtn = document.getElementById("dp-download");
    jpgBtn = document.getElementById("dp-jpg");
    toggleBtn = document.getElementById("dp-toggle");
    closeBtn = document.getElementById("dp-close");
    emptyEl = document.getElementById("dp-empty");
    rowsEl = panel.querySelector(".dp-rows");
    pathRow = pathEl ? pathEl.parentNode : null;

    if (openBtn) openBtn.onclick = openSelected;
    if (downloadBtn) downloadBtn.onclick = function () {
      if (!selected) return;
      /* A file hands out its raw bytes; a folder has none, so it downloads as
         its zip - the same ?zip=1 the header button and the selection bar
         use, which would otherwise serve the folder's HTML listing. */
      var isDir = selected.dataset.dir === "1";
      window.MYFTP.download(fileUrl(isDir ? "zip=1" : "raw=1"),
        { name: selected.getAttribute("data-name") });
    };
    if (jpgBtn) jpgBtn.onclick = function () {
      if (selected) window.MYFTP.navigate(fileUrl("jpg=1"), { push: true });
    };
    if (closeBtn) closeBtn.onclick = function () { setOpen(false); };
    if (toggleBtn) toggleBtn.onclick = function () { setOpen(!isOpen()); };

    var stored = null;
    try { stored = localStorage.getItem(KEY); } catch (e) {}
    setOpen(stored !== "0");
  }

  function unmount() {
    mounted = false;
    selected = null;
    panel = null;
  }

  window.MYFTP.registerService("details", { mount: mount, unmount: unmount });
  // a click on the folder's blank space clears the pane's selection too
  window.MYFTP.clearDetailsSelection = function () {
    if (mounted) clearDetails();
  };
})();
