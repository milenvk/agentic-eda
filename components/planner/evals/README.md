# The Planner's evaluation

How often the Planner puts the right answer first, on the simulators' offers and a real model.
The evaluation measures the shipped prompts (`planner/prompts/`) and the code between them:
a new prompt version, a new model, or a new value of `PLANNER_RANK_ROWS` is judged by it, on
the same day as its baseline.

- [planner_cases.py](planner_cases.py): 37 cases, each a party's words about one item
  (round trips with a window of three days either way, an open jaw, a one-way flight, flights
  of three and of four journeys on their dates, stays in Lisbon and Madrid with a range of
  seven days at each end, and stays of four nights in Rome, Bangkok, and Johannesburg on
  their dates), the rule of the right answer in words, and a judge in code. The stays cases
  ask for an area read from the hotels' descriptions (a walkable area, a quiet one near a
  landmark, one near the airport), an amenity as a must or as a liking worth a stated part of
  the price, free cancellation, and stars. A few cases of either kind place a price range on
  the item (a highest total as a liking or as a must, or a lowest total), and code tests
  the range itself. Three sets of their own stand beside the 37: the six gem cases, the six
  labelled cases and the three flexible cases, each with a section below.
- [planner_eval.py](planner_eval.py): fixes each case's right answers, runs the Planner's
  real graph, records each run, and prints a summary table.
- [plan_requests.py](plan_requests.py): plans the requests of Booking's evaluation once, on
  the simulators and a model, and writes each plan with the model's recorded answers, for
  Booking's evaluation to read.

## The right answer, fixed before any model is asked

At the start, each case's judge reads every candidate offered by the simulators for the item:
every way of flying the journeys built from every offer of the window (one ticket or several,
together covering every journey once, by every way of dividing the journeys into tickets,
each journey departing three hours or more after the one before it lands, with no filter, no
bound, and no price check), or every stay of every pair of dates.
The ways of flying are the evaluation's own: it searches the airline through the Planner's
client, every group of journeys on every combination of its days and with no budget, and builds every way with its own product over the ways of dividing the journeys, its
own test of the three hours between journeys, and its own reading of each journey's day and
times from the flights' segments (a time of day counted on the travel day, which starts at
04:00). It shares no code with the Planner's candidates, so that a fault of the Planner's
builder is never part of the judge's own view; a test of chapter 2's gate checks that both
count the same candidates on two items.
Its right answers are the candidates passing the rule. A case with no right answer is
rejected, and so is a case with more than 2 percent of its candidates right (at least 8 are
always allowed): such a rule cannot tell a good plan from a poor one.

## What a run records

Each run plans the item with the Planner's own graph, against both simulators, with the model
named by `PLANNER_MODEL` or `LLM_MODEL` (any LiteLLM route, a local Ollama included). Its
record holds the place of the first right answer in the plan, as its alternative and its fare
(first: the first fare of the first alternative; in the first ten, and in the plan at all: any
fare of those alternatives); for a labelled case asking something of the plan as a whole,
whether the plan holds it (`plan_right`, null for every other case); the step losing a right
answer when none is first (the plan holding no alternative, the search, the hard filter, the price
check, the cut, the ranking's answer unusable, or the ranking's order), with the reason of a plan holding no alternative in a field
of its own (`unavailable_reason`); the predicates and order keys dropped as invalid; the model
calls, each call's input and output tokens where its usage was read, and the seconds.
Every record is one JSON line in `runs/`, written as soon as the run ends: an evaluation
stopped halfway is continued by the same command, and a case's run already recorded is never
asked again. A file of records written in an earlier shape is refused, naming the file, and
another file is named with `--out`.

## The kind of a run, its cost, and its thresholds

A run on a model names its kind: the commit measured (`--commit`), a counted run, or
a development run (`--development`), never counted. A dry run names neither. Every record
names it too, with the sha256 of the Planner's prompt files and of the JSON schemas of its two
typed answers, and the value of `PLANNER_RANK_ROWS`. Before any request, the evaluation checks
the two checksums against the freeze in `planner_eval.py` (`PROMPTS_SHA256` and
`ANSWERS_SHA256`): a changed prompt or answer is refused until the freeze is set anew, so a
count always measures the texts named. A run on a model sets no fallback model, since a count
of the fallback's answers is no count of the model measured. A file of records is continued
only by a run of the same kind, commit, model, value of `PLANNER_RANK_ROWS` and texts; any
other is refused, naming the record. A record written before these guards names no commit and
no checksum: such a file is never continued and never counted, and `--unstamped` reads it again
under a heading saying so, with the thresholds beside its counts, and exits 0.

