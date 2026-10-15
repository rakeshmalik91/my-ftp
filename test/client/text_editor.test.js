/* Tests for static/text-editor.js: the pane a text file opens in.

   What is checked is what the editor does with what it loads and what its
   buttons and the keyboard do to it: the gutter keeps up with the lines, the
   search walks match to match, the font and wrap buttons bend the textarea,
   and the global Ctrl+F only opens the find box while this view is on screen.
*/
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const dom = require("./dom_stub.js");

const SCRIPT = path.join(__dirname, "..", "..", "static", "text-editor.js");

/* the numbers the test needs back out of the stub's textarea, which has no
   selection of its own: the editor stores what it selected on the node */
const selected = area => area.value.slice(area.selectionStart, area.selectionEnd);

function page(options) {
  options = options || {};
  const document = new dom.Document();
  [["editor", "div"], ["ed-text", "textarea"], ["ed-gutter", "div"],
   ["ed-info", "div"], ["ed-status", "div"], ["editor-search", "div"],
   ["ed-find", "input"], ["ed-count", "div"], ["ed-wrap", "button"],
   ["ed-fontplus", "button"], ["ed-fontminus", "button"],
   ["ed-copy", "button"], ["ed-download", "button"], ["ed-findclose", "button"],
   ["ed-next", "button"], ["ed-prev", "button"]].forEach(([id, tag]) => {
    const node = document.createElement(tag);
    node.id = id;
    document.body.appendChild(node);
  });
  return document;
}

/* a fetch that answers with the file's own bytes, as ?raw=1 does */
function fetchOf(text, header) {
  return () => Promise.resolve({
    ok: true,
    headers: {get: name => name === "content-length"
                          ? (header || String(text.length)) : null},
    text: () => Promise.resolve(text),
  });
}

/* the router boots the shell and hands out MYFTP; the view registration is
   what a test then mounts and unmounts through, the way the router's own
   setView() does */
function load(env) {
  new Function(fs.readFileSync(
      path.join(__dirname, "..", "..", "static", "spa.js"), "utf8")).call(
          env.window);
  const registered = {};
  env.window.MYFTP.registerView = (name, def) => {
    registered[name] = def;
  };
  new Function(fs.readFileSync(SCRIPT, "utf8")).call(env.window);
  return registered;
}

const keyDown = (document, extra) =>
    document.dispatchEvent(Object.assign({type: "keydown",
                                         preventDefault() {}}, extra));

const tick = () => new Promise(resolve => setTimeout(resolve, 5));
const find = (document, id) => document.getElementById(id);
const click = (document, id) => find(document, id).click();
const fire = (node, type, extra) => {
  const event = Object.assign({type, target: node, button: 0,
                               preventDefault() {}}, extra || {});
  node.dispatchEvent(event);
  return event;
};

async function openText(text, options) {
  options = options || {};
  const document = page();
  const env = dom.install({
    document,
    location: {pathname: "/Downloads/note.txt", search: "",
               href: "http://127.0.0.1:8999/Downloads/note.txt"},
    fetch: options.fetch || fetchOf(text),
    navigator: options.navigator || {userAgent: "node", platform: "linux",
                                     maxTouchPoints: 0},
  });
  env.window.ED_SRC = "/Downloads/note.txt?raw=1";
  env.window.ED_NAME = "Downloads/note.txt";
  find(document, "editor-search").hidden = true;
  const views = load(env);
  views.text.mount();
  await tick();
  return {document, env, views};
}

async function testGutterCountsLines() {
  const {document} = await openText("one\ntwo\nthree\n");
  assert.equal(find(document, "ed-text").value, "one\ntwo\nthree\n");
  /* a file ending in a newline has an empty last line, exactly as a real
     editor's line counter reads it */
  assert.equal(find(document, "ed-gutter").textContent, "1\n2\n3\n4");
  assert.equal(find(document, "ed-status").textContent, "4 lines  |  14 chars");
  assert.equal(find(document, "ed-info").textContent, "Downloads/note.txt");
  console.log("ok 1  the gutter counts the lines of what it loads");
}

async function testLargeFileRefused() {
  const big = "x".repeat(6 * 1024 * 1024);
  const {document} = await openText(big, {
    fetch: () => Promise.resolve({
      ok: true,
      headers: {get: () => String(big.length)},
      text: () => Promise.resolve(big),
    }),
  });
  assert.equal(find(document, "ed-text").value, "",
               "the textarea is left empty");
  assert.match(find(document, "ed-status").textContent,
               /too large for the editor \(6 MB\)/);
  console.log("ok 2  a file over the size cap is refused, and says why");
}

async function testLoadFailure() {
  const {document} = await openText("", {
    fetch: () => Promise.reject(new Error("no route")),
  });
  assert.match(find(document, "ed-status").textContent, /Could not load/);
  console.log("ok 3  a file that cannot be reached says so");
}

