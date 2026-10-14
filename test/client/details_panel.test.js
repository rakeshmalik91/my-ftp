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

  const panel = node(doc, "aside", "details-panel", "dp");
  ["dp-preview", "dp-name", "dp-type", "dp-size", "dp-created",
   "dp-modified"].forEach(function (id) {
    panel.appendChild(node(doc, "div", id));
  });
  const empty = node(doc, "p", "dp-empty", "dp-empty");
  empty.hidden = false;
  panel.appendChild(empty);
  const actions = node(doc, "div", null, "dp-actions");
  actions.appendChild(node(doc, "button", "dp-open", "btn"));
  actions.appendChild(node(doc, "button", "dp-download", "btn"));
  actions.appendChild(node(doc, "button", "dp-jpg", "btn"));
  panel.appendChild(actions);
  const rows = node(doc, "div", null, "dp-rows");
  const pathRow = node(doc, "div", null, "dp-row");
  pathRow.appendChild(node(doc, "span", "dp-path"));
  rows.appendChild(pathRow);
  panel.appendChild(rows);
  doc.appendChild(panel);

  const grid = node(doc, "div", null, "grid");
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
  doc.appendChild(grid);

  return {stub: stub, calls: calls, services: services, navigated: navigated,
          downloadBtn: doc.getElementById("dp-download"),
          folder: folder, file: file};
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
console.log("ok 1  a file downloads its raw bytes");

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
console.log("ok 1  a double tap opens again once the selection is done");

console.log("\nclient: details pane download - all assertions passed");
