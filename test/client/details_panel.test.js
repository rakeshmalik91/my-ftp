/* The details pane's Download button: a file hands out its raw bytes, a folder
   its zip. A folder has no raw route, so ?raw=1 used to serve the folder's
   HTML listing as the download. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("path");

const {install} = require("./dom_stub.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "details-panel.js"), "utf8");

function node(doc, tag, id, cls) {
  const el = doc.createElement(tag);
  if (id) el.setAttribute("id", id);
  if (cls) el.setAttribute("class", cls);
  return el;
}

function detailsPage() {
  const stub = install({
    fetch: () => Promise.resolve({ok: false, json: () => Promise.resolve({})}),
  });
  const doc = stub.document;
  const calls = [];
  const navigated = [];
  const services = {};
  // the shell provides MYFTP; only the two hooks the pane uses
  stub.window.MYFTP = {
    registerService: function (name, def) { services[name] = def; },
    navigate: function (href) { navigated.push(href); },
    download: function (href, opts) { calls.push({href: href, opts: opts}); },
  };

  const panel = node(doc, "aside", "details-panel", "details-panel");
  panel.appendChild(node(doc, "div", "dp-preview", "dp-preview"));
  /* the rows exactly as templates/folder.html renders them: every value is a
     <b class="dp-value">, and only Name has no placeholder of its own */
  const rows = node(doc, "div", null, "dp-rows");
  ["dp-name", "dp-type", "dp-size", "dp-created", "dp-modified",
   "dp-path"].forEach(function (id) {
    const row = node(doc, "div", null, "dp-row");
    row.appendChild(node(doc, "span", null, null));
    value(row, id);
    rows.appendChild(row);
  });
  panel.appendChild(rows);
  const empty = node(doc, "p", "dp-empty", "dp-empty");
  empty.textContent = "Select a file to see its details.";
  empty.hidden = true;
  panel.appendChild(empty);
  const actions = node(doc, "div", null, "dp-actions");
  actions.appendChild(node(doc, "button", "dp-open", "btn"));
  actions.appendChild(node(doc, "button", "dp-download", "btn"));
  actions.appendChild(node(doc, "button", "dp-jpg", "btn"));
  panel.appendChild(actions);
  doc.appendChild(panel);

  const grid = node(doc, "div", null, "grid");
  function value(row, id) {
    const el = node(doc, "b", id, "dp-value");
    el.textContent = "-";
    row.appendChild(el);
    return el;
  }
  function tile(name, opts) {
    const el = node(doc, "a", null, "tile");
    /* a real DOM mirrors data-* attributes into dataset; the stub keeps them
       apart, so both are set here */
    el.setAttribute("data-name", name);
    el.setAttribute("data-dir", opts.dir ? "1" : "0");
    el.setAttribute("data-href", opts.href);
    el.setAttribute("data-kind", opts.kind);
    el.setAttribute("data-type", opts.type);
    el.dataset.name = name;
    el.dataset.dir = opts.dir ? "1" : "0";
    el.dataset.kind = opts.kind;
    el.dataset.type = opts.type;
    el.dataset.href = opts.href;
    el.dataset.size = "1024";
    el.dataset.created = "2026-01-01 10:00";
    el.dataset.modified = "2026-01-02 10:00";
    const icon = node(doc, "span", null, "ticon");
    icon.textContent = opts.icon || "X";
    el.appendChild(icon);
    grid.appendChild(el);
    return el;
  }
  const folder = tile("Hindi", {dir: true, kind: "folder", type: "folder",
                                href: "/Downloads/music/Hindi/?sort=name&order=asc",
                                icon: "\uD83D\uDCC1"});
  const file = tile("a.bin", {dir: false, kind: "file", type: "bin",
                              href: "/Downloads/a.bin?sort=name&order=asc"});
  const videoTile = tile("clip.mp4", {dir: false, kind: "video", type: "video",
                                      href: "/Downloads/clip.mp4?sort=name&order=asc"});
  const imageTile = tile("pic.jpg", {dir: false, kind: "image", type: "image",
                                     href: "/Downloads/pic.jpg?sort=name&order=asc"});
  doc.appendChild(grid);

  const rowText = {};
  ["dp-name", "dp-type", "dp-size", "dp-created", "dp-modified",
   "dp-path"].forEach(function (id) {
    rowText[id] = () => doc.getElementById(id).textContent;
  });

  return {stub: stub, calls: calls, services: services, navigated: navigated,
          previewEl: doc.getElementById("dp-preview"),
          downloadBtn: doc.getElementById("dp-download"),
          openBtn: doc.getElementById("dp-open"),
          jpgBtn: doc.getElementById("dp-jpg"),
          emptyEl: doc.getElementById("dp-empty"),
          rows: rows, rowText: rowText,
          folder: folder, file: file,
          videoTile: videoTile, imageTile: imageTile};
}

function click(doc, el) {
  /* the stub has no bubbling: the pane listens on the document, so the event
     is dispatched there with the tile as its target, as a real click arrives */
  doc.dispatchEvent({type: "click", target: el, button: 0,
                     preventDefault: function () {}});
}

