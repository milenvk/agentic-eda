// Modified from GoogleCloudPlatform/eventarc-samples (eventarc-agentic-workflows/services/log_events, Apache License 2.0) for this repository.
//
// The page's D3 and DOM work only: it opens the stream, feeds the entries to graph.js, and
// draws its output. Event content reaches the DOM only as text (textContent,
// createTextNode, or D3's .text()), never as markup and never as an attribute's value, with
// one exception: the `from` chip's `title`, set as a property and only ever a readable
// instant (graph.js's `fromValue` or `fromNow`).

import * as graph from "./graph.js";

const EVENT_SPACING = 80; // vertical spacing between bubbles
const BUS_PADDING = 40; // padding for the bus's height and margins
const BUS_WIDTH = 200;
const BUS_TOP = 20; // the fixed top edge of the bus
const COMPONENT_LABEL_WIDTH = 124; // pixels: a 140 px rectangle less its padding
const REDRAW_DELAY = 50; // milliseconds: entries arriving together are drawn together

/** A bubble's slot: its y down the bus column, from its row (graph.js's `bubble.row`). */
export const bubbleY = (row) => BUS_TOP + 60 + row * EVENT_SPACING;

/**
 * Start the page in a window: the stream, the views, the graph, the log list, and the filter.
 * Returns a handle with `redraw()`, which draws any pending entries at once.
 */
