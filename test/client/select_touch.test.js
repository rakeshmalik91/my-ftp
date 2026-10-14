/* Multi-select on a touch device: a tap that stays down on a tile enters the
   multiple selection, the taps that follow toggle, and Done leaves it again.

   Booted against the DOM stub the way the router mounts the service, with
   controllable timers so a press can be held past the 400ms threshold. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("path");

const {install} = require("./dom_stub.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "select.js"), "utf8");

/* a clock the test winds by hand: window.setTimeout only queues */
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
    advance: function (ms) {
      now += ms;
      const due = [...jobs.entries()].filter(j => j[1].at <= now)
        .sort((a, b) => a[0] - b[0]);
      due.forEach(job => { jobs.delete(job[0]); job[1].fn(); });
    },
    pending: function () { return jobs.size; }
  };
}

function node(doc, tag, id, cls) {
  const el = doc.createElement(tag);
  if (id) el.setAttribute("id", id);
  if (cls) el.setAttribute("class", cls);
  return el;
}

function listingPage() {
  const stub = install({});
  const timers = makeTimers();
  stub.window.setTimeout = timers.setTimeout;
  stub.window.clearTimeout = timers.clearTimeout;
  const doc = stub.document;
  const calls = [];
  const services = {};
  let detailsClears = 0;
  stub.location.pathname = "/Downloads/";
  stub.window.MYFTP = {
    registerService: function (name, def) { services[name] = def; },
    download: function (url, opts) { calls.push({url: url, opts: opts}); },
    clearDetailsSelection: function () { detailsClears++; }
  };

  const listing = node(doc, "div", null, "listing");
  const grid = node(doc, "div", null, "grid");
  function tile(name) {
    const el = node(doc, "a", null, "tile");
    el.setAttribute("data-href", "/Downloads/" + encodeURIComponent(name));
    el.setAttribute("data-name", name);
    const label = node(doc, "span", null, "tname");
    label.textContent = name;
    el.appendChild(label);
    grid.appendChild(el);
    return el;
  }
  const a = tile("a.bin");
  const b = tile("b.bin");
  const c = tile("c.bin");
  listing.appendChild(grid);
  doc.appendChild(listing);
  return {stub: stub, timers: timers, calls: calls, services: services,
          listing: listing, a: a, b: b, c: c,
          detailsClears: function () { return detailsClears; }};
}

/* A touch tap arrives as pointerdown, then touchend, then pointerup and - on
   some phones, where the details pane's preventDefault does not suppress it -
   the synthesized click. All are dispatched, exactly as a phone does. */
function press(doc, tile) {
  doc.dispatchEvent({type: "pointerdown", target: tile, button: 0,
                     clientX: 10, clientY: 10,
                     preventDefault: function () {}});
}
function slide(doc, tile) {
  doc.dispatchEvent({type: "pointermove", target: tile, clientX: 200,
                     clientY: 200, preventDefault: function () {}});
}
function release(doc, tile) {
  doc.dispatchEvent({type: "touchend", target: tile,
                     changedTouches: [tile],
                     preventDefault: function () {}});
  doc.dispatchEvent({type: "pointerup", target: tile, button: 0,
                     clientX: 10, clientY: 10,
                     preventDefault: function () {}});
  doc.dispatchEvent({type: "click", target: tile, button: 0,
                     preventDefault: function () {}});
}
function tap(doc, tile) {
  press(doc, tile);
  release(doc, tile);
}
function contextMenu(doc, tile) {
  const seen = {prevented: false};
  doc.dispatchEvent({type: "contextmenu", target: tile, button: 0,
                     preventDefault: function () { seen.prevented = true; }});
  return seen.prevented;
}
function checked(tile) { return tile.classList.contains("checked"); }
/* the stub does not parse innerHTML, so an icon button is found by its title */
function barButton(bar, text) {
  return bar.childNodes.find(function (el) {
    return el.textContent === text || el.title === text;
  }) || null;
}

const page = listingPage();
new Function(SOURCE)();                 // the service registers itself
page.services.select.mount();           // the router mounts it on the listing
const bar = page.stub.document.querySelector(".sel-bar");
assert.ok(bar, "the selection bar was built");
const doc = page.stub.document;

/* a short tap is an ordinary tap: nothing is selected */
tap(doc, page.a);
assert.equal(checked(page.a), false);
assert.equal(bar.hidden, true);
assert.equal(page.stub.window.MYFTP.touchSelecting(), false);
console.log("ok 1  a short tap selects nothing");