With `--cap`, no item starts when the cost of the runs recorded in the file and in each file of
`--spent-in`, with one item at the limit, would pass the cap in USD. Each call is priced at its
record's model's price (`PRICES`, by the tier of its input tokens), and a call failed with no
usage read at its cost at the limit (its prompt's most output tokens). A model of no row of `PRICES` given a cap is refused
before any request; a local model takes a row of its own at zero, written by the person running
it. A call answered with no usage stops the run, its record written, since its cost cannot be
read. `--prices` prints the table as canonical JSON.

The thresholds are read on every case of a set, three runs a case: the right answer first in at
least 95 of the 111 runs of the 37 cases, and in the plan in at least 110 of them; the right
answer of the six gem cases in the first ten in at least 15 of 18. A change (a new prompt
version, a new model, a new value of `PLANNER_RANK_ROWS`) is read against a counted run of the
same day with `--against`: first place on the 37 cases at most 3 of 111 runs lower, and the
gem cases in the first ten at most 2 of 18 lower. A counted run of every case of its set exits
6 where a threshold is missed, and 7 where one cannot be read, as when a case is rejected and
its runs are missing. A development run, a dry run and a run of a part of the cases read no
threshold and exit 0. The other exits are 2 for a run refused before any request, 3 for a run
stopped at the cap, and 5 for a call answered with no usage.

The cut is code's last step on the rows shown to the ranking, made where more rows are open
than `PLANNER_RANK_ROWS`: code keeps the rows of every choice beaten by no other on all of
the parties' concerns at once (`planner/concerns.py`). A right answer is lost at the cut
when it is open before the cut and not among the rows shown to the ranking.

A right answer is lost at the search when one of its tickets is not among the offers found: the
Planner searches within a budget (`planner/search_plan.py`), and the evaluation without one.

The plan's first places are the rows ranked by the model, then the other rows shown to it, in
code's order. Where the cut was made, the places left are filled for variety from the other
open rows (`planner/variety.py`), so a right answer lost at the cut may still be in the plan,
after the rows shown.

## The dry run

With `--dry-run` no model is asked: the translation of each case is written by code as a
perfect reader would write it, and the ranking puts the right answer first by the code listed
for its fare or rate plan, wherever its row is listed. Every case must then find its right
answer first; where one does not, the Planner's code or the case is at fault. Chapter 2's
gate runs the dry run in `tests-planner-with-suppliers` on every case: a dry run of every
case takes about half a minute.

## The gem cases

The six gem cases (`GEMS` in [planner_cases.py](planner_cases.py)) have right answers just
outside the parties' liking or away from the cheapest (a flight half an hour outside a
liking at a much lower price, London's other airport, the best by a rate stated by the
parties), each with more rows open than ranked. A cutoff at the liking, or the best rows
by one ordering, would lose such an answer before the ranking; the cut keeps it, and chapter
2's gate checks that the dry run of the gem cases makes the cut in each and finds every right
answer first. Against a model, the gem cases measure whether the ranking weighs the trade.
`--set gems` chooses them (`--set all` chooses both sets, the 43 cases, and `--set cases`, the
default, the 37 cases alone), as in this dry run of the gem cases from the repository root (the second
command stops the simulators):

```sh
docker compose -f chapters/ch02/compose.tests.yaml run --build --rm tests-planner-with-suppliers python evals/planner_eval.py --dry-run --set gems --out /tmp/gems.jsonl
docker compose -f chapters/ch02/compose.tests.yaml down
```

## The labelled cases

Every other case is one wish of ordinary strength judged on the item, so its words alone say
how firm it is. The six labelled cases (`LABELLED` in [planner_cases.py](planner_cases.py))
hold their wishes as the Booking agent sends them, as fields, and measure two rules of the
prompts, for flights and for stays:

- *The label decides, whatever the words.* Two musts are worded as likings (an airport, an
  amenity), and one nice to have is worded as a must. Following the words puts a choice
  breaking the must first, or filters out the right answer of the nice to have.
- *A wish depending on a choice made for another item is kept in words.* The same parties hold
  another booking, not shown to the Planner: a flight landing at an hour not known yet, with
  four hours asked between the landing and this departure, and a hotel in another city, to be of
  one class with this one. Any hour or any number of stars
  tested for such a wish is a guess. A sixth case has a wish judged across the whole and
  settled by the item itself (an airline refused on every leg), to be translated like any
  other: a scoping turn ending with no accepted call places the whole text there.

