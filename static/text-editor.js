/* myFTP in-page text editor for .txt / .srt / .java / .py / any text file.

   window.ED_SRC / window.ED_NAME are set by serve.py for the file page. A
   single-page view component: mount() opens the file against a freshly
   swapped textarea; the document Ctrl+F listener is bound once and no-ops
   while it is not the active view. */
(function () {
  "use strict";

  var MAX_BYTES = 5 * 1024 * 1024;
  var mounted = false;
  var box, area, gutter, info, status, searchBox, find, count, src;
  var state = { fontSize: 14, wrap: true, matches: [], index: -1 };

  function byId(id) { return document.getElementById(id); }

  function apply() {
    area.style.fontSize = state.fontSize + "px";
    gutter.style.fontSize = state.fontSize + "px";
    area.style.whiteSpace = state.wrap ? "pre-wrap" : "pre";
    area.style.overflowX = state.wrap ? "hidden" : "auto";
    drawGutter();
  }

  function drawGutter() {
    var lines = area.value.split("\n").length;
    var out = [];
    for (var i = 1; i <= lines; i++) out.push(i);
    gutter.textContent = out.join("\n");
    gutter.scrollTop = area.scrollTop;
  }

  function updateStatus() {
    var value = area.value;
    var lines = value.split("\n").length;
    status.textContent = lines + " lines  |  " + value.length + " chars";
    info.textContent = window.ED_NAME || "";
  }

  /* ---- load ---------------------------------------------------------- */
  async function load() {
    if (info) info.textContent = "loading...";
    try {
      var res = await fetch(src, { cache: "no-store" });
      var declared = Number(res.headers.get("content-length") || 0);
      if (!mounted) return;
      if (declared > MAX_BYTES) {
        area.value = "";
        if (info) info.textContent = "";
        status.textContent = "This file is too large for the editor "
          + "(" + Math.round(declared / 1048576) + " MB).";
        return;
      }
      var text = await res.text();
      if (!mounted) return;
      area.value = text.length > MAX_BYTES ? text.slice(0, MAX_BYTES) : text;
      apply();
      updateStatus();
    } catch (err) {
      if (mounted) status.textContent = "Could not load the file: " + err;
    }
  }

  /* ---- search -------------------------------------------------------- */
  function runFind() {
    var needle = find.value;
    state.matches = [];
    state.index = -1;
    if (count) count.textContent = "0 / 0";
    if (!needle) return;
    var haystack = area.value.toLowerCase();
    var target = needle.toLowerCase();
    var at = haystack.indexOf(target);
    while (at !== -1) {
      state.matches.push(at);
      at = haystack.indexOf(target, at + Math.max(1, target.length));
    }
    if (state.matches.length) {
      state.index = 0;
      var start = state.matches[0], end = start + needle.length;
      area.setSelectionRange(start, end);
      if (count) count.textContent = "1 / " + state.matches.length;
      var lineNo = area.value.slice(0, start).split("\n").length;
      area.scrollTop = Math.max(0, (lineNo - 3) * state.fontSize * 1.5);
      gutter.scrollTop = area.scrollTop;
    }
  }

  function revealMatch() {
    var start = state.matches[state.index];
    var end = start + find.value.length;
    area.focus();
    area.setSelectionRange(start, end);
    if (count) count.textContent = (state.index + 1) + " / " + state.matches.length;
    var line = area.value.slice(0, start).split("\n").length;
    var lineHeight = state.fontSize * 1.5;
    area.scrollTop = Math.max(0, (line - 3) * lineHeight);
    gutter.scrollTop = area.scrollTop;
  }

  function step(delta) {
    if (!state.matches.length) runFind();
    if (!state.matches.length) return;
    state.index = (state.index + delta) % state.matches.length;
    if (state.index < 0) state.index += state.matches.length;
    revealMatch();
  }

  /* ---- mount / unmount ------------------------------------------------ */

  function mount() {
    box = document.getElementById("editor");
    if (!box) { mounted = false; return; }
    mounted = true;
    src = window.ED_SRC;
    state = { fontSize: 14, wrap: true, matches: [], index: -1 };

    area = document.getElementById("ed-text");
    gutter = document.getElementById("ed-gutter");
    info = document.getElementById("ed-info");
    status = document.getElementById("ed-status");
    searchBox = document.getElementById("editor-search");
    find = document.getElementById("ed-find");
    count = document.getElementById("ed-count");

    area.addEventListener("scroll", function () {
      gutter.scrollTop = area.scrollTop;
    });
    area.addEventListener("input", function () {
      drawGutter();
      updateStatus();
    });

    byId("ed-wrap").addEventListener("click", function () {
      state.wrap = !state.wrap;
      apply();
    });
    byId("ed-fontplus").addEventListener("click", function () {
      state.fontSize = Math.min(24, state.fontSize + 1);
      apply();
    });
    byId("ed-fontminus").addEventListener("click", function () {
      state.fontSize = Math.max(10, state.fontSize - 1);
      apply();
    });
    byId("ed-copy").addEventListener("click", function () {
      var done = function () { byId("ed-copy").textContent = "Copied"; };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(area.value).then(function () {
          done();
          setTimeout(function () { byId("ed-copy").textContent = "Copy"; }, 1200);
        });
      } else {
        area.select();
        document.execCommand("copy");
        done();
      }
    });
   byId("ed-download").addEventListener("click", function () {
   window.MYFTP.download(src, { name: window.ED_NAME });
    });

    if (find) {
      find.addEventListener("input", runFind);
      find.addEventListener("keydown", function (e) {
        if (e.key === "Enter") { e.preventDefault(); step(e.shiftKey ? -1 : 1); }
        else if (e.key === "Escape") { e.preventDefault(); byId("ed-findclose").click(); }
      });
    }
    byId("ed-next").addEventListener("click", function () { step(1); });
    byId("ed-prev").addEventListener("click", function () { step(-1); });
    byId("ed-findclose").addEventListener("click", function () {
      searchBox.hidden = true;
      find.value = "";
      state.matches = [];
      state.index = -1;
      if (count) count.textContent = "0 / 0";
      area.setSelectionRange(0, 0);
      area.focus();
    });

    load();
  }

  function unmount() {
    mounted = false;
    box = area = gutter = info = status = searchBox = find = count = null;
  }

  /* ---- global listener, registered once ------------------------------ */

  document.addEventListener("keydown", function (e) {
    if (!mounted) return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
      e.preventDefault();
      searchBox.hidden = false;
      find.focus();
      find.select();
    }
  });

  window.MYFTP.registerView("text", { mount: mount, unmount: unmount });
})();
