/* The music player's backdrop: a single song opened from the file page is not
   a modal window, so the dim overlay stays off; a folder playlist keeps it.

   The player is booted against the DOM stub with a server-rendered popup, the
   same markup serve.py emits (a solo page carries no close button and no
   durations), and the overlay's hidden flag is checked after boot. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const {install} = require("./dom_stub.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "music-player.js"), "utf8");

function node(doc, tag, id, cls) {
  const el = doc.createElement(tag);
  if (id) el.setAttribute("id", id);
  if (cls) el.setAttribute("class", cls);
  return el;
}

/* The popup markup as the server renders it: `solo` is the file page's
   version, with no close button and no durations endpoint. `wide` stands for a
   desktop-width window, where minimize/restore exists. */
function playerPage(solo, wide) {
  const stub = install({
    // the watchdog timer would keep node alive otherwise
    setInterval: () => 0,
    clearInterval: () => {},
    fetch: () => Promise.resolve({ok: false, json: () => Promise.resolve({})}),
  });
  stub.window.matchMedia = () => ({matches: !!wide});
  const doc = stub.document;

  const overlay = node(doc, "div", "mp-overlay", "mp-overlay");
  overlay.hidden = true;                       // the template ships it hidden
  doc.appendChild(overlay);

  const pop = node(doc, "div", "music-pop", "music-pop");
  const head = node(doc, "div", null, "mp-head");
  head.appendChild(node(doc, "span", null, "mp-icon"));
  head.appendChild(node(doc, "span", "music-folder-name", "mp-title"));
  head.appendChild(node(doc, "button", "music-min", "mp-min"));
  if (!solo) {
    head.appendChild(node(doc, "button", "music-close", "mp-close"));
  }
  pop.appendChild(head);

  const now = node(doc, "div", null, "mp-now");
  const artbox = node(doc, "div", "mp-artbox", "mp-artbox");
  const art = node(doc, "img", "mp-art", "mp-art");
  art.hidden = true;
  artbox.appendChild(art);
  artbox.appendChild(node(doc, "span", "mp-articon"));
  artbox.appendChild(node(doc, "button", "mp-bigplay"));
  now.appendChild(artbox);

  const info = node(doc, "div", null, "mp-info");
  info.appendChild(node(doc, "div", "music-title"));
  info.appendChild(node(doc, "div", "music-path"));
  const audio = node(doc, "audio", "music-audio", "music-audio");
  audio.paused = true;
  audio.currentTime = 0;
  audio.duration = 0;
  audio.play = () => Promise.resolve();
  audio.pause = () => {};
  audio.load = () => {};
  info.appendChild(audio);
  const controls = node(doc, "div", null, "mp-controls");
  ["music-prev", "music-next", "music-loop", "music-shuffle"].forEach(
      id => controls.appendChild(node(doc, "button", id, "mbtn")));
  info.appendChild(controls);
  info.appendChild(node(doc, "span", "music-count", "music-count"));
  const total = node(doc, "p", "music-total", "music-total");
  total.hidden = true;
  info.appendChild(total);
  const vis = node(doc, "canvas", "mp-vis", "mp-vis");
  vis.hidden = true;
  info.appendChild(vis);
  const hint = node(doc, "p", "music-hint", "music-hint");
  hint.hidden = true;
  info.appendChild(hint);
  now.appendChild(info);
  pop.appendChild(now);

  const queue = node(doc, "ol", "music-queue", "music-queue");
  pop.appendChild(queue);
  doc.appendChild(pop);

  // one track, in folder order, as music_popup_html() sends it
  const track = {name: "01 one.mp3", rel: "music/01 one.mp3",
                 href: "/music/01%20one.mp3",
                 src: "/music/01%20one.mp3?raw=1", art: null, dur: null};
  stub.window.MUSIC_NAV = {
    tracks: [track], solo: solo, shuffle: false, folderArt: null,
    // a single song carries no durations: it is one file, probed on demand
    durations: solo ? null : "/music/?durations=1",
  };
  return stub;
}

function boot(stub) {
  // the IIFE runs against the globals the stub installed
  new Function(SOURCE)();
  return stub;
}

const solo = boot(playerPage(true));
assert.equal(solo.document.getElementById("mp-overlay").hidden, true,
             "a single song must not dim the page behind it");
assert.equal(solo.document.getElementById("music-pop").classList.contains(
    "solo"), true);
console.log("ok 1  a solo track opens without the backdrop");

const folder = boot(playerPage(false));
assert.equal(folder.document.getElementById("mp-overlay").hidden, false,
             "a folder playlist stays a modal window over the listing");
console.log("ok 1  a folder playlist keeps the backdrop");

/* The router hop away from a solo page: the player rides along as an ordinary
   playlist again, so it minimizes - and a minimized bar still dims nothing. */
const riding = boot(playerPage(true, true));
riding.location.pathname = "/somewhere/else/";
delete riding.window.MUSIC_NAV;
riding.window.MUSICPOP.onNav();
const ridedPop = riding.document.getElementById("music-pop");
const ridedOverlay = riding.document.getElementById("mp-overlay");
assert.equal(ridedPop.classList.contains("minimized"), true);
assert.equal(ridedOverlay.hidden, true,
             "a riding-along player is minimized: no backdrop");
console.log("ok 1  a solo player that rides along dims nothing");

// restored by hand it is an ordinary playlist once more: the dim comes back
riding.document.getElementById("music-min").dispatchEvent({type: "click"});
assert.equal(ridedPop.classList.contains("minimized"), false);
assert.equal(ridedOverlay.hidden, false);
console.log("ok 1  a restored ride-along player dims again");

console.log("\nclient: music player backdrop - all assertions passed");
