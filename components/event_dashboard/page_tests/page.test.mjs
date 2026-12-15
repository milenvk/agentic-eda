// The whole page in jsdom, fed by recorded_stream.jsonl. EventSource and getBBox, absent from
// jsdom, are stood in for. The assertions are on structure and text, and on coordinates only
// for the bubbles' slots, after the layout's ticks have run (`settle`).
//
// The recording: a Chapter 3 workflow (flow-lisbon) with its request published twice and
// received twice by two replicas, a reception arriving before its publication (its report's
// time earlier than the event's, as two containers' clocks can be apart), a Chapter 1
// request with no correlationid, the integration tests' client under two names (flow-faro),
// a reception of an event of a context not shown, and one event with markup in its type, source,
// correlationid, and an extension attribute's name, received under a receiver and a replica
// holding markup. The request's payload holds markup too. Each entry carries its `at`, and the
// recording's time order is its step order. The `bound` message carries the server's `now`,
// after every entry of the recording.

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { JSDOM } from "jsdom";

process.env.TZ = "UTC"; // the labels' local time, fixed for the assertions

const STATIC = new URL("../event_dashboard/static/", import.meta.url);
const HTML = readFileSync(new URL("index.html", STATIC), "utf8");
const D3 = readFileSync(new URL("vendor/d3.v7.min.js", STATIC), "utf8");
const RECORDING = readFileSync(new URL("recorded_stream.jsonl", import.meta.url), "utf8")
  .trim()
  .split("\n")
  .map((line) => JSON.parse(line));

const { start, bubbleY } = await import("../event_dashboard/static/draw.js");
const graph = await import("../event_dashboard/static/graph.js");
const drawn = (names) => names.map((name) => graph.fitLabel(name)).sort();

const MARKUP = "<img src=x onerror=alert(1)><b>bold</b><script>alert(2)</script>";
const ODD_TYPE = "booking.<b>Odd</b>";
const ODD_SOURCE = "<img src=x onerror=alert(4)>Publisher";
const ODD_CORRELATION = "<b>flow</b><img src=x onerror=alert(5)>";
const ODD_EXTENSION = "<b>ext</b><img src=x onerror=alert(6)>";
const ODD_RECEIVER = "<img src=x onerror=alert(7)>Receiver";
const ODD_REPLICA = "<b>replica</b>";

function openPage(query = "") {
  const dom = new JSDOM(HTML, {
    url: `http://localhost:8088/${query}`,
    runScripts: "outside-only",
    pretendToBeVisual: true,
  });
  const win = dom.window;
  win.eval(D3);
  win.SVGElement.prototype.getBBox = () => ({ x: 0, y: 0, width: 0, height: 0 });
  const sources = [];
  win.EventSource = class extends win.EventTarget {
    constructor(url) {
      super();
      this.url = url;
      sources.push(this);
    }
    close() {}
  };
  const page = start(win);
  const [stream] = sources;
  const doc = win.document;

  return {
    win,
    doc,
    stream,
    send(entry) {
      stream.dispatchEvent(new win.MessageEvent("message", { data: JSON.stringify(entry) }));
      page.redraw();
    },
    play(lines = RECORDING) {
      stream.dispatchEvent(new win.Event("open"));
      for (const line of lines) {
        stream.dispatchEvent(new win.MessageEvent(line.event, { data: JSON.stringify(line.data) }));
      }
      page.redraw();
    },
    redraw: page.redraw,
    settle: page.settle,
    click(element) {
      element.dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
    },
    all: (selector) => [...doc.querySelectorAll(selector)],
    texts: (selector) => [...doc.querySelectorAll(selector)].map((element) => element.textContent),
    shown: (selector) =>
      [...doc.querySelectorAll(selector)].filter((element) => element.style.display !== "none"),
    bubble: (id) => [...doc.querySelectorAll("g.node.bubble")].find((g) => g.__data__.bubble.id === id),
    consumeHitLine: (id, receiver) =>
      [...doc.querySelectorAll("line.hit-line")].find(
        (line) => line.__data__.arrow.kind === "consume" && line.__data__.arrow.bubble === id && line.__data__.arrow.receiver === receiver,
      ),
    cards: () => [...doc.querySelectorAll("#feed > .event-container")],
    tooltip: () => doc.getElementById("tooltip"),
    close: () => win.close(),
  };
}

// The page with no chip, every held entry shown: opened, then cleared of its `from` chip.
function openAll() {
  const page = openPage();
  page.click(page.doc.getElementById("clear-chips"));
  return page;
}

// The query of the page's address, as `[name, value]` pairs.
const queryOf = (page) => [...new page.win.URLSearchParams(page.win.location.search)];

