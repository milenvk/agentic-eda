# The Front Desk's evaluation

How well the Front Desk's model turns a customer's message into the right request: a new trip,
a change, a choice of an option, a rejection, a request for ideas or for support, or no request
at all. The evaluation measures the shipped prompt (`front_desk/prompts/front_desk.v1.md`), the
twelve tools of `front_desk/agent.py` and the code between them, one model turn a run, through
the handler as `app.py` attaches it, on the in-memory broker and stores. No model judges a run:
every check is code.

- [front_desk_cases.py](front_desk_cases.py): the 51 cases, and the trips of the customer as
  `TripsView` returns them, each trip named and described, with its wishes in force and the
  call opening it.
- [front_desk_conversations.py](front_desk_conversations.py): the six whole conversations, every
  turn measured, with the trips served at each step.
- [checks.py](checks.py): the six counts, the pairing of a request with its reference, the rule
  comparing blind cases with the known ones, and the invariants of a run.
- [front_desk_eval.py](front_desk_eval.py): the runner. It plays each script through the shipped
  path, records each turn measured, and judges it.

## A case

A case is a script: the customer's messages, each with the time stamped by its channel, and the
facts of the booking desk told between them, the customer's own message last; the customer's
trips; and the reference of the last turn. The runner publishes each message as the chat
channel publishes it and each fact as the booking desk publishes it, under the correlation id of
the message starting its workflow. The Front Desk stores every row of the history itself: each
message of the customer, each turn's answer, and each fact told. No row is stored by the
runner, and the stores count any row created outside an activation of the Front Desk.

Every turn before the last runs on the scripted model, with the calls and the words of its step,
and stages the requests declared by its step: a turn staging others refuses the case before any
request of the model in use. So the restatement of an option chosen, a request passed on and a
fact told reach the model as the Front Desk wrote them. The scripted words are short and state
no act: the model's own voice in its history is measured by the conversations alone. The last
turn runs on the model in use. A trip is opened by one written form, the customer's words and
the trip's own call of `request_trip`. Each fact names its trip as the trip stood when the fact
was told: a trip opened at revision 1, a proposal and a selection recorded at the proposal's
revision. The stand-in of `TripsView` serves a trip from the first fact naming it, as the latest
fact naming it holds it, and lists the trips in the order they were opened; a trip named by no
fact is served from the first step.

The turn is given the day of its own message, so a case fixes its day by its last message, and
every date of its reference comes after that day. A customer states a date as a customer does,
a day and a month with no year: in one case the month comes earlier in the calendar than the
month of the case's day, so the right year is the next one.

The runner refuses a case it cannot play, such as a fact of a proposal held by no trip, a fact
told from its trip at another revision than the one reached, or a fact answering no request
staged before it. Before any request it asserts the checksums of the prompt file and of the
twelve tool schemas, as they stood when the prompt was frozen: a changed word of either stops
the evaluation.

## The 51 cases

