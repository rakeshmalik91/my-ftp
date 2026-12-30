/* Tests for static/folder-inference.js: the cached verdict path, the fetch
   path, the music grouping, the image thumbnails and the version guard. */
"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const dom = require("./dom_stub.js");

const SCRIPT = path.join(__dirname, "..", "..", "static", "folder-inference.js");
const SCRIPT_URL = "../../static/folder-inference.js";

function setup(options) {
  options = options || {};
  const page = dom.folderPage({tiles: options.tiles});
  const env = dom.install({
    document: page.document,
    location: {pathname: "/Music/Hindi/", search: options.search || "",
               href: "/Music/Hindi/"},
    fetch: options.fetch,
    localStorage: options.localStorage,
  });
  page.document.body.setAttribute(
    "data-infer-version", String(options.version || 2));
  return {page, env};
}

function load() {
  delete require.cache[require.resolve(SCRIPT_URL)];
  require(SCRIPT_URL);
}

const tick = () => new Promise(resolve => setTimeout(resolve, 5));

async function testFetchAppliesMusicGrouping() {
  const tiles = [
    dom.tile("01 one.mp3", {kind: "audio"}),
    dom.tile("02 two.mp3", {kind: "audio"}),
    dom.tile("cover.jpg", {kind: "image"}),
    dom.tile("docs", {dir: true}),
  ];
  let asked = null;
  const {page} = setup({
    tiles,
    fetch: url => {
      asked = url;
      return Promise.resolve({ok: true, json: () => Promise.resolve({
        v: 2, music: true, image: false, art: "/cover.jpg"})});
    },
  });
  load();
  await tick();

  assert.ok(asked.endsWith("?infer=1") || asked.includes("&infer=1"),
            "the verdict is fetched from ?infer=1, asked " + asked);
  const labels = page.document.querySelectorAll(".group .gname")
    .map(node => node.textContent);
  assert.deepEqual(labels, ["Folders", "Music", "Other Files"]);
  // every tile is still present exactly once, inside its group
  assert.equal(page.document.querySelectorAll(".tile").length, 4);
  assert.equal(page.document.querySelectorAll(".tile.thumb").length, 0);
  // the play buttons went into the header, left of the search box
  const quick = page.document.getElementById("header-quick");
  const ids = quick.childNodes.map(node => node.getAttribute("id"));
  assert.deepEqual(ids, ["play-all-btn", "play-shuffle-btn",
                         "folder-search"]);
  assert.equal(page.document.body.getAttribute("data-music"), "1");
  console.log("ok 1  fetch applies music grouping and header buttons");
}

async function testCachedVerdictIsUsed() {
  const tiles = [dom.tile("a.mp3", {kind: "audio"})];
  const storage = new dom.Storage();
  storage.setItem("myftp.infer.Music/Hindi",
                  JSON.stringify({v: 2, music: true, image: false,
                                  t: Date.now()}));
  let fetched = false;
  const {page} = setup({
    tiles,
    localStorage: storage,
    fetch: () => { fetched = true; return Promise.resolve({ok: false}); },
  });
  load();
  await tick();
  assert.equal(fetched, false, "a fresh cached verdict is not re-fetched");
  const labels = page.document.querySelectorAll(".group .gname")
    .map(node => node.textContent);
  assert.deepEqual(labels, ["Music"]);
  console.log("ok 2  cached verdict is used without a request");
}

async function testStaleRulesAreRefetched() {
  const tiles = [dom.tile("a.mp3", {kind: "audio"})];
  const storage = new dom.Storage();
  storage.setItem("myftp.infer.Music/Hindi",
                  JSON.stringify({v: 1, music: false, image: false,
                                  t: Date.now()}));
  let asked = null;
  const {page} = setup({
    tiles,
    localStorage: storage,
    fetch: url => {
      asked = url;
      return Promise.resolve({ok: true, json: () => Promise.resolve({
        v: 2, music: true, image: true, art: null})});
    },
  });
  load();
  await tick();
  assert.ok(asked, "an entry left by other rules is refetched");
  const stored = JSON.parse(
    storage.getItem("myftp.infer.Music/Hindi"));
  assert.equal(stored.v, 2);
  assert.equal(stored.music, true);
  assert.ok(page.document.getElementById("play-all-btn"));
  console.log("ok 3  a verdict from older rules is refetched");
}

