// Modified from GoogleCloudPlatform/eventarc-samples (eventarc-agentic-workflows/services/log_events, Apache License 2.0) for this repository.
//
// The page's logic: entries go in; components, bubbles, arrows, steps, and marks come out.
// A plain ES module with no DOM and no D3, tested with Node alone (page_tests/graph.test.mjs).
// The drawing is in draw.js.
//
// An entry is one of the server's two kinds:
//   published: { step, at, kind: "published", event }
//   received:  { step, at, kind: "received", event, causationid, receiver, replica, report: { id, time } }
// `step` is the server's arrival number, and `at` the entry's time in ISO 8601 UTC: the
// event's `time` for a published entry, the report's for a received one. Entries are ordered
// by `(at, step)`, never by arrival, since a replay reads each topic on its own.

export const DEFAULT_BOUND = 5000;

/** The kind of an entry of a published event. */
export const PUBLISHED = "published";
/** The kind of an entry of a received event. */
export const RECEIVED = "received";
const ENTRY_KINDS = new Set([PUBLISHED, RECEIVED]);

/**
 * An entry's kind, one of the two the server writes. Any other kind is refused with an error,
 * so a reader of the kind names both and never takes an unknown kind for one of them.
 */
export function kindOf(entry) {
  const kind = entry ? entry.kind : undefined;
  if (!ENTRY_KINDS.has(kind)) throw new Error(`an entry of an unknown kind: ${String(kind)}`);
  return kind;
}

// The most characters of a component's drawn label where the page cannot measure its text.
export const COMPONENT_LABEL_CHARS = 17;

// ---------------------------------------------------------------------------------------
// The tab's entries, bounded as the server's history is
// ---------------------------------------------------------------------------------------

// An ISO 8601 date and time with no offset.
const NO_OFFSET = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/;

/**
 * A time in milliseconds, or NaN where it is unreadable. A fraction finer than the
 * millisecond is cut, never rounded, so times compare to the millisecond. A date and time
 * with no offset is UTC, as the server reads it, never the browser's local time.
 */
export function parseInstant(text) {
  if (typeof text !== "string" || text === "") return NaN;
  const cut = text.replace(/(\.\d{3})\d+/, "$1");
  return Date.parse(NO_OFFSET.test(cut) ? `${cut}Z` : cut);
}

/** An entry's time in milliseconds, its `at`; an entry with no readable `at` sorts last. */
export function instantOf(entry) {
  const instant = parseInstant(entry && entry.at);
  return Number.isNaN(instant) ? Infinity : instant;
}

/**
 * The order of entries: by `at`, then by step. `at` is compared as text where both times fall
 * in one millisecond, since every `at` of the server has one form, to the microsecond.
 */
export function compareEntries(one, other) {
  const byInstant = instantOf(one) - instantOf(other);
  if (byInstant !== 0 && !Number.isNaN(byInstant)) return byInstant;
  const oneAt = String(one.at);
  const otherAt = String(other.at);
  if (oneAt !== otherAt) return oneAt < otherAt ? -1 : 1;
  return Number(one.step) - Number(other.step);
}

/**
 * The entries held by one tab, in `(at, step)` order, at most `bound` of them: the entry of
 * the oldest `at` is dropped first. A live entry is put at its place in that order, so an
 * entry arriving late lands among the earlier ones.
 */
export class Held {
  constructor(bound = DEFAULT_BOUND) {
    this.bound = bound;
    this.entries = [];
  }

  setBound(bound) {
    if (Number.isInteger(bound) && bound > 0) this.bound = bound;
    this.#trim();
  }

  add(entry) {
    kindOf(entry); // an entry of an unknown kind is refused before it is held
    // The first place whose entry comes after this one, by binary search.
    let low = 0;
    let high = this.entries.length;
    while (low < high) {
      const middle = (low + high) >>> 1;
      if (compareEntries(this.entries[middle], entry) <= 0) low = middle + 1;
      else high = middle;
    }
    this.entries.splice(low, 0, entry);
    this.#trim();
  }

  clear() {
    this.entries = [];
  }

  #trim() {
    if (this.entries.length > this.bound) {
      this.entries.splice(0, this.entries.length - this.bound);
    }
  }
}

// ---------------------------------------------------------------------------------------
// Times, in local time as in the sample
// ---------------------------------------------------------------------------------------

const pad = (number, places = 2) => String(number).padStart(places, "0");

function dateOf(text) {
  const instant = parseInstant(text);
  return Number.isNaN(instant) ? null : new Date(instant);
}

