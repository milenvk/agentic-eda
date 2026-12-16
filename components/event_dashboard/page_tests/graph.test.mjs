// graph.js alone, with Node and no npm package: entries in; components, bubbles, arrows,
// steps, and marks out, and the filter applied before them.

import { test } from "node:test";
import assert from "node:assert/strict";

process.env.TZ = "UTC"; // the labels' local time, fixed for the assertions

const graph = await import("../event_dashboard/static/graph.js");

// An entry's time: by default one second per step after a fixed instant, so the time order
// is the step order unless a test says otherwise.
const T0 = Date.UTC(2026, 7, 16, 10, 15, 0);
const atSecond = (seconds) => new Date(T0 + seconds * 1000).toISOString().replace("Z", "000Z");

function published(step, id, attributes = {}, at = atSecond(step)) {
  return {
    step,
    at,
    kind: "published",
    event: {
      specversion: "1.0",
      id,
      type: "booking.TripRequested",
      source: "CustomerChannelScript",
      time: "2026-08-16T10:15:02.120000Z",
      data: {},
      ...attributes,
    },
  };
}

function received(step, causationid, receiver, attributes = {}, replica = "replica-1", at = atSecond(step)) {
  return {
    step,
    at,
    kind: "received",
    event: {
      specversion: "1.0",
      id: causationid,
      type: "booking.TripRequested",
      source: "CustomerChannelScript",
      time: "2026-08-16T10:15:02.120000Z",
      data: {},
      ...attributes,
    },
    causationid,
    receiver,
    replica,
    report: { id: `report-${step}`, time: "2026-08-16T10:15:05.000000Z" },
  };
}

const consumeArrows = (view) => view.arrows.filter((arrow) => arrow.kind === "consume");
const publishArrows = (view) => view.arrows.filter((arrow) => arrow.kind === "publish");
const names = (view) => view.components.map((component) => component.name);

// ---------------------------------------------------------------- bubbles and matching

test("one bubble per event id, at the step of its first publication", () => {
  const view = graph.buildView([
    published(1, "a"),
    published(2, "b", { type: "booking.TripCreated" }),
    published(3, "a"),
  ]);

  assert.deepEqual(
    view.bubbles.map((bubble) => [bubble.id, bubble.type, bubble.step, bubble.row]),
    [
      ["a", "booking.TripRequested", 1, 0],
      ["b", "booking.TripCreated", 2, 1],
    ],
  );
});

test("a reception is matched by causationid alone", () => {
  // The carried event says otherwise in every attribute: only the causationid counts.
  const view = graph.buildView([
    published(1, "a"),
    published(2, "b"),
    received(3, "b", "BookingAgent", { id: "a", correlationid: "a", type: "booking.Other" }),
  ]);

  const [arrow] = consumeArrows(view);
  assert.equal(arrow.bubble, "b");
  assert.equal(arrow.receiver, "BookingAgent");
  assert.equal(consumeArrows(view).length, 1);
});

test("a reception arriving before its publication waits, and is drawn at the later step", () => {
  const before = graph.buildView([received(1, "a", "Planner")]);
  assert.equal(before.bubbles.length, 0);
  assert.equal(consumeArrows(before).length, 0);
  assert.equal(before.waiting.length, 1);

  const after = graph.buildView([received(1, "a", "Planner"), published(2, "a")]);
  const [arrow] = consumeArrows(after);
  assert.equal(arrow.step, 2);
  assert.equal(after.waiting.length, 0);
  assert.deepEqual(graph.frameAt(after, 1).arrows, []); // never an arrow without its bubble
});

test("a reception with no published entry waits for as long as it is held", () => {
  const view = graph.buildView([published(1, "a"), received(2, "elsewhere", "FrontDesk")]);

  assert.equal(view.waiting.length, 1);
  assert.deepEqual(names(view), ["CustomerChannelScript"]);
  assert.equal(view.cards.length, 2); // its card still shows it
});

// ---------------------------------------------------------------- marks

test("an event published again is a mark on its bubble, never a second bubble", () => {
  const view = graph.buildView([published(1, "a"), published(2, "b"), published(3, "a")]);

  assert.equal(view.bubbles.length, 2);
  assert.equal(publishArrows(view).length, 2);
  const [bubble] = view.bubbles;
  assert.equal(graph.markAt(bubble, 2), "");
  assert.equal(graph.markAt(bubble, 3), "×2");
  assert.deepEqual(
    graph.publicationsAt(bubble, 3).map((item) => item.step),
    [1, 3],
  );
});

test("an event published again under another source keeps one bubble and one publish arrow", () => {
  const view = graph.buildView([
    published(1, "a", { source: "CustomerChannelScript" }),
    published(2, "a", { source: "RedeliveryScript" }),
  ]);

  assert.equal(view.bubbles.length, 1);
  assert.deepEqual(
    publishArrows(view).map((arrow) => arrow.publisher),
    ["CustomerChannelScript"], // from the first publication's source
  );
  assert.equal(graph.markAt(view.bubbles[0], 2), "×2");
  assert.deepEqual(
    graph.publicationsAt(view.bubbles[0], 2).map((item) => item.entry.event.source),
    ["CustomerChannelScript", "RedeliveryScript"],
  );
  assert.deepEqual(names(view), ["CustomerChannelScript"]);
});

test("an event received again is a mark on its arrow, never a second arrow, across replicas", () => {
  const view = graph.buildView([
    published(1, "a"),
    received(2, "a", "BookingAgent", {}, "booking-agent-1"),
    received(3, "a", "BookingAgent", {}, "booking-agent-2"),
    received(4, "a", "BookingAgent", {}, "booking-agent-1"),
    received(5, "a", "Planner"),
  ]);

  const arrows = consumeArrows(view);
  assert.deepEqual(
    arrows.map((arrow) => arrow.receiver),
    ["BookingAgent", "Planner"],
  );
  const [arrow] = arrows;
  assert.equal(graph.markAt(arrow, 2), "");
  assert.equal(graph.markAt(arrow, 3), "×2");
  assert.equal(graph.markAt(arrow, 5), "×3");
  assert.deepEqual(
    graph.receptionsAt(arrow, 3).map((reception) => reception.entry.replica),
    ["booking-agent-1", "booking-agent-2"],
  );
});

