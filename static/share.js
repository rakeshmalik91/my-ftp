/* myFTP share dialog: upload files or whole folders to <viewed folder>/SHARED/.

   The dialog persists across the single-page router, while the upload target
   is the folder currently open: the router retargets it with SHARE.setBase()
   on every navigation, and everything reads the current base at use time. The
   open button is wired by delegation so a freshly swapped header still works. */
(function () {
  "use strict";

  var modal = document.getElementById("share-modal");
  if (!modal) return;

  var closeBtn = document.getElementById("share-close");
  var filesInput = document.getElementById("share-files");
  var dirInput = document.getElementById("share-dir");
  var queue = document.getElementById("share-queue");
  var bar = document.getElementById("share-progress");
  var status = document.getElementById("share-status");
  var openShared = document.getElementById("share-open");
  var targetLabel = document.getElementById("share-target");
  var startBtn = document.getElementById("share-start");

  var pending = [];

  /* Uploads land in the SHARED folder of the folder being viewed; the home
     page, About and Logs have none. */
  function base() { return modal.getAttribute("data-base") || ""; }

  function openBtn() { return document.getElementById("upload-btn"); }

  function refreshTarget() {
    var b = base();
    var btn = openBtn();
    if (btn) btn.hidden = !b;                  // no uploads folder: no button
    var href = b ? b.replace(/\/+$/, "") + "/" : "";
    /* the hidden /__uploads__ route is shown as it reads everywhere else - the
       send icon and the "Uploads" name, no raw route and no extra text */
    var isUploads = b.indexOf("__uploads__") !== -1;
    var label = isUploads ? "Uploads" : href;
    if (targetLabel) {
      if (b && isUploads && window.svgIcon) {
        targetLabel.innerHTML = window.svgIcon("upload") + " Uploads";
      } else {
        targetLabel.textContent = b ? label : "";
      }
    }
    if (openShared) {
      openShared.setAttribute("href", href || "#");
      openShared.classList.add("hidden");
    }
  }

  function show(visible) {
    modal.hidden = !visible;
    if (visible) modal.classList.add("open");
  }

  function human(n) {
    var units = ["B", "KB", "MB", "GB", "TB"], i = 0;
    while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
    return n.toFixed(i ? 1 : 0) + " " + units[i];
  }

  function relPath(file) {
    return (file.webkitRelativePath || file.name).replace(/\\/g, "/");
  }

  function addFiles(list) {
    pending = [];
    queue.innerHTML = "";
    var total = 0;
    for (var i = 0; i < list.length; i++) {
      var rel = relPath(list[i]);
      pending.push({ file: list[i], rel: rel });
      total += list[i].size || 0;
      var li = document.createElement("li");
      li.textContent = rel;
      li.title = list[i].name;
      queue.appendChild(li);
    }
    status.textContent = pending.length
      ? pending.length + " file(s) selected (" + human(total) + ")"
      : "Nothing selected.";
    bar.style.width = "0%";
    if (startBtn) startBtn.disabled = pending.length === 0;
  }

  function upload(item) {
    return new Promise(function (resolve, reject) {
      var url = base() + "?share=" + encodeURIComponent(item.rel);
      var xhr = new XMLHttpRequest();
      xhr.open("POST", url, true);
      xhr.upload.onprogress = function (e) {
        if (e.lengthComputable) bar.style.width = (e.loaded / e.total * 100) + "%";
      };
      xhr.onload = function () {
        if (xhr.status >= 200 && xhr.status < 300) resolve(xhr.responseText);
        else reject(new Error(xhr.responseText || ("HTTP " + xhr.status)));
      };
      xhr.onerror = function () { reject(new Error("network error")); };
      xhr.send(item.file);
    });
  }

  async function run() {
    if (!pending.length) return;
    if (startBtn) startBtn.disabled = true;
    var done = 0, failed = 0, lastOk = "";
    for (var i = 0; i < pending.length; i++) {
      status.textContent = "Uploading " + (i + 1) + " / " + pending.length
        + " - " + pending[i].rel;
      try {
        await upload(pending[i]);
        done++;
        lastOk = pending[i].rel;
        queue.children[i].classList.add("ok");
      } catch (err) {
        failed++;
        queue.children[i].classList.add("fail");
        queue.children[i].title = String(err);
      }
      bar.style.width = ((i + 1) / pending.length * 100) + "%";
    }
    status.textContent = "Done: " + done + " uploaded"
      + (failed ? ", " + failed + " failed" : "")
      + (lastOk ? " (last: " + lastOk.split("/").pop() + ")" : "") + ".";
    if (done && openShared) openShared.classList.remove("hidden");
    if (startBtn) startBtn.disabled = false;
  }

  /* the open button lives in the (swappable) header, so it is delegated */
  document.addEventListener("click", function (e) {
    var t = e.target;
    if (!t || !t.closest) return;
    if (t.closest("#upload-btn")) { refreshTarget(); show(true); }
  });
  if (closeBtn) closeBtn.addEventListener("click", function () { show(false); });
  modal.addEventListener("click", function (e) {
    if (e.target === modal) show(false);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && !modal.hidden) show(false);
  });

  if (startBtn) startBtn.addEventListener("click", run);
  if (filesInput) filesInput.addEventListener("change", function () {
    dirInput.value = "";
    addFiles(filesInput.files);
  });
  if (dirInput) dirInput.addEventListener("change", function () {
    filesInput.value = "";
    addFiles(dirInput.files);
  });

  refreshTarget();

  window.SHARE = {
    setBase: function (b) {
      modal.setAttribute("data-base", b || "");
      refreshTarget();
    }
  };
})();