/** `YYYY-MM-DD HH:MM:SS.mmm`, local time to the millisecond, as the sample's log cards show it. */
export function localTime(text) {
  const date = dateOf(text);
  if (date === null) return "unknown time";
  const day = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  const clock = `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
  return `${day} ${clock}.${pad(date.getMilliseconds(), 3)}`;
}

/** `HH:MM:SS`, local time, for the correlation switch's labels. */
export function clockTime(text) {
  const date = dateOf(text);
  if (date === null) return "unknown time";
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

/**
 * The `from` chip's value as shown: local time to the second, after the local date where the
 * value falls on a day other than the day of `now`.
 */
export function fromLabel(text, now = new Date()) {
  const date = dateOf(text);
  if (date === null) return String(text);
  const day = `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  const today = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  return day === today ? clockTime(text) : `${day} ${clockTime(text)}`;
}

/**
 * A label shortened to at most `limit` characters, ending in an ellipsis where shortened,
 * so a component's name fits its rectangle. The full name is shown elsewhere.
 */
export function fitLabel(text, limit = COMPONENT_LABEL_CHARS) {
  const characters = Array.from(String(text));
  if (characters.length <= limit) return characters.join("");
  return `${characters.slice(0, Math.max(limit - 1, 0)).join("")}…`;
}

// ---------------------------------------------------------------------------------------
// Attributes, correlations, and the filter
// ---------------------------------------------------------------------------------------

/** The name of the time filter's chip: "start from". No CloudEvents core attribute has it. */
export const FROM = "from";

// An ISO 8601 instant: a date, a time, and `Z` or an offset.
const INSTANT = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})$/;

/** Whether a value is a readable instant, as a `from` chip's value must be. */
export function isInstant(value) {
  return typeof value === "string" && INSTANT.test(value) && !Number.isNaN(parseInstant(value));
}

/**
 * A `from` value read from a query, as the chip and the URL hold it: the same instant in
 * ISO 8601 UTC, cut to the millisecond (`2026-12-14T11:30:05.123456+02:00` is held as
 * `2026-12-14T09:30:05.123Z`).
 */
export function fromValue(value) {
  return new Date(parseInstant(value)).toISOString();
}

/** The value of a `from` chip for this moment: ISO 8601 UTC, to the millisecond. */
export function fromNow(now = new Date()) {
  return now.toISOString();
}

/**
 * The server's clock less the browser's, in milliseconds: the `now` of the stream's `bound`
 * message less the browser's clock on its receipt. It is 0 where `now` is not readable.
 * "Now" on the page is the browser's clock plus this difference, since event times come
 * from the containers' clocks, and a browser's clock can run ahead of them or behind.
 */
export function clockOffset(serverNow, browserNow) {
  const server = parseInstant(serverNow);
  return Number.isNaN(server) ? 0 : server - browserNow;
}

/**
 * The time judged by a `from` chip: the entry's event's `time`, the carried event's for a
 * received entry, so a bubble and its arrows pass together. An event with no readable `time`
 * is judged by the entry's `at`.
 */
export function eventInstantOf(entry) {
  const time = parseInstant(eventOf(entry).time);
  return Number.isNaN(time) ? parseInstant(entry && entry.at) : time;
}

function contextOf(type) {
  return String(type).split(".")[0];
}

function eventOf(entry) {
  const event = entry && entry.event;
  return event !== null && typeof event === "object" ? event : {};
}

/** An event's correlation: its `correlationid`, or its own `id` where it carries none. */
export function correlationOf(event) {
  const correlation = event ? event.correlationid : undefined;
  if (correlation === undefined || correlation === null) return String(event ? event.id : "");
  return String(correlation);
}

/** Every attribute of an event, core or extension, as `[name, value]` pairs: all but `data`. */
export function attributesOf(event) {
  return Object.entries(event || {}).filter(
    ([name, value]) => name !== "data" && value !== null && typeof value !== "object",
  );
}

/**
 * The value judged by a chip of this name. A received entry is judged by its carried event,
 * the event as received; only `receiver` is read from the report.
 */
export function valueOf(entry, name) {
  if (name === "receiver") {
    return kindOf(entry) === RECEIVED ? String(entry.receiver) : undefined;
  }
  const event = eventOf(entry);
  if (name === "correlationid") return correlationOf(event);
  if (name === "data") return undefined;
  const value = event[name];
  if (value === undefined || value === null || typeof value === "object") return undefined;
  return String(value);
}