test("the cards of a second publication and a second reception say so", () => {
  const view = graph.buildView([
    published(1, "a"),
    received(2, "a", "BookingAgent"),
    published(3, "a"),
    received(4, "a", "BookingAgent"),
  ]);

  assert.deepEqual(
    view.cards.map((card) => [card.entry.step, card.ordinal]),
    [
      [4, 2],
      [3, 2],
      [2, 1],
      [1, 1],
    ],
  );
});

// ---------------------------------------------------------------- components

test("one rectangle per name, and two for a client publishing and receiving under two names", () => {
  const view = graph.buildView([
    published(1, "a", { source: "IntegrationTests" }),
    received(2, "a", "IntegrationTests-1a2b3c4d", {}, "tests-1"),
    received(3, "a", "IntegrationTests-1a2b3c4d", {}, "tests-2"),
    published(4, "b", { source: "IntegrationTests" }),
  ]);

  assert.deepEqual(names(view), ["IntegrationTests", "IntegrationTests-1a2b3c4d"]);
  assert.deepEqual(
    view.components.map((component) => component.side),
    ["left", "right"],
  );
});

test("a component appears at the earliest step of an arrow touching it", () => {
  const view = graph.buildView([
    received(1, "a", "BookingAgent"), // waits for step 3
    published(2, "x", { source: "Planner" }),
    published(3, "a"),
    published(4, "b", { source: "BookingAgent" }),
  ]);

  assert.deepEqual(
    view.components.map((component) => [component.name, component.step]),
    [
      ["Planner", 2],
      ["CustomerChannelScript", 3],
      ["BookingAgent", 3],
    ],
  );
  assert.deepEqual(
    graph.frameAt(view, 2).components.map((component) => component.name),
    ["Planner"],
  );
});

test("component and bubble keys never collide", () => {
  const view = graph.buildView([published(1, "BookingAgent", { source: "BookingAgent" })]);

  assert.notEqual(view.components[0].key, view.bubbles[0].key);
});

// ---------------------------------------------------------------- steps and the slider

test("the slider runs from the first view step to the last", () => {
  const held = new graph.Held(3);
  for (let step = 1; step <= 5; step += 1) held.add(published(step, `e${step}`));

  const view = graph.buildView(held.entries);
  assert.deepEqual(
    view.items.map((item) => [item.entry.step, item.step]),
    [
      [3, 1],
      [4, 2],
      [5, 3],
    ],
  );
  assert.equal(view.minStep, 1);
  assert.equal(view.maxStep, 3);

  const slider = new graph.Slider();
  slider.bound(view);
  assert.equal(slider.value, 3);
});

test("the slider follows new entries at its maximum and stays on its entry where it is moved back", () => {
  const held = new graph.Held();
  const slider = new graph.Slider();
  const add = (step) => {
    held.add(published(step, `e${step}`));
    slider.bound(graph.buildView(held.entries));
  };
  for (let step = 1; step <= 5; step += 1) add(step);
  assert.equal(slider.value, 5);
  add(6);
  assert.equal(slider.value, 6);
  assert.equal(slider.anchor, null);

  slider.choose(3);
  add(7);
  assert.equal(slider.value, 3);
  assert.equal(slider.following, false);
  assert.equal(slider.anchor.step, 3);

  slider.choose(7);
  add(8);
  assert.equal(slider.value, 8);

  slider.choose(2);
  slider.follow(); // a reconnection or a new filter
  add(9);
  assert.equal(slider.value, 9);
  assert.equal(slider.anchor, null);
});

test("a chosen step hides every bubble, arrow, component, and mark of a later step", () => {
  const view = graph.buildView([
    published(1, "a"),
    received(2, "a", "BookingAgent"),
    published(3, "b", { source: "Planner" }),
    published(4, "a"),
  ]);

  const at2 = graph.frameAt(view, 2);
  assert.deepEqual(
    at2.bubbles.map(({ bubble, mark }) => [bubble.id, mark]),
    [["a", ""]],
  );
  assert.equal(at2.arrows.length, 2);
  assert.deepEqual(
    at2.components.map((component) => component.name),
    ["CustomerChannelScript", "BookingAgent"],
  );

  const at4 = graph.frameAt(view, 4);
  assert.deepEqual(
    at4.bubbles.map(({ bubble, mark }) => [bubble.id, mark]),
    [
      ["a", "×2"],
      ["b", ""],
    ],
  );
  assert.equal(at4.components.length, 3);
});

// ---------------------------------------------------------------- time order

test("a tab holds its entries in (at, step) order, each put at its place", () => {
  const held = new graph.Held();
  held.add(published(1, "a", {}, atSecond(10)));
  held.add(published(2, "b", {}, atSecond(30)));
  held.add(published(3, "c", {}, atSecond(20))); // late: lands in the middle
  held.add(published(4, "d", {}, atSecond(5))); // before every other
  held.add(published(5, "e", {}, atSecond(20))); // one time, two entries: by step

  assert.deepEqual(
    held.entries.map((entry) => entry.event.id),
    ["d", "a", "c", "e", "b"],
  );
  // Within one millisecond, the microseconds of `at` order the entries.
  const sameMillisecond = new graph.Held();
  sameMillisecond.add(published(1, "later", {}, "2026-08-16T10:15:00.000900Z"));
  sameMillisecond.add(published(2, "earlier", {}, "2026-08-16T10:15:00.000100Z"));
  assert.deepEqual(
    sameMillisecond.entries.map((entry) => entry.event.id),
    ["earlier", "later"],
  );
});

