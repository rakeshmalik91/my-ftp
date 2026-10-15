/* myFTP folder view controls: sort, live search and collapsed groups.

   This used to be an inline script in folder.html; as a view component the
   router can mount it on every folder it swaps in. Global listeners (the "/"
   shortcut and re-filtering after the music folders regroup) are registered
   exactly once and no-op while the view is not mounted; everything that talks
   to the listing re-queries the DOM inside mount(), so a fresh grid is always
   the one that is wired. Sorting and Direction change the URL through the
   router, which keeps them in history like any other navigation. */
(function () {
  "use strict";

  var KEY = "myftp.sort";
  var GK = "myftp.groups";
  var mounted = false;
  var box = null;
  var hrefTimer = 0;

  function params() { return new URLSearchParams(location.search); }

  function read(key) {
    try { return localStorage.getItem(key); } catch (e) { return null; }
  }
  function write(key, value) {
    try { localStorage.setItem(key, value); } catch (e) {}
  }

  function urlWith(extra) {
    var next = new URLSearchParams(location.search);
    Object.keys(extra).forEach(function (k) { next.set(k, extra[k]); });
    return location.pathname + (next.toString() ? "?" + next.toString() : "");
  }

  /* ---- search -------------------------------------------------------- */

  /* A file tile's own address mirrors what the listing is showing, so a file
     opened out of it - by click, by the details pane, or in a new tab with
     Ctrl-click, where the router is never involved - carries the sort and the
     search in force. The image and video viewers read that back to know which
     files the search left behind, which is what their arrows walk. A folder
     tile never does: walking into one opens a fresh listing, and a search
     inherited from here would only hide everything in it. */
  function syncTileHrefs() {
    hrefTimer = 0;
    var search = location.search;
    var tiles = document.querySelectorAll(".tile");
    for (var i = 0; i < tiles.length; i++) {
      var base = (tiles[i].dataset.href || "").split("?")[0];
      if (!base) continue;
      var qs = search;
      if (tiles[i].dataset.dir === "1") {
        // a folder keeps only the sort, never the search that filtered this
        // listing (the parent matched on names the child's files do not carry)
        var keep = new URLSearchParams(search);
        keep.delete("q");
        qs = keep.toString() ? "?" + keep.toString() : "";
      }
      var next = base + qs;
      tiles[i].dataset.href = next;
      tiles[i].setAttribute("href", next);
    }
  }

  /* Debounced: rewriting a folder's worth of addresses on every keystroke
     would be wasteful, and a click that arrives in between is covered by the
     router's own carrying of the term. */
  function syncTileHrefsSoon() {
    if (hrefTimer) clearTimeout(hrefTimer);
    hrefTimer = setTimeout(syncTileHrefs, 150);
  }

  function eachGroup(fn) {
    Array.prototype.forEach.call(
      document.querySelectorAll("details.group"), function (d) {
        var badge = d.querySelector(".gcount");
        if (badge && badge.dataset.total === undefined) {
          badge.dataset.total = badge.textContent;
        }
        fn(d, badge);
      });
  }

  function filter() {
    if (!box) return;
    syncTileHrefsSoon();
    var term = box.value.trim().toLowerCase();
    var shown = 0;
    var tiles = document.querySelectorAll(".tile");
    for (var i = 0; i < tiles.length; i++) {
      var name = tiles[i].querySelector(".tname");
      var text = (name ? name.textContent : "").toLowerCase();
      tiles[i].hidden = !!term && text.indexOf(term) === -1;
      if (!tiles[i].hidden) shown++;
    }
    eachGroup(function (d, badge) {
      var visible = d.querySelectorAll(".tile:not([hidden])").length;
      if (badge) {
        badge.textContent = term ? String(visible)
                                 : (badge.dataset.total || "");
      }
      d.hidden = !!term && !visible;
    });
    var empty = document.getElementById("search-empty");
    if (empty) empty.hidden = !term || shown > 0;
    var next = new URLSearchParams(location.search);
    if (term) next.set("q", term); else next.delete("q");
    var url = location.pathname
      + (next.toString() ? "?" + next.toString() : "");
    window.history.replaceState(null, "", url);
    document.dispatchEvent(new CustomEvent("folder-filter"));
  }

  /* ---- mount --------------------------------------------------------- */

  function mount() {
    mounted = true;
    var p = params();
    var current = (p.get("sort") || "name") + ":" + (p.get("order") || "asc");
    var stored = read(KEY);

    // this browser's own sort wins over the server-side default
    if (stored && stored !== current) {
      var parts = stored.split(":");
      window.MYFTP.navigate(urlWith({
        sort: parts[0] || "name", order: parts[1] || "asc" }),
        { push: false, replace: true });
    }

    box = document.getElementById("folder-search");

    var sel = document.getElementById("sort-key");
    if (sel) sel.addEventListener("change", function () {
      var order = (params().get("order") || "asc");
      write(KEY, sel.value + ":" + order);
      window.MYFTP.navigate(urlWith({ sort: sel.value, order: order }),
                            { push: true });
    });

    var dir = document.getElementById("sort-dir");
    if (dir) dir.addEventListener("click", function (e) {
      var m = /[?&]order=(asc|desc)/.exec(dir.getAttribute("href")) || [];
      e.preventDefault();
      var order = m[1] || "desc";
      write(KEY, (params().get("sort") || "name") + ":" + order);
      window.MYFTP.navigate(
        urlWith({ sort: params().get("sort") || "name", order: order }),
        { push: true });
    });

    // remember which date groups are collapsed
    var hidden = [];
    try { hidden = JSON.parse(read(GK) || "[]"); } catch (e) {}
    Array.prototype.forEach.call(
      document.querySelectorAll("details.group"), function (d) {
        var label = d.querySelector(".gname").textContent;
        d.open = hidden.indexOf(label) === -1;
        d.addEventListener("toggle", function () {
          var now = Array.prototype.filter.call(
            document.querySelectorAll("details.group"), function (x) {
              return !x.open;
            }).map(function (x) {
              return x.querySelector(".gname").textContent;
            });
          write(GK, JSON.stringify(now));
        });
      });

    if (box) {
      box.value = p.get("q") || "";
      if (box.value) filter();
      box.addEventListener("input", filter);
      box.addEventListener("keydown", function (e) {
        if (e.key === "Escape") { box.value = ""; filter(); }
        e.stopPropagation();               // the player's keys keep working
      });
    }
  }

  function unmount() {
    mounted = false;
    box = null;
  }

  /* ---- global listeners, registered once ----------------------------- */

  // a music folder may re-group after the listing mounts: re-apply the term
  document.addEventListener("folder-grouped", function () {
    if (mounted && box && box.value.trim()) filter();
  });

  // "/" jumps to the search box from anywhere (unless something is typed)
  document.addEventListener("keydown", function (e) {
    if (!mounted || !box || box.value) return;
    if (e.key !== "/") return;
    var t = e.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA"
              || t.tagName === "SELECT" || t.isContentEditable)) return;
    e.preventDefault();
    box.focus();
    box.select();
  });

  window.MYFTP.registerView("listing", { mount: mount, unmount: unmount });
})();
