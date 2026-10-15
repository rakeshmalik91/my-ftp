/* The loading indicator a hop shows: some folders answer slowly - a listing of
   many files to size and group, the first look at a tree of images to
   classify - and a click that seems to do nothing reads as a broken app. A hop
   that answers at once must show nothing, a slow one shows the folder it is
   waiting for, and the indicator goes the moment the answer lands. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const dom = require("./dom_stub.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "spa.js"), "utf8");

/* a clock the test winds by hand: the indicator's wait is a timeout */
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
    }
  };
}

const SLOW = "/Photos/2024-11-01%20-%20Sambhar%20Lake/10341102/"
           + "?sort=name&order=asc";

(async () => {
const page = dom.folderPage({tiles: [dom.tile("a.txt")]});
const timers = makeTimers();
const fellBack = [];
const env = dom.install({
  document: page.document,
  location: {pathname: "/Photos/", search: "",
             href: "http://127.0.0.1:8999/Photos/",
             origin: "http://127.0.0.1:8999"},
  // the answer a folder page gives: a full document, as the server renders it
  fetch: () => Promise.resolve({
    ok: true,
    headers: {get: () => "text/html; charset=utf-8"},
    text: () => Promise.resolve("<html><body><main>x</main></body></html>")
  }),
  setTimeout: timers.setTimeout,
  clearTimeout: timers.clearTimeout,
  DOMParser: function () {
    return {parseFromString: () => new dom.Document()};
  },
});
/* a hop that cannot be swapped falls back to a full load; the router hands it
   to the browser through window.location */
env.window.location = {assign: url => fellBack.push(url)};
env.window.history.pushState = () => {};

new Function(SOURCE)();                     // the router boots the shell

const loading = env.window.MYFTP.loading;
assert.ok(loading, "the router exposes the loading indicator");
const box = () => page.document.getElementById("spa-loading");

/* shown and hidden at once: a hop that answers straight away says nothing */
loading.show("/x/");
assert.ok(box(), "the indicator is built when first asked for");
assert.equal(box().hidden, false);
loading.hide();
assert.equal(box().hidden, true);

/* a hop into the folder that takes a while to answer */
env.window.MYFTP.navigate(SLOW);
assert.equal(box().hidden, true,
             "an instant hop shows no indicator");
timers.advance(200);
assert.equal(box().hidden, false,
             "a hop that waits shows what it is waiting for");
const label = page.document.querySelector(".spa-loading-path");
assert.ok(label, "the card carries the folder it is opening");
assert.equal(label.textContent, "/Photos/2024-11-01 - Sambhar Lake/10341102/",
             "the folder is shown as a readable path");

// a second hop replaces what the card says, and still waits
env.window.MYFTP.navigate("/Downloads/music/?sort=size&order=desc");
assert.equal(box().hidden, false, "the newer hop keeps the indicator up");
timers.advance(200);
assert.equal(label.textContent, "/Downloads/music/",
             "the card follows the hop that is now waiting");

// the test's own wait must not go through the fake clock
await new Promise(resolve => setImmediate(resolve));
assert.equal(box().hidden, true,
             "the indicator goes once the page has arrived");
  console.log("ok 1  a slow hop shows a loader, a fast one shows none");
})().catch(error => {
  console.error(error);
  process.exit(1);
});
