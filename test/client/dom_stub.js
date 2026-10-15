/* A DOM just big enough for the app's own scripts: elements, a few
   selectors, classList, dataset, localStorage, location and fetch. */
"use strict";

/* what a rendered node's offsetParent stands in for: the scripts only ever
   test it against null */
const OFFSET_PARENT = {stub: true};

/* A DOMRect, built the way a browser builds one, so a test reading .right or
   .bottom sees the same numbers a real layout would give. */
function rectOf(left, top, width, height) {
  return {x: left, y: top, left: left, top: top,
          width: width, height: height,
          right: left + width, bottom: top + height};
}

class ClassList {
  constructor(node) { this._node = node; this._set = new Set(); }
  add(...names) { names.forEach(n => this._set.add(n)); this._sync(); }
  remove(...names) { names.forEach(n => this._set.delete(n)); this._sync(); }
  toggle(name, force) {
    const has = force === undefined ? !this._set.has(name) : force;
    if (has) this._set.add(name); else this._set.delete(name);
    this._sync();
    return has;
  }
  contains(name) { return this._set.has(name); }
  _sync() {
    const value = [...this._set].join(" ");
    this._node._className = value;
    this._node.attributes.class = value;
  }
}

class Node {
  constructor(tag) {
    this.tagName = String(tag || "div").toUpperCase();
    this.attributes = {};
    this.dataset = {};
    this.style = {};
    this.childNodes = [];
    this.parentNode = null;
    this.textContent = "";
    this.innerHTML = "";
    this.hidden = false;
    this.classList = new ClassList(this);
    this._listeners = {};
  }
  appendChild(node) { return this.insertBefore(node, null); }
  insertBefore(node, ref) {
    if (node.parentNode) node.parentNode.removeChild(node);
    node.parentNode = this;
    if (ref) {
      const at = this.childNodes.indexOf(ref);
      this.childNodes.splice(at === -1 ? this.childNodes.length : at, 0, node);
    } else {
      this.childNodes.push(node);
    }
    return node;
  }
  removeChild(node) {
    const at = this.childNodes.indexOf(node);
    if (at >= 0) this.childNodes.splice(at, 1);
    node.parentNode = null;
    return node;
  }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  /* as in a real DOM: true when the node is this one or sits below it */
  contains(node) {
    while (node) {
      if (node === this) return true;
      node = node.parentNode;
    }
    return false;
  }
  /* A browser parses markup into nodes, which the stub cannot do; what it can
     do honestly is that setting it to "" empties the node, which is what every
     script that rebuilds a list relies on. The small amount of markup the
     app's own scripts build is parsed too - see parseMarkup - so a card built
     from a string answers querySelector, classList and textContent the way a
     real one does. */
  get innerHTML() { return this._html || ""; }
  set innerHTML(markup) {
    this._html = String(markup == null ? "" : markup);
    this.childNodes.splice(0, this.childNodes.length).forEach(
        node => { node.parentNode = null; });
    parseMarkup(this._html).forEach(node => this.appendChild(node));
  }
  setAttribute(name, value) {
    this.attributes[name] = String(value);
    if (name === "class") {
      /* class="..." is the same thing as classList in a real DOM */
      this._className = String(value);
      this.classList._set = new Set(
        String(value).split(/\s+/).filter(Boolean));
    }
  }
  getAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attributes, name)
      ? this.attributes[name] : null;
  }
  hasAttribute(name) { return this.getAttribute(name) !== null; }
  addEventListener(type, fn) {
    (this._listeners[type] = this._listeners[type] || []).push(fn);
  }
  /* pointer capture keeps a drag alive off the element that started it; the
     stub has no real pointer, so it is simply allowed */
  setPointerCapture() {}
  releasePointerCapture() {}
  removeEventListener(type, fn) {
    const all = this._listeners[type] || [];
    const at = all.indexOf(fn);
    if (at >= 0) all.splice(at, 1);
  }
  /* An event dispatched on a node travels up its ancestors, the way a click on
     a button reaches the document's own capture listener; a listener that
     stops propagation ends the trip. */
  dispatchEvent(event) {
    let node = this;
    while (node) {
      (node._listeners[event.type] || []).slice().forEach(fn => fn(event));
      /* an event handler assigned as a property (.onclick = hide) is called
         the way a browser's own handler attributes are, after the listeners */
      const handler = node["on" + event.type];
      if (typeof handler === "function") handler(event);
      if (event.cancelBubble) break;
      node = node.parentNode;
    }
    return true;
  }
  closest(selector) {
    let node = this;
    while (node) {
      if (matches(node, selector.trim())) return node;
      node = node.parentNode;
    }
    return null;
  }
  /* the selector engine lives on every node, not just on the document */
  querySelector(selector) { return queryAll(this, selector)[0] || null; }
  querySelectorAll(selector) { return queryAll(this, selector); }
  getElementById(id) { return queryAll(this, "#" + id)[0] || null; }
  get firstChild() { return this.childNodes[0] || null; }
   get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
   /* as in a browser: a node the page does not render - it is hidden, or one of
      its ancestors is - has no offset parent, which is what "is this shown?"
      means to the app's scripts */
   get offsetParent() {
     let node = this;
     while (node) {
       if (node.hidden || node.hasAttribute("hidden")) return null;
       node = node.parentNode;
     }
     return OFFSET_PARENT;
   }
   /* A real element's rect reflects its layout; the stub has none, so a box
      drawn by script (the selection marquee) is read straight out of its
      inline style, and every other node falls back to a per-node rect the
      test assigns - which is what the sweep tests against. */
    getBoundingClientRect() {
      var l = parseFloat(this.style.left) || 0;
      var t = parseFloat(this.style.top) || 0;
      var w = parseFloat(this.style.width) || 0;
      var h = parseFloat(this.style.height) || 0;
      if (w || h || l || t) {
        return rectOf(l, t, w, h);
      }
      return this._rect || rectOf(0, 0, 0, 0);
    }
    setBoundingClientRect(rect) { this._rect = rect; }
  /* element children only, as .children is in a real DOM */
  get children() {
    return this.childNodes.filter(n => n.tagName !== "#text");
  }
  /* .id is the id attribute, as it is in a real DOM */
  get id() { return this.getAttribute("id") || ""; }
  set id(value) { this.setAttribute("id", value); }
  /* attributes a real DOM reflects as properties */
  get loading() { return this.getAttribute("loading"); }
  set loading(value) { this.setAttribute("loading", value); }
  get decoding() { return this.getAttribute("decoding"); }
  set decoding(value) { this.setAttribute("decoding", value); }
  get draggable() { return this.hasAttribute("draggable"); }
  set draggable(value) {
    if (value) this.setAttribute("draggable", "true");
    else this.removeAttribute("draggable");
  }
  get src() { return this.getAttribute("src") || ""; }
  set src(value) { this.setAttribute("src", value); }
  /* an anchor's href is its attribute, as it is in a real DOM: the download
     scripts set the property and the tests read the attribute */
  get href() { return this.getAttribute("href") || ""; }
  set href(value) { this.setAttribute("href", value); }
  get download() { return this.getAttribute("download") || ""; }
  set download(value) { this.setAttribute("download", value); }
  removeAttribute(name) { delete this.attributes[name]; }
  /* a textarea's selection: the stub has no caret, but a search that lands on
     a match selects it, and a test needs to read which part that was */
  setSelectionRange(start, end) {
    this.selectionStart = start;
    this.selectionEnd = end;
  }
  select() {}
  focus() {}
  /* ChildNode.remove(): take this node out of its parent, as in a browser */
  remove() {
    if (!this.parentNode) return;
    const kids = this.parentNode.childNodes;
    const at = kids.indexOf(this);
    if (at !== -1) kids.splice(at, 1);
    this.parentNode = null;
  }
  /* a.click() in a browser starts the download the element names: it fires a
     click on itself, and the document records the element so a test can see
     what a script asked the browser to take */
  click() {
    this.dispatchEvent({type: "click", target: this, button: 0,
                        defaultPrevented: false,
                        preventDefault: function () {}});
    let node = this;
    while (node && !(node instanceof Document)) node = node.parentNode;
    if (node) node.clickedNodes.push(this);
  }
  /* className is the same thing as classList in a real DOM, so writing one
     has to update the other */
  get className() { return this._className || ""; }
  set className(value) {
    this._className = String(value);
    this.classList._set = new Set(
      String(value).split(/\s+/).filter(Boolean));
  }
}

