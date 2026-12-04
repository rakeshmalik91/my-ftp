/* The video player's walk-through arrows: laid over the picture like the image
   viewer's, hidden in fullscreen, and stepping only through what the listing's
   search left behind - a folder filtered by search keeps that filter, so the
   arrows never land on a file the search had hidden. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("path");

const dom = require("./dom_stub.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "video-player.js"), "utf8");

/* the player markup, as video.html renders it */
function playerPage() {
  const doc = new dom.Document();
  const wrap = doc.createElement("div");
  wrap.id = "vplayer";
  const video = doc.createElement("video");
  video.id = "vp-video";
  // a media element that never plays: only the wiring is under test
  video.paused = true;
  video.currentTime = 0;
  video.duration = 0;
  video.play = function () {
    video.paused = false;
    return Promise.resolve();
  };
  video.pause = function () { video.paused = true; };
  video.load = function () {};
  video.canPlayType = function () { return ""; };
  wrap.appendChild(video);
  ["vp-prev", "vp-next", "vp-arrow-prev", "vp-arrow-next",
   "vp-play", "vp-back10", "vp-fwd10", "vp-bigplay", "vp-status"].forEach(function (id) {
    wrap.appendChild(doc.createElement("button")).id = id;
  });
  doc.appendChild(wrap);
  return doc;
}

function boot(search, nav, src) {
  const doc = playerPage();
  const env = dom.install({
    location: {pathname: "/Videos/clip_b.mp4", search: search,
               href: "http://127.0.0.1:8999/Videos/clip_b.mp4" + search,
               origin: "http://127.0.0.1:8999"},
    // the conversion poll and the media element never run in the stub
    fetch: () => Promise.resolve({ok: true, json: () => Promise.resolve({})}),
  });
  Object.defineProperty(globalThis, "document",
                        {value: doc, configurable: true});
  env.window.VP_SRC = src || "/Videos/clip_b.mp4?raw=1";
  env.window.VP_TRANSCODE = null;
  env.window.VP_CONVERTED = false;
  env.window.VP_NAV = nav;
  const opens = [];
  env.window.MYFTP = {
    registerView: function (name, def) { opens.view = def; },
    navigate: function (url, opts) {
      opens.push({url: url, opts: opts});
    }
  };
  new Function(SOURCE)();
  return {doc: doc, opens: opens, view: opens.view};
}

const SORTED = "sort=name&order=asc";
/* four videos in the folder, one of them outside the search */
function nav(search) {
  const qs = search ? SORTED + "&" + search : SORTED;
  return {
    index: 1,
    videos: ["clip_a.mp4", "clip_b.mp4", "other.mp4", "clip_c.mp4"]
      .map(function (name) {
        return {name: name, href: "/Videos/" + name + "?" + qs};
      })
  };
}

/* no search: the arrows walk every video of the folder */
const all = boot("?" + SORTED, nav(""));
all.view.mount();
assert.equal(all.doc.getElementById("vp-arrow-next").hidden, false,
             "the arrows are shown when the folder holds more than one video");
all.doc.getElementById("vp-arrow-next").onclick();
assert.deepEqual(all.opens[all.opens.length - 1].url,
                 "/Videos/other.mp4?" + SORTED,
                 "with no search the next arrow is simply the next file");
console.log("ok 1  with no search the arrows walk the whole folder");

/* a search: the arrows walk the matches only */
const seen = boot("?" + SORTED + "&q=clip", nav("q=clip"));
seen.view.mount();
seen.doc.getElementById("vp-arrow-next").onclick();
assert.deepEqual(seen.opens[seen.opens.length - 1].url,
                 "/Videos/clip_c.mp4?" + SORTED + "&q=clip",
                 "the arrows step over the videos the search had hidden");
seen.doc.getElementById("vp-arrow-prev").onclick();
assert.deepEqual(seen.opens[seen.opens.length - 1].url,
                 "/Videos/clip_a.mp4?" + SORTED + "&q=clip");
console.log("ok 2  a filtered listing keeps the search in the player");

/* one video in the folder: no arrows to show */
const alone = boot("?" + SORTED, {index: 0,
                                  videos: [{name: "solo.mp4",
                                            href: "/Videos/solo.mp4?"
                                                + SORTED}]});
alone.view.mount();
assert.equal(alone.doc.getElementById("vp-arrow-next").hidden, true,
             "a single video has nowhere to go");
console.log("ok 3  a lone video shows no arrows");

/* transient network error after metadata retries at seeked position */
async function testSeekRetry() {
  const retry = boot("?" + SORTED, {index: 0, videos: [{name: "solo.mp4", href: "/Videos/solo.mp4"}]});
  retry.view.mount();
  const rv = retry.doc.getElementById("vp-video");
  let loads = 0;
  rv.load = function () { loads += 1; };
  rv.duration = 6000;
  rv.onloadedmetadata();
  rv.currentTime = 3216;
  rv.error = {code: 2};
  rv.onerror();
  assert.equal(retry.doc.getElementById("vp-status").textContent, "Buffering...");
  await new Promise((r) => setTimeout(r, 450));
  assert.equal(loads, 1, "network error after metadata reloads the stream");
  rv.onloadedmetadata();
  assert.equal(rv.currentTime, 3216, "retry seeks back to the target timestamp");
  console.log("ok 4  transient seek error retries at the target timestamp");

  /* decode error after metadata nudges forward and retries; exhausted retries show decode message */
  rv.onplaying();
  rv.currentTime = 3216;
  rv.error = {code: 3, message: "CHUNK_DEMUXER_ERROR"};
  rv.onerror();
  assert.equal(retry.doc.getElementById("vp-status").textContent, "Buffering...");
  await new Promise((r) => setTimeout(r, 450));
  rv.onloadedmetadata();
  assert.equal(rv.currentTime, 3221, "decode error nudges forward past the bad packet");
  rv.error = {code: 3, message: "CHUNK_DEMUXER_ERROR"};
  rv.onerror();
  assert.ok(retry.doc.getElementById("vp-status").textContent.includes("Decode error"));
  retry.view.unmount();
  console.log("ok 5  decode error nudges forward and surfaces message if retries exhaust");

  /* fullscreen keeps 100% size and supports -10s/+10s buttons */
  const fs = boot("?" + SORTED, {index: 0, videos: [{name: "solo.mp4", href: "/Videos/solo.mp4"}]});
  fs.view.mount();
  const fv = fs.doc.getElementById("vp-video");
  const fw = fs.doc.getElementById("vplayer");
  fv.duration = 200;
  fv.currentTime = 50;
  fs.doc.fullscreenElement = fw;
  fs.doc.dispatchEvent({type: "fullscreenchange"});
  assert.equal(fw.style.width, "", "fullscreen clears inline 80% width");
  fs.doc.getElementById("vp-fwd10").onclick();
  assert.equal(fv.currentTime, 60, "+10s button seeks forward 10s in fullscreen");
  fs.doc.getElementById("vp-back10").onclick();
  assert.equal(fv.currentTime, 50, "-10s button seeks back 10s in fullscreen");
  fs.doc.fullscreenElement = null;
  fs.view.unmount();
  console.log("ok 6  fullscreen sizing and +/-10s controls work");

  console.log("\nclient: video player arrows - all assertions passed");
}
testSeekRetry();
