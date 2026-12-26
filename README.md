# The `agentic_eda` Library, and the Travel Agency Built on It

Companion code for *Event-Driven Agentic Architecture: Building enterprise-grade multi-agent
systems* by Milen Kovachev. Two things are here, kept apart on purpose:

- **`agentic_eda`, a library** for attaching an agent of any framework to an event broker:
  a swappable `EventBroker` port with Kafka as the first adapter; three store ports with
  PostgreSQL as the first adapter, the `StateStore` for an agent's business state, the
  `Journal` committing that state and the states created with it in one transaction, and the
  `StateView` for read-only views of committed states; event contracts as code; and an
  activator that validates what comes in and what goes out and keeps the state between
  activations. It names no business.
- **The Travel Agency**, one application built on it chapter by chapter: autonomous agents
  from five frameworks (LangGraph, Google ADK, PydanticAI, CrewAI, LlamaIndex), traditional
  deterministic services, and simulated suppliers.

To build an application of your own, start from [starter/](starter/): the smallest
application on the library, in a business that is not travel, with a README walking
through making it yours.

## How this repository works

Everything lives on `main`, organized so the whole book's code is visible at a glance:

- **`components/`**: every component of the application as a self-contained directory
  containing sources, Dockerfile, pinned dependencies, and unit tests. A component is built
  for the chapter that first uses it and grows by addition: a later chapter adds behaviour
  behind a setting that is off by default, so every earlier chapter's stack still runs from
  the same tree. Where a chapter replaces a component, as chapter 2 replaces chapter 1's
  Planner, the earlier one stays in the tree beside it. Beside the components,
  `components/event_dashboard/` holds a tool rather than a component: the event dashboard,
  showing on one page each event, its publisher, and its receivers.
- **`lib/agentic_eda/`**: the library, holding the `EventBroker`, `StateStore`, `Journal`, and
  `StateView` ports and their adapters, the `@event` contracts, and the agent activator. It never imports the application, and its
  test suite runs in an image without it. It is the book's reference implementation, taught
  one part per chapter, with no promise of a release cycle. Its integration gate,
  `lib/agentic_eda/integration.sh`, runs its mechanisms in a small bank built on the library
  alone, as two replicas on Kafka and PostgreSQL, with no model.
- **`lib/travel_agency/`**: the application's shared code, holding the event-type constants,
  the event catalog as code with its shared value objects, the form of each channel, the
  channels' one reading of the
  Front Desk's entries, and the few rules read by several components, such as the characters
  allowed in a customer's message.
- **`lib/supplier_world/`**: the one seeded world the supplier simulators share (cities,
  airports, hotels, routes), installed by the simulators and the tests that build requests
  for them, never by an agent: the suppliers stand for systems outside the agency.
