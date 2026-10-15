/* The music queue walks the files the listing showed: a folder filtered by
   search keeps only its matches, exactly as the image and video viewers'
   arrows do, so the player's previous/next never lands on a track the search
   had filtered out. A queue that rode along from another page is left alone. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const {playerPage, boot} = require("./music_page.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "music-player.js"), "utf8");

/* three tracks in the folder, of which the search keeps two */
const TRACKS = ["live one.mp3", "studio one.mp3", "live two.mp3"]
  .map(function (name) {
    return {name: name, rel: "music/" + name, href: "/music/" + name,
            src: "/music/" + name + "?raw=1", art: null, dur: null};
  });

function start(opts, nav, before) {
  const stub = playerPage(opts);
  stub.window.MUSIC_NAV = nav || {
    tracks: TRACKS, shuffle: false, folderArt: null,
    durations: "/music/?durations=1"
  };
  if (before) before(stub);
  new Function(SOURCE)();
  return stub;
}

const rows = doc =>
  [...doc.querySelectorAll("#music-queue li .qname")]
      .map(li => li.textContent);
const title = doc => doc.getElementById("music-title").textContent;

/* a search in force: the queue holds the matches, and next steps through them */
const seen = start({search: "?sort=name&order=asc&q=live"});
assert.deepEqual(rows(seen.document),
                 ["live one.mp3", "live two.mp3"],
                 "the queue holds only the matches: " + rows(seen.document));
assert.equal(title(seen.document), "live one.mp3");
seen.document.getElementById("music-next").dispatchEvent({type: "click"});
assert.equal(title(seen.document), "live two.mp3",
             "next steps over the track the search had hidden");
console.log("ok 1  a searched folder plays only its matches");

/* no search: the whole folder, as always */
const plain = start({});
assert.deepEqual(rows(plain.document),
                 ["live one.mp3", "studio one.mp3", "live two.mp3"],
                 "an unfiltered folder keeps every track");
console.log("ok 2  an unfiltered folder plays the whole folder");

/* a queue saved on another page rides along untouched */
const saved = start({}, null, function (stub) {
  localStorage.setItem("myftp.music", JSON.stringify({
    tracks: TRACKS, at: 0, playing: false, shuffled: false,
    title: "some album", folderArt: null
  }));
});
assert.deepEqual(rows(saved.document),
                 ["live one.mp3", "studio one.mp3", "live two.mp3"],
                 "a saved queue is not re-filtered by a folder's search");
console.log("ok 3  a queue that rode along is left as it was");

console.log("\nclient: the queue follows the search - all assertions passed");
