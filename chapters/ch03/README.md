# Chapter 3: The Business State and the Agent

The demo script that stood in for booking gives way to the Booking agent, and the trip workflow
runs end to end for the first time: a request for a trip of several items, one plan request
for each item, the plans collected, a proposal of whole trips, and the customer's choice. The
business's state is the Trip, one class in the Booking agent's component with the rules in code
and one operation per business action, each returning the one event that says what happened.
The Trip is kept in a state store, PostgreSQL from this chapter, and the activator of chapter 2,
extended by one declaration for the state, loads the Trip before every activation and commits it
after. The agent is built on ADK, the book's second framework, and its model has three turns:
the scoping turn reads the parties' words into a list of wishes, each with the parties asking
it, its strength, and where it applies; the merge turn brings the list up to date with a
change's new words, and places the wishes in force on an item new or changed; and the proposing
turn chooses the options from the plans. Code checks every wish read, and checks and prices
every option proposed by the model.

Components in play: Kafka, PostgreSQL, the Booking agent
([components/booking_agent](../../components/booking_agent)), the Planner of chapter 2 with its
two suppliers, and the audit consumer. The demo scripts stand in for the customer channel until
the Front Desk arrives in chapter 4.

Where to read the code, in the chapter's order:

- [trip.py](../../components/booking_agent/booking_agent/trip.py): the Trip, its rules, and its
  operations, plain Python with no store, broker, framework, or model in it.
- [state.py](../../lib/agentic_eda/agentic_eda/state.py): the StateStore port;
  [postgres_state_store.py](../../lib/agentic_eda/agentic_eda/postgres_state_store.py) and
  [memory_state_store.py](../../lib/agentic_eda/agentic_eda/memory_state_store.py), its two
  adapters.
- [wiring.py](../../components/booking_agent/booking_agent/wiring.py): the declarations,
  `consumes`, `produces`, `state`, and `created` (the plans, stored beside the Trip), written
  once for the app, the tests, and the evaluation;
  [app.py](../../components/booking_agent/booking_agent/app.py): the activator attached with
  them inside ADK's own app.
- [agent.py](../../components/booking_agent/booking_agent/agent.py): the custom agent's dispatch
  on the event's class, and the three `LlmAgent`s holding the model's part, `scope`, `merge`,
  and `propose`, each with operations of the Trip as its tools.
- [requests.py](../../components/booking_agent/booking_agent/requests.py): how the Trip is
  written for the model and for the Planner, and the four prompt files beside
  [prompts/\_\_init\_\_.py](../../components/booking_agent/booking_agent/prompts/__init__.py):
  `scope.v1.md`, `merge.v1.md`, and `propose.v1.md`, one for each model turn, and
  `wish_reading.v1.md`, the rules of reading one wish, rendered into the first two.
- [events/booking.py](../../lib/travel_agency/travel_agency/events/booking.py): booking's
  contracts, the four requests and the Booking agent's facts.
- [reference.py](../../lib/travel_agency/travel_agency/reference.py): the trip reference and
  the proposal reference, a trip's id as a customer is shown it.
- The customer channel, one script per act: [customer_channel.py](customer_channel.py),
  [change_of_mind.py](change_of_mind.py), [redelivered_request.py](redelivered_request.py),
  [rejected_request.py](rejected_request.py), and [second_thoughts.py](second_thoughts.py).
- [evals/README.md](../../components/booking_agent/evals/README.md): how the three turns are
  measured on a live model.

## Setup

