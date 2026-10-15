/* The zip progress card: a folder archive is streamed, so its size is not
   known until it is finished and the browser's own download bar has nothing
   to measure. The app polls the server (?zipprogress=<token>, carried on the
   download URL as ?zipjob=) and draws its own bar over the answer.

   Driven through the confirm dialog the way the header's Download button
   reaches it: a data-mp-dl anchor, then Download. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const {install} = require("./dom_stub.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "confirm-download.js"), "utf8");

/* a clock the test winds by hand: only the poll waits on it */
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
    advance: function () {
      now += 1000;
      const due = [...jobs.entries()].filter(j => j[1].at <= now)
        .sort((a, b) => a[0] - b[0]);
      due.forEach(job => { jobs.delete(job[0]); job[1].fn(); });
    },
    pending: function () { return jobs.size; }
  };
}

const tick = () => new Promise(resolve => setTimeout(resolve, 5));

function makePage(options) {
  options = options || {};
  const stub = install({
    location: {pathname: "/Downloads/music/", search: "",
               href: "http://box:8080/Downloads/music/"},
    fetch: options.fetch,
  });
  const timers = makeTimers();
  stub.window.setTimeout = timers.setTimeout;
  stub.window.clearTimeout = timers.clearTimeout;
  stub.window.MYFTP = {
    /* wake-keep.js provides this in the app: the hold is tested on its own */
    keepAwake: function () {}
  };
  return {stub: stub, doc: stub.document, timers: timers};
}

function boot(page) {
  new Function(SOURCE)();
}

function click(page, el) {
  page.doc.dispatchEvent({type: "click", target: el, button: 0,
                          defaultPrevented: false,
                          preventDefault: function () { this.defaultPrevented = true; }});
}

function pressDownload(page) {
  const modal = page.doc.querySelector(".dl-confirm");
  const buttons = modal.querySelectorAll('[data-act="go"]');
  assert.equal(buttons.length, 1, "the confirm card offers exactly one Download");
  buttons[0].onclick();
}

/* the progress card is built lazily with the confirm dialog, so a test that
   only wants the card opens the dialog once and puts it away */
function openDialog(page) {
  page.stub.window.MYFTP.download("/x/?zip=1", {name: "x"});
  page.doc.querySelector(".dl-confirm").hidden = true;
}

/* the answers the server gives: the size check first, then the polls */
function server(answers) {
  const asked = [];
  return {
    asked: asked,
    fetch: function (url) {
      asked.push(url);
      const next = answers.shift() || {ok: false, status: 404};
      return Promise.resolve({
        ok: next.ok !== false && next.status !== 404,
        status: next.status || (next.ok === false ? 404 : 200),
        json: () => Promise.resolve(next.body || null),
      });
    },
  };
}

async function testTheBarFollowsTheFilesAdded() {
  const net = server([
    {ok: true, body: {bytes: 5000, files: 4}},
    {ok: true, body: {bytes: 1000, entries: 1}},
    {ok: true, body: {bytes: 2500, entries: 2}},
    {ok: true, body: {bytes: 4096, entries: 4}},
  ]);
  const page = makePage({fetch: net.fetch});
  boot(page);
  // the header button is an anchor the server rendered, tagged data-mp-dl
  const a = page.doc.createElement("a");
  a.setAttribute("href", "/Downloads/music/?zip=1");
  a.setAttribute("data-mp-dl", "");
  a.setAttribute("data-mp-name", "music");
  page.doc.appendChild(a);
  click(page, a);
  await tick();
  pressDownload(page);
  await tick();
  page.timers.advance();          // the first poll, a beat after Download
  await tick();
  const card = page.doc.querySelector(".dl-prog-card");
  assert.ok(card, "confirming a zip opens the progress card");
  const fill = page.doc.querySelector(".dl-bar-fill");
  const status = page.doc.querySelector(".dl-prog-status");
  assert.equal(fill.style.width, "25%", "one of four files added: " + fill.style.width);
  assert.equal(status.textContent, "1 / 4 files · 1000 B", status.textContent);
  page.timers.advance();
  await tick();
  assert.equal(fill.style.width, "50%");
  page.timers.advance();
  await tick();
  assert.equal(fill.style.width, "100%");
  assert.equal(status.textContent, "4 / 4 files · 4.0 KB", status.textContent);
  /* every file is in, so the archive is finished: the card closes on that,
     without waiting for the server to forget the token */
  assert.equal(page.doc.querySelector(".dl-progress").hidden, true,
               "the card closes once every file is in");
  assert.equal(page.timers.pending(), 0, "and nothing keeps polling after it");
  // the download URL carries the token the polls ask about
  const polled = net.asked.filter(u => u.includes("zipprogress="));
  assert.equal(polled.length, 3, "one poll per answer: " + polled.length);
  const token = polled[0].split("zipprogress=")[1];
  const taken = page.doc.clickedNodes.map(a => a.getAttribute("href"));
  assert.ok(taken.length >= 1, "the browser was asked for the zip");
  assert.ok(taken[0].includes("zipjob=" + token),
            "the file carries the token its poll asks about: " + taken[0]);
  console.log("ok 1  the bar follows the files the archive adds");
}

