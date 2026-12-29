/* myFTP header helpers loaded once on every page: the hamburger menu on
   narrow screens and the Share button that copies a shareable URL (the LAN
   address, or the public tunnel URL while a tunnel is on).

   These are wired by delegation on document so they keep working after the
   single-page router swaps the header in: the buttons they act on are found
   at event time, never captured, so a freshly swapped #header-actions is still
   handled. */
(function () {
  "use strict";

  function byId(id) { return document.getElementById(id); }

  var ua = (navigator && navigator.userAgent) || "";
  var plat = (navigator && navigator.platform) || "";
  var isIOS = /iPad|iPhone|iPod/.test(ua)
    || ((plat === "MacIntel" || /Macintosh/.test(ua))
        && (navigator.maxTouchPoints || 0) > 1);
  if (isIOS && document.documentElement && document.documentElement.classList) {
    document.documentElement.classList.add("is-ios");
  }

  function closeMenu() {
    var actions = byId("header-actions");
    if (actions) actions.classList.remove("open");
    var burger = byId("hamburger");
    if (burger) burger.setAttribute("aria-expanded", "false");
  }

  document.addEventListener("click", function (e) {
    var t = e.target;
    if (!t || !t.closest) return;
    var actions = byId("header-actions");
    var burger = t.closest("#hamburger");
    if (burger && actions) {
      var open = actions.classList.toggle("open");
      burger.setAttribute("aria-expanded", open ? "true" : "false");
      return;
    }
    // clicking anywhere else closes an open menu; a menu entry closes it too,
    // except the native dropdown of the sort select
    if (actions && actions.classList.contains("open")) {
      if (actions.contains(t) && t.closest("select")) return;
      closeMenu();
    }
  });

  // a change of the sort select also closes the menu (delegated: re-created
  // on every folder the router swaps in)
  document.addEventListener("change", function (e) {
    var t = e.target;
    if (t && t.closest && (t.closest("#sort-key") || t.closest("#group-key"))) closeMenu();
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") closeMenu();
  });

  document.addEventListener("click", function (e) {
    var t = e.target;
    var refreshBtn = t && t.closest ? t.closest("#refresh-btn") : null;
    if (!refreshBtn) return;
    if (window.MYFTP && typeof window.MYFTP.navigate === "function") {
      window.MYFTP.navigate(
        location.pathname + location.search + location.hash,
        { push: false, replace: true });
    } else if (location && typeof location.reload === "function") {
      location.reload();
    }
  });

  /* Share copies the current URL, rewrapped to the button's base so it opens
     on other devices: the LAN address normally, or the public tunnel URL
     while a tunnel is on. The server marks a public base with data-public,
     and that base wins wherever the button is clicked - on this machine, on
     the LAN, or through the tunnel itself. A plain LAN base is only used
     from loopback / the LAN itself; on some other public hostname the page's
     own address is the link that works, so it is kept. The base lives on the
     button itself, fresh each page. */
  document.addEventListener("click", function (e) {
    var t = e.target;
    var shareBtn = t && t.closest ? t.closest("#share-url-btn") : null;
    if (!shareBtn) return;

    var base = shareBtn.getAttribute("data-base");
    var originalTitle = shareBtn.getAttribute("title") || "Share";
    var timer = null;
    var toast = null;

    /* touch devices do not show title attributes, so show a real toast too */
    var showToast = function () {
      if (!toast) {
        toast = document.createElement("div");
        toast.className = "copy-toast";
        toast.setAttribute("role", "status");
        toast.innerHTML = '<span class="ck">' + (window.svgIcon ? window.svgIcon("check") : "") + '</span><span>URL copied</span>';
        document.body.appendChild(toast);
      }
      toast.classList.remove("show");
      void toast.offsetWidth;
      toast.classList.add("show");
      if (toast._timer) clearTimeout(toast._timer);
      toast._timer = setTimeout(function () {
        toast.classList.remove("show");
      }, 1800);
    };

    var copied = function () {
      shareBtn.setAttribute("title", "URL copied");
      shareBtn.classList.add("copied");
      showToast();
      if (timer) clearTimeout(timer);
      timer = setTimeout(function () {
        shareBtn.setAttribute("title", originalTitle);
        shareBtn.classList.remove("copied");
      }, 1500);
    };

    var host = location.hostname;
    var isLocal = host === "localhost" || host === "127.0.0.1"
      || host === "::1" || host === "";
    var isPublicBase = shareBtn.getAttribute("data-public") === "1";
    var baseHost = "";
    if (base) {
      try { baseHost = new URL(base).hostname; } catch (err) { baseHost = ""; }
    }
    var useBase = !!(base && (isPublicBase || isLocal || baseHost === host));
    var url = useBase
      ? base.replace(/\/$/, "") + location.pathname + location.search
          + location.hash
      : location.href;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(url).then(copied, copied);
    } else {
      var ta = document.createElement("textarea");
      ta.value = url;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand("copy"); } catch (err) { /* ignore */ }
      document.body.removeChild(ta);
      copied();
    }
  });

  /* The header's tile toggle cycles auto -> thumbnails -> small icons,
     remembers the choice and reapplies it to the tiles on screen. */
  document.addEventListener("click", function (e) {
    var t = e.target;
    var btn = t && t.closest ? t.closest("#thumb-toggle") : null;
    if (!btn) return;
    var modes = ["auto", "thumbnail", "small"];
    var mode = btn.getAttribute("data-mode") || "auto";
    var next = modes[(modes.indexOf(mode) + 1) % modes.length];
    btn.setAttribute("data-mode", next);
    try { localStorage.setItem("myftp.tiles", next); } catch (err) {}
    var label = {"auto": "Tiles: Auto", "thumbnail": "Tiles: Thumbnails",
                 "small": "Tiles: Icons"}[next];
    var iconName = {"auto": "view-auto", "thumbnail": "view-grid", "small": "view-list"}[next];
    var text = btn.querySelector(".btn-text");
    if (text) text.textContent = label;
    var ico = btn.querySelector(".mi");
    if (ico) ico.innerHTML = window.svgIcon ? window.svgIcon(iconName) : "";
    btn.setAttribute("aria-label", label);
    if (window.FolderInference
        && typeof window.FolderInference.reapply === "function") {
      window.FolderInference.reapply();
    }
  });

  /* reflect a remembered choice on the button itself */
  (function () {
    var btn = byId("thumb-toggle");
    if (!btn) return;
    var mode = "auto";
    try {
      mode = localStorage.getItem("myftp.tiles");
    } catch (err) {}
    var modes = ["auto", "thumbnail", "small"];
    if (modes.indexOf(mode) === -1) mode = "auto";
    btn.setAttribute("data-mode", mode);
    var label = {"auto": "Tiles: Auto", "thumbnail": "Tiles: Thumbnails",
                 "small": "Tiles: Icons"}[mode];
    var iconName = {"auto": "view-auto", "thumbnail": "view-grid", "small": "view-list"}[mode];
    var text = btn.querySelector(".btn-text");
    if (text) text.textContent = label;
    var ico = btn.querySelector(".mi");
    if (ico) ico.innerHTML = window.svgIcon ? window.svgIcon(iconName) : "";
    btn.setAttribute("aria-label", label);
  })();
})();