/**
 * Whether an entry matches one chip. A `type` value ending in `.*` matches its whole context.
 * A `receiver` chip is matched by a received entry alone. A `from` chip is matched by an
 * entry whose event's time is at or after its value, both to the millisecond.
 */
export function matchesChip(entry, chip) {
  if (chip.name === FROM) return eventInstantOf(entry) >= parseInstant(chip.value);
  const value = valueOf(entry, chip.name);
  if (value === undefined) return false;
  if (chip.name === "type" && chip.value.endsWith(".*")) {
    return contextOf(value) === chip.value.slice(0, -2);
  }
  return value === chip.value;
}

/**
 * The entries passing the filter, in their order. No chip means no filter.
 *
 * Every chip but `receiver` judges an entry's event, `from` included. A `receiver` chip applies to received
 * entries only: a received entry passes when its event passes the other chips and its
 * receiver matches, and a published entry passes when its event passes the other chips and
 * at least one passing received entry is a reception of it. So `receiver = BookingAgent`
 * shows the events received by the Booking agent, with their bubbles and their arrows to it.
 */
export function passing(entries, chips) {
  const receiver = chips.find((chip) => chip.name === "receiver");
  const others = chips.filter((chip) => chip.name !== "receiver");
  const eventPasses = (entry) => others.every((chip) => matchesChip(entry, chip));
  if (receiver === undefined) return entries.filter(eventPasses);

  const receptionPasses = (entry) =>
    kindOf(entry) === RECEIVED && eventPasses(entry) && matchesChip(entry, receiver);
  const received = new Set(
    entries.filter(receptionPasses).map((entry) => String(entry.causationid)),
  );
  return entries.filter((entry) =>
    kindOf(entry) === RECEIVED
      ? receptionPasses(entry)
      : eventPasses(entry) && received.has(String(eventOf(entry).id)),
  );
}

/**
 * The chips of a query, one per parameter; a later parameter of one name replaces an earlier.
 * A `from` value that is not a readable instant is dropped, and a readable one is cut to the
 * millisecond (`fromValue`).
 */
export function chipsFromQuery(pairs) {
  let chips = [];
  for (const [name, value] of pairs) {
    if (name === "") continue;
    if (name !== FROM) chips = withChip(chips, name, value);
    else if (isInstant(value)) chips = withChip(chips, name, fromValue(value));
  }
  return chips;
}

/** The query of the chips, one `[name, value]` parameter per chip. */
export function queryOf(chips) {
  return chips.map((chip) => [chip.name, chip.value]);
}

/** The chips with `name = value` added, replacing a chip of the same name in its place. */
export function withChip(chips, name, value) {
  const chip = { name: String(name), value: String(value) };
  const at = chips.findIndex((held) => held.name === chip.name);
  if (at === -1) return [...chips, chip];
  return chips.map((held, index) => (index === at ? chip : held));
}

/**
 * The chips with `name = value` added by the reader: a click on a value, or a choice in the
 * correlation switch. A `correlationid` chip removes the `from` chip, so a workflow chosen is
 * shown whole, even one begun before the time filter.
 */
export function withChipAdded(chips, name, value) {
  const added = withChip(chips, name, value);
  return String(name) === "correlationid" ? withoutChip(added, FROM) : added;
}

/** The chips with the `from` chip set to this moment, replacing any, and every other kept. */
export function withStartFromNow(chips, now = new Date()) {
  return withChip(chips, FROM, fromNow(now));
}

/** The chips less the one of this name. */
export function withoutChip(chips, name) {
  return chips.filter((chip) => chip.name !== name);
}

/** The chip's value, or undefined where no chip has this name. */
export function chipValue(chips, name) {
  const chip = chips.find((held) => held.name === name);
  return chip ? chip.value : undefined;
}

/**
 * Each correlation held, newest first: by the `at` of its first entry in time order. Each is
 * labelled with the type and the local time of that entry, never with its id alone. The
 * filter is not applied: every correlation held is listed, one hidden by the chips included.
 */
export function correlations(entries) {
  const first = new Map();
  for (const entry of entries) {
    const id = correlationOf(eventOf(entry));
    const held = first.get(id);
    if (held === undefined || compareEntries(entry, held) < 0) first.set(id, entry);
  }
  return [...first.entries()]
    .sort(([, one], [, other]) => compareEntries(other, one))
    .map(([id, entry]) => {
      const event = eventOf(entry);
      const time = event.time !== undefined ? event.time : entry.report && entry.report.time;
      const type = event.type !== undefined ? String(event.type) : "unknown type";
      return { id, at: entry.at, type, time, label: `${type} · ${clockTime(time)}` };
    });
}