async function testTheBarRunsWithoutAnItemCount() {
  const net = server([
    {ok: true, body: {bytes: 4096, files: 0}},
    {ok: true, body: {bytes: 700, entries: 0}},
  ]);
  const page = makePage({fetch: net.fetch});
  boot(page);
  const a = page.doc.createElement("a");
  a.setAttribute("href", "/Downloads/music/?zip=1");
  a.setAttribute("data-mp-dl", "");
  page.doc.appendChild(a);
  click(page, a);
  await tick();
  pressDownload(page);
  await tick();
  page.timers.advance();
  await tick();
  const fill = page.doc.querySelector(".dl-bar-fill");
  const status = page.doc.querySelector(".dl-prog-status");
  assert.ok(fill.classList.contains("indeterminate"),
            "with no item count the bar runs without an end of its own");
  assert.match(status.textContent, /700 B written/, status.textContent);
  console.log("ok 2  a zip with no item count still shows what is written");
}

async function testAFinishedArchiveClosesTheCard() {
  const net = server([
    {ok: true, body: {bytes: 5000, files: 2}},
    {ok: true, body: {bytes: 1000, entries: 1}},
    {ok: false, status: 404},            // the archive ended
  ]);
  const page = makePage({fetch: net.fetch});
  boot(page);
  const a = page.doc.createElement("a");
  a.setAttribute("href", "/Downloads/music/?zip=1");
  a.setAttribute("data-mp-dl", "");
  page.doc.appendChild(a);
  click(page, a);
  await tick();
  pressDownload(page);
  await tick();
  page.timers.advance();
  await tick();
  const card = page.doc.querySelector(".dl-progress");
  assert.equal(card.hidden, false, "the card is up while the archive streams");
  page.timers.advance();
  await tick();
  assert.equal(card.hidden, true, "the archive gone is a finished download");
  assert.equal(page.timers.pending(), 0, "and nothing keeps polling after it");
  console.log("ok 3  a finished archive closes the card");
}

async function testADownloadThatNeverStartedGivesUp() {
  /* the browser never asked for the file, so no token ever reaches the
     server: the watch stops rather than polling forever */
  const net = server([{ok: true, body: {bytes: 5000, files: 2}}]);
  const page = makePage({fetch: net.fetch});
  boot(page);
  const a = page.doc.createElement("a");
  a.setAttribute("href", "/Downloads/music/?zip=1");
  a.setAttribute("data-mp-dl", "");
  page.doc.appendChild(a);
  click(page, a);
  await tick();
  pressDownload(page);
  for (let i = 0; i < 10; i++) {
    page.timers.advance();
    await tick();
  }
  assert.equal(page.doc.querySelector(".dl-progress").hidden, true);
  console.log("ok 4  a download that never started is given up on");
}

async function testASingleFileIsNotWatched() {
  /* a raw file has a content length of its own: the browser's download bar
     already measures it, so no card is opened */
  const net = server([{ok: true, body: {bytes: 2048, files: 1}}]);
  const page = makePage({fetch: net.fetch});
  boot(page);
  const a = page.doc.createElement("a");
  a.setAttribute("href", "/Downloads/music/01%20one.mp3?raw=1");
  a.setAttribute("data-mp-dl", "");
  page.doc.appendChild(a);
  click(page, a);
  await tick();
  pressDownload(page);
  await tick();
  const card = page.doc.querySelector(".dl-progress");
  assert.equal(card.hidden, true, "a single file keeps its old behaviour");
  const polled = net.asked.filter(u => u.includes("zipprogress="));
  assert.equal(polled.length, 0, "nothing polls for a file download");
  console.log("ok 5  a single file download opens no card");
}