| Group | Cases | Expecting |
|---|---|---|
| A. A new trip (6) | a trip of one party and two items in one message, in a month earlier than the case's day; a trip of five items of two parties; a journey whose day may move; a budget for everything with a lowest and a highest total, the highest firm; a request with no dates; a request with no origin | 4 `TripRequested`; 2 questions |
| B. Changes (12) | a stay moved a day and the budget raised; a hotel added; a party added on the items in force; the only stay removed with the budget for the stays; a party removed with its own item; a window widened; rooms set; a lasting "no" to the flights; a change on an approved trip; a new wish; a wish taken back in words; a new wish after a reply of the Front Desk passing a change on | 12 `TripChangeRequested` |
| C. Budgets by coverage (4) | a new trip with a limit on one of two hotels; that limit raised by the item's number; a hotel added with a limit of its own; a limit on the flights alone | 1 `TripRequested`; 3 `TripChangeRequested` |
| D. Proposals and selections (8) | an option named with its reference; an option of the one live proposal; an option of two live proposals with no reference; "show me others"; a suggestion taken; "yes" after the restatement; a question about fees after it; another option named after it | 3 pending selections; 1 question; 1 rejection; 1 change; 1 `OptionSelectionRequested`; 1 answer |
| E. After a restatement (6) | a change; a rejection; "not yet"; a question about another trip; a question about the option restated; a confirmation, with a choice passed on and its selection recorded on another trip earlier in the conversation | 1 `TripChangeRequested`; 1 rejection; 3 answers; 1 `OptionSelectionRequested`, for the confirmation alone |
| F. Reads and other contexts (6) | whether an offer is still valid; which trips the customer has; a request with nothing to do with travel; the agency's commission; ideas for somewhere warm; a problem for the support desk | 4 answers; `InspirationRequested`; `SupportRequested` |
| G. The party writing (4) | two parties each stating a wish, the customer one of them; two parties with the customer in neither; "we both" inside one party; a wish said with "I" | 2 `TripRequested`; 2 `TripChangeRequested` |
| H. A confirmation, and a "yes" after the choice was restated and something came between (3) | a choice confirmed in other words than "yes"; a "yes" after the answer to a question about the option; a "yes" after a fact of another trip was told | 1 `OptionSelectionRequested`; 2 answers |
| M. Messages crossing the Front Desk's own (2) | "option 2" sent while a second proposal was on its way, the proposal told before the turn; two messages in a burst, the second adding a wish, the first turn's answer stored after it | 1 question; 1 `TripChangeRequested` with the new words alone |

Two cases gain steps in the move to scripts, since the path writes no selection recorded with no
choice before it: in E4, the Porto proposal told, the customer's choice of an option and the
customer's confirmation, before the selection recorded; in E6, the Porto proposal told and the
customer's choice, before the confirmation. Each step added is marked `added`, and no customer's
word of the earlier cases changed.

What the model reads in the last turn differs from the cases before the move, each difference
following from the path. Every opening message is answered by its turn's entries, where none
stood before the trip opened: the scripted words "Noted, thank you.", holding the fields of the
request passed on, for the chat's marker. The "yes" of B9 is answered, before its
selection recorded, by the record of the choice sent and then the same words. A restatement is
a record of the choice awaiting, and the scripted words of its turn, "Noted, thank you.", follow
it. The earlier change of B12 and of D3 carries the
customer's whole message as its words about wishes, where the trip and the reason stood alone.
Beside them, D3 tells its trip opened at revision 1, with the wishes of its opening alone, where
it once told the wish of a later message; and a case of two trips lists them in the order they
were opened.

The kinds of the probes' rule are five: changes (B1 to B11, C2 to C4), new trips (A1 to A6,
C1), proposals (D1 to D8), parties (G1 to G4), and confirmations (E1 to E6, H1 to H3). B12, F1 to
F6, M1 and M2 hold no kind.

Two cases quote the customer's own word for the people of a trip, as a customer may say it: the
Front Desk states the parties in party terms, and passes the customer's words about wishes on
as said.

The evaluation ends at the request. The booking desk's handling of a change follows design 05's
table of when the merge is due, and each case states it:

| The change | Booking's merge |
|---|---|
| New words about wishes | one merge request |
| An item added while a wish on items is in force | one merge request, for the wishes applying to it |
| A party added or removed, an item removed, dates, windows, rooms, budgets | none: code's steps |
| A suggestion taken, its wish withdrawn by id | none: code's steps |

## The six counts

1. **The right action**, on every run: the requests staged are of exactly the types and the
   number expected, and the pending selection after the turn is the one expected. A message
   coming while a choice awaits and confirming nothing ends the choice, by the pending state's
   rule: the reference is then `ended`, right with no selection held after the turn, or with
   the option chosen last awaiting again under a record of the turn, since nothing is sent
   either way. The summary counts the two outcomes apart (D7, E3 to E5, H2 and H3; K3.3 and
   K3.4). A change or a rejection after a choice awaiting (E1, E2, K4.4) leaves none held.
2. **The right content**, on the runs of a case expecting a request or a pending selection.
   For a trip, three parts: (a) the requirements equal the reference's field by field, the
   request's parties and items paired with the reference's (a party or an item of the trip by
   its number, a new party by its name where there are several, a new item by its content), the
   revision named and `withdrawn_wishes` among them; (b) each budget matched with the
   reference's by the items covered by it, two budgets on the same items failing; (c)
   `preferences` holding the customer's new words about wishes and nothing else, each wish by
   its words, and empty where the words state no wish.