test("a full tab drops the entry of the oldest at, and an entry older than all is not kept", () => {
  const held = new graph.Held(3);
  held.add(published(1, "late", {}, atSecond(10)));
  held.add(published(2, "early", {}, atSecond(1)));
  held.add(published(3, "middle", {}, atSecond(5)));

  held.add(published(4, "newest", {}, atSecond(20)));
  assert.deepEqual(
    held.entries.map((entry) => entry.event.id),
    ["middle", "late", "newest"],
  );

  held.add(published(5, "too-old", {}, atSecond(2)));
  assert.deepEqual(
    held.entries.map((entry) => entry.event.id),
    ["middle", "late", "newest"],
  );
});

test("view steps run in time order, with a filter and without one", () => {
  const held = new graph.Held();
  // Arrival order is not time order: a replay reads each topic on its own.
  held.add(published(1, "b", { correlationid: "flow-1" }, atSecond(2)));
  held.add(published(2, "c", { correlationid: "flow-2" }, atSecond(3)));
  held.add(published(3, "a", { correlationid: "flow-1" }, atSecond(1)));
  held.add(received(4, "a", "Planner", { correlationid: "flow-1" }, "planner-1", atSecond(4)));

  const view = graph.buildView(held.entries);
  assert.deepEqual(
    view.items.map((item) => [item.entry.event.id, item.entry.step, item.step]),
    [
      ["a", 3, 1],
      ["b", 1, 2],
      ["c", 2, 3],
      ["a", 4, 4],
    ],
  );
  assert.deepEqual(
    view.bubbles.map((bubble) => [bubble.id, bubble.step, bubble.row]),
    [
      ["a", 1, 0],
      ["b", 2, 1],
      ["c", 3, 2],
    ],
  );
  assert.deepEqual(
    view.cards.map((card) => card.step),
    [4, 3, 2, 1],
  );
  assert.deepEqual(
    graph.frameAt(view, 1).bubbles.map(({ bubble }) => bubble.id),
    ["a"],
  );

  const filtered = graph.buildView(held.entries, [{ name: "correlationid", value: "flow-1" }]);
  assert.deepEqual(
    filtered.items.map((item) => [item.entry.event.id, item.entry.step, item.step]),
    [
      ["a", 3, 1],
      ["b", 1, 2],
      ["a", 4, 3],
    ],
  );
});

// A tab of published entries, one per `[id, second]`, its view, and a slider moved back to the
// entry `id`. `change` alters the tab, after which the slider is bound to the new view.
function anchoredOn(bound, entries, id) {
  const held = new graph.Held(bound);
  let step = 0;
  const add = (more) => {
    for (const [name, second] of more) held.add(published((step += 1), name, {}, atSecond(second)));
  };
  add(entries);
  const slider = new graph.Slider();
  let view = graph.buildView(held.entries);
  slider.bound(view);
  slider.choose(view.items.find((item) => item.entry.event.id === id).step);
  return {
    slider,
    change(more) {
      add(more);
      view = graph.buildView(held.entries);
      slider.bound(view);
    },
    shown: () => graph.frameAt(view, slider.value).bubbles.map(({ bubble }) => bubble.id),
  };
}

test("the slider is anchored on its entry: an entry inserted before it raises its value", () => {
  const tab = anchoredOn(5000, [["a", 1], ["c", 3], ["e", 5], ["f", 6]], "c");
  assert.equal(tab.slider.value, 2);
  assert.deepEqual(tab.shown(), ["a", "c"]);

  tab.change([["b", 2]]);
  assert.equal(tab.slider.value, 3);
  assert.equal(tab.slider.max, 5);
  assert.equal(tab.slider.following, false);
  assert.deepEqual(tab.shown(), ["a", "b", "c"]);

  // Two before it in one change: the value rises by both.
  tab.change([["a2", 1.5], ["a3", 1.7]]);
  assert.equal(tab.slider.value, 5);
  assert.deepEqual(tab.shown(), ["a", "a2", "a3", "b", "c"]);
});

test("the slider is anchored on its entry: an entry inserted after it changes the maximum alone", () => {
  const tab = anchoredOn(5000, [["a", 1], ["c", 3], ["e", 5]], "c");
  tab.change([["d", 4]]);
  assert.equal(tab.slider.value, 2);
  assert.equal(tab.slider.max, 4);
  assert.deepEqual(tab.shown(), ["a", "c"]);
});

test("the slider is anchored on its entry: an entry dropped before it lowers its value", () => {
  const tab = anchoredOn(4, [["a", 1], ["b", 2], ["c", 3], ["d", 4]], "c");
  assert.equal(tab.slider.value, 3);

  tab.change([["e", 5]]); // the tab is full: a, the oldest, is dropped
  assert.equal(tab.slider.value, 2);
  assert.equal(tab.slider.max, 4);
  assert.deepEqual(tab.shown(), ["b", "c"]);
});

test("the slider is anchored on its entry: a drop and an insertion before it in one change", () => {
  const tab = anchoredOn(5, [["a", 1], ["c", 3], ["d", 4], ["e", 5]], "d");
  assert.equal(tab.slider.value, 3);

  // b lands before d, and f fills the tab past its bound, so a is dropped: d keeps its place.
  tab.change([["b", 2], ["f", 6]]);
  assert.equal(tab.slider.value, 3);
  assert.deepEqual(tab.shown(), ["b", "c", "d"]);
});

test("the slider is anchored on its entry: every entry before it dropped", () => {
  const tab = anchoredOn(4, [["a", 1], ["b", 2], ["c", 3], ["d", 4]], "c");
  tab.change([["e", 5], ["f", 6]]);
  assert.equal(tab.slider.value, 1);
  assert.deepEqual(tab.shown(), ["c"]);
});

