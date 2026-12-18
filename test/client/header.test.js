/* The header's two helpers: the hamburger menu on narrow screens, and the
   Share button that copies a LAN URL. Both are wired by delegation on
   document, so they must keep working with a header the router has swapped. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("path");

const dom = require("./dom_stub.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "header.js"), "utf8");

/* a clock the test winds by hand: the "URL copied" label has a timeout */
function makeTimers() {
  let now = 0, seq = 1;
  const jobs = new Map();
  return {
    setTimeout: function (fn, ms) {
      const id = seq++;
      jobs.set(id, {fn: fn, at: now + (ms || 0)});
      return id;
    },
    clearTimeout: function (id) { jobs.delete(id); },
    advance: function (ms) {
      now += ms;
      [...jobs.entries()].filter(j => j[1].at <= now)
        .sort((a, b) => a[0] - b[0])
        .forEach(j => { jobs.delete(j[0]); j[1].fn(); });
    }
  };
}

function page(base, isPublic) {
  const doc = new dom.Document();
  const actions = doc.createElement("div");
  actions.id = "header-actions";
  const burger = doc.createElement("button");
  burger.id = "hamburger";
  actions.appendChild(burger);
  // the sort select and a menu entry inside the menu
  const sort = doc.createElement("select");
  sort.id = "sort-key";
  actions.appendChild(sort);
  const link = doc.createElement("a");
  actions.appendChild(link);
  doc.appendChild(actions);
  // the Share button lives in the menu, and carries the LAN base
  const share = doc.createElement("button");
  share.id = "share-url-btn";
  share.setAttribute("data-base", base === undefined ? "" : base);
  if (isPublic) share.setAttribute("data-public", "1");
  share.setAttribute("title", "Copy a link other devices can open");
  actions.appendChild(share);
  return doc;
}

function boot(base, location, isPublic) {
  const doc = page(base, isPublic);
  const timers = makeTimers();
  const copied = [];
  const env = dom.install({
    document: doc,
    location: location || {
      pathname: "/Music/Hindi/", search: "?sort=name&order=asc",
      hash: "", href: "http://127.0.0.1:8999/Music/Hindi/?sort=name&order=asc",
      hostname: "127.0.0.1", host: "127.0.0.1:8999"},
    navigator: {clipboard: {writeText: function (text) {
      copied.push(text);
      return Promise.resolve();
    }}},
    setTimeout: timers.setTimeout,
    clearTimeout: timers.clearTimeout,
  });
  Object.defineProperty(globalThis, "document",
                        {value: doc, configurable: true});
  new Function(SOURCE)();
  const shareBtn = doc.getElementById("share-url-btn");
  const byId = id => doc.getElementById(id);
  return {
    doc: doc, copied: copied, timers: timers, shareBtn: shareBtn,
    click: function (node, extra) {
      const event = Object.assign({type: "click", target: node}, extra || {});
      doc.dispatchEvent(event);
    },
    actions: () => byId("header-actions"),
    burger: () => byId("hamburger"),
    sort: () => byId("sort-key"),
  };
}

