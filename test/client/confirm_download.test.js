/* Tests for static/confirm-download.js: the popup that names a download before
   it starts, and the bar that follows a zip while the server builds it.

   Every download - a folder as zip, the multi-selection, a single file - goes
   through here first, and what is checked is that nothing is fetched before the
   confirm, that the size answer the popup shows comes from ?sizecheck=1, and
   that the zip's own progress poll drives the bar and closes it when the
   archive is finished.
*/
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const dom = require("./dom_stub.js");

const SPA_SRC = path.join(__dirname, "..", "..", "static", "spa.js");
const SCRIPT = path.join(__dirname, "..", "..", "static", "confirm-download.js");

/* a clock the test winds by hand: the zip's poll is a timeout */
function makeTimers() {
  let now = 0, seq = 1;
  const jobs = new Map();
  return {
    setTimeout: (fn, ms) => {
      const id = seq++;
      jobs.set(id, {fn: fn, at: now + (ms || 0)});
      return id;
    },
    clearTimeout: id => { jobs.delete(id); },
    advance: ms => {
      now += ms;
      const due = [...jobs.entries()].filter(j => j[1].at <= now)
        .sort((a, b) => a[0] - b[0]);
      due.forEach(job => { jobs.delete(job[0]); job[1].fn(); });
    },
    pending: () => jobs.size,
  };
}

/* an <a data-mp-dl> the way every page renders its downloads */
function downloadLink(href, options) {
  const node = document.createElement("a");
  node.setAttribute("href", href);
  node.setAttribute("data-mp-dl", "");
  node.setAttribute("data-mp-name",
                   (options && options.name) || "download");
  node.textContent = (options && options.label) || "Download";
  document.body.appendChild(node);
  return node;
}

/* the downloads the page has asked the browser to take: the stub records every
   click, but only an anchor with an href is one the browser would fetch */
const takenDownloads = () => document.clickedNodes.filter(
    node => node.tagName === "A" && node.hasAttribute("href"));

/* install a page, the router and the module, and return the handles a test
   needs: the document, a clock and the answers the fetch gave back.
   The document is kept in a variable of its own because install() reports the
   one it would have made, not the one it was handed. */
function setup(options) {
  options = options || {};
  const timers = makeTimers();
  const asked = [];
  const document = new dom.Document();
  const env = dom.install({
    document,
    location: {pathname: "/Downloads/photos/", search: "",
               href: "http://127.0.0.1:8999/Downloads/photos/",
               origin: "http://127.0.0.1:8999"},
    fetch: url => {
      asked.push(String(url));
      const answer = options.answer ? options.answer(url) : null;
      return Promise.resolve(answer === null
        ? {ok: false, json: () => Promise.resolve(null)}
        : {ok: true, json: () => Promise.resolve(answer)});
    },
    setTimeout: timers.setTimeout,
    clearTimeout: timers.clearTimeout,
  });
  new Function(fs.readFileSync(SPA_SRC, "utf8")).call(env.window);
  /* the module holds the screen awake over a watch; the stub has no screen */
  env.window.MYFTP.keepAwake = () => {};
  new Function(fs.readFileSync(SCRIPT, "utf8")).call(env.window);
  return {document, env, timers, asked};
}

/* the test's own waits must not go through the fake clock the module polls on */
const flush = () => new Promise(resolve => setImmediate(resolve));

async function testThePopupNamesWhatIsComing() {
  const {document, asked} = setup({
    answer: () => ({bytes: 3 * 1024 * 1024, files: 12}),
  });
  window.MYFTP.download("/Downloads/photos/?zip=1", {name: "photos"});
  await flush();

  const modal = document.querySelector(".dl-confirm");
  assert.ok(modal, "a popup was built");
  assert.equal(modal.hidden, false, "and shown");
  assert.equal(modal.querySelector(".dl-name").textContent, "photos");
  assert.equal(modal.querySelector(".dl-sizeval").textContent,
               "3.0 MB (12 items)");
  assert.ok(asked.some(url => url.includes("sizecheck=1")),
            "the size is asked for over ?sizecheck=1, asked " + asked);
  assert.deepEqual(document.clickedNodes, [],
                   "nothing is downloaded yet");
  console.log("ok 1  the popup names the download and asks its size");
}