/* the hold itself enters the selection, before the finger lifts */
press(doc, page.a);
assert.equal(contextMenu(doc, page.a), true,
             "the browser's long-press menu must stand down");
page.timers.advance(500);
assert.equal(checked(page.a), true);
assert.equal(bar.hidden, false);
assert.equal(barButton(bar, "Done") !== null, true, "Done is offered");
assert.equal(page.stub.window.MYFTP.touchSelecting(), true);
console.log("ok 1  a press held past 400ms starts the multiple selection");

/* the click the hold grew out of must not toggle the item straight back */
release(doc, page.a);
assert.equal(checked(page.a), true);
console.log("ok 1  the tap a hold grew out of is swallowed");

/* A phone takes the gesture over while a finger is still down (its long-press
   menu), which cancels the pointer before the finger ever lifts. The item
   held must stay selected all the same. */
press(doc, page.a);
page.timers.advance(500);               // the hold counts
doc.dispatchEvent({type: "pointercancel", target: page.a, button: 0,
                   preventDefault: function () {}});
assert.equal(checked(page.a), true, "a cancelled pointer undoes the hold");
release(doc, page.a);
assert.equal(checked(page.a), true,
             "the lift of a held item must not toggle it back off");
console.log("ok 1  a pointer the browser cancelled keeps the held item");

/* with touch mode on, a plain tap selects another item, in or out */
tap(doc, page.b);
assert.equal(checked(page.a), true);
assert.equal(checked(page.b), true);
tap(doc, page.b);
assert.equal(checked(page.a), true);
assert.equal(checked(page.b), false);
tap(doc, page.b);                       // and back in again
assert.equal(checked(page.b), true);
/* a second hold adds to the selection instead of starting over */
press(doc, page.c);
page.timers.advance(500);
assert.equal(checked(page.a), true);
assert.equal(checked(page.b), true);
assert.equal(checked(page.c), true);
release(doc, page.c);
console.log("ok 1  a plain tap selects another item in or out");

/* a finger that slides across the listing scrolls it: nothing is selected */
barButton(bar, "Done").onclick();       // leave the selection and clear it
press(doc, page.a);
page.timers.advance(500);               // a hold starts it again
assert.equal(checked(page.a), true);
press(doc, page.c);
slide(doc, page.c);
page.timers.advance(500);
release(doc, page.c);
assert.equal(checked(page.c), false);
console.log("ok 1  a finger that slides away is a scroll, not a hold");

/* Done leaves the touch selection: a tap starts over again */
press(doc, page.c);
page.timers.advance(500);               // hold: c joins a and b
barButton(bar, "Done").onclick();
assert.equal(bar.hidden, true);
assert.equal(page.stub.window.MYFTP.touchSelecting(), false);
console.log("ok 1  Done leaves the multiple selection");

/* the download bar hands the server only the held items */
press(doc, page.c);
page.timers.advance(500);
barButton(bar, "Download only the selected items as a zip").onclick();
assert.equal(page.calls.length, 1);
assert.equal(page.calls[0].url, "/Downloads/?zip=1&p=Downloads%2Fc.bin");
assert.equal(page.calls[0].opts.name, "1 item");
console.log("ok 1  the bar downloads a zip of the held items");

/* a tap on the folder's blank space clears and leaves touch mode */
release(doc, page.c);                   // the finger lifts off the held tile
doc.dispatchEvent({type: "click", target: page.listing, button: 0,
                   preventDefault: function () {}});
assert.equal(bar.hidden, true);
assert.equal(checked(page.c), false);
assert.equal(page.stub.window.MYFTP.touchSelecting(), false);
assert.equal(page.detailsClears() > 0, true);
console.log("ok 1  a tap on blank space clears the selection");

/* a touch that never got a click still selects: the tap is answered from
   touchend alone, which is all some phones ever deliver */
page.services.select.unmount();
page.services.select.mount();
press(doc, page.a);
page.timers.advance(500);               // hold starts the selection
doc.dispatchEvent({type: "touchend", target: page.a, changedTouches: [page.a],
                   preventDefault: function () {}});   // no click at all
press(doc, page.b);
doc.dispatchEvent({type: "touchend", target: page.b, changedTouches: [page.b],
                   preventDefault: function () {}});
assert.equal(checked(page.a), true);
assert.equal(checked(page.b), true);
console.log("ok 1  a tap without a click still selects another item");

/* navigating away unmounts the service: the bar and the mode go with it */
page.services.select.unmount();
assert.equal(doc.querySelector(".sel-bar"), null);
console.log("ok 1  unmounting the listing drops the bar");

console.log("\nclient: touch multi-select - all assertions passed");
