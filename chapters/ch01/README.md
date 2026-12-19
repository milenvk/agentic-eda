# Chapter 1: The Case for Agentic Event-Driven Architecture

The booking workflow seen failing in the chapter, rebuilt decoupled behind the
`EventBroker` interface. A demo script publishes `planning.PlanRequested`, a
request for the plan of one item of the trip, its flights (its `kind`, the
field naming an item's kind in every later chapter); the Planner agent (a
plain asyncio loop that calls an LLM, no framework) consumes it on its own
schedule and answers with `planning.PlanProposed`, a plan of one ticket in the
shape kept by every later chapter; the script receives the reply by subscribing.
Nothing waits on anything.

Components in play: Kafka (single KRaft container), the Planner agent
([components/planner_minimal](../../components/planner_minimal)),
and the audit consumer ([components/audit_consumer](../../components/audit_consumer)).
The demo script stands in for the Booking agent, planning's caller, until it
arrives in chapter 3.

## Setup

Requirements: git, Docker with Compose, an internet connection.

1. In the repository root, create your `.env` from the template:

   ```sh
   cp .env.example .env
   ```

2. Set up an API key. The book's default model is Claude Haiku 5.5
   (`anthropic/claude-haiku-5-5`), the one model measured on every step of the
   agents. Its key is not free: create one in the Anthropic Console, uncomment
   the Claude block in `.env`, comment out any other block, and paste the key
   after `ANTHROPIC_API_KEY=`. A key for another provider (OpenAI, Gemini,
   or any of the
   [providers supported by LiteLLM](https://docs.litellm.ai/docs/providers)) works
   the same way: pick that provider's block in `.env`, uncomment it, comment out
   the others, and paste your key. The pattern is always the provider's key
   variable plus its model string, as the comments in `.env.example` show.

3. Prefer no key at all? The free path is a local model on Ollama: uncomment
   its block in `.env`, and the model server starts with the stack, downloading
   its model on first start (about 35 GB, one time, on a machine with the
   memory for it; the planner waits until it is ready). To run Ollama natively and use
   your GPU instead (recommended on Apple Silicon), install it from
   [ollama.com/download](https://ollama.com/download) and follow
   [Local models with Ollama](../../README.md#local-models-with-ollama) in
   the repository README.

## The demo, in two terminals

Open two terminals, both in `chapters/ch01`. The **first terminal watches**:
it follows the whole conversation for the entire demo, and you never type in
it again. The **second terminal acts**: every command in the acts below runs
there, from sending requests to killing processes and starting new consumers.
In the watch stream, every line is prefixed with the component it came from
(`demo-1` is the customer's script, `planner-1` is the agent), and
every event appears as a card (its attributes and its data, with long values
truncated) because the events moving between components are
the show, not the plan's text.

### Terminal 1: start the system and watch

Build and start the stack (Kafka and the Planner agent) in the
background. The first run builds the images and can take several minutes;
later runs reuse the build cache and start in seconds. `--build` keeps the
images in sync with the source, so if you edit the code, the next start
rebuilds exactly what changed:

```sh
docker compose up -d --build
```

Then follow the conversation for the rest of the demo. The command names every
component the acts involve; the ones not running yet join the stream the
moment they start. Ctrl-C detaches without stopping anything:

```sh
docker compose --profile demo --profile audit \
  logs -f demo planner audit-consumer
```

On a fresh broker, the first start may log a few alarming-looking client
reports before the stack settles, such as `Topic ... not found in cluster
metadata` and `Group Coordinator Request failed`. They are routine: a topic
exists only from its first use, a subscription or a publish, and a brand-new
Kafka elects its group coordinator on first contact. They resolve within
seconds; a real failure would stop the demo, not precede it. The same
`Topic ... not found` report appears later too, when a component uses a topic
for the first time, as the audit consumer does in Act 3. A
`Topic log not found in cluster metadata` line may also follow the first
RECEIVED card, when the first report of a received event creates the `log`
topic. It is routine, like the others.

Once in a while, a script's exit adds two more lines after its SUCCESS line:
`Error sending LeaveGroupRequest ... RequestTimedOutError` and
`LeaveGroup request failed`. On its way out, the script's Kafka client sends
the broker one request to leave its consumer group, and stops waiting for the
answer after 40 seconds. The script then exits with code 0, its reply received
and acknowledged to the broker, and Kafka drops the script from the group once
its heartbeats stop. Nothing is lost; only the exit is late.

## Act 1: the decoupled fix

Wait for the watch terminal to show `PlannerAgent is subscribed and waiting for
events`: a request sent before that line appears never reaches the planner, for
the reason given in Act 3.

In the second terminal, trigger the customer's script: it publishes one planning
request in the background and waits for the reply. The `--force-recreate` flag
makes rerunning this same command send a fresh request every time:

```sh
docker compose --profile demo up -d --build --force-recreate demo
```

Observe in the watch terminal, in order:

1. `demo-1` prints a PUBLISHED card for `planning.PlanRequested`, then
   "waiting for the reply event...". The script is free the moment it has
   published.
2. `planner-1` prints a RECEIVED card with the same event id, then
   `planning request ...` with that id. Every request takes 45 seconds, the chapter's
   inference time; a faster model is held to the same mark so the demo's pace
   never depends on your hardware or choice of model (`demo-1` prints a
   heartbeat meanwhile).
3. `planner-1` prints a PUBLISHED card for
   `planning.PlanProposed`; its `request_id` is the request's event id.
4. `demo-1` receives that same reply as a RECEIVED card, matched by
   `request_id`, and prints a green ✔ SUCCESS.

The planner took its 45 seconds and nothing waited on it: the customer's side
was free after one publish, and the answer came back as an event. That is the
chapter's argument, running. (Act 3's audit consumer records every payload in
full.)

## Act 2: durability

The request survives the death of its consumer. The 45-second hold is your
window: from `planning request ...` you have that long to strike.

In the second terminal, send a fresh request:

```sh
docker compose --profile demo up -d --build --force-recreate demo
```

When the watch terminal shows `planning request ...`, kill the planner
mid-inference, then bring it back:

```sh
docker compose kill planner
docker compose start planner
```

Observe, in the watch terminal: the restarted planner prints a RECEIVED
card for the *same event id*. The planner never told the broker it had
finished, so the broker still considered the event outstanding and delivered
it again. The demo, untouched throughout, gets its reply. The request outlived
the process that accepted it.

## Act 3: a second consumer, zero publisher changes

In the second terminal, start the audit consumer next to the running stack.
No other service is touched, rebuilt, or restarted. Notice it joins the watch
stream the moment it starts:

```sh
docker compose --profile audit up -d --build audit-consumer
```

Wait for the watch terminal to show `AuditConsumer is subscribed and waiting
for events`. In this demo a subscriber receives only what is published after it subscribes,
so a request sent before that line appears never reaches it.

Send one more request:

```sh
docker compose --profile demo up -d --build --force-recreate demo
```

Afterwards, the full round trip (request and reply, complete payloads) is on
the durable audit record:

```sh
cat data/audit.log
```

Observe, in the watch terminal: `audit-consumer-1` records the new round trip
live, both the request and the reply. It shows nothing from acts 1 and 2. A
subscriber receives what is published after it subscribes and nothing earlier,
which is the one delivery promise every broker can keep: Kafka could hand it
the whole log, but other brokers have no log to hand over, and the
agents are written against the interface rather than against Kafka. Replay of
past events is a deliberate operation, which is still available with an option on creation of the broker.

What matters here is the publisher's side. The script and planner published
exactly as before; neither changed by a single line, and neither knows the
audit consumer exists. (The extra envelope fields in the log, `specversion`,
`time`, and friends, are chapter 2's topic.)

## The event dashboard

The demo is followed on the Docker logs, and the event dashboard adds a view
beside them: every event on one page, with its publisher and its receivers. It
reads the history held by the broker (the newest 5,000 entries), so it can be
started at any time, in the second terminal:

```sh
docker compose --profile dashboard up -d --build event-dashboard
```

Then open <http://localhost:8088>. The port is published on this machine only,
since the page shows whole payloads.

- **Graph Only** draws one bubble per event, labelled with its type, with a
  solid arrow from its publisher and a dashed arrow to each receiver. An event
  published again, or received again, carries a `×2` mark in place of a second
  bubble or arrow. A click on a bubble shows the event as published, and a
  click on a dashed arrow shows it as that receiver got it.
- **Logs Only** holds one card per event published and one per event
  received, newest first.
- **Split View** shows both, with a divider to drag.

The slider replays the graph one step at a time and follows new events while
it sits at its end.

The **Workflow** list at the top scopes the page to one workflow by its
`correlationid`. A click on any value of an event, on a card or in a detail,
adds a filter chip for it, and the filter is kept in the URL, so a reload or a
bookmark keeps it. In this chapter a request and its reply show as two
workflows: an event with no `correlationid` is a workflow of its own, until
chapter 2 adds the attribute. The page opens on the events from the moment of
opening, and **Start from now** does that again; choosing a workflow in the
list shows it whole, even one run earlier.

The Planner and the demo script carry `REPORT_RECEIVED_EVENTS: "1"` in
`compose.yaml`: each event received by them is reported on the `log` topic, so
the dashboard draws them as receivers. The audit consumer carries no such
setting and is not drawn. More about the dashboard is in
[its README](../../components/event_dashboard/README.md).

## Shutting down

Stop and remove all of the chapter's containers, including the optional
profile ones and the dashboard. Kafka keeps its events inside its container, so
a plain `down` already discards them. Add `--volumes` to also discard Ollama's
downloaded models:

```sh
docker compose --profile demo --profile audit --profile dashboard down
```

The audit record in `data/audit.log` stays on disk. Delete it to start the next run clean. To
write the audit record to another directory, set `AUDIT_DIR` in the shell before `up`.

## The whole demo in one command

`demos.sh` runs the three acts from start to end, with the commands given above, and checks
that each act ends as described: it reads the events on the broker and the audit record, not
the stream. A scripted model takes the planner's model's place, so the script needs no `.env`
and no key, and every run has the same outcome; each request is held for 15 seconds instead
of 45. The script runs as a Compose project of its own, `ch01-demos`, with no host port, so a
demo started by hand keeps running beside it, and its audit record is written to a temporary
directory, never to `data/`. Once the images are built, a run takes one and a half to three
minutes:

```sh
./demos.sh
```

With `--real`, the same acts run on the model of your `.env`, at that model's cost and pace.
With Ollama in Docker, the first such run downloads the model again, into a volume of the
`ch01-demos` project:

```sh
./demos.sh --real
```

## Tests

Run every chapter 1 test suite, each inside its component's own image, with
no Kafka, no network, no API key, and no `.env`:

```sh
./test.sh
```

The same suites can be run one at a time:
`docker compose -f compose.tests.yaml run --build --rm tests-planner`, etc.

## Troubleshooting

- **The demo hangs forever in Act 1.** Look at the `planner-1`
  lines in the stream: an invalid or missing API key shows up there, not in
  the demo.
- **A component starts again and again.** Every long-running service runs under
  `restart: on-failure`, so a process that ends with a failure is started again. A component
  failing at every start, for example on a setting missing from `.env`, repeats the same
  error in the stream, with a longer pause before each new start. Stop it with
  `docker compose stop` and the service's name, correct the cause named in its log, and
  start it again.
- **`kafka` is unhealthy on first start.** Give it a few seconds; the
  healthcheck retries for a minute before anything else starts.
- **The first `docker compose up` with Ollama takes minutes.** The model
  (about 35 GB) downloads once into a volume, and the planner waits for it;
  later starts are quick. The first reply is also slower while the model loads
  into memory.
- **Ollama is slow.** You are likely running it in Docker on the CPU. See
  [Local models with Ollama](../../README.md#local-models-with-ollama) in the
  repository README for the GPU options: native Ollama on Macs, `OLLAMA_GPU=1`
  on NVIDIA machines.
- **45 seconds per request is too slow for you.** The planner holds every
  reply to the chapter's 45-second inference time so the acts are easy to
  follow. Set `PLANNING_SECONDS=0` in `.env` to remove the hold (Act 2's kill
  window shrinks to your model's real speed).
