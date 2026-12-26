// A stand-in for the browser, as small as the mock handset's script needs: elements holding
// their text and children, `fetch` answered by the test, and timers run by it.
const logged = [], fetches = [], timers = [], elements = {};
const console = { warn: (...said) => logged.push(said.map(String).join(" ")) };
const location = { search: "" };
class URLSearchParams {
  constructor(search) {
    this.pairs = Object.fromEntries(search.replace(/^\?/, "").split("&").filter(Boolean).map((pair) =>
      pair.split("=").map((each) => decodeURIComponent(each.replace(/\+/g, " ")))));
  }
  get(name) { return this.pairs[name] ?? null; }
}
class Element {
  constructor(tag) { this.tag = tag; this.className = ""; this.textContent = ""; this.value = ""; this.children = []; }
  appendChild(child) { this.children.push(child); }
  replaceChildren(...children) { this.children = children; }
}
const document = {
  createElement: (tag) => new Element(tag),
  getElementById: (id) => (elements[id] ??= new Element(id)),
};
const fetch = (url, options) => new Promise((resolve, reject) => fetches.push({ url, options, resolve, reject }));
globalThis.setTimeout = (run, after) => timers.push({ run, after });

function answered(status, body) {
  fetches.shift().resolve({ status, ok: status < 400, json: async () => body });
}
function unreachable() { fetches.shift().reject(new Error("the server cannot be reached")); }
function waited() { for (const timer of timers.splice(0)) timer.run(); }
function typed(text) {
  document.getElementById("text").value = text;
  elements.compose.onsubmit({ preventDefault() {} });
}
function seen() {
  return JSON.stringify({
    phone: elements.phone.textContent,
    bubbles: elements.messages.children.map((item) => [item.className, ...item.children.map((each) => each.textContent)]),
    status: elements.status.textContent,
    unread: elements.unread.textContent,
    box: elements.text?.value ?? "",
    asked: fetches.map(({ url, options }) => ({ url, body: options?.body ?? null })),
    timers: timers.map((timer) => timer.after),
    logged,
  });
}
