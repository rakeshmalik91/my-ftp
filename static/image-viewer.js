/* my-ftp image viewer: step through every image in the folder.

   window.IMG_NAV = {images: [{name, href, src}], index} is rendered by
   serve.py from the parent folder listing; switching images only swaps the
   image source, so paging through a full card does not reload the page. */
(function () {
  "use strict";

  var nav = window.IMG_NAV;
  var img = document.getElementById("img-main");
  var stage = document.getElementById("img-stage");
  var prevBtn = document.getElementById("img-prev");
  var nextBtn = document.getElementById("img-next");
  var count = document.getElementById("img-count");
  if (!nav || !nav.images || !nav.images.length) return;
  var list = nav.images;
  var index = nav.index || 0;
  var note = null;

  function fail() {
    /* The file could not be decoded (no Pillow/ffmpeg for a raw format, or a
       damaged image): hide the broken image - its alt text would sit on top
       of the note - and say what happened instead. */
    if (note || !stage) return;
    if (img) {
      img.hidden = true;
      img.onerror = null;
    }
    note = document.createElement("p");
    note.className = "img-note";
    note.textContent = "This image cannot be displayed.";
    stage.appendChild(note);
  }

  function show(i) {
    index = (i + list.length) % list.length;
    var item = list[index];
    if (note && note.parentNode) note.parentNode.removeChild(note);
    note = null;
    if (img) {
      img.onerror = fail;
      img.hidden = false;
      img.src = item.src;
      img.alt = item.name;
    }
    document.title = "myFTP - " + item.name;
    if (count) {
      count.textContent = (index + 1) + " / " + list.length;
      count.hidden = false;
    }
    if (window.history && window.history.replaceState) {
      window.history.replaceState(null, "", item.href);
    }
    // decode the neighbours ahead of time so the next move is instant
    [index + 1, index - 1].forEach(function (n) {
      var pre = new Image();
      pre.src = list[(n + list.length) % list.length].src;
    });
  }

  if (list.length > 1) {
    if (prevBtn) {
      prevBtn.hidden = false;
      prevBtn.addEventListener("click", function () { show(index - 1); });
    }
    if (nextBtn) {
      nextBtn.hidden = false;
      nextBtn.addEventListener("click", function () { show(index + 1); });
    }
    if (count) {
      count.textContent = (index + 1) + " / " + list.length;
      count.hidden = false;
    }
  }
  if (img) {
    img.onerror = fail;          // the server-rendered src may fail too
    if (img.complete && !img.naturalWidth) fail();   // failed before us
  }

  /* desktop: the arrow keys; ignores typing in any field */
  document.addEventListener("keydown", function (e) {
    var tag = e.target && e.target.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      show(index - 1);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      show(index + 1);
    }
  });

  /* touch: a horizontal swipe anywhere on the page */
  var startX = null, startY = null;
  document.addEventListener("touchstart", function (e) {
    var t = e.changedTouches[0];
    startX = t.clientX;
    startY = t.clientY;
  }, { passive: true });
  document.addEventListener("touchend", function (e) {
    if (startX === null) return;
    var t = e.changedTouches[0];
    var dx = t.clientX - startX, dy = t.clientY - startY;
    startX = startY = null;
    if (list.length > 1 && Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy)) {
      show(index + (dx < 0 ? 1 : -1));
    }
  }, { passive: true });
})();
