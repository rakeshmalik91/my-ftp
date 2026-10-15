/* Syntax gate for every script in static/, so a broken file never reaches the
   browser, plus a check that each page still finds the markup it rewrites. */
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const STATIC = path.join(__dirname, "..", "..", "static");
const TEMPLATES = path.join(__dirname, "..", "..", "templates");

const scripts = fs.readdirSync(STATIC).filter(name => name.endsWith(".js"));
assert.ok(scripts.length >= 6, "expected the app's scripts in static/");

scripts.forEach(name => {
  const source = fs.readFileSync(path.join(STATIC, name), "utf8");
  // parsing the file as a function body is exactly what --check does
  try {
    new Function(source);
  } catch (error) {
    throw new Error(name + " does not parse: " + error.message);
  }
  assert.ok(!/\uFFFD/.test(source), name + " has replacement characters");
  console.log("ok 1  " + name + " parses");
});

/* the pages the scripts run on must still carry the hooks they look for */
const hooks = {
   "folder.html": ["header-quick", "header-actions", "search-empty"],
   "file.html": ["hamburger", "header-actions"],
  "music.html": ["music-audio", "music-queue", "mp-art", "mp-bigplay",
                 "mp-vis"],
  "image.html": ["img-main", "img-prev", "img-next"],
};
Object.keys(hooks).forEach(name => {
  const html = fs.readFileSync(path.join(TEMPLATES, name), "utf8");
  hooks[name].forEach(hook => {
    assert.ok(html.includes(hook), name + " is missing #" + hook);
  });
  console.log("ok 2  " + name + " keeps its hooks");
});

/* a few control ids are rendered into placeholders by the server (the search
   box, the sort box) rather than living literally in the template, so the
   scripts that drive them can still be sure the server emits them. They are
   rendered by the myftp package that serve.py is a facade over, so both are
   read here. */
const root = path.join(__dirname, "..", "..");
const serverSources = ["serve.py"].concat(
  fs.readdirSync(path.join(root, "scripts", "myftp"))
    .filter(name => name.endsWith(".py")));
const serve = serverSources
  .map(name => fs.readFileSync(
    path.join(root, "scripts", name.endsWith("serve.py") ? "" : "myftp",
              name), "utf8"))
  .join("\n");
["folder-search", "sort-key", "sort-dir"].forEach(id => {
  assert.ok(serve.includes(id),
            "the server no longer renders the #" + id + " control");
  console.log("ok 3  the server still renders #" + id);
});

console.log("\nclient: static scripts and templates - all assertions passed");