const page = detailsPage();
new Function(SOURCE)();                 // the pane registers itself
page.services.details.mount();          // the router mounts it on a listing

click(page.stub.document, page.folder);
page.downloadBtn.onclick();
assert.equal(page.calls.length, 1);
assert.match(page.calls[0].href, /[\?&]zip=1$/,
             "a folder must download as its zip, not its listing: "
             + page.calls[0].href);
assert.equal(page.calls[0].opts.name, "Hindi");
console.log("ok 1  a folder downloads as its zip");

click(page.stub.document, page.file);
page.downloadBtn.onclick();
assert.equal(page.calls.length, 2);
assert.match(page.calls[1].href, /[\?&]raw=1$/,
             "a file still downloads its raw bytes: " + page.calls[1].href);
assert.equal(page.calls[1].opts.name, "a.bin");
console.log("ok 2  a file downloads its raw bytes");

/* while a touch selection is being built, a double tap toggles items instead
   of opening one (the multiple selection owns the gesture) */
function doubleTap() {
  page.stub.document.dispatchEvent(
      {type: "dblclick", target: page.folder, button: 0,
       preventDefault: function () {}});
}
page.stub.window.MYFTP.touchSelecting = function () { return true; };
doubleTap();
assert.equal(page.navigated.length, 0,
             "a double tap must not navigate while selecting");
page.stub.window.MYFTP.touchSelecting = function () { return false; };
doubleTap();
assert.deepEqual(page.navigated, [page.folder.dataset.href]);
console.log("ok 3  a double tap opens again once the selection is done");

/* ---- a cleared selection leaves nothing on the pane ------------------- */

/* Every row a picked file filled in goes back to the placeholder the page
   renders it with: a stale selector once left the whole pane filled in
   underneath the "select a file" message. */
const ROW_IDS = ["dp-name", "dp-type", "dp-size", "dp-created", "dp-modified",
                 "dp-path"];

click(page.stub.document, page.file);
assert.equal(page.rowText["dp-type"](), "bin",
             "a picked file fills its rows in");
assert.equal(page.rowText["dp-size"](), "1.00 KB (1,024 bytes)");
assert.equal(page.rowText["dp-created"](), "2026-01-01 10:00");
assert.equal(page.rowText["dp-modified"](), "2026-01-02 10:00");
assert.equal(page.rowText["dp-path"](),
             "/Downloads/a.bin");
assert.equal(page.emptyEl.hidden, true);

page.stub.window.MYFTP.clearDetailsSelection();
assert.equal(page.emptyEl.hidden, false,
             "the pane says nothing is picked");
ROW_IDS.forEach(function (id) {
  const blank = id === "dp-name" ? "" : "-";
  assert.equal(page.rowText[id](), blank,
               id + " is left showing " + JSON.stringify(page.rowText[id]())
               + " instead of its placeholder");
});
assert.equal(page.stub.document.querySelectorAll(".tile.selected").length, 0,
             "no tile stays picked");
assert.equal(page.openBtn.disabled, true, "Open is dead again");
assert.equal(page.jpgBtn.disabled, true, "and so is Save as JPG");
console.log("ok 4  a cleared selection clears every row of the pane");

/* a folder tile selected and then dropped, the same way */
click(page.stub.document, page.folder);
assert.equal(page.rowText["dp-name"](), "Hindi");
page.stub.window.MYFTP.clearDetailsSelection();
ROW_IDS.forEach(function (id) {
  const blank = id === "dp-name" ? "" : "-";
  assert.equal(page.rowText[id](), blank, "a folder's " + id + " is cleared");
});
console.log("ok 5  a dropped folder selection clears the pane too");

/* the search hiding the picked tile clears it as well */
click(page.stub.document, page.file);
assert.equal(page.rowText["dp-type"](), "bin");
page.file.hidden = true;
page.stub.document.dispatchEvent(
    new (page.stub.window.CustomEvent || function (t) { this.type = t; })(
        "folder-filter"));
assert.equal(page.emptyEl.hidden, false, "a hidden pick leaves nothing on");
assert.equal(page.rowText["dp-type"](), "-");
console.log("ok 6  the search hiding the picked item clears the pane");

/* video preview sets poster with &frame=1, image preview uses &thumb=1 */
click(page.stub.document, page.videoTile);
const vid = page.previewEl.querySelector("video");
assert.ok(vid, "video tile creates a video element in preview");
assert.match(vid.src || vid.getAttribute("src"), /[\?&]raw=1/, "video src has raw=1");
assert.match(vid.poster || vid.getAttribute("poster"), /[\?&]raw=1&frame=1/, "video poster has raw=1&frame=1");
console.log("ok 7  video preview has poster with &frame=1");

click(page.stub.document, page.imageTile);
const img = page.previewEl.querySelector("img");
assert.ok(img, "image tile creates an img element in preview");
assert.match(img.src || img.getAttribute("src"), /[\?&]raw=1&thumb=1/, "image src has raw=1&thumb=1");
console.log("ok 8  image preview uses &thumb=1");

console.log("\nclient: details pane download - all assertions passed");