/* The few entities the app's own markup uses. */
const ENTITIES = {
  amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: "\u00a0",
  times: "\u00d7", hellip: "\u2026", mdash: "\u2014", ndash: "\u2013",
  copy: "\u00a9", check: "\u2713", cross: "\u2717", middot: "\u00b7",
  bull: "\u2022", lsquo: "\u2018", rsquo: "\u2019", ldquo: "\u201c",
  rdquo: "\u201d", dash: "\u2013"
};
const VOID_TAGS = new Set(["br", "hr", "img", "input", "meta", "link",
                           "source", "area", "base", "col", "embed", "wbr"]);

function decodeEntities(text) {
  return text.replace(/&(#[0-9]+|#x[0-9a-f]+|[a-z]+);/gi, function (whole, body) {
    if (body.charAt(0) === "#") {
      const code = body.charAt(1) === "x" || body.charAt(1) === "X"
        ? parseInt(body.slice(2), 16) : parseInt(body.slice(1), 10);
      return isNaN(code) ? whole : String.fromCodePoint(code);
    }
    const named = ENTITIES[body.toLowerCase()];
    return named === undefined ? whole : named;
  });
}

function tagNameOf(raw) {
  const end = raw.search(/[\s/>]/);
  return (end === -1 ? raw : raw.slice(0, end)).toLowerCase();
}

