# Chapter 4: Conversational Channels, Polyglot Contexts, and External Boundaries

A customer plans a trip in the web chat, and may go on by SMS. A channel is a thin edge: it
publishes each of the customer's messages as an event and carries the stored entries of its own
back, the chat channel on a socket and the SMS channel as texts to the customer's phone. The
Front Desk, an agent on PydanticAI, has no route of the customer's at all. It answers each
message in two activations: the first stores the message with no model and publishes
`customer.MessageReceived`, and the second, on that event of its own, runs the model's
turn. So the message is in the store before any model reads it, and a turn answers every
message of the customer stored before it starts and not yet answered. A turn crossing into
the booking context publishes one of booking's typed requests, written by the tools' code from
the trip read in TripsView, so the Booking agent of chapter 3 reads no conversation and runs
unchanged. A selection is restated by code and confirmed by the customer's next message, on a
pending selection set, sent and ended by code alone, each change told in a record. Booking's
facts come back to the customer under their own types, each told by code's own text on the
channel of the reply that sent the request. A channel changes form, never substance: each one
declares its form as data, the Front Desk writes its replies and the record of a proposal to that
form, and the channel shows the fields of an entry by means of its own.

Components in play: Kafka, PostgreSQL, the chat channel
([components/chat_channel](../../components/chat_channel)) on `http://localhost:8000`, the SMS
channel ([components/sms_channel](../../components/sms_channel)) on `http://localhost:8003`, the
Front Desk ([components/front_desk](../../components/front_desk)) with its customers and their
messages in the state store, TripsView ([components/trips_view](../../components/trips_view))
reading the Booking agent's trips, chapter 3's Booking agent and Planner with the two
suppliers, and the audit consumer. The destination and support components of the chapter's
design are not built yet: the Front Desk's two tools for ideas and for support publish their
requests, and nothing answers them yet.

Where to read the code, in the chapter's order:

- [chat_channel/app.py](../../components/chat_channel/chat_channel/app.py): the four routes,
  the event published for a customer's message, the socket, and the frame of an entry, built
  from the stored row's fields with no event in it;
  [page.py](../../components/chat_channel/chat_channel/page.py), the chat page, placing each
  entry by its kind, a record's quoted parts apart (a party's name in the record of what was
  sent among them), its ask for a yes in a paragraph of its own, and a marker for each request
  sent, from a table of its own; and
  [live_relay.py](../../components/chat_channel/chat_channel/live_relay.py), the port carrying
  a message's `seq` to each replica holding a socket of the customer.
- [sms_channel/app.py](../../components/sms_channel/sms_channel/app.py): the webhook for a text
  of a customer's phone, with its answer to an unknown number, and the sending of an entry;
  [rendering.py](../../components/sms_channel/sms_channel/rendering.py), an entry's text
  written from the stored row's fields by the channel's own tables, the words of an ask among
  them; and
  [segments.py](../../components/sms_channel/sms_channel/segments.py), a text split into
  segments of up to 160 characters.
- [events/customer.py](../../lib/travel_agency/travel_agency/events/customer.py): the customer
  context's contracts, with the form of each channel (`Form` and `FORMS`): the most characters of
  the model's words, and whether the record of a fact is written in full or in brief.
- [front_desk/app.py](../../components/front_desk/front_desk/app.py): the one activator, its
  declarations, and the two stores of one journal, the customers and their messages.
- [front_desk/turns.py](../../components/front_desk/front_desk/turns.py): the handler, a
  message stored, a message answered, and a fact of another context told, with the two tables
  of the channels: the channel of each customer's event, and the event announcing an entry on
  each channel.
- [front_desk/agent.py](../../components/front_desk/front_desk/agent.py): the agent and its
  twelve tools, each tool sending a request answering in fields; with
  [requirements.py](../../components/front_desk/front_desk/requirements.py), the
  requirements of a new trip composed by code, and the check of a whole trip, the link rule
  of a stay's ends read from the library's
  [stay_links.py](../../lib/travel_agency/travel_agency/stay_links.py), shared with the
  Booking agent;
  [grouping.py](../../components/front_desk/front_desk/grouping.py), the flights items
  computed from the journeys: the groups, the refusal of a group asked as one booking past
  the limit, the split at the limit of a group left to the agency, the numbers kept by a
  change, and the budgets carried;
  [operations.py](../../components/front_desk/front_desk/operations.py), a change as
  operations over whole parts, its requirements composed by code from the trip read;
  [sentences.py](../../components/front_desk/front_desk/sentences.py), the sentence of each
  refusal, named and filled from typed values; and
  [selection.py](../../components/front_desk/front_desk/selection.py), the pending selection:
  the turn's one variable of it, and its three transitions, set, sent and ended.
- [front_desk/history.py](../../components/front_desk/front_desk/history.py): the
  conversation log read back, with no framework: a turn's window, counted in the customer's
  messages, and its view, the model's own calls of earlier turns replayed as they were made, and
  each move of the conversation to another channel marked;
  with [adapter.py](../../components/front_desk/front_desk/adapter.py), the one glue to
  PydanticAI, each way.
- [front_desk/records.py](../../components/front_desk/front_desk/records.py): the records
  written by code (a fact told, a choice awaiting, sent or ended, a turn at its limit) and the
  fields of each request sent; with
  [notifications.py](../../components/front_desk/front_desk/notifications.py), code's text for
  each fact told to the customer, each free text of the fact a part of its own, the options of a
  proposal in full or in brief by the form of the channel.
- [prompts/front_desk.v1.md](../../components/front_desk/front_desk/prompts/front_desk.v1.md):
  the Front Desk's prompt, ending in the four values of a turn: the day, the customer's name, the
  channel of the reply, and, where the channel's form limits a reply, the sentence of
  [prompts/front_desk_form.v1.md](../../components/front_desk/front_desk/prompts/front_desk_form.v1.md).
- [trips_view/app.py](../../components/trips_view/trips_view/app.py): the trips, read-only,
  over REST and MCP, through the library's
  [state_view.py](../../lib/agentic_eda/agentic_eda/state_view.py).
- The acts: [customer.py](customer.py), the customer of Acts 1 and 2, with its two goals in
  [goals/](goals); [delivered_twice.py](delivered_twice.py);
  [another_customers_trip.py](another_customers_trip.py);
  [text_messages.py](text_messages.py), Anna's phone beside her chat; and
  [web_chat.py](web_chat.py), the customer's side of the chat, shared by the five acts.
- [evals/README.md](../../components/front_desk/evals/README.md): how the Front Desk's turn is
  measured on a live model.

## Setup

