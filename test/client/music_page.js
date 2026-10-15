/* The music player's page fixture: the markup serve.py renders (a folder
   playlist or a single song) plus the browser bits the player needs, booted
   against the DOM stub. Shared by the player's client tests. */
"use strict";

const {install} = require("./dom_stub.js");

function node(doc, tag, id, cls) {
  const el = doc.createElement(tag);
  if (id) el.setAttribute("id", id);
  if (cls) el.setAttribute("class", cls);
  return el;
}

/* The browser's user gesture, and the task boundary around media events.

   Handlers that run inside a gesture may resume an AudioContext or start
   playback; iOS refuses both from anywhere else. A media event ("play",
   "pause") is a task the browser fires *after* the gesture that caused it is
   over - which is the whole reason an audio graph opened from the play event
   stays suspended, and what the player now works around. */
const browser = {
  gesture: false,
  log: [],                     // what the player did, in order: media-play, ...
  tasks: [],                   // media events waiting for their task

  click(stub, id) {
    const el = stub.document.getElementById(id);
    browser.gesture = true;
    try {
      /* the stub does not bubble, so the click is also fired on the document
         the way it arrives there from a real click */
      el.dispatchEvent({type: "click"});
      stub.document.dispatchEvent({type: "click", target: el});
    } finally {
      browser.gesture = false;
    }
  },

  /* a media event is queued, not fired inline: the browser only dispatches it
     once the gesture that started it is over */
  fire(target, type) {
    browser.tasks.push([target, type]);
  },

  /* the task loop runs, which is when a queued "play" event arrives */
  flush() {
    while (browser.tasks.length) {
      const job = browser.tasks.shift();
      const saved = browser.gesture;
      browser.gesture = false;             // the gesture is long over
      try {
        job[0].dispatchEvent({type: job[1]});
      } finally {
        browser.gesture = saved;
      }
    }
  },

  /* a tap: the player listens for pointerdown to revive the meter, which the
     stub's capture listeners see whether the event is fired on the document
     or on the element itself */
  tap(stub, id) {
    const el = id ? stub.document.getElementById(id) : stub.document;
    browser.gesture = true;
    try {
      stub.document.dispatchEvent({type: "pointerdown", target: el,
                                   button: 0, clientX: 1, clientY: 1,
                                   preventDefault() {}});
    } finally {
      browser.gesture = false;
    }
  }
};

/* A media element that behaves like the browser's: play() starts it and fires
   the "play" event the player listens for. */
function wireAudio(audio) {
  audio.paused = true;
  audio.currentTime = 0;
  audio.duration = 0;
  /* a real src property reflects its attribute, which the stub keeps apart */
  Object.defineProperty(audio, "src", {
    get() { return audio.getAttribute("src") || ""; },
    set(value) { audio.setAttribute("src", value); }
  });
  audio.play = function () {
    audio.paused = false;
    browser.log.push("media-play");
    browser.fire(audio, "play");
    return Promise.resolve();
  };
  audio.pause = function () {
    audio.paused = true;
    browser.log.push("media-pause");
    browser.fire(audio, "pause");
  };
  audio.load = function () {};
  return audio;
}

/* The popup markup as the server renders it: `solo` is the file page's
   version, with no close button and no durations endpoint. `wide` stands for a
   desktop-width window, where minimize/restore exists. `track` is the single
   MUSIC_NAV entry the folder page's payload carries. */
