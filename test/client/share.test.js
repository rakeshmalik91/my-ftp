/* The share dialog: it follows the folder being viewed, and it never offers an
   upload when the folder has nowhere to put one. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("path");

const dom = require("./dom_stub.js");

const SOURCE = fs.readFileSync(
    path.join(__dirname, "..", "..", "static", "share.js"), "utf8");

/* the dialog markup, as folder.html renders it */
function sharePage() {
  const doc = new dom.Document();
  const modal = doc.createElement("div");
  modal.id = "share-modal";
  modal.setAttribute("data-base", "");
  ["share-close", "share-files", "share-dir", "share-queue",
   "share-progress", "share-status", "share-open", "share-target",
   "share-start"].forEach(function (id) {
    const node = doc.createElement(id === "share-start" ? "button" : "div");
    node.id = id;
    modal.appendChild(node);
  });
  doc.appendChild(modal);
  // the header button that opens it, in the (swappable) header
  const open = doc.createElement("button");
  open.id = "upload-btn";
  open.hidden = true;
  doc.appendChild(open);
  return doc;
}

/* an XMLHttpRequest that answers at once, recording what was sent */
function makeXhr(log) {
  return function () {
    const xhr = {
      upload: {},
      open: function (method, url) { log.push({method: method, url: url}); },
      send: function (body) {
        log[log.length - 1].body = body && body.rel;
        xhr.status = 200;
        xhr.responseText = '{"ok": true}';
        if (xhr.onload) xhr.onload();
      }
    };
    return xhr;
  };
}

function boot(base) {
  const doc = sharePage();
  const sent = [];
  const env = dom.install({
    document: doc,
    XMLHttpRequest: makeXhr(sent),
    setTimeout: (fn, ms) => setTimeout(fn, ms),
  });
  Object.defineProperty(globalThis, "document",
                        {value: doc, configurable: true});
  new Function(SOURCE)();
  if (base !== undefined) env.window.SHARE.setBase(base);
  return {doc: doc, sent: sent, share: env.window.SHARE};
}

const el = (doc, id) => doc.getElementById(id);