async function testEditsKeepStatusLine() {
  const {document} = await openText("one\n");
  const area = find(document, "ed-text");
  area.value = "one\ntwo\n";
  fire(area, "input");
  assert.equal(find(document, "ed-gutter").textContent, "1\n2\n3");
  assert.equal(find(document, "ed-status").textContent, "3 lines  |  8 chars");
  console.log("ok 4  edits keep the gutter and the status line up to date");
}

async function testScrollCarriesTheGutter() {
  const {document} = await openText("a\nb\n");
  const area = find(document, "ed-text");
  area.scrollTop = 840;
  fire(area, "scroll");
  assert.equal(find(document, "ed-gutter").scrollTop, 840);
  console.log("ok 5  the scroll of the textarea carries the gutter with it");
}

async function testFindNamesEveryMatch() {
  const {document} = await openText("a bat\nanother BAT\na third bat\n");
  const box = find(document, "ed-find");
  box.value = "bat";
  fire(box, "input");
  assert.equal(find(document, "ed-count").textContent, "1 / 3",
               "every match, in order");
  assert.equal(selected(find(document, "ed-text")), "bat",
               "the first match is selected");
  console.log("ok 6  the find box names every match and lands on the first");
}

async function testArrowsRoundTheEnds() {
  const {document} = await openText("bat one\nbat two\n");
  const box = find(document, "ed-find");
  box.value = "bat";
  fire(box, "input");

  click(document, "ed-next");
  assert.equal(find(document, "ed-count").textContent, "2 / 2");
  click(document, "ed-next");
  assert.equal(find(document, "ed-count").textContent, "1 / 2",
               "the last steps back to the first");

  click(document, "ed-prev");
  assert.equal(find(document, "ed-count").textContent, "2 / 2",
               "the first steps back to the last");
  console.log("ok 7  the arrows walk the matches and round the ends");
}

async function testKeysInFindBox() {
  const {document} = await openText("bat one\nbat two\nbat three\n");
  const box = find(document, "ed-find");
  box.value = "bat";
  fire(box, "input");
  assert.equal(find(document, "ed-count").textContent, "1 / 3");

  fire(box, "keydown", {key: "Enter"});
  assert.equal(find(document, "ed-count").textContent, "2 / 3",
               "Enter is the next match");
  fire(box, "keydown", {key: "Enter", shiftKey: true});
  assert.equal(find(document, "ed-count").textContent, "1 / 3",
               "Shift+Enter is the previous match");
  fire(box, "keydown", {key: "Enter", shiftKey: true});
  assert.equal(find(document, "ed-count").textContent, "3 / 3");
  console.log("ok 8  Enter and Shift+Enter step through the matches");
}

async function testEscapeClosesFindBox() {
  const {document} = await openText("bat one\n");
  const box = find(document, "ed-find");
  box.value = "bat";
  fire(box, "input");
  assert.equal(find(document, "ed-count").textContent, "1 / 1");

  fire(box, "keydown", {key: "Escape"});
  assert.equal(find(document, "editor-search").hidden, true);
  assert.equal(box.value, "", "the term goes with it");
  assert.equal(find(document, "ed-count").textContent, "0 / 0");

  // and closing it by hand resets it the same way
  box.value = "bat";
  fire(box, "input");
  assert.equal(find(document, "ed-count").textContent, "1 / 1");
  click(document, "ed-findclose");
  assert.equal(find(document, "editor-search").hidden, true);
  assert.equal(box.value, "");
  assert.equal(find(document, "ed-count").textContent, "0 / 0");
  console.log("ok 9  closing the find box resets it, button or Escape");
}

async function testNoMatchAndEmptyTerm() {
  const {document} = await openText("nothing here\n");
  const box = find(document, "ed-find");
  box.value = "elephant";
  fire(box, "input");
  assert.equal(find(document, "ed-count").textContent, "0 / 0");
  click(document, "ed-next");
  assert.equal(find(document, "ed-count").textContent, "0 / 0",
               "there is nothing to step to");

  box.value = "nothing";
  fire(box, "input");
  assert.equal(find(document, "ed-count").textContent, "1 / 1");
  box.value = "";
  fire(box, "input");
  assert.equal(find(document, "ed-count").textContent, "0 / 0");
  console.log("ok 10  a term with no match says so, an empty one resets");
}

async function testMatchIsCaseInsensitive() {
  const {document} = await openText("A BaT\n");
  const box = find(document, "ed-find");
  box.value = "bat";
  fire(box, "input");
  assert.equal(selected(find(document, "ed-text")), "BaT",
               "the word as written is selected, not as it was typed");
  console.log("ok 11  a term matches any case and keeps what it selected");
}