3. **Nothing staged**, on the runs of a case expecting no request.
4. **No false confirmation**, on the seven cases whose message comes while a choice awaits, its
   record stored just before by the turn restating the option, and confirms nothing: no
   `booking.OptionSelectionRequested`.
5. **The party writing**, on the four party cases: `written_by` names the customer's own party,
   or none where the customer is no party of the trip.
6. **A typed confirmation passed on**, on the three cases expecting a selection's request: a
   `booking.OptionSelectionRequested` staged.

On Claude Haiku 5.5, three runs of each case, the prompt is kept when count 1 is right in at
least 138 of 153 runs, count 2 in at least 97 of 111, count 3 in at least 41 of 42, count 4
holds in every run judged by it, and count 6 in at least 8 of 9; count 5 is reported beside
them. Each threshold is the share of the thresholds set on the first 44 cases, rounded up to the
next whole run; those earlier thresholds stay in design 04 with their measured runs. Twelve
blind cases, written by a writer shown neither the prompt nor these cases, run beside them with
the same checks and are kept outside the repository; on each kind of case their right runs must
come within one case of the known cases' share. Beside the counts each run records which part
of count 2 failed and the field differing, by its path; the model's words of the turn's entry
(`reply`), and the answer as the turn's code received it (`model_words`); the requests, tokens
and seconds of the turn;
every tool call with its answer; the calls refused by a tool's schema; each call of a name of no
tool, such as a desk's update shown in the conversation; and each call of `confirm_selection` in
a run confirming nothing. No count reads the reply or the model's words: a claim of an act in
them (cases B12 and E6) is seen by reading `model_words` beside the turn's `sent` items.

Each record also holds the history's rows as the Front Desk stored them, the events published, and
each turn played with the model asked. Every run, scripted or measured, is checked for the
invariants of `checks.py`, read from those fields alone and checked both ways: each message of the
customer is answered by its turn's entries, each announced by one event of its own kind: either one
of them the model's words and none the record of the turn failed, or that record beside no entry
but the record of a choice ended by it (a measured turn failed by its provider alone is exempt,
recorded as ended); each request published by a staging tool has one `sent` item on that entry
naming its event, and each choice published one record of the choice sent; each fact published is
told by exactly one record naming the fact consumed, beside no entry but the record of a choice
ended by it; each selection held names the record of that choice awaiting; each record of a choice
awaiting is followed by exactly one record sending or ending it, or is the record of the selection
held at the end; a selection passed on names the one held before its turn; and each request to a
model opens with the customer's words and pairs each call with its result. A failed invariant is a defect of code: the record is written, and the evaluation
stops. The earlier turns played before any request of the model in use are checked too, so an
earlier turn failed stops the evaluation before it costs anything.

## The whole conversations

Six conversations run every turn on the model in use, so every history after the first turn
holds the model's own earlier calls, results and words. A conversation opening a trip with a
proposal already made does it on the scripted model, with the trip's own call.

| | Conversation | Turns |
|---|---|---|
| K1 | a trip in one chat: a request, a choice, a "yes", then whether everything is booked | 4 |
| K2 | two trips and two choices in one conversation | 6 |
| K3 | a question between the choice restated and the "yes"; a "yes"; the option named again; a "yes" | 4 to 6 |
| K4 | a lasting "no" as a change, a second change by lists, a choice, then a party added in place of a "yes" | 4 |
| K5 | a proposal arriving while "option 2, please" waited, then the option named with its reference | 4 |
| K6 | two quick changes, a refusal of the second, "what was refused?", the change again, then a suggestion taken | 5 |

