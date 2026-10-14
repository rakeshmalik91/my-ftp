/* myFTP multi-select in the folder listing.

   Ctrl/⌘-click toggles a file into the selection, Shift-click selects a range,
   and a plain pick starts a fresh single selection. A bar at the bottom offers
   Download - a zip of only the chosen items - and Clear. The zip comes from
   ?zip=1&p=<item>&... so nothing outside the served folders can be pulled in.

   A touch device has no modifier key, so it holds: a press on a tile that
   stays down past HOLD_MS enters that item, and the browser's own long-press
   menu stands down while it counts. Holding switches the listing into touch
   mode, where a plain tap selects another item - in or out - instead of
   starting a fresh pick, and the bar grows a Done button that leaves the mode
   again; without it a touch selection could never be undone, since a tap is
   its only gesture. The tap is answered from touchend (a tile tap is also
   answered by the details pane, whose preventDefault keeps some phones from
   ever synthesizing a click) and a mouse press from click.

   It is a service the single-page router mounts on each folder listing, so the
   document listeners below are registered once and no-op while no folder view
   is active. */
(function () {
  "use strict";

  var mounted = false;
  var selected = [];            // the chosen tile elements, in pick order
  var anchor = null;            // the tile a Shift-click counts from
  var bar = null, countEl = null;
  var HOLD_MS = 400;            // a press shorter than this is an ordinary tap
  var MOVE_PX = 12;             // a finger that slides further than this scrolled
  var touchMode = false;        // holding switched the taps to toggling
  var press = null;             // the press being timed, while it lasts
  var pressHeld = false;        // that press already counted as a hold
  var scrolled = false;         // the last touch slid: a scroll, not a tap
  var swallowClick = false;     // the tap a touch already answered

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

  function flashHeld(tile) {
    /* the press is acknowledged the moment it counts, without waiting for the
       finger to lift */
    tile.classList.add("held");
    window.setTimeout(function () { tile.classList.remove("held"); }, 300);
    if (window.navigator && window.navigator.vibrate) {
      try { window.navigator.vibrate(10); } catch (err) {}
    }
  }

  /* A completed hold on a tile: it starts the selection, or adds to one that
     is already being built - the touch twin of Ctrl-click. Called from a
     timer, so the tile may already be gone with the listing. */
  function holdTile(tile) {
    if (!tile || !document.contains(tile)) return;
    swallowClick = true;               // the tap this hold grew out of
    if (!touchMode) {
      touchMode = true;
      selected = [tile];               // a hold starts a fresh selection
      anchor = tile;
    } else if (selected.indexOf(tile) === -1) {
      selected.push(tile);             // a hold on a new item adds it
      anchor = tile;
    }
    refresh();
    flashHeld(tile);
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
    /* the touch escape hatch: a tap toggles once touch mode is on, so Done is
       the only way back to ordinary taps */
    var done_btn = document.createElement("button");
    done_btn.type = "button";
    done_btn.className = "btn";
    done_btn.textContent = "Done";
    done_btn.title = "Leave the multiple selection";
    done_btn.onclick = function () {
      clear();
      touchMode = false;
    };
    bar.appendChild(countEl);
    bar.appendChild(download_btn);
    bar.appendChild(clear_btn);
    bar.appendChild(done_btn);
    document.body.appendChild(bar);
    return bar;
  }

  function cancelPress() {
    if (!press) return;
    window.clearTimeout(press.timer);
    press = null;
  }

  /* The tap that adds another item. Touchend is the signal that always
     arrives: the details pane answers a tap on a tile with its own touchend
     and calls preventDefault there, which keeps some mobile browsers from
     ever synthesizing the click - so the selection cannot wait for one. A
     click that does arrive is swallowed instead, so an item is never toggled
     twice, and a mouse press (which has no touchend) still goes through the
     click path below. */
  document.addEventListener("touchend", function (e) {
    if (!mounted) return;
    /* The lift of a press that already counted. A phone takes the gesture
       over while a finger is still down - its long-press menu - and cancels
       the pointer, so the hold is not allowed to die with the press: this is
       the lift of the hold itself, never a tap. */
    if (pressHeld) {
      pressHeld = false;
      cancelPress();
      return;
    }
    cancelPress();
    if (scrolled) return;                  // a scroll that started on a tile
    if (e.touches && e.touches.length) return;   // another finger is down
    var tile = e.target && e.target.closest ? e.target.closest(".tile") : null;
    if (!tile) return;
    if (touchMode) {
      toggle(tile);
      swallowClick = true;
    }
  });

  /* a hold is the touch way into the selection, so the browser's own
     long-press menu must not answer it first */
  document.addEventListener("contextmenu", function (e) {
    if (!mounted) return;
    var tile = e.target && e.target.closest ? e.target.closest(".tile") : null;
    if (!tile) return;
    if (press || touchMode) e.preventDefault();
  });

  document.addEventListener("click", function (e) {
    if (!mounted) return;
    if (swallowClick) {                 // the tap a touch already answered
      swallowClick = false;
      return;
    }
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
      /* the click a scrolled touch leaves behind selects nothing */
      if (scrolled) return;
      /* touch mode keeps the selection alive: a tap there toggles instead of
         starting a fresh pick */
      if (touchMode) toggle(tile);
      else clear();                     // a plain pick drops the multi-selection
    } else if (e.target && e.target.closest && e.target.closest(".listing")) {
      // a click on the folder's blank space unselects everything
      clear();
      touchMode = false;
      if (window.MYFTP.clearDetailsSelection)
        window.MYFTP.clearDetailsSelection();
    }
  });

  document.addEventListener("keydown", function (e) {
    if (!mounted) return;
    if (e.key === "Escape") {
      clear();
      touchMode = false;
    }
  });

  /* Touch: a press on a tile is timed, and one that lasts enters the
     multi-selection. A short press is left to the browser, which opens or
     selects the tile as it always did. A finger that slides off the item, or
     a cancelled touch, calls the hold off. */
  document.addEventListener("pointerdown", function (e) {
    if (!mounted) return;
    swallowClick = false;               // a new press can carry no old tap
    scrolled = false;
    pressHeld = false;                  // nor a hold from the one before
    if (e.button !== 0) return;
    var tile = e.target && e.target.closest ? e.target.closest(".tile") : null;
    if (!tile) { cancelPress(); return; }
    cancelPress();
    var held = {tile: tile, x: e.clientX, y: e.clientY, timer: 0};
    held.timer = window.setTimeout(function () {
      pressHeld = true;
      holdTile(tile);
    }, HOLD_MS);
    press = held;
  });
  document.addEventListener("pointermove", function (e) {
    if (!press) return;
    // a finger that slid away was never a hold on that item: it is a scroll
    if (Math.abs(e.clientX - press.x) > MOVE_PX
        || Math.abs(e.clientY - press.y) > MOVE_PX) {
      scrolled = true;
      cancelPress();
    }
  });
  ["pointerup", "pointercancel", "pointerleave", "touchcancel"].forEach(
      function (type) {
        document.addEventListener(type, cancelPress);
      });

  /* the details pane asks before it opens a tile on a double tap: while a
     touch selection is being built, a double tap must not navigate away */
  window.MYFTP.touchSelecting = function () { return touchMode; };

  window.MYFTP.registerService("select", {
    mount: function () {
      mounted = true;
      selected = [];
      anchor = null;
      touchMode = false;
      cancelPress();
      buildBar();
    },
    unmount: function () {
      mounted = false;
      selected = [];
      anchor = null;
      touchMode = false;
      cancelPress();
      if (bar && bar.parentNode) bar.parentNode.removeChild(bar);
      bar = countEl = null;
    }
  });
})();