// No element and no attribute is ever made from event content.
function assertNoMarkupFromContent(page) {
  assert.equal(page.all("img").length, 0);
  assert.equal(page.all("b").length, 0);
  assert.equal(page.all("script").length, 2); // the page's own two
  for (const element of page.all("*")) {
    for (const attribute of element.attributes) {
      assert.ok(!/onerror|alert\(|<b>/.test(attribute.value), `${element.tagName} ${attribute.name}`);
      assert.ok(!attribute.name.startsWith("on"), `${element.tagName} ${attribute.name}`);
    }
  }
}

test("the stream opens relative to the page's path", () => {
  const page = openAll();
  assert.equal(page.stream.url, "stream");
  page.close();
});

test("the recording draws one bubble per event, its arrows, components, and marks", () => {
  const page = openAll();
  page.play();

  assert.equal(page.all("g.node.bubble").length, 8);
  assert.deepEqual(page.texts("g.node.bubble text.event-text").sort(), [
    ODD_TYPE,
    "booking.ProposalReady",
    "booking.TripCreated",
    "booking.TripRequested",
    "booking.TripRequested",
    "planning.PlanProposed",
    "planning.PlanRequested",
    "planning.PlanRequested",
  ]);
  assert.deepEqual(
    page.texts("g.node.component text.service-text").sort(),
    drawn([
      "BookingAgent",
      "CustomerChannelScript",
      "IntegrationTests",
      "IntegrationTests-1a2b3c4d",
      "PlanRequestScript",
      "Planner",
      ODD_SOURCE,
      ODD_RECEIVER,
    ]),
  );
  assert.equal(page.all("line.visible-link.link-produced").length, 8);
  assert.equal(page.all("line.visible-link.link-consumed").length, 7);
  assert.deepEqual(page.bubble("trip-req-1").querySelector("text.mark").textContent, "×2");
  assert.deepEqual(page.texts("text.mark").filter(Boolean), ["×2"]);
  assert.deepEqual(page.texts("text.link-mark").filter(Boolean), ["×2"]);
  assert.equal(page.doc.getElementById("time-display").textContent, "Step 18 of 18");
  page.close();
});

test("the slider hides everything of a later step, marks included", () => {
  const page = openAll();
  page.play();
  const slider = page.doc.getElementById("time-slider");
  assert.equal(slider.min, "1");
  assert.equal(slider.max, "18");
  assert.equal(slider.value, "18");

  slider.value = "2";
  slider.dispatchEvent(new page.win.Event("input"));
  assert.equal(page.shown("g.node.bubble").length, 1);
  assert.deepEqual(
    page.shown("g.node.component").map((g) => g.__data__.label),
    ["CustomerChannelScript", "BookingAgent"],
  );
  assert.equal(page.bubble("trip-req-1").querySelector("text.mark").textContent, "");
  assert.equal(page.doc.getElementById("time-display").textContent, "Step 2 of 18");

  slider.value = "3";
  slider.dispatchEvent(new page.win.Event("input"));
  assert.equal(page.bubble("trip-req-1").querySelector("text.mark").textContent, "×2");

  // Moved back, it keeps its frame as entries arrive: it stays on its entry, and an entry of
  // the first step's time, ordered after it, moves that entry to step 4. At a reconnection it
  // follows again.
  page.stream.dispatchEvent(
    new page.win.MessageEvent("message", {
      data: JSON.stringify({ ...RECORDING[1].data, step: 19, event: { ...RECORDING[1].data.event, id: "late-1" } }),
    }),
  );
  page.redraw();
  assert.equal(slider.max, "19");
  assert.equal(slider.value, "4");
  assert.equal(page.bubble("trip-req-1").querySelector("text.mark").textContent, "×2");

  page.play(RECORDING.slice(0, 3));
  assert.equal(slider.max, "2");
  assert.equal(slider.value, "2");
  page.stream.dispatchEvent(
    new page.win.MessageEvent("message", { data: JSON.stringify(RECORDING[3].data) }),
  );
  page.redraw();
  assert.equal(slider.value, "3");
  page.close();
});

test("the log list holds one card per entry, newest first, received cards apart", () => {
  const page = openAll();
  page.play();
  const cards = page.cards();

  assert.equal(cards.length, 18);
  assert.equal(page.all("#feed > .event-container.received").length, 9);
  assert.equal(page.all("#feed > .event-container.published").length, 9);
  assert.ok(cards[2].textContent.includes("FrontDeskObserver")); // step 16, waiting, yet shown
  assert.ok(cards[2].textContent.includes("observer-1"));
  assert.ok(cards[17].textContent.includes("CustomerChannelScript"));
  assert.ok(cards[17].textContent.includes("2026-08-16 10:15:02.120"));
  assert.equal(page.texts(".repeat").filter((text) => text === "published again (×2)").length, 1);
  assert.equal(page.texts(".repeat").filter((text) => text === "received again (×2)").length, 1);
  page.close();
});

test("a payload holding markup is text on every render path", () => {
  const page = openAll();
  page.play();

  // Log cards: the published and the received.
  const payloads = page.texts("#feed pre.log-payload");
  assert.equal(payloads.filter((text) => text.includes(MARKUP)).length, 4);

  // A bubble's detail, listing each publication.
  page.click(page.bubble("trip-req-1"));
  const bubbleDetail = page.tooltip();
  assert.ok(bubbleDetail.textContent.includes("Publication 2"));
  assert.equal(
    [...bubbleDetail.querySelectorAll("pre")].filter((pre) => pre.textContent.includes(MARKUP)).length,
    2,
  );
  assert.ok([...bubbleDetail.querySelectorAll("button.value")].some((b) => b.textContent === "<b>subject</b>"));
  assertNoMarkupFromContent(page);

  // An arrow's detail, listing each reception with its replica.
  page.click(page.consumeHitLine("trip-req-1", "BookingAgent"));
  const arrowDetail = page.tooltip();
  assert.ok(arrowDetail.textContent.includes("Reception 2"));
  assert.ok(arrowDetail.textContent.includes("booking-agent-1"));
  assert.ok(arrowDetail.textContent.includes("booking-agent-2"));
  assert.equal(
    [...arrowDetail.querySelectorAll("pre")].filter((pre) => pre.textContent.includes(MARKUP)).length,
    2,
  );
  assertNoMarkupFromContent(page);

  // One publication and one reception at an earlier step: no list, the event alone.
  const slider = page.doc.getElementById("time-slider");
  slider.value = "2";
  slider.dispatchEvent(new page.win.Event("input"));
  page.click(page.bubble("trip-req-1"));
  assert.ok(!page.tooltip().textContent.includes("Publication 2"));
  assert.ok(page.tooltip().querySelector("pre").textContent.includes(MARKUP));
  page.click(page.consumeHitLine("trip-req-1", "BookingAgent"));
  assert.ok(!page.tooltip().textContent.includes("Reception 2"));
  assert.ok(page.tooltip().querySelector("pre").textContent.includes(MARKUP));
  assertNoMarkupFromContent(page);
  page.close();
});

test("a publish arrow takes no click, and the detail closes on Escape", () => {
  const page = openAll();
  page.play();
  page.click(page.bubble("trip-req-1"));
  assert.ok(page.tooltip().classList.contains("open"));

  page.win.dispatchEvent(new page.win.KeyboardEvent("keydown", { key: "Escape" }));
  assert.ok(!page.tooltip().classList.contains("open"));

  const publish = page.all("line.hit-line").find((line) => line.__data__.arrow.kind === "publish");
  page.click(publish);
  assert.ok(!page.tooltip().classList.contains("open"));
  page.close();
});

test("the correlation switch lists each correlation newest first, and scopes the page", () => {
  const page = openAll();
  page.play();
  const select = page.doc.getElementById("correlation");

  assert.deepEqual(
    [...select.options].map((option) => option.textContent),
    [
      "All events",
      `${ODD_TYPE} · 10:15:04`,
      "customer.PreferencesUpdated · 10:15:04",
      "booking.TripRequested · 10:15:03",
      "planning.PlanRequested · 10:15:03",
      "booking.TripRequested · 10:15:02",
    ],
  );

  select.value = [...select.options].find((option) => option.textContent.endsWith("10:15:02")).value;
  select.dispatchEvent(new page.win.Event("change"));
  assert.equal(page.win.location.search, "?correlationid=flow-lisbon");
  assert.deepEqual(page.texts("#chips .chip").map((text) => text.replace("×", "")), [
    "correlationid = flow-lisbon",
  ]);
  assert.equal(page.cards().length, 11);
  assert.equal(page.all("g.node.bubble").length, 5);
  assert.equal(page.all("g.node.component").length, 4);
  assert.equal(page.doc.getElementById("time-display").textContent, "Step 11 of 11 (filtered)");

  select.value = "";
  select.dispatchEvent(new page.win.Event("change"));
  assert.equal(page.win.location.search, "");
  assert.equal(page.cards().length, 18);
  assert.equal(page.all("g.node.bubble").length, 8);
  page.close();
});

test("a correlation named by the URL is labelled by its id until its first entry arrives", () => {
  const page = openPage("?correlationid=flow-lisbon");
  page.play(RECORDING.slice(0, 1)); // the bound alone
  const select = page.doc.getElementById("correlation");
  const chosen = () => select.options[select.selectedIndex].textContent;

  assert.equal(chosen(), "correlationid flow-lisbon");

  page.play();
  assert.equal(chosen(), "booking.TripRequested · 10:15:02");
  assert.ok(![...select.options].some((option) => option.textContent === "correlationid flow-lisbon"));
  assert.equal(page.cards().length, 11);
  page.close();
});

test("a click on a value adds its chip; chips are removed one at a time or all at once", () => {
  const page = openAll();
  page.play();

  const typeControl = page
    .all("#feed button.value")
    .find((button) => button.textContent === "planning.PlanRequested");
  page.click(typeControl);
  assert.equal(page.win.location.search, "?type=planning.PlanRequested");
  assert.equal(page.cards().length, 4);
  assert.equal(page.all("g.node.bubble").length, 2);

  // A value in a bubble's detail adds a second chip.
  page.click(page.bubble("plan-req-1"));
  const sourceControl = [...page.tooltip().querySelectorAll("button.value")].find(
    (button) => button.textContent === "BookingAgent",
  );
  page.click(sourceControl);
  assert.equal(page.win.location.search, "?type=planning.PlanRequested&source=BookingAgent");
  assert.equal(page.cards().length, 2);
  assert.equal(page.all("g.node.bubble").length, 1);

  // A receiver is a control too, read from the report alone.
  page.click(page.consumeHitLine("plan-req-1", "Planner"));
  const receiverControl = [...page.tooltip().querySelectorAll("button.value")].find(
    (button) => button.textContent === "Planner",
  );
  page.click(receiverControl);
  // The reception by the Planner, and the event received, with its bubble and its arrow.
  assert.equal(page.cards().length, 2);
  assert.ok(page.cards()[0].classList.contains("received"));
  assert.ok(page.cards()[1].classList.contains("published"));
  assert.equal(page.all("g.node.bubble").length, 1);
  assert.equal(page.all("line.visible-link.link-consumed").length, 1);

  // Removing one chip, then all of them.
  const typeChip = page.all("#chips .chip").find((chip) => chip.textContent.startsWith("type = "));
  page.click(typeChip.querySelector("button.remove-chip"));
  assert.equal(page.win.location.search, "?source=BookingAgent&receiver=Planner");
  assert.equal(page.all("#chips .chip").length, 2);

  page.click(page.doc.getElementById("clear-chips"));
  assert.equal(page.win.location.search, "");
  assert.equal(page.all("#chips .chip").length, 0);
  assert.equal(page.cards().length, 18);
  assert.equal(page.all("g.node.bubble").length, 8);
  page.close();
});

test("the query is read when the page opens, and the graph and the log list are scoped alike", () => {
  const page = openPage("?type=booking.*&receiver=BookingAgent");
  page.play();

  assert.deepEqual(page.texts("#chips .chip").map((text) => text.replace("×", "")), [
    "type = booking.*",
    "receiver = BookingAgent",
  ]);
  // The Booking agent's receptions of booking events, and the events received.
  assert.equal(page.cards().length, 6);
  assert.equal(page.all("#feed > .event-container.received").length, 3);
  assert.deepEqual(
    page.all("g.node.bubble").map((g) => g.__data__.bubble.id),
    ["trip-req-1", "trip-req-test"],
  );
  assert.deepEqual(
    page.all("line.hit-line").filter((line) => line.__data__.arrow.kind === "consume").map((line) => line.__data__.arrow.receiver),
    ["BookingAgent", "BookingAgent"],
  );
  assert.deepEqual(
    page.texts("g.node.component text.service-text").sort(),
    drawn(["BookingAgent", "CustomerChannelScript", "IntegrationTests"]),
  );
  page.close();
});

test("a query value holding markup is shown as text", () => {
  const markup = "<b>x</b><img src=x onerror=alert(3)>";
  const page = openPage(`?subject=${encodeURIComponent(markup)}&correlationid=${encodeURIComponent(markup)}`);
  page.play();

  assert.ok(page.texts("#chips .chip").some((text) => text.includes(`subject = ${markup}`)));
  const select = page.doc.getElementById("correlation");
  assert.ok([...select.options].some((option) => option.textContent === `correlationid ${markup}`));
  assert.equal(page.cards().length, 0);
  assertNoMarkupFromContent(page);
  page.close();
});

test("markup in names, values, and an attribute's name is text on every render path", () => {
  const page = openAll();
  page.play();

  // The D3 labels.
  assert.ok(page.texts("text.event-text").includes(ODD_TYPE));
  assert.ok(page.texts("text.service-text").includes(graph.fitLabel(ODD_SOURCE)));
  assert.ok(page.texts("text.service-text").includes(graph.fitLabel(ODD_RECEIVER)));

  // The correlation labels.
  const select = page.doc.getElementById("correlation");
  assert.ok([...select.options].some((option) => option.textContent === `${ODD_TYPE} · 10:15:04`));

  // The card summaries and details.
  const [receivedCard, publishedCard] = page.cards();
  const summary = (card) => card.querySelector("summary").textContent;
  for (const text of [ODD_RECEIVER, ODD_REPLICA, ODD_TYPE]) assert.ok(summary(receivedCard).includes(text), text);
  for (const text of [ODD_SOURCE, ODD_TYPE]) assert.ok(summary(publishedCard).includes(text), text);
  const keys = (element) => [...element.querySelectorAll(".metadata-key")].map((key) => key.textContent);
  assert.ok(keys(publishedCard).includes(`${ODD_EXTENSION}:`));
  assert.ok(publishedCard.textContent.includes(ODD_CORRELATION));

  // A bubble's detail and an arrow's detail.
  page.click(page.bubble("odd-1"));
  assert.ok(keys(page.tooltip()).includes(`${ODD_EXTENSION}:`));
  assert.ok(page.tooltip().textContent.includes(ODD_CORRELATION));
  assert.ok(page.tooltip().textContent.includes(ODD_SOURCE));
  page.click(page.consumeHitLine("odd-1", ODD_RECEIVER));
  assert.ok(page.tooltip().textContent.includes(ODD_RECEIVER));
  assert.ok(page.tooltip().textContent.includes(ODD_REPLICA));
  assertNoMarkupFromContent(page);

  // The chip labels, from a click on a value and from the correlation switch.
  page.click([...publishedCard.querySelectorAll("button.value")].find((b) => b.textContent === ODD_SOURCE));
  select.value = [...select.options].find((option) => option.textContent.startsWith(ODD_TYPE)).value;
  select.dispatchEvent(new page.win.Event("change"));
  const chipTexts = page.texts("#chips .chip").map((text) => text.replace(/×$/, ""));
  assert.deepEqual(chipTexts, [`source = ${ODD_SOURCE}`, `correlationid = ${ODD_CORRELATION}`]);
  assert.equal(page.cards().length, 2);
  assertNoMarkupFromContent(page);
  page.close();
});

test("an event with no type shows unknown type as plain text, never as a control", () => {
  const page = openAll();
  page.play();
  const time = "2026-08-16T10:16:00.000000Z";
  page.send({ step: 19, at: time, kind: "published", event: { specversion: "1.0", id: "typeless-1", source: "S", time, data: {} } });
  page.send({
    step: 20,
    at: time,
    kind: "received",
    event: { specversion: "1.0", id: "typeless-1", source: "S", time, data: {} },
    causationid: "typeless-1",
    receiver: "R",
    replica: "r-1",
    report: { id: "report-typeless", time },
  });

  const isControl = (element) => element.closest("button") !== null;
  const unknowns = (root) =>
    [...root.querySelectorAll("*")].filter((element) => element.children.length === 0 && element.textContent === "unknown type");
  const [receivedCard, publishedCard] = page.cards();
  for (const card of [receivedCard, publishedCard]) {
    assert.equal(unknowns(card).length, 1);
    assert.ok(!isControl(unknowns(card)[0]));
  }
  assert.equal(page.bubble("typeless-1").querySelector("text.event-text").textContent, "unknown type");

  page.click(page.bubble("typeless-1"));
  assert.equal(unknowns(page.tooltip()).length, 1);
  assert.ok(!isControl(unknowns(page.tooltip())[0]));
  page.click(page.consumeHitLine("typeless-1", "R"));
  assert.equal(unknowns(page.tooltip()).length, 1);
  assert.ok(!isControl(unknowns(page.tooltip())[0]));
  assert.ok(!page.all("button.value").some((button) => button.textContent === "unknown type"));
  page.close();
});

test("the line and the badge of an arrow take no click, so the click reaches its hit line", () => {
  const page = openAll();
  page.play();
  const line = page.all("line.visible-link")[0];
  const badge = page.all("text.link-mark")[0];

  assert.equal(page.win.getComputedStyle(line).pointerEvents, "none");
  assert.equal(page.win.getComputedStyle(badge).pointerEvents, "none");
  page.close();
});

test("a long component name is drawn shortened with an ellipsis, and shown whole on its card", () => {
  const page = openAll();
  page.play();
  const receiver = "IntegrationTests-82978455";
  page.send({ ...RECORDING[2].data, step: 19, at: "2026-08-16T10:15:05.000000Z", receiver, replica: "tests-9" });

  const label = page.all("g.node.component").find((g) => g.__data__.label === receiver).querySelector("text");
  assert.ok(label.textContent.endsWith("…"));
  assert.notEqual(label.textContent, receiver);
  assert.ok(receiver.startsWith(label.textContent.slice(0, -1)));
  assert.equal(page.all("text.service-text").filter((text) => text.textContent === receiver).length, 0);
  for (const attribute of label.attributes) assert.ok(!attribute.value.includes("82978455"), attribute.name);
  const [card] = page.cards();
  assert.ok(card.classList.contains("received"));
  assert.ok(card.textContent.includes(receiver));
  assertNoMarkupFromContent(page);
  page.close();
});

// Every shown bubble sits at its slot, in the bus column's middle and at its row's y, so no two
// bubbles are closer than two of their radii.
function assertBubblesAtTheirSlots(page) {
  const bus = page.doc.querySelector("g.bus-area rect");
  const busMiddle = Number(bus.getAttribute("x")) + Number(bus.getAttribute("width")) / 2;
  const bubbles = page.shown("g.node.bubble").map((g) => {
    const [, x, y] = /^translate\(([^,]+),([^)]+)\)$/.exec(g.getAttribute("transform"));
    return { id: g.__data__.bubble.id, row: g.__data__.row, x: Number(x), y: Number(y), r: Number(g.querySelector("circle").getAttribute("r")) };
  });
  assert.ok(bubbles.length > 1);
  for (const bubble of bubbles) {
    assert.equal(bubble.x, busMiddle, `${bubble.id} x`);
    assert.equal(bubble.y, bubbleY(bubble.row), `${bubble.id} y`);
  }
  for (const [index, one] of bubbles.entries()) {
    for (const other of bubbles.slice(index + 1)) {
      const distance = Math.hypot(one.x - other.x, one.y - other.y);
      assert.ok(distance >= one.r + other.r, `${one.id} and ${other.id} ${distance} apart`);
    }
  }
}