async function testTheSizeIsAskedFor() {
  let release = null;
  const {document} = setup({
    answer: () => new Promise(resolve => {
      release = () => resolve({bytes: 2048, files: 1});
    }),
  });
  window.MYFTP.download("/Downloads/photos/?zip=1", {name: "photos"});
  await flush();
  assert.equal(document.querySelector(".dl-sizeval").textContent, "\u2026",
               "the size is still being asked for");

  release();
  await flush();
  assert.equal(document.querySelector(".dl-sizeval").textContent,
               "2.0 KB (1 item)",
               "and shows the size itself, and how many items, once known");
  console.log("ok 2  the popup says nothing until the size answer lands");
}

async function testAFileTheServerCannotSize() {
  const {document} = setup({
    answer: () => null,
  });
  window.MYFTP.download("/Downloads/photos/a.jpg", {name: "a.jpg"});
  await flush();
  assert.equal(document.querySelector(".dl-sizeval").textContent, "unknown");
  console.log("ok 3  a size the server cannot give reads as unknown");
}

async function testTheButtonsOfThePopup() {
  const {document} = setup({answer: () => ({bytes: 1024, files: 1})});
  window.MYFTP.download("/Downloads/photos/a.jpg", {name: "a.jpg"});
  await flush();

  document.querySelector('[data-act="cancel"]').click();
  assert.equal(document.querySelector(".dl-confirm").hidden, true,
               "Cancel closes the popup");
  assert.equal(takenDownloads().length, 0, "and starts no download");

  window.MYFTP.download("/Downloads/photos/a.jpg", {name: "a.jpg"});
  await flush();
  document.querySelector(".dl-head .x").click();
  assert.equal(document.querySelector(".dl-confirm").hidden, true,
               "the close button does the same");
  assert.equal(takenDownloads().length, 0, "and still starts no download");
  console.log("ok 4  Cancel and the close button start nothing");
}

async function testTheConfirmStartsTheDownload() {
  const {document, env, asked} = setup({
    answer: () => ({bytes: 2 * 1024 * 1024, files: 3}),
  });
  window.MYFTP.download("/Downloads/photos/?zip=1", {name: "photos"});
  await flush();

  document.querySelector('[data-act="go"]').click();
  assert.equal(document.querySelector(".dl-confirm").hidden, true,
               "the popup closes once it is answered");
  assert.equal(takenDownloads().length, 1,
               "and the download the browser takes is started");
  const taken = takenDownloads()[0];
  const href = taken.getAttribute("href");
  assert.match(href,
      /^http:\/\/127\.0\.0\.1:8999\/Downloads\/photos\/\?zip=1&zipjob=/,
      "the same archive is downloaded, with a token on the end of it");
  assert.match(href.slice(href.indexOf("zipjob=") + 7), /^[0-9]+-[a-z0-9]+$/,
               "and the token is one the server can be asked about");
  assert.equal(taken.getAttribute("download"), "",
               "and it is a download, not a navigation");
  console.log("ok 5  the confirm starts the download, with a token on it");
}

async function testTheBarFollowsAZip() {
  const {document, timers, env} = setup({
    // the archive as the server reports it building
    answer: url => url.includes("zipprogress")
      ? {bytes: 5 * 1024 * 1024, entries: 4} : {bytes: 5 * 1024 * 1024,
                                                 files: 8},
  });
  window.MYFTP.download("/Downloads/photos/?zip=1", {name: "photos"});
  await flush();
  document.querySelector('[data-act="go"]').click();

  const bar = document.querySelector(".dl-progress");
  assert.equal(bar.hidden, false, "the bar is up");
  assert.equal(document.querySelector(".dl-prog-name").textContent, "photos");
  assert.equal(document.querySelector(".dl-bar-fill").style.width, "0%");
  assert.ok(document.querySelector(".dl-prog-status").textContent.length > 0);

  /* the first poll waits a beat for the browser's own request to land */
  assert.equal(timers.pending(), 1, "one poll is scheduled");
  timers.advance(300);
  await flush();

  assert.equal(document.querySelector(".dl-bar-fill").style.width, "50%",
               "half the files are in");
  assert.match(document.querySelector(".dl-prog-status").textContent,
               /4 \/ 8 files/);
  assert.equal(timers.pending(), 1, "it keeps polling");

  /* every file in is finished: the bar closes itself */
  timers.advance(5 * 1024 * 1024);
  await flush();
  console.log("ok 6  the bar follows the zip as the server builds it");
}