function playerPage(opts) {
  opts = opts || {};
  /* a frame loop the test advances by hand: the meter's draw callback is
     queued, as a browser's paint would run it */
  const frameQueue = new Map();
  let nextFrame = 1;
  const stub = install({
    // the watchdog timer would keep node alive otherwise
    setInterval: () => 0,
    clearInterval: () => {},
    fetch: () => Promise.resolve({ok: false, json: () => Promise.resolve({})}),
    requestAnimationFrame: cb => {
      const id = nextFrame++;
      frameQueue.set(id, cb);
      return id;
    },
    cancelAnimationFrame: id => { frameQueue.delete(id); },
  });
  /* the listing a playlist was opened from, search and all - on the one
     location object the module reads through, so a test can move it */
  stub.location.pathname = "/music/";
  stub.location.search = opts.search || "";
  stub.location.href = "http://127.0.0.1:8999/music/"
      + stub.location.search;
  stub.runFrame = function () {
    const queued = [...frameQueue.entries()];
    frameQueue.clear();
    queued.forEach(function (job) { job[1](); });
  };
  stub.window.matchMedia = () => ({matches: !!opts.wide});
  /* the meter measures it, and it is 1 unless a test says otherwise */
  stub.window.devicePixelRatio = opts.dpr || 1;
  if (opts.AudioContext) {
    stub.window.AudioContext = opts.AudioContext;
    /* the silent twin the meter feeds from: a second element, as in a
       browser, with nothing recorded - only the graph's own calls count */
    stub.window.Audio = function () {
      const twin = node(doc, "audio");
      twin.paused = true;
      twin.play = function () {
        twin.paused = false;
        return Promise.resolve();
      };
      twin.pause = function () { twin.paused = true; };
      twin.load = function () {};
      return twin;
    };
  }
  const doc = stub.document;

  const overlay = node(doc, "div", "mp-overlay", "mp-overlay");
  overlay.hidden = true;                       // the template ships it hidden
  doc.appendChild(overlay);

  const pop = node(doc, "div", "music-pop", "music-pop");
  if (opts.solo) pop.classList.add("solo");
  const head = node(doc, "div", null, "mp-head");
  head.appendChild(node(doc, "span", null, "mp-icon"));
  head.appendChild(node(doc, "span", "music-folder-name", "mp-title"));
  head.appendChild(node(doc, "button", "music-min", "mp-min"));
  if (!opts.solo) {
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
  info.appendChild(wireAudio(node(doc, "audio", "music-audio",
                                  "music-audio")));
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
  /* a browser's unsized canvas: 300x150, which the CSS would stretch into the
     meter's short box unless the player resizes it. A hidden canvas has no box
     at all, exactly as in a browser. */
  vis.width = 300;
  vis.height = 150;
  vis.getBoundingClientRect = () => (vis.hidden
      ? {width: 0, height: 0, top: 0, left: 0}
      : {width: 300, height: 54, top: 0, left: 0});
  /* the drawing surface is stable, so a test can read back what was drawn and
     which font was used; the note is recorded in the log, the bars are not */
  const ctx2d = {clearRect() {}, fillRect() {}, fillStyle: ""};
  ctx2d.fillText = function (text) { browser.log.push("note:" + text); };
  vis.getContext = () => ctx2d;
  vis.ctx2d = ctx2d;
  info.appendChild(vis);
  const hint = node(doc, "p", "music-hint", "music-hint");
  hint.hidden = true;
  info.appendChild(hint);
  now.appendChild(info);
  pop.appendChild(now);

  const queue = node(doc, "ol", "music-queue", "music-queue");
  pop.appendChild(queue);
  doc.appendChild(pop);

  const track = {name: "01 one.mp3", rel: "music/01 one.mp3",
                 href: "/music/01%20one.mp3",
                 src: "/music/01%20one.mp3?raw=1", art: null, dur: null};
  stub.window.MUSIC_NAV = {
    tracks: [track], solo: !!opts.solo, shuffle: false, folderArt: null,
    // a single song carries no durations: it is one file, probed on demand
    durations: opts.solo ? null : "/music/?durations=1",
  };
  return stub;
}

const SOURCE = require("node:fs").readFileSync(
    require("node:path").join(__dirname, "..", "..", "static", "music-player.js"),
    "utf8");

/* Runs the player's IIFE against the globals the stub installed. */
function boot(stub) {
  new Function(SOURCE)();
  return stub;
}

module.exports = {playerPage: playerPage, boot: boot, wireAudio: wireAudio,
                  browser: browser, node: node};