test("each bubble sits at its slot once the layout settles, with a filter and without one", () => {
  const page = openAll();
  page.play();
  page.settle();
  assert.equal(page.shown("g.node.bubble").length, 8);
  assertBubblesAtTheirSlots(page);

  const select = page.doc.getElementById("correlation");
  select.value = [...select.options].find((option) => option.textContent.endsWith("10:15:02")).value;
  select.dispatchEvent(new page.win.Event("change"));
  page.settle();
  assert.equal(page.win.location.search, "?correlationid=flow-lisbon");
  assert.equal(page.shown("g.node.bubble").length, 5);
  assertBubblesAtTheirSlots(page);

  // A component can be dragged, a bubble cannot: D3 keeps a selection's listeners in `__on`.
  const draggable = (g) => (g.__on || []).some((listener) => listener.name === "drag");
  assert.ok(page.all("g.node.component").every(draggable));
  assert.ok(!page.all("g.node.bubble").some(draggable));
  page.close();
});

test("a filter change stacks the shown bubbles from the top of the column", () => {
  const page = openAll();
  page.play();
  assert.equal(page.bubble("trip-req-test").__data__.row, 6);

  const select = page.doc.getElementById("correlation");
  select.value = [...select.options].find((option) => option.textContent === "booking.TripRequested · 10:15:03").value;
  select.dispatchEvent(new page.win.Event("change"));

  assert.deepEqual(
    page.all("g.node.bubble").map((g) => [g.__data__.bubble.id, g.__data__.row]),
    [["trip-req-test", 0]],
  );
  page.close();
});

