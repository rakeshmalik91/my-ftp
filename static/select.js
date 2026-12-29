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

   In touch mode a drag draws a marquee: every tile between the one the press
   started on and the one under the finger joins the selection, so a drag from
   item 5 to item 10 takes 5,6,7,8,9,10 in one gesture. While the mode is on
   the tiles stop scrolling (body.touchmode in folder.html) - a drag that
   starts on a tile belongs to the marquee, and only a drag that starts on the
   folder's blank space still pans the page - because a browser takes the
   finger for a scroll the moment a drag begins, cancels the pointer mid-box
   and the sweep dies with it. A drag that begins outside the mode is still a
   scroll, which is how the rest of a long listing is reached.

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
  var MOVE_PX = 12;             // a slide further than this is a gesture
  var touchMode = false;        // holding switched the taps to toggling
  var press = null;             // the press being timed, while it lasts
  var pressHeld = false;        // that press already counted as a hold
  var scrolled = false;         // the last touch slid: a scroll, not a tap
  var swallowClick = false;     // the tap a touch already answered
  var dragging = false;         // a marquee sweep is in progress
  var marquee = null;           // the selection rectangle, drawn over the grid
  var dragOrigin = null;        // where the sweep started
  var dragFrom = null;          // the tile the sweep counts from
  var dragTo = null;            // the tile the finger is over right now
  var sweepBase = null;         // the selection as it stood when the sweep began

  function virtualRel(tile) {
    var href = tile.getAttribute("data-href") || tile.getAttribute("href") || "";
    return href.split("?")[0].replace(/^\/+/, "");
  }

  function groupVisibleTiles(group) {
    var out = [];
    if (!group) return out;
    var tiles = group.querySelectorAll(".grid .tile");
    for (var i = 0; i < tiles.length; i++) {
      if (!tiles[i].hidden) out.push(tiles[i]);
    }
    return out;
  }

  function updateGroupButtons() {
    var btns = document.querySelectorAll("details.group > summary .gselect");
    for (var i = 0; i < btns.length; i++) {
      var btn = btns[i];
      var group = btn.closest ? btn.closest("details.group") : null;
      var tiles = groupVisibleTiles(group);
      var allPicked = tiles.length > 0 && tiles.every(function (t) {
        return selected.indexOf(t) !== -1;
      });
      btn.textContent = allPicked ? "None" : "All";
      btn.title = allPicked
        ? "Deselect all items in this group"
        : "Select all items in this group";
      btn.classList.toggle("active", allPicked);
      btn.hidden = tiles.length === 0;
    }
  }

  function addGroupButtons() {
    var summaries = document.querySelectorAll("details.group > summary");
    for (var i = 0; i < summaries.length; i++) {
      var sum = summaries[i];
      if (sum.querySelector(".gselect")) continue;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "gselect";
      btn.textContent = "All";
      btn.title = "Select all items in this group";
      sum.appendChild(btn);
    }
    updateGroupButtons();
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
    updateGroupButtons();
  }

  function toggle(tile) {
    var at = selected.indexOf(tile);
    if (at === -1) selected.push(tile);
    else selected.splice(at, 1);
    anchor = tile;
    refresh();
  }

  function range(tile) {
    var list = visibleTiles();
    var startTile = anchor;
    if (!startTile) {
      var det = document.querySelector(".tile.selected");
      if (det && list.indexOf(det) !== -1) startTile = det;
    }
    var end = list.indexOf(tile);
    if (end === -1) return;
    var start = startTile ? list.indexOf(startTile) : end;
    if (start === -1) start = end;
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

  /* Touch mode owns the tiles' gestures: while it is on, a drag that starts
     on a tile is a marquee sweep and must never be taken for a scroll, so the
     tiles tell the browser not to pan (body.touchmode, folder.html). The
     folder's blank space keeps its scroll, which is how the rest of a long
     listing is reached without leaving the selection. */
  function setTouchMode(on) {
    if (touchMode === on) return;
    touchMode = on;
    if (document.body && document.body.classList)
      document.body.classList.toggle("touchmode", on);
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
      setTouchMode(true);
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
    download_btn.innerHTML = '<span class="mi">' + (window.svgIcon ? window.svgIcon("download") : "") + '</span>';
    download_btn.title = "Download only the selected items as a zip";
    download_btn.onclick = download;
    var clear_btn = document.createElement("button");
    clear_btn.type = "button";
    clear_btn.className = "btn";
    clear_btn.innerHTML = '<span class="mi">' + (window.svgIcon ? window.svgIcon("x") : "") + '</span>';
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
      setTouchMode(false);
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
    /* a press that died mid-sweep leaves the marquee behind: the next tap
       would have to fight it */
    if (dragging) endMarquee();
  }

  /* The grid the sweep walks over. */
  function gridEl() {
    return document.querySelector(".grid");
  }

  /* Every tile the grid shows, in the order they appear in it. A tile that is
     hidden by the search is not a target, exactly as a tap is. */
  function visibleTiles() {
    var out = [];
    var tiles = document.querySelectorAll(".grid .tile");
    for (var i = 0; i < tiles.length; i++) {
      if (!tiles[i].hidden) out.push(tiles[i]);
    }
    return out;
  }

  function sweepRect(x, y) {
    if (!dragOrigin) return null;
    var x1 = dragOrigin.x, y1 = dragOrigin.y;
    return {left: Math.min(x1, x), top: Math.min(y1, y),
            right: Math.max(x1, x), bottom: Math.max(y1, y)};
  }

  function startMarquee() {
    if (marquee || !press) return;
    var grid = gridEl();
    if (!grid) return;
    marquee = document.createElement("div");
    marquee.className = "sel-marquee";
    marquee.style.position = "fixed";
    marquee.style.pointerEvents = "none";
    marquee.style.border = "1px solid #2563eb";
    marquee.style.background = "rgba(37,99,235,.12)";
    marquee.style.zIndex = "9999";
    marquee.style.display = "none";
    document.body.appendChild(marquee);
    dragOrigin = {x: press.x, y: press.y};
    dragFrom = press.tile || null;     // the sweep counts from the held tile
    dragTo = dragFrom;
    sweepBase = selected.slice();      // what the sweep adds to
    dragging = true;
    /* the lift of a sweep is a tap on the tile the finger started on, and
       that tap must not open it - the sweep answered the gesture */
    swallowClick = true;
  }

  /* The tile the finger is over. A touch never retargets its events - they
     keep arriving at the tile the press started on - so the point is hit
     tested instead; a mouse does retarget, and its event target answers
     directly. A point over the folder's blank space keeps the end where it
     was, so a sweep that wanders off the grid does not collapse. */
  function tileUnder(x, y, target) {
    if (document.elementFromPoint) {
      var el = document.elementFromPoint(x, y);
      var hit = el && el.closest ? el.closest(".tile") : null;
      if (hit) return hit;
    }
    var from = target && target.closest ? target.closest(".tile") : null;
    if (from && from !== dragFrom) return from;
    return dragTo;
  }

  /* The sweep is a range, not a box: everything between the tile the press
     started on and the tile the finger is over, the way Shift-click counts.
     It is laid over the selection the sweep began with, so items picked
     earlier stay picked. */
  function applySweep(end, target) {
    dragTo = tileUnder(end.x, end.y, target) || dragTo;
    var tiles = visibleTiles();
    var lo = dragFrom ? tiles.indexOf(dragFrom) : -1;
    var hi = dragTo ? tiles.indexOf(dragTo) : -1;
    var next = sweepBase ? sweepBase.slice() : selected.slice();
    if (lo !== -1 && hi !== -1) {
      if (lo > hi) { var t = lo; lo = hi; hi = t; }
      for (var i = lo; i <= hi; i++) {
        if (next.indexOf(tiles[i]) === -1) next.push(tiles[i]);
      }
    }
    selected = next;
    refresh();
  }

  function paintMarquee(x, y, target) {
    if (!marquee) return;
    var r = sweepRect(x, y);
    if (!r) { marquee.style.display = "none"; return; }
    marquee.style.left = r.left + "px";
    marquee.style.top = r.top + "px";
    marquee.style.width = (r.right - r.left) + "px";
    marquee.style.height = (r.bottom - r.top) + "px";
    marquee.style.display = "";
    applySweep({x: x, y: y}, target);
  }

  function endMarquee() {
    if (!marquee) return;
    if (marquee.parentNode) marquee.parentNode.removeChild(marquee);
    marquee = null;
    if (dragTo) anchor = dragTo;        // a Shift-click counts from here on
    dragOrigin = null;
    dragFrom = dragTo = null;
    sweepBase = null;
    dragging = false;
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
      swallowClick = true;             // the lift of a hold is no tap either
      cancelPress();
      /* a sweep that was on ends here too - some phones never fire a
         pointer event after the finger lifts, and the marquee would stay
         until the next press */
      if (dragging) endMarquee();
      return;
    }
    cancelPress();
    if (scrolled || dragging) return;  // a scroll, or a sweep just finished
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
    var gbtn = e.target && e.target.closest ? e.target.closest(".gselect") : null;
    if (gbtn) {
      e.preventDefault();
      e.stopPropagation();
      var group = gbtn.closest ? gbtn.closest("details.group") : null;
      var tiles = groupVisibleTiles(group);
      if (!tiles.length) return;
      var allPicked = tiles.every(function (t) {
        return selected.indexOf(t) !== -1;
      });
      if (allPicked) {
        selected = selected.filter(function (t) { return tiles.indexOf(t) === -1; });
      } else {
        for (var i = 0; i < tiles.length; i++) {
          if (selected.indexOf(tiles[i]) === -1) selected.push(tiles[i]);
        }
        anchor = tiles[tiles.length - 1];
      }
      refresh();
      return;
    }
    if (swallowClick) {                 // the tap a touch already answered
      swallowClick = false;
      /* a hold or a sweep answered the gesture, and the item it grew out of
         must not open: the tile is a link, and only killing the click keeps
         a phone from following it after the finger lifts */
      e.preventDefault();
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
      /* the click a scrolled touch leaves behind selects nothing - and opens
         nothing either, wherever the scroll put the finger */
      if (scrolled) { e.preventDefault(); return; }
      /* touch mode keeps the selection alive: a tap there toggles instead of
         starting a fresh pick */
      if (touchMode) toggle(tile);
      else { clear(); anchor = tile; }  // a plain pick sets the Shift anchor
    } else if (e.target && e.target.closest && e.target.closest(".listing")) {
      // a click on the folder's blank space unselects everything
      clear();
      setTouchMode(false);
      if (window.MYFTP.clearDetailsSelection)
        window.MYFTP.clearDetailsSelection();
    }
  });

  document.addEventListener("keydown", function (e) {
    if (!mounted) return;
    if (e.key === "Escape") {
      clear();
      setTouchMode(false);
    }
  });

  /* Touch: a press on a tile is timed, and one that lasts enters the
     multi-selection. A short press is left to the browser, which opens or
     selects the tile as it always did. A finger that slides off the item, or
     a cancelled touch, calls the hold off. Once selection mode is on, a drag
     on a tile draws a marquee instead: the page is held still, so the box can
     be dragged over the grid, and a slide that starts on the folder's blank
     space is the only one that still scrolls. */
  document.addEventListener("pointerdown", function (e) {
    if (!mounted) return;
    swallowClick = false;               // a new press can carry no old tap
    scrolled = false;
    pressHeld = false;                  // nor a hold from the one before
    endMarquee();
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

  /* A mouse has no touchmove: pointermove alone decides between a scroll and
     a sweep, and never blocks the page (a mouse wheel scrolls anyway). */
  document.addEventListener("pointermove", function (e) {
    if (!press) return;
    if (Math.abs(e.clientX - press.x) > MOVE_PX
        || Math.abs(e.clientY - press.y) > MOVE_PX) {
      /* touch mode owns the drag: the tiles do not pan, so every slide off a
         tile is a box to draw, never a scroll to hand back to the browser */
      if (touchMode) sweepAt(e.clientX, e.clientY, e.target);
      else { scrolled = true; cancelPress(); }
    }
  });

  /* A finger on a phone: touchmove is the event that keeps coming during a
     drag, so the sweep is painted from here. A touch event carries no
     coordinates of its own - they sit on the touch itself - and a browser
     takes the finger for a scroll the moment a drag begins, cancelling the
     pointer mid-box and killing the sweep, so the move is held back while the
     sweep owns it (the tiles carry touch-action:none as well, body.touchmode
     in folder.html). A slide before the hold fired is a scroll, which is how
     you get back to the rest of the page. */
  document.addEventListener("touchmove", function (e) {
    if (!mounted || !press) return;
    /* the first live touch, which is the finger on the grid */
    var t = e.touches && e.touches.length ? e.touches[0]
         : (e.changedTouches && e.changedTouches.length ? e.changedTouches[0]
                                                          : null);
    if (!t) return;
    if (Math.abs(t.clientX - press.x) > MOVE_PX
        || Math.abs(t.clientY - press.y) > MOVE_PX) {
      if (touchMode) {
        e.preventDefault();             // the sweep owns the gesture
        sweepAt(t.clientX, t.clientY, e.target);
      } else { scrolled = true; cancelPress(); }
    }
  }, {passive: false});

  /* The sweep runs from the tile the press started on to the tile the finger
     is over; the box is only drawn where the finger has actually been. */
  function sweepAt(x, y, target) {
    startMarquee();
    if (marquee) paintMarquee(x, y, target);
  }

  ["pointerup", "pointercancel", "pointerleave", "touchcancel"].forEach(
      function (type) {
        document.addEventListener(type, function () {
          if (dragging) endMarquee();
          cancelPress();
        });
      });

  /* If the grid is re-grouped or replaced while mounted, drop any detached
     tiles from the selection and anchor so Shift-click stays aligned with
     the displayed order. */
  document.addEventListener("folder-grouped", function () {
    if (!mounted) return;
    selected = selected.filter(function (t) { return document.contains(t); });
    if (anchor && !document.contains(anchor)) anchor = null;
    addGroupButtons();
    refresh();
  });

  document.addEventListener("folder-filter", function () {
    if (!mounted) return;
    updateGroupButtons();
  });

  /* the details pane asks before it opens a tile on a double tap: while a
     touch selection is being built, a double tap must not navigate away */
  window.MYFTP.touchSelecting = function () { return touchMode; };

  window.MYFTP.registerService("select", {
    mount: function () {
      mounted = true;
      selected = [];
      anchor = null;
      swallowClick = false;
      scrolled = false;
      pressHeld = false;
      setTouchMode(false);
      endMarquee();
      cancelPress();
      buildBar();
      addGroupButtons();
    },
    unmount: function () {
      mounted = false;
      selected = [];
      anchor = null;
      swallowClick = false;
      scrolled = false;
      pressHeld = false;
      setTouchMode(false);
      endMarquee();
      cancelPress();
      if (bar && bar.parentNode) bar.parentNode.removeChild(bar);
      bar = countEl = null;
    }
  });
})();
