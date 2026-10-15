/* The listing's search keeps every tile's address in step with what it shows,
   so a file opened out of a filtered listing carries that filter with it -
   by click, by the details pane, or in a new tab where the router is never
   involved. The viewers read the filter back from the URL to decide what their
   arrows walk. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("path");

const dom = require("./dom_stub.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "listing.js"), "utf8");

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

/* a listing of a folder and two files, as folder.html renders it */
function listingPage() {
  const doc = new dom.Document();
  const box = doc.createElement("input");
  box.id = "folder-search";
  doc.appendChild(box);
  ["IMG_0001.png", "beach.jpg", "trip/"].forEach(function (name) {
    const tile = doc.createElement("a");
    tile.classList.add("tile");
    const href = "/Photos/" + name;
    // the stub keeps dataset and attributes apart, so both are set: the
    // listing reads dataset, a new-tab click uses the attribute
    tile.setAttribute("href", href);
    tile.setAttribute("data-href", href);
    tile.dataset.href = href;
    tile.dataset.dir = name.slice(-1) === "/" ? "1" : "0";
    const label = doc.createElement("span");
    label.classList.add("tname");
    label.textContent = name.slice(-1) === "/" ? name.slice(0, -1) : name;
    tile.appendChild(label);
    doc.appendChild(tile);
  });
  return doc;
}

const page = listingPage();
const where = {pathname: "/Photos/", search: "?sort=name&order=asc",
              href: "http://127.0.0.1:8999/Photos/?sort=name&order=asc",
              origin: "http://127.0.0.1:8999"};
const timers = makeTimers();
const env = dom.install({
  location: where,
  setTimeout: timers.setTimeout,
  clearTimeout: timers.clearTimeout,
});
Object.defineProperty(globalThis, "document",
                      {value: page, configurable: true});
const registered = {};
env.window.MYFTP = {
  registerView: function (name, def) { registered[name] = def; },
  navigate: function () {}
};
// a real replaceState moves the address bar; the stub's does not
env.window.history.replaceState = function (state, title, url) {
  const parsed = new URL(url, where.href);
  where.pathname = parsed.pathname;
  where.search = parsed.search;
};

new Function(SOURCE)();
registered.listing.mount();
const doc = page;
const tiles = () => doc.querySelectorAll(".tile");
const box = doc.getElementById("folder-search");
const address = () => where.pathname + where.search;

/* before anything is typed the tiles are as the server sent them */
assert.equal(tiles()[0].dataset.href, "/Photos/IMG_0001.png");

/* a search: the address bar gains the term, and the tiles follow - after the
   debounce, so a keystroke never rewrites a folder's worth of addresses */
box.value = "img_";
box.dispatchEvent({type: "input"});
assert.equal(doc.location0, undefined);         // nothing recorded: debounce
assert.equal(tiles()[0].dataset.href, "/Photos/IMG_0001.png",
             "no rewrite mid-typing");
timers.advance(200);
assert.equal(address(), "/Photos/?sort=name&order=asc&q=img_");
assert.equal(tiles()[0].dataset.href,
             "/Photos/IMG_0001.png?sort=name&order=asc&q=img_",
             "the tile's address carries the sort and the search");
assert.equal(tiles()[0].getAttribute("href"),
             "/Photos/IMG_0001.png?sort=name&order=asc&q=img_",
             "the anchor itself too, for a new tab");
assert.equal(tiles()[1].getAttribute("href"),
             "/Photos/beach.jpg?sort=name&order=asc&q=img_",
             "every tile, not only the ones that match");
assert.equal(tiles()[2].getAttribute("href"),
             "/Photos/trip/?sort=name&order=asc",
             "a folder tile keeps the sort but never the search: walking into "
             + "one opens a fresh listing, and a term inherited from here "
             + "would only hide everything in it");
assert.equal(tiles()[1].hidden, true, "the tile is hidden all the same");
console.log("ok 1  a search rewrites every file tile's address");

/* clearing it takes the term back off again */
box.value = "";
box.dispatchEvent({type: "input"});
timers.advance(200);
assert.equal(tiles()[0].dataset.href,
             "/Photos/IMG_0001.png?sort=name&order=asc",
             "and clearing the search puts them back");
assert.equal(tiles()[1].hidden, false);
console.log("ok 2  clearing the search rewrites them back");

console.log("\nclient: search in the tile addresses - all assertions passed");