test("the slider is anchored on its entry: the entry itself dropped, the next one in time takes its place", () => {
  const tab = anchoredOn(3, [["a", 1], ["b", 2], ["c", 3]], "a");
  assert.equal(tab.slider.value, 1);

  tab.change([["d", 4]]);
  assert.equal(tab.slider.value, 1);
  assert.equal(tab.slider.anchor.event.id, "b");
  assert.deepEqual(tab.shown(), ["b"]);

  // Where no passing entry is ordered after the anchored one, the last view step is taken.
  const view = graph.buildView([published(1, "a", {}, atSecond(1)), published(2, "b", {}, atSecond(2))]);
  assert.equal(graph.anchoredStep(view, published(9, "gone", {}, atSecond(3))), 2);
  assert.equal(graph.anchoredStep(view, published(9, "gone", {}, atSecond(1.5))), 2);
  assert.equal(graph.anchoredStep(view, published(9, "gone", {}, atSecond(0))), 1);
});

test("an entry newly passing a filter moves the anchored slider, and the following slider takes the maximum", () => {
  const held = new graph.Held();
  held.add(published(1, "a", {}, atSecond(1)));
  held.add(received(2, "a", "Planner", {}, "replica-1", atSecond(2)));
  held.add(published(3, "b", {}, atSecond(3)));
  held.add(published(4, "c", {}, atSecond(5)));
  held.add(received(5, "c", "Planner", {}, "replica-1", atSecond(6)));
  const chips = [{ name: "receiver", value: "Planner" }];
  let view = graph.buildView(held.entries, chips);
  assert.deepEqual(view.items.map((item) => item.entry.step), [1, 2, 4, 5]);
  const slider = new graph.Slider();
  slider.bound(view);
  slider.choose(3); // a, its reception, and c

  // b's late reception makes b pass: its published entry and its reception join the frame.
  held.add(received(6, "b", "Planner", {}, "replica-1", atSecond(4)));
  view = graph.buildView(held.entries, chips);
  slider.bound(view);
  assert.equal(slider.value, 5);
  assert.deepEqual(
    graph.frameAt(view, slider.value).bubbles.map(({ bubble }) => bubble.id),
    ["a", "b", "c"],
  );

  const following = new graph.Slider();
  following.bound(graph.buildView(held.entries.slice(0, 4)));
  following.bound(graph.buildView(held.entries));
  assert.equal(following.value, 6);
});

test("a tab holds at most its bound of entries, its oldest dropped first", () => {
  const held = new graph.Held(5000);
  held.setBound(2);
  held.add(published(1, "a"));
  held.add(received(2, "a", "BookingAgent"));
  held.add(received(3, "a", "Planner"));

  assert.deepEqual(
    held.entries.map((entry) => entry.step),
    [2, 3],
  );
  // The dropped publication leaves its receptions waiting, never drawn.
  const view = graph.buildView(held.entries);
  assert.equal(view.bubbles.length, 0);
  assert.equal(view.waiting.length, 2);

  held.clear();
  assert.deepEqual(held.entries, []);
});

// ---------------------------------------------------------------- the kinds

// An entry of a kind the server never writes: neither published nor received.
const unknownKind = (step) => ({ ...published(step, "u"), kind: "deleted" });

test("an entry's kind is published or received, and any other kind is refused", () => {
  assert.equal(graph.kindOf(published(1, "a")), "published");
  assert.equal(graph.kindOf(received(2, "a", "Planner")), "received");
  assert.throws(() => graph.kindOf(unknownKind(3)), /unknown kind/);
  const { kind, ...kindless } = published(4, "b");
  assert.throws(() => graph.kindOf(kindless), /unknown kind/);
});

test("a tab refuses an entry of an unknown kind and keeps the entries it held", () => {
  const held = new graph.Held();
  held.add(published(1, "a"));
  assert.throws(() => held.add(unknownKind(2)), /unknown kind/);
  assert.deepEqual(
    held.entries.map((entry) => entry.step),
    [1],
  );
});

test("every reader of an entry's kind refuses an unknown kind", () => {
  const entries = [published(1, "a"), unknownKind(2)];
  assert.throws(() => graph.buildView(entries), /unknown kind/);
  assert.throws(() => graph.valueOf(unknownKind(3), "receiver"), /unknown kind/);
  assert.throws(
    () => graph.passing(entries, [{ name: "receiver", value: "Planner" }]),
    /unknown kind/,
  );
});

test("an arrow's line is named for its kind, and an arrow of an unknown kind is refused", () => {
  assert.equal(graph.linkTypeOf({ kind: "consume" }), "consumed");
  assert.equal(graph.linkTypeOf({ kind: "publish" }), "produced");
  assert.throws(() => graph.linkTypeOf({ kind: "forward" }), /unknown kind/);
  const view = graph.buildView([published(1, "a"), received(2, "a", "Planner")]);
  assert.deepEqual(
    view.arrows.map((arrow) => graph.linkTypeOf(arrow)),
    ["produced", "consumed"],
  );
});

// ---------------------------------------------------------------- the filter

test("chips combine: an entry passes when it matches every chip", () => {
  const entries = [
    published(1, "a", { correlationid: "flow-1", source: "CustomerChannelScript" }),
    published(2, "b", { correlationid: "flow-1", source: "BookingAgent" }),
    published(3, "c", { correlationid: "flow-2", source: "BookingAgent" }),
  ];
  const chips = graph.withChip(graph.withChip([], "correlationid", "flow-1"), "source", "BookingAgent");

  assert.deepEqual(
    graph.buildView(entries, chips).items.map((item) => item.entry.event.id),
    ["b"],
  );
  assert.equal(graph.buildView(entries, []).items.length, 3); // no chip, no filter
});

test("a received entry is judged by the carried event, and by its receiver", () => {
  const entries = [
    published(1, "a", { type: "planning.PlanRequested" }),
    received(2, "a", "Planner", { type: "planning.PlanRequested" }),
    published(3, "b", { type: "planning.PlanProposed", source: "Planner" }),
    received(4, "b", "BookingAgent", { type: "planning.PlanProposed", source: "Planner" }),
  ];

  const byType = graph.buildView(entries, [{ name: "type", value: "planning.PlanRequested" }]);
  assert.deepEqual(
    byType.items.map((item) => item.entry.step),
    [1, 2],
  );
  assert.equal(consumeArrows(byType).length, 1); // the bubble and every arrow from it

  // The report's own envelope is never judged: its source is the receiver.
  const bySource = graph.buildView(entries, [{ name: "source", value: "Planner" }]);
  assert.deepEqual(
    bySource.items.map((item) => item.entry.step),
    [3, 4],
  );

  // A receiver chip passes the receiver's receptions and the events received.
  const byReceiver = graph.buildView(entries, [{ name: "receiver", value: "Planner" }]);
  assert.deepEqual(
    byReceiver.items.map((item) => item.entry.step),
    [1, 2],
  );
});

