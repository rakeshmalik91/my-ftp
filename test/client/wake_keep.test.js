/* Keeping the screen awake while a download runs: a phone set down to wait
   out a big zip would otherwise dim and lock, hiding the progress.

   The Screen Wake Lock API is used where a browser has it, and a muted
   one-pixel looping video where it does not - which is every plain-http LAN
   address the app is served on, so the video is the common path here. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const {install} = require("./dom_stub.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "wake-keep.js"), "utf8");

/* a Wake Lock API, the way a browser in a secure context offers it */
function makeLockApi() {
  const asked = [];
  const sentinel = {
    released: false,
    release: function () { sentinel.released = true; },
    addEventListener: function () {}
  };
  return {
    asked: asked,
    sentinel: sentinel,
    api: {
      request: function (what) {
        asked.push(what);
        return Promise.resolve(sentinel);
      }
    }
  };
}

/* the clip has to play to hold the screen awake, so a video carries a play()
   the test can watch; playOk(false) makes it refuse, as a browser does */
function videoAwareDocument(doc, playOk) {
  const played = [];
  const create = doc.createElement.bind(doc);
  doc.createElement = function (tag) {
    const el = create(tag);
    if (String(tag).toLowerCase() === "video") {
      el.play = function () {
        played.push(el);
        return playOk === false ? Promise.reject(new Error("refused"))
                                : Promise.resolve();
      };
      el.pause = function () { el._paused = true; };
    }
    return el;
  };
  return played;
}

function makePage(options) {
  options = options || {};
  const stub = install({
    location: {pathname: "/", search: "", href: "http://box:8080/"},
    navigator: options.navigator,
    fetch: function () { return Promise.resolve({ok: false}); },
  });
  const played = videoAwareDocument(stub.document, options.playOk);
  stub.window.MYFTP = {};
  return {stub: stub, doc: stub.document, played: played};
}

function boot(page) {
  new Function(SOURCE)();
}

function theVideo(doc) {
  return doc.querySelector(".dl-keep-awake");
}

async function testTheApiHoldsAndReleasesTheScreen() {
  const lock = makeLockApi();
  const page = makePage({navigator: {wakeLock: lock.api}});
  boot(page);
  page.stub.window.MYFTP.keepAwake(true);
  assert.deepEqual(lock.asked, ["display"],
                   "a display lock is asked for while the download runs");
  page.stub.window.MYFTP.keepAwake(true);
  assert.deepEqual(lock.asked, ["display"], "asking twice asks once");
  // the lock comes back from the browser as a promise
  await new Promise(resolve => setTimeout(resolve, 5));
  page.stub.window.MYFTP.keepAwake(false);
  assert.equal(lock.sentinel.released, true, "the lock is released after");
  assert.equal(theVideo(page.doc), null, "no clip where the API works");
  console.log("ok 1  the Wake Lock API is used where a browser has it");
}

async function testALockReleasedBeforeTheAnswerComesBack() {
  const lock = makeLockApi();
  const page = makePage({navigator: {wakeLock: lock.api}});
  boot(page);
  page.stub.window.MYFTP.keepAwake(true);
  // the download can be over before the browser has answered
  page.stub.window.MYFTP.keepAwake(false);
  await new Promise(resolve => setTimeout(resolve, 5));
  assert.equal(lock.sentinel.released, true,
               "a lock that landed after the download is let go again");
  console.log("ok 2  a lock that lands too late is let go again");
}

function testTheClipIsPlayedWhereThereIsNoApi() {
  const page = makePage();                     // no navigator.wakeLock
  boot(page);
  page.stub.window.MYFTP.keepAwake(true);
  const video = theVideo(page.doc);
  assert.ok(video, "a clip is created without the API");
  assert.equal(video.getAttribute("src"), "/__static__/keep-awake.mp4");
  assert.equal(video.muted, true, "a muted clip plays without a gesture");
  assert.equal(video.loop, true);
  assert.equal(video.getAttribute("playsinline"), "",
               "iOS must not open the clip full screen");
  assert.equal(video.getAttribute("aria-hidden"), "true");
  assert.equal(page.played.length, 1, "the clip is playing");

  page.stub.window.MYFTP.keepAwake(true);
  assert.equal(page.doc.querySelectorAll(".dl-keep-awake").length, 1,
               "asking twice must not stack a second clip");
  page.stub.window.MYFTP.keepAwake(false);
  assert.equal(theVideo(page.doc), null, "the clip is dropped when released");
  console.log("ok 3  a silent clip is played where there is no API");
}

async function testALockTheBrowserDroppedIsAskedForAgain() {
  const lock = makeLockApi();
  const page = makePage({navigator: {wakeLock: lock.api}});
  boot(page);
  const keep = page.stub.window.MYFTP;
  keep.keepAwake(true);
  await new Promise(resolve => setTimeout(resolve, 5));
  assert.deepEqual(lock.asked, ["display"]);
  // the browser drops a lock on its own: a hidden page cannot hold one
  lock.sentinel.released = true;
  page.doc.visibilityState = "hidden";
  page.doc.dispatchEvent({type: "visibilitychange"});
  assert.deepEqual(lock.asked, ["display"], "a hidden page is not asked again");
  page.doc.visibilityState = "visible";
  page.doc.dispatchEvent({type: "visibilitychange"});
  assert.deepEqual(lock.asked, ["display", "display"],
                   "the lock is asked for again when the page comes back");
  keep.keepAwake(false);
  page.doc.dispatchEvent({type: "visibilitychange"});
  assert.deepEqual(lock.asked, ["display", "display"],
                   "nothing is held once the download is over");
  console.log("ok 4  a dropped lock is asked for again while downloading");
}

async function testABrowserThatRefusesTheClipGivesUp() {
  const page = makePage({playOk: false});
  boot(page);
  page.stub.window.MYFTP.keepAwake(true);
  await new Promise(resolve => setTimeout(resolve, 5));
  assert.equal(theVideo(page.doc), null, "a refused clip is dropped");
  console.log("ok 5  a browser that refuses the clip leaves nothing behind");
}

async function main() {
  await testTheApiHoldsAndReleasesTheScreen();
  await testALockReleasedBeforeTheAnswerComesBack();
  testTheClipIsPlayedWhereThereIsNoApi();
  await testALockTheBrowserDroppedIsAskedForAgain();
  await testABrowserThatRefusesTheClipGivesUp();
  console.log("\nclient: keep-awake - all assertions passed");
}

main().catch(err => { console.error(err); process.exit(1); });