// ---------------------------------------------------------------- time order, from, and "Start from now"

const FROM = "2026-08-16T10:15:03.000Z"; // between flow-lisbon's request and its proposal

test("a late entry lands at its place in time, and the slider keeps the reader's frame", () => {
  const page = openAll();
  page.play();
  const slider = page.doc.getElementById("time-slider");
  slider.value = "5";
  slider.dispatchEvent(new page.win.Event("input"));
  const shownIds = () => page.shown("g.node.bubble").map((g) => g.__data__.bubble.id).sort();
  const before = shownIds();

  // Between steps 2 and 3 in time, arriving last.
  const late = (step, id, at) => ({
    step,
    at,
    kind: "published",
    event: { specversion: "1.0", id, type: "booking.TripCancelled", source: "Late", time: at, data: {} },
  });
  page.send(late(19, "late-1", "2026-08-16T10:15:02.190000Z"));

  assert.equal(slider.max, "19");
  assert.equal(slider.value, "6"); // its entry's new place, after the one inserted before it
  assert.equal(page.doc.getElementById("time-display").textContent, "Step 6 of 19");
  assert.deepEqual(shownIds(), [...before, "late-1"].sort()); // the same frame, with late-1
  assert.equal(page.bubble("late-1").__data__.row, 1); // its slot in time, below the first bubble
  const cards = page.cards();
  assert.equal(cards.length, 19);
  assert.ok(cards[16].textContent.includes("late-1")); // third in time, so third from the end
  assert.ok(cards[0].textContent.includes(ODD_RECEIVER));

  // Late, yet after the slider's entry: the value and the frame stay as they are.
  page.send(late(20, "late-2", "2026-08-16T10:15:04.250000Z"));
  assert.equal(slider.max, "20");
  assert.equal(slider.value, "6");
  assert.deepEqual(shownIds(), [...before, "late-1"].sort());
  assert.equal(page.bubble("late-2").style.display, "none");
  page.close();
});