test("a type value ending in .* matches every type of its context", () => {
  const entries = [
    published(1, "a", { type: "booking.TripRequested" }),
    published(2, "b", { type: "planning.PlanRequested" }),
    published(3, "c", { type: "booking.TripCreated" }),
    published(4, "d", { type: "bookings.Other" }),
  ];

  const view = graph.buildView(entries, [{ name: "type", value: "booking.*" }]);
  assert.deepEqual(
    view.items.map((item) => item.entry.event.id),
    ["a", "c"],
  );
  // Only the type takes the form: elsewhere a value matches exactly.
  assert.equal(graph.buildView(entries, [{ name: "source", value: "Customer.*" }]).items.length, 0);
});

test("an event with no correlationid takes its own id as its correlation", () => {
  const entries = [
    published(1, "request-1", { type: "planning.PlanRequested" }),
    received(2, "request-1", "Planner", { type: "planning.PlanRequested" }),
    published(3, "reply-1", { type: "planning.PlanProposed", causationid: "request-1" }),
  ];

  assert.equal(graph.correlationOf(entries[0].event), "request-1");
  const view = graph.buildView(entries, [{ name: "correlationid", value: "request-1" }]);
  assert.deepEqual(
    view.items.map((item) => item.entry.step),
    [1, 2],
  );
  // In Chapter 1 a request and its reply are therefore two correlations.
  assert.equal(graph.correlations(entries).length, 2);
});

test("the correlations are listed newest first by the at of their first entry, not by step", () => {
  // flow-1 begins later in time, though its first entry arrived first.
  const entries = [
    published(2, "b", { correlationid: "flow-2" }, atSecond(3)),
    published(1, "a", { correlationid: "flow-1" }, atSecond(5)),
    published(3, "c", { correlationid: "flow-2" }, atSecond(6)),
  ];

  assert.deepEqual(
    graph.correlations(entries).map((one) => one.id),
    ["flow-1", "flow-2"],
  );
  // Out of time order too, the first entry in time order counts.
  assert.deepEqual(
    graph.correlations([...entries].reverse()).map((one) => [one.id, one.at]),
    [
      ["flow-1", atSecond(5)],
      ["flow-2", atSecond(3)],
    ],
  );
});

test("the correlations are listed newest first, each labelled with its first entry", () => {
  const entries = [
    published(1, "a", { correlationid: "flow-1", time: "2026-08-16T10:15:02.120Z" }),
    published(2, "b", {
      correlationid: "flow-2",
      type: "planning.PlanRequested",
      time: "2026-08-16T11:00:07.000Z",
    }),
    published(3, "c", { correlationid: "flow-1", type: "booking.TripCreated" }),
    received(4, "d", "Planner", { time: "2026-08-16T12:30:00.000Z", type: "planning.PlanProposed" }),
  ];

  assert.deepEqual(
    graph.correlations(entries).map((one) => [one.id, one.label]),
    [
      ["d", "planning.PlanProposed · 12:30:00"],
      ["flow-2", "planning.PlanRequested · 11:00:07"],
      ["flow-1", "booking.TripRequested · 10:15:02"],
    ],
  );
});

test("the steps are numbered over the passing entries, so a workflow replays from its first", () => {
  const entries = [
    published(7, "a", { correlationid: "flow-1" }),
    published(8, "b", { correlationid: "flow-2" }),
    received(9, "b", "BookingAgent", { correlationid: "flow-2" }),
    published(10, "c", { correlationid: "flow-1" }),
  ];

  const view = graph.buildView(entries, [{ name: "correlationid", value: "flow-2" }]);
  assert.deepEqual(
    view.items.map((item) => [item.entry.step, item.step]),
    [
      [8, 1],
      [9, 2],
    ],
  );
  assert.equal(view.minStep, 1);
  assert.equal(view.maxStep, 2);
  assert.equal(view.bubbles[0].step, 1);
  assert.equal(consumeArrows(view)[0].step, 2);

  const unfiltered = graph.buildView(entries, []);
  assert.equal(unfiltered.minStep, 1); // with no filter too, the place among the entries
  assert.equal(unfiltered.maxStep, 4);
});

test("a receiver chip shows the events received by that receiver, with their bubbles and arrows", () => {
  const entries = [
    published(1, "a"),
    received(2, "a", "BookingAgent"),
    received(3, "a", "Planner"),
    published(4, "b", { source: "BookingAgent" }),
    received(5, "b", "Planner"),
    published(6, "c"),
    received(7, "c", "BookingAgent", {}, "booking-agent-2"),
  ];

  const view = graph.buildView(entries, [{ name: "receiver", value: "BookingAgent" }]);
  assert.deepEqual(
    view.items.map((item) => item.entry.step),
    [1, 2, 6, 7],
  );
  assert.deepEqual(
    view.bubbles.map((bubble) => bubble.id),
    ["a", "c"],
  );
  assert.deepEqual(
    consumeArrows(view).map((arrow) => [arrow.bubble, arrow.receiver]),
    [
      ["a", "BookingAgent"],
      ["c", "BookingAgent"],
    ],
  );
  assert.deepEqual(names(view), ["CustomerChannelScript", "BookingAgent"]);
  assert.equal(view.waiting.length, 0);
});