async function testExpiredVerdictIsRefetched() {
  const tiles = [dom.tile("a.mp3", {kind: "audio"})];
  const storage = new dom.Storage();
  storage.setItem("myftp.infer.Music/Hindi",
                  JSON.stringify({v: 2, music: false, image: false,
                                  t: Date.now() - 2 * 3600 * 1000}));
  let asked = false;
  const {page} = setup({
    tiles,
    localStorage: storage,
    fetch: () => { asked = true; return Promise.resolve({ok: false}); },
  });
  load();
  await tick();
  assert.equal(asked, true, "an hour-old verdict is asked again");
  console.log("ok 4  an expired verdict is refetched");
}

async function testImageFolderBecomesThumbnails() {
  const tiles = [
    dom.tile("IMG_0001.ARW", {kind: "image"}),
    dom.tile("IMG_0002.JPG", {kind: "image"}),
    dom.tile("trip", {dir: true}),
  ];
  const {page} = setup({
    tiles,
    fetch: () => Promise.resolve({ok: true, json: () => Promise.resolve({
      v: 2, music: false, image: true, art: null})}),
  });
  load();
  await tick();
  assert.equal(page.document.body.getAttribute("data-image"), "1");
  const grids = page.document.querySelectorAll(".grid");
  grids.forEach(grid => assert.ok(grid.classList.contains("thumbgrid")));
  const files = tiles.filter(node => node.getAttribute("data-dir") !== "1");
  const folders = tiles.filter(node => node.getAttribute("data-dir") === "1");
  assert.equal(files.length, 2);
  files.forEach(node => {
    assert.ok(node.classList.contains("thumb"), "file tiles are thumbnails");
    const img = node.querySelector("img.thumb");
    assert.ok(img, "each file tile carries an image");
    // thumbnails load a few at a time (so navigation keeps connections free),
    // so each tile starts "pending" with its image hidden until pixels arrive
    assert.ok(node.classList.contains("pending"), "a tile waits for its thumb");
    assert.match(img.getAttribute("src"), /raw=1&thumb=1/);
  });
  // folders keep their icon, in the same square - no image is fetched
  folders.forEach(node => {
    assert.ok(node.classList.contains("thumb"));
    assert.ok(node.classList.contains("folder"));
    assert.equal(node.querySelectorAll("img").length, 0);
  });
  console.log("ok 5  image folders show thumbnails, folders stay icon tiles");
}

async function testVideoTilesCarryAFrameAndBadge() {
  const tiles = [
    dom.tile("IMG_0001.JPG", {kind: "image"}),
    dom.tile("clip.mp4", {kind: "video"}),
    dom.tile("sub", {dir: true}),
  ];
  const {page} = setup({
    tiles,
    fetch: () => Promise.resolve({ok: true, json: () => Promise.resolve({
      v: 2, music: false, image: true, art: null})}),
  });
  load();
  await tick();
  assert.equal(page.document.body.getAttribute("data-image"), "1");
  // a video square is a single frame the server grabs, unlike a picture's
  // downscaled image
  const video = tiles[1];
  const frame = video.querySelector("img.thumb");
  assert.ok(frame, "the video tile carries a thumbnail");
  assert.match(frame.getAttribute("src"), /raw=1&frame=1/);
  assert.ok(video.querySelector(".vbadge"),
            "a video thumbnail wears a distinguishing play badge");
  // a picture keeps its fitted thumbnail and gets no video badge
  assert.match(tiles[0].querySelector("img.thumb").getAttribute("src"),
               /raw=1&thumb=1/);
  assert.equal(tiles[0].querySelector(".vbadge"), null);
  // a folder stays an icon tile with neither image nor badge
  assert.equal(tiles[2].querySelectorAll("img").length, 0);
  assert.equal(tiles[2].querySelector(".vbadge"), null);
  console.log("ok 6b  video tiles fetch a frame and wear a play badge");
}