test("a full tab drops its oldest entry, and the slider keeps the reader's frame", () => {
  const page = openAll();
  // A bound of 10: the tab holds the recording's last ten entries, steps 9 to 18.
  page.play([{ event: "bound", data: { ...RECORDING[0].data, bound: 10 } }, ...RECORDING.slice(1)]);
  const slider = page.doc.getElementById("time-slider");
  assert.equal(slider.max, "10");
  slider.value = "5"; // the reception of plan-req-9, the server's step 13
  slider.dispatchEvent(new page.win.Event("input"));
  const shownIds = () => page.shown("g.node.bubble").map((g) => g.__data__.bubble.id);
  assert.deepEqual(shownIds(), ["plan-prop-1", "proposal-ready-1", "plan-req-9"]);

  // A new entry, the newest: plan-prop-1's publication, the oldest, is dropped, and the slider
  // stays on its entry, one step lower.
  page.send({
    step: 19,
    at: "2026-08-16T10:15:05.000000Z",
    kind: "published",
    event: { specversion: "1.0", id: "late-1", type: "booking.TripCancelled", source: "Late", time: "2026-08-16T10:15:05.000000Z", data: {} },
  });
  assert.equal(slider.max, "10");
  assert.equal(slider.value, "4");
  assert.equal(page.doc.getElementById("time-display").textContent, "Step 4 of 10");
  assert.deepEqual(shownIds(), ["proposal-ready-1", "plan-req-9"]);
  assert.equal(page.bubble("plan-prop-1"), undefined);
  page.close();
});