test("a receiver chip passes a published entry only through a reception passing the other chips", () => {
  const entries = [
    published(1, "a", { type: "planning.PlanRequested" }),
    received(2, "a", "BookingAgent", { type: "planning.PlanRequested" }),
    published(3, "b", { type: "booking.TripCreated" }),
    received(4, "b", "BookingAgent", { type: "booking.TripCreated" }),
  ];

  const view = graph.buildView(entries, [
    { name: "receiver", value: "BookingAgent" },
    { name: "type", value: "booking.*" },
  ]);
  assert.deepEqual(
    view.items.map((item) => item.entry.step),
    [3, 4],
  );
});

test("a passing reception waits for a bubble hidden by the filter", () => {
  // The carried event differs from the published one: only the reception passes.
  const entries = [
    published(1, "a", { subject: "as published" }),
    received(2, "a", "BookingAgent", { subject: "as received" }),
  ];

  const view = graph.buildView(entries, [{ name: "subject", value: "as received" }]);
  assert.equal(view.bubbles.length, 0); // its published entry fails the filter
  assert.equal(view.waiting.length, 1);
  assert.equal(view.cards.length, 1);
});

test("components appear only where an arrow of a passing entry touches them", () => {
  const entries = [
    published(1, "a", { correlationid: "flow-1", source: "CustomerChannelScript" }),
    received(2, "a", "BookingAgent", { correlationid: "flow-1" }),
    published(3, "b", { correlationid: "flow-2", source: "Planner" }),
  ];

  assert.deepEqual(names(graph.buildView(entries, [{ name: "correlationid", value: "flow-1" }])), [
    "CustomerChannelScript",
    "BookingAgent",
  ]);
});

test("a chip replaces a chip of its name, and the query holds one parameter per chip", () => {
  let chips = graph.chipsFromQuery([
    ["correlationid", "flow-1"],
    ["type", "booking.*"],
    ["correlationid", "flow-2"],
  ]);
  assert.deepEqual(chips, [
    { name: "correlationid", value: "flow-2" },
    { name: "type", value: "booking.*" },
  ]);

  chips = graph.withChip(chips, "type", "planning.*");
  assert.deepEqual(graph.queryOf(chips), [
    ["correlationid", "flow-2"],
    ["type", "planning.*"],
  ]);
  chips = graph.withoutChip(chips, "correlationid");
  assert.deepEqual(graph.queryOf(chips), [["type", "planning.*"]]);
  assert.equal(graph.chipValue(chips, "type"), "planning.*");
  assert.equal(graph.chipValue(chips, "receiver"), undefined);
});

test("every attribute is a chip's name, and data is not an attribute", () => {
  const entry = published(1, "a", { partitionkey: "trip-1", sequence: 3, data: { x: 1 } });

  const passes = (chips) => graph.passing([entry], chips).length === 1;
  assert.ok(passes([{ name: "partitionkey", value: "trip-1" }]));
  assert.ok(passes([{ name: "sequence", value: "3" }]));
  assert.ok(!passes([{ name: "data", value: "[object Object]" }]));
  assert.ok(!passes([{ name: "receiver", value: "anyone" }])); // no reception of it is held
  assert.deepEqual(
    graph.attributesOf(entry.event).map(([name]) => name),
    ["specversion", "id", "type", "source", "time", "partitionkey", "sequence"],
  );
});

test("times are shown in local time, to the millisecond on a card", () => {
  assert.equal(graph.localTime("2026-08-16T10:15:02.120000Z"), "2026-08-16 10:15:02.120");
  assert.equal(graph.clockTime("2026-08-16T10:15:02.120000Z"), "10:15:02");
  assert.equal(graph.localTime(undefined), "unknown time");
});

test("under a filter the shown bubbles take the slots from the top, in step order", () => {
  const entries = [
    published(1, "a", { correlationid: "flow-1" }),
    published(2, "b", { correlationid: "flow-2" }),
    published(3, "c", { correlationid: "flow-1" }),
    published(4, "d", { correlationid: "flow-2" }),
    published(5, "b", { correlationid: "flow-2" }), // published again: no new slot
  ];

  assert.deepEqual(
    graph.buildView(entries).bubbles.map((bubble) => [bubble.id, bubble.row]),
    [
      ["a", 0],
      ["b", 1],
      ["c", 2],
      ["d", 3],
    ],
  );
  assert.deepEqual(
    graph
      .buildView(entries, [{ name: "correlationid", value: "flow-2" }])
      .bubbles.map((bubble) => [bubble.id, bubble.row]),
    [
      ["b", 0],
      ["d", 1],
    ],
  );
  // A dropped entry moves the later bubbles up too.
  assert.deepEqual(
    graph.buildView(entries.slice(1)).bubbles.map((bubble) => [bubble.id, bubble.row]),
    [
      ["b", 0],
      ["c", 1],
      ["d", 2],
    ],
  );
});

test("a component's label is shortened to its budget, ending in an ellipsis", () => {
  assert.equal(graph.fitLabel("BookingAgent"), "BookingAgent");
  assert.equal(graph.fitLabel("IntegrationTests-82978455"), "IntegrationTests…");
  assert.equal(Array.from(graph.fitLabel("IntegrationTests-82978455")).length, graph.COMPONENT_LABEL_CHARS);
  assert.equal(graph.fitLabel("abcdef", 4), "abc…");
  assert.equal(graph.fitLabel("a".repeat(graph.COMPONENT_LABEL_CHARS)), "a".repeat(graph.COMPONENT_LABEL_CHARS));
});

// ---------------------------------------------------------------- the time filter, from

// An event of its own time, published at that time and received two seconds later.
function timed(step, id, time, attributes = {}) {
  const at = time.replace("Z", "000Z");
  return published(step, id, { time, ...attributes }, at);
}
function timedReception(step, id, time, receiver, attributes = {}) {
  const at = new Date(Date.parse(time) + 2000).toISOString().replace("Z", "000Z");
  return received(step, id, receiver, { time, ...attributes }, "replica-1", at);
}

