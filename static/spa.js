/* myFTP single-page shell + router.

   The app is one document that never reloads while you browse: navigation
   fetches the next page and swaps only the changing region, so the audio
   player keeps playing across folders and files, the address bar stays
   truthful on every state, and the Back/Forward buttons work.

   Server rendering is untouched - serve.py still returns complete pages, so a
   cold load, a refresh and a shared link all work, and JS-disabled use still
   sees content. This script upgrades whatever page it loads into a shell:

     - a few nodes are persistent and only ever exist once: the music player
       (#music-pop / #mp-overlay) and the modals (share / about / logs). They
       are lifted out of the swappable region so their live elements - the
       <audio> element above all - survive a navigation untouched;
     - everything else is wrapped in #spa-view and replaced on each hop;
     - each page's own inline data scripts (window.IMG_NAV, MUSIC_NAV, ...)
       are re-run against the new markup so the viewers and the player pick
       up the fresh data through the component hooks below.

   Modules register views and services with MYFTP and the router mounts the
   right one after every navigation. */
(function () {
  "use strict";

  /* Nodes kept across navigation; if the live document lacks one but the
     incoming page has it (the music player, the first time it is opened), it
     is moved into the persistent layer instead of being thrown away. */
  var PERSIST = ["#music-pop", "#mp-overlay", "#share-modal",
                 "#about-dialog", "#logs-dialog"];

  /* Modules that already run once; their <script src> is never re-executed
     when a fresh page is swapped in. */
  var MODULE_SRC = [
    "dialogs.js", "details-panel.js", "header.js", "folder-inference.js",
    "select.js", "listing.js", "image-viewer.js",
    "video-player.js", "pdf-viewer.js", "text-editor.js", "music-player.js",
    "confirm-download.js",
    "spa.js"
  ].map(function (f) { return "/__static__/" + f; });

  /* Data globals a page may set; cleared before its scripts are re-run so a
     view that is not on the new page reads "absent" rather than stale data. */
  var DATA_KEYS = ["MUSIC_NAV", "IMG_NAV", "VP_SRC", "VP_SUBS", "VP_TRANSCODE",
                   "VP_NATIVE_SRC", "VP_CONVERTED", "VP_NAV", "PDF_URL",
                   "ED_SRC", "ED_NAME"];

  /* A query that answers with a file, an action or a non-SPA page: never
     routed through the client shell. */
  var NON_PAGE = ["raw", "zip", "jpg", "meta", "infer", "durations", "share",
                  "transcode", "scale", "frame", "about", "logs", "download"];

  var views = {};        // name -> {mount, unmount}, exactly one active
  var services = {};     // name -> {mount, unmount}, mounted by need
  var activeView = null;
  var activeServices = {};
  var view = null;       // #spa-view
  var persist = null;    // #spa-persist
  var navToken = 0;      // drops a navigation another one has overtaken
  var hopHooks = [];     // background work to kill the moment a hop starts
  var loadBox = null, loadPath = null, loadTimer = 0;

  /* Some folders answer slowly: a listing of many files to size and group,
     the first look at a tree of images to classify, a video to convert. A
     click that seems to do nothing reads as a broken app, so a hop shows what
     it is waiting for - and hides it the moment the answer lands, or leaves it
     to the browser while a full load of its own takes over. */
  function loadingLabel(url) {
    var path;
    try {
      path = decodeURIComponent(new URL(url, location.href).pathname);
    } catch (err) {
      return "";
    }
    if (path.length > 66) path = path.slice(0, 30) + "\u2026" + path.slice(-30);
    return path;
  }

  function showLoading(url) {
    if (!loadBox) {
      loadBox = document.createElement("div");
      loadBox.id = "spa-loading";
      loadBox.hidden = true;
      var card = document.createElement("div");
      card.className = "spa-loading-card";
      var spin = document.createElement("span");
      spin.className = "spa-loading-spin";
      var text = document.createElement("p");
      text.className = "spa-loading-text";
      text.textContent = "Loading\u2026";
      loadPath = document.createElement("p");
      loadPath.className = "spa-loading-path";
      card.appendChild(spin);
      card.appendChild(text);
      card.appendChild(loadPath);
      loadBox.appendChild(card);
      (document.body || document.documentElement).appendChild(loadBox);
    }
    loadPath.textContent = loadingLabel(url);
    loadBox.hidden = false;
  }

  function hideLoading() {
    if (loadTimer) { clearTimeout(loadTimer); loadTimer = 0; }
    if (loadBox) loadBox.hidden = true;
  }

  var api = {
    registerView: function (name, def) { views[name] = def; },
    registerService: function (name, def) { services[name] = def; },
    navigate: function (url, opts) { go(url, opts); },
    /* the indicator a hop shows while it waits, for whatever else asks the
       server for something slow (the same look, one place) */
    loading: { show: showLoading, hide: hideLoading },
    /* The outgoing page's background work - the thumbnails of a folder being
       left, its folder walk - is dead weight from the first click, and it sits
       on the browser's per-host connections until it finishes: a folder of raw
       images holds every one of them and the navigation fetch queues behind it,
       so clicking a folder or a crumb does nothing. Registered here, it is
       killed before that fetch goes out, which frees the connections again. */
    onHopStart: function (fn) { hopHooks.push(fn); },
    // run/persist are filled in by the router below
  };
  window.MYFTP = api;

  function setView(name) {
    if (activeView === name) return;
    if (activeView && views[activeView] && views[activeView].unmount) {
      try { views[activeView].unmount(); } catch (e) {}
    }
    activeView = name;
    if (name && views[name] && views[name].mount) {
      try { views[name].mount(); } catch (e) {}
    }
  }

  function mountService(name) {
    if (activeServices[name] || !services[name]) return;
    activeServices[name] = true;
    try { services[name].mount(); } catch (e) {}
  }

  function unmountService(name) {
    if (!activeServices[name] || !services[name]) return;
    activeServices[name] = false;
    if (services[name].unmount) { try { services[name].unmount(); } catch (e) {} }
  }

  function unmountAll() {
    setView(null);
    Object.keys(activeServices).forEach(function (n) { unmountService(n); });
  }

  /* Which viewer (or the listing) a parsed page is. A single audio file opens
     the player but shows no viewer body, so it is none. */
  function detect(root) {
    if (root.querySelector("#img-main") || root.querySelector(".img-stage"))
      return "image";
    if (root.querySelector("#vp-video") || root.querySelector(".vplayer"))
      return "video";
    if (root.querySelector("#pdf-stage")) return "pdf";
    if (root.querySelector("#editor")) return "text";
    if (root.querySelector(".groups") || root.querySelector(".homegrid")
        || root.querySelector("#search-empty"))
      return "listing";
    return null;
  }

  /* Markup that must be lifted out of a swappable page before it is inserted:
     the persistent nodes (kept live elsewhere) and every <script>. The inline
     data scripts (window.IMG_NAV, MUSIC_NAV, ...) may be nested anywhere, so
     all scripts are collected and re-run against the fresh DOM; the shared
     module scripts are simply dropped - they already ran once. */
  function extractContent(body) {
    var skip = PERSIST.join(",");
    var scripts = [];
    Array.prototype.slice.call(body.querySelectorAll("script"))
      .forEach(function (node) {
        if (!node.getAttribute("src") && node.textContent.trim()) {
          scripts.push(node.textContent);
        }
        if (node.parentNode) node.parentNode.removeChild(node);
      });
    var content = "";
    Array.prototype.slice.call(body.childNodes).forEach(function (node) {
      if (node.nodeType !== 1) return;                    // elements only
      if (skip && node.matches && node.matches(skip)) return;
      content += node.outerHTML;
    });
    return { content: content, scripts: scripts };
  }

  function runScript(text) {
    var s = document.createElement("script");
    s.text = text;
    (document.body || document.documentElement).appendChild(s);
    if (s.parentNode) s.parentNode.removeChild(s);
  }

  /* Ensure each persistent node exists in the live shell, adopting the one
     from the incoming page the first time it is needed. */
  function ensurePersistent(doc) {
    PERSIST.forEach(function (sel) {
      if (persist.querySelector(sel)) return;
      var incoming = doc.querySelector(sel);
      if (incoming) persist.appendChild(incoming);
    });
  }

  /* Each page template carries its own stylesheet in <head> - the folder
     layout in one, the viewers' CSS in another - with the shared CSS baked
     into each. Swapping only the body would leave the incoming page wearing
     the old template's CSS (a folder rendered under the video stylesheet, or
     the reverse), so the live <style> is replaced with the incoming page's
     on every hop. Both carry the shared rules, so the shell CSS survives. */
  function swapStyles(doc) {
    var fresh = doc.querySelector("head style");
    var live = document.querySelector("head style");
    if (fresh && live) live.textContent = fresh.textContent;
  }

  function copyChrome(doc) {
    swapStyles(doc);
    var nextClass = doc.body.getAttribute("class") || "";
    if (document.body.className !== nextClass) document.body.className = nextClass;
    // reflect the page's own data-* flags (infer version, etc.) onto the shell
    ["data-infer-version"].forEach(function (name) {
      var value = doc.body.getAttribute(name);
      if (value === null) document.body.removeAttribute(name);
      else document.body.setAttribute(name, value);
    });
    if (doc.title) document.title = doc.title;
  }

  /* The upload/share dialog targets the folder of whatever page is open; the
     incoming page already carries it on its own #share-modal. */
  function syncShare(doc) {
    var incoming = doc.querySelector("#share-modal");
    var live = persist.querySelector("#share-modal");
    if (incoming && live) {
      live.setAttribute("data-base", incoming.getAttribute("data-base") || "");
      if (window.SHARE && window.SHARE.setBase) window.SHARE.setBase(
        incoming.getAttribute("data-base") || "");
    }
  }

  function interceptable(url) {
    if (url.origin !== location.origin) return false;
    var q = url.searchParams;
    for (var i = 0; i < NON_PAGE.length; i++) {
      if (q.has(NON_PAGE[i])) return false;
    }
    return true;
  }

  function go(rawUrl, opts) {
    opts = opts || {};
    var url = new URL(rawUrl, location.href);
    if (!interceptable(url)) { window.location.assign(url.href); return; }
    /* A file opened out of a filtered listing carries that listing's search
       into its own URL, and so does anything that plays that same listing - a
       slideshow is the folder's own URL with a flag on the end. It is the only
       way the viewer can know what the listing showed: a search typed after
       the page loaded never reached the tiles' addresses, so the file page
       would arrive with nothing in its query and the arrows would walk the
       whole folder again, filtered-out items and all. Walking into another
       folder is a fresh start, and a file that already carries a term keeps its
       own. */
    if (url.pathname.slice(-1) !== "/"
        || url.pathname === location.pathname) {
      var term = new URLSearchParams(location.search).get("q");
      if (term && !url.searchParams.get("q")) url.searchParams.set("q", term);
    }
    var token = ++navToken;
    /* Whatever the page on its way out still has running is killed first, so
       nothing of it can hold the connections this fetch needs. */
    hopHooks.forEach(function (hook) {
      try { hook(); } catch (err) {}
    });
    /* The indicator comes up only if the wait is worth mentioning: a hop that
       answers at once must never flash a loader. */
    if (loadTimer) clearTimeout(loadTimer);
    loadTimer = setTimeout(function () {
      loadTimer = 0;
      showLoading(url.href);
    }, 150);
    fetch(url.href, { headers: { "X-Requested-With": "spa" },
                      cache: "no-store" })
      .then(function (res) {
        if (!res.ok) throw new Error("http " + res.status);
        var type = res.headers.get("content-type") || "";
        if (type.indexOf("text/html") === -1) throw new Error("not html");
        return res.text();
      })
      .then(function (html) {
        if (token !== navToken) return;              // a newer hop won
        hideLoading();
        var doc = new DOMParser().parseFromString(html, "text/html");
        var finalUrl = new URL(url.href, location.href);
        var parts = extractContent(doc.body);

        unmountAll();                                 // tear down the old view

        ensurePersistent(doc);
        view.innerHTML = parts.content;
        copyChrome(doc);
        syncShare(doc);

        // fresh data, then re-run this page's data scripts against the new DOM
        DATA_KEYS.forEach(function (k) { delete window[k]; });
        parts.scripts.forEach(runScript);

        // move the browser to this URL *before* the view mounts: the shuffle
        // seed and position the player reads (and the sort/search/pdf the
        // listing reads) all come from the address bar
        var sameUrl = finalUrl.pathname === location.pathname
          && finalUrl.search === location.search;
        if (opts.replace) {
          if (!sameUrl) history.replaceState(null, "", finalUrl.href);
        } else if (opts.push !== false || !sameUrl) {
          history.pushState(null, "", finalUrl.href);
        }

        var kind = detect(view);
        if (kind === "listing" && window.FolderInference)
          window.FolderInference.run();
        setView(kind);
        if (view.querySelector("#details-panel")) mountService("details");
if (view.querySelector(".tile") && !view.querySelector(".homegrid")) mountService("select");
        if (window.MUSICPOP && window.MUSICPOP.onNav) window.MUSICPOP.onNav();

        if (!opts.keepScroll) window.scrollTo(0, 0);
        document.dispatchEvent(new CustomEvent("spa:navigated", {
          detail: { url: finalUrl.href } }));
      })
      .catch(function () {
        // anything unexpected falls back to a normal navigation
        window.location.assign(url.href);
      });
  }

  /* ---- boot: turn the loaded page into the shell ---------------------- */

  function shell() {
    persist = document.createElement("div");
    persist.id = "spa-persist";
    view = document.createElement("main");
    view.id = "spa-view";

    var bodyChildren = Array.prototype.slice.call(document.body.childNodes);
    bodyChildren.forEach(function (node) {
      if (node.nodeType !== 1) return;               // keep text/comments out
      if (node.tagName === "SCRIPT") return;         // already executed once
      if (persist.contains(node)) return;
      var match = false;
      for (var i = 0; i < PERSIST.length; i++) {
        if (node.matches && node.matches(PERSIST[i])) { match = true; break; }
      }
      if (match) { persist.appendChild(node); return; }
      view.appendChild(node);
    });
    document.body.appendChild(view);
    document.body.appendChild(persist);

    var kind = detect(view);
    setView(kind);
    if (view.querySelector("#details-panel")) mountService("details");
if (view.querySelector(".tile") && !view.querySelector(".homegrid")) mountService("select");
  }

  /* ---- link + history wiring ------------------------------------------ */

  function onClick(e) {
    if (e.defaultPrevented || e.button !== 0
        || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    var a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
    if (!a) return;
    /* File/folder tiles belong to the Details panel: a single click selects
       and a double click (or double tap) opens, so let it handle them rather
       than navigating on the first click. */
    if (a.closest && a.closest(".tile")) return;
    if (a.target === "_blank" || a.hasAttribute("download")) return;
    var href = a.getAttribute("href") || "";
    if (!href || href.charAt(0) === "#") return;
    var url;
    try { url = new URL(href, location.href); } catch (err) { return; }
    if (url.origin !== location.origin) return;
    if (!interceptable(url)) return;                 // raw/zip/about/logs/...
    e.preventDefault();
    go(url.href, { push: true });
  }

  function onPop() {
    go(location.href, { push: false, replace: false });
  }

  /* Backspace is the back button, the way it used to be everywhere: browsers
     stopped honouring it, and this app's own back button is the one in the
     header. It does nothing while you type (the search box, the share dialog,
     a rename) and never moves past the first page of the session. */
  function onBackspace(e) {
    if (e.key !== "Backspace") return;
    var t = e.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA"
              || t.tagName === "SELECT" || t.isContentEditable)) return;
    if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    if (e.defaultPrevented) return;
    e.preventDefault();
    if (window.history.length > 1) window.history.back();
  }

  document.addEventListener("click", onClick);
  window.addEventListener("popstate", onPop);
  document.addEventListener("keydown", onBackspace);

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", shell);
  } else {
    shell();
  }
})();