async function testNeitherKeepsTheListing() {
  const tiles = [dom.tile("notes.txt")];
  const {page} = setup({
    tiles,
    fetch: () => Promise.resolve({ok: true, json: () => Promise.resolve({
      v: 2, music: false, image: false, art: null})}),
  });
  load();
  await tick();
  assert.equal(page.document.body.getAttribute("data-music"), "0");
  assert.equal(page.document.body.getAttribute("data-image"), "0");
  assert.equal(page.document.querySelectorAll(".tile.thumb").length, 0);
  assert.equal(page.document.getElementById("play-all-btn"), null);
  assert.equal(page.document.querySelectorAll(".group").length, 0);
  console.log("ok 7  an ordinary folder keeps its rows");
}

async function testGroupingSurvivesASecondRegroup() {
  const tiles = [
    dom.tile("a.mp3", {kind: "audio"}),
    dom.tile("b.jpg", {kind: "image"}),
  ];
  const {page} = setup({
    tiles,
    fetch: () => Promise.resolve({ok: true, json: () => Promise.resolve({
      v: 2, music: true, image: false, art: null})}),
  });
  load();
  await tick();
  const first = page.document.querySelectorAll(".tile").length;
  await tick();                       // the script may re-group on an event
  assert.equal(page.document.querySelectorAll(".tile").length, first);
  console.log("ok 8  grouping keeps every tile exactly once");
}

async function testNavigationKillsPendingThumbnails() {
  const tiles = [];
  for (let i = 1; i <= 12; i++) {
    tiles.push(dom.tile(`IMG_000${i}.ARW`, {kind: "image"}));
  }
  const signals = [];
  const {page, env} = setup({
    tiles,
    fetch: (url, opts) => {
      if (opts && opts.signal) signals.push(opts.signal);
      return Promise.resolve({ok: true, json: () => Promise.resolve({
        v: 2, music: false, image: true, art: null})});
    },
  });
  // the router's hook the module registers with
  const hops = [];
  env.window.MYFTP = {onHopStart: fn => hops.push(fn)};
  load();
  await tick();

  const imgs = page.document.querySelectorAll("img.thumb");
  const loading = () => imgs.filter(img => img.getAttribute("src"));
  assert.ok(loading().length > 0, "a batch of thumbnails is in flight");
  assert.ok(loading().length <= 4,
            "only a handful run at once, so connections stay free: "
            + loading().length);

  // the router runs the hooks before its own fetch, which is what used to
  // queue behind these very requests
  assert.equal(hops.length, 1, "the module registered one hop hook");
  hops[0]();
  assert.equal(loading().length, 0,
               "every in-flight thumbnail request was dropped");
  assert.equal(signals[0].aborted, true, "the folder walk was aborted");

  // the next page starts its own background work again
  window.FolderInference.run();
  await tick();
  const fresh = page.document.querySelectorAll("img.thumb")
    .filter(img => img.getAttribute("src"));
  assert.ok(fresh.length > 0, "a new page loads its thumbnails anew");
  console.log("ok 9  a navigation kills the pending thumbnails and walk");
}