test("opening with no query adds a from chip of the server's now, and writes it in the URL", () => {
  const page = openPage();
  // Until the stream's bound message brings the server's now, the page has no chip.
  assert.equal(page.win.location.search, "");
  assert.equal(page.all("#chips .chip").length, 0);
  page.play();

  // The recording's now, cut to the millisecond, whatever the browser's clock says.
  const value = "2026-08-16T10:15:10.000Z";
  assert.deepEqual(queryOf(page), [["from", value]]);
  // Every event of the recording is older: none is shown, yet every workflow is listed.
  assert.equal(page.cards().length, 0);
  assert.equal(page.all("g.node.bubble").length, 0);
  assert.equal(page.doc.getElementById("correlation").options.length, 6);
  const [chip] = page.all("#chips .chip");
  assert.equal(chip.firstChild.textContent, "from = 2026-08-16 10:15:10"); // not today: dated
  assert.equal(chip.title, value);

  // A reconnection's bound message sets no second opening chip.
  page.click(page.doc.getElementById("clear-chips"));
  page.play();
  assert.equal(page.win.location.search, "");
  page.close();
});

test("now is the server's clock: with the server an hour behind, from and Start from now follow it", () => {
  const HOUR = 3600 * 1000;
  const page = openPage();
  const serverNow = new Date(Date.now() - HOUR);
  page.stream.dispatchEvent(new page.win.Event("open"));
  page.stream.dispatchEvent(
    new page.win.MessageEvent("bound", {
      data: JSON.stringify({ bound: 5000, now: serverNow.toISOString().replace("Z", "456Z") }),
    }),
  );
  page.redraw();

  // The opening from is the server's instant, not the browser's.
  assert.deepEqual(queryOf(page), [["from", serverNow.toISOString()]]);

  // An event published by a container just after opening passes, though older than the
  // browser's clock.
  const at = new Date(serverNow.getTime() + 1000).toISOString().replace("Z", "000Z");
  page.send({ step: 1, at, kind: "published", event: { specversion: "1.0", id: "just-after", type: "booking.TripRequested", source: "Script", time: at, data: {} } });
  assert.equal(page.cards().length, 1);

  const before = Date.now();
  page.click(page.doc.getElementById("start-from-now"));
  const after = Date.now();
  const [[, value]] = queryOf(page);
  // Within the time taken between the server's now and the bound's receipt.
  assert.ok(Date.parse(value) >= before - HOUR - 1000 && Date.parse(value) <= after - HOUR, value);
  page.close();
});