The right answer first is read as in every case: for a wish depending on another item, it is
the best choice by the item's own wishes, since the ranking is told not to weigh the other.
Five of the six also ask something of the plan as a whole (`PlanRule`), read from its
alternatives, its fares and the likings marked as broken, and never from the model's words:

- a must keeps the choices breaking it out of the plan;
- a wish kept in words leaves both ends open: the plan holds a flight at the first departure of
  the day and one at the last (or a hotel of the fewest stars offered and one of the most),
  each with a fare marked as breaking nothing. A figure guessed between the two ends removes
  or marks one of them, whichever the figure is. A figure past either end parts no choice from
  another, and passes.

The items of those two cases have fewer rows open than ranked, so the plan holds every row not
removed by a filter, and a choice missing from it was removed by a test. The summary's column
`plan right` counts the runs of these five cases alone. The translation of each run is in its
record, for reading a miss.

`--set labelled` chooses them, and `--set all` does not: `all` stays the 43 cases read by the
thresholds, and no threshold reads the labelled cases, so a counted run of them says so and
exits 0. They are recorded in a file of their own, with the cost of the other file counted
through `--spent-in`; the 18 runs of three runs a case are about a seventh of the 129.

## The flexible cases

The three flexible cases (`FLEXIBLE` in [planner_cases.py](planner_cases.py)) are flights of three
to five journeys, each journey with a window. The first two need more searches of the airline than
the Planner's budget of 600, so their plans are made on a search cut short: the right answer of
one is on the days asked for, and that of the other has one journey moved by a day. The third, of
three journeys with three days either way, is within the budget and searched whole. Every firm
requirement is a test of one journey's flights (hours of departure, a fare changed for free, no
stop), so that the judge, having searched every combination of days, combines only the flights
passing it (`Case.firm`).

The set measures a plan made on a search cut short, by a model told in both of its requests that
the search was cut short. The right answers of the first two cases are bought on days within the
budget, so a miss there is never the budget's: it is lost at a later step. The third case is the
control, the same work on a search made whole. What the budget leaves out is no part of the
measure, and the case `RESIDUE`, below, shows it.

`--set flexible` chooses them, and no other value of `--set` does. No threshold reads them, so a
counted run of them says so and exits 0.

One case more, `RESIDUE`, is in no set, since it is built to lose its right answer: four journeys
around the world with the days left open and the cost first, where the cheapest way holds a ticket
of three journeys moved by five days in all. The budget ends in an earlier round. Chapter 2's gate
checks that this ticket is in no search of the Planner's, that the plan holds other alternatives,
that the loss is recorded at the search, and that the plan's note says how far the search went.

## Running it against a model

Run three runs of every case against a model served on the host, here a local model on
Ollama with its reasoning switched off (`LLM_REASONING_EFFORT=none`, which LiteLLM turns into
Ollama's `think: false`), from the repository root (the first command builds the Planner's
image, starts both simulators, and writes the records into
`components/planner/evals/runs/`, and the second stops the simulators):

```sh
docker compose -f chapters/ch02/compose.tests.yaml run --build --rm -e PLANNER_MODEL=ollama_chat/qwen4:35b-a3b -e OLLAMA_API_BASE=http://host.docker.internal:11434 -e LLM_REASONING_EFFORT=none -v "$PWD/components/planner/evals/runs:/app/component/evals/runs" tests-planner-with-suppliers python evals/planner_eval.py --runs 3 --development
docker compose -f chapters/ch02/compose.tests.yaml down
```

On Linux, the host's address on the Docker bridge (often `172.17.0.1`) takes the place of
`host.docker.internal`. Without `-e LLM_REASONING_EFFORT=none` the local model reasons as it
does by default. The command measures the default of 60 rows, and at 60 the longest ranking
requests pass a context length of 32768, so Ollama cuts them with no error;
`-e PLANNER_RANK_ROWS=20` measures the setting of the Ollama blocks of `.env.example`. For a provider's model, `PLANNER_MODEL` names its route and its key is
passed the same way, such as `-e ANTHROPIC_API_KEY` with the key exported in the shell; a
counted run names its commit and a cap, as in `--set all --runs 3 --commit <the commit
measured> --cap 0.50` (the 129 runs cost about 0.34 USD on Claude Haiku 5.5).
`--cases` takes ids separated by commas, and `--dry-run` asks no model.

A count is comparable only with another count from the same day, on the same build: a model's
reading of a borderline case drifts from day to day.
