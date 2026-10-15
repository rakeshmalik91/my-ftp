/* The music player's backdrop: a single song opened from the file page is not
   a modal window, so the dim overlay stays off; a folder playlist keeps it.

   The player is booted against the DOM stub with a server-rendered popup and
   the overlay's hidden flag is checked after boot. */
"use strict";

const assert = require("node:assert/strict");

const {playerPage, boot} = require("./music_page.js");

const solo = boot(playerPage({solo: true}));
assert.equal(solo.document.getElementById("mp-overlay").hidden, true,
             "a single song must not dim the page behind it");
assert.equal(solo.document.getElementById("music-pop").classList.contains(
    "solo"), true);
console.log("ok 1  a solo track opens without the backdrop");

const folder = boot(playerPage({solo: false}));
assert.equal(folder.document.getElementById("mp-overlay").hidden, false,
             "a folder playlist stays a modal window over the listing");
console.log("ok 2  a folder playlist keeps the backdrop");

/* The router hop away from a solo page: the player rides along as an ordinary
   playlist again, so it minimizes - and a minimized bar still dims nothing. */
const riding = boot(playerPage({solo: true, wide: true}));
riding.location.pathname = "/somewhere/else/";
delete riding.window.MUSIC_NAV;
riding.window.MUSICPOP.onNav();
const ridedPop = riding.document.getElementById("music-pop");
const ridedOverlay = riding.document.getElementById("mp-overlay");
assert.equal(ridedPop.classList.contains("minimized"), true);
assert.equal(ridedOverlay.hidden, true,
             "a riding-along player is minimized: no backdrop");
console.log("ok 3  a solo player that rides along dims nothing");

// restored by hand it is an ordinary playlist once more: the dim comes back
riding.document.getElementById("music-min").dispatchEvent({type: "click"});
assert.equal(ridedPop.classList.contains("minimized"), false);
assert.equal(ridedOverlay.hidden, false);
console.log("ok 4  a restored ride-along player dims again");

console.log("\nclient: music player backdrop - all assertions passed");
