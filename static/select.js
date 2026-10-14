/* myFTP multi-select in the folder listing.

   Ctrl/⌘-click toggles a file into the selection, Shift-click selects a range,
   and a plain pick starts a fresh single selection. A bar at the bottom offers
   Download - a zip of only the chosen items - and Clear. The zip comes from
   ?zip=1&p=<item>&... so nothing outside the served folders can be pulled in.

   It is a service the single-page router mounts on each folder listing, so the
   document listeners below are registered once and no-op while no folder view
   is active. */
(function () {
  "use strict";

  var mounted = false;
  var selected = [];            // the chosen tile elements, in pick order
  var anchor = null;            // the tile a Shift-click counts from
  var bar = null, countEl = null;

  function virtualRel(tile) {
    var href = tile.getAttribute("data-href") || tile.getAttribute("href") || "";
    return href.split("?")[0].replace(/^\/+/, "");
  }

  function refresh() {
    var all = document.querySelectorAll(".tile.checked");
    for (var i = 0; i < all.length; i++) all[i].classList.remove("checked");
    selected.forEach(function (tile) { tile.classList.add("checked"); });
    if (countEl) {
      countEl.textContent = selected.length
        ? selected.length + (selected.length === 1
            ? " item selected" : " items selected")
        : "";
    }
    if (bar) bar.hidden = selected.length === 0;
  }

  function toggle(tile) {
    var at = selected.indexOf(tile);
    if (at === -1) selected.push(tile);
    else selected.splice(at, 1);
    anchor = tile;
    refresh();
  }

  function range(tile) {
    var list = Array.prototype.slice.call(document.querySelectorAll(".tile"));
    var start = anchor ? list.indexOf(anchor) : 0;
    var end = list.indexOf(tile);
    if (start === -1) start = end;
    if (end === -1) return;
    var lo = Math.min(start, end), hi = Math.max(start, end);
    for (var i = lo; i <= hi; i++) {
      if (selected.indexOf(list[i]) === -1) selected.push(list[i]);
    }
    anchor = tile;
    refresh();
  }

  function clear() {
    selected = [];
    anchor = null;
    refresh();
  }

  function download() {
    if (!selected.length) return;
    var qs = selected.map(function (tile) {
      return "p=" + encodeURIComponent(virtualRel(tile));
    }).join("&");
    var url = location.pathname + "?zip=1&" + qs;
    window.MYFTP.download(url, {
      name: selected.length + (selected.length === 1 ? " item" : " items")
    });
  }

  function buildBar() {
    bar = document.createElement("div");
    bar.className = "sel-bar";
    bar.hidden = true;
    countEl = document.createElement("span");
    countEl.className = "sel-count";
    var download_btn = document.createElement("button");
    download_btn.type = "button";
    download_btn.className = "btn";
    download_btn.innerHTML = '<span class="mi">\uD83D\uDCE5</span>';
    download_btn.title = "Download only the selected items as a zip";
    download_btn.onclick = download;
    var clear_btn = document.createElement("button");
    clear_btn.type = "button";
    clear_btn.className = "btn";
    clear_btn.innerHTML = '<span class="mi">\u2715</span>';
    clear_btn.title = "Clear the selection";
    clear_btn.onclick = clear;
    bar.appendChild(countEl);
    bar.appendChild(download_btn);
    bar.appendChild(clear_btn);
    document.body.appendChild(bar);
  }

  document.addEventListener("click", function (e) {
    if (!mounted) return;
    var tile = e.target && e.target.closest ? e.target.closest(".tile") : null;
    if (e.ctrlKey || e.metaKey) {
      if (!tile) return;
      e.preventDefault();
      toggle(tile);
    } else if (e.shiftKey) {
      if (!tile) return;
      e.preventDefault();
      range(tile);
    } else if (tile) {
      clear();                     // a plain pick drops the multi-selection
    } else if (e.target && e.target.closest && e.target.closest(".listing")) {
      // a click on the folder's blank space unselects everything
      clear();
      if (window.MYFTP.clearDetailsSelection)
        window.MYFTP.clearDetailsSelection();
    }
  });

  document.addEventListener("keydown", function (e) {
    if (!mounted) return;
    if (e.key === "Escape") clear();
  });

  window.MYFTP.registerService("select", {
    mount: function () {
      mounted = true;
      selected = [];
      anchor = null;
      buildBar();
    },
    unmount: function () {
      mounted = false;
      selected = [];
      anchor = null;
      if (bar && bar.parentNode) bar.parentNode.removeChild(bar);
      bar = countEl = null;
    }
  });
})();
