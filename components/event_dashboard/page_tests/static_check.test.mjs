// The static check of the page's own source (never of static/vendor/): no route from event
// content to markup or to code is used anywhere in it. Each file is read whole, with its
// whitespace collapsed, so a call split over lines is caught as one.

import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";

const STATIC = new URL("../event_dashboard/static/", import.meta.url);

// Every file of the page's own source: static/ less its vendor directory.
const SOURCES = readdirSync(STATIC, { withFileTypes: true })
  .filter((entry) => entry.isFile())
  .map((entry) => entry.name)
  .sort();

const STRING = /["']/.source; // the opening quote of a string literal

const FORBIDDEN = [
  ["`.html(` on a selection", /\.html ?\(/],
  ["innerHTML", /innerHTML/],
  ["outerHTML", /outerHTML/],
  ["insertAdjacentHTML", /insertAdjacentHTML/],
  ["setHTMLUnsafe", /setHTMLUnsafe/],
  ["parseHTMLUnsafe", /parseHTMLUnsafe/],
  ["a `.write(` or `.writeln(` call", /\.write(?:ln)? ?\(/],
  ["srcdoc", /srcdoc/i],
  ["DOMParser", /DOMParser/],
  ["createContextualFragment", /createContextualFragment/],
  ["setAttributeNS", /setAttributeNS/],
  ["eval(", /\beval ?\(/],
  ["Function(", /\bFunction ?\(/],
  ["setAttribute with a name beginning `on`", new RegExp(`setAttribute ?\\( ?${STRING}on`, "i")],
  ["`.attr(` with a name beginning `on`", new RegExp(`\\.attr ?\\( ?${STRING}on`, "i")],
  ["setAttribute with a name not a string literal", new RegExp(`setAttribute ?\\((?! ?${STRING})`)],
  ["`.attr(` with a name not a string literal", new RegExp(`\\.attr ?\\((?! ?${STRING})`)],
];

const collapsed = (source) => source.replace(/\s+/g, " ");

function routesIn(source) {
  const text = collapsed(source);
  return FORBIDDEN.filter(([, pattern]) => pattern.test(text)).map(([route]) => route);
}

test("the page's own source is the three files of static/", () => {
  assert.deepEqual(SOURCES, ["draw.js", "graph.js", "index.html"]);
});

for (const name of SOURCES) {
  test(`${name} uses no route from content to markup or code`, () => {
    assert.deepEqual(routesIn(readFileSync(new URL(name, STATIC), "utf8")), []);
  });
}

test("index.html carries no inline script and no inline event handler", () => {
  const html = readFileSync(new URL("index.html", STATIC), "utf8");
  const scripts = [...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/g)];

  assert.ok(scripts.length > 0);
  for (const [, attributes, body] of scripts) {
    assert.match(attributes, /\bsrc="/);
    assert.equal(body.trim(), "");
  }
  assert.doesNotMatch(html, /\son[a-z]+\s*=/i);
});

test("the check flags every bad snippet, split over lines or not", () => {
  const bad = [
    "doc.write(x)",
    'sel.attr(\n  "onclick", f)',
    "tooltip.html(`<pre>${raw}</pre>`)",
    "tooltip\n  .html(raw)",
    "item.innerHTML = value",
    "item.outerHTML = value",
    'el.insertAdjacentHTML("beforeend", x)',
    "el.setHTMLUnsafe(x)",
    "Document.parseHTMLUnsafe(x)",
    "document.write(x)",
    "win.document.writeln(x)",
    "frame.srcdoc = x",
    "new DOMParser().parseFromString(x)",
    "range.createContextualFragment(x)",
    'el.setAttributeNS(null, "onclick", f)',
    "eval(code)",
    "new Function(code)",
    'el.setAttribute("onload", f)',
    "el.setAttribute(\n  'onerror', f)",
    "el.setAttribute(name, value)",
    "sel.attr(name, value)",
    "sel.attr(`on${kind}`, f)",
  ];

  for (const snippet of bad) {
    assert.notDeepEqual(routesIn(snippet), [], JSON.stringify(snippet));
  }
});

test("the check passes the page's own safe forms", () => {
  const safe = [
    'sel.attr("class", (d) => d.kind)',
    'sel.attr("opacity", 1).attr("orient", "auto")',
    "el.textContent = value",
    "sel.text(value)",
    "doc.createTextNode(value)",
  ];

  for (const snippet of safe) {
    assert.deepEqual(routesIn(snippet), [], snippet);
  }
});