The same `.env` as chapter 1, in the repository root. If you skipped chapter 1, follow
[its Setup section](../ch01/README.md#setup) first.

The Booking agent's model is the one named in `.env`: `BOOKING_MODEL`, or `LLM_MODEL` where it
is not set. The book's default, Claude Haiku 5.5, is the model of every measurement below. A
model with no name stops the Booking agent at start, with the reason in its log. Three more
settings of the Booking agent are read from `.env`, and all three are optional.
`BOOKING_PROPOSING_CAP` is the most alternatives shown to the proposing turn over all items,
150 where it is unset: a plan holding more is cut by equal share from the end of the Planner's
order. `LLM_TEMPERATURE` and `LLM_REASONING_EFFORT` are sent with every model call only when
set, as for the Planner. A local model needs each request to fit its context, so the Ollama
blocks of `.env.example` set the cap at 32, and the Planner's `PLANNER_RANK_ROWS` at 20, for
Ollama's context length of 32768; see
[Local models with Ollama](../../README.md#local-models-with-ollama).

The acts' dates are counted from today: Anna leaves on the first Sunday at least 21 weeks
ahead, so the Trip, which refuses a trip starting today or earlier, never finds them past. The
simulated prices change with the dates, so the amounts and hotels named below are those of one
run, on 2026-12-12, for a trip from 9 to 17 May 2027; a run on another day shows others.

The scripts wait for each answer, and stop with a message when none arrives in time: up to 60
seconds for an answer after a turn on the wishes (the request's, or that of a change stating new
words), up to 180 seconds for a proposal, and up to 30 seconds for an answer with no model
turn. These limits are sized from the times measured on Claude Haiku 5.5: a scoping turn
about 5 seconds (2026-12-06); on 2026-12-12, a plan 12 seconds an item at the
median and 30 at the most, the items planned at once; and on the same day, in the run of the
shipped prompts (36 runs), a trip's scoping and proposing turns together 21 seconds at the
median, 37 at the 90th percentile, and 45 at the most. A local model is slower, and a script
may stop before its answer arrives. The agents go on, and the audit record holds the rest.

## The demo, in two terminals

Open two terminals and change to the chapter directory in both:

```sh
cd chapters/ch03
```

The **first terminal watches** for the whole demo. The **second terminal acts**: every
command in the acts below runs there. In the watch stream, every line is prefixed with the
component it came from, and every event appears as a card.

### Terminal 1: start the system and watch

Build and start the stack: Kafka, PostgreSQL, the Booking agent, the Planner, the two
simulators, and the audit consumer. The first run builds five images and can take several
minutes; later runs reuse the build cache:

```sh
docker compose up -d --build
```

Then follow the conversation for the rest of the demo. Ctrl-C detaches without stopping
anything:

```sh
docker compose --profile demo logs -f demo demo-change demo-redelivered \
    demo-rejected demo-wishes booking-agent planner audit-consumer
```

Wait for `BookingAgent is subscribed and waiting for events` and the same line from
`PlannerAgent` and `AuditConsumer` before the first act. Kafka's routine fresh-start reports,
explained in chapter 1's README, may precede them. On a fresh broker a `Topic log not found in
cluster metadata` line may also follow the first RECEIVED card, when the first report of a
received event creates the `log` topic. It is routine, like the others. An act started before
the three lines appear stops after a minute with a line such as `no booking.TripCreated or
booking.TripRequestRejected arrived in 60 seconds`: a component reads only what is published
after it first subscribes, so the act's request never reaches the Booking agent, and running the
act again once the three lines appear is enough.

## Act 1: a trip of five items, proposed and selected

In the second terminal, start the first conversation. Anna flies from New York and David from
London; they meet in Madrid, fly on to Lisbon together, and each flies home eight days after
Anna leaves.
The trip is five items: Anna's flights, David's flights, the flight they share, a stay in
Madrid, and a stay in Lisbon, every date fixed. The application also takes flexible dates, a
window of up to three days each way on a journey or on an end of a stay, shown by no act of
this chapter. The request holds the wishes of both parties in their own words, and a budget on
the whole trip, at most 4,500 USD, as a liking:

```sh
docker compose --profile demo up -d --build --force-recreate demo
```

Observe in the watch terminal, in order:

1. `demo-1` prints the request in words, then a PUBLISHED card for `booking.TripRequested`.
   Its `partitionkey` is the customer's id, `1` in every script, and its data has no trip id:
   no trip exists yet. The data holds two parties, Anna and David, five items, each naming its
   parties, one budget, and the wishes as one text.
2. `booking-agent-1` receives it. The Trip's `open` operation checks the rules in code, and
   the scoping turn runs: one model request, answered by one call of the Trip's `scope_wishes`,
   which records the list of wishes read from the text. Each wish holds its words, the parties
   asking it, its strength (`must`, `important`, or `nice to have`), and the items it applies
   to, or the whole trip. Code checks every wish and generates its id: `w1`, `w2`, and on, never
   used twice in a trip. Then `booking-agent-1` publishes `booking.TripCreated` with a
   `trip_id` of 1 (or the next free number: the store assigned it), a `trip_reference`, the
   same id in the form shown to a customer, `4SZLCW` for trip 1, and the list of wishes as
   read. Five `planning.PlanRequested` are published with it, one for each item, from the same
   activation.
3. `demo-1` prints the list, one wish a line: its id, its strength, the parties asking it, where
   it applies, and its words. A careful reader reads four wishes: `w1`, Anna's wish to fly
   nonstop, a must, asked by Anna, on items 1 and 3, her own flights and the flight shared by
   both parties; `w2`, David's wish for the cheapest fare, on item 2; and `w3`, a quiet hotel
   on item 4, and `w4`, a hotel with a pool on item 5, each asked by both parties. Then
   `demo-1` prints each plan request under its lane, as in `The plan request in lane [1,5]:`,
   with its own wishes, a must followed by `(a must)`. Booking orders each item's planning in
   a lane of the trip and the item, so the lane `[1,5]` is trip 1's item 5. The budget covers
   every item, so it is no item's, and no plan request carries a price range.
4. `planner-1` plans the five items at once, and each plan arrives as `planning.PlanProposed`.
   `booking-agent-1` records each answer on the Trip, in an activation of its own, and stores
   the plan as a row of the `plans` table in the same transaction as the Trip. While other
   answers are awaited, the activation publishes nothing and logs `answered nothing to ...:
   answers of other items are awaited`.
5. The five answers of one trip arrive within seconds of each other, under five keys, so their
   activations run at once and each loads the Trip. Where two of them load the same version,
   the store refuses the second commit, and `booking-agent-1` logs `the commit for
   planning.PlanProposed ... was refused (...); the activation runs again on the committed
   state`. This is the version check: a commit names the version read by its activation, and
   the store refuses it when another commit came first. The activation then runs again on the
   Trip as committed, finds the other answer recorded, and records its answer beside it.
   Whether the line appears depends on how close together the plans arrive. The library's
   integration gate (`lib/agentic_eda/integration.sh`) delivers several answers of one state
   at once on every run and checks that each is recorded, and it checks the activation of a
   refused commit running again.
6. The activation recording the last answer combines: code computes whether any combination
   of one fare an item is valid, its dates lining up, and computes the cheapest, the fastest,
   and the one of best-value fares. Then the proposing turn runs: one model request holding
   every item's alternatives with their fares, each fare under a code, and the model calls
   the Trip's `present` with its options, each naming one fare for every item. Code checks
   each option, adds up its total, and states every soft limit passed by it. `booking-agent-1`
   may log `agentic_eda.adk: the LLM's call of present was refused: option 1: the dates do not
   line up: stay 4 checks in on ...`: the model proposed an option whose stay does not begin on
   the night of its flight's arrival, the Trip's code refused the call with the reason, and the
   model proposes again in the same turn. The proposal published is the one accepted by the
   code. `booking-agent-1` publishes `booking.ProposalReady` with its `proposal_reference`, the
   trip reference and the proposal's number within the trip (`4SZLCW-1`).
7. `demo-1` lists the options, each with its total, its picks, and what it breaks: `gives up`
   for a wish not met, in the wish's own words, quoted, and with the names of the parties left
   without it, copied by code from the id and the numbers named by the model, and
   `passes the soft limit on the whole trip` for the budget passed, with the amount computed by
   code. A budget has no number: no two budgets of a trip cover the same items, so a budget is
   named by what it covers. An option breaking neither says `breaks nothing`. The suggestions
   follow, where the proposal names any.
8. The customer selects the first option breaking nothing. A model may propose none; the
   script then prints `Every option of the proposal breaks something` and selects the first.
   `demo-1` prints a PUBLISHED card for `booking.OptionSelectionRequested`, and
   `booking-agent-1` answers `booking.ItineraryApproved` with no model call. `demo-1` prints a
   green ✔ and two commands.

Every event from the request on carries the same `correlationid`, and from
`booking.TripCreated` on, each one's `partitionkey` is the trip's id, or the lane of the trip
and the item for planning's events. Each event of the Booking agent and the Planner carries
the trip's id as its `subject`, and the script's requests carry none. The script sets its
own requests' `correlationid` and key; on the agents' events, the Booking agent hands only
each plan request's lane, and the activator sets the rest. Run the first printed
command to count the workflow's events in the audit record:

```sh
grep <correlationid> data/audit.log | wc -l
```

Run the second to read the Trip in PostgreSQL. The `version` counts the commits of the trip:
7, one for the request, one for each of the five answers, and one for the selection. A commit
refused by the version check is not counted, since its activation ran again and committed once.
The `state` column, left out here, is the Trip as the activator last committed it:

```sh
docker compose exec postgres psql -U agency \
    -c "select id, state->>'status' as status, version from trips where id = <trip_id>"
```

A different model may read the wishes differently, or choose other options. A different model
may also read who asks a wish, or its strength, differently: the list printed by `demo-1` shows
what it read. The script follows booking's answers whatever they are, and every event is in the
audit record.

## Act 2: a limit passed, then raised

A second conversation, on the same trip with one more budget, a liking: a highest total of
1,000 USD on the stay in Lisbon. Every hotel in Lisbon with a pool costs more than that for the
trip's nights, on any day the act runs; the demo script (`demos.sh`, below) checks it on the
trip of every week over two years. The customer knows no hotel's price in advance, and reads it from the
proposal, as a real customer would:

```sh
docker compose --profile demo up -d --build --force-recreate demo-change
```

Observe in the watch terminal, after the request and the trip as in Act 1:

1. `demo-change-1` prints the plan request of item 5, in a lane such as `[2,5]`, with a
   price range, `at most 1,000.00 USD, a liking`. A budget covering exactly one item is that
   item's price range and goes to the Planner with the item's wishes, so the Planner marks
   every hotel above it as breaking it. The other four plan requests are those of Act 1.
2. A soft limit decides nothing about validity: every combination is still valid, and the
   proposal holds tradeoffs, each saying what it breaks. An option with a hotel with a pool
   passes the soft limit on the stay in Lisbon, with the amount; an option within the limit
   gives up the pool. With fewer than three options breaking nothing, the model names
   suggestions of the list computed by code, such as the dates a day earlier or a day later,
   or a wish left out.
3. The customer reads the option with a hotel with a pool and how far it passes the limit,
   and raises the limit by that amount, rounded up to the next hundred, in their own words. On
   2026-12-12, the option with The Hidden Laranjeira, at 1,451.92 USD for the four nights and
   the two rooms, passed the limit by 451.92 USD, and the customer wrote `We can spend 500 more
   on the hotel in Lisbon: the pool matters to us.` `demo-change-1` prints a PUBLISHED card
   for `booking.TripChangeRequested`, holding the whole requirements with the limit raised,
   the number of the revision read when they were composed, and the customer's words as the
   reason. A model may leave the pool out of every option passing the limit: the script then
   says so and takes the option passing it by the least. With no option passing the limit, the
   script says so and stops.
4. `booking-agent-1` checks the change and publishes `booking.TripChanged` with one
   `planning.PlanRequested`, for item 5 alone: the limit is item 5's price range, so only that
   item's brief changed, and the plans of the other four items stand. The change states no new
   words and adds or changes no item, so no model turn runs before the planning, and
   `demo-change-1` prints the list of wishes unchanged.
5. The new plan of item 5 arrives, and the activation recording it combines with the four
   plans kept and runs the proposing turn. `demo-change-1` lists the options of the second
   proposal (a hotel with a pool now within the raised limit, The Hidden Laranjeira within
   1,500 USD on that run), prints a line such as `1 plan request(s) after the change, in
   lane(s) [2,5]`, and selects one as in Act 1.

The customer could have answered the first proposal otherwise. Approving a tradeoff as it is
plans nothing: `booking.ItineraryApproved` follows at once, with the limit passed. Taking the
suggestion of the dates a day earlier plans all five items again: the stays link every item
to the others by their dates, so the suggestion moves them all, and every item's brief holds
its dates. And since a budget covering exactly one item is that item's price range, a
change adding or dropping an item can leave another budget covering one item alone, and that
item is planned again with its new price range.

## Act 3: a request delivered twice

A third conversation, whose request is published twice with the same id, as a broker that
promises at-least-once delivery may deliver it:

```sh
docker compose --profile demo up -d --build --force-recreate demo-redelivered
```

Observe in the watch terminal:

1. `demo-redelivered-1` prints two PUBLISHED cards with the same `id`.
2. `booking-agent-1` prints two RECEIVED cards and one `booking.TripCreated`. For the second
   delivery it logs `already handled`: the store keeps the request's event id under a unique
   index, so the redelivery found the trip created by the first delivery, and the event's id was
   already recorded against it. No second scoping turn runs.
3. The plans and the proposal arrive as in Act 1, the script lists the options, prints a green
   ✔, and stops with the command below.

Read the trip's row: one trip, at status `proposed`, its `version` counting the commits of the
trip:

```sh
docker compose exec postgres psql -U agency \
    -c "select id, state->>'status' as status, version from trips where id = <trip_id>"
```

## Act 4: a request the Trip refuses

Send a request whose first item has its journeys out of order, the way home first:

```sh
docker compose --profile demo up -d --build --force-recreate demo-rejected
```

Observe in the watch terminal:

1. `demo-rejected-1` prints a PUBLISHED card. The event is valid against its contract, so the
   activator lets it through to the agent.
2. `booking-agent-1` publishes `booking.TripRequestRejected` under the customer's key, its
   `reason` naming the broken rule: `journey 2 of item 1 departs before journey 1`. The Trip's
   `open` operation checked the rules in code; no model was asked, no trip was opened, and
   planning was never asked.

Chapter 2's malformed request stopped at the boundary, where the contract is checked. This one
passed the boundary and stopped at the Trip, where the rules are. The activator had created the
trip's row before the activation, as it does for every request, so a row at status `new`
remains, with the request's event id recorded against it: a redelivery of the refused request
is refused once.

## Act 5: second thoughts on the wishes

A fifth conversation, on the trip of Act 1. Two changes follow its first proposal. First Anna
writes that a stop on her flights is fine after all: the change states her new words alone,
with the requirements as they stand, and names Anna as the party writing them. Then David
cannot come: the change states the requirements without him and without his own flights, and
no words. The words go to the model, and the structure goes to code:

```sh
docker compose --profile demo up -d --build --force-recreate demo-wishes
```

Observe in the watch terminal, after the request, the trip, and the first proposal as in Act 1.
The ids below are those of a careful reading of Act 1's words; the script prints the list read
by your model:

1. `demo-wishes-1` prints the list in force before the change, as `booking.TripCreated`
   carried it, then a PUBLISHED card for `booking.TripChangeRequested`. Its data holds the
   whole requirements as they stood, the number of the revision read, Anna's words in
   `preferences`, `written_by` naming party 1, and an empty `withdrawn_wishes`.
2. `booking-agent-1` runs the merge turn: one model request holding the wishes in force, each
   under its id, and Anna's new words, answered by one call of the Trip's `merge_wishes` with
   three lists: the wishes added, the wishes changed under their ids, and the ids withdrawn. Code
   checks every id and every wish. A careful reader withdraws `w1`, Anna's wish to fly
   nonstop, since her words say its contrary, and every other wish stands with its id.
   `booking-agent-1` publishes `booking.TripChanged` with the list in force, and a
   `planning.PlanRequested` for each item whose wishes changed: items 1 and 3, Anna's own
   flights and the flight shared by both parties.
3. `demo-wishes-1` prints the list after the change, what the change did to it by id
   (`w1 is no longer in force`), the seconds from the change to `booking.TripChanged`, the
   plan requests, the second proposal, and a line such as `2 plan request(s) after the change,
   in lane(s) [6,1], [6,3]`. A model may also read the words as making `w1` nice to have, and
   change it under its id: items 1 and 3 are planned again all the same, their briefs now
   saying `(nice to have)`.
4. `demo-wishes-1` prints the list again, then a PUBLISHED card for the second
   `booking.TripChangeRequested`: one party, Anna, and four items, numbered 1, 3, 4, and 5 as
   before, with Anna alone on the flight to Lisbon and on both stays. Its `preferences` is
   empty, and so is its `withdrawn_wishes`.
5. `booking-agent-1` publishes `booking.TripChanged` with no model request: the change states
   no new words, and an item losing only a party who left needs no wish placed again, so no
   merge turn is due. The Trip's code drops `w2`, David's wish for the cheapest fare, asked by
   him alone, and takes David's name off `w3` and `w4`, each keeping its id and its words.
   Three plan requests follow, for items 3, 4, and 5, whose people changed; item 1, Anna's own
   flights, keeps its plan.
6. `demo-wishes-1` prints the list after the change, what the change did to it (`w2 is no
   longer in force`, `w3 is now asked by Anna`, `w4 is now asked by Anna`), `No model was
   asked` with the seconds of both changes, the plan requests, the third proposal, and a line
   such as `3 plan request(s) after the change, in lane(s) [6,3], [6,4], [6,5]`, then selects
   an option as in Act 1.

The two changes differ in kind, not in size. Words about wishes must be read, so they go to the
model, and code checks its answer. Who takes part is structure, so code alone brings the list
up to date, the same way on every run and with no model request.

## The refused commit

Two activations of one trip can run at once: the answers of several items, as in Act 1, or a
customer's request arriving while an answer is handled. Each loads the Trip with its version
and commits with the version read. The store refuses a commit whose version has moved, so
the later of the two changes nothing and publishes nothing; the activator waits a random time
of up to 100 ms, loads the Trip again, and runs the activation again on the committed state, up
to five times. When the other activation has already handled the same event, the rerun finds
it handled and ends with no model call. The cost is the refused run: a model turn held by it
is spent for nothing, and its rerun asks the model again where the committed Trip still needs
a turn. Chapter 5 teaches this pattern.

## The proposing turn in one pass

The model chooses its options from one request and presents them in one call, and code checks
and prices every option presented: on 2026-12-12, on Claude Haiku 5.5 and the same 36 runs,
one pass put the right option first in 33 runs against 34 for a turn pricing its combinations
first with a tool, worded no option as within a limit passed by it (against one), and cost about
0.29 USD against 0.51, with a median of 18 seconds a run against 27, so the simpler turn was
kept.

## What it costs and how long it takes

Measured on Claude Haiku 5.5 on 2026-12-12, on Anna and David's trip, in the run of the shipped
prompts (36 runs): of Booking's three turns, the scoping turn and the proposing turn together
about 0.8 cents a trip (about 0.30 USD over the 36 runs), 21 seconds at the median, 37 at the
90th percentile, and 45 at the most; the Planner about a quarter of a cent and 12 seconds an
item at the median (182 plan requests, 74 of them planned, about 0.18 USD). A proposing request
at the default cap of 150 held 72,000 to 147,000 characters, about 35,000 to 68,500 input
tokens. The merge turn runs only where it is due, on a change stating new words or adding or
changing an item while a wish on items is in force. In the run of Act 5 on 2026-12-14,
`booking.TripChanged` came 1.3 seconds after the change stating Anna's words, against 0.0
seconds after the change removing David; over the 27 runs of the evaluation's merge cases on the
same day, a merge turn took about 3,200 input and 570 output tokens and 2.5 seconds at the
median, about 0.06 cents. The five acts on that model cost about 12 cents in all, an estimate
from the measured cost of each turn and each plan, since the stack keeps no token record.
Chapter 11 weighs cost and time against each other.

## What the design does not do

- **The trip's shape is given by the caller.** The requirements name the items, and the
  Booking agent composes one fare of one alternative for each item named, never a choice
  between two shapes of the trip.
- **A price spanning items is not modelled.** Each fare is priced on its own item, and an
  option's total is the sum of its picks' fares.
- **One currency.** A budget and a price are compared as amounts, with no conversion: the
  simulated suppliers price in US dollars.
- **Code verifies days and limits,** not times of day, places, or whether a wish is met. A
  flight's landing time is not checked against a stay. Whether an option passes a soft limit
  is code's, in `broken_limits`; whether it meets a wish is the model's reading, in `gives_up`,
  each entry a wish by its id and the parties left without it. Code refuses an entry naming no
  wish in force or a party not asking the wish, and checks no more: a wish left out goes
  unnoticed. A downside that is no wish stands in the option's rationale.
  A must on a wish is a weight for the models and a filter in the Planner, never a check of
  code.
- **Windows of three days** each way at most, on a journey or on an end of a stay.
- **Each proposing request shows at most 150 alternatives** by default, with their fares.
  Plans holding more are cut to it by equal share from the end of the Planner's order.
- **No budget per party.** A budget covers everything, kinds of items, or items.
- **The cap can be passed on a very large trip.** The alternatives always kept (those of code's
  combinations and, on a reopened trip, of the earlier choice) are up to six an item, so from
  26 items they can pass 150.
- **The earlier choice is kept by the model, not by code.** On a trip reopened after an
  approval, the request names the earlier picks and the prompt asks for them. Code computes the
  valid combination closest to them and shows it, but not after a rejection of the requirements
  in force: code reads no word of the customer, so it cannot tell which picks were refused. For a
  wish added or changed since the approval, code counts the Planner's marks of the wishes broken on
  its items. A mark names no wish, so where one is left on the fare chosen, the model decides.
  Nothing refuses a proposal leaving an earlier pick out.
- **A rejection's reason does not reach the Planner.** It is shown to every later proposing
  turn of the trip. A reason meant as a lasting wish is sent as new words in a change, and the
  merge turn adds it to the list.
- **Who shares a room is not modelled.** A stay states a number of rooms for all its
  parties, one room a party where none is stated, and a plan holds stays of one number of
  rooms.
- **The Trip's record grows and is never trimmed.** Every proposal keeps a copy of each
  option, and every revision, proposal, and rejected option stays for the life of the trip.
- **A change after approval reopens the trip.** Nothing is reserved before chapter 7, so an
  approval fixes nothing: after a change the customer chooses again, and an offer accepted
  before may have expired or changed its price.

## Built here, and not taught in this chapter

- **How dates line up.** A stay checks in on the earliest first night of its parties and
  checks out on the day the latest last night ends, each read from the flights at its ends;
  code checks every combination this way, and a party's items not linked to each other are not
  checked against each other.
- **How combinations are computed and cut.** Code finds whether any combination is valid, the
  cheapest, the cheapest on the dates asked for, the fastest, the one of best-value fares, and,
  on a reopened trip, the closest to the option approved (on the items with a wish stated since
  the approval, the fewest wishes broken, as marked by the Planner, unless the pick approved was
  marked already; then the most flights and hotels kept, the flights of a ticket counted journey
  by journey; then, where the dates or the rooms asked for changed since the approval, the most
  kept on other days or with other rooms; then the most items on the same terms), exactly, by
  pruning. A soft limit passed by the option approved and unchanged since is no reason to
  replace its picks. Past a limit of work, code cuts the alternatives by equal share, and "no
  combination is valid" then holds of those examined.
- **The cap of the proposing request.** `BOOKING_PROPOSING_CAP` bounds the alternatives shown,
  and the request says, item by item, how many were cut.
- **Planning again for expired offers.** An offer lapses after 30 minutes. A plan whose offers
  lapsed is asked for again before a proposal, and a selection of an option with an expired
  offer is refused, with its items planned again.
- **How a rejected option is recognised.** A rejected option is kept with its fares' offer ids
  and codes, and a later proposal on the same requirements may not present it again.
- **A change after approval.** A change is accepted on an approved trip like any other, and the
  trip leaves `approved`; the next proposal names the earlier choice.
- **The fallback of a model turn.** A turn ending with no accepted call, or a model call
  failing after its retries and its fallback model, ends by code's rule: the scoping turn
  records the whole text as one wish asked by every party, judged across the trip, of strength
  `important`; the merge turn keeps the wishes as code left them and records the new words, if
  any, as one such wish; and the proposing turn presents code's own combinations or asks code's
  question, saying that the wishes were not weighed.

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
filter is kept in the URL, so a reload or a bookmark keeps it. Choosing one conversation in
the list shows its events and their receptions alone. The page opens on the events from the
moment of opening, and **Start from now** does that again; choosing a workflow in the list
shows it whole, even one run earlier.

Act 3's request, published twice with one id, is one bubble with a `×2` mark, and its two
receptions by the Booking agent are one arrow with a `×2` mark.

The Booking agent, the Planner, and the demo scripts carry `REPORT_RECEIVED_EVENTS: "1"` in
`compose.yaml`: each event received by them is reported on the `log` topic, so the dashboard
draws them as receivers. The audit consumer carries no such setting and is not drawn. More
about the dashboard is in [its README](../../components/event_dashboard/README.md).

## Shutting down

Stop and remove all of the chapter's containers, the dashboard's included. Kafka keeps its
events inside its container, so a plain `down` already discards them. Add `--volumes` to also
discard the trips in PostgreSQL and Ollama's downloaded models:

```sh
docker compose --profile demo --profile dashboard down
```

The audit record in `data/audit.log` stays on disk. Delete it to start the next run clean. To
write the audit record to another directory, set `AUDIT_DIR` in the shell before `up`.

## The whole demo in one command

`demos.sh` runs the five acts from start to end, with the commands given above, and checks
that each act ends as described: it reads the events on the broker, the trips and the plans in
PostgreSQL, and the audit record, not the stream. A scripted model takes the place of the
Booking agent's model and of the Planner's, so the script needs no `.env` and no key, and every
run has the same outcome. The script also starts the event dashboard with the command given
above, before the acts, and checks its history: every event of the five acts published, and
received by the Planner or the Booking agent where either one consumes its type and by each
demo script. It starts the dashboard again after the acts and checks the same history, read
back from the broker, in time order. It checks the three partitions of each topic, and asks the
two simulators, as the Planner asks them, for the acts' fixed amounts on the trip of every week
over two years: Act 1's budget holds the cheapest fare of each item meeting its wish, and every
hotel in Lisbon with a pool passes Act 2's limit. The script runs as a Compose project of its
own, `ch03-demos`, with no host port, so a demo and a dashboard started by hand keep running
beside it. Its audit record is written to a temporary directory, never to `data/`, and its
trips to a database of its own, removed at the start of every run. Once the images are built,
a run takes one to three minutes:

```sh
./demos.sh
```

With `--real`, the same acts run on the model of your `.env`, at that model's cost and pace.
Each act is then checked against the events and the states named above alone, never against
the wishes read or the options chosen, since your model may read and choose otherwise. The
dashboard and the partitions are left out, since `compose.yaml` publishes the dashboard's port
and your `.env` may set another count of partitions. With
Ollama in Docker, the first such run downloads the model again, into a volume of the
`ch03-demos` project:

```sh
./demos.sh --real
```

## Tests

Run every chapter 3 test suite, each inside its component's own image, with no Kafka, no model,
no API key, and no `.env`:

```sh
./test.sh
```

The Booking agent's suite runs the workflow through the activator on the in-memory broker and
the in-memory state store, with a scripted model and the scripted Planner's answers: each turn,
each request, each answer and its refusals, and the version check. The library's PostgreSQL
adapter is tested against a database started by the test runner.

The README's demo, the event dashboard's history of it, and the acts' fixed amounts are
checked by `demos.sh` (The whole demo in one command, above). Two mechanisms of the event
library behind the Booking agent are checked by the library's integration gate,
`lib/agentic_eda/integration.sh`, in a small application of another business: several answers
of one state delivered at once, each one recorded; and a replica paused for longer than Kafka
waits for a consumer, in the middle of an activation, beside a second replica. The other
replica takes its partitions and commits; the paused one wakes, has its own commit refused by
the store, runs the activation again on the committed state, finds the answer handled, and
states nothing.

## Troubleshooting

- **The Booking agent fails on a database from an earlier run.** A trip stored by an earlier
  version of the chapter has another shape, and the tables recording the handled events and
  the plans may be missing or differ. On a stack started on an earlier build and rebuilt
  with `up`, never brought down, the earlier build's events not yet handled at the rebuild are
  refused too: the Planner rejects such a plan request as never valid, and the Booking agent
  logs that such a plan names no Trip, its `subject` missing. An option stored or published
  by an earlier build with its wishes given up in words is refused as well: `gives_up` holds
  entries, each a wish and the parties left without it. A stack holding the data of an
  earlier build needs a fresh start. Stop the stack, delete the volume of its database (every
  trip in it is lost; Ollama's downloaded models stay in their own volume), and start the
  stack again:

  ```sh
  docker compose --profile demo --profile dashboard down
  docker volume rm ch03_postgres-data
  ```
- **Nothing follows the request.** Look at the `booking-agent-1` lines in the stream. A
  database it cannot reach shows up at startup, and so does a model with no name.
- **The options are chosen by rule.** A model call failing after its retries, or a turn ending
  with no accepted call, ends in code's own answer, with a rationale saying the wishes were not
  weighed, and `booking-agent-1` logs which turn ended so. Correct the model's settings in
  `.env` and start the stack again.
- **A component starts again and again.** Every long-running service runs under
  `restart: on-failure`, so a process that ends with a failure is started again. A component
  failing at every start, for example on a setting missing from `.env`, repeats the same error
  in the stream, with a longer pause before each new start. Stop it with `docker compose stop`
  and the service's name, correct the cause named in its log, and start it again.
- **Ollama is slow, or a proposal ignores the wishes.** A trip is several model calls, and the
  Planner's ranking request and the proposing request are long. A request longer than Ollama's
  context length is cut with no error. See
  [Local models with Ollama](../../README.md#local-models-with-ollama) in the repository README
  for the GPU options and the context length.
