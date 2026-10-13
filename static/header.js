/* myFTP header helpers loaded on every page: the hamburger menu on narrow
   screens and the Share button that copies a LAN URL. */
(function () {
  "use strict";

  var burger = document.getElementById("hamburger");
  var actions = document.getElementById("header-actions");
  if (burger && actions) {
    var closeMenu = function () {
      actions.classList.remove("open");
      burger.setAttribute("aria-expanded", "false");
    };
    burger.addEventListener("click", function (e) {
      e.stopPropagation();
      var open = actions.classList.toggle("open");
      burger.setAttribute("aria-expanded", open ? "true" : "false");
    });
    document.addEventListener("click", function (e) {
      if (actions.classList.contains("open") && !actions.contains(e.target)) {
        closeMenu();
      }
    });
    /* a click on one of the entries closes the menu again (the native list of
       the sort select is not a click on the page) */
    actions.addEventListener("click", function (e) {
      if (e.target && e.target.closest && e.target.closest("select")) return;
      closeMenu();
    });
    var sortSelect = actions.querySelector("#sort-key");
    if (sortSelect) sortSelect.addEventListener("change", closeMenu);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") closeMenu();
    });
  }

  var shareBtn = document.getElementById("share-url-btn");
  if (shareBtn) {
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
        toast.innerHTML = '<span class="ck">\u2714</span><span>URL copied</span>';
        document.body.appendChild(toast);
      }
      /* replay the animation on every click so it always re-shows */
      toast.classList.remove("show");
      void toast.offsetWidth;
      toast.classList.add("show");
      if (toast._timer) clearTimeout(toast._timer);
      toast._timer = setTimeout(function () {
        toast.classList.remove("show");
      }, 1800);
    };

    shareBtn.addEventListener("click", function () {
      var host = location.hostname;
      var isLocal = host === "localhost" || host === "127.0.0.1"
        || host === "::1" || host === "";
      var url = (base && isLocal)
        ? base.replace(/\/$/, "") + location.pathname + location.search
            + location.hash
        : location.href;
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
  }
})();