test("from passes an entry whose event's time is at or after its value", () => {
  const entries = [
    timed(1, "before", "2026-12-14T09:30:04.999Z"),
    timed(2, "at", "2026-12-14T09:30:05.123Z"),
    timed(3, "after", "2026-12-14T09:30:06.000Z"),
  ];

  const view = graph.buildView(entries, [{ name: "from", value: "2026-12-14T09:30:05.123Z" }]);
  assert.deepEqual(
    view.items.map((item) => [item.entry.event.id, item.step]),
    [
      ["at", 1],
      ["after", 2],
    ],
  );
});

test("from judges a received entry by its carried event, so a bubble and its arrows pass together", () => {
  const entries = [
    timed(1, "a", "2026-12-14T09:30:04.000Z"),
    // Reported after the value, yet its event was published before it.
    timedReception(2, "a", "2026-12-14T09:30:04.000Z", "Planner"),
    timed(3, "b", "2026-12-14T09:30:06.000Z"),
    timedReception(4, "b", "2026-12-14T09:30:06.000Z", "Planner"),
  ];
  assert.ok(entries[1].at > "2026-12-14T09:30:05");

  const view = graph.buildView(entries, [{ name: "from", value: "2026-12-14T09:30:05.000Z" }]);
  assert.deepEqual(
    view.items.map((item) => [item.entry.kind, item.entry.event.id]),
    [
      ["published", "b"],
      ["received", "b"],
    ],
  );
  assert.deepEqual(
    view.bubbles.map((bubble) => bubble.id),
    ["b"],
  );
  assert.deepEqual(
    consumeArrows(view).map((arrow) => arrow.bubble),
    ["b"],
  );
  assert.equal(view.waiting.length, 0);
});

test("from judges an event with no readable time by the entry's at", () => {
  const untimed = (step, id, at, time) => {
    const entry = published(step, id, {}, at);
    if (time === undefined) delete entry.event.time;
    else entry.event.time = time;
    return entry;
  };
  const entries = [
    untimed(1, "early", "2026-12-14T09:30:01.000000Z"),
    untimed(2, "late", "2026-12-14T09:30:09.000000Z"),
    untimed(3, "unreadable", "2026-12-14T09:30:09.000000Z", "not a time"),
  ];

  const view = graph.buildView(entries, [{ name: "from", value: "2026-12-14T09:30:05.000Z" }]);
  assert.deepEqual(
    view.items.map((item) => item.entry.event.id),
    ["late", "unreadable"],
  );
});

test("from combines with correlationid and with receiver, as every chip does", () => {
  const entries = [
    timed(1, "a", "2026-12-14T09:30:01.000Z", { correlationid: "flow-1" }),
    timedReception(2, "a", "2026-12-14T09:30:01.000Z", "BookingAgent", { correlationid: "flow-1" }),
    timed(3, "b", "2026-12-14T09:30:06.000Z", { correlationid: "flow-1" }),
    timedReception(4, "b", "2026-12-14T09:30:06.000Z", "BookingAgent", { correlationid: "flow-1" }),
    timedReception(5, "b", "2026-12-14T09:30:06.000Z", "Planner", { correlationid: "flow-1" }),
    timed(6, "c", "2026-12-14T09:30:07.000Z", { correlationid: "flow-2" }),
    timedReception(7, "c", "2026-12-14T09:30:07.000Z", "BookingAgent", { correlationid: "flow-2" }),
  ];
  const from = { name: "from", value: "2026-12-14T09:30:05.000Z" };
  const ids = (chips) =>
    graph.buildView(entries, chips).items.map((item) => `${item.entry.kind} ${item.entry.event.id}`);

  assert.deepEqual(ids([from, { name: "correlationid", value: "flow-1" }]), [
    "published b",
    "received b",
    "received b",
  ]);
  assert.deepEqual(ids([from, { name: "receiver", value: "Planner" }]), ["published b", "received b"]);
  assert.deepEqual(ids([{ name: "receiver", value: "BookingAgent" }, from]), [
    "published b",
    "received b",
    "published c",
    "received c",
  ]);
});

test("the correlations list every workflow held, one hidden by from included", () => {
  const entries = [
    timed(1, "a", "2026-12-14T09:30:01.000Z", { correlationid: "flow-1" }),
    timed(2, "b", "2026-12-14T09:30:06.000Z", { correlationid: "flow-2" }),
  ];
  const chips = [{ name: "from", value: "2026-12-14T09:30:05.000Z" }];

  assert.deepEqual(
    graph.passing(entries, chips).map((entry) => entry.event.id),
    ["b"],
  );
  assert.deepEqual(
    graph.correlations(entries).map((one) => one.id),
    ["flow-2", "flow-1"],
  );
});

test("a from value that is not a readable instant is dropped from the query", () => {
  assert.ok(graph.isInstant("2026-12-14T09:30:05.123Z"));
  assert.ok(graph.isInstant("2026-12-14T10:30:05+01:00"));
  for (const unreadable of ["yesterday", "2026", "2026-12-14", "2026-12-14T25:00:00Z", "<b>x</b>", ""]) {
    assert.ok(!graph.isInstant(unreadable), unreadable);
  }

  assert.deepEqual(
    graph.chipsFromQuery([
      ["from", "not a time"],
      ["type", "booking.*"],
    ]),
    [{ name: "type", value: "booking.*" }],
  );
  assert.deepEqual(graph.chipsFromQuery([["from", "2026-12-14T09:30:05.123Z"]]), [
    { name: "from", value: "2026-12-14T09:30:05.123Z" },
  ]);
  // Read from a query, a correlationid keeps the from beside it.
  assert.deepEqual(
    graph.chipsFromQuery([
      ["from", "2026-12-14T09:30:05.123Z"],
      ["correlationid", "flow-1"],
    ]).map((chip) => chip.name),
    ["from", "correlationid"],
  );
});