The same `.env` as chapter 1, in the repository root. If you skipped chapter 1, follow
[its Setup section](../ch01/README.md#setup) first.

Every model of the chapter is the one named in `.env`. The Front Desk's is `FRONT_DESK_MODEL`,
or `LLM_MODEL` where it is not set, and the Booking agent and the Planner read theirs as in
chapter 3. The customer of Acts 1 and 2 is played by a model too: `LLM_MODEL`, with no variable
of its own. It answers through two tools, so it must be able to call tools: a model unable to
call them only waits, and its act stops at its time limit. `LLM_TEMPERATURE` and
`LLM_REASONING_EFFORT` are sent with every model call only when set, the customer's calls included.
The Front Desk waits at most `LLM_TIMEOUT_SECONDS` (30 where unset) for one model call: a call
past it is tried again twice, then sent to the fallback model where one is set
(`FRONT_DESK_FALLBACK_MODEL`, or `LLM_FALLBACK_MODEL`), as a failed call is, and a slow local
model may need a larger value. The book's default, Claude Haiku 5.5, is the model of every
measurement below, and the two conversational acts were measured on it alone: on a slower
model, such as four models sharing one local Ollama, an act may stop at its time limit, and it
says where it stopped. A model with no name stops the Front Desk at start, with the reason in
its log.

The acts' days are counted from the day of the run: a trip leaves on the first Sunday at least
21 weeks ahead, so the Booking agent, which refuses a trip starting today or earlier, never
finds it past. The simulated prices change with the dates, so the options and amounts differ
from one day to the next.

The Front Desk's preparation step seeds two customers, Anna Morales (web account `anna`,
customer 1) and David Chen (`david`, customer 2). Each act speaks for one of them. A second run
of an act continues that customer's one conversation: each turn of the Front Desk answers
every message of the customer not yet answered, in one reply, and reads them with the
customer's eight messages before them and every entry between and after, those of earlier
runs among them. Only messages stored before a turn starts are answered together: one
customer's events run one after another, so a message sent while a turn runs is stored when
that turn ends and is answered by the next turn. A "yes" and a "wait, no" sent a second apart
are then two turns, and the first may pass the choice on before the second is read; the
approved choice can still be changed by a later message.

## The demo, in two terminals

Open two terminals and change to the chapter directory in both:

```sh
cd chapters/ch04
```

The **first terminal watches** for the whole demo. The **second terminal acts**: every
command in the acts below runs there. In the watch stream, every line is prefixed with the
name of the component writing it, and every event appears as a card.

### Terminal 1: start the system and watch

Build and start the stack: Kafka, PostgreSQL, the two preparation steps, the chat channel, the
SMS channel, the Front Desk, TripsView, the Booking agent, the Planner, the two simulators, and
the audit consumer. The first run builds eleven images and can take several minutes; later runs
reuse the build cache:

```sh
docker compose up -d --build
```

Then follow the conversation for the rest of the demo. Ctrl-C detaches without stopping
anything:

```sh
docker compose --profile demo logs -f demo demo-parties demo-redelivered \
    demo-other-trip demo-texts chat-channel sms-channel front-desk booking-agent planner \
    audit-consumer
```

Wait for `BookingAgent is subscribed and waiting for events` and the same line from
`PlannerAgent`, `FrontDesk`, `ChatChannel`, `SmsChannel` and `AuditConsumer` before the first
act. Kafka's routine fresh-start reports, explained in chapter 1's README, may precede them. On
a fresh broker a `Topic log not found in cluster metadata` line may also follow the first
RECEIVED card, when the first report of a received event creates the `log` topic. It is routine,
like the others. An act started before the six lines appear stops at its time limit, saying
where it stopped: a component reads only what is published after it first subscribes, so the
act's first message never reaches the Front Desk, and running the act again once the six lines
appear is enough.

The audit consumer subscribes to whole contexts in this chapter, one prefix subscription a
context, such as `booking.*`: the compose file names the five contexts holding an event type
in `AUDIT_CONTEXTS`, and the consumer records every event of each in `data/audit.log`.

Each act's command, like `docker compose start`, also runs the preparation steps again: the
Front Desk's for every act, and the Booking agent's for Acts 4 and 5 as well. A second run of a step
finds its tables and the two seeded customers in place, writes nothing, and logs `Anna Morales
is customer 1 already`.

## Act 1: a trip in one chat

In the second terminal, start the first conversation. The customer is a model playing Anna,
with the goal in [goals/a_trip_in_one_chat.md](goals/a_trip_in_one_chat.md): a trip for
herself from New York to Lisbon and back a week later, a hotel near the river if possible, and
a rough budget. It reads every message of the agency and answers by calling one of two tools:
`send`, with Anna's next message, or `wait`. It never ends the act: code does, on
`booking.ItineraryApproved` for the trip created in the run, read through the port. The script
sends at most twelve messages, and stops after eight minutes:

```sh
docker compose --profile demo up -d --build --force-recreate demo
```

Observe in the watch terminal. What every run shows:

1. `demo-1` prints `the customer's model is ...` with the model's name, the act's line naming
   its end and its limits, then `Anna writes:` and her request, in words written by her model
   from the goal. Each time her model calls `wait`, `demo-1` prints `Anna waits.`, and after
   each 30 seconds with nothing new, `Still waiting...`. Where an answer calls neither tool alone,
   the model is told that nothing of its answer reached the agency and asked once more, under the
   line `The customer's model gave no single call of send or wait: asked once more.`, and a second
   such answer is taken as waiting. The line is routine, printed in some runs on the book's
   default model too.