test("a from value with six fractional digits or an offset is held cut to the millisecond, in the chip and the URL", () => {
  const page = openPage(`?from=${encodeURIComponent("2026-08-16T12:15:03.000999+02:00")}`);
  assert.deepEqual(queryOf(page), [["from", FROM]]);
  page.play();
  const [chip] = page.all("#chips .chip");
  assert.equal(chip.title, FROM);
  assert.equal(page.cards().length, 9);
  page.close();

  const fine = openPage("?from=2026-08-16T10:15:03.000999Z");
  assert.deepEqual(queryOf(fine), [["from", FROM]]);
  fine.close();
});

test("opening with a query keeps exactly its chips", () => {
  const page = openPage(`?type=booking.*&from=${FROM}`);
  page.play();

  assert.deepEqual(queryOf(page), [
    ["type", "booking.*"],
    ["from", FROM],
  ]);
  const page2 = openPage("?correlationid=flow-lisbon");
  assert.deepEqual(queryOf(page2), [["correlationid", "flow-lisbon"]]);
  page.close();
  page2.close();
});

test("from shows the events from its time, and its chip shows the date and time as text", () => {
  const page = openPage(`?from=${FROM}`);
  page.play();

  // Steps 10 to 18: the events of 10:15:03.120 and later, with their receptions.
  assert.equal(page.cards().length, 9);
  assert.equal(page.doc.getElementById("time-display").textContent, "Step 9 of 9 (filtered)");
  assert.deepEqual(
    page.all("g.node.bubble").map((g) => g.__data__.bubble.id),
    ["proposal-ready-1", "plan-req-9", "trip-req-test", "odd-1"],
  );
  const [chip] = page.all("#chips .chip");
  assert.equal(chip.firstChild.textContent, "from = 2026-08-16 10:15:03");
  assert.equal(chip.title, FROM);
  assert.equal(chip.children.length, 1); // its remove control alone
  // The workflow list ignores the time filter.
  assert.equal(page.doc.getElementById("correlation").options.length, 6);
  page.close();
});

