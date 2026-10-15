/* The image viewer walks what the listing showed, and Escape goes back to the
   folder it was opened from.

   A folder filtered by search keeps that filter in the viewer: the arrows step
   through the matches the search left behind rather than through the files it
   had hidden. The addresses the viewer writes into the address bar also carry
   the listing's own query, so the way back - the header's back button, Escape,
   Backspace - lands on the listing with its search intact. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("path");

const dom = require("./dom_stub.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "image-viewer.js"), "utf8");

/* the stage, as image.html renders it: the image, the two arrows, the zoom bar
   and the counter */
function stagePage() {
  const doc = new dom.Document();
  const stage = doc.createElement("div");
  stage.id = "img-stage";
  const img = doc.createElement("img");
  img.id = "img-main";
  // the server renders the first image into the page, already loading
  img.setAttribute("src", "/Photos/B_01.JPG?raw=1&scale=1920");
  img.complete = true;
  img.naturalWidth = 160;
  img.naturalHeight = 120;
  stage.appendChild(img);
  ["img-prev", "img-next"].forEach(function (id) {
    const btn = doc.createElement("button");
    btn.id = id;
    btn.hidden = true;
    stage.appendChild(btn);
  });
  const bar = doc.createElement("div");
  bar.id = "img-zoombar";
  ["img-zoom-out", "img-zoom-in", "img-zoom-fit"].forEach(function (id) {
    bar.appendChild(doc.createElement("button")).id = id;
  });
  bar.appendChild(doc.createElement("span")).id = "img-zoom-level";
  stage.appendChild(bar);
  const count = doc.createElement("div");
  count.id = "img-count";
  count.hidden = true;
  stage.appendChild(count);
  doc.appendChild(stage);
  return doc;
}

function boot(search, nav) {
  const doc = stagePage();
  const env = dom.install({
    location: {pathname: "/Photos/B_01.JPG", search: search,
               href: "http://127.0.0.1:8999/Photos/B_01.JPG" + search,
               origin: "http://127.0.0.1:8999"},
  });
  Object.defineProperty(globalThis, "document",
                        {value: doc, configurable: true});
  env.window.IMG_NAV = nav;
  const opens = [];
  // the viewer writes the address bar as it walks, and asks the router when it
  // leaves: both are recorded here
  const bars = [];
  env.window.history.replaceState = function (state, title, url) {
    bars.push(url);
  };
  env.window.MYFTP = {
    registerView: function (name, def) { opens.def = def; },
    navigate: function (url, opts) {
      opens.push({url: url, opts: opts});
    }
  };
  new Function(SOURCE)();
  return {doc: doc, opens: opens, bars: bars, view: opens.def};
}

/* Six images in the folder, interleaved, so a search for the B-prefixed ones
   keeps three of them and hides the three in between. The current file is
   B_01, opened from a listing the search had filtered. */
function nav(search) {
  const qs = search ? SORTED + "&" + search : SORTED;
  return {
    images: ["A_01.JPG", "B_01.JPG", "A_02.JPG", "B_02.JPG",
             "A_03.JPG", "B_03.JPG"].map(function (name) {
      return {name: name, href: "/Photos/" + name + "?" + qs,
              src: "/Photos/" + name + "?raw=1&scale=1920"};
    }),
    index: 1,
    slideshow: false
  };
}

const SORTED = "sort=name&order=asc";
const MATCHES = "q=b_";

/* no search: every arrow of the folder walks, and the URLs keep the query */
const plain = boot("?" + SORTED, nav(""));
plain.view.mount();
assert.equal(plain.doc.getElementById("img-prev").hidden, false,
             "the arrows are shown when there is more than one image");
plain.doc.getElementById("img-next").onclick();
assert.equal(plain.doc.getElementById("img-main").getAttribute("src"),
             "/Photos/A_02.JPG?raw=1&scale=1920",
             "an arrow swaps the image in place");
assert.equal(plain.bars[plain.bars.length - 1],
             "/Photos/A_02.JPG?sort=name&order=asc",
             "and the address bar follows it");
assert.equal(plain.doc.getElementById("img-count").textContent, "3 / 6");
console.log("ok 1  with no search the arrows walk the whole folder");

/* a search that keeps three of the six: the arrows walk those three only */
const seen = boot("?" + SORTED + "&" + MATCHES, nav(MATCHES));
seen.view.mount();
seen.doc.getElementById("img-next").onclick();
assert.equal(seen.doc.getElementById("img-main").getAttribute("src"),
             "/Photos/B_02.JPG?raw=1&scale=1920",
             "the next arrow steps over the files the search had hidden");
assert.equal(seen.bars[seen.bars.length - 1],
             "/Photos/B_02.JPG?sort=name&order=asc&q=b_",
             "and keeps the search in the address bar");
seen.doc.getElementById("img-prev").onclick();
assert.equal(seen.doc.getElementById("img-main").getAttribute("src"),
             "/Photos/B_01.JPG?raw=1&scale=1920");
assert.equal(seen.doc.getElementById("img-count").textContent, "1 / 3",
             "the counter counts the matches, not the folder");
console.log("ok 1  a filtered listing keeps the search in the viewer");

/* Escape leaves the viewer for the folder the image came from, with the
   listing's query still in hand */
const back = boot("?" + SORTED + "&" + MATCHES, nav(MATCHES));
back.view.mount();
back.doc.dispatchEvent({type: "keydown", key: "Escape", target: back.doc,
                        preventDefault: function () {}});
assert.deepEqual(back.opens.map(function (o) { return o.url; }),
                 ["/Photos/?sort=name&order=asc&q=b_"],
                 "Escape opens the parent folder with the search it had");
console.log("ok 1  Escape goes back to the folder, search and all");

console.log("\nclient: image viewer arrows and Escape - all assertions passed");