// ---------------------------------------------------------------------------------------
// The graph
// ---------------------------------------------------------------------------------------

// The line drawn for each kind of arrow: a consume arrow's line is consumed, a publish
// arrow's produced.
const LINK_TYPES = new Map([
  ["consume", "consumed"],
  ["publish", "produced"],
]);

/** The line drawn for an arrow, by its kind. An arrow of any other kind is refused. */
export function linkTypeOf(arrow) {
  const kind = arrow ? arrow.kind : undefined;
  if (!LINK_TYPES.has(kind)) throw new Error(`an arrow of an unknown kind: ${String(kind)}`);
  return LINK_TYPES.get(kind);
}

/** The key of a component's rectangle, apart from every bubble's. */
export const componentKey = (name) => `component ${name}`;
/** The key of an event's bubble, apart from every component's. */
export const bubbleKey = (id) => `event ${id}`;

/**
 * The page's whole model, built from the held entries, in `(at, step)` order, and the filter.
 *
 * Every step here is a view step: the entry's place among the passing entries in that order,
 * from 1, with a filter or without one, so the steps run in time order and a filtered
 * workflow replays from its first step. The server's step stays on the entry
 * (`item.entry.step`). The slider, the bubbles' rows, the log cards, and `frameAt` all follow
 * the view step.
 */
export function buildView(entries, chips = []) {
  const items = passing(entries, chips).map((entry, index) => ({ entry, step: index + 1 }));

  const bubbles = new Map();
  const arrows = new Map();
  const waiting = new Map();
  const touches = new Map(); // component name -> earliest step of an arrow touching it

  const touch = (name, step) => {
    if (!touches.has(name) || touches.get(name) > step) touches.set(name, step);
  };

  const receive = (bubble, item, step) => {
    const receiver = String(item.entry.receiver);
    const key = JSON.stringify(["consume", bubble.id, receiver]);
    let arrow = arrows.get(key);
    if (arrow === undefined) {
      arrow = {
        key,
        kind: "consume",
        bubble: bubble.id,
        receiver,
        source: bubble.key,
        target: componentKey(receiver),
        step,
        receptions: [],
      };
      arrows.set(key, arrow);
      touch(receiver, step);
    }
    arrow.receptions.push({ ...item, shown: step });
  };

  for (const item of items) {
    const { entry } = item;
    const event = eventOf(entry);
    const kind = kindOf(entry);
    if (kind === PUBLISHED) {
      const id = String(event.id);
      const source = event.source !== undefined ? String(event.source) : "unknown source";
      let bubble = bubbles.get(id);
      if (bubble === undefined) {
        bubble = {
          key: bubbleKey(id),
          id,
          type: event.type !== undefined ? String(event.type) : "unknown type",
          step: item.step,
          // Its slot down the bus column: its place among the bubbles of the passing entries,
          // in view step order, from 0 at the top.
          row: bubbles.size,
          publications: [],
        };
        bubbles.set(id, bubble);
      }
      bubble.publications.push(item);
      // One publish arrow per bubble, from its first publication's source.
      const key = JSON.stringify(["publish", id]);
      if (!arrows.has(key)) {
        arrows.set(key, {
          key,
          kind: "publish",
          bubble: id,
          publisher: source,
          source: componentKey(source),
          target: bubble.key,
          step: item.step,
        });
        touch(source, item.step);
      }
      // Receptions waiting for this publication are drawn now, at its step.
      for (const pending of waiting.get(id) || []) receive(bubble, pending, item.step);
      waiting.delete(id);
    } else {
      // A received entry: `kindOf` has refused every other kind.
      const id = String(entry.causationid);
      const bubble = bubbles.get(id);
      if (bubble === undefined) {
        if (!waiting.has(id)) waiting.set(id, []);
        waiting.get(id).push(item);
      } else {
        receive(bubble, item, Math.max(item.step, bubble.step));
      }
    }
  }

  const components = [...touches.entries()]
    .map(([name, step], order) => ({ name, step, order }))
    .sort((one, other) => one.step - other.step || one.order - other.order)
    .map((component, index) => ({
      key: componentKey(component.name),
      name: component.name,
      step: component.step,
      index,
      side: index % 2 === 0 ? "left" : "right",
    }));

  const steps = items.map((item) => item.step);
  const repeats = repetitions(items);
  return {
    items,
    components,
    bubbles: [...bubbles.values()],
    arrows: [...arrows.values()],
    waiting: [...waiting.values()].flat(),
    minStep: steps.length ? steps[0] : 0,
    maxStep: steps.length ? steps[steps.length - 1] : 0,
    cards: items
      .map((item) => ({ ...item, ordinal: repeats.get(item) }))
      .reverse(),
  };
}