function readAttributes(raw, node) {
  const pattern = /([\w:-]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
  let hit;
  while ((hit = pattern.exec(raw)) !== null) {
    const value = hit[2] !== undefined ? hit[2]
      : hit[3] !== undefined ? hit[3]
      : hit[4] !== undefined ? hit[4] : "";
    node.setAttribute(hit[1], decodeEntities(value));
  }
}

/* The app's scripts build a card from a string and then query inside it, so
   the stub parses that markup into nodes: tags, attributes, text and the
   entities above. Not a browser's parser - comments, doctypes and unclosed
   tags are simply not modelled - but the result answers the same selectors. */
function parseMarkup(markup) {
  const roots = [];
  const stack = [];
  let at = 0;
  const append = function (node) {
    const parent = stack[stack.length - 1];
    if (parent) parent.appendChild(node);
    else roots.push(node);
  };
  const pushText = function (text) {
    if (!text) return;
    const node = new Node("#text");
    node.textContent = decodeEntities(text);
    append(node);
  };
  while (at < markup.length) {
    const lt = markup.indexOf("<", at);
    if (lt === -1) { pushText(markup.slice(at)); break; }
    if (lt > at) pushText(markup.slice(at, lt));
    if (markup.startsWith("<!--", lt)) {
      const end = markup.indexOf("-->", lt);
      at = end === -1 ? markup.length : end + 3;
      continue;
    }
    const gt = markup.indexOf(">", lt);
    if (gt === -1) break;
    const raw = markup.slice(lt + 1, gt).trim();
    if (raw.charAt(0) === "/") {
      const name = raw.slice(1).trim().toLowerCase();
      for (let depth = stack.length - 1; depth >= 0; depth--) {
        if (stack[depth].tagName.toLowerCase() === name) {
          stack.length = depth;
          break;
        }
      }
    } else {
      const node = new Node(tagNameOf(raw));
      readAttributes(raw, node);
      append(node);
      if (!raw.endsWith("/") && !VOID_TAGS.has(node.tagName.toLowerCase())) {
        stack.push(node);
      }
    }
    at = gt + 1;
  }
  return roots;
}

function matches(node, part) {
  if (part.startsWith("#")) return node.getAttribute("id") === part.slice(1);
  if (part.startsWith(".")) {
    /* a compound selector (.tile.checked) needs every class present */
    return part.slice(1).split(".")
      .every(cls => node.classList.contains(cls));
  }
  /* an attribute selector, [data-mp-dl] or a[href]: present, whatever the
     value is, unless one is asked for - the way a browser matches it */
  const bracket = part.indexOf("[");
  if (bracket === 0) {
    const inner = part.slice(1, -1);
    const eq = inner.indexOf("=");
    if (eq === -1) return node.hasAttribute(inner);
    const want = inner.slice(eq + 1).replace(/^["']|["']$/g, "");
    return node.getAttribute(inner.slice(0, eq)) === want;
  }
  if (bracket > 0) return matches(node, part.slice(0, bracket))
                         && matches(node, part.slice(bracket));
  const dot = part.indexOf(".");
  if (dot > 0) return matches(node, part.slice(0, dot))
                         && matches(node, part.slice(dot));
  return node.tagName === part.toUpperCase();
}

function queryAll(root, selector) {
  const parts = selector.trim().split(/\s+/);
  let found = root.childNodes.slice();
  parts.forEach(part => {
    const next = [];
    /* walk covers the node itself as well, so a match on the first level is
       not missed */
    found.forEach(node => {
      const walk = n => {
        if (matches(n, part)) next.push(n);
        n.childNodes.forEach(walk);
      };
      walk(node);
    });
    found = next;
  });
  return found;
}

class Document extends Node {
   constructor() {
     super("body");
     this.body = this;
     this.documentElement = this;
     /* every element a script asked the browser to click, in order */
     this.clickedNodes = [];
   }
   createElement(tag) { return new Node(tag); }
   createTextNode(text) {
     const node = new Node("#text");
     node.textContent = text;
     return node;
   }
   querySelector(selector) { return queryAll(this, selector)[0] || null; }
   querySelectorAll(selector) { return queryAll(this, selector); }
   getElementById(id) { return queryAll(this, "#" + id)[0] || null; }
   /* textContent reading collects the whole subtree, as in a real DOM */
   get textContent_() { return ""; }
    dispatchEvent(event) {
      (this._listeners[event.type] || []).slice().forEach(fn => fn(event));
      const handler = this["on" + event.type];
      if (typeof handler === "function") handler(event);
      return true;
    }
    /* elementFromPoint hit-tests the point the way a browser does: the
       deepest node whose box holds it wins, a hidden subtree is never hit and
       a box with pointer-events:none is not a target at all. The tests give
       tiles their boxes with setBoundingClientRect; a node the stub was given
       no box at all is walked through, exactly as a container always is at
       least as large as what it holds. */
    elementFromPoint(x, y) {
      let hit = null;
      const walk = n => {
        if (n.tagName === "#text" || n.hidden) return;
        if (n.style && n.style.pointerEvents === "none") return;
        if (typeof n.getBoundingClientRect !== "function") return;
        const r = n.getBoundingClientRect();
        const boxed = !!(r.left || r.top || r.right || r.bottom);
        if (!boxed || (x >= r.left && x <= r.right
                       && y >= r.top && y <= r.bottom)) {
          if (boxed) hit = n;
          n.childNodes.forEach(walk);
        }
      };
      this.childNodes.forEach(walk);
      return hit;
    }
}

class Storage {
  constructor() { this._map = new Map(); }
  getItem(key) { return this._map.has(key) ? this._map.get(key) : null; }
  setItem(key, value) { this._map.set(key, String(value)); }
  removeItem(key) { this._map.delete(key); }
}

function install(globals) {
  const {navigator: stubNavigator, ...rest} = globals || {};
  const document = new Document();
  const location = {pathname: "/", search: "", href: "/"};
  const window = {
    matchMedia: () => ({matches: false}),
    addEventListener: () => {},
    removeEventListener: () => {},
    history: {replaceState: () => {}},
    innerWidth: 1280,
    innerHeight: 900,
    devicePixelRatio: 1,
  };
  const media = {
    play: () => Promise.resolve(),
    pause: () => {},
    load: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    currentTime: 0,
    paused: true,
    src: "",
    videoWidth: 0,
    naturalWidth: 0,
  };
  Object.assign(globalThis, {
    document, window, location, media,
    // the browser exposes history as a global of its own, not only on window
    history: window.history,
    localStorage: new Storage(),
    // preloading: an <img> that never loads anything in the stub
    Image: function () { this.src = ""; },
    requestAnimationFrame: () => 1,
    cancelAnimationFrame: () => {},
    CustomEvent: class CustomEvent {
      constructor(type, options) {
        this.type = type;
        this.detail = options && options.detail;
      }
    },
    HTMLElement: Node,
    Element: Node,
    HTMLMediaElement: {prototype: {play: () => Promise.resolve()}},
  }, rest);
  /* navigator is a read-only global in node, so it is defined, not assigned -
     and a test that needs a clipboard (or its absence) supplies its own */
  const navigator = stubNavigator || {userAgent: "node", platform: "linux",
                                      maxTouchPoints: 0};
  Object.defineProperty(globalThis, "navigator", {
    value: navigator,
    configurable: true,
  });
  /* a browser's window carries the timers of its own scope, which is where the
     app's scripts ask for them; a test that installs a clock gets that one */
  Object.assign(window, {
    setTimeout: rest.setTimeout || ((fn, ms) => setTimeout(fn, ms)),
    clearTimeout: rest.clearTimeout || (id => clearTimeout(id)),
  });
  return {document, location, window};
}

function tile(name, options) {
  const node = new Node("a");
  options = options || {};
  node.setAttribute("class", "tile");
  node.setAttribute("href", "/x/" + encodeURIComponent(name));
  node.setAttribute("data-name", name);
  node.setAttribute("data-kind", options.kind || "file");
  node.setAttribute("data-dir", options.dir ? "1" : "0");
  node.setAttribute("data-href", "/x/" + encodeURIComponent(name));
  const icon = new Node("span");
  icon.classList.add("ticon");
  icon.textContent = options.icon || "\u{1F5BC}";
  node.appendChild(icon);
  const label = new Node("span");
  label.classList.add("tname");
  label.textContent = name;
  node.appendChild(label);
  const size = new Node("span");
  size.classList.add("tsize");
  size.textContent = "1 MB";
  node.appendChild(size);
  return node;
}

function folderPage(opts) {
  opts = opts || {};
  const document = new Document();
  const quick = new Node("div");
  quick.setAttribute("id", "header-quick");
  const box = new Node("input");
  box.setAttribute("id", "folder-search");
  quick.appendChild(box);
  document.appendChild(quick);
  const menu = new Node("div");
  menu.setAttribute("id", "header-actions");
  document.appendChild(menu);
  const groups = new Node("div");
  groups.classList.add("groups");
  const grid = new Node("div");
  grid.classList.add("grid");
  groups.appendChild(grid);
  document.appendChild(groups);
  (opts.tiles || []).forEach(t => grid.appendChild(t));
  return {document, groups, grid, quick};
}

module.exports = {install, folderPage, tile, Node, Document, Storage};
