// A stand-in for the browser around the chat page's script, run in V8 by the tests (`browser.py`):
// elements with a class, a text, children and a `dataset`, the page's own elements by their ids,
// the script's three forms of selector, a WebSocket and `fetch` recorded, never connected, and a
// console recorded.
// A selector of any other form throws, so a change of the script fails here, loudly, instead of
// matching nothing.

class Element {
  constructor(tagName, id = "") {
    this.tagName = tagName;
    this.id = id;
    this.className = "";
    this.hidden = false;
    this.value = "";
    this.ownText = "";
    this.children = [];
    this.parent = null;
    // A data attribute holds a string, as in a browser.
    this.dataset = new Proxy({}, {
      set(held, key, value) {
        held[key] = String(value);
        return true;
      },
    });
  }

  set textContent(text) {
    this.ownText = String(text);
    for (const child of this.children) child.parent = null;
    this.children = [];
  }

  get textContent() {
    return this.ownText + this.children.map((child) => child.textContent).join("");
  }

  insertBefore(child, before) {
    if (before !== null && before.parent !== this) throw new Error("insertBefore: not a child");
    child.remove();
    const at = before === null ? this.children.length : this.children.indexOf(before);
    this.children.splice(at, 0, child);
    child.parent = this;
    return child;
  }

  appendChild(child) {
    return this.insertBefore(child, null);
  }

  prepend(child) {
    this.insertBefore(child, this.children[0] ?? null);
  }

  remove() {
    if (this.parent === null) return;
    this.parent.children.splice(this.parent.children.indexOf(this), 1);
    this.parent = null;
  }

  descendants() {
    return this.children.flatMap((child) => [child, ...child.descendants()]);
  }

  querySelectorAll(selector) {
    return this.descendants().filter(matcher(selector));
  }

  querySelector(selector) {
    return this.querySelectorAll(selector)[0] ?? null;
  }
}

// The test of an element for each form of selector in the script.
function matcher(selector) {
  let found;
  if ((found = selector.match(/^\[data-(\w+)="([^"]*)"\]$/))) {
    return (element) => element.dataset[found[1]] === found[2];
  }
  if ((found = selector.match(/^\[data-(\w+)\]$/))) {
    return (element) => Object.hasOwn(element.dataset, found[1]);
  }
  if ((found = selector.match(/^(\w+):not\(\[data-(\w+)\]\)$/))) {
    return (element) => element.tagName === found[1] && !Object.hasOwn(element.dataset, found[2]);
  }
  throw new Error(`the stand-in knows no selector ${selector}`);
}

// The page's own elements, by their ids in the page's HTML.
const byId = Object.fromEntries(
  [
    ["account", "b"],
    ["messages", "ol"],
    ["typing", "p"],
    ["status", "p"],
    ["compose", "form"],
    ["text", "input"],
  ].map(([id, tagName]) => [id, new Element(tagName, id)]),
);
byId.typing.hidden = true;

const document = {
  getElementById: (id) => byId[id] ?? null,
  createElement: (tagName) => new Element(tagName),
};

const location = { search: "?web_account_id=anna", protocol: "http:", host: "chat-channel" };

class URLSearchParams {
  constructor(search) {
    this.pairs = search
      .replace(/^\?/, "")
      .split("&")
      .filter(Boolean)
      .map((pair) => pair.split("=").map(decodeURIComponent));
  }

  get(name) {
    const pair = this.pairs.find(([key]) => key === name);
    return pair ? pair[1] : null;
  }
}

// Every socket opened by the page, in order; none connects.
const sockets = [];

class WebSocket {
  static OPEN = 1;

  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sent = [];
    sockets.push(this);
  }

  send(data) {
    this.sent.push(data);
  }

  close() {
    this.readyState = 3;
  }
}

// Every URL fetched by the page; no answer ever comes.
const fetched = [];

function fetch(url) {
  fetched.push(url);
  return new Promise(() => {});
}

// Every line written to the console by the page, as its method's name and its text.
const logged = [];
globalThis.console = Object.fromEntries(
  ["log", "info", "warn", "error"].map((method) => [method, (...words) => logged.push([method, words.join(" ")])]),
);

// A frame arriving on the page's latest socket, as a browser hands it to `onmessage`.
function arrive(data) {
  sockets.at(-1).onmessage({ data });
}

// An element as plain data for the tests: its tag, class, own text, data attributes and children.
function shown(element) {
  return {
    tag: element.tagName,
    class: element.className,
    text: element.ownText,
    data: { ...element.dataset },
    children: element.children.map(shown),
  };
}

// The entries of the page's list, as plain data in JSON.
function entriesShown() {
  return JSON.stringify(shown(document.getElementById("messages")).children);
}