/** Each item's ordinal among the publications of its event, or the receptions of its arrow. */
function repetitions(items) {
  const counts = new Map();
  const ordinals = new Map();
  for (const item of items) {
    const { entry } = item;
    const key =
      kindOf(entry) === RECEIVED
        ? JSON.stringify(["received", String(entry.causationid), String(entry.receiver)])
        : JSON.stringify(["published", String(eventOf(entry).id)]);
    const count = (counts.get(key) || 0) + 1;
    counts.set(key, count);
    ordinals.set(item, count);
  }
  return ordinals;
}

/** Whether a component, bubble, arrow, or item of this step shows at the chosen step. */
export function shownAt(thing, step) {
  return thing.step <= step;
}

/** The publications of a bubble shown at the chosen step, in step order. */
export function publicationsAt(bubble, step) {
  return bubble.publications.filter((item) => item.step <= step);
}

/** The receptions on a consume arrow shown at the chosen step, in step order. */
export function receptionsAt(arrow, step) {
  return arrow.receptions.filter((reception) => reception.shown <= step);
}

/** A bubble's or an arrow's mark at the chosen step: `×2`, `×3`, and so on, or "" for none. */
export function markAt(thing, step) {
  const count =
    thing.publications !== undefined
      ? publicationsAt(thing, step).length
      : thing.receptions !== undefined
        ? receptionsAt(thing, step).length
        : 0;
  return count >= 2 ? `×${count}` : "";
}

/** Everything shown at the chosen step, with each bubble's and arrow's mark. */
export function frameAt(view, step) {
  return {
    components: view.components.filter((component) => shownAt(component, step)),
    bubbles: view.bubbles
      .filter((bubble) => shownAt(bubble, step))
      .map((bubble) => ({ bubble, mark: markAt(bubble, step) })),
    arrows: view.arrows
      .filter((arrow) => shownAt(arrow, step))
      .map((arrow) => ({ arrow, mark: markAt(arrow, step) })),
  };
}

// ---------------------------------------------------------------------------------------
// The slider
// ---------------------------------------------------------------------------------------

/**
 * The view step of an anchored entry: its place among the view's passing entries, found by
 * its key, the server's step. Where it no longer passes (dropped from the tab), the place of
 * the first passing entry ordered after it; where none is, the last view step.
 */
export function anchoredStep(view, anchor) {
  const kept = view.items.find((item) => Number(item.entry.step) === Number(anchor.step));
  if (kept !== undefined) return kept.step;
  const after = view.items.find((item) => compareEntries(item.entry, anchor) > 0);
  return after !== undefined ? after.step : view.maxStep;
}

/**
 * The step slider: from the first view step to the last. While it sits at the last, it
 * follows new entries. Moved back, it keeps its frame: it is anchored on the entry at its
 * value, and after any change to the view (entries inserted, dropped, or both) its value is
 * that entry's new place (`anchoredStep`), so the frame ends on the same entry as before.
 */
export class Slider {
  constructor() {
    this.min = 0;
    this.max = 0;
    this.value = 0;
    this.following = true;
    this.anchor = null; // the entry at the value, while not following
    this.items = [];
  }

  /** New bounds and value, from a new view of the same filter. */
  bound(view) {
    this.min = view.minStep;
    this.max = view.maxStep;
    this.items = view.items;
    if (this.following) this.value = this.max;
    else if (this.anchor !== null) this.value = anchoredStep(view, this.anchor);
    this.value = Math.min(Math.max(this.value, this.min), this.max);
    this.#anchorAtValue();
  }

  /** A step chosen by the reader. */
  choose(value) {
    this.value = Math.min(Math.max(Number(value), this.min), this.max);
    this.following = this.value >= this.max;
    this.#anchorAtValue();
  }

  /** Back to the latest step, following new entries: after a reconnection or a new filter. */
  follow() {
    this.following = true;
    this.value = this.max;
    this.anchor = null;
  }

  #anchorAtValue() {
    const item = this.following ? undefined : this.items[this.value - 1];
    this.anchor = item !== undefined ? item.entry : null;
  }
}
