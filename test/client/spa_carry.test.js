/* The search a listing was filtered with rides into the file you open out of
   it.

   A search typed after the page loaded never reached the tiles' hrefs, so the
   file page used to arrive with nothing in its query: the viewer then had no
   idea what the listing showed and the arrows walked the whole folder,
   filtered-out items and all. The router carries the term across the hop
   instead, and the viewer reads it back from the URL - which is also what
   Escape, the header's back button and Backspace land on. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("path");

const dom = require("./dom_stub.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "spa.js"), "utf8");

const ORIGIN = "http://127.0.0.1:8999";
const PHOTOS = ORIGIN + "/searchtest/pics/?sort=name&order=asc&q=img_000";

/* A listing of one folder and one file, as the server renders it, with a
   search in force. */
const page = dom.folderPage({tiles: [dom.tile("a.txt"),
                                     dom.tile("IMG_0002.png")]});

/* the address bar the router writes through, exactly as a browser's does */
const where = {pathname: "/searchtest/pics/", search: "?sort=name&order=asc&q=img_000",
               href: PHOTOS, origin: ORIGIN};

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
      [...jobs.entries()].filter(j => j[1].at <= now)
        .sort((a, b) => a[0] - b[0])
        .forEach(job => { jobs.delete(job[0]); job[1].fn(); });
    }
  };
}

const asked = [];
const assigned = [];
const timers = makeTimers();
const env = dom.install({
  document: page.document,
  location: where,
  fetch: url => {
    asked.push(url);
    return Promise.resolve({
      ok: true,
      headers: {get: () => "text/html; charset=utf-8"},
      text: () => Promise.resolve("<html><body><main>x</main></body></html>")
    });
  },
  setTimeout: timers.setTimeout,
  clearTimeout: timers.clearTimeout,
  DOMParser: function () {
    return {parseFromString: () => new dom.Document()};
  },
});
env.window.location = {assign: url => assigned.push(url)};
/* a browser's history moves the address bar; the router writes through it, and
   the next hop decides what to carry from where it now stands. The stub's own
   history is inert, so the moves are made here instead. */
function move(href) {
  const parsed = new URL(href, where.href);
  where.pathname = parsed.pathname;
  where.search = parsed.search;
}
env.window.history.pushState = function (state, title, url) { move(url); };
env.window.history.replaceState =
    function (state, title, url) { move(url); };

new Function(SOURCE)();

const page_load = () => new Promise(resolve => setImmediate(resolve));

(async () => {
/* the tile href is what the server sent, without a term: the search was typed
   after the page had been rendered */
env.window.MYFTP.navigate("/searchtest/pics/IMG_0002.png?sort=name&order=asc");
await page_load();
assert.ok(asked[0].indexOf("IMG_0002.png") !== -1, "a file page was asked for");
assert.ok(asked[0].indexOf("q=img_000") !== -1,
          "the search rode into the file's own URL: " + asked[0]);
console.log("ok 1  a file opened from a filtered listing carries the search");

/* a folder is a fresh start: it never inherits the term of the listing you
   were looking at */
env.window.MYFTP.navigate("/searchtest/pics/");
await page_load();
assert.ok(asked[1].indexOf("q=") === -1,
          "a folder hop keeps no search of its own: " + asked[1]);
console.log("ok 2  a folder hop starts fresh");

/* the slideshow, on the other hand, plays this very listing: it is the folder's
   own URL with a flag on the end, so the search in force stays in force for
   the arrows that walk it */
move(PHOTOS);
env.window.MYFTP.navigate("/searchtest/pics/?slideshow=1");
await page_load();
assert.ok(asked[2].indexOf("q=img_000") !== -1,
          "the same listing's slideshow keeps it: " + asked[2]);
console.log("ok 3  a slideshow of the same listing keeps the search");

/* a file that already carries a term keeps its own */
env.window.MYFTP.navigate(
    "/searchtest/pics/IMG_0001.png?sort=name&order=asc&q=other");
await page_load();
assert.ok(asked[3].indexOf("q=other") !== -1, "its own term wins");
assert.ok(asked[3].indexOf("img_000") === -1,
          "and the old one is not piled on top: " + asked[3]);
console.log("ok 4  a file's own term wins");

console.log("\nclient: search carried into a file - all assertions passed");
})().catch(error => {
  console.error(error);
  process.exit(1);
});