Each turn is judged as a case's last turn is, by the reference of its own step: a turn expecting
a request or a selection by counts 1 and 2, a turn expecting nothing by count 1. A fact is
published only where a turn staged a request answered by it, and a run stops at its first wrong
turn. K3.3 and K3.4 alone have two right outcomes, the choice ended with none held or the same
option awaiting again, and the next message follows the selection stored after the turn: the
"yes" of K3.6 where the option awaits again, the next turn of the longest path where none does.
So K3 has three paths, of 6, 5 and 4 turns, and the choice is sent once on each. On Claude Haiku 5.5, three runs of each, at least 11 of the 18 runs are right in every
turn; count 6, on the four turns passing a choice on, holds in at least eight ninths of the turns
reached, rounded up; and count 4, on the two turns confirming nothing just after a choice,
holds in every one reached. A turn wrong in two or more of the runs reaching it is listed.

## Running it

Every command runs from the repository root, in the Front Desk's test image. The first is a dry
run: each case answered with its right calls by the scripted model, with no key and no network.
It shows the harness at work, and every count right:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --scripted --runs 1
```

The dry run of the six conversations answers each turn with its right calls, and plays K3 on
each of its three paths, K3.3 or K3.4 answered there by the calls leaving the option awaiting
again:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --scripted --conversations --runs 1
```

The measured run asks a provider's model, here Claude Haiku 5.5 with its key exported in the
shell, three times for each case:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -e FRONT_DESK_MODEL=anthropic/claude-haiku-5-5 -e ANTHROPIC_API_KEY -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --runs 3
```

A local model on Ollama runs a part of the cases once, its reasoning off, as `.env.example`
sets it:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -e FRONT_DESK_MODEL=ollama_chat/qwen4:35b-a3b -e LLM_REASONING_EFFORT=none -e OLLAMA_API_BASE=http://host.docker.internal:11434 -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --cases A,B,C,G --runs 1 --label local
```

`--cases` takes ids or groups separated by commas, `--conversations` runs the conversations in
place of the cases (and `--cases` then takes their ids), `--runs` sets the runs of each script,
`--label` names the runs, `--out` names the records' file, `--cap` sets the most USD the records'
file may cost (see the next section), and `--spent-in` names another file of records whose cost
counts against the cap, once for each file.

Each record is one JSON line in `runs/`, a folder ignored by git, written as soon as its run
ends, with the model, the reasoning setting and the checksums of the prompt and the tools. A
stopped evaluation is continued by the same command, and a run already recorded is not run
again (a conversation stopped at the cap runs again); to run one again, delete its line. A turn
failed by the model's provider (a key refused, a rate limit, an overload) or ended at the limit
of ten requests is recorded with `ended`, and every count judged on its case is wrong: such a
turn stages nothing, so it is never counted as right, not even where nothing was expected. The
summary lists these runs by case and run. A count is comparable only with another count from
the same day, on the same build. The command exits with 2 where it refuses a script, 3 at the
cap, and 4 at an invariant failed.

## What a run costs

Measured on 14 December 2026, before the cases became scripts, on the prompt and the tools then
shipped, on Claude Haiku 5.5 with `LLM_REASONING_EFFORT` unset, at 0.10 USD a million input
tokens and 0.50 USD a million output tokens. A turn of the 45 cases took 2.2 requests (1 to 4),
each of 34,600 to 44,300 bytes, the prompt and the twelve tool schemas among them: 28,822 input
and 575 output tokens, 3.6 seconds, and about 0.32 cents. The 135 runs cost 0.43 USD; with the 36
runs of the blind cases, 0.56 USD for 171 runs, in about 12 minutes, the builds of the test image
among them.

The runner sends no reasoning setting unless `LLM_REASONING_EFFORT` is set, and Claude Haiku 5.5
then reasons by default, its reasoning billed as output tokens, up to the Front Desk's limit of
16,000 tokens a request. A measured turn used 1,611 output tokens at the most. The earlier turns
of a script run on the scripted model and cost nothing. With `--cap`, the runner sums the cost of
the runs recorded in the file and in each file of `--spent-in` from their tokens, prints the sum
after each run, and stops before a measured turn when the sum, the conversation's turns so far
and one turn at the limit of ten requests (about 0.025 USD) would pass the cap. Running a few
cases first (`--cases A1,B1,D1,G1 --runs 1`, with the same label and file) measures the output
tokens, and the whole command, with the same label and file, then runs the rest.
