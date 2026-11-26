/* my-ftp in-page PDF viewer (PDF.js), served by serve.py at /__static__/.
   window.PDF_URL must point at the raw PDF (served with Range support).

   Fluid view: every page is laid out in one scrolling column and only the
   pages near the viewport are rendered, so long documents stay light.

   Single-page view component: mount() opens the document against a freshly
   swapped stage and binds the toolbar; the document key listener and the
   window resize listener are bound once and no-op while it is not active. */
(function () {
  "use strict";

  var mounted = false;
  var stage, pageInput, totalLabel, zoomLabel, loading;
  var pagesWrap = null;
  var state = { pdf: null, page: 1, total: 0, zoom: 1.2, fitWidth: false,
                pages: [], scale: 1, building: false, rafPending: false };

  function fail() {
    if (stage) stage.hidden = true;
    var fallback = document.getElementById("pdf-fallback");
    if (fallback) fallback.hidden = false;
    var bar = document.querySelector(".pdf-toolbar");
    if (bar) bar.hidden = true;
  }

  function clampPage(n) {
    return Math.max(1, Math.min(state.total || 1, n | 0));
  }

  function on(id, fn) {
    var el = document.getElementById(id);
    if (el) el.addEventListener("click", fn);
  }

  function stageWidth() {
    return (stage.clientWidth || 800) - 24;
  }

  /* The page may never be wider than the stage, so there is no sideways
     scrolling: fit-width is the largest usable zoom. Spreads (double-width
     pages) are scaled down to fit as well. */
  function fitScaleFor(p) {
    return Math.max(0.05, stageWidth() / p.base.width);
  }
  function fitScale() {
    return state.pages.length ? fitScaleFor(state.pages[0]) : 1;
  }
  function applyScale() {
    if (!mounted || !state.pages.length) return;
    var cap = fitScale();
    var scale = state.fitWidth ? cap : Math.min(state.zoom, cap);
    for (var i = 0; i < state.pages.length; i++) {
      var p = state.pages[i];
      var v = p.page.getViewport({ scale: Math.min(scale, fitScaleFor(p)) });
      p.viewport = v;
      p.box.style.width = Math.floor(v.width) + "px";
      p.box.style.height = Math.floor(v.height) + "px";
      p.scale = scale;
      release(p);
    }
    state.scale = scale;
    if (zoomLabel) zoomLabel.textContent = Math.round(scale * 100) + "%";
    updateVisible();
  }

  function shrink(p) {
    if (p.canvas.width !== 1 || p.canvas.height !== 1) {
      p.canvas.width = 1;    // drop the bitmap, keep the element
      p.canvas.height = 1;
    }
  }
  function release(p) {
    p.rendered = false;
    p.released = true;
    if (p.pending) return;    // shrink once the in-flight render finishes
    shrink(p);
  }
  function ensure(p) {
    if (p.rendered || p.pending) return;
    p.released = false;
    p.pending = render(p).catch(function (err) {
      if (err && err.name !== "RenderingCancelledException") throw err;
    }).then(function () {
      p.pending = null;
      p.rendered = true;
      if (p.released) shrink(p);
    });
  }
  function render(p) {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var v = p.viewport;
    var w = Math.floor(v.width * dpr), h = Math.floor(v.height * dpr);
    if (p.canvas.width !== w || p.canvas.height !== h) {
      p.canvas.width = w;
      p.canvas.height = h;
    }
    var ctx = p.canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return p.page.render({ canvasContext: ctx, viewport: v }).promise
      .then(function () { p.rendered = true; })
      .catch(function (err) {
        if (err && err.name !== "RenderingCancelledException") throw err;
      });
  }

  /* ---- continuous view --------------------------------------------- */

  function updateVisible() {
    if (!mounted || !state.pages.length) return;
    var rect = stage.getBoundingClientRect();
    var top = rect.top, bottom = rect.bottom;
    for (var i = 0; i < state.pages.length; i++) {
      var p = state.pages[i];
      var r = p.box.getBoundingClientRect();
      if (r.bottom > top - rect.height && r.top < bottom + rect.height) {
        ensure(p);
      } else if (p.rendered) {
        release(p);
      }
    }
  }

  function updateCurrent() {
    if (!mounted || !state.pages.length) return;
    var rect = stage.getBoundingClientRect();
    var line = rect.top + Math.min(80, rect.height / 4);
    var current = 1;
    for (var i = 0; i < state.pages.length; i++) {
      if (state.pages[i].box.getBoundingClientRect().top <= line) {
        current = state.pages[i].num;
      } else break;
    }
    if (current !== state.page) {
      state.page = current;
      if (pageInput && document.activeElement !== pageInput) pageInput.value = current;
      var url = new URL(window.location.href);
      url.hash = "page=" + current;
      window.history.replaceState(null, "", url.toString());
    }
  }

  function refresh() {
    if (state.rafPending) return;
    state.rafPending = true;
    window.requestAnimationFrame(function () {
      state.rafPending = false;
      updateVisible();
      updateCurrent();
    });
  }

  function gotoPage(n) {
    var p = state.pages[clampPage(n) - 1];
    if (!p) return;
    var rect = stage.getBoundingClientRect();
    var target = rect.top + stage.scrollTop
      + (p.box.getBoundingClientRect().top - rect.top) - 8;
    stage.scrollTop = Math.max(0, target);
  }

  function scrollPages(delta) {
    var rect = stage.getBoundingClientRect();
    stage.scrollTop += Math.round(rect.height * delta);
  }

  function setZoom(z) {
    state.fitWidth = false;
    state.zoom = Math.max(0.25, Math.min(4, z));
    applyScale();
  }

  function fitWidth() {
    state.fitWidth = !state.fitWidth;
    applyScale();
  }

  /* ---- prev/next PDF file navigation --------------------------------- */

  function setupFileNav() {
    var nav = window.PDF_NAV;
    if (!nav || !nav.pdfs || nav.pdfs.length <= 1) return;
    var idx = nav.index || 0;
    var prevBtn = document.getElementById("pdf-file-prev");
    var nextBtn = document.getElementById("pdf-file-next");
    if (idx > 0 && prevBtn) {
      prevBtn.hidden = false;
      prevBtn.title = "Previous PDF: " + nav.pdfs[idx - 1].name;
      prevBtn.addEventListener("click", function () {
        window.MYFTP.navigate(nav.pdfs[idx - 1].href, { push: true });
      });
    }
    if (idx < nav.pdfs.length - 1 && nextBtn) {
      nextBtn.hidden = false;
      nextBtn.title = "Next PDF: " + nav.pdfs[idx + 1].name;
      nextBtn.addEventListener("click", function () {
        window.MYFTP.navigate(nav.pdfs[idx + 1].href, { push: true });
      });
    }
  }

  function controls() {
    on("pdf-prev", function () { gotoPage(state.page - 1); });
    on("pdf-next", function () { gotoPage(state.page + 1); });
    on("pdf-zoom-in", function () { setZoom((state.zoom || 1) * 1.2); });
    on("pdf-zoom-out", function () { setZoom((state.zoom || 1) / 1.2); });
    on("pdf-fit", fitWidth);
    on("pdf-native", function () {
      window.open(window.PDF_URL, "_blank", "noopener");
    });
    on("pdf-download", function () {
      window.location.href = window.PDF_URL;
    });

    if (pageInput) {
      pageInput.addEventListener("change", function () { gotoPage(pageInput.value); });
      pageInput.addEventListener("keydown", function (e) {
        if (e.key === "Enter") { gotoPage(pageInput.value); pageInput.blur(); }
      });
    }

    setupFileNav();
    stage.addEventListener("scroll", refresh, { passive: true });
  }

  /* ---- boot --------------------------------------------------------- */

  function buildPages() {
    pagesWrap = document.createElement("div");
    pagesWrap.id = "pdf-pages";
    stage.appendChild(pagesWrap);
    var chain = Promise.resolve();
    for (var n = 1; n <= state.total; n++) {
      (function (num) {
        chain = chain.then(function () {
          return state.pdf.getPage(num).then(function (page) {
            var box = document.createElement("div");
            box.className = "pdf-page";
            box.dataset.page = String(num);
            var c = document.createElement("canvas");
            box.appendChild(c);
            pagesWrap.appendChild(box);
            var base = page.getViewport({ scale: 1 });
            state.pages.push({ num: num, page: page, box: box, canvas: c,
                               base: base, viewport: null, rendered: false });
          });
        });
      }(n));
    }
    return chain;
  }

  async function mount() {
    stage = document.getElementById("pdf-stage");
    pageInput = document.getElementById("pdf-page");
    totalLabel = document.getElementById("pdf-total");
    zoomLabel = document.getElementById("pdf-zoom-label");
    loading = document.getElementById("pdf-loading");
    var pdfUrl = window.PDF_URL;
    if (!pdfUrl || !stage) { mounted = false; return; }
    mounted = true;
    state = { pdf: null, page: 1, total: 0, zoom: 1.2, fitWidth: false,
              pages: [], scale: 1, building: false, rafPending: false };
    pagesWrap = null;

    var pdfjs;
    try {
      pdfjs = await import("/__static__/pdfjs/pdf.min.mjs");
    } catch (err) {
      return fail();
    }
    if (!mounted) return;
    if (pdfjs.GlobalWorkerOptions) {
      pdfjs.GlobalWorkerOptions.workerSrc = "/__static__/pdfjs/pdf.worker.min.mjs";
    }
    try {
      var doc = await pdfjs.getDocument({ url: pdfUrl }).promise;
      if (!mounted) { doc.destroy(); return; }
      state.pdf = doc;
      state.total = doc.numPages;
      if (totalLabel) totalLabel.textContent = String(doc.numPages);
      if (loading && loading.parentNode) loading.parentNode.removeChild(loading);
      await buildPages();
      if (!mounted) return;
      controls();
      applyScale();
      var hash = parseInt((window.location.hash.match(/page=(\d+)/) || [])[1], 10);
      if (hash) {
        state.page = clampPage(hash);
        gotoPage(state.page);
      }
      refresh();
    } catch (err) {
      if (mounted) fail();
    }
  }

  function unmount() {
    mounted = false;
    if (state.pdf) { try { state.pdf.destroy(); } catch (e) {} }
    state.pdf = null;
    state.pages = [];
    if (pagesWrap && pagesWrap.parentNode) {
      pagesWrap.parentNode.removeChild(pagesWrap);
    }
    pagesWrap = null;
    stage = pageInput = totalLabel = zoomLabel = loading = null;
  }

  /* ---- global listeners, registered once ----------------------------- */

  document.addEventListener("keydown", function (e) {
    if (!mounted || !stage) return;
    var t = e.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA")) return;
    if (e.key === "ArrowLeft" || e.key === "PageUp") { scrollPages(-0.85); e.preventDefault(); }
    else if (e.key === "ArrowRight" || e.key === "PageDown" || e.key === " ") { scrollPages(0.85); e.preventDefault(); }
    else if (e.key === "ArrowUp") { scrollPages(-0.12); e.preventDefault(); }
    else if (e.key === "ArrowDown") { scrollPages(0.12); e.preventDefault(); }
    else if (e.key === "Home") { stage.scrollTop = 0; e.preventDefault(); }
    else if (e.key === "End") { stage.scrollTop = stage.scrollHeight; e.preventDefault(); }
    else if (e.key === "+" || e.key === "=") { setZoom((state.zoom || 1) * 1.2); }
    else if (e.key === "-") { setZoom((state.zoom || 1) / 1.2); }
    else if (e.key === "0") { fitWidth(); }
  });

  window.addEventListener("resize", function () {
    if (!mounted) return;
    if (state.fitWidth) applyScale(); else refresh();
  });

  window.MYFTP.registerView("pdf", { mount: mount, unmount: unmount });
})();
