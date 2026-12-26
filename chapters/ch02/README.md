# Chapter 2: Core Messaging Mechanics

Chapter 1's round trip, on a real agent. The plain Planner is replaced by a LangGraph
graph. Nothing outside it changes: the same two events, the same broker, the same audit
consumer. The new Planner knows nothing about events. An activator, attached to the app
hosting it with one line, validates each `planning.PlanRequested` against its contract,
hands the agent a typed request, validates the agent's answer, and publishes it as
`planning.PlanProposed` with the request's `correlationid`, its `causationid`, and the
request's `subject` (the trip) and `partitionkey` (the trip and the item), echoed unread: a
plan is asked for and answered per item, and the items of one trip are planned side by side.

Components in play: Kafka, the Planner agent
([components/planner](../../components/planner)), its two suppliers,
the Airline Reservation System simulator
([components/airline_reservation_system_sim](../../components/airline_reservation_system_sim),
REST) and the Hotel Reservation System simulator
([components/hotel_reservation_system_sim](../../components/hotel_reservation_system_sim),
MCP), and the audit consumer ([components/audit_consumer](../../components/audit_consumer)).
The demo scripts stand in for the Booking agent, planning's caller, until it arrives in
chapter 3.

Where to read the code, in the chapter's order:

- [agent.py](../../components/planner/planner/agent.py): the LangGraph
  graph, knowing nothing of events.
- [app.py](../../components/planner/planner/app.py): the app hosting the agent, attaching
  the activator with the events consumed and produced and the attributes echoed from each
  request onto its plan.
- [events/planning.py](../../lib/travel_agency/travel_agency/events/planning.py): the two contracts, as code.
- [graph.py](../../components/planner/planner/graph.py): the agent
  itself, with no event, broker, or attribute anywhere in it.
- [request_trip.py](request_trip.py): a trip's requests published with their workflow's
  label, each with the trip as its `subject` and its item's key.

## Setup