(async () => {
  /* a folder with no upload target: no button, and an empty target line */
  {
    const {doc} = boot("");
    assert.equal(el(doc, "upload-btn").hidden, true,
                 "a folder with no uploads folder shows no button");
    assert.equal(el(doc, "share-target").textContent, "");
    assert.equal(el(doc, "share-open").getAttribute("href"), "#");
    console.log("ok 1  no uploads folder: no button and nothing to open");
  }

  /* a normal folder: the button appears and the open link points at it */
  {
    const {doc} = boot("/Photos/");
    assert.equal(el(doc, "upload-btn").hidden, false,
                 "a folder with an uploads folder offers the button");
    assert.equal(el(doc, "share-target").textContent, "/Photos/");
    assert.equal(el(doc, "share-open").getAttribute("href"), "/Photos/")
    console.log("ok 2  a shared folder shows the button and its link");
  }

  /* the hidden uploads route reads the way it does everywhere else */
  {
    const {doc} = boot("/__uploads__/");
    assert.equal(el(doc, "share-target").textContent, "\u{1F4E4} Uploads",
                 "the uploads route is shown as it reads, not as its route");
    assert.equal(el(doc, "upload-btn").hidden, false);
    console.log("ok 3  the uploads route wears the name it shows everywhere");
  }

  /* a trailing slash must not become a double slash in the link */
  {
    const {doc} = boot("/Photos///");
    assert.equal(el(doc, "share-open").getAttribute("href"), "/Photos/")
    console.log("ok 4  a trailing-slash base becomes a single clean link");
  }

  /* picking files fills the queue and the summary, and enables the button */
  {
    const {doc} = boot("/Photos/");
    const input = el(doc, "share-files");
    input.files = [{name: "a b.png", size: 2048},
                   {name: "album/c d.mp3", webkitRelativePath:
                    "album/c d.mp3", size: 1024 * 1024}];
    input.dispatchEvent({type: "change"});
    const queue = el(doc, "share-queue");
    assert.equal(queue.children.length, 2, "both files are listed");
    assert.equal(queue.children[0].textContent, "a b.png");
    assert.equal(queue.children[1].textContent, "album/c d.mp3",
                 "a folder pick keeps its relative path");
    assert.equal(el(doc, "share-status").textContent,
                 "2 file(s) selected (1.0 MB)", "the total is shown");
    assert.equal(el(doc, "share-start").disabled, false,
                "the start button is live once something is picked");
    assert.equal(el(doc, "share-progress").style.width, "0%");
    console.log("ok 5  picking files lists them and sizes them");
  }

  /* picking a folder clears the file pick, and the other way round */
  /* picking a folder clears the file pick, and picking a file clears the
     folder pick: the two take turns, never both */
  {
    const {doc} = boot("/Photos/");
    const files = el(doc, "share-files");
    const dir = el(doc, "share-dir");
    files.files = [{name: "one.png", size: 1}];
    dir.files = [{name: "two", webkitRelativePath: "demo/two.png", size: 2}];
    dir.dispatchEvent({type: "change"});
    assert.equal(files.value, "", "picking a folder clears the file pick");
    assert.equal(el(doc, "share-queue").children.length, 1,
                 "only the folder's pick is listed");
    assert.equal(el(doc, "share-queue").children[0].textContent,
                 "demo/two.png");
    files.files = [{name: "one.png", size: 1}];
    files.dispatchEvent({type: "change"});
    assert.equal(dir.value, "", "picking a file clears the folder pick");
    assert.equal(el(doc, "share-queue").children.length, 1);
    assert.equal(el(doc, "share-queue").children[0].textContent, "one.png");
    console.log("ok 6  the two pickers take turns, never both");
  }

  /* nothing picked: the queue says so and the button stays dead */
  {
    const {doc} = boot("/Photos/");
    const input = el(doc, "share-files");
    input.files = [];
    input.dispatchEvent({type: "change"});
    assert.equal(el(doc, "share-status").textContent, "Nothing selected.");
    assert.equal(el(doc, "share-start").disabled, true);
    console.log("ok 7  nothing picked: the button stays dead");
  }

  /* the upload posts to the folder that is open right now */
  {
    const {doc, sent} = boot("/Photos/");
    const modal = el(doc, "share-modal");
    const input = el(doc, "share-files");
    input.files = [{name: "one.png", webkitRelativePath: "one.png",
                    size: 3}];
    input.dispatchEvent({type: "change"});
    el(doc, "share-start").dispatchEvent({type: "click"});
    await new Promise(function (resolve) { setImmediate(resolve); });
    assert.equal(sent.length, 1, "one request per run");
    assert.equal(sent[0].method, "POST");
    assert.equal(sent[0].url, "/Photos/?share=one.png");
    // the router retargets the dialog while the route is on screen
    modal.setAttribute("data-base", "/Other/");
    el(doc, "share-start").dispatchEvent({type: "click"});
    await new Promise(function (resolve) { setImmediate(resolve); });
    assert.equal(sent[1].url, "/Other/?share=one.png",
                 "the base is read when the upload runs, not when it is picked");
    console.log("ok 8  an upload posts to the folder being viewed right now");
  }

  /* a finished run reports what it did and opens the shared folder */
  {
    const {doc} = boot("/Photos/");
    const input = el(doc, "share-files");
    input.files = [{name: "album/song.flac",
                    webkitRelativePath: "album/song.flac", size: 4}];
    input.dispatchEvent({type: "change"});
    el(doc, "share-start").dispatchEvent({type: "click"});
    await new Promise(function (resolve) { setImmediate(resolve); });
    assert.equal(el(doc, "share-status").textContent,
                 "Done: 1 uploaded (last: song.flac).",
                 "the run says what it did");
    assert.equal(el(doc, "share-progress").style.width, "100%",
                 "the bar reaches the end");
    assert.equal(
        el(doc, "share-open").classList.contains("hidden"), false,
        "a successful upload opens the shared folder");
    assert.equal(
        el(doc, "share-queue").children[0].classList.contains("ok"), true,
        "the row is marked done");
    console.log("ok 9  a finished run reports and marks its row");
  }

  /* a refused upload is counted, not thrown, and the shared folder stays hid */
  {
    const doc = sharePage();
    const env = dom.install({
      document: doc,
      XMLHttpRequest: function () {
        return {
          upload: {},
          open: function () {},
          send: function () {
            const xhr = this;
            xhr.status = 500;
            xhr.responseText = "no space left";
            if (xhr.onload) xhr.onload();
          }
        };
      },
    });
    Object.defineProperty(globalThis, "document",
                          {value: doc, configurable: true});
    new Function(SOURCE)();
    env.window.SHARE.setBase("/Photos/");
    el(doc, "share-files").files = [{name: "one.png", size: 1}];
    el(doc, "share-files").dispatchEvent({type: "change"});
    el(doc, "share-start").dispatchEvent({type: "click"});
    await new Promise(function (resolve) { setImmediate(resolve); });
    assert.equal(el(doc, "share-status").textContent,
                 "Done: 0 uploaded, 1 failed.",
                 "a failure is counted, not thrown");
    assert.equal(
        el(doc, "share-open").classList.contains("hidden"), true,
        "nothing to open when nothing uploaded");
    assert.equal(
        el(doc, "share-queue").children[0].classList.contains("fail"), true,
        "the row is marked failed");
    assert.equal(el(doc, "share-queue").children[0].title,
                 "Error: no space left");
    assert.equal(el(doc, "share-start").disabled, false,
                 "the button comes back so the run can be retried");
    console.log("ok 10  a refused upload is counted and the run retries");
  }

  /* opening and closing, by button, by backdrop and by Escape */
  {
    const {doc} = boot("/Photos/");
    const modal = el(doc, "share-modal");
    const open = () => doc.dispatchEvent(
        {type: "click", target: el(doc, "upload-btn")});
    open();
    assert.equal(modal.hidden, false, "the button opens the dialog");
    assert.equal(modal.classList.contains("open"), true);
    el(doc, "share-close").dispatchEvent({type: "click"});
    assert.equal(modal.hidden, true, "the close button shuts it");
    open();
    modal.dispatchEvent({type: "click", target: modal});
    assert.equal(modal.hidden, true, "a click on the backdrop shuts it");
    open();
    assert.equal(modal.hidden, false, "it opens again");
    doc.dispatchEvent({type: "keydown", key: "Escape"});
    assert.equal(modal.hidden, true, "Escape shuts it");
    doc.dispatchEvent({type: "keydown", key: "Escape"});
    console.log("ok 11  open, close, backdrop and Escape all work");
  }

  /* the router retargeting the dialog keeps everything in step */
  {
    const {doc, share} = boot("/Photos/");
    assert.equal(el(doc, "share-target").textContent, "/Photos/");
    share.setBase("/Music/");
    assert.equal(el(doc, "share-target").textContent, "/Music/");
    assert.equal(el(doc, "share-open").getAttribute("href"), "/Music/")
    assert.equal(el(doc, "upload-btn").hidden, false);
    share.setBase("");
    assert.equal(el(doc, "upload-btn").hidden, true,
                 "leaving for the home page hides the button again");
    console.log("ok 12  the dialog follows every navigation");
  }

  console.log("\nclient: share dialog - all assertions passed");
})().catch(error => {
  console.error(error);
  process.exit(1);
});
