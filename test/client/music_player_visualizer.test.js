/* The spectrum meter on iOS: the browser spends a gesture's audio permission
   on the play() it honours, and refuses an AudioContext resume from the very
   same gesture - so the meter can only come up on the tap that follows
   playback, never with it. That cannot be automated, so the meter paints the
   cue on itself until the bars take over.

   The fake contexts model the two platforms: iOS refuses a resume outside a
   gesture, a desktop one never does. */
"use strict";

const assert = require("node:assert/strict");

const {playerPage, boot, browser} = require("./music_page.js");

const WAITING = "Tap to start visualizer";

/* An AudioContext as iOS hands it out: suspended until a gesture resumes it.
   Its analyser reports silence or a signal, as the browser's would. */
function iOSContext(opts) {
  opts = opts || {};
  function Ctx() {
    this.state = "suspended";
    this.destination = {};
    this.resume = () => {
      if (!browser.gesture) {
        browser.log.push("resume:refused");
        return Promise.reject(new Error("not a gesture"));
      }
      browser.log.push("resume:gesture");
      this.state = "running";
      return Promise.resolve();
    };
    this.createAnalyser = () => {
      browser.log.push("analyser");
      return {fftSize: 256, smoothingTimeConstant: 0, frequencyBinCount: 128,
              connect() {}, disconnect() {},
              getByteFrequencyData(out) {
                /* a twin the browser refused to play feeds nothing at all */
                out.fill(opts.silent ? 0 : 96);
              }};
    };
    this.createGain = () => ({gain: {}, connect() {}, disconnect() {}});
    this.createMediaElementSource = () => ({connect() {}, disconnect() {}});
  }
  return Ctx;
}

/* What every other browser hands out: a context that runs anywhere. */
function desktopContext() {
  function Ctx() {
    this.state = "running";
    this.destination = {};
    this.resume = () => {
      browser.log.push("resume:anywhere");
      this.state = "running";
      return Promise.resolve();
    };
    this.createAnalyser = () => {
      browser.log.push("analyser");
      return {fftSize: 256, smoothingTimeConstant: 0, frequencyBinCount: 128,
              connect() {}, disconnect() {},
              getByteFrequencyData(out) { out.fill(96); }};
    };
    this.createGain = () => ({gain: {}, connect() {}, disconnect() {}});
    this.createMediaElementSource = () => ({connect() {}, disconnect() {}});
  }
  return Ctx;
}

const settled = () => new Promise(resolve => setImmediate(resolve));

(async () => {
  /* iOS: the playlist autoplays, the gesture is over before the play event,
     and the meter waits - with the cue painted on itself. */
  const ios = boot(playerPage({AudioContext: iOSContext()}));
  browser.flush();                            // the autoplay's play event
  assert.equal(ios.document.getElementById("mp-vis").hidden, false,
               "the meter is on screen");
  assert.equal(browser.log.includes("analyser"), false,
               "autoplay wires no audio graph without a gesture");
  assert.equal(browser.log.includes("note:" + WAITING), true,
               "the meter shows the cue while it waits");
  /* the buffer was sized to the box the moment the meter showed: the default
     300x150 stretched into it is what squeezed the text vertically */
  const iosMeter = ios.document.getElementById("mp-vis");
  assert.equal(iosMeter.height, 54, "the buffer matches the meter's height");
  assert.equal(iosMeter.width, 300, "the buffer matches the meter's width");
  assert.equal(iosMeter.ctx2d.font, "500 13px system-ui, -apple-system, Segoe UI, sans-serif",
               "the cue is painted at its reading size");
  console.log("ok 1  iOS: the meter waits, and says so on itself");

  /* A device pixel ratio above 1: the buffer is that much larger, and the cue
     is scaled with it, so it reads the same and is never squeezed. */
  const hi = boot(playerPage({AudioContext: iOSContext(), dpr: 2}));
  browser.flush();
  const hiMeter = hi.document.getElementById("mp-vis");
  assert.deepEqual([hiMeter.width, hiMeter.height], [600, 108],
                   "the buffer follows the device pixel ratio");
  assert.equal(hiMeter.ctx2d.font,
               "500 26px system-ui, -apple-system, Segoe UI, sans-serif",
               "the cue is scaled to the buffer, not squeezed by it");
  console.log("ok 2  the cue reads the same at a higher pixel ratio");

  /* The tap after it: the cue goes as the bars come up. */
  browser.log.length = 0;
  browser.tap(ios, "music-pop");
  await settled();
  ios.runFrame();                              // the next paint
  assert.equal(browser.log.includes("resume:gesture"), true,
               "the tap resumed the context");
  assert.equal(browser.log.includes("analyser"), true,
               "the bars are wired by that tap");
  assert.equal(browser.log.includes("note:" + WAITING), false,
               "the cue is gone once the bars run");
  console.log("ok 3  iOS: the next tap starts the meter and drops the cue");

  /* A graph that is wired but silent - the twin a browser refused to play
     after a refresh leaves the meter blank. The cue stands in for the bars. */
  const blank = boot(playerPage({AudioContext: iOSContext({silent: true})}));
  browser.flush();
  browser.log.length = 0;
  browser.tap(blank, "music-pop");
  await settled();
  blank.runFrame();                            // the next paint
  assert.equal(browser.log.includes("analyser"), true,
               "the graph is wired all the same");
  assert.equal(browser.log.includes("note:" + WAITING), true,
               "a blank meter still shows the cue");
  console.log("ok 4  a wired-but-silent meter shows the cue instead of bars");

  /* A desktop context runs from the play event itself, so the cue is never
     painted there at all. */
  const desk = boot(playerPage({AudioContext: desktopContext()}));
  browser.log.length = 0;
  browser.flush();
  await settled();
  desk.runFrame();                             // the next paint
  assert.equal(browser.log.includes("analyser"), true,
               "a desktop browser wires the meter on its own");
  assert.equal(browser.log.includes("note:" + WAITING), false,
               "no cue is shown where none is needed");
  console.log("ok 5  elsewhere: the meter starts on its own, with no cue");

  console.log("\nclient: music player meter cue - all assertions passed");
})();