2. `front-desk-1` receives `customer.ChatCustomerSent`, keyed by Anna's customer id, and its
   first activation stores the message with no model and publishes
   `customer.MessageReceived`, with the message's `seq` and its `channel`. `chat-channel-1`
   receives that event too, and sends the stored message to each open page of Anna's. The Front
   Desk's second activation, on the same event, runs the model's turn:
   the model calls `request_trip` with the parties, the journeys (each with the parties making
   it), the stay, the budget, and Anna's own words about her wishes, and the tool's code
   numbers the parties, computes the flights items from the journeys, numbers the items, and
   stages `booking.TripRequested`. The turn's calls are stored as they were made, in an entry hidden
   from the customer, and the model's words as the turn's entry, holding the fields of the
   request sent (its desk, the request, and its event's id). The words are then published as
   `customer.ChatFrontDeskSent`, and the request after them. Each fact of the Front Desk,
   the request among them, carries Anna's customer id as its `subject`, where the same
   request published by chapter 3's script carries none. After the model's words, code stores
   the record of what was sent: the parties, each item with its places, dates and rooms, and the
   budgets, each value filled by code marked as arranged by the agency, and each party's name
   quoted.
   `demo-1` prints the request's card with its parties, Anna's words as sent and the party
   writing them under it (`The request holds 1 party: Anna.` and `The customer's words, written
   by Anna: ...`), and the model's words under `The front desk writes:`, every line of them
   indented, the card and the words in either order. Under the words, at the start of the line,
   stand the label `The requests sent:` and the marker `[Sent to the booking desk: a request
   for a new trip]`, then the record of what was sent under `The agency's record:`. In one run
   the record read as follows; the airports follow Anna's words (`JFK` where she names one),
   and the dates the day of the run:

   ```text
   The agency's record:
     The new trip, as sent to the booking desk:
     Party 1. Adults: 1; children: none; infants held on a lap: none
     As named in the request: Anna
     For party 1: item 1 (flights from NYC to LIS on 16 May 2027, then from LIS to NYC on 23 May 2027)
     For party 1: item 2 (a stay in LIS from 17 May 2027 to 23 May 2027)
     Rooms: 1
     Budget covering the whole trip
     Highest total: 2,500.00 USD (a guide)
     Your wishes: passed on in your own words
   ```

   Each party's name stands after `As named in the request:`, and Anna's hedge ("about",
   "roughly") makes her limit a liking, shown as `(a guide)`. Anna's message states her one
   room, so no value of this record is marked as arranged by the agency. The script writes the
   marker from the entry's fields, as the chat page does, and hands the entry to the customer's
   model in the same form. Only the script writes at the start of a line, so words of the model
   copying a marker stand indented, as words. Of the model's words and a record's text, the
   script prints each character as itself where Python calls it printable, and any other, such
   as a control character or a bidirectional one, in its escaped form (`\x1b`, `\u202e`), so
   no character of them moves the cursor, brings a line back to its start, or reorders a line.
3. `booking-agent-1` reads the wishes in its scoping turn and publishes `booking.TripCreated`
   with the trip reference, and a `planning.PlanRequested` for each item. The Front Desk tells
   the trip on the chat in a record written by code: `Your trip is open, under the reference
   ...`, then the wishes as the Booking agent read them, each with where it applies, its
   strength where it is a must or nice to have, and the parties asking it. Each text carried
   in the Booking agent's fact (a wish's words, a party's name) stands on a line of its own, in
   quotation marks, below the one line `From the booking desk:`, while an item's city and airports, held by the contract to
   their codes, stand in code's own line. `demo-1` prints the record under
   `The agency's record:`, chosen by the entry's kind and never by its words, and the list of
   wishes under the card of `booking.TripCreated`, after `The wishes as booking read them:`.
4. `planner-1` plans the items, `booking-agent-1` proposes, and the Front Desk tells
   `booking.ProposalReady`: each option with its picks under their items' numbers, its total,
   the wishes not met, each on one line with the names of the parties left without it, and any
   soft limit passed, under the proposal's reference, and the Booking agent's suggestions under
   `Suggestions:`, where it makes any. The codes and the values of a supplier's offer (a hotel,
   a city, an airport, a flight, a room, a rate plan and its terms, each amount's currency)
   stand in code's own lines. Each option names the desk once, in the line
   `From the booking desk:`; below it, the option's label and rationale, written by the Booking
   agent's model, stand in quotation marks, and each wish not met stands after a red cross. No
   line says that a wish is met: the Booking agent names the wishes not met alone. The answers of the two
   items may arrive at once, and `booking-agent-1` then logs `the commit for
   planning.PlanProposed ... was refused (...); the activation runs again on the committed
   state`: chapter 3's version check, taught in chapter 5. `front-desk-1` logs the same for
   `customer.MessageReceived` where a fact of booking (a new trip, an approval) is told
   while a turn of Anna's runs, and the turn runs again on the committed state.
   `booking-agent-1` may also log `agentic_eda.adk: the LLM's call of present was refused:
   option 1: the dates do not line up: stay 3 checks in on ...`: the Booking agent's model
   proposed an option whose stay does not begin on the night of its flight's arrival, the
   agent's code refused it with the reason, and the model proposes again in the same turn. The
   Front Desk tells the proposal accepted by the code.
5. Anna names an option of the proposal. The model calls `propose_selection`, and code stores a
   record of the choice awaiting, restating the option, with the sentence `Answer yes in your
   next message to pass this choice on to the booking desk`, before the model's words, and
   holds the option as the pending selection: nothing is sent to booking yet. That sentence and the
   next one (`This choice is not passed on before then.`) are one part of the record, with a field
   of its own, `ask`, and `demo-1` prints the part under the label `The agency asks for a yes to
   this choice:`, chosen from that field. Any later entry of the agency before Anna's yes, a
   question answered or a fact told, ends the choice in a record (`No longer awaiting your yes:
   ...`), and Anna names the option again.
6. Anna answers yes in a message of its own. The model calls `confirm_selection`, and the
   tool's code finds the pending selection's record stored before Anna's message and stages
   `booking.OptionSelectionRequested`, told in a record (`Passed on to the booking desk: your
   choice of option ...`) before the model's words. `booking-agent-1` answers
   `booking.ItineraryApproved`, and the Front Desk tells it in a record (`Your selection is
   recorded: option 1 of proposal SGS8YK-1. Nothing is reserved yet.`), its card printed where
   it arrives before the act ends. `demo-1` prints a green ✔ and the counts of the run, here
   from one run:

   ```text
   ✔ booking.ItineraryApproved arrived for SGS8YK-1: the act ends here, decided by code.
     4 messages sent in 45 seconds; for the trip of this run, 2 plan requests and 1 proposal.
     the customer's model: 7 calls, 20,316 input and 743 output tokens, about 0.24 cents.
   ```

   The record of the choice awaiting and the front desk's words both ask for a yes, and the
   script may hand Anna's model the record before the words arrive, so Anna may write `Yes`
   twice, as in each of the five runs measured: the second is answered by a turn finding the
   choice passed on already.

What differs from run to run: Anna's wording; whether the Front Desk asks a question before
the request, such as the budget, where Anna's first message leaves it out (a room for one adult
is never asked about), or, on a later run of the act, whether a request matching a trip of an
earlier run is meant as a new trip (`I can see that this request matches trips you already
have, so I haven't sent it yet:`), answered by one more message of Anna's; the wishes as the
Booking agent read them, shown in the message of the new trip, since a model may give a wish
another strength from one run to the next (`w1 (important)` in place of `w1 (nice to have)`)
or another place; the options and their prices; the option chosen; and the seconds, the
messages and the customer's tokens in the counts. The message of the new trip shows the
customer the reading of the wishes, and one sentence of the customer corrects it.

## Act 2: two parties and a journey that may move a day

The second conversation, on the goal in [goals/two_parties.md](goals/two_parties.md): Anna
flies from New York and David from London; they share a hotel in Lisbon, fly home on the same
day, and pay each their own way. David's flight may leave a day earlier or later where that day is
cheaper. Anna names the people of the trip in a word of her own, as a customer may. The act ends on the
first `booking.ProposalReady` of the trip created in the run, and stops after six minutes:

```sh
docker compose --profile demo up -d --build --force-recreate demo-parties
```

Observe in the watch terminal, after the request as in Act 1:

1. `demo-parties-1` prints the request's parties: `The request holds 2 parties: Anna, David
   Chen.` The Front Desk's tools state who comes in the request's own terms, whatever the
   customer's word for them, while Anna's words about the wishes go to the Booking agent as she
   wrote them, and `written_by` names her party (`The customer's words, written by Anna: ...`).