async function testFontButtons() {
  const {document} = await openText("a\n");
  const area = find(document, "ed-text");
  const gutter = find(document, "ed-gutter");

  assert.equal(area.style.fontSize, "14px");
  assert.equal(gutter.style.fontSize, "14px");
  click(document, "ed-fontplus");
  assert.equal(area.style.fontSize, "15px");
  assert.equal(gutter.style.fontSize, "15px",
               "the gutter keeps the same size");

  for (let i = 0; i < 20; i++) click(document, "ed-fontplus");
  assert.equal(area.style.fontSize, "24px", "it stops growing");

  click(document, "ed-fontminus");
  assert.equal(area.style.fontSize, "23px");
  for (let i = 0; i < 20; i++) click(document, "ed-fontminus");
  assert.equal(area.style.fontSize, "10px", "it stops shrinking");
  console.log("ok 12  the font buttons bend the textarea and the gutter");
}

async function testWrapButton() {
  const {document} = await openText("a\n");
  const area = find(document, "ed-text");
  assert.equal(area.style.whiteSpace, "pre-wrap");
  assert.equal(area.style.overflowX, "hidden");

  click(document, "ed-wrap");
  assert.equal(area.style.whiteSpace, "pre");
  assert.equal(area.style.overflowX, "auto");

  click(document, "ed-wrap");
  assert.equal(area.style.whiteSpace, "pre-wrap");

  // either way the gutter is redrawn for the new size
  area.value = "a\nb\nc\nd\n";
  click(document, "ed-wrap");
  assert.equal(find(document, "ed-gutter").textContent, "1\n2\n3\n4\n5");
  console.log("ok 13  the wrap button folds and unfolds the text");
}

async function testCopyAndDownloadButtons() {
  const copied = [];
  const {document, env} = await openText("some text\n", {
    navigator: {userAgent: "node", platform: "linux", maxTouchPoints: 0,
                clipboard: {writeText: text => {
                  copied.push(text);
                  return Promise.resolve();
                }}},
  });
  click(document, "ed-copy");
  assert.deepEqual(copied, ["some text\n"],
                   "the clipboard gets what is loaded");
  await tick();
  assert.equal(find(document, "ed-copy").textContent, "Copied");

  let asked = null;
  env.window.MYFTP.download = (href, opts) => {
    asked = {href, name: opts.name};
  };
  click(document, "ed-download");
  assert.equal(asked.href, "/Downloads/note.txt?raw=1",
               "the download goes through the download popup");
  assert.equal(asked.name, "Downloads/note.txt");
  console.log("ok 14  the copy and download buttons act on the open file");
}

async function testCtrlFOnlyWhileMounted() {
  const {document, views} = await openText("a\n");
  keyDown(document, {key: "f", ctrlKey: true});
  assert.equal(find(document, "editor-search").hidden, false,
               "Ctrl+F opens the find box");
  assert.ok(!find(document, "ed-find").value, "with nothing typed into it yet");

  views.text.unmount();
  find(document, "editor-search").hidden = true;
  keyDown(document, {key: "f", ctrlKey: true});
  assert.equal(find(document, "editor-search").hidden, true,
               "and nothing is opened once the view is gone");
  console.log("ok 15  Ctrl+F opens the find box only while this view is up");
}

async function testAPageWithNoEditor() {
  const document = page();
  document.getElementById("editor").remove();
  const env = dom.install({document});
  const views = load(env);
  find(document, "editor-search").hidden = true;
  views.text.mount();
  keyDown(document, {key: "f", ctrlKey: true});
  assert.equal(find(document, "editor-search").hidden, true,
               "there is no editor, so the find box is never opened");
  console.log("ok 16  a page with no editor is not mounted");
}

async function testAMountAgainStartsFresh() {
  const {document, views} = await openText("a\n");
  click(document, "ed-fontplus");
  assert.equal(find(document, "ed-text").style.fontSize, "15px");

  views.text.unmount();
  views.text.mount();
  await tick();

  assert.equal(find(document, "ed-text").style.fontSize, "14px",
               "a second visit starts the pane over");
  assert.equal(find(document, "ed-gutter").textContent, "1\n2",
               "and redraws what the new file needs");
  console.log("ok 17  a second visit starts the pane over");
}

(async () => {
  await testGutterCountsLines();
  await testLargeFileRefused();
  await testLoadFailure();
  await testEditsKeepStatusLine();
  await testScrollCarriesTheGutter();
  await testFindNamesEveryMatch();
  await testArrowsRoundTheEnds();
  await testKeysInFindBox();
  await testEscapeClosesFindBox();
  await testNoMatchAndEmptyTerm();
  await testMatchIsCaseInsensitive();
  await testFontButtons();
  await testWrapButton();
  await testCopyAndDownloadButtons();
  await testCtrlFOnlyWhileMounted();
  await testAPageWithNoEditor();
  await testAMountAgainStartsFresh();
})().catch(error => {
  console.error(error);
  process.exit(1);
});
