/* myFTP in-page dialogs: About and Debug logs, opened over the current page. */
(function () {
  "use strict";

  function byId(id) { return document.getElementById(id); }

  function show(dlg, visible) {
    if (!dlg) return;
    dlg.hidden = !visible;
    if (visible) dlg.classList.add("open");
  }

  function wireClose(dlg) {
    if (!dlg) return;
    dlg.addEventListener("click", function (e) {
      if (e.target === dlg) show(dlg, false);
    });
    var closers = dlg.querySelectorAll("[data-dlg-close]");
    for (var i = 0; i < closers.length; i++) {
      closers[i].addEventListener("click", function () { show(dlg, false); });
    }
  }

  /* ---- About --------------------------------------------------------- */

  var aboutBtn = byId("about-btn");
  var aboutDlg = byId("about-dialog");
  wireClose(aboutDlg);

  function urlParam(name) {
    var m = new RegExp("[?&]" + name + "=").exec(location.search);
    return !!m;
  }

  async function openAbout() {
    show(aboutDlg, true);
    var body = byId("about-body");
    body.innerHTML = "Loading...";
    try {
      var res = await fetch("?about=1&json=1", { cache: "no-store" });
      var info = await res.json();
      var rows = [
        ["Version", info.version || "-"],
        ["Serving", info.serving || "-"],
        ["Address", info.address || "-"],
        ["Python", info.python || "-"],
      ];
      var html = rows.map(function (r) {
        return '<div class="about-row"><span>' + escapeHtml(r[0]) +
               '</span><span>' + escapeHtml(r[1]) + "</span></div>";
      }).join("");
      if (urlParam("about")) html += '<div class="about-row"><span></span><span>' +
        '<a href="?about" target="_blank" rel="noopener">Open as a full page</a>' +
        "</span></div>";
      body.innerHTML = html +
        '<p class="hint" style="margin-top:12px">&copy; Rakesh 2026<br>' +
        "Co-authored by: Stepfun Step 5<br>Licensed under the GNU GPL v3 " +
        '(see <code>LICENSE</code>).</p>';
    } catch (err) {
      body.textContent = "Could not load the details: " + err;
    }
  }

  /* ---- Debug logs ---------------------------------------------------- */

  var logsBtn = byId("logs-btn");
  var logsDlg = byId("logs-dialog");
  var logsFiles = byId("logs-files");
  var logsBox = byId("logs-box");
  var logsName = byId("logs-name");
  var logsRaw = byId("logs-raw");
  var logsDownload = byId("logs-download");
  var logsTimer = null;
  var logsCurrent = "";

  wireClose(logsDlg);

  function escapeHtml(text) {
    return String(text).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
               "'": "&#39;" }[c];
    });
  }

  function humanSize(n) {
    var units = ["B", "KB", "MB", "GB"], i = 0;
    while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
    return n.toFixed(i ? 1 : 0) + " " + units[i];
  }

  async function loadLogList() {
    logsFiles.innerHTML = '<p class="hint">Loading...</p>';
    try {
      var res = await fetch("?logs=1&files=1", { cache: "no-store" });
      var data = await res.json();
      var files = data.files || [];
      if (!files.length) {
        logsFiles.innerHTML = '<p class="hint">No log files yet.</p>';
        logsBox.textContent = "Nothing logged yet.";
        return;
      }
      logsFiles.innerHTML = "";
      files.forEach(function (f) {
        var a = document.createElement("a");
        a.href = "?logs=" + encodeURIComponent(f.name);
        a.textContent = f.name;
        a.addEventListener("click", function (e) {
          e.preventDefault();
          showLog(f.name);
        });
        logsFiles.appendChild(a);
        var meta = document.createElement("span");
        meta.className = "meta";
        meta.textContent = humanSize(f.size) + " - " + f.modified;
        logsFiles.appendChild(meta);
      });
      showLog(files[0].name);
    } catch (err) {
      logsFiles.innerHTML = '<p class="hint">Could not load the list.</p>';
    }
  }

  async function loadLogContent() {
    if (!logsCurrent) return;
    try {
      var res = await fetch("?logs=" + encodeURIComponent(logsCurrent)
                            + "&raw=1", { cache: "no-store" });
      var text = await res.text();
      var atBottom = logsBox.scrollTop + logsBox.clientHeight
        >= logsBox.scrollHeight - 40;
      logsBox.textContent = text || "(empty)";
      if (atBottom) logsBox.scrollTop = logsBox.scrollHeight;
    } catch (err) {
      logsBox.textContent = "Could not load the log: " + err;
    }
  }

  function showLog(name) {
    logsCurrent = name;
    var links = logsFiles.querySelectorAll("a");
    for (var i = 0; i < links.length; i++) {
      links[i].classList.toggle("current",
        links[i].textContent === name);
    }
    if (logsName) logsName.textContent = name;
    if (logsRaw) logsRaw.href = "?logs=" + encodeURIComponent(name) + "&raw=1";
    if (logsDownload) logsDownload.href =
      "?logs=" + encodeURIComponent(name) + "&raw=1&download=1";
    loadLogContent();
  }

  function openLogs() {
    show(logsDlg, true);
    loadLogList();
    if (logsTimer) clearInterval(logsTimer);
    logsTimer = setInterval(loadLogContent, 5000);
  }

  function closeLogs() {
    if (logsTimer) { clearInterval(logsTimer); logsTimer = null; }
  }

  /* About / Logs open by delegation: the buttons are re-created whenever the
     router swaps a new header in, so find them at click time. */
  document.addEventListener("click", function (e) {
    var t = e.target;
    if (!t || !t.closest) return;
    if (t.closest("#logs-btn")) openLogs();
    else if (t.closest("#about-btn")) openAbout();
  });
  if (logsDlg) logsDlg.addEventListener("click", function (e) {
    if (e.target === logsDlg) closeLogs();
  });
  var closers = logsDlg ? logsDlg.querySelectorAll("[data-dlg-close]") : [];
  for (var j = 0; j < closers.length; j++) {
    closers[j].addEventListener("click", closeLogs);
  }

  /* Escape closes whichever dialog is open */
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    if (aboutDlg && !aboutDlg.hidden) show(aboutDlg, false);
    if (logsDlg && !logsDlg.hidden) closeLogs();
    if (typeof showShareModal === "function") showShareModal(false);
  });

  /* open the dialog straight away when linked from ?logs= / ?about= */
  var params = new URLSearchParams(location.search);
  if (params.get("logs") !== null && logsBtn) openLogs();
  if (params.get("about") !== null && aboutBtn) openAbout();
})();
