/* The details pane's arrows walk what the listing shows. A search hides the
   tiles it filtered out - and with them, the date groups it empties - but the
   tiles stay in the DOM, so the arrow keys used to step straight through them
   and leave the pane describing an item that was nowhere on screen. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const {install} = require("./dom_stub.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "details-panel.js"), "utf8");

function node(doc, tag, id, cls) {
  const el = doc.createElement(tag);
  if (id) el.setAttribute("id", id);
  if (cls) el.setAttribute("class", cls);
  return el;
}

/* a folder listing under a search: one open group holding three tiles - the
   middle one filtered out - and a second group the search emptied, hidden
   with it, as folder.html renders them */
function detailsPage() {
  const stub = install({
    fetch: () => Promise.resolve({ok: false, json: () => Promise.resolve({})}),
  });
  const doc = stub.document;
  const services = {};
  // the shell provides MYFTP; only the hooks the pane uses
  stub.window.MYFTP = {
    registerService: function (name, def) { services[name] = def; },
    navigate: function () {},
    download: function () {},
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

  const groups = node(doc, "div", null, "groups");
  function group(hidden) {
    const g = node(doc, "details", null, "group");
    g.hidden = hidden;
    const grid = node(doc, "div", null, "grid");
    g.appendChild(grid);
    groups.appendChild(g);
    return grid;
  }
  const openGrid = group(false);
  const emptiedGrid = group(true);
  function tile(grid, name) {
    const el = node(doc, "a", null, "tile");
    // the stub keeps dataset and attributes apart, so both are set
    el.setAttribute("data-name", name);
    el.setAttribute("data-dir", "0");
    el.setAttribute("data-href", "/Photos/" + name);
    el.setAttribute("data-kind", "file");
    el.setAttribute("data-type", "bin");
    el.dataset.name = name;
    el.dataset.dir = "0";
    el.dataset.kind = "file";
    el.dataset.type = "bin";
    el.dataset.href = "/Photos/" + name;
    el.dataset.size = "1024";
    el.dataset.created = "2026-01-01 10:00";
    el.dataset.modified = "2026-01-02 10:00";
    const icon = node(doc, "span", null, "ticon");
    icon.textContent = "X";
    el.appendChild(icon);
    grid.appendChild(el);
    return el;
  }
  const alpha = tile(openGrid, "alpha.bin");
  const bravo = tile(openGrid, "bravo.bin");
  const charlie = tile(openGrid, "charlie.bin");
  tile(emptiedGrid, "delta.bin");
  doc.appendChild(groups);

  // what listing.js's filter() leaves behind: the tile hidden, its group too
  bravo.hidden = true;

  return {stub: stub, services: services, alpha: alpha, bravo: bravo,
          charlie: charlie};
}

const page = detailsPage();
new Function(SOURCE)();                 // the pane registers itself
page.services.details.mount();          // the router mounts it on the listing

const doc = page.stub.document;
const selectedName = function () {
  const tile = doc.querySelector(".tile.selected");
  return tile ? tile.getAttribute("data-name") : null;
};
function key(k) {
  doc.dispatchEvent({type: "keydown", key: k, target: {tagName: "BODY"},
                     preventDefault: function () {}});
}

/* the pane opens on the first tile the search left showing */
assert.equal(selectedName(), "alpha.bin",
             "the pane must open on a visible tile");
assert.equal(doc.getElementById("dp-name").textContent, "alpha.bin");
console.log("ok 1  the pane opens on a tile the search left showing");

/* right steps to the next shown tile, jumping over the hidden one */
key("ArrowRight");
assert.equal(selectedName(), "charlie.bin",
             "the right arrow must skip a tile the search filtered out: "
             + selectedName());
assert.equal(doc.getElementById("dp-name").textContent, "charlie.bin",
             "the pane describes the tile on screen, not a hidden one");
console.log("ok 2  the right arrow skips a filtered-out tile");

/* the last shown tile is the end of the walk: the tile in the group the
   search emptied is not the next stop */
key("ArrowRight");
assert.equal(selectedName(), "charlie.bin",
             "a tile inside a hidden group is not a stop either");
console.log("ok 3  a hidden group's tiles are not a stop");

/* left walks back over the same gap */
key("ArrowLeft");
assert.equal(selectedName(), "alpha.bin",
             "the left arrow must skip the filtered-out tile too");
console.log("ok 4  the left arrow skips a filtered-out tile");

/* when the search takes the selected tile away, the pane clears and the
   arrows start again from the first tile still shown */
key("ArrowRight");
assert.equal(selectedName(), "charlie.bin");
page.charlie.hidden = true;
doc.dispatchEvent({type: "folder-filter"});
assert.equal(selectedName(), null,
             "a selection the search hid must be dropped");
key("ArrowRight");
assert.equal(selectedName(), "alpha.bin",
             "with nothing selected the right arrow picks the first shown "
             + "tile, never a filtered-out one");
console.log("ok 5  a hidden selection is dropped and the walk restarts");

console.log("\nclient: details pane arrows under a search - all assertions passed");