async function testThumbnailModeForcesThumbnailsEverywhere() {
  const tiles = [
    dom.tile("notes.txt", {kind: "text"}),
    dom.tile("archive.zip", {kind: "download"}),
    dom.tile("photo.jpg", {kind: "image"}),
    dom.tile("docs", {dir: true}),
  ];
  const storage = new dom.Storage();
  storage.setItem("myftp.tiles", "thumbnail");
  const {page} = setup({
    tiles,
    localStorage: storage,
    fetch: () => Promise.resolve({ok: true, json: () => Promise.resolve({
      v: 2, music: false, image: false, art: null})}),
  });
  load();
  await tick();
  assert.equal(page.document.body.getAttribute("data-image"), "0");
  tiles.filter(node => node.getAttribute("data-dir") !== "1").forEach(node => {
    assert.ok(node.classList.contains("thumb"),
              "every file tile is a square card in thumbnail mode");
    const img = node.querySelector("img.thumb");
    if (node.getAttribute("data-kind") === "image") {
      assert.ok(img, "media tiles carry a thumbnail image");
      assert.match(img.getAttribute("src"), /raw=1&thumb=1/);
    } else {
      assert.equal(img, null, "non-media tiles keep their icon");
    }
  });
  page.document.querySelectorAll(".grid").forEach(grid => {
    assert.ok(grid.classList.contains("thumbgrid"),
              "the grid wears the thumbnail layout");
  });
  console.log("ok 10  thumbnail mode puts thumbnails on an ordinary folder");
}

async function testSmallModeStripsThumbnailsFromAnImageFolder() {
  const tiles = [
    dom.tile("IMG_0001.ARW", {kind: "image"}),
    dom.tile("IMG_0002.JPG", {kind: "image"}),
  ];
  const storage = new dom.Storage();
  storage.setItem("myftp.tiles", "small");
  const {page} = setup({
    tiles,
    localStorage: storage,
    fetch: () => Promise.resolve({ok: true, json: () => Promise.resolve({
      v: 2, music: false, image: true, art: null})}),
  });
  load();
  await tick();
  assert.equal(page.document.body.getAttribute("data-image"), "1",
               "the folder is still an image folder");
  assert.equal(page.document.querySelectorAll(".tile.thumb").length, 0,
               "but no tile became a thumbnail");
  assert.equal(page.document.querySelectorAll("img.thumb").length, 0);
  assert.equal(page.document.querySelectorAll(".grid.thumbgrid").length, 0);
  console.log("ok 11  small mode keeps icon tiles even in an image folder");
}

async function testReapplySwitchesModesWithoutAReload() {
  const tiles = [dom.tile("IMG_0001.ARW", {kind: "image"})];
  const storage = new dom.Storage();
  const {page} = setup({
    tiles,
    localStorage: storage,
    fetch: () => Promise.resolve({ok: true, json: () => Promise.resolve({
      v: 2, music: false, image: true, art: null})}),
  });
  load();
  await tick();
  assert.ok(tiles[0].classList.contains("thumb"),
            "auto on an image folder shows a thumbnail");

  storage.setItem("myftp.tiles", "small");
  window.FolderInference.reapply();
  assert.equal(page.document.querySelectorAll(".tile.thumb").length, 0,
               "small mode strips the thumbnail");
  assert.equal(tiles[0].querySelector("img.thumb"), null);

  storage.setItem("myftp.tiles", "thumbnail");
  window.FolderInference.reapply();
  assert.ok(tiles[0].classList.contains("thumb"),
            "thumbnail mode brings the thumbnail back");
  const img = tiles[0].querySelector("img.thumb");
  assert.ok(img && img.getAttribute("src"),
            "the thumbnail image is fetched again");
  console.log("ok 12  reapply switches modes without reloading the folder");
}

(async () => {
  await testFetchAppliesMusicGrouping();
  await testCachedVerdictIsUsed();
  await testStaleRulesAreRefetched();
  await testExpiredVerdictIsRefetched();
  await testImageFolderBecomesThumbnails();
  await testVideoTilesCarryAFrameAndBadge();
  await testNeitherKeepsTheListing();
  await testGroupingSurvivesASecondRegroup();
  await testNavigationKillsPendingThumbnails();
  await testThumbnailModeForcesThumbnailsEverywhere();
  await testSmallModeStripsThumbnailsFromAnImageFolder();
  await testReapplySwitchesModesWithoutAReload();
  console.log("\nclient: folder-inference.js - all assertions passed");
})().catch(error => {
  console.error(error);
  process.exit(1);
});