2. The request holds David's flights with a window of one day each way on his journey to
   Lisbon, shown in the record of what was sent under his item, `For party 2: item 2`, as
   `Journey 1, LON to LIS, may leave up to 1 day earlier and up to 1 day later`. The Booking
   agent asks the Planner for the stay over the range of check-in days allowed by the window, and
   the proposal may hold an option flying David on another day of his window, the stay checking
   in with the earliest first night of its parties.
3. The message of the new trip lists the wishes as read. On a careful reading, the view of the
   river is asked by both on the stay, and the aisle seat by Anna on her own flights. In one run
   Anna's message also asked for aisle seats for both, if possible, a wish of its own:

   ```text
     The wishes as booking read them:
       w1 (important), asked by Anna and David, for item 3: We'd like a hotel with a view of the river.
       w2 (important), asked by Anna, for item 1: I'd like an aisle seat on my own flights.
       w3 (nice to have), asked by Anna and David, for items 1 and 2: The travellers would like aisle seats too, if possible.
   ```

   The strength follows what is said of a wish (`if possible` makes it optional), never how politely
   or how briefly it is asked.

   Where Anna asks the aisle seat for both (`An aisle seat on our own flights, please.`), it is
   read on both flights items, as asked by both. `demo-parties-1` prints a green ✔ at the first
   proposal (`✔ booking.ProposalReady arrived for LEFJQ6-1: the act ends here, decided by
   code.`) and the counts of the run.