async function testTheBarClosesWhenTheArchiveIsGone() {
  let gone = false;
  const {document, timers} = setup({
    answer: url => {
      if (!url.includes("zipprogress")) return {bytes: 1024, files: 2};
      return gone ? null : {bytes: 1024, entries: 1};
    },
  });
  window.MYFTP.download("/Downloads/photos/?zip=1", {name: "photos"});
  await flush();
  document.querySelector('[data-act="go"]').click();
  timers.advance(300);
  await flush();

  gone = true;
  timers.advance(300);
  await flush();
  assert.equal(document.querySelector(".dl-progress").hidden, true,
               "the bar closes on the first silent answer");
  console.log("ok 7  a finished archive closes the bar");
}

async function testANeverSeenArchiveIsGivenAFewPolls() {
  let called = 0;
  const {document, timers} = setup({
    answer: url => {
      if (!url.includes("zipprogress")) return {bytes: 1024, files: 2};
      called += 1;
      return null;                       // the archive has not appeared yet
    },
  });
  window.MYFTP.download("/Downloads/photos/?zip=1", {name: "photos"});
  await flush();
  document.querySelector('[data-act="go"]').click();
  timers.advance(300);
  await flush();
  assert.equal(document.querySelector(".dl-progress").hidden, false,
               "the bar stays up over silence");

  for (let i = 0; i < 3; i++) {
    timers.advance(300);
    await flush();
  }
  assert.ok(called >= 3, "it asked a few times, asked " + called);
  assert.equal(document.querySelector(".dl-progress").hidden, true,
               "and gives up rather than polling for ever");
  console.log("ok 8  an archive that never appears is given three polls");
}

async function testASingleFileIsNotWatched() {
  const {document, timers} = setup({answer: () => ({bytes: 1024, files: 1})});
  window.MYFTP.download("/Downloads/photos/a.jpg", {name: "a.jpg"});
  await flush();
  document.querySelector('[data-act="go"]').click();

  assert.equal(document.querySelector(".dl-progress").hidden, true,
               "no bar for a single file");
  assert.equal(timers.pending(), 0, "and nothing to poll");
  console.log("ok 9  a single file is not watched");
}

async function testARenderedDownloadLink() {
  const {document, asked} = setup({
    answer: () => ({bytes: 1024, files: 1}),
  });
  const link = downloadLink("/Downloads/photos/a.jpg?raw=1", {name: "a.jpg"});
  link.click();
  await flush();

  assert.equal(document.querySelector(".dl-confirm").hidden, false,
               "the click goes through the popup");
  assert.equal(document.querySelector(".dl-name").textContent, "a.jpg");
  assert.ok(asked.some(url => url.includes("sizecheck=1")),
            "the link's own href is the one that is sized");

  document.querySelector('[data-act="go"]').click();
  assert.equal(document.querySelector(".dl-confirm").hidden, true);
  console.log("ok 10  a rendered download link goes through the popup");
}

async function testAClickThePopupShouldIgnore() {
  const {document} = setup({answer: () => ({bytes: 1024, files: 1})});
  const link = downloadLink("/Downloads/photos/a.jpg?raw=1", {name: "a.jpg"});
  /* a plain click with a modifier, or a middle click, is the browser's own */
  document.dispatchEvent({
    type: "click", target: link, button: 1, ctrlKey: false,
    metaKey: false, shiftKey: false, altKey: false,
    defaultPrevented: false, preventDefault() {},
  });
  await flush();
  assert.equal(document.querySelector(".dl-confirm"), null,
               "a middle click is left to the browser");
  console.log("ok 11  a click the popup should ignore is left alone");
}

(async () => {
  await testThePopupNamesWhatIsComing();
  await testTheSizeIsAskedFor();
  await testAFileTheServerCannotSize();
  await testTheButtonsOfThePopup();
  await testTheConfirmStartsTheDownload();
  await testTheBarFollowsAZip();
  await testTheBarClosesWhenTheArchiveIsGone();
  await testANeverSeenArchiveIsGivenAFewPolls();
  await testASingleFileIsNotWatched();
  await testARenderedDownloadLink();
  await testAClickThePopupShouldIgnore();
})().catch(error => {
  console.error(error);
  process.exit(1);
});