- **`lib/gate_support/`**: what the gates and the evaluations share (the readers of a run's
  records, the scripted model's rules for each agent, a run's first day, the check of a README
  against its demo script, and the model judge of the evaluations' records), installed in the
  image of the demo scripts and the gates' tests, never by a component.
- **`starter/`**: a small application of another business on the library alone, to copy
  and make your own.
- **`chapters/chNN/`**: one directory per chapter, with a README describing what the chapter
  demonstrates and how to run it, the Docker Compose files that assemble exactly that
  chapter's components, the chapter's demo scripts, and two gates: `test.sh`, which runs every
  test suite of the chapter inside its component's own image, and `demos.sh`, which runs the
  README's demo act by act and checks each act's outcome, on a scripted model in the provider's
  place by default, so it needs no `.env` and no key.
- **`scenarios/`**: the application gate, `./scenarios/test.sh`. It runs the walks of
  [design 07](design/07_scenarios.adoc) on the latest chapter's stack, on Kafka and PostgreSQL
  with a scripted model.
- **`compose/`** and **`docker/`**: one Compose fragment per infrastructure service (Kafka,
  PostgreSQL, Ollama), included by the chapters that need it, and the two shared images for
  demo scripts and tests.

Chapters 1 to 4 are built so far, chapter 4 without its destination and support components,
so nothing answers the Front Desk's requests for ideas and for support yet. The design covers
the whole book.

Working in a chapter's directory brings up exactly that chapter's stack:

```sh
cd chapters/ch01
docker compose up -d --build
```

**Tags pin the book.** `main` moves as chapters are written and fixes land; tags don't. Each
chapter is tagged (`chNN-1.0`) when it goes to print and re-tagged after errata, with a
release per tag, so the code in your printed copy is always reachable.

## The application design

| Document | Contents |
|---|---|
| [design/01_system_overview.adoc](design/01_system_overview.adoc) | The business, architecture, and every component: 12 agents, 6 vendor simulators, 14 deterministic components, the Ports |
| [design/02_workflows_and_events.adoc](design/02_workflows_and_events.adoc) | The workflow catalog and the event catalog |
| [design/03_chapter_mapping.adoc](design/03_chapter_mapping.adoc) | What each chapter adds to the system |
| [design/04_implementation_design.adoc](design/04_implementation_design.adoc) | The low-level design: port surfaces, event envelope, naming, the agent activator, and repository conventions |
| [design/05_data_consistency_and_state_model.adoc](design/05_data_consistency_and_state_model.adoc) | How state stays consistent: one writer per aggregate, ordering per key, the Trip's operations, and what the activation protocol leaves open |
| [design/06_customer_relations.adoc](design/06_customer_relations.adoc) | Customer Relations, `FrontDesk`, channel adapters, and `TripsView`: routes, event schemas, tools, and scenario invariants |
| [design/07_scenarios.adoc](design/07_scenarios.adoc) | Six key scenarios walked step by step across every context: one trip in chat, one across channels, the Paris runs, approval then disruption, two parties with flexible dates, and a trip that does not fit |

## Requirements

- git
- Docker with Docker Compose
- An internet connection
- An API key in `.env` for a model provider: the book's default model is Claude Haiku 5.5,
  whose key is paid, and a key for Gemini, OpenAI, or any provider supported by LiteLLM
  works too; or no key at all, choosing a free local model via Ollama (see
  [Local models with Ollama](#local-models-with-ollama))

That is the whole list: every component, demo, and test runs in containers, identically on
Mac, Windows, and Linux. Host Python is never required.

## Local models with Ollama

Every model choice is a block in the root `.env` (see `.env.example`), and the stack always
reaches Ollama at the same internal address, so switching between the options below changes
nothing else, and none of them involves chapter-specific setup.

**In Docker, on the CPU (zero install).** Uncomment the Ollama block with `OLLAMA_ENABLED=1`
in `.env`. Works on every machine with the memory for the model; the first start downloads the
model (about 35 GB) into a volume. It is also the slowest option: on macOS in particular,
Docker cannot use Apple GPUs, so containerized Ollama always runs on the CPU there. The book's
measurements of the local example, `qwen4:35b-a3b`, were made on Ollama on the host only, never
in a container.

**On a modern Mac, with the Apple GPU (recommended on Apple Silicon).** Run Ollama natively
on the host, where it uses the GPU through Metal automatically, and let the containers call
it. Install Ollama, give it the context length of the Ollama blocks (the variable must be set
before the server starts), start it, then download the model once. (Installing the
[desktop app](https://ollama.com) instead of using brew works the same; it runs the same
server from the menu bar, and reads the same variable when started after it.)

```sh
brew install ollama
launchctl setenv OLLAMA_CONTEXT_LENGTH 32768
brew services start ollama
ollama pull qwen4:35b-a3b
```

Then use the host block in `.env` (`OLLAMA_API_BASE=http://host.docker.internal:11434`) and
leave `OLLAMA_ENABLED` unset: no Ollama container runs at all.

**On Linux or Windows, with an NVIDIA GPU.** The containerized Ollama uses the GPU directly:
set `OLLAMA_GPU=1` in place of `OLLAMA_ENABLED=1` in `.env` once the runtime is in place.

- *Windows:* Docker Desktop with the WSL 2 backend and a current NVIDIA driver. GPU support
  is built in; nothing more to set up.
- *Linux:* install the NVIDIA driver and the
  [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html),
  then register the runtime with Docker and restart the daemon:

  ```sh
  sudo nvidia-ctk runtime configure --runtime=docker
  sudo systemctl restart docker
  ```

- Verify on either system; this prints your GPU's name if containers can reach it:

  ```sh
  docker run --rm --gpus all ubuntu nvidia-smi
  ```

The local example is `qwen4:35b-a3b` (about 35 GB), the local model of the book's
measurements, with its reasoning off (`LLM_REASONING_EFFORT=none`), as it was measured; it
needs a machine with more memory than its size. Another model is one change of the
`LLM_MODEL` string in `.env`, and the download happens automatically; a smaller one runs on a
smaller machine, and its answers are weaker (the measurements are in
[design/04_implementation_design.adoc](design/04_implementation_design.adoc), under "What an
Agent Requires of Its Model").

Ollama reads a request up to its context length, and cuts a longer request with no error. The
Ollama blocks set it to 32768 (`OLLAMA_CONTEXT_LENGTH`, read by the Ollama container; an
Ollama on the host reads it from its own environment, as above). Two requests are too long
for it at their default settings, so the Ollama blocks set a lower limit on each. The figures
below are tokens as counted by Claude Haiku 5.5; a local model counts its own way.

- *The Booking agent's proposing request* held up to about 68,500 input tokens on the book's
  five-item trip, at its default cap of 150 alternatives. `BOOKING_PROPOSING_CAP=32` is the
  largest cap whose request leaves room for an answer of 16,000 tokens in 32768.
- *The Planner's ranking request* grows with the rows shown and with the fares of each row, and
  a row of several journeys has many fares: up to 8 for three journeys, and 16 for four. At the
  default of 60 rows it held up to about 25,000 input tokens on the book's flights of three
  journeys, and 70,100 on flights of four. With `PLANNER_RANK_ROWS=20` a request of at most
  three journeys holds up to about 15,600, which leaves room for an answer of 16,000.

The lower limits have a cost: the model chooses among fewer alternatives, and code decides
which ones it sees. A stay with a room left in more than 20 hotels, for one, is ranked on a few
of them, and the others follow in the plan in code's order. The Planner's 20 rows were chosen
from the size of its requests, and were not measured on the local model.

Some requests stay longer than these limits allow for. The Planner's request for flights of
four or five journeys holds up to about 27,100 input tokens at 20 rows: it is read whole, with
about 5,600 left for the answer in place of 16,000. The Booking agent's alternatives are longer
where an item's flights hold three or more journeys, so its request at the same cap is longer
too. A local fallback model beside a provider's model is sent the same requests as that model,
so it needs the same two limits, or a longer context.

A machine with the memory for it may raise the three settings together: the defaults of the two
limits need a context length of 131072.

Per-chapter setup instructions are in each chapter directory's README. Minimal web UIs join
as the channels grow: Web Chat (`:8000`) and SMS (`:8003`, a mock handset at `/feed`) in
chapter 4, the self-service Web Portal (`:8001`) plus email (`:8002` webhook, `:8025` Mailpit)
behind an NGINX reverse proxy in chapter 5, and a manager approval console (`:8004`) in
chapter 8. The book's examples run from scripts and never depend on the browser shells; they are
included for convenience.
