// A stand-in for the browser around the chat page's script, run in V8 by the tests (`browser.py`):
// elements with a class, a text, children and a `dataset`, the page's own elements by their ids,
// the script's two forms of selector, a WebSocket recorded and opened or closed by the test, a
// `fetch` recorded and answered by the test, timers recorded and run by the test, the form
// submitted by the test, and a console recorded. Nothing connects.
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
  if ((found = selector.match(/^\[data-([\w-]+)="([^"]*)"\]$/))) {
    const key = found[1].replace(/-(\w)/g, (_, letter) => letter.toUpperCase());
    return (element) => element.dataset[key] === found[2];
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

// Every socket opened by the page, in order; none connects. The test opens and closes the latest
// one (`opened`, `closed`), as the server would; the page's own `close` only starts the closing.
const sockets = [];

class WebSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;

  constructor(url) {
    this.url = url;
    this.readyState = WebSocket.CONNECTING;
    this.sent = [];
    sockets.push(this);
  }

  // As in a browser: a send before the socket opens throws, and one after it closes is dropped.
  send(data) {
    if (this.readyState === WebSocket.CONNECTING) throw new Error("InvalidStateError: still connecting");
    if (this.readyState === WebSocket.OPEN) this.sent.push(data);
  }

  close() {
    this.readyState = WebSocket.CLOSING;
  }
}

function opened() {
  const socket = sockets.at(-1);
  socket.readyState = WebSocket.OPEN;
  socket.onopen({});
}

function closed() {
  const socket = sockets.at(-1);
  socket.readyState = WebSocket.CLOSED;
  socket.onclose({});
}

// Every URL fetched by the page, in order, and the fetches not yet answered: the test answers the
// oldest with a status and a body (`answered`), or with no answer at all (`unreachable`), as a
// browser's `fetch` rejects on a network failure.
const fetched = [];
const waiting = [];

function fetch(url) {
  fetched.push(url);
  return new Promise((resolve, reject) => waiting.push({ resolve, reject }));
}

function answered(status, body) {
  const ok = status >= 200 && status < 300;
  waiting.shift().resolve({ status, ok, json: async () => body });
}

function unreachable() {
  waiting.shift().reject(new TypeError("Failed to fetch"));
}

// Every timer set by the page and not yet run, with its delay in milliseconds; `waited` runs, in
// order, those due within the time given, as if that time had passed.
let timers = [];

function setTimeout(run, delay) {
  timers.push({ run, delay });
}

function waited(milliseconds) {
  const due = timers.filter((timer) => timer.delay <= milliseconds);
  timers = timers.filter((timer) => timer.delay > milliseconds);
  for (const timer of due) timer.run();
}

// A message typed in the page's box and sent with the form.
function typed(text) {
  document.getElementById("text").value = text;
  document.getElementById("compose").onsubmit({ preventDefault() {} });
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

// What the page's connection shows the test, as plain data in JSON: each socket's address, state
// and frames sent, the URLs fetched, the timers waiting, whether the line of a reply on its way is
// visible, the status line, and the typed box.
function connection() {
  return JSON.stringify({
    sockets: sockets.map((socket) => ({ url: socket.url, state: socket.readyState, sent: socket.sent })),
    fetched,
    timers: timers.map((timer) => timer.delay),
    typing: !document.getElementById("typing").hidden,
    status: document.getElementById("status").textContent,
    box: document.getElementById("text").value,
  });
}