/* The card is dragged by its title bar, the way the music player's popup is.
   The stub has no layout, so the card is given the box a browser would give
   it and the pointer events that a mouse sends. */
async function testTheCardIsDraggedByItsTitleBar() {
  const page = makePage({fetch: () => Promise.resolve({ok: false})});
  boot(page);
  openDialog(page);                      // the card is built with the dialog
  const card = page.doc.querySelector(".dl-progress");
  card.hidden = false;
  card.setBoundingClientRect({x: 580, y: 700, width: 420, height: 100,
                              left: 580, top: 700,
                              right: 1000, bottom: 800});
  const head = card.querySelector(".dl-head");
  head.dispatchEvent({type: "pointerdown", target: head, button: 0,
                      clientX: 640, clientY: 730, pointerId: 1});
  // the card is anchored where it sits, then follows the pointer
  assert.equal(card.style.left, "580px", "anchored where it sits");
  assert.equal(card.style.top, "700px", "anchored where it sits");
  head.dispatchEvent({type: "pointermove", clientX: 500, clientY: 650,
                      pointerId: 1});
  assert.equal(card.style.left, "440px");
  assert.equal(card.style.top, "620px");
  // a finger that runs off the top-left is held inside the window
  head.dispatchEvent({type: "pointermove", clientX: 30, clientY: 20,
                      pointerId: 1});
  assert.equal(card.style.left, "0px", "clamped to the window");
  assert.equal(card.style.top, "0px", "clamped to the window");
  // and so is one dragged off the bottom-right
  head.dispatchEvent({type: "pointermove", clientX: 5000, clientY: 5000,
                      pointerId: 1});
  assert.equal(card.style.left, "860px", "kept inside the window width");
  assert.equal(card.style.top, "800px", "kept inside the window height");
  head.dispatchEvent({type: "pointerup", pointerId: 1});
  assert.equal(card.classList.contains("dragging"), false, "the drag ends");
  // a drag that started on the close button only closes the card
  const before = {left: card.style.left, top: card.style.top};
  const x = head.querySelector(".x");
  head.dispatchEvent({type: "pointerdown", target: x, button: 0,
                      clientX: 900, clientY: 730, pointerId: 2});
  head.dispatchEvent({type: "pointermove", clientX: 800, clientY: 730,
                      pointerId: 2});
  assert.deepEqual({left: card.style.left, top: card.style.top}, before,
                   "the close button is not a drag handle");
  console.log("ok 6  the card is dragged by its title bar");
}

async function testAPhoneSheetIsNotDragged() {
  const page = makePage({fetch: () => Promise.resolve({ok: false})});
  page.stub.window.innerWidth = 500;                 // a phone's width
  boot(page);
  openDialog(page);
  const card = page.doc.querySelector(".dl-progress");
  card.hidden = false;
  card.setBoundingClientRect({x: 0, y: 600, width: 486, height: 100,
                              left: 0, top: 600, right: 486, bottom: 700});
  const head = card.querySelector(".dl-head");
  head.dispatchEvent({type: "pointerdown", target: head, button: 0,
                      clientX: 200, clientY: 640, pointerId: 1});
  head.dispatchEvent({type: "pointermove", clientX: 40, clientY: 500,
                      pointerId: 1});
  assert.ok(!card.style.left, "a phone's card stays where it is put");
  console.log("ok 7  a phone width leaves the card alone");
}

async function main() {
  await testTheBarFollowsTheFilesAdded();
  await testTheBarRunsWithoutAnItemCount();
  await testAFinishedArchiveClosesTheCard();
  await testADownloadThatNeverStartedGivesUp();
  await testASingleFileIsNotWatched();
  await testTheCardIsDraggedByItsTitleBar();
  await testAPhoneSheetIsNotDragged();
  console.log("\nclient: zip progress - all assertions passed");
}

main().catch(err => { console.error(err); process.exit(1); });
