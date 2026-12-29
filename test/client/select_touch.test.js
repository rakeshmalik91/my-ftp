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
function press(doc, tile) { pressAt(doc, tile, 10, 10); }
function pressAt(doc, tile, x, y) {
  doc.dispatchEvent({type: "pointerdown", target: tile, button: 0,
                     clientX: x, clientY: y,
                     preventDefault: function () {}});
}
function slide(doc, tile) { slideAt(doc, tile, 200, 200); }
function slideAt(doc, tile, x, y) {
  /* a touch never retargets: the move keeps arriving at the tile the press
     started on, and the finger's place is hit tested instead - the stub does
     that from the boxes layout() lays out. A touch event carries its
     coordinates on the touch itself, as in a browser. */
  doc.dispatchEvent({type: "pointermove", target: tile, clientX: x,
                     clientY: y, preventDefault: function () {}});
  doc.dispatchEvent({type: "touchmove", target: tile,
                     touches: [{clientX: x, clientY: y}],
                     preventDefault: function () {}});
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
/* the click a browser may still synthesize once a gesture is over: what the
   app did with it decides whether the tile's link is followed */
function clickOn(doc, tile) {
  const seen = {prevented: false};
  doc.dispatchEvent({type: "click", target: tile, button: 0,
                     preventDefault: function () { seen.prevented = true; }});
  return seen.prevented;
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
console.log("ok 2  a press held past 400ms starts the multiple selection");

/* the click the hold grew out of must not toggle the item straight back */
release(doc, page.a);
assert.equal(checked(page.a), true);
console.log("ok 3  the tap a hold grew out of is swallowed");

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
console.log("ok 4  a pointer the browser cancelled keeps the held item");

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
console.log("ok 5  a plain tap selects another item in or out");

/* a finger that slides across the listing scrolls it: nothing is selected.
   Outside touch mode a drag on a tile is the browser's, so the hold it would
   have started is dropped and the page pans - which is how you get back to
   the rest of a long listing. */
barButton(bar, "Done").onclick();       // leave the selection and clear it
press(doc, page.c);                     // no hold: the mode stays off
slide(doc, page.c);                     // a slide is a scroll, not a sweep
page.timers.advance(500);               // and the hold it would have started is gone
release(doc, page.c);
assert.equal(checked(page.c), false);
assert.equal(doc.body.classList.contains("touchmode"), false);
console.log("ok 6  a finger that slides away is a scroll, not a hold");

/* A phone lays the listing out in one column, so the sweep has boxes to hit
   test: a, b and c, stacked. The stub is coordinate-free until now. */
function layout() {
  page.a.setBoundingClientRect({left: 10, top: 10, right: 80, bottom: 40});
  page.b.setBoundingClientRect({left: 10, top: 50, right: 80, bottom: 80});
  page.c.setBoundingClientRect({left: 10, top: 90, right: 80, bottom: 120});
}
layout();

/* Once selection mode is on, a drag draws a marquee over the grid and every
   tile between the one the press started on and the one the finger is over
   joins the selection - the whole range, not the two ends of it. */
barButton(bar, "Done").onclick();
press(doc, page.a);
page.timers.advance(500);               // hold: a enters, mode is on
assert.equal(checked(page.a), true);
assert.equal(doc.body.classList.contains("touchmode"), true,
            "touch mode hands the tiles to the selection: they stop panning");
slideAt(doc, page.a, 45, 105);          // sweep from a down to c
assert.equal(checked(page.a), true);
assert.equal(checked(page.b), true);
assert.equal(checked(page.c), true);
console.log("ok 7  a drag takes the whole range from its start to its end");

/* dragging back the other way walks the range back with it */
slideAt(doc, page.a, 45, 65);           // the finger is over b again
assert.equal(checked(page.a), true);
assert.equal(checked(page.b), true);
assert.equal(checked(page.c), false);
slideAt(doc, page.a, 45, 25);           // and back to a
assert.equal(checked(page.a), true);
assert.equal(checked(page.b), false);
assert.equal(checked(page.c), false);
release(doc, page.a);
console.log("ok 8  a drag back walks the range back with it");

/* the lift of a hold or a sweep is no tap: whatever the phone synthesizes
   afterwards must not open the tile the gesture grew out of */
press(doc, page.b);
page.timers.advance(500);               // hold b: the mode adds it
assert.equal(clickOn(doc, page.b), true,
            "the click a hold leaves behind must not open the tile");
assert.equal(checked(page.b), true, "and it must not toggle it off either");
assert.equal(checked(page.a), true);
console.log("ok 9  the click a hold grows out of is swallowed, not followed");

/* in touch mode every drag on a tile is a sweep, held or not: the tiles no
   longer scroll, so there is no scroll left for a quick flick to be */
release(doc, page.b);
pressAt(doc, page.b, 45, 65);           // a quick press, no hold this time
slideAt(doc, page.b, 45, 105);          // straight into a drag
assert.equal(checked(page.a), true);
assert.equal(checked(page.b), true);
assert.equal(checked(page.c), true);
release(doc, page.b);
console.log("ok 10  in touch mode a quick drag on a tile sweeps too");

/* and the drag must never be handed back to the browser as a scroll: the
   touchmove that paints the box is held back */
let moved = {defaultPrevented: false};
pressAt(doc, page.b, 45, 65);
doc.dispatchEvent({type: "touchmove", target: page.b,
                   touches: [{clientX: 45, clientY: 105}],
                   preventDefault: function () { moved.defaultPrevented = true; }});
assert.equal(moved.defaultPrevented, true,
            "the sweep's touchmove must not let the page pan");
release(doc, page.b);
console.log("ok 11  the sweep holds the page still while it is dragged");

/* Done leaves the touch selection: the tiles scroll again, and a tap starts
   over again */
press(doc, page.c);
page.timers.advance(500);               // hold: c joins a and b
barButton(bar, "Done").onclick();
assert.equal(bar.hidden, true);
assert.equal(page.stub.window.MYFTP.touchSelecting(), false);
assert.equal(doc.body.classList.contains("touchmode"), false,
            "leaving the selection gives the tiles their scroll back");
console.log("ok 12  Done leaves the multiple selection");

/* the download bar hands the server only the held items */
press(doc, page.c);
page.timers.advance(500);
barButton(bar, "Download only the selected items as a zip").onclick();
assert.equal(page.calls.length, 1);
assert.equal(page.calls[0].url, "/Downloads/?zip=1&p=Downloads%2Fc.bin");
assert.equal(page.calls[0].opts.name, "1 item");
console.log("ok 13  the bar downloads a zip of the held items");

/* a mouse builds the same selection with no holding at all: Ctrl-click adds,
   Shift-click takes the range, and a plain pick starts over */
function click(doc, tile, mods) {
  const seen = {prevented: false};
  doc.dispatchEvent({type: "click", target: tile, button: 0,
                     ctrlKey: !!(mods && mods.ctrl),
                     shiftKey: !!(mods && mods.shift),
                     preventDefault: function () { seen.prevented = true; }});
  return seen.prevented;
}
barButton(bar, "Done").onclick();       // a mouse never holds, so leave the mode
press(doc, page.a);                     // a mouse press clears the hold's tap
assert.equal(click(doc, page.a, {ctrl: true}), true,
            "a Ctrl-click is answered here, not by the tile's link");
assert.equal(checked(page.a), true);
click(doc, page.b, {ctrl: true});
assert.equal(checked(page.a) && checked(page.b), true);
click(doc, page.c, {shift: true});      // the range from the anchor to c
assert.equal(checked(page.a) && checked(page.b) && checked(page.c), true);
click(doc, page.a);                     // a plain pick starts over
assert.equal(checked(page.a) || checked(page.b) || checked(page.c), false);
assert.equal(page.stub.window.MYFTP.touchSelecting(), false,
            "a mouse never enters touch mode");
console.log("ok 14  a mouse picks and ranges without any holding");
/* a tap on the folder's blank space clears and leaves touch mode */
release(doc, page.c);                   // the finger lifts off the held tile
doc.dispatchEvent({type: "click", target: page.listing, button: 0,
                   preventDefault: function () {}});
assert.equal(bar.hidden, true);
assert.equal(checked(page.c), false);
assert.equal(page.stub.window.MYFTP.touchSelecting(), false);
assert.equal(doc.body.classList.contains("touchmode"), false);
assert.equal(page.detailsClears() > 0, true);
console.log("ok 15  a tap on blank space clears the selection");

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
console.log("ok 16  a tap without a click still selects another item");

/* navigating away unmounts the service: the bar and the mode go with it */
page.services.select.unmount();
assert.equal(doc.querySelector(".sel-bar"), null);
console.log("ok 17  unmounting the listing drops the bar");

/* plain click sets the Shift-click anchor so Shift-clicking the next item
   selects only the range between them, never starting back at index 0 */
page.services.select.mount();
doc.dispatchEvent({type: "click", target: page.b, button: 0,
                   preventDefault: function () {}});
doc.dispatchEvent({type: "click", target: page.c, button: 0, shiftKey: true,
                   preventDefault: function () {}});
assert.equal(checked(page.a), false);
assert.equal(checked(page.b), true);
assert.equal(checked(page.c), true);
console.log("ok 18  plain click then shift-click selects only that range");

console.log("\nclient: touch multi-select - all assertions passed");