test("a from value that is not a readable instant is dropped, and the URL rewritten without it", () => {
  const page = openPage(`?from=${encodeURIComponent("<b>x</b>")}&type=booking.*`);
  page.play();
  assert.deepEqual(queryOf(page), [["type", "booking.*"]]);
  assert.deepEqual(page.texts("#chips .chip").map((text) => text.replace("×", "")), ["type = booking.*"]);
  assertNoMarkupFromContent(page);
  page.close();

  // Dropped, it leaves a query with no chip: the page opens from the moment of opening.
  const alone = openPage("?from=yesterday");
  assert.equal(alone.win.location.search, "");
  alone.play();
  assert.deepEqual(
    queryOf(alone).map(([name, value]) => [name, graph.isInstant(value) && value !== "yesterday"]),
    [["from", true]],
  );
  alone.close();
});

test("Start from now replaces the from chip and keeps every other chip", () => {
  const page = openPage(`?type=booking.*&from=${FROM}&receiver=BookingAgent`);
  page.play();
  const button = page.doc.getElementById("start-from-now");
  assert.equal(button.textContent, "Start from now");
  assert.equal(button.parentElement, page.doc.getElementById("correlation").parentElement);

  // The recording's server clock is months behind the browser's: "now" is the server's.
  const offset = Date.parse("2026-08-16T10:15:10.000Z") - Date.now();
  page.click(button);
  const query = queryOf(page);
  assert.deepEqual(
    query.map(([name]) => name),
    ["type", "from", "receiver"],
  );
  const value = query[1][1];
  assert.ok(Math.abs(Date.parse(value) - (Date.now() + offset)) < 1000, value);
  assert.equal(page.cards().length, 0); // the recording is older
  page.close();
});

test("choosing a workflow clears from and shows the workflow whole, even one begun earlier", () => {
  const page = openPage(`?from=${FROM}`);
  page.play();
  const select = page.doc.getElementById("correlation");

  select.value = [...select.options].find((option) => option.textContent.endsWith("10:15:02")).value;
  select.dispatchEvent(new page.win.Event("change"));

  assert.deepEqual(queryOf(page), [["correlationid", "flow-lisbon"]]);
  assert.equal(page.cards().length, 11);
  page.close();
});

test("a click on a correlationid value clears from, and a click on another value keeps it", () => {
  const page = openPage(`?from=${FROM}`);
  page.play();

  const source = page.all("#feed button.value").find((button) => button.textContent === "IntegrationTests");
  page.click(source);
  assert.deepEqual(queryOf(page), [
    ["from", FROM],
    ["source", "IntegrationTests"],
  ]);
  page.click(page.all("#chips .chip").find((chip) => chip.textContent.startsWith("source")).querySelector("button"));

  const correlation = page.all("#feed button.value").find((button) => button.textContent === "flow-faro");
  page.click(correlation);
  assert.deepEqual(queryOf(page), [["correlationid", "flow-faro"]]);
  assert.equal(page.cards().length, 2);
  page.close();
});

test("All events removes the correlationid chip alone and keeps from", () => {
  const page = openPage(`?from=${FROM}&correlationid=flow-lisbon`);
  page.play();
  assert.equal(page.cards().length, 2); // the workflow's events from the time, AND
  const select = page.doc.getElementById("correlation");

  select.value = "";
  select.dispatchEvent(new page.win.Event("change"));

  assert.deepEqual(queryOf(page), [["from", FROM]]);
  assert.equal(page.cards().length, 9);
  page.close();
});

test("a click on an event's time adds an exact time chip, never a from chip", () => {
  const page = openAll();
  page.play();

  const [card] = page.cards();
  const time = [...card.querySelectorAll(".metadata-list button.value")].find((button) =>
    button.textContent.startsWith("2026-08-16 "),
  );
  page.click(time);
  assert.deepEqual(queryOf(page), [["time", RECORDING[18].data.event.time]]);
  page.close();
});

test("removing every chip leaves an empty query", () => {
  const page = openPage();
  page.click(page.doc.getElementById("clear-chips"));
  assert.equal(page.win.location.search, "");
  page.close();
});