The same `.env` as chapter 1, in the repository root. If you skipped chapter 1, follow
[its Setup section](../ch01/README.md#setup) first.

The acts' dates are counted from today: the running example starts on the first Monday at least
21 weeks ahead, and the third act's trips on the first Friday at least 28 weeks ahead, so the
dates are never past and keep their days of the week, on which the simulated prices depend.

The Planner asks its model for a typed answer at most twice per request, for flights and
for a stay alike: the translation of the parties' wishes into filters and orderings for
code to run, and the ranking of the choices left by code (choices of flights, or of a hotel
and dates). Its model is the one named in `.env`: `PLANNER_MODEL`, or `LLM_MODEL` where it
is not set. The book's measurements of the Planner's two steps were made on Claude Haiku 5.5
and on a local model; each agent's requirements of its model,
and the models measured on each step, are in
[design/04_implementation_design.adoc](../../design/04_implementation_design.adoc), under
"What an Agent Requires of Its Model". A route unable to give a typed answer stops the
Planner at start, with the reason in its log.

Two more settings of the Planner are read from `.env`, and both are optional.
`PLANNER_RANK_ROWS` is the most choices shown to the ranking step for an item, 60 where it is
unset. It is the number of rows ranked well by the model, so it belongs to the
model: 60 did best of the values measured. A value other than a whole number of at least 1
stops the Planner at start, with the reason in its log. A plan holds at most 64
alternatives whatever the setting. The Ollama blocks of `.env.example` set it to 20, so that
the ranking request fits Ollama's context length (see
[Local models with Ollama](../../README.md#local-models-with-ollama)). The acts below are
described at 60. At 20, code also narrows a stay with a room left in more than 20 hotels to
the few beaten by no other before the model ranks them, and the plan's note says so.
`LLM_REASONING_EFFORT` is sent with every model call of the Planner as LiteLLM's
`reasoning_effort`, and only when set: unset, the model reasons as it does by default. A local
model on Ollama reasons by default, and on the `ollama_chat/`
route LiteLLM turns `LLM_REASONING_EFFORT=none` into Ollama's `think: false`, which switches
the reasoning off. Where LiteLLM lists the arguments of the model's route and
`reasoning_effort` is not among them, the Planner logs a warning at start.

## The demo, in two terminals

Open two terminals and change to the chapter directory in both:

```sh
cd chapters/ch02
```

The **first terminal watches** for the whole demo. The **second terminal acts**: every
command in the acts below runs there. In the watch stream, every line is prefixed with the
component it came from, and every event appears as a card: its attributes first, then its
data, with long values truncated.

The audit consumer prints a RECEIVED card for every event too, so each event appears in the
stream more than once. Two components writing at the same moment interleave their lines,
and the prefix says whose line it is. Each act's script runs in a container of its own,
and the stream reports `exited with code 0` when the act is over.

### Terminal 1: start the system and watch

Build and start the stack: Kafka, the Planner, the two simulators, and the audit
consumer. The first run builds four images and can take several minutes; later runs
reuse the build cache:

```sh
docker compose up -d --build
```

Then follow the conversation for the rest of the demo. Ctrl-C detaches without stopping
anything:

```sh
docker compose --profile demo logs -f demo demo-malformed demo-overlapping \
    planner audit-consumer
```

Wait for `PlannerAgent is subscribed and waiting for events` and the same line
from `AuditConsumer` before the first act. Kafka's routine client reports, explained in
chapter 1's README, may precede them or follow a script's exit. On a fresh broker a `Topic log not found in cluster
metadata` line may also follow the first RECEIVED card, when the first report of a received
event creates the `log` topic. It is routine, like the others.

The airline simulator's API is browsable while the stack runs, at
<http://localhost:8001/docs>. Every flight and every room is generated from one seeded
world of cities on six continents, so the same search finds the same offers at the same
prices on every run, on any machine. Several invented airlines fly each route, full-service
and, on the shorter routes, low-cost, each at its own price level on each day, so an item's alternatives can mix
airlines from one journey to the next.

## Act 1: the same round trip, on a real agent

In the second terminal, send the running example's requests: New York to Lisbon for two,
with three days in Madrid on the way. The trip is three items, each planned on its own
request: the flights of three journeys, a stay in Madrid, and a stay in Lisbon:

```sh
docker compose --profile demo up -d --build --force-recreate demo
```

Observe in the watch terminal, in order:

1. `demo-1` prints three PUBLISHED cards for `planning.PlanRequested`, one per item. Three
   attributes are new since chapter 1: a `subject`, the trip's number, generated by the
   script and the same on all three; a `correlationid`, generated by the script as the label
   of this workflow and the same on all three; and a `partitionkey`, the ordering key
   handed by the script with each request, the trip's number and the item's together, such
   as `[1797569119889048133,2]`. The request's data names neither the trip nor the item.
   Chapter 5 explains what the `partitionkey` is for.
2. `planner-1` prints a RECEIVED card for each, with the same event ids. Between a request's
   card and its plan's, the graph runs: a first node reads the item's kind and routes to
   the flights specialist or the stays specialist. A ticket is the unit of sale of flights:
   one airline's seats on one journey or more, in one fare, at one price. The flights
   specialist asks the simulator for every offer of the item's days, for every way of
   dividing the journeys into tickets: a one-way ticket for each journey, and one ticket for
   each group of journeys (the first two, the last two, the first and the third, and all
   three), seven searches for this item. A validator drops every offer no longer valid. The
   planner node asks the LLM to translate the wishes into filters and orderings, against a
   list of the offers' fields. Code then does everything exact: it filters the offers, builds
   every candidate (one ticket or several, together covering every journey once, each
   journey departing three hours or more after the one before it lands), filters the
   candidates, keeps of the candidates left the cheapest way to buy the same flights in the
   same fares, and groups them into choices of flights, each with every fare still open. The three journeys make
   about 4,700 candidates and 500 choices of flights, more than the 60 ranked well by an LLM
   (`PLANNER_RANK_ROWS`), so code keeps every choice beaten by no other: a choice is beaten
   when another is as good on every concern of the parties (the price, the time
   travelling, the stops, an early or late hour, the days moved, the nights, the fare's
   flexibility, and how far each of their likings is missed) and better on one. No liking is
   applied as a cutoff, so a flight half an hour outside a liking at a much lower price is
   still there to be judged. A few dozen choices are left at most, and the plan's note says
   how many. The rank node
   asks the LLM to order them, best first, each in a fare of its choice, named by the
   code listed beside the fare (such as `R07b`, one code a choice of flights). Code lists them
   in the parties' own order where the wishes state one ("the cheaper the better", say),
   so that the LLM never has to find the lowest of many totals, and by day otherwise. The LLM
   says in words what each of its choices gives up, and its words become the alternative's
   rationale; the flights, the times, and the prices beside them are code's. The stays
   specialist follows the same steps over the hotels' offers on every pair of dates of the
   stay's range: one choice is one hotel on one pair of dates, with each of its rate plans,
   and where too many remain, code keeps the stays beaten by no other on the price, the
   hotel's stars, the dates, the nights, and the rate plan's flexibility, so that a dearer
   hotel of more stars is never lost to the many dates of a cheaper one. The two stays of
   this trip have no range, so each holds one choice for each hotel with a room left on those
   dates (twenty to thirty hotels a city, each on three rate plans), all shown to the LLM.
3. `planner-1` prints a PUBLISHED card for `planning.PlanProposed` for each item. Its
   `correlationid` is the request's, its `causationid` is the request's event id, and its
   `subject` and `partitionkey` are the request's, echoed: the trip, and the trip and the
   item. The agent set none of them: the activator did. The card's `alternatives` row shows
   how many alternatives the plan holds and the start of the first one, since a row is
   clipped to one line.
4. `demo-1` receives each plan, matched to its request by `causationid`, lists the first
   five alternatives, each with its fares (a fare's total, its tickets or its rate plan and
   room, and its bases), prints the plan's note, where it has one, whole on a line of its
   own, since the card clips each row to one line, and prints a green ✔. A flights plan puts
   first the choices of flights ranked by the LLM (code reads the first 30 named), then the choices
   shown to it and not ranked, then choices added by code for variety, one alternative a
   choice of flights: one for each departure time of day, airline, airport, and pair of days
   not yet in the plan, then the next best that are no near copy of one already there. The
   plan holds 64 at most, and code keeps the last places for the choices holding the
   cheapest, the fastest, or the best value on the dates asked for that are not yet in it. A later chapter's Booking agent composes a whole trip from the plans of its
   items, and a plan of near copies of its first alternative would give it nothing to choose
   from. An alternative is one choice of flights, stated once, with up to four of its fares,
   each with its own total. First comes the fare ranked by the LLM; for a choice placed by
   code, the fare breaking the fewest of the parties' likings, then the cheapest; for a
   choice placed for a mark below, the fare holding that mark. Then come any fares marked as
   the cheapest, the fastest, or the best value on the dates asked for (the best value is the
   best price against the travel time, the stops, and a bad hour, whatever the parties'
   own ordering, and any of those three dismissed by the parties costs nothing). Then come
   the fares beaten by no other on the likings broken, the total, and the flexibility. Those three marks are always among the fares, and one
   fare may hold several, so a choice ranked in one fare and the cheapest in another is one
   alternative holding both. Each fare is
   also marked with the parties' likings broken by it and kept by another of its fares, and
   the alternative with those broken by all of them. A fare's flights are one ticket or
   several, and its journeys may be flown by different airlines: each airline's price
   changes from day to day, so the cheapest way to fly is often two airlines' tickets, such
   as a one-way ticket on one airline and a ticket of the two other journeys on another, or
   a return ticket with a one-way ticket between its two journeys. Where one airline sells
   the same flights as one ticket for less than its one-way tickets, as full-service
   airlines do, the fare is that single ticket. A stay's plan puts first the stays ranked by the LLM, each in a rate plan of
   its choice named by its code, then the stays shown to it and not ranked (where a range of dates leaves more stays open than are ranked, code adds one stay for each hotel and pair of dates not yet in the plan, then the next best); the cheapest and the best value (the best price against the hotel's stars) on the dates asked for are always among its fares, each rate plan of a
   hotel on its dates a fare of one alternative. Which choices come
   first, and the reasons given, are the LLM's judgement and can differ from one LLM to
   another; the offers and their prices are the same on every run.

While the Planner works, `demo-1` prints a line such as `Still waiting for 1 plan(s)...` every
15 seconds, counting the plans still awaited.

Chapter 1's script matched its reply by a `request_id` field inside the data. That
convention is gone: the workflow's label and the event's cause now travel in the envelope,
where every component can read them without knowing any event's data.

## Act 2: a malformed request stops at the boundary

Send a request that breaks its contract in three places: no journey, no adult, and a
price range given as a word:

```sh
docker compose --profile demo up -d --build --force-recreate demo-malformed
```

Observe in the watch terminal:

1. `demo-malformed-1` prints a PUBLISHED card. The broker takes the event: a broker moves
   bytes, and no contract is checked there. The card has no `subject` and no `partitionkey`:
   a planning request's key is handed by its publisher, and this script writes a plain
   dictionary through the port and hands neither.
2. `planner-1` prints a RECEIVED card, then
   `PlannerAgent rejected planning.PlanRequested ...` with three validation
   errors, one per broken field. The graph never ran and the model was never called.
3. `audit-consumer-1` records the event all the same. The audit record keeps what was
   published, valid or not.
4. After 30 seconds without a plan, `demo-malformed-1` prints a green ✔.

The activator acknowledged the malformed event: an event that fails its contract fails it
on every redelivery, so redelivering it would help nobody.

## Act 3: two workflows at once, one record

Send two trips back to back, from two customers on the far side of the world from the
running example: São Paulo to Nairobi, flights and a stay, and a family flying Tokyo to
Sydney and Auckland, flights and two stays:

```sh
docker compose --profile demo up -d --build --force-recreate demo-overlapping
```

Observe in the watch terminal:

1. `demo-overlapping-1` prints five PUBLISHED cards: each trip's requests share a
   `correlationid` and a `subject`, and each request has a `partitionkey` of its own. The
   family's requests list two `children`, each with an `age`: planning reads it as the age at
   the end of the item, while the Booking agent of chapter 3 hands the age at the end of the
   trip, so a child with a birthday after an item's end and up to the trip's end is planned
   on that item one year older than at the item's end.
2. `planner-1` prints the RECEIVED cards before the PUBLISHED cards. Every item has a
   partition key of its own, so no item waits for another, of the same trip or not.
3. The plans arrive as each item's planning finishes, each is matched to its own
   request, and `demo-overlapping-1` prints a `grep` command for each workflow. The
   Nairobi flights may move two days either way, so the Planner searches every day of the
   window and every combination of days, and its plan can mix dates: a cheaper day out, or
   a cheaper day back, is among the alternatives.

The audit record now holds the two workflows interleaved. Pull one of them out by copying
the command printed for it by `demo-overlapping-1` (a `grep` for the workflow's
`correlationid` in `data/audit.log`) into the second terminal.

The lines returned are the trip's requests and the plans answering them, and each plan's
`causationid` is its request's `id`. Each line is one event as JSON and can
run to a few hundred thousand characters, with `correlationid`, a plan's `causationid`, and
`partitionkey` at its end. A longer workflow is read the same way:
`correlationid` says which workflow an event belongs to, and `causationid` says what caused
what within it.

## The event dashboard

The demo is followed on the Docker logs, and the event dashboard adds a view beside them:
every event on one page, with its publisher and its receivers. It reads the history held by
the broker (the newest 5,000 entries), so it can be started at any time, in the second
terminal:

```sh
docker compose --profile dashboard up -d --build event-dashboard
```

Then open <http://localhost:8088>. The port is published on this machine only, since the page
shows whole payloads.

- **Graph Only** draws one bubble per event, labelled with its type, with a solid arrow from its
  publisher and a dashed arrow to each receiver. An event published again, or received again,
  carries a `×2` mark in place of a second bubble or arrow. A click on a bubble shows the event
  as published, and a click on a dashed arrow shows it as that receiver got it.
- **Logs Only** holds one card per event published and one per event received, newest
  first.
- **Split View** shows both, with a divider to drag.

The slider replays the graph one step at a time and follows new events while it sits at its
end.

The **Workflow** list at the top scopes the page to one workflow by its `correlationid`. A
click on any value of an event, on a card or in a detail, adds a filter chip for it, and the
filter is kept in the URL, so a reload or a bookmark keeps it. In Act 3, choosing one trip in
the list shows its requests and its plans alone. The page opens on the events from the moment
of opening, and **Start from now** does that again; choosing a workflow in the list shows it
whole, even one run earlier.

The Planner and the demo scripts carry `REPORT_RECEIVED_EVENTS: "1"` in `compose.yaml`: each
event received by them is reported on the `log` topic, so the dashboard draws them as
receivers. The audit consumer carries no such setting and is not drawn. More about the
dashboard is in [its README](../../components/event_dashboard/README.md).

## Shutting down

Stop and remove all of the chapter's containers, the dashboard's included. Kafka keeps its
events inside its container, so a plain `down` already discards them. Add `--volumes` to also
discard Ollama's downloaded models:

```sh
docker compose --profile demo --profile dashboard down
```

The audit record in `data/audit.log` stays on disk. Delete the file to start the next run
with an empty record. To write the audit record to another directory, set `AUDIT_DIR` in the
shell before `up`.

## The whole demo in one command

`demos.sh` runs the three acts from start to end, with the commands given above, and checks
that each act ends as described: it reads the events on the broker, the audit record, and the
scripted model's record of requests, not the stream. A scripted model takes the Planner's model's
place, so the script needs no `.env` and no key, and every run has the same outcome. It ranks
no choice, so each plan lists its alternatives in code's own order, and the plan's note says
that the wishes were not weighed. The script runs as a Compose project of its own,
`ch02-demos`, with no host port, so a demo started by hand keeps running beside it, and its
audit record is written to a temporary directory, never to `data/`. Once the images are
built, a run takes one to five minutes:

```sh
./demos.sh
```

With `--real`, the same acts run on the model of your `.env`, at that model's cost and pace,
and the checks leave out what depends on the model's answers. With Ollama in Docker, the
first such run downloads the model again, into a volume of the `ch02-demos` project:

```sh
./demos.sh --real
```

## Tests

Run every chapter 2 test suite, each inside its component's own image, with no Kafka, no
model, no API key, and no `.env`:

```sh
./test.sh
```

Each component's suite tests its own side against a stand-in. The last suite,
`tests-planner-with-suppliers`, is where the sides meet: it runs the Planner's clients,
and then the whole graph with a scripted model, against both running simulators. It also
runs the Planner's evaluation dry, with a scripted perfect model in the LLM's place, and
fails where any case's right answer is not first. How to run the evaluation against a model
is in [its README](../../components/planner/evals/README.md).

## Troubleshooting

- **No plan arrives in Act 1.** Look at the `planner-1` lines in the
  stream. A Planner that did not start says why there (no model named, a model route with no
  typed answers, a `PLANNER_RANK_ROWS` that is no positive number), and so does a supplier
  that failed.
- **The plans arrive, and the first alternatives are not chosen for the wishes.** An invalid
  API key, or a model's answer that cannot be read, stops no plan: the Planner answers with
  code's own order, logs the failed call on its `planner-1` lines, and says in the plan's
  `note` that the wishes were not weighed.
- **The same request is planned again and again.** An activation that fails is
  redelivered, which is the broker doing its job. Stop the Planner, fix the cause named
  in its log, and start it again.
- **A component starts again and again.** Every long-running service runs under
  `restart: on-failure`, so a process that ends with a failure is started again. A component
  failing at every start, for example on a setting missing from `.env`, repeats the same
  error in the stream, with a longer pause before each new start. Stop it with
  `docker compose stop` and the service's name, correct the cause named in its log, and
  start it again.
- **Port 8001 is taken.** Change the published port of `airline-reservation-system` in
  `compose.yaml`. Nothing inside the stack uses it.
- **Ollama is slow, or a plan ignores the wishes.** A request is several model calls, and the
  ranking request is long. A request longer than Ollama's context length is cut with no error.
  See [Local models with Ollama](../../README.md#local-models-with-ollama) in the repository
  README for the GPU options and the context length.