export function start(win) {
  const doc = win.document;
  const d3 = win.d3;

  // State
  const held = new graph.Held(graph.DEFAULT_BOUND);
  const slider = new graph.Slider();
  // A query naming chips opens with exactly those chips. A query naming none opens on the
  // events from the moment of opening: a `from` chip of the server's instant, set when the
  // stream's `bound` message brings it. Until then the page has no chip, and a chip set by
  // the reader in that time stands in place of the opening one.
  let chips = graph.chipsFromQuery(new win.URLSearchParams(win.location.search));
  let opening = chips.length === 0;
  // The server's clock less the browser's, from the `bound` message: "now" on the page is the
  // server's, since event times come from the containers' clocks.
  let clockOffset = 0;
  const now = () => new Date(Date.now() + clockOffset);
  let view = graph.buildView([], chips);
  let pending = null;
  let shownCards = new Map(); // entry -> { element, ordinal }, for the cards in the feed
  let cardChips = null; // the chips of the cards in the feed
  let listedCorrelations = null;

  // View switcher
  const graphPane = doc.getElementById("graph-pane");
  const logPane = doc.getElementById("log-pane");
  const divider = doc.getElementById("divider");
  const viewButtons = {
    split: doc.getElementById("btn-split"),
    graph: doc.getElementById("btn-graph"),
    logs: doc.getElementById("btn-logs"),
  };

  function switchView(viewMode) {
    Object.values(viewButtons).forEach((button) => button.classList.remove("active"));
    viewButtons[viewMode].classList.add("active");

    if (viewMode === "split") {
      graphPane.style.display = "flex";
      logPane.style.display = "flex";
      divider.style.display = "block";
      logPane.style.width = "450px";
    } else if (viewMode === "graph") {
      graphPane.style.display = "flex";
      logPane.style.display = "none";
      divider.style.display = "none";
    } else if (viewMode === "logs") {
      graphPane.style.display = "none";
      logPane.style.display = "flex";
      divider.style.display = "none";
      logPane.style.width = "100%";
    }
    if (viewMode === "split" || viewMode === "graph") {
      win.setTimeout(updateD3Dimensions, 50); // a small delay lets the DOM render
    }
  }

  for (const [mode, button] of Object.entries(viewButtons)) {
    button.addEventListener("click", () => switchView(mode));
  }

  // Draggable divider
  let isDragging = false;
  divider.addEventListener("mousedown", (e) => {
    isDragging = true;
    doc.body.style.cursor = "col-resize";
    e.preventDefault();
  });
  doc.addEventListener("mousemove", (e) => {
    if (!isDragging) return;
    const newRightWidth = doc.body.clientWidth - e.clientX;
    if (newRightWidth > 250 && newRightWidth < doc.body.clientWidth - 400) {
      logPane.style.width = `${newRightWidth}px`;
      updateD3Dimensions();
    }
  });
  doc.addEventListener("mouseup", () => {
    if (isDragging) {
      isDragging = false;
      doc.body.style.cursor = "default";
    }
  });
  win.addEventListener("resize", updateD3Dimensions);

  // D3 graph state and setup
  const svg = d3.select(graphPane).select("#topology-graph");
  const tooltip = d3.select(graphPane).select("#tooltip");
  const controls = doc.getElementById("controls");

  let nodes = [];
  let links = [];
  const nodeByKey = new Map();
  const linkByKey = new Map();

  let width = graphPane.clientWidth;
  let height = graphPane.clientHeight - controls.clientHeight;
  let centerX = width / 2;
  let centerY = height / 2;
  let busHeight = height - BUS_PADDING;

  svg
    .append("defs")
    .append("marker")
    .attr("id", "arrow")
    .attr("viewBox", "0 -5 10 10")
    .attr("refX", 8)
    .attr("refY", 0)
    .attr("markerWidth", 6)
    .attr("markerHeight", 6)
    .attr("orient", "auto")
    .append("path")
    .attr("fill", "#999")
    .attr("d", "M0,-5L10,0L0,5");

  const busBackground = svg.append("g").attr("class", "bus-area");
  busBackground
    .append("rect")
    .attr("x", centerX - BUS_WIDTH / 2)
    .attr("y", BUS_TOP)
    .attr("width", BUS_WIDTH)
    .attr("height", Math.max(busHeight, 0))
    .attr("fill", "#F1F3F4")
    .attr("stroke", "#DADCE0")
    .attr("stroke-width", 1)
    .attr("rx", 10);
  busBackground
    .append("text")
    .attr("x", centerX)
    .attr("y", BUS_TOP + 25)
    .attr("text-anchor", "middle")
    .attr("fill", "#80868b")
    .attr("font-size", "14px")
    .attr("font-weight", "bold")
    .text("EVENT BUS");

  const linkGroup = svg.append("g").attr("class", "links");
  const nodeGroup = svg.append("g").attr("class", "nodes");

  const sideX = (side) =>
    side === "left" ? centerX - BUS_WIDTH / 2 - 100 : centerX + BUS_WIDTH / 2 + 100;

  const simulation = d3
    .forceSimulation(nodes)
    .velocityDecay(0.6)
    .force(
      "link",
      d3
        .forceLink(links)
        .id((d) => d.key)
        .distance(150)
        .strength(0.1),
    )
    .force("x", d3.forceX(() => centerX).strength(0.01))
    .force("y", d3.forceY(() => centerY).strength(0.01))
    .force(
      "collide",
      d3
        .forceCollide()
        .radius((d) => (d.type === "service" ? 75 : 30))
        .iterations(3),
    )
    .force("inertia", () => {
      nodes.forEach((d) => {
        if (d.type === "service") {
          d.vx *= 0.1;
          d.vy *= 0.1;
        }
      });
    })
    .on("tick", ticked);

  function updateD3Dimensions() {
    if (graphPane.style.display === "none") return;
    width = graphPane.clientWidth;
    height = graphPane.clientHeight - controls.clientHeight;
    centerX = width / 2;
    centerY = height / 2;
    resizeBus();
    busBackground.select("rect").attr("x", centerX - BUS_WIDTH / 2).attr("y", BUS_TOP);
    busBackground.select("text").attr("x", centerX).attr("y", BUS_TOP + 25);
    nodes.forEach((d) => {
      if (d.type === "service") {
        d.targetX = sideX(d.side);
        d.fx = d.targetX;
      } else {
        placeAtSlot(d);
      }
    });
    simulation.alpha(0.3).restart();
  }

  // The bus reaches 120 px below its last slot (`bubbleY`), so every bubble and its label lie
  // within it. Taller than the pane, the SVG grows with it and the graph scrolls
  // (`#graph-container`).
  function resizeBus() {
    const bubbles = nodes.filter((n) => n.type === "event").length;
    const requiredHeight = bubbles * EVENT_SPACING + 100;
    busHeight = Math.max(height - BUS_PADDING, requiredHeight);
    busBackground.select("rect").attr("height", busHeight);
    // Subtract 2px to avoid 1px rounding overflows causing permanent scrollbars
    svg.attr("height", busHeight + BUS_PADDING - 2);
  }

  // A bubble sits at its slot: the bus column's middle, at its row's y. It is fixed there, so
  // no force and no drag moves it; the forces move the components alone.
  function placeAtSlot(node) {
    node.x = node.fx = centerX;
    node.y = node.fy = bubbleY(node.row);
    node.vx = 0;
    node.vy = 0;
  }

  // Simulation nodes and links from the view, keeping the position of every component drawn
  // before, and each bubble at its slot.
  function layout() {
    const wanted = new Set();
    for (const component of view.components) {
      wanted.add(component.key);
      let node = nodeByKey.get(component.key);
      const targetX = sideX(component.side);
      const targetY = BUS_TOP + 50 + component.index * 80;
      if (node === undefined || node.side !== component.side) {
        node = { key: component.key, type: "service", x: targetX, y: targetY };
        nodeByKey.set(component.key, node);
      } else if (node.index !== component.index) {
        node.y = targetY; // a new order, after a filter change: laid out again
        node.vy = 0;
      }
      Object.assign(node, {
        label: component.name,
        index: component.index,
        targetY,
        step: component.step,
        side: component.side,
        targetX,
        fx: targetX, // the X position is fixed, for a constant distance from the bus
      });
    }
    for (const bubble of view.bubbles) {
      wanted.add(bubble.key);
      let node = nodeByKey.get(bubble.key);
      if (node === undefined) {
        node = { key: bubble.key, type: "event" };
        nodeByKey.set(bubble.key, node);
      }
      // A new row, after a filter change or a dropped entry, moves the bubble to its new slot,
      // so the shown bubbles stack down the column from the top.
      Object.assign(node, { label: bubble.type, step: bubble.step, bubble, row: bubble.row });
      placeAtSlot(node);
    }
    for (const key of [...nodeByKey.keys()]) if (!wanted.has(key)) nodeByKey.delete(key);
    nodes = [...nodeByKey.values()];

    const wantedLinks = new Set();
    for (const arrow of view.arrows) {
      wantedLinks.add(arrow.key);
      let link = linkByKey.get(arrow.key);
      if (link === undefined) {
        link = { key: arrow.key };
        linkByKey.set(arrow.key, link);
      }
      Object.assign(link, {
        // By key, so the link force resolves them to the current nodes, never to dropped ones.
        source: arrow.source,
        target: arrow.target,
        linkType: arrow.kind === "consume" ? "consumed" : "produced",
        step: arrow.step,
        arrow,
      });
    }
    for (const key of [...linkByKey.keys()]) if (!wantedLinks.has(key)) linkByKey.delete(key);
    links = [...linkByKey.values()];
  }

  function updateGraph() {
    layout();
    resizeBus();

    // 1. Hit-test lines (thick, transparent, taking the clicks on consume arrows)
    const hitLines = linkGroup.selectAll("line.hit-line").data(links, (d) => d.key);
    hitLines
      .enter()
      .append("line")
      .attr("class", "hit-line")
      .attr("stroke", "transparent")
      .attr("stroke-width", 15)
      .on("click", (event, d) => {
        if (d.linkType !== "consumed") return; // a publish arrow takes no click
        event.stopPropagation();
        showDetail(event, arrowDetail(d.arrow));
      });
    hitLines.exit().remove();

    // 2. Visible lines (thin, styled)
    const visibleLines = linkGroup.selectAll("line.visible-link").data(links, (d) => d.key);
    visibleLines
      .enter()
      .append("line")
      .attr(
        "class",
        (d) => `visible-link ${d.linkType === "consumed" ? "link-consumed" : "link-produced"}`,
      )
      .attr("stroke", "#999")
      .attr("stroke-width", 2)
      .attr("marker-end", "url(#arrow)");
    visibleLines.exit().remove();

    // 3. The marks of consume arrows, at their middle
    const linkMarks = linkGroup
      .selectAll("text.link-mark")
      .data(
        links.filter((d) => d.linkType === "consumed"),
        (d) => d.key,
      );
    linkMarks.enter().append("text").attr("class", "link-mark").attr("text-anchor", "middle");
    linkMarks.exit().remove();

    const nodeElements = nodeGroup.selectAll("g.node").data(nodes, (d) => d.key);
    const nodeEnter = nodeElements
      .enter()
      .append("g")
      .attr("class", (d) => `node ${d.type === "event" ? "bubble" : "component"}`)
      .on("click", (event, d) => {
        if (d.type !== "event") return; // a component takes no click
        event.stopPropagation();
        showDetail(event, bubbleDetail(d.bubble));
      });
    // A component can be dragged, and a double click returns it to its side; a bubble stays at
    // its slot.
    nodeEnter
      .filter((d) => d.type === "service")
      .call(d3.drag().on("start", dragstarted).on("drag", dragged).on("end", dragended))
      .on("dblclick", (event, d) => {
        d.fx = d.targetX;
        d.fy = null;
      });

    nodeEnter.each(function (d) {
      const el = d3.select(this);
      if (d.type === "service") {
        el.append("rect")
          .attr("class", "service")
          .attr("width", 140)
          .attr("height", 80)
          .attr("x", -70)
          .attr("y", -40)
          .attr("rx", 5);
        const label = el
          .append("text")
          .attr("class", "service-text")
          .attr("dy", 4)
          .attr("text-anchor", "middle");
        fitComponentLabel(label, d.label);
      } else {
        el.append("circle").attr("r", 20);
        const text = el
          .append("text")
          .attr("class", "event-text")
          .text(d.label)
          .attr("dy", 35)
          .attr("text-anchor", "middle");
        el.append("text").attr("class", "mark").attr("x", 18).attr("y", -18);

        let bbox = { width: d.label.length * 7, height: 16, x: -d.label.length * 3.5, y: 22 };
        try {
          const measuredBBox = text.node().getBBox();
          if (measuredBBox.width > 0) bbox = measuredBBox;
        } catch (e) {
          // the fallback above stands
        }
        el.insert("rect", "text")
          .attr("class", "event-text-bg")
          .attr("x", bbox.x)
          .attr("y", bbox.y)
          .attr("width", bbox.width)
          .attr("height", bbox.height)
          .attr("fill", "#F1F3F4")
          .attr("rx", 3);
      }
    });
    nodeElements.exit().remove();

    simulation.nodes(nodes);
    simulation.force("link").links(links);
    simulation.alpha(0.3).restart();
  }

  // A component's name drawn within its rectangle, shortened with an ellipsis where too long.
  // Where the browser measures the text, it is shortened until it fits; elsewhere (a pane
  // not shown, or jsdom), to graph.js's character budget.
  function fitComponentLabel(label, name) {
    const node = label.node();
    label.text(graph.fitLabel(name));
    if (typeof node.getComputedTextLength !== "function") return;
    try {
      label.text(name);
      if (!(node.getComputedTextLength() > 0)) {
        label.text(graph.fitLabel(name));
        return;
      }
      let limit = Array.from(name).length;
      while (limit > 1 && node.getComputedTextLength() > COMPONENT_LABEL_WIDTH) {
        limit -= 1;
        label.text(graph.fitLabel(name, limit));
      }
    } catch (e) {
      label.text(graph.fitLabel(name));
    }
  }

  function getRectangleIntersection(rectNode, otherNode, padding) {
    const w = 140 / 2 + padding;
    const h = 80 / 2 + padding;
    const dx = otherNode.x - rectNode.x;
    const dy = otherNode.y - rectNode.y;
    if (dx === 0 && dy === 0) return { x: rectNode.x, y: rectNode.y };
    const t = Math.min(Math.abs(w / dx), Math.abs(h / dy));
    return { x: rectNode.x + dx * t, y: rectNode.y + dy * t };
  }

  function ticked() {
    linkGroup.selectAll("line").each(function (d) {
      if (typeof d.source !== "object" || typeof d.target !== "object") return;
      let x1 = d.source.x;
      let y1 = d.source.y;
      let x2 = d.target.x;
      let y2 = d.target.y;
      const dx = x2 - x1;
      const dy = y2 - y1;
      const distance = Math.sqrt(dx * dx + dy * dy);
      if (!(distance > 0)) return;

      if (d.source.type === "service") {
        const edge = getRectangleIntersection(d.source, d.target, 5);
        x1 = edge.x;
        y1 = edge.y;
      } else {
        const ratio = 25 / distance;
        x1 += dx * ratio;
        y1 += dy * ratio;
      }
      if (d.target.type === "service") {
        const edge = getRectangleIntersection(d.target, d.source, 5);
        x2 = edge.x;
        y2 = edge.y;
      } else {
        const ratio = 25 / distance;
        x2 -= dx * ratio;
        y2 -= dy * ratio;
      }
      d3.select(this).attr("x1", x1).attr("y1", y1).attr("x2", x2).attr("y2", y2);
    });

    linkGroup.selectAll("text.link-mark").each(function (d) {
      if (typeof d.source !== "object" || typeof d.target !== "object") return;
      d3.select(this)
        .attr("x", (d.source.x + d.target.x) / 2)
        .attr("y", (d.source.y + d.target.y) / 2 - 6);
    });

    nodeGroup.selectAll("g.node").attr("transform", (d) => {
      if (d.type === "event") {
        placeAtSlot(d);
      } else if (d.type === "service") {
        if (d.side === "left") {
          d.x = Math.max(80, Math.min(centerX - BUS_WIDTH / 2 - 80, d.x));
        } else {
          d.x = Math.max(centerX + BUS_WIDTH / 2 + 80, Math.min(width - 80, d.x));
        }
        d.y = Math.max(BUS_TOP, Math.min(BUS_TOP + busHeight, d.y));
      }
      return `translate(${d.x},${d.y})`;
    });
  }

  function dragstarted(event, d) {
    if (!event.active) simulation.alphaTarget(0.3).restart();
    d.fx = d.x;
    d.fy = d.y;
  }
  function dragged(event, d) {
    d.fx = event.x;
    d.fy = event.y;
  }
  function dragended(event) {
    if (!event.active) simulation.alphaTarget(0);
  }

  // The step slider
  const sliderInput = doc.getElementById("time-slider");
  const timeDisplay = doc.getElementById("time-display");

  // Moved back, the slider keeps its frame: its value follows its anchored entry.
  function updateTimelineSteps() {
    slider.bound(view);
    sliderInput.min = String(slider.min);
    sliderInput.max = String(slider.max);
    sliderInput.value = String(slider.value);
    applyStepFrame();
  }

  sliderInput.addEventListener("input", () => {
    slider.choose(Number(sliderInput.value));
    applyStepFrame();
  });

  // Hides every bubble, arrow, component, and mark of a later step, without a new layout.
  function applyStepFrame() {
    const current = slider.value;
    if (view.items.length === 0) {
      timeDisplay.textContent = chips.length
        ? "No held entry passes the filter."
        : "Waiting for events...";
    } else {
      const filtered = chips.length ? " (filtered)" : "";
      timeDisplay.textContent = `Step ${current} of ${view.maxStep}${filtered}`;
    }
    // What shows, and each mark, come from graph.js's frame alone.
    const frame = graph.frameAt(view, current);
    const shown = new Set([
      ...frame.components.map((component) => component.key),
      ...frame.bubbles.map(({ bubble }) => bubble.key),
      ...frame.arrows.map(({ arrow }) => arrow.key),
    ]);
    const marks = new Map([
      ...frame.bubbles.map(({ bubble, mark }) => [bubble.key, mark]),
      ...frame.arrows.map(({ arrow, mark }) => [arrow.key, mark]),
    ]);
    const display = (d) => (shown.has(d.key) ? "block" : "none");
    const opacity = (d) => (shown.has(d.key) ? 1 : 0);
    const mark = (d) => marks.get(d.key) || "";
    nodeGroup.selectAll("g.node").style("display", display).attr("opacity", opacity);
    nodeGroup.selectAll("g.node.bubble").select("text.mark").text(mark);
    linkGroup.selectAll("line").style("display", display).attr("opacity", opacity);
    linkGroup.selectAll("text.link-mark").style("display", display).text(mark);
  }

  // Text-only building blocks
  function element(tag, className, text) {
    const made = doc.createElement(tag);
    if (className) made.className = className;
    if (text !== undefined) made.textContent = String(text);
    return made;
  }

  // A value is a control: a click adds its `name = value` chip. An attribute named `from` is
  // plain text, since a `from` chip is the time filter, set by the "Start from now" button.
  function valueControl(name, value, shown) {
    const text = shown === undefined ? value : shown;
    if (name === graph.FROM) return element("span", "metadata-value", text);
    const button = element("button", "value", text);
    button.type = "button";
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      setChips(graph.withChipAdded(chips, name, String(value)));
    });
    return button;
  }

  // A value as a control, or "unknown <name>" as plain text where the event has none.
  function fieldControl(name, value) {
    if (value === undefined || value === null) {
      return element("span", "metadata-value unknown", `unknown ${name}`);
    }
    return valueControl(name, value);
  }

  function row(label, content) {
    const line = element("div");
    line.appendChild(element("span", "metadata-key", `${label}:`));
    if (typeof content === "string") {
      line.appendChild(element("span", "metadata-value", content));
    } else {
      line.appendChild(content);
    }
    return line;
  }

  // Every attribute of an event as a control, `time` shown in local time.
  function attributeList(event) {
    const list = element("div", "metadata-list");
    for (const [name, value] of graph.attributesOf(event)) {
      const shown = name === "time" ? graph.localTime(String(value)) : String(value);
      list.appendChild(row(name, valueControl(name, value, shown)));
    }
    return list;
  }

  function eventJson(event, className) {
    return element("pre", className, JSON.stringify(event, null, 2));
  }

  // Details: a bubble's and an arrow's
  function bubbleDetail(bubble) {
    const box = doc.createDocumentFragment();
    const publications = graph.publicationsAt(bubble, slider.value);
    box.appendChild(element("strong", null, "Published event"));
    const first = (publications[0] || bubble.publications[0]).entry;
    box.appendChild(row("type", fieldControl("type", first.event.type)));
    if (publications.length > 1) {
      box.appendChild(element("div", "repeat", `published ${publications.length} times`));
    }
    publications.forEach((item, index) => {
      const part = element("div", "detail-item");
      if (publications.length > 1) {
        part.appendChild(element("strong", null, `Publication ${index + 1}`));
      }
      part.appendChild(row("step", String(item.step)));
      part.appendChild(row("time", graph.localTime(item.entry.event.time)));
      part.appendChild(attributeList(item.entry.event));
      part.appendChild(eventJson(item.entry.event));
      box.appendChild(part);
    });
    return box;
  }

  function arrowDetail(arrow) {
    const box = doc.createDocumentFragment();
    const receptions = graph.receptionsAt(arrow, slider.value);
    box.appendChild(element("strong", null, "Received event"));
    box.appendChild(row("receiver", fieldControl("receiver", arrow.receiver)));
    const first = (receptions[0] || arrow.receptions[0]).entry;
    box.appendChild(row("type", fieldControl("type", first.event && first.event.type)));
    if (receptions.length > 1) {
      box.appendChild(element("div", "repeat", `received ${receptions.length} times`));
    }
    receptions.forEach((reception, index) => {
      const { entry } = reception;
      const part = element("div", "detail-item");
      if (receptions.length > 1) {
        part.appendChild(element("strong", null, `Reception ${index + 1}`));
      }
      part.appendChild(row("replica", String(entry.replica)));
      part.appendChild(row("step", String(reception.shown)));
      part.appendChild(row("time", graph.localTime(entry.report && entry.report.time)));
      part.appendChild(attributeList(entry.event));
      part.appendChild(eventJson(entry.event));
      box.appendChild(part);
    });
    return box;
  }

  function showDetail(event, content) {
    tooltip.node().replaceChildren(content);
    const rect = graphPane.getBoundingClientRect();
    const detailWidth = tooltip.node().offsetWidth;
    const detailHeight = tooltip.node().offsetHeight;
    const x = event.clientX - rect.left;
    const y = event.clientY - rect.top;

    let detailLeft = x + 15;
    if (detailLeft + detailWidth > rect.width) {
      detailLeft = x - detailWidth - 15;
      if (detailLeft < 5) detailLeft = rect.width - detailWidth - 5;
    }
    let detailTop = y + 15;
    if (detailTop + detailHeight > rect.height) {
      detailTop = y - detailHeight - 15;
      if (detailTop < 5) detailTop = rect.height - detailHeight - 5;
    }
    tooltip
      .classed("open", true)
      .style("pointer-events", "auto")
      .style("left", `${Math.max(5, detailLeft)}px`)
      .style("top", `${Math.max(5, detailTop)}px`)
      .transition()
      .duration(200)
      .style("opacity", 1);
  }

  function closeDetail() {
    tooltip
      .classed("open", false)
      .style("pointer-events", "none")
      .transition()
      .duration(300)
      .style("opacity", 0);
  }

  d3.select(doc.body).on("click", closeDetail);
  tooltip.on("click", (event) => event.stopPropagation());
  d3.select(win).on("keydown", (event) => {
    if (event.key === "Escape") closeDetail();
  });

  // The log list
  const feed = doc.getElementById("feed");

  function card(item) {
    const { entry, ordinal } = item;
    const event = entry.event || {};
    const received = entry.kind === "received";
    const block = element("div", `event-container ${received ? "received" : "published"}`);

    const kind = element("div", "card-kind", received ? "received" : "published");
    if (ordinal > 1) {
      kind.appendChild(
        element("span", "repeat", received ? `received again (×${ordinal})` : `published again (×${ordinal})`),
      );
    }
    block.appendChild(kind);

    const details = element("details");
    const summary = element("summary");
    const fields = element("div");
    if (received) {
      fields.appendChild(row("receiver", fieldControl("receiver", entry.receiver)));
      fields.appendChild(row("replica", String(entry.replica)));
      fields.appendChild(row("type", fieldControl("type", event.type)));
      fields.appendChild(row("id", fieldControl("id", event.id)));
      fields.appendChild(row("time", graph.localTime(entry.report && entry.report.time)));
    } else {
      fields.appendChild(row("type", fieldControl("type", event.type)));
      fields.appendChild(row("source", fieldControl("source", event.source)));
      fields.appendChild(row("id", fieldControl("id", event.id)));
      fields.appendChild(row("time", graph.localTime(event.time)));
    }
    summary.appendChild(fields);
    details.appendChild(summary);
    details.appendChild(attributeList(event));
    block.appendChild(details);

    const pre = eventJson(event, "log-payload");
    pre.addEventListener("click", () => pre.classList.toggle("expanded"));
    block.appendChild(pre);
    return block;
  }

  // The feed: every passing entry, newest first. A card already shown is kept and put at its
  // place, so an entry arriving late lands among the earlier cards; a card whose ordinal has
  // changed is made again. A new filter builds the list again.
  function updateFeed() {
    const sameChips = cardChips !== null && JSON.stringify(cardChips) === JSON.stringify(chips);
    if (!sameChips) {
      feed.replaceChildren();
      shownCards = new Map();
      cardChips = chips;
    }
    const passing = new Set(view.cards.map((item) => item.entry));
    for (const [entry, shownCard] of shownCards) {
      if (!passing.has(entry)) {
        shownCard.element.remove();
        shownCards.delete(entry);
      }
    }
    let previous = null;
    for (const item of view.cards) {
      let shownCard = shownCards.get(item.entry);
      if (shownCard === undefined || shownCard.ordinal !== item.ordinal) {
        if (shownCard !== undefined) shownCard.element.remove();
        shownCard = { element: card(item), ordinal: item.ordinal };
        shownCards.set(item.entry, shownCard);
      }
      const place = previous === null ? feed.firstChild : previous.nextSibling;
      if (shownCard.element !== place) feed.insertBefore(shownCard.element, place);
      previous = shownCard.element;
    }
  }

  // The filter: correlation switch, chips, and the URL
  const correlationSelect = doc.getElementById("correlation");
  const chipList = doc.getElementById("chips");
  const clearChips = doc.getElementById("clear-chips");
  let correlationChoices = [];

  function updateCorrelations() {
    const listed = graph.correlations(held.entries);
    const chosen = graph.chipValue(chips, "correlationid");
    const signature = JSON.stringify([listed.map((one) => [one.id, one.label]), chosen]);
    if (signature === listedCorrelations) return;
    listedCorrelations = signature;

    correlationChoices = listed.map((one) => one.id);
    const options = [new win.Option("All events", "")];
    let selected = "";
    if (chosen !== undefined && !correlationChoices.includes(chosen)) {
      // A correlation chosen before any of its entries is held, from the URL for one.
      correlationChoices.unshift(chosen);
      options.push(new win.Option(`correlationid ${chosen}`, "0"));
      selected = "0";
    } else if (chosen !== undefined) {
      selected = String(correlationChoices.indexOf(chosen));
    }
    const offset = options.length - 1;
    listed.forEach((one, index) => {
      options.push(new win.Option(one.label, String(index + offset)));
    });
    correlationSelect.replaceChildren(...options);
    correlationSelect.value = selected;
  }

  // Choosing a workflow removes the `from` chip, so the workflow is shown whole; "All events"
  // removes the `correlationid` chip alone.
  correlationSelect.addEventListener("change", () => {
    const choice = correlationSelect.value;
    if (choice === "") {
      setChips(graph.withoutChip(chips, "correlationid"));
    } else {
      setChips(graph.withChipAdded(chips, "correlationid", correlationChoices[Number(choice)]));
    }
  });

  // "Start from now" sets the `from` chip to this moment, and changes no other chip.
  doc.getElementById("start-from-now").addEventListener("click", (event) => {
    event.stopPropagation();
    setChips(graph.withStartFromNow(chips, now()));
  });

  function updateChips() {
    const made = chips.map((chip) => {
      const shown = element("span", "chip");
      if (chip.name === graph.FROM) {
        // The time in local time, and the full value in the chip's tooltip, as text.
        shown.appendChild(doc.createTextNode(`${chip.name} = ${graph.fromLabel(chip.value)}`));
        shown.title = chip.value;
      } else {
        shown.appendChild(doc.createTextNode(`${chip.name} = ${chip.value}`));
      }
      const remove = element("button", "remove-chip", "×");
      remove.type = "button";
      remove.addEventListener("click", (event) => {
        event.stopPropagation();
        setChips(graph.withoutChip(chips, chip.name));
      });
      shown.appendChild(remove);
      return shown;
    });
    chipList.replaceChildren(...made);
    clearChips.style.display = chips.length ? "inline" : "none";
  }

  clearChips.addEventListener("click", (event) => {
    event.stopPropagation();
    setChips([]);
  });

  function writeQuery() {
    const params = new win.URLSearchParams(graph.queryOf(chips));
    const query = params.toString();
    win.history.replaceState(null, "", query ? `?${query}` : win.location.pathname);
  }

  function setChips(next) {
    opening = false;
    chips = next;
    writeQuery();
    closeDetail();
    slider.follow(); // a new filter returns the slider to its maximum
    redraw();
  }

  // Drawing
  function redraw() {
    if (pending !== null) {
      win.clearTimeout(pending);
      pending = null;
    }
    view = graph.buildView(held.entries, chips);
    updateChips();
    updateCorrelations();
    updateGraph();
    updateTimelineSteps();
    updateFeed();
  }

  function scheduleRedraw() {
    if (pending === null) pending = win.setTimeout(redraw, REDRAW_DELAY);
  }

  // The stream
  const source = new win.EventSource("stream");

  // Each connection, the first and every reconnection, receives the whole history again.
  source.addEventListener("open", () => {
    held.clear();
    slider.follow();
    nodeByKey.clear();
    linkByKey.clear();
    cardChips = null;
    redraw();
  });

  // The bound, and the server's clock: the opening `from` chip is set here, once.
  source.addEventListener("bound", (message) => {
    const { bound, now: serverNow } = JSON.parse(message.data);
    held.setBound(bound);
    const browserNow = Date.now();
    clockOffset = graph.clockOffset(serverNow, browserNow);
    if (opening) setChips(graph.withStartFromNow(chips, new Date(browserNow + clockOffset)));
  });

  source.addEventListener("message", (message) => {
    held.add(JSON.parse(message.data));
    scheduleRedraw();
  });

  source.addEventListener("error", () => {
    // The browser reconnects by itself; the next open starts the page again.
  });

  writeQuery();
  redraw();
  win.setTimeout(() => switchView("graph"), 50);

  // The layout's ticks run at once, as the simulation's timer runs them, and the timer stopped.
  function settle(ticks = 300) {
    simulation.stop();
    for (let tick = 0; tick < ticks; tick += 1) {
      simulation.tick();
      ticked();
    }
  }

  return { redraw, settle, source };
}

if (typeof window !== "undefined" && window.document) {
  start(window);
}
