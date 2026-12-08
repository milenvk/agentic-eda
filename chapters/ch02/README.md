# Chapter 2: Core Messaging Mechanics

Chapter 1's round trip, on a real agent. The plain Planner is replaced by a LangGraph
graph. Nothing outside it changes: the same two events, the same broker, the same audit
consumer. The new Planner knows nothing about events. An activator, attached to the app
hosting it with one line, validates each `planning.PlanRequested` against its contract,
hands the agent a typed request, validates the agent's answer, and publishes it as
`planning.PlanProposed` with the request's `correlationid`, its `causationid`, and a
`partitionkey` of two fields, the trip and the item: a plan is asked for and answered per
item, and the items of one trip are planned side by side.

Components in play: Kafka, the Planner agent
([components/planner](../../components/planner)), its two suppliers,
the Airline Reservation System simulator
([components/airline_reservation_system_sim](../../components/airline_reservation_system_sim),
REST) and the Hotel Reservation System simulator
([components/hotel_reservation_system_sim](../../components/hotel_reservation_system_sim),
MCP), and the audit consumer ([components/audit_consumer](../../components/audit_consumer)).
The demo scripts stand in for the Booking agent, planning's caller, until it arrives in
chapter 3.

Where to read the code, in the order the chapter teaches it:

- [agent.py](../../components/planner/planner/agent.py): the LangGraph
  graph, knowing nothing of events; and
  [app.py](../../components/planner/planner/app.py): the app hosting it,
  with the one block declaring what the agent consumes and produces and attaching the
  activator.
- [events/planning.py](../../lib/travel_agency/travel_agency/events/planning.py): the two contracts, as code.
- [graph.py](../../components/planner/planner/graph.py): the agent
  itself, with no event, broker, or attribute anywhere in it.
- [request_trip.py](request_trip.py): a trip's requests published with their workflow's
  label, each with its item's key.

## Setup