test("a correlationid chip added by the reader removes from, and no other chip does", () => {
  const chips = [
    { name: "from", value: "2026-12-14T09:30:05.123Z" },
    { name: "type", value: "booking.*" },
  ];

  assert.deepEqual(graph.withChipAdded(chips, "correlationid", "flow-1"), [
    { name: "type", value: "booking.*" },
    { name: "correlationid", value: "flow-1" },
  ]);
  assert.deepEqual(graph.withChipAdded(chips, "source", "Planner"), [...chips, { name: "source", value: "Planner" }]);
});

test("start from now sets from to the moment given, replacing it, and keeps every other chip", () => {
  const now = new Date(Date.UTC(2026, 11, 14, 9, 45, 0, 250));
  const chips = [
    { name: "type", value: "booking.*" },
    { name: "from", value: "2026-12-14T09:30:05.123Z" },
    { name: "receiver", value: "Planner" },
  ];

  assert.deepEqual(graph.withStartFromNow(chips, now), [
    { name: "type", value: "booking.*" },
    { name: "from", value: "2026-12-14T09:45:00.250Z" },
    { name: "receiver", value: "Planner" },
  ]);
  assert.deepEqual(graph.withStartFromNow([], now), [{ name: "from", value: "2026-12-14T09:45:00.250Z" }]);
  assert.ok(graph.isInstant(graph.fromNow(now)));
});

test("a from value is shown in local time to the second, with its date on another day", () => {
  const now = new Date(Date.UTC(2026, 11, 14, 18, 0, 0));
  assert.equal(graph.fromLabel("2026-12-14T09:30:05.123Z", now), "09:30:05");
  assert.equal(graph.fromLabel("2026-12-13T09:30:05.123Z", now), "2026-12-13 09:30:05");
});

// Run in another time zone, then back to UTC: Node reads `TZ` again at each change.
function inZone(zone, run) {
  process.env.TZ = zone;
  try {
    run();
  } finally {
    process.env.TZ = "UTC";
  }
}

test("a from value on another day is shown with its date by the local calendar, not by UTC", () => {
  inZone("Pacific/Auckland", () => {
    const now = new Date(Date.UTC(2026, 11, 14, 18, 0, 0)); // 2026-12-15 07:00 in Auckland
    // The same UTC date as now, a day earlier in Auckland.
    assert.equal(graph.fromLabel("2026-12-14T09:30:05.123Z", now), "2026-12-14 22:30:05");
    // The same day as now in Auckland, though not by UTC.
    assert.equal(graph.fromLabel("2026-12-14T15:30:05.123Z", now), "04:30:05");
  });
  inZone("America/Los_Angeles", () => {
    const now = new Date(Date.UTC(2026, 11, 15, 3, 0, 0)); // 2026-12-14 19:00 in Los Angeles
    assert.equal(graph.fromLabel("2026-12-14T20:00:00.000Z", now), "12:00:00");
    assert.equal(graph.fromLabel("2026-12-15T09:00:00.000Z", now), "2026-12-15 01:00:00");
  });
});

test("a time with no offset is UTC on the page, as on the server, in any time zone", () => {
  inZone("Asia/Kolkata", () => {
    const untimed = published(1, "a", { time: "2026-12-14T09:30:05.123456" }, "2026-12-14T09:30:05.123456Z");
    assert.equal(graph.eventInstantOf(untimed), Date.UTC(2026, 11, 14, 9, 30, 5, 123));
    assert.equal(graph.parseInstant("2026-12-14T09:30"), Date.UTC(2026, 11, 14, 9, 30));
    assert.equal(graph.localTime("2026-12-14T09:30:05.123456"), "2026-12-14 15:00:05.123");

    const passes = (from) => graph.passing([untimed], [{ name: "from", value: from }]).length === 1;
    assert.ok(passes("2026-12-14T09:30:05.123Z"));
    assert.ok(!passes("2026-12-14T09:30:05.124Z"));
  });
});

test("a from value read from a query is cut to the millisecond, and comparisons are to the millisecond", () => {
  assert.ok(graph.isInstant("2026-12-14T09:30:05.123456Z"));
  assert.ok(graph.isInstant("2026-12-14T11:30:05.123999+02:00"));
  assert.deepEqual(graph.chipsFromQuery([["from", "2026-12-14T09:30:05.123456Z"]]), [
    { name: "from", value: "2026-12-14T09:30:05.123Z" },
  ]);
  // An offset is read, and the value held in UTC; the fraction is cut, never rounded.
  assert.deepEqual(graph.chipsFromQuery([["from", "2026-12-14T11:30:05.123999+02:00"]]), [
    { name: "from", value: "2026-12-14T09:30:05.123Z" },
  ]);
  assert.deepEqual(graph.queryOf(graph.chipsFromQuery([["from", "2026-12-14T11:30:05+02:00"]])), [
    ["from", "2026-12-14T09:30:05.000Z"],
  ]);

  const at = (id, time) => timed(1, id, time);
  const entries = [
    at("earlier", "2026-12-14T09:30:05.122999Z"),
    at("same", "2026-12-14T09:30:05.123000Z"),
    at("later", "2026-12-14T09:30:05.123999Z"),
  ];
  const passingIds = (value) =>
    graph.passing(entries, [{ name: "from", value }]).map((entry) => entry.event.id);
  assert.deepEqual(passingIds("2026-12-14T09:30:05.123Z"), ["same", "later"]);
  // A value finer than the millisecond is judged at its millisecond: `later` and `same` alike.
  assert.deepEqual(passingIds("2026-12-14T09:30:05.123999Z"), ["same", "later"]);
  assert.deepEqual(passingIds("2026-12-14T11:30:05.123456+02:00"), ["same", "later"]);
});

test("the clock offset is the server's now less the browser's clock, and 0 where now is unreadable", () => {
  const browser = Date.UTC(2026, 11, 14, 9, 45, 0, 250);
  assert.equal(graph.clockOffset("2026-12-14T08:45:00.250000Z", browser), -3600000);
  assert.equal(graph.clockOffset("2026-12-14T09:45:01.250999Z", browser), 1000);
  assert.equal(graph.clockOffset(undefined, browser), 0);
  assert.equal(graph.clockOffset("not a time", browser), 0);
});
