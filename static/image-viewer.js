/* my-ftp image viewer: step through every image in the folder, and zoom.

   window.IMG_NAV = {images: [{name, href, src}], index} is rendered by
   serve.py from the parent folder listing; switching images only swaps the
   image source, so paging through a full card does not reload the page.

   While an image is zoomed in it is positioned and sized in pixels inside
   the stage (instead of being fitted by CSS), which is what lets the wheel,
   a pinch and a double click/tap all zoom around the pointer, and dragging
   pan the result.

   It is a single-page view component: the router mounts it on an image page
   and unmounts on the next hop. The element listeners are re-bound each
   mount; the document key/touch listeners are bound once and no-op while it
   is not the active view. */
(function () {
  "use strict";

  var MIN_ZOOM = 1, MAX_ZOOM = 8;
  var zoom = { live: false, z: 1, baseW: 0, baseH: 0, w: 0, h: 0, tx: 0, ty: 0 };
  var pointers = new Map();
  var pinch = null;
  var drag = null;
  var note = null;
  var startX = null, startY = null, lastTap = 0, tapX = 0, tapY = 0;
  var suppressDblClick = 0;         // set after a touch double-tap zoom
  var NAV_EDGE = 72;                     // px of each side kept for the arrows

  var mounted = false;
  var nav = null, list = [], index = 0;
  var img, stage, prevBtn, nextBtn, count, zoomBar, zoomInBtn, zoomOutBtn,
      zoomFitBtn, zoomLevel, spinner;
  // slideshow: play each image for a few seconds, then advance
  var SLIDE_MS = 5000;
  var slideshow = false, slidePaused = false, slideTimer = null;
  var slideBar = null, slidePlayBtn = null, slideProg = null;

  /* Phones resize the *visible* area when their toolbars show and hide (dv*/
  /* units track this, but not live and not in every browser), so the stage is
     pinned to what window.visualViewport reports as visible, leaving the
     header to keep its share. This is what keeps the image and its arrows and
     zoom bar on screen instead of spilling under or past the browser chrome. */
  var HEADROOM = 96;             // header allowance when a measurement is 0
  function fitStage() {
    if (!mounted || !stage) return;
    var vv = window.visualViewport;
    var vw = vv ? vv.width : window.innerWidth;
    var vh = vv ? (vv.height + (vv.offsetTop || 0)) : window.innerHeight;
    var topbar = document.querySelector("header.topbar");
    var top = topbar ? topbar.getBoundingClientRect().bottom : 0;
    stage.style.height = Math.max(80, Math.floor(vh - Math.max(top, 0))) + "px";
    stage.style.width = Math.floor(Math.max(vw, window.innerWidth)) + "px";
  }

  function measure() {
    if (!img || !stage || !img.naturalWidth) return false;
    var sw = stage.clientWidth, sh = stage.clientHeight;
    if (!sw || !sh) return false;
    var fit = Math.min(sw / img.naturalWidth, sh / img.naturalHeight);
    zoom.baseW = Math.max(1, Math.floor(img.naturalWidth * fit));
    zoom.baseH = Math.max(1, Math.floor(img.naturalHeight * fit));
    return true;
  }

  function applyZoom() {
    if (!zoom.live) return;
    img.style.width = zoom.w + "px";
    img.style.height = zoom.h + "px";
    img.style.transform = "translate(" + zoom.tx + "px," + zoom.ty + "px)";
    stage.classList.toggle("zoomed", zoom.z > 1);
    if (zoomLevel) {
      zoomLevel.textContent = Math.round(zoom.z * 100) + "%";
    }
    if (zoomBar) zoomBar.hidden = false;
  }

  function clampPan() {
    var sw = stage.clientWidth, sh = stage.clientHeight;
    zoom.tx = zoom.w <= sw ? Math.round((sw - zoom.w) / 2)
                           : Math.min(0, Math.max(sw - zoom.w, zoom.tx));
    zoom.ty = zoom.h <= sh ? Math.round((sh - zoom.h) / 2)
                           : Math.min(0, Math.max(sh - zoom.h, zoom.ty));
  }

  function ensureLive() {
    if (zoom.live) return true;
    if (!measure()) return false;
    zoom.live = true;
    stage.classList.add("zooming");
    return true;
  }

  function fitZoom() {
    if (!ensureLive()) return;
    zoom.z = 1;
    zoom.w = zoom.baseW;
    zoom.h = zoom.baseH;
    clampPan();                     // centres while the image fits
    applyZoom();
  }

  function setZoom(next, cx, cy) {
    if (!ensureLive()) return;
    if (zoom.z === 1) fitZoom();    // start from the fitted state
    var z = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, next));
    var factor = z / zoom.z;
    if (cx === undefined) cx = stage.clientWidth / 2;
    if (cy === undefined) cy = stage.clientHeight / 2;
    zoom.z = z;
    zoom.w = Math.round(zoom.baseW * z);
    zoom.h = Math.round(zoom.baseH * z);
    // keep the point under the pointer where it is
    zoom.tx = cx - (cx - zoom.tx) * factor;
    zoom.ty = cy - (cy - zoom.ty) * factor;
    clampPan();
    applyZoom();
  }

  function resetZoom() {
    zoom.live = false;
    zoom.z = 1;
    if (img) {
      img.style.width = "";
      img.style.height = "";
      img.style.transform = "";
    }
    if (stage) {
      stage.classList.remove("zooming", "zoomed", "dragging");
    }
    if (zoomBar) zoomBar.hidden = true;
    pointers.clear();
    pinch = null;
    drag = null;
  }

  function fail() {
    /* The file could not be decoded (no Pillow/ffmpeg for a raw format, or a
       damaged image): hide the broken image - its alt text would sit on top
       of the note - and say what happened instead. */
    hideSpinner();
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

  /* A spinner while the (server-reduced) image is in flight, so a big file
     does not look like a blank stage. */
  function showSpinner() { if (spinner) spinner.hidden = false; }
  function hideSpinner() { if (spinner) spinner.hidden = true; }

  function show(i) {
    index = (i + list.length) % list.length;
    var item = list[index];
    if (note && note.parentNode) note.parentNode.removeChild(note);
    note = null;
    resetZoom();
    if (img) {
      img.onload = hideSpinner;
      img.onerror = fail;
      img.hidden = false;
      showSpinner();
      img.src = item.src;
      img.alt = item.name;
    }
    document.title = "myFTP - " + item.name;
    if (count) {
      count.textContent = (index + 1) + " / " + list.length;
      count.hidden = false;
    }
    if (window.history && window.history.replaceState) {
      // a slideshow keeps ?slideshow=1 in the address bar so a refresh stays a
      // slideshow, and Back leaves it rather than stepping through images; the
      // URL an entry carries is the listing it was opened from (sort, search),
      // so the flag is appended to that rather than replacing it
      var url = item.href;
      if (slideshow) url += (url.indexOf("?") === -1 ? "?" : "&") + "slideshow=1";
      window.history.replaceState(null, "", url);
    }
    // decode the neighbours ahead of time so the next move is instant
    [index + 1, index - 1].forEach(function (n) {
      var pre = new Image();
      pre.src = list[(n + list.length) % list.length].src;
    });
    if (slideshow) scheduleSlide();      // each image gets its full turn
  }

  /* ---- slideshow ------------------------------------------------------ */

  function restartProgress() {
    if (!slideProg) return;
    slideProg.style.animation = "none";
    void slideProg.offsetWidth;          // reflow so the animation restarts
    slideProg.style.animation = "";
  }

  function scheduleSlide() {
    clearTimeout(slideTimer);
    if (slideshow && !slidePaused) {
      restartProgress();
      slideTimer = setTimeout(function () { show(index + 1); }, SLIDE_MS);
    }
  }

  function setSlidePaused(paused) {
    slidePaused = paused;
    if (slidePlayBtn) {
      slidePlayBtn.innerHTML = window.svgIcon ? window.svgIcon(paused ? "play" : "pause") : "";
      slidePlayBtn.title = paused ? "Play" : "Pause";
    }
    if (paused) {
      clearTimeout(slideTimer);
      if (slideProg) slideProg.style.animationPlayState = "paused";
    } else {
      scheduleSlide();
    }
  }

  function endSlideshow() {
    // leave the slideshow and go back to the folder it was started from
    var folder = (list[index].href || "").split("?")[0].replace(/\/[^/]*$/, "");
    clearTimeout(slideTimer);
    slideshow = false;
    if (window.MYFTP && window.MYFTP.navigate) {
      window.MYFTP.navigate(folder + "/", { push: true });
    }
  }

  function buildSlideBar() {
    slideBar = document.createElement("div");
    slideBar.className = "img-slideshow";
    var track = document.createElement("div");
    track.className = "img-slide-prog";
    slideProg = document.createElement("div");
    slideProg.className = "img-slide-fill";
    track.appendChild(slideProg);
    var row = document.createElement("div");
    row.className = "img-slide-row";
    slidePlayBtn = document.createElement("button");
    slidePlayBtn.type = "button";
    slidePlayBtn.className = "img-slide-btn";
    slidePlayBtn.innerHTML = window.svgIcon ? window.svgIcon("pause") : "";
    slidePlayBtn.title = "Pause";
    slidePlayBtn.onclick = function () { setSlidePaused(!slidePaused); };
    var stop = document.createElement("button");
    stop.type = "button";
    stop.className = "img-slide-btn";
    stop.innerHTML = window.svgIcon ? window.svgIcon("x") : "";
    stop.title = "End slideshow";
    stop.onclick = endSlideshow;
    var label = document.createElement("span");
    label.className = "img-slide-label";
    label.textContent = "Slideshow";
    row.appendChild(slidePlayBtn);
    row.appendChild(stop);
    row.appendChild(label);
    slideBar.appendChild(track);
    slideBar.appendChild(row);
    stage.appendChild(slideBar);
  }

  /* ---- mount / unmount ------------------------------------------------ */

  /* The arrows walk what the listing showed. A folder filtered by search
     keeps that filter here, so the next image is the next match rather than the
     next file the search had hidden: the listing's own rule is a case-folded
     substring match on the name, which is what ?q= holds. */
  function searchFiltered(items) {
    var term = "";
    try {
      term = (new URLSearchParams(location.search).get("q") || "").trim();
    } catch (err) { return items; }
    if (!term) return items;
    term = term.toLowerCase();
    var kept = items.filter(function (item) {
      return (item.name || "").toLowerCase().indexOf(term) !== -1;
    });
    // a file that no longer matches (the term moved on since) is still the
    // one being looked at: fall back to the whole folder rather than lose it
    return kept.length ? kept : items;
  }

  function mount() {
    if (slideTimer) { clearTimeout(slideTimer); slideTimer = null; }
    nav = window.IMG_NAV;
    if (!nav || !nav.images || !nav.images.length) { mounted = false; return; }
    slideshow = !!nav.slideshow;
    slidePaused = false;
    list = searchFiltered(nav.images);
    index = list.indexOf(nav.images[nav.index || 0]);
    if (index === -1) index = 0;
    zoom = { live: false, z: 1, baseW: 0, baseH: 0, w: 0, h: 0, tx: 0, ty: 0 };
    pointers = new Map();
    pinch = null; drag = null; note = null;

    img = document.getElementById("img-main");
    stage = document.getElementById("img-stage");
    prevBtn = document.getElementById("img-prev");
    nextBtn = document.getElementById("img-next");
    count = document.getElementById("img-count");
    zoomBar = document.getElementById("img-zoombar");
    zoomInBtn = document.getElementById("img-zoom-in");
    zoomOutBtn = document.getElementById("img-zoom-out");
    zoomFitBtn = document.getElementById("img-zoom-fit");
    zoomLevel = document.getElementById("img-zoom-level");
    mounted = true;

    // a centred spinner, tucked under everything, shown while the image loads
    spinner = document.createElement("div");
    spinner.className = "img-spinner";
    spinner.hidden = true;
    stage.appendChild(spinner);

    // the server-rendered first image may still be in flight on mount
    if (img) {
      img.onload = hideSpinner;
      if (img.complete && img.naturalWidth) {
        hideSpinner();
      } else {
        showSpinner();
      }
    }

    // wheel / trackpad pinch both arrive as wheel; zoom around the pointer
    stage.addEventListener("wheel", function (e) {
      if (!mounted) return;
      if (!img || !img.naturalWidth) return;
      e.preventDefault();
      var rect = stage.getBoundingClientRect();
      var factor = Math.exp(-e.deltaY * 0.0018);
      setZoom(zoom.z * factor, e.clientX - rect.left, e.clientY - rect.top);
    }, { passive: false });

    stage.addEventListener("dblclick", function (e) {
      // a touch double-tap already zoomed in the touchend handler and the
      // browser then also fires dblclick - ignore it or the zoom flickers
      if (Date.now() - suppressDblClick < 500) return;
      var rect = stage.getBoundingClientRect();
      var x = e.clientX - rect.left;
      if (x < NAV_EDGE || x > rect.width - NAV_EDGE) {
        return;                            // over a nav button: not a zoom
      }
      if (zoom.z > 1) fitZoom();
      else setZoom(2.5, x, e.clientY - rect.top);
    });

    function localPoint(clientX, clientY) {
      var rect = stage.getBoundingClientRect();
      return { x: clientX - rect.left, y: clientY - rect.top };
    }
    function pinchState() {
      var pts = Array.from(pointers.values());
      var a = pts[0], b = pts[1];
      var mid = localPoint((a.x + b.x) / 2, (a.y + b.y) / 2);
      return { dist: Math.hypot(a.x - b.x, a.y - b.y) || 0, mid: mid };
    }

    stage.addEventListener("pointerdown", function (e) {
      if (!mounted) return;
      if (!img || !img.naturalWidth) return;
      if (e.target && e.target.closest && e.target.closest("button")) return;
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pointers.size === 2) {
        pinch = pinchState();
        drag = null;                 // two fingers: zoom, not pan
      } else if (pointers.size === 1) {
        drag = { x: e.clientX, y: e.clientY };
      }
      try { stage.setPointerCapture(e.pointerId); } catch (err) {}
    });

    stage.addEventListener("pointermove", function (e) {
      if (!mounted) return;
      if (!pointers.has(e.pointerId)) return;
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pointers.size >= 2) {
        if (!pinch) pinch = pinchState();
        var now = pinchState();
        if (pinch.dist > 4 && now.dist > 4) {
          setZoom(zoom.z * (now.dist / pinch.dist), now.mid.x, now.mid.y);
        }
        pinch = now;
        return;
      }
      if (!drag) return;
      var dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag.x = e.clientX;
      drag.y = e.clientY;
      if (zoom.live && zoom.z > 1) {
        stage.classList.add("dragging");
        zoom.tx += dx;
        zoom.ty += dy;
        clampPan();
        applyZoom();
      }
    });

    function endPointer(e) {
      pointers.delete(e.pointerId);
      if (pointers.size < 2) pinch = null;
      if (pointers.size === 1) {
        var left = Array.from(pointers.values())[0];
        drag = { x: left.x, y: left.y };
      } else if (!pointers.size) {
        drag = null;
        stage.classList.remove("dragging");
      }
    }
    stage.addEventListener("pointerup", endPointer);
    stage.addEventListener("pointercancel", endPointer);

    if (img) {
      img.setAttribute("draggable", "false");
      img.ondragstart = function (e) { e.preventDefault(); };
    }

    zoomInBtn && (zoomInBtn.onclick = function () { setZoom(zoom.z * 1.4); });
    zoomOutBtn && (zoomOutBtn.onclick = function () { setZoom(zoom.z / 1.4); });
    zoomFitBtn && (zoomFitBtn.onclick = fitZoom);

    if (list.length > 1) {
      if (prevBtn) {
        prevBtn.hidden = false;
        prevBtn.onclick = function () { show(index - 1); };
      }
      if (nextBtn) {
        nextBtn.hidden = false;
        nextBtn.onclick = function () { show(index + 1); };
      }
      if (count) {
        count.textContent = (index + 1) + " / " + list.length;
        count.hidden = false;
      }
    } else {
      if (prevBtn) prevBtn.hidden = true;
      if (nextBtn) nextBtn.hidden = true;
      if (count) count.hidden = true;
    }
    if (img) {
      img.onerror = fail;          // the server-rendered src may fail too
      if (img.complete && !img.naturalWidth) fail();   // failed before us
    }
    document.title = "myFTP - " + list[index].name;
    if (count && list.length > 1) {
      count.textContent = (index + 1) + " / " + list.length;
      count.hidden = false;
    }
    if (window.history && window.history.replaceState) {
      var href = list[index].href;
      if (slideshow) {
        href += (href.indexOf("?") === -1 ? "?" : "&") + "slideshow=1";
      }
      window.history.replaceState(null, "", href);
    }
    // decode the neighbours ahead of time so the next move is instant
    [index + 1, index - 1].forEach(function (n) {
      var pre = new Image();
      pre.src = list[(n + list.length) % list.length].src;
    });
    fitStage();
    if (slideshow) {
      buildSlideBar();
      scheduleSlide();
    }
  }

  function unmount() {
    mounted = false;
    if (stage) { stage.style.height = ""; stage.style.width = ""; }
    if (slideTimer) { clearTimeout(slideTimer); slideTimer = null; }
    if (slideBar && slideBar.parentNode) slideBar.parentNode.removeChild(slideBar);
    slideshow = false;
    slideBar = slideProg = slidePlayBtn = null;
    img = stage = prevBtn = nextBtn = count = null;
    zoomBar = zoomInBtn = zoomOutBtn = zoomFitBtn = zoomLevel = null;
    spinner = null;
    pointers = new Map();
    pinch = null; drag = null; note = null;
    startX = startY = null;
  }

  /* ---- global listeners, registered once ----------------------------- */

  /* Escape leaves the viewer for the folder the image was opened from: the
     file's own URL is the folder's with one segment and the viewer hash on the
     end, so the folder comes back with the sort and the search it was left
     with. */
  function openParentFolder() {
    var parent = location.pathname.replace(/[^/]*\/?$/, "");
    if (!parent) parent = "/";               // a file right under a share root
    window.MYFTP.navigate(parent + location.search, { push: true });
  }

  function onNavButton(target) {
    return target && target.closest
      && target.closest(".img-nav") !== null;
  }

  /* desktop: the arrow keys move, +/- zoom, 0 fits; in a slideshow space
     pauses and Escape ends it */
  document.addEventListener("keydown", function (e) {
    if (!mounted || !stage) return;
    var tag = e.target && e.target.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (slideshow && e.key === " ") {
      e.preventDefault();
      setSlidePaused(!slidePaused);
      return;
    }
    if (slideshow && e.key === "Escape") {
      e.preventDefault();
      endSlideshow();
      return;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      openParentFolder();
      return;
    }
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      if (slideshow) setSlidePaused(true);   // a manual step stops the timer
      show(index - 1);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      if (slideshow) setSlidePaused(true);
      show(index + 1);
    } else if (e.key === "+" || e.key === "=") {
      e.preventDefault();
      setZoom(zoom.z * 1.4);
    } else if (e.key === "-" || e.key === "_") {
      e.preventDefault();
      setZoom(zoom.z / 1.4);
    } else if (e.key === "0") {
      e.preventDefault();
      fitZoom();
    }
  });

  document.addEventListener("touchstart", function (e) {
    if (!mounted) return;
    if (e.touches.length !== 1) {
      startX = startY = null;      // a pinch: not a tap or a swipe
      return;
    }
    var t = e.touches[0];
    startX = t.clientX;
    startY = t.clientY;
  }, { passive: true });

  document.addEventListener("touchend", function (e) {
    if (!mounted || !stage) return;
    if (startX === null) {
      if (e.touches.length > 1) startX = startY = null;
      return;
    }
    var t = e.changedTouches[0];
    var dx = t.clientX - startX, dy = t.clientY - startY;
    startX = startY = null;
    var moved = Math.abs(dx) + Math.abs(dy);
    var now = Date.now();
    if (onNavButton(e.target)) {
      lastTap = 0;                   // a tap on an arrow is navigation only
      return;
    }
    var rect = stage.getBoundingClientRect();
    var x = t.clientX - rect.left;
    if (moved < 12 && now - lastTap < 320
        && Math.hypot(t.clientX - tapX, t.clientY - tapY) < 40) {
      lastTap = 0;                       // a double tap, not two of them
      if (x < NAV_EDGE || x > rect.width - NAV_EDGE) {
        return;                          // beside an arrow: navigate, don't zoom
      }
      suppressDblClick = Date.now();     // so the synthesised dblclick is ignored
      if (zoom.z > 1) fitZoom();
      else setZoom(2.5, x, t.clientY - rect.top);
      return;
    }
    lastTap = moved < 12 ? now : 0;
    tapX = t.clientX;
    tapY = t.clientY;
    if (list.length > 1 && zoom.z === 1
        && Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy)) {
      show(index + (dx < 0 ? 1 : -1));
    }
  }, { passive: true });

  /* the image box follows the size of the window */
  function refit() { fitStage(); if (zoom.live) fitZoom(); }
  window.addEventListener("resize", function () {
    if (!mounted) return;
    if (zoom.live) fitZoom(); else refit();
  });
  /* and the phone's toolbar expanding/collapsing changes the visible area too */
  if (window.visualViewport && window.visualViewport.addEventListener) {
    window.visualViewport.addEventListener("resize", function () {
      if (mounted) refit();
    });
  }

  window.MYFTP.registerView("image", { mount: mount, unmount: unmount });
})();