The same `.env` as chapter 1, in the repository root. If you skipped chapter 1, follow
[its Setup section](../ch01/README.md#setup) first.

The Planner asks its model for a typed answer at most twice per request: the limits of the search,
and the offers to put first. Its model is the one named in `.env`: `PLANNER_MODEL`, or
`LLM_MODEL` where it is not set. The book's measurements of the Planner's order step were
made on Claude Haiku 5.5; each agent's requirements of its model, and the models measured
on each step, are in
[design/04_implementation_design.adoc](../../design/04_implementation_design.adoc), under
"What an Agent Requires of Its Model". A route unable to give a typed answer stops the
Planner at start, with the reason in its log.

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
from `AuditConsumer` before the first act. Kafka's routine fresh-start reports, explained
in chapter 1's README, may precede them.

The airline simulator's API is browsable while the stack runs, at
<http://localhost:8001/docs>. Every flight and every room is generated from one seeded
world of cities on six continents, so the same search finds the same offers at the same
prices on every run, on any machine.

## Act 1: the same round trip, on a real agent

In the second terminal, send the running example's requests: New York to Lisbon for two,
with three days in Madrid on the way. The trip is three items, each planned on its own
request: the flights on one ticket of three journeys, a stay in Madrid, and a stay in
Lisbon:

```sh
docker compose --profile demo up -d --build --force-recreate demo
```

Observe in the watch terminal, in order:

1. `demo-1` prints three PUBLISHED cards for `planning.PlanRequested`, one per item. Two
   attributes are new since chapter 1: a `correlationid`, generated by the script as the
   label of this workflow and the same on all three, and a `partitionkey`, read from the
   request's `trip_id` and `item` fields together, such as `[1764000000000000000,2]`.
   Chapter 5 explains what the `partitionkey` is for.
2. `planner-1` prints a RECEIVED card for each, with the same event ids. Between a request's
   card and its plan's, the graph runs: a first node reads the item's kind and routes to
   the flights specialist or the stays specialist; the specialist's planner node asks the
   LLM for the limits of the search (a limit only for a wish stated as a must), the search
   queries the simulator, a validator checks in code that each journey departs after the
   one before it lands and that every offer is still valid, and the rank node asks the LLM
   which offers to put first. The ticket of three journeys has more whole tickets on its
   dates than the 100 shown to an LLM at once, so the LLM is shown each journey's offers
   apart and code builds the tickets.
3. `planner-1` prints a PUBLISHED card for `planning.PlanProposed` for each item. Its
   `correlationid` is the request's, its `causationid` is the request's event id, and its
   `partitionkey` is the request's, the trip and the item. The agent set none of them: the
   activator did. The card's `alternatives` row shows how many alternatives the plan holds
   and the start of the first one, since a row is clipped to one line.
4. `demo-1` receives each plan, matched to its request by `causationid`, lists the first
   five alternatives with their totals, and prints a green ✔. The plan puts first the
   offers named by the LLM for the travellers' wishes, then every other offer, cheapest first,
   up to 64; the cheapest, the fastest, and the best value on the dates asked for are always
   among them. Which offers come first, and the reasons given, are the LLM's judgement and
   can differ from one LLM to another; the offers and their prices are the same on every run.

While the Planner works, `demo-1` prints `Still waiting for 3 plan(s)...` every 15 seconds.

Chapter 1's script matched its reply by a `request_id` field inside the data. That
convention is gone: the workflow's label and the event's cause now travel in the envelope,
where every component can read them without knowing any event's data.

## Act 2: a malformed request stops at the boundary

Send a request that breaks its contract in three places: no journey, no adult, and a
budget that is not money:

```sh
docker compose --profile demo up -d --build --force-recreate demo-malformed
```

Observe in the watch terminal:

1. `demo-malformed-1` prints a PUBLISHED card. The broker takes the event: a broker moves
   bytes, and no contract is checked there. The card has no `partitionkey`, because this
   script writes a plain dictionary through the port and no contract class supplies a key.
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
   `correlationid`, and each request has a `partitionkey` of its own.
2. `planner-1` prints the RECEIVED cards before the PUBLISHED cards. Every item has a
   partition key of its own, so no item waits for another, of the same trip or not.
3. The plans arrive as each item's planning finishes, each is matched to its own
   request, and `demo-overlapping-1` prints a `grep` command for each workflow.

The audit record now holds the two workflows interleaved. Pull one of them out by copying
the command printed for it by `demo-overlapping-1` (a `grep` for the workflow's
`correlationid` in `data/audit.log`) into the second terminal.

The lines returned are the trip's requests and the plans answering them, and each plan's
`causationid` is its request's `id`. Each line is one event as JSON and can
run to a few thousand characters, with `correlationid` and `causationid` at its end. A longer workflow is read the same way:
`correlationid` says which workflow an event belongs to, and `causationid` says what caused
what within it.

## Shutting down

Stop and remove all of the chapter's containers. Add `--volumes` to also discard Kafka's
stored events and Ollama's downloaded models:

```sh
docker compose --profile demo down
```

The audit record in `data/audit.log` stays on disk. Delete the file to start the next run
with an empty record.

## Tests

Run every chapter 2 test suite, each inside its component's own image, with no Kafka, no
model, no API key, and no `.env`:

```sh
./test.sh
```

Each component's suite tests its own side against a stand-in. The last suite,
`tests-planner-with-suppliers`, is where the sides meet: it runs the Planner's clients,
and then the whole graph with a scripted model, against both running simulators.

## Troubleshooting

- **No plan arrives in Act 1.** Look at the `planner-1` lines in the
  stream. An invalid or missing API key shows up there, and so does a model's answer
  that failed validation.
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
- **Ollama is slow.** A request is several model calls. See
  [Local models with Ollama](../../README.md#local-models-with-ollama) in the repository
  README for the GPU options.