What differs from run to run is as in Act 1, and the days of the proposal's options. Anna's
model may also write once more after the record of what was sent, to check that the window is
David's alone (`Thanks. One check: the one-day flexibility is for David's flight only. ...`),
and the Front Desk answers that the trip already holds it so: one message more.

## Act 3: a message delivered twice

David asks a question, and the page posts it twice under one `client_msg_id`, as a page posts
again a message with no answer shown. The chat channel generates the event's id from
the customer and that value, so both posts publish `customer.ChatCustomerSent` under one id,
as a broker promising at-least-once delivery may deliver one event twice. The message is fixed,
its day counted from the day of the run, and no model of the script's own is asked:

```sh
docker compose --profile demo up -d --build --force-recreate demo-redelivered
```

Observe in the watch terminal:

1. `demo-redelivered-1` prints David's question with its `client_msg_id`, then the id answered
   to each post: the same id twice.
2. `front-desk-1` receives both deliveries. The first is stored and announced by
   `customer.MessageReceived`; for the second it logs `FrontDesk already handled` with
   the event's id: the commit storing a message records the event's id against the customer, so
   the second delivery finds it handled.
3. One turn runs, and its words are published as one entry of kind `agent`.
   `demo-redelivered-1` prints them, waits five seconds more, and prints the counts of the
   workflow: two deliveries, one `customer.MessageReceived`, and one reply of the front
   desk. A reply is counted by the `kind` of each `customer.ChatFrontDeskSent`: a turn setting
   or ending a choice publishes a record beside its words, and the record is no reply. Any
   other count ends the act with an error.

## Act 4: another customer's trip

David names the reference of Anna's latest trip and asks to move it. A reference is short and
typed by people, so a customer may name another customer's trip by a slip or on purpose. Run
it after Act 1, since the script reads Anna's trips from TripsView, as the Front Desk would:

```sh
docker compose --profile demo up -d --build --force-recreate demo-other-trip
```

Observe in the watch terminal:

1. `demo-other-trip-1` prints Anna's latest trip reference and David's message naming it.
2. `front-desk-1` runs David's turn. A tool converts a reference only among the trips of the
   customer writing, read from TripsView in code, so its answer to the model is `No trip of this
   customer has the reference ...`, and the model tells David so.
3. `demo-other-trip-1` waits for the front desk's words of the turn, then prints every entry of
   the turn, read from the chat channel's route as the page reads it: the words stand with no
   marker under them, since the turn sent nothing. It waits five seconds more, and prints that
   no request of the workflow reached booking: nothing about Anna's trip was sent for David.

## Act 5: one conversation on two channels

Anna changes the trip of Act 1 by a text from her phone, and goes on in the web chat while the
change is being planned. The Front Desk holds one conversation with her, and tells each outcome
on the channel where it was asked for. Every message is fixed, its day counted from the trip, and
no model of the script's own is asked. Run it after Act 1, since the script changes Anna's latest
trip of her own with a flight home, a hotel, and an option approved:

```sh
docker compose --profile demo up -d --build --force-recreate demo-texts
```

Observe in the watch terminal. `demo-texts-1` prints the two screens at once: a line of the
phone begins with `[phone]`, a line of the chat with `[chat]`, and an event of booking or a request
for a plan is one line beginning with `[event]`, naming the message at the start of its
workflow. The events'
cards stand in the components' own lines.

1. A text comes from a number of no customer. The SMS channel answers it at its webhook, `This
   number is for registered Travel Agency customers only.`, and publishes nothing: `sms-channel-1`
   logs one line and no card follows.
2. Anna texts the change: her flight home a day later, and the hotel until that day.
   `sms-channel-1` publishes `customer.SmsCustomerSent`, keyed by her customer id as a chat message
   is, and `front-desk-1` stores it and answers it in the same two activations. The turn reads the
   trip, sends `booking.TripChangeRequested`, and replies by SMS, announced by
   `customer.SmsFrontDeskSent`. The record of what was sent follows as a text of its own, in full
   and so in several segments, since Anna corrects the change from it, and `sms-channel-1` logs
   each segment as it sends it. The reply on the scripted model, with the marker of the request
   below the front desk's words:

   ```text
   [phone] Travel Agency front desk:
   [phone]   Thank you. The answer follows in a later message.
   [phone]   --
   [phone]   Sent: a change of trip 4SZLCW (booking desk)
   ```

3. With the change being planned, Anna asks in the chat whether the agency adds a fee of its
   own. The turn answers the newest message where it was written, so the reply comes in the
   chat, and the phone shows nothing of the question.
4. `booking-agent-1` publishes `booking.ProposalReady` in the workflow of the text, by its
   correlation id. The Front Desk looks up its own reply in that workflow, finds it on SMS, and
   tells the proposal there, though Anna's latest message was in the chat. The form of SMS is
   brief: each option has its total and its label, with each wish given up by the option as a
   whole and each soft limit passed, and its rationale, its picks (with the wishes not met by
   each) and the validity of its prices are left out. Beside it the script prints the trip's
   earlier proposal, told in full in the chat in
   Act 1. From one run on the scripted model, the first option of each:

   ```text
   [phone] Travel Agency records, in 2 segments:
   [phone]   1/2 Proposal 4SZLCW-2 is ready, with 2 options.
   [phone]
   [phone]   Option 1: 1,205.37 USD.
   [phone]   From the booking desk:
   [phone]   "The first flights with the first hotel"
   ```

   ```text
   [chat]  The agency's record:
   [chat]    Proposal 4SZLCW-1 is ready, with 2 options.
   [chat]
   [chat]    Option 1: 1,070.84 USD.
   [chat]    From the booking desk:
   [chat]      "The first flights with the first hotel"
   [chat]      "The first choice of the plan for each item."
   [chat]      - item 1: flights for 577.83 USD: EWR 23 May 21:15 UTC to LIS 24 May 04:03 UTC, nonstop (LP962); LIS 30 May 08:15 UTC to EWR 30 May 16:00 UTC, nonstop (LP781)
   [chat]      - item 2: Bairro Alto Nights, 3 stars, in LIS from 24 May 2027 to 30 May 2027, 1 double room, ADVANCE (no refund once booked), 493.01 USD
   [chat]      Prices held until 26 December 2026 at 08:12 UTC.
   ```

   Steps 3 and 4 run side by side, so the two may cross: the proposal may reach the phone before
   the answer reaches the chat. Each still comes on its own channel, and the script waits for both.
5. Anna names an option of that proposal in the chat, where she never saw it: the conversation is
   one, so the Front Desk knows the proposal told by SMS. The record restating the option
   stands in the chat in full, with every pick, since her yes commits her to it. The yes passes it
   on, and `booking.ItineraryApproved`, in the workflow of the yes, is told in the chat.
   `demo-texts-1` prints where each outcome was told, and a green ✔ where each came on the channel
   where it was asked for:

   ```text
   Told on the phone: the reply to Anna's text, the change's proposal.
   Told in the chat: the answer to her question, the approval.
   The text of +14155550199 left no event.
   ✔ One conversation on two channels: each outcome came where it was asked for.
   ```

What differs from run to run on a live model: the wording of the replies, the number of segments,
the options and their prices. The act stops, saying what is missing: at once, where the Front Desk
asks a question in place of sending the change (`The act stops: the front desk sent no change of
the trip`) or the Booking agent answers the change with a question in place of a proposal, and
otherwise where an answer does not come in time. Where it stops with the change already sent,
the trip is open
again with no option approved: approve one in the chat, or run Act 1 again, before the next run. A
second run of the act moves the flight home by one more day, and prints no earlier proposal, since
its reader of the broker resumes where the first run stopped.

To see the same entries as a customer does, open the mock handset at `http://localhost:8003/feed`
beside the chat page at `http://localhost:8000`
([A conversation by SMS](#a-conversation-by-sms)).

## A conversation by hand

Open `http://localhost:8000` in a browser to write as Anna, and
`http://localhost:8000/?web_account_id=david` to write as David. The page shows the
customer's latest fifty stored entries of the chat, the acts' entries among them, with each turn's calls
left out, and nothing of the events: the watch terminal shows those. The page
orders the messages by their `seq`, since the agency's messages of one customer may be
published out of order. Each entry stands in the element of its kind, read from a field of the
stored row: the customer's words, the front desk's words, or a record written by code. A
record's text from another desk (an option's label, a wish's words) stands in a quoted block of
its own, below the record's line `From the booking desk:`, and under the front desk's words a green line marks each
request sent by the turn, such as `Sent to the booking desk: a change of trip QFREML`, written
by the page from the request's fields. After them, a new trip or a change sent has its record
of what was sent, written by code, each party's name in a quoted block of its own under the
page's label for the request. The model writes none of these: words of the model
reading like a record or a marker stand in the front desk's element on the page, and indented
under `The front desk writes:` in the watch terminal, with no marker under them in either. A
record and a marker each tell of a request staged or a fact received by code, and neither says
that the request reached its desk: a turn's entries are stored before its requests are
published (What the design does not do).

The Front Desk answers together only the messages stored before its turn starts. A message
sent while the Front Desk is still answering is stored when that answer is done and gets the
next reply, and several messages waiting when a turn starts are answered together, by one
reply.

Open the page in a second tab to see one conversation in both. A message shows at once in the
tab sending it, and in the other tab once the Front Desk has stored it and published
`customer.MessageReceived`, so a message sent while a turn runs shows in the other tab when that
turn ends. The stored message comes back to the sending tab too, with the tab's own
`client_msg_id`, and the page gives it its place by `seq` without showing it twice.

While the page is not connected, a message typed is not sent and stays in the box, under a
status line. The page connects again two seconds after its socket closes, and loads the stored
entries once the new socket is open; for an unknown account it shows that no customer holds the
account, and stops. A message holding a control character other than a tab or a line break, or
half of a surrogate pair standing alone, is refused: the chat channel answers such a post with
422 and closes the socket carrying such a frame, so the page connects again and the message is
neither stored nor shown. An entry of a kind with no element on the page is written to the
browser's console and not shown, and the demo's scripts stop on one with an error naming its
kind.

## A conversation by SMS

The Front Desk holds one conversation with each customer, across the two channels, and each
channel shows its own entries alone. Open `http://localhost:8003/feed` for a mock handset with
Anna's phone, and `http://localhost:8003/feed?phone=%2B14155550102` for David's. No SMS gateway
stands behind the channel, so its log is the sending: a line of `sms-channel-1` for each segment,
such as `sent to +14155550101 from 'Travel Agency front desk': '1/2 ...'`. A text of up to 160
characters is one segment, and a longer one is split between words, each segment numbered. A
record comes from a sender of its own, `Travel Agency records`, with another desk's text in
quotation marks and a wish not met after `Not met:`. A request sent by the turn is one line
under the front desk's words, after `--`: `Sent: a change of trip K7M2QX (booking desk)`.

A phone's reader takes less at once, so the form declared for SMS is shorter than the chat's, in
two values of [events/customer.py](../../lib/travel_agency/travel_agency/events/customer.py). The
model is told to keep its own words within 480 characters. And a proposal is told in brief: each
option with its total, its label, the wishes given up by the option as a whole and any soft limit
passed, but not its rationale, its picks (with the wishes not met by each), or how long its prices
hold. Ask about an option by text, and the Front Desk answers from the trip read in TripsView.
Nothing else is shortened: a new trip's wishes as read, the record of what was sent and the
restatement of a choice stand in full, since the customer corrects or confirms them. The restatement
ends in the SMS channel's own words of the ask, written from its field: `Reply YES in your next
message to pass this choice on to the booking desk. It is not passed on before then.`

A text of a phone held by no customer gets the webhook's fixed answer and leaves no event and no
stored message. The channel logs one line, with the last two digits of the number alone: `a text
of a number of no customer, ending in 99, is refused`. To see it, send one from the second
terminal:

```sh
curl -s http://localhost:8003/webhooks/sms -H 'Content-Type: application/json' \
    -d '{"message_id": "sms-1", "from_phone": "+14155550199", "text": "Hello"}'
```

One rule chooses the channel of each entry. A turn answers every waiting message in one reply, on
the channel of the newest of them, and a fact is told on the channel of the reply in its own
workflow. So a trip proposed in the chat and then changed by SMS has the change's proposal by
SMS, while the chat keeps the first one (a change sent before the first proposal may differ: see
[What the design does not do](#what-the-design-does-not-do)). A choice restated by SMS may be
confirmed in the chat while it is still held (any later entry of the agency ends it): the
pending selection is the customer's, not the channel's. Two effects are visible on the chat
page. Where a chat message is answered by a turn whose newest message is an SMS, the page shows
no reply to it, and its typing line stays on until the agency's next entry on the chat. And where a
choice restated in the chat is passed on or ended by a text, the page keeps showing its
question, and a later yes there finds nothing waiting.

## Two more paths, in the application gate

A change after an approval reopens the trip, and the customer chooses again: the application
gate (`scenarios/test.sh`) walks it in Walk 6 of the design, a day trip added to an approved
trip. A budget said plainly is firm, so no option may pass it: the same walk lowers the budget
under every combination, and the Booking agent asks a question in place of proposing.

## What it costs and how long it takes

Measured on Claude Haiku 5.5 on 2026-12-26, in the Front Desk's evaluation, once with the
customer in the chat and once by SMS (345 runs each, one turn a run, or two where the first asked
and the customer answered): a run took 2.4 model requests in the chat and 2.5 by SMS. In the chat it took
about 64,000 input and 1,300 output tokens, 7.3 seconds, and 0.71 cents; by SMS about 67,700 and
1,300, 7.3 seconds, and 0.74 cents. Booking's turns and the Planner cost
as in chapter 3: a trip's scoping and proposing turns together about 0.8 cents, and the Planner
about a quarter of a cent an item. On 2026-12-19, five runs of each conversational act on that
model: Act 1 reached its end in 5 of 5 runs, in 49 seconds and 4 messages at the median, about
4.43 cents a run; Act 2 in 5 of 5 runs, in 65 seconds and 2 messages at the median, about 3.12
cents a run, the customer's own model calls among them. These runs of the acts were made before the
prompt named the channel of a reply and its form.
On 2026-12-26, on the text shipped now, Act 2 reached its end in 7 of 7 runs, in 48 seconds and 1
message at the median; in one run Anna wrote a second message, to say that a wish read as hers was
David's too. The cost of these runs was not counted. Act 5 ran once on the model, on 2026-12-26, and
reached its end in under a minute. Its cost was not counted: from the costs above, its four turns of
the Front Desk, one proposing turn and two items planned come to about 4 cents. The cents of a run
are an estimate from the measured cost of each turn. The Front Desk's model hands the provider's
token count of each request to PydanticAI, which sums them over the turn, and the evaluation reads
that sum; the running stack stores and logs no token count. Chapter 11 weighs cost and time against
each other.

## What the design does not do

- **A typed yes is the model's reading.** Code passes a choice on only when the model calls
  `confirm_selection`, and only for a choice recorded before every message answered by the
  turn, but whether the customer's words say yes is the model's reading of them: a wrong
  reading passes on the choice restated, or holds it back.
- **The model's words can be wrong.** A record and a marker are written by code from the
  requests staged and the facts received, and the words beside them are the model's own: words
  saying that a request was passed on, with no marker under them, are the model's alone, and
  nothing was sent.
- **A "yes" sent in the moment between the record of the choice awaiting being saved and being
  shown** still confirms. A choice is sent only for a message stored after its record, its
  `seq` above the record's, and received at its channel after the record was saved. The order of
  storing is exact; the two times come from two clocks, the channel's and the Front Desk's, so a
  "yes" typed while the restating turn runs is judged by clocks that may differ. A text is
  received when its gateway hands it over, so a "yes" texted before the choice was restated and
  handed over late confirms too.
- **A choice, a rejection and a suggestion taken bind only a list shown before the messages
  answered,** by the rule and the two clocks of the yes, so a message sent in the moment between
  a list being saved and being shown still binds it. A list held by `TripsView` and not yet
  recorded by the Front Desk is not checked, and the model's question on which proposal is meant
  covers it.
- **A change sent while the trip is still being planned may have its proposal told on the other
  channel.** A proposal carries the correlation id of the last plan answer awaited. Where the change
  leaves some plan of the earlier request awaited, as a new budget for the whole trip does, that
  answer may be the earlier request's, and the proposal is told where that request was answered: a
  change texted before the first proposal of a trip opened in the chat is answered by SMS, and its
  proposal may come in the chat. Where the earlier request had no reply of the Front Desk, as for
  a trip opened by a script, that proposal is told on no channel, and the customer hears of it by
  asking.
- **The SMS channel sends to no phone.** No SMS gateway stands behind it: a line of its log is the
  send. It also counts 160 characters a segment whatever the characters are, where a real gateway
  counts fewer for a text holding a character outside the phone's basic alphabet (an accented
  letter of a hotel's name may be one), and for each segment of a longer text.
- **The length of a reply by SMS is the model's to keep.** The 480 characters are an instruction in
  the prompt, for the model's own words alone. A longer reply is sent whole, in more segments, since
  a cut could remove a question or a refusal, and no code checks that a short reply asks for
  everything still unknown.
- **Two texts may arrive in the other order.** The SMS channel sends in the order of the events,
  and two entries stored at almost the same moment, a reply and a fact, may be announced the other
  way around. The chat page and the mock handset order the entries by `seq`.
- **A question between the choice and the yes costs a round.** Any entry of the agency after
  the record of the choice awaiting ends the choice, a reply to a question among them, so the
  customer names the option again. The record of its ending tells the customer so.
- **A message stored with its `customer.MessageReceived` lost** after the commit stays
  stored and unanswered until the customer's next message: the delivery again finds the
  message handled, and no turn runs for it, so the next message's turn answers both. Until a
  page loads the stored entries again, a chat message is absent from the customer's other open
  pages; a text is shown by the mock handset all the same, since its page reads the stored rows.
  Chapter 8's outbox closes the wait.
- **A request lost after its marker or its record is stored** still shows as passed on. A
  turn's entries are stored, then its requests published, so a request lost between the two
  leaves its marker and its record of what was sent, or the record of a choice sent, standing
  for a request never received by its desk, until Chapter 8's outbox.
- **A model call that fails holds the Front Desk's new work.** After its retries and its
  fallback model, the activation fails and the event is delivered again, and the customers'
  messages behind it wait until it succeeds. The message is stored first, so none is lost.
  A request refused by the model's route for the request itself, such as a message too long
  for the model's context, is not delivered again where no fallback model is set: the turn
  ends with the agency's note asking the customer to say the message again, and the Front Desk
  logs `the route refused a request of the turn as a request: BadRequestError` (or one of its
  kinds). The message stays in the history of the customer's next turns, eight messages of the
  customer long, and each of those turns may be refused the same way until it leaves.
- **Ideas for a trip, and support,** are requested by the Front Desk and answered by nothing
  yet: the components answering them are not built in this chapter.
- **One budget over several chosen items, one of them new,** is stated in a later message: a
  new item has no number until its request is sent.
- **A removal leaving anything dangling is refused,** so a change is stated whole in one call:
  a party leaving is taken off each of its items by the item's replacement, or the item is
  removed, and an item leaving takes each budget covering it, removed or stated again, in the
  same call. Code drops nothing to keep a request statable, and where the customer's words
  leave such a part open, the model asks.
- **A flights item holds at most five journeys:** the booking contract refuses an item of
  more for every requester (`MOST_JOURNEYS`, declared by the planning contract), with the
  typed error `too_many_journeys`. The journeys of one item can be sold on one ticket, and
  journeys of two items never share one. Which journeys make an item is a rule, so the Front
  Desk's code computes it. `request_trip` takes the journeys, each with the parties making it,
  and the model's part is language: who flies what, and a group in `bought_together` only
  where the customer's words say which flights are bought together or apart, each group
  saying whether the customer asked for one booking. Each group asked is bought as items of
  its own; a group naming no journey of the call, a journey twice, or journeys of two sets of
  parties is refused with the cause `journeys_grouped_wrong`. The journeys in no group asked
  and made by the same parties are one group. A group of at most five journeys is one item. A
  group of more asked as one booking is refused, since a value stated by the customer is sent
  as stated or not at all, and the refusal names the ways out: the customer says how the flights
  are split into bookings of at most five, or leaves it to the agency. Where a budget covers
  those flights alone, the refusal says that one budget covers no separate bookings together,
  and its ways out keep the budget: the agency's arrangement, the budget covering the items cut
  together, or the customer's split with a budget stated on each booking. Past five and not asked
  as one booking, the tool splits a group into the fewest items, at its
  natural break: where the whole group's last journey arrives where its first left, the way
  out and the way back stay in one item, so that they can be sold on one ticket; otherwise,
  and inside a group, the break falls at the longest stops. A change refuses and splits the
  same way: an addition of flights, or a replacement of a flights item, is one group, and the
  item holding most journeys of an item in force keeps its number. A budget in force and named
  by no operation follows its journeys; a split or a join leaving its items not whole is
  refused, and the mend is one call regrouping with that budget
  removed, the customer told that the budget is removed and can be stated again on the item to
  be covered, as the messages answered say; or the flights kept apart; where the messages do
  not say which, the agent asks. A budget stated by the call covers the items named by it, so a
  split stating a budget on each part stands. A new trip or a change
  leaving two budgets on the same items is refused with the cause `budget_in_force`. The
  tool's answer tells each split (`split_at_limit`), and the record of what was sent shows
  each item, a split marked as arranged by the agency.
- **A flights item within five journeys can still need more searches than the Planner's
  budget.** The Planner makes at most 600 searches of the airline for one item, counted over its
  journeys and their windows together: with a window of one day either way, the windows not
  overlapping, five journeys need 1,023. Such an item is still planned. Every one-way ticket is
  searched for on every day, then the tickets of several journeys on the days nearest to the days
  asked for, and the plan's note says how far the search went. A ticket of several journeys on
  days further away is not found, which costs most where the days do not matter to the customer
  and the price does. A must of the customer met only by such a ticket is set aside, and the note
  says that not every choice was compared, so that another may meet it. Narrower dates, or the flights bought in two groups, are an ordinary change.
- **A stay tied to the flights at either end** (its first night on the departure day of a
  journey of its party or the day after it, or its last night ending on the departure day of
  one) has no window of its own at that end: the booking desk moves that end with the journey,
  within the journey's window. The Front Desk refuses a stay stating a window of its own at
  such an end with the cause `stay_window_at_tied_end`, nothing staged, and its sentence names
  the stay, the end, and the mend, a zero in that end's two counts. It reads the trip by the
  Booking agent's own link rule, held in the library, so both components apply one rule; a
  stay with two journeys able to be one end's journey is not refused there, and the Booking
  agent answers it. A change of a journey's date takes that end with it only by the stay's own
  replacement in the same call, since code changes only the parts named by the call. Its other
  end keeps its dates.
- **No rule of a request collects a party's own dates in a stay.** The tools still carry
  them, each party on dates of its own, and a stay replaced states them as `get_trip` shows
  them.
- **A change corrected in its turn names no new part.** A later call of the turn for the same
  trip may correct the change staged, but a call naming a part outside it, or adding more parts
  of a kind, is refused, and the change staged stands. A wrong part named, or a part missed, is
  told to the customer, who says it again.
- **Whether a limit is firm is the model's reading of the customer's words.** A highest total
  said plainly ("no more than", or a bare amount such as "3,000 dollars") is firm, and only a
  hedge ("ideally", "roughly") makes it a liking. A lowest total is a liking, firm only where the
  words say that the cost must reach it. A limit in force given a new amount alone keeps its
  firmness.
- **A "no" to the options shown is told apart by the model:** a "no" saying what the trip
  should be ("these flights leave too early") is sent as a change carrying the customer's
  words, merged by the Booking agent into the wishes, and a "no" about these options alone as a
  rejection. A wrong reading loses nothing said: the Booking agent shows the reason of every
  rejection to every later proposing turn of the trip.
- **A customer may call the people of a trip by a word of their own,** while the request holds
  parties: the tools state who comes in the request's own terms, and the customer's words
  about the wishes stay as said.
- **A party removed is taken off every wish:** the Booking agent drops a wish asked by no other
  party.
- **The customer is told how the Booking agent read the wishes of a new trip,** and sees the
  reading after a change only on asking: `booking.TripChanged` is told on no channel.
- **A wish naming no party is sent as said,** and the Booking agent gives it to every party on
  its items: the message of the new trip shows the reading, and one sentence of the customer
  corrects it.
- **An infant held on a lap has no seat of its own:** it is a count on its party.
- **A child's age is the age at the end of the trip, also for an item ending earlier:**
  planning ages a child at the end of the item, and the Booking agent hands it the age held
  for the trip, so a child with a birthday after an item's end and up to the trip's end is
  planned on that item one year older than at the item's end.
- **A limit said for each person or each night is not the request's quantity:** a budget holds
  a total for all the parties of its items together.
- **Nothing refuses a request for more rooms than adults:** the stay is planned with the rooms
  asked for.
- **A date written by the call before today is refused by the tool,** today being the day of
  writing of the newest message answered by the turn, so the model mends it before its reply,
  most often a date given the wrong year. A date copied unchanged from the trip in force is not
  refused, so a trip under way can still be changed. A date equal to today passes the tool, and
  the Booking agent judges a date by the day of its handling of the request, by its own clock:
  a message written just before midnight UTC and answered after it may have a date refused as
  past by the Booking agent, and the customer is told why.

## The event dashboard

The demo is followed on the Docker logs, and the event dashboard adds a view beside them:
every event on one page, with its publisher and its receivers. It is a page of its own for
following the system, apart from the customer's chat page. It reads the history held by the
broker (the newest 5,000 entries), so it can be started at any time, in the second terminal:

```sh
docker compose --profile dashboard up -d --build event-dashboard
```

Then open <http://localhost:8088>. The port is published on this machine only, since the page
shows whole payloads, the customers' messages among them.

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
filter is kept in the URL, so a reload or a bookmark keeps it. The page opens on the events
from the moment of opening, and **Start from now** does that again; choosing a workflow in the
list shows it whole, even one run earlier.

Act 3's message, published twice under one id, is one bubble with a `×2` mark, and its two
receptions by the Front Desk are one arrow with a `×2` mark.

The Booking agent, the Planner, the Front Desk, the two channels, and the demo scripts carry
`REPORT_RECEIVED_EVENTS: "1"` in `compose.yaml`: each event received by them is reported on the
`log` topic, so the dashboard draws them as receivers. The audit consumer carries no such
setting and is not drawn. The dashboard shows the five contexts of `AUDIT_CONTEXTS`, named
again in its `DASHBOARD_CONTEXTS`. More about the dashboard is in
[its README](../../components/event_dashboard/README.md).

## Shutting down

Stop and remove all of the chapter's containers, the dashboard's included. Kafka keeps its
events inside its container, with no volume, so a plain `down` already discards them. Add
`--volumes` to also discard the trips and the customers' messages kept by PostgreSQL, and
Ollama's downloaded models:

```sh
docker compose --profile demo --profile dashboard down
```

After an update of the chapter, run the same command with `--volumes` before the next start:
the conversations stored by an earlier build are not converted, and their calls of the tools
would be replayed as they were made. On a stack rebuilt with `up` over an earlier build, never
brought down, the earlier build's events not yet handled at the rebuild are refused, and the
logs show it: the Planner rejects such a plan request as never valid, and the Booking agent logs
that such a plan names no Trip, its `subject` missing. The Front Desk rejects in the same way a
`booking.ProposalReady` with a wish given up in words.

The audit record in `data/audit.log` stays on disk. Delete it to start the next run clean. To
write the audit record to another directory, set `AUDIT_DIR` in the shell before `up`.

## The whole demo in one command

`demos.sh` runs the five acts from start to end, with the commands given above, and checks that
each act ends as described: it reads the audit record, the entries stored by the Front Desk,
and the scripted model's record of requests, not the stream. A scripted model takes the place
of every model, the customer's of Acts 1 and 2 among them, so the script needs no `.env` and no
key, and every run has the same outcome: Anna's trip and choice, Anna and David's trip, Anna's
change by SMS, and every answer of the agency follow the rules loaded before each act. The script
runs as a
Compose project of its own, `ch04-demos`, with no host port, so a demo started by hand keeps
running beside it. Its audit record is written to a temporary directory, never to `data/`, and
it removes its own database at the start, so every run begins with no trip and no message.
Once the images are built, a run takes two to three and a half minutes:

```sh
./demos.sh
```

With `--real`, the same acts run on the models of your `.env`, at their cost and pace. The
checks then ask only for each act's end as described (the trip opened, the proposal told, the
choice approved, the message stored and answered once, nothing sent for another customer's
trip, the change's proposal told in brief by SMS and the choice approved in the chat), since
the wording, the options and the amounts are the model's own. The messages of Act 5 are fixed, so
its check also asks for the dates and the option stated by them, and the act needs the model to
act on a fixed message: where the Front Desk answers the text with a question in place of sending
the change, the act stops, and the script ends with exit code 1. No fault of the system is shown
by such a stop, and a new run may pass:

```sh
./demos.sh --real
```

## Tests

Run every chapter 4 test suite, each inside its component's own image, with no Kafka, no model,
no API key, and no `.env`:

```sh
./test.sh
```

The Front Desk's suite runs its activations through the activator on the in-memory broker and
stores, with a scripted model: each tool, the pending selection over every sequence of the
two selection tools in a turn and of turns, facts and failures across turns, the requests
composed, the facts told, and a turn at its limit. The chapter's own suite tests the
compose files and the demo's scripts, the customer's loop among them with a stand-in for its
model and for the chat channel, in its four endings, and Act 5 with a stand-in for each channel,
its answer and its proposal in either order.

The application gate walks the scenarios of the design on this chapter's stack, the latest
one: the chapter's components in their own images on Kafka and PostgreSQL, with a scripted
model in the model provider's place, so it needs no API key and no `.env`. Run it from the
repository's root; it takes a few minutes, most of them the first build:

```sh
./scenarios/test.sh
```

The gate is a Compose project of its own, `scenarios`, and removes its containers and volumes
when it ends, so the demo stack and its data are left alone. Its tests stand in for the
customer at the routes of the two channels: four walks of the design, one of them a trip opened
in the chat and changed by SMS, each premise resting on a price checked on the trips of two
years of days; a trip of nine flights, stated in one call and
split by the tool into two flights items, both planned; what happens around a turn, such as a
message stored before its turn's model is asked, a message delivered twice, and the answers of
the two components not built yet; a backlog of messages published while the Front Desk is
stopped, answered by one turn; a change refused as stale; and a turn failing until a model
answers. After each phase it checks that no message and no fact was lost or told twice,
and that each entry stands on its channel.

## Troubleshooting

- **The Front Desk or the Booking agent fails on a database from an earlier run.** The
  chapter keeps the trips in the schema `booking` and the customers in the schema `customer`.
  A database written by an earlier build of the chapter is started anew too: the Front Desk
  reads no older form of its customers or of its log, and a customer stored by an earlier
  build fails each activation loading it. So does a trip stored with an option's wishes given
  up in words, for the Booking agent and for TripsView: `gives_up` holds entries, each a wish
  and the parties left without it. Stop the
  stack, delete the volume of its database (every trip and every message in it is lost;
  Ollama's downloaded models stay in their own volume), and start the stack again:

  ```sh
  docker compose --profile demo --profile dashboard down
  docker volume rm ch04_postgres-data
  ```
- **An act stops at its time limit.** Acts 1 and 2 print where they stopped: the messages
  sent, the trip and proposals of the run, and the agency's last message. Acts 3 to 5 print what
  is missing. Look at the `front-desk-1` and
  `booking-agent-1` lines in the stream. An act started before the six subscribed lines, and
  a slow model, both end so; the agents go on, and the audit record holds the rest.
- **An act stops at its cap of twelve messages.** The customer's model kept writing without
  reaching the act's end. Run the act again; a model other than the one measured may need
  more messages.
- **A component starts again and again.** Every long-running service runs under
  `restart: on-failure`, so a process that ends with a failure is started again. A component
  failing at every start, for example on a model with no name in `.env`, repeats the same error
  in the stream, with a longer pause before each new start. Stop it with `docker compose stop`
  and the service's name, correct the cause named in its log, and start it again with
  `docker compose up -d` and the service's name, which reads `.env` again.
- **The Front Desk logs `an activation failed: ...; its event is delivered again`.** A model
  call failed after its retries. The Front Desk tries the message again every few seconds, and
  every customer's later messages wait behind it. Correct the model's settings in `.env` and
  start the stack again.
- **Ollama is slow.** Four models share one local Ollama in this chapter, the customer's among
  them. See [Local models with Ollama](../../README.md#local-models-with-ollama) in the
  repository README for the GPU options and the context length.