(async () => {
  /* the hamburger opens and closes the menu, and says so */
  {
    const {click, actions, burger} = boot();
    assert.equal(burger().getAttribute("aria-expanded"), null,
                 "it starts unlabelled");
    click(burger());
    assert.equal(actions().classList.contains("open"), true, "the menu opens");
    assert.equal(burger().getAttribute("aria-expanded"), "true");
    click(burger());
    assert.equal(actions().classList.contains("open"), false,
                 "a second press closes it");
    assert.equal(burger().getAttribute("aria-expanded"), "false");
    console.log("ok 1  the hamburger toggles the menu and labels itself");
  }

  /* a click outside the menu closes an open one, and keeps a closed one shut */
  {
    const {click, actions} = boot();
    click({closest: () => null});
    assert.equal(actions().classList.contains("open"), false,
                 "a stray click does nothing when it is shut");
    actions().classList.add("open");
    click({closest: function (sel) {
      return sel === "#sort-key" ? null : null;
    }});
    assert.equal(actions().classList.contains("open"), false,
                 "a click elsewhere closes it");
    console.log("ok 2  a click elsewhere closes the menu");
  }

  /* a click on a menu entry closes it too */
  {
    const doc = page();
    const env = dom.install({document: doc});
    Object.defineProperty(globalThis, "document",
                          {value: doc, configurable: true});
    new Function(SOURCE)();
    const actions = doc.getElementById("header-actions");
    actions.classList.add("open");
    // a real menu entry: a child link, reached through closest
    const link = actions.querySelector("a") || actions.childNodes[2];
    doc.dispatchEvent({type: "click", target: link});
    assert.equal(actions.classList.contains("open"), false,
                 "following a menu entry shuts the menu");
    console.log("ok 3  following a menu entry shuts the menu");
  }

  /* the native dropdown of the sort select keeps the menu open */
  {
    const {click, actions, sort} = boot();
    actions().classList.add("open");
    // the sort select itself, reached through closest on a child of it
    click(sort(), {target: sort()});
    assert.equal(actions().classList.contains("open"), true,
                 "picking a sort keeps the menu open");
    console.log("ok 4  the sort dropdown keeps the menu open");
  }

  /* a change of the sort select closes the menu */
  {
    const {doc, actions, sort} = boot();
    actions().classList.add("open");
    doc.dispatchEvent({type: "change", target: sort()});
    assert.equal(actions().classList.contains("open"), false,
                 "changing the sort closes the menu");
    console.log("ok 5  changing the sort closes the menu");
  }

  /* Escape closes the menu, open or not */
  {
    const {doc, actions} = boot();
    doc.dispatchEvent({type: "keydown", key: "Escape"});
    assert.equal(actions().classList.contains("open"), false);
    actions().classList.add("open");
    doc.dispatchEvent({type: "keydown", key: "Escape"});
    assert.equal(actions().classList.contains("open"), false,
                 "Escape closes an open menu");
    console.log("ok 6  Escape closes the menu");
  }

  /* Share copies the LAN URL, so a phone opens the same listing */
  {
    const {click, copied, shareBtn, timers} = boot("http://192.168.1.20:8999/");
    click(shareBtn);
    await new Promise(function (resolve) { setImmediate(resolve); });
    assert.equal(copied.length, 1, "one copy");
    assert.equal(copied[0],
                 "http://192.168.1.20:8999/Music/Hindi/?sort=name&order=asc",
                 "the URL keeps the listing's sort and search");
    assert.equal(shareBtn.getAttribute("title"), "URL copied",
                 "the button says what it did");
    assert.equal(shareBtn.classList.contains("copied"), true,
                 "and wears the copied class");
    // the label comes back on its own
    timers.advance(1600);
    assert.equal(shareBtn.getAttribute("title"),
                 "Copy a link other devices can open");
    assert.equal(shareBtn.classList.contains("copied"), false);
    console.log("ok 7  Share copies a LAN URL the listing's sort stays in");
  }

  /* a folder that is not live on the LAN yet has no base: the plain URL goes */
  {
    const {click, copied, shareBtn} = boot("");
    click(shareBtn);
    await new Promise(function (resolve) { setImmediate(resolve); });
    assert.equal(copied[0], "http://127.0.0.1:8999/Music/Hindi/"
                            + "?sort=name&order=asc");
    console.log("ok 8  with no LAN base the plain URL is copied");
  }

  /* away from localhost the base is never used, whatever it says */
  {
    const {click, copied, shareBtn} = boot("http://192.168.1.20:8999/", {
      pathname: "/Music/Hindi/", search: "", hash: "",
      href: "http://myftp.example.com/Music/Hindi/",
      hostname: "myftp.example.com"});
    click(shareBtn);
    await new Promise(function (resolve) { setImmediate(resolve); });
    assert.equal(copied[0], "http://myftp.example.com/Music/Hindi/",
                 "a public host keeps its own address");
    console.log("ok 9  on a public host the LAN base is left alone");
  }

  /* the hash rides along too, so an open viewer survives the copy */
  {
    const {click, copied, shareBtn} = boot("http://192.168.1.20:8999/", {
      pathname: "/Photos/", search: "?slideshow=1", hash: "#boomark",
      href: "http://127.0.0.1:8999/Photos/?slideshow=1#boomark",
      hostname: "127.0.0.1"});
    click(shareBtn);
    await new Promise(function (resolve) { setImmediate(resolve); });
    assert.equal(copied[0],
                 "http://192.168.1.20:8999/Photos/?slideshow=1#boomark");
    console.log("ok 10  the copied URL keeps the hash");
  }

  /* with no clipboard API it falls back to the textarea trick */
  {
    const doc = page("http://192.168.1.20:8999/");
    const done = [];
    const env = dom.install({
      document: doc,
      location: {pathname: "/x/", search: "", hash: "",
                 href: "http://127.0.0.1:8999/x/", hostname: "127.0.0.1"},
      navigator: {},
      setTimeout: () => 0,
    });
    Object.defineProperty(globalThis, "document",
                          {value: doc, configurable: true});
    new Function(SOURCE)();
    doc.execCommand = function (command) { done.push(command); };
    doc.createElement = new Proxy(doc.createElement.bind(doc), {
      apply: function (target, self, args) {
        const node = target.apply(self, args);
        if (args[0] === "textarea") {
          node.select = function () {};
        }
        return node;
      }
    });
    doc.dispatchEvent({type: "click",
                       target: doc.getElementById("share-url-btn")});
    assert.deepEqual(done, ["copy"], "the fallback copies the old way");
    assert.equal(
        doc.getElementById("share-url-btn").getAttribute("title"),
        "URL copied", "and reports it all the same");
    console.log("ok 11  without a clipboard API the fallback still copies");
  }

  /* refresh button navigates via MYFTP.navigate or falls back to reload */
  {
    const doc = page();
    const rbtn = doc.createElement("button");
    rbtn.id = "refresh-btn";
    doc.appendChild(rbtn);
    const navs = [];
    const env = dom.install({
      document: doc,
      location: {pathname: "/Pics/", search: "?q=cat", hash: "#top",
                 href: "http://127.0.0.1:8999/Pics/?q=cat#top", hostname: "127.0.0.1"},
      navigator: {userAgent: "Mozilla/5.0 (Windows NT 10.0)"},
    });
    env.window.MYFTP = {
      navigate: function (url, opts) { navs.push({url: url, opts: opts}); }
    };
    Object.defineProperty(globalThis, "document", {value: doc, configurable: true});
    new Function(SOURCE)();
    assert.equal(doc.documentElement.classList.contains("is-ios"), false,
                 "non-iOS does not get is-ios class");
    doc.dispatchEvent({type: "click", target: rbtn});
    assert.deepEqual(navs, [{url: "/Pics/?q=cat#top",
                             opts: {push: false, replace: true}}]);
    console.log("ok 12  refresh button reloads current view via SPA router");
  }

  function togglePage() {
    const doc = page();
    const quick = doc.createElement("div");
    quick.id = "header-quick";
    doc.appendChild(quick);
    const toggle = doc.createElement("button");
    toggle.id = "thumb-toggle";
    toggle.setAttribute("data-mode", "auto");
    toggle.innerHTML = '<span class="mi">&#128252;</span>'
      + '<span class="btn-text" id="thumb-mode-label">Tiles: Auto</span>';
    quick.appendChild(toggle);
    return doc;
  }

  /* the tile toggle cycles auto -> thumbnails -> small icons, labels itself,
     remembers the choice and reapplies the tiles on screen */
  {
    const doc = togglePage();
    const applied = [];
    const env = dom.install({
      document: doc,
      location: {pathname: "/Photos/", search: "", hash: "",
                 href: "http://127.0.0.1:8999/Photos/", hostname: "127.0.0.1"},
      localStorage: new dom.Storage(),
    });
    env.window.FolderInference = {reapply: function () { applied.push("yes"); }};
    Object.defineProperty(globalThis, "document",
                          {value: doc, configurable: true});
    new Function(SOURCE)();
    const btn = doc.getElementById("thumb-toggle");
    const label = () => doc.getElementById("thumb-mode-label").textContent;

    doc.dispatchEvent({type: "click", target: btn});
    assert.equal(btn.getAttribute("data-mode"), "thumbnail");
    assert.equal(label(), "Tiles: Thumbnails");
    assert.equal(applied.length, 1, "reapply runs on the first tap");

    doc.dispatchEvent({type: "click", target: btn});
    assert.equal(btn.getAttribute("data-mode"), "small");
    assert.equal(label(), "Tiles: Icons");
    assert.equal(applied.length, 2, "and again on the second tap");

    doc.dispatchEvent({type: "click", target: btn});
    assert.equal(btn.getAttribute("data-mode"), "auto");
    assert.equal(label(), "Tiles: Auto");
    assert.equal(applied.length, 3, "and again on the third tap");

    assert.equal(localStorage.getItem("myftp.tiles"), "auto",
                 "the choice is remembered in localStorage");
    console.log("ok 13  the tile toggle cycles, labels and reapplies itself");
  }

  /* a remembered mode labels the toggle on load, without a tap */
  {
    const storage = new dom.Storage();
    storage.setItem("myftp.tiles", "thumbnail");
    const doc = togglePage();
    const env = dom.install({
      document: doc,
      location: {pathname: "/Photos/", search: "", hash: "",
                 href: "http://127.0.0.1:8999/Photos/", hostname: "127.0.0.1"},
      localStorage: storage,
    });
    env.window.FolderInference = {reapply: function () {}};
    Object.defineProperty(globalThis, "document",
                          {value: doc, configurable: true});
    new Function(SOURCE)();
    const btn = doc.getElementById("thumb-toggle");
    assert.equal(btn.getAttribute("data-mode"), "thumbnail");
    assert.equal(doc.getElementById("thumb-mode-label").textContent,
                 "Tiles: Thumbnails");
    console.log("ok 14  a remembered mode labels the toggle on load");
  }

  /* iPadOS / iOS adds is-ios class on html for the top header extension */
  {
    const doc = page();
    const env = dom.install({
      document: doc,
      location: {pathname: "/", search: "", hash: "", hostname: "127.0.0.1"},
      navigator: {
        userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
        platform: "MacIntel",
        maxTouchPoints: 5,
      },
    });
    Object.defineProperty(globalThis, "document", {value: doc, configurable: true});
    new Function(SOURCE)();
    assert.equal(doc.documentElement.classList.contains("is-ios"), true,
                 "iPadOS gets is-ios class for top header extension");
    console.log("ok 13  iOS/iPadOS adds is-ios class on documentElement");
  }

  /* while a public tunnel is on the Share base is the tunnel URL, marked
     data-public, and it wins wherever the button is clicked */
  {
    const {click, copied, shareBtn} = boot(
      "https://abc-123.trycloudflare.com/", undefined, true);
    click(shareBtn);
    await new Promise(function (resolve) { setImmediate(resolve); });
    assert.equal(copied[0],
                 "https://abc-123.trycloudflare.com/Music/Hindi/"
                 + "?sort=name&order=asc",
                 "on this machine Share copies the public tunnel URL");
    console.log("ok 14  with a tunnel on, Share copies the public URL (localhost)");
  }

  /* the same from a phone on the LAN: the tunnel URL, not the LAN address */
  {
    const {click, copied, shareBtn} = boot(
      "https://abc-123.trycloudflare.com/", {
        pathname: "/Photos/IMG_1.jpg", search: "", hash: "",
        href: "http://192.168.1.20:8999/Photos/IMG_1.jpg",
        hostname: "192.168.1.20"}, true);
    click(shareBtn);
    await new Promise(function (resolve) { setImmediate(resolve); });
    assert.equal(copied[0],
                 "https://abc-123.trycloudflare.com/Photos/IMG_1.jpg",
                 "on the LAN Share still copies the public tunnel URL");
    console.log("ok 15  with a tunnel on, Share copies the public URL (LAN)");
  }

  /* and through the tunnel itself the public base is the page's own host */
  {
    const {click, copied, shareBtn} = boot(
      "https://abc-123.trycloudflare.com/", {
        pathname: "/Photos/", search: "?q=cat", hash: "",
        href: "https://abc-123.trycloudflare.com/Photos/?q=cat",
        hostname: "abc-123.trycloudflare.com"}, true);
    click(shareBtn);
    await new Promise(function (resolve) { setImmediate(resolve); });
    assert.equal(copied[0],
                 "https://abc-123.trycloudflare.com/Photos/?q=cat");
    console.log("ok 16  through the tunnel, Share copies the tunnel URL");
  }

  console.log("\nclient: header menu and share - all assertions passed");
})().catch(error => {
  console.error(error);
  process.exit(1);
});
