# The Event Dashboard

The event dashboard shows, on one page, each event with its publisher, its receivers, and its
content on both sides of each delivery. It is a tool of this repository beside the Travel
Agency, not part of it: it imports `agentic_eda` and never `travel_agency`, and it reads the
events through the `EventBroker` port, as any component does. Its design, the authority for
everything here, is [`DESIGN.adoc`](DESIGN.adoc).

The page has three views, chosen at the top:

- **Graph:** the bus in the middle, one bubble per event stacked down it in time order, and
  the components as rectangles on either side. A solid arrow runs from a publisher to its
  event, and a dashed arrow from an event to each receiver. An event published again, or
  received again, carries a mark (`×2`, `×3`) in place of a second bubble or arrow. A click on
  a bubble or on a dashed arrow opens the event as published or as received. The step slider
  replays the graph one entry at a time.
- **Logs:** one card per entry, newest first in time. A published card holds the event as published,
  and a received card holds the event as one receiver got it, with the receiver and its
  replica.
- **Split:** both, with a divider to drag.

The **Workflow** list at the top scopes the page to one workflow by its `correlationid`. A
click on any value on a card or in a detail adds a filter chip for it (`type = booking.*`
matches a whole context). The filter is kept in the URL, so a filtered view can be reloaded,
bookmarked, or linked.

The page opens on the events from the moment of opening: with no filter in its address, it
adds a `from` chip ("start from") set to that moment, shown in local time, and an event passes
when its own `time` is at or after it. **Start from now**, beside the Workflow list, sets the
chip to the current moment again and leaves every other chip as it is. Choosing a workflow in
the list, or clicking a `correlationid` value, removes the `from` chip, so the workflow is
shown whole, even one run before the page opened; the list names every workflow held,
whatever the filter. Removing every chip leaves an address with no query, so a reload of it
starts from the moment of the reload again.

## Running It in a Chapter

Each chapter's `compose.yaml` carries the dashboard as the service `event-dashboard`, behind
the profile `dashboard`, so it starts only when the profile is named. The dashboard reads the
history held by the broker, so it can be started at any time, before or after the events of
interest. Start it from the chapter's directory:

```sh
docker compose --profile dashboard up -d --build event-dashboard
```

Then open <http://localhost:8088>. The port is published on this machine only, since the page
shows whole payloads.

A receiver is drawn only where its adapter reports each received event as a
`log.EventReceived`, so every component and demo script service carries
`REPORT_RECEIVED_EVENTS: "1"`. A component without the setting is drawn as a publisher only.

The dashboard's own log shows the adapter's card for every event received by the dashboard,
its subscription line, and Kafka's routine fresh-start reports, as every component's log does.
With `DASHBOARD_CONTEXTS` unset or refused, the dashboard stops at start with an error naming
the setting, and the restart policy starts it again in a loop, repeating the error.

## Settings

| Setting | Meaning |
|---|---|
| `KAFKA_BOOTSTRAP_SERVERS` | The broker's address, as for every component. |
| `DASHBOARD_CONTEXTS` | The contexts to show, comma-separated (`planning,booking`). Required, and never `log`. |
| `DASHBOARD_HISTORY` | The number of entries kept and replayed to each tab, the oldest in time dropped first: 5,000 when unset. |

At each start the server reads the history held by the broker from the beginning, keeps the
newest entries in time order, and sends them to every tab on connection, so a tab opened late,
a reload, and a reconnection all show the earlier entries. A restart reads the broker's
history again.

## Tests

The dashboard has two suites, and each chapter's gate runs both. The Python suite (entries,
settings, routes, stream, and attribution) runs in the dashboard's own image, from the
repository's root:

```sh
docker build -f components/event_dashboard/Dockerfile -t event-dashboard .
docker run --rm event-dashboard pytest component/tests -q
```

The page's Node suites (`graph.js` alone, the whole page in jsdom fed by a recorded stream,
and a static check of the page's source) run in the image of `page.Dockerfile`, on a pinned
Node image with one locked dependency, jsdom:

```sh
docker build -f components/event_dashboard/page.Dockerfile -t event-dashboard-page .
docker run --rm event-dashboard-page
```

## Attribution

The dashboard is adapted from the `log_events` service of Google's Eventarc agentic workflows
sample (`GoogleCloudPlatform/eventarc-samples`, directory
`eventarc-agentic-workflows/services/log_events`, commit
`aa5796bed700e8b1c8c44ea1be79f213b9c26c29`), under the Apache License 2.0 ([`LICENSE`](LICENSE)).
[`NOTICE`](NOTICE) records the origin and the changes. D3 v7.9.0 is vendored in
`event_dashboard/static/vendor/`, under its ISC license (`LICENSE-d3`, beside it).
