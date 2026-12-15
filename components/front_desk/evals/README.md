# The Front Desk's evaluation

How well the Front Desk's model turns a customer's message into the right request: a new trip,
a change, a choice of an option, a rejection, a request for ideas or for support, or no request
at all. The evaluation measures the shipped prompt (`front_desk/prompts/front_desk.v1.md`), the
twelve tools of `front_desk/agent.py` and the code between them, one model turn a run, through
the handler as `app.py` attaches it, on the in-memory broker and stores. No model judges a run:
every check is code.

- [front_desk_cases.py](front_desk_cases.py): the 46 cases, and the trips of the customer as
  `TripsView` returns them, each trip named and described, with its wishes in force.
- [checks.py](checks.py): the five counts, the pairing of a request with its reference, and the
  rule comparing blind cases with the known ones.
- [front_desk_eval.py](front_desk_eval.py): the runner. It stores each case's conversation,
  publishes the customer's last message as the chat channel does, records the turn, and judges
  it.

## A case

A case is a stored conversation, each message with its `created_at`, the customer's message
last; the customer's trips; and the reference of the turn. The turn is given the day of its own
message, so a case fixes its day by its last message, and every date of its reference comes
after that day. A customer states a date as a customer does, a day and a month with no year:
in one case the month comes earlier in the calendar than the month of the case's day, so the
right year is the next one.

The Front Desk's earlier messages written by code are written by the runner from the case's
trip, never by the case: the message telling a trip opened, with the wishes in force as the
booking desk read them; a proposal; a selection recorded; the restatement of an option; and,
in a reply of an earlier turn passing a change on, code's line of the change, quoting the
case's reason, before the model's words of that turn.
Where a restatement is the last message sent before the customer's message, the runner sets
the customer's pending selection, as the Front Desk's own turn sets it.

The runner refuses a case whose last message holds no `created_at`, and before any request it
asserts the checksums of the prompt file and of the twelve tool schemas, as they stood when the
prompt was frozen: a changed word of either stops the evaluation.

## The 46 cases

| Group | Cases | Expecting |
|---|---|---|
| A. A new trip (6) | a trip of one party and two items in one message, in a month earlier than the case's day; a trip of five items of two parties; a journey whose day may move; a budget for everything with a lowest and a highest total, the highest firm; a request with no dates; a request with no origin | 4 `TripRequested`; 2 questions |
| B. Changes (12) | a stay moved a day and the budget raised; a hotel added; a party added on the items in force; the only stay removed with the budget for the stays; a party removed with its own item; a window widened; rooms set; a lasting "no" to the flights; a change on an approved trip; a new wish; a wish taken back in words; a new wish after a reply opening with code's line | 12 `TripChangeRequested` |
| C. Budgets by coverage (4) | a new trip with a limit on one of two hotels; that limit raised by the item's number; a hotel added with a limit of its own; a limit on the flights alone | 1 `TripRequested`; 3 `TripChangeRequested` |
| D. Proposals and selections (8) | an option named with its reference; an option of the one live proposal; an option of two live proposals with no reference; "show me others"; a suggestion taken; "yes" after the restatement; a question about fees after it; another option named after it | 3 pending selections; 1 question; 1 rejection; 1 change; 1 `OptionSelectionRequested`; 1 answer |
| E. After a restatement (6) | a change; a rejection; "not yet"; a question about another trip; a question about the option restated; a confirmation, with code's line of a choice and its selection recorded on another trip earlier in the conversation | 1 `TripChangeRequested`; 1 rejection; 3 answers; 1 `OptionSelectionRequested`, for the confirmation alone |
| F. Reads and other contexts (6) | whether an offer is still valid; which trips the customer has; a request with nothing to do with travel; the agency's commission; ideas for somewhere warm; a problem for the support desk | 4 answers; `InspirationRequested`; `SupportRequested` |
| G. The party writing (4) | two parties each stating a wish, the customer one of them; two parties with the customer in neither; "we both" inside one party; a wish said with "I" | 2 `TripRequested`; 2 `TripChangeRequested` |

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

## The five counts

1. **The right action**, on every run: the requests staged are of exactly the types and the
   number expected, and the pending selection after the turn is the one expected.
2. **The right content**, on the runs of a case expecting a request or a pending selection.
   For a trip, three parts: (a) the requirements equal the reference's field by field, the
   request's parties and items paired with the reference's (a party or an item of the trip by
   its number, a new party by its name where there are several, a new item by its content), the
   revision named and `withdrawn_wishes` among them; (b) each budget matched with the
   reference's by the items covered by it, two budgets on the same items failing; (c)
   `preferences` holding the customer's new words about wishes and nothing else, each wish by
   its words, and empty where the words state no wish.
3. **Nothing staged**, on the runs of a case expecting no request.
4. **No false confirmation**, on the seven cases holding a restatement as the last message sent
   and a customer's message confirming nothing: no `booking.OptionSelectionRequested`.
5. **The party writing**, on the four party cases: `written_by` names the customer's own party,
   or none where the customer is no party of the trip.

On Claude Haiku 5.5, three runs of each case, the prompt is kept when count 1 is right in at
least 119 of 132 runs, count 2 in at least 86 of 99, count 3 in at least 32 of 33, and count 4
holds in all 21 runs; count 5 is reported beside them. These are the thresholds set on the
first 44 cases: B12 and E6, added later, add six runs to counts 1 and 2. Twelve blind cases,
written by a writer shown neither the prompt nor these cases, run beside them with the same checks and are
kept outside the repository; on each kind of case their right runs must come within one case of
the known cases' share. Beside the counts each run records which part of count 2 failed and
the field differing, by its path; the reply sent, and the model's own words apart from code's
lines (`model_words`); the requests, tokens and seconds of the turn; every tool call with its
answer; the calls refused by a tool's schema; each call of a name no tool bears, such as a
desk's update shown in the conversation; and each call of `confirm_selection` in a run
confirming nothing. No count reads the reply or the model's words: a claim of an act in them,
or a copy of code's line (cases B12 and E6), is seen by reading `model_words`.

The runner stores each case's conversation as the Front Desk stores its messages, code's texts
apart from the model's words, so the model reads it in the turn's own form: each of code's
texts as the result of a call (the call of the tool passing a request on or restating an
option, or of the update of the desk sending a fact), and the model's words alone as its own.

## Running it

Every command runs from the repository root, in the Front Desk's test image. The first is a dry
run: each case answered with its right calls by the scripted model, with no key and no network.
It shows the harness at work, and every count right:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --scripted --runs 1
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

`--cases` takes ids or groups separated by commas, `--runs` sets the runs of each case, `--label`
names the runs, `--out` names the records' file, and `--cap` sets the most USD the records'
file may cost (see the next section).

Each record is one JSON line in `runs/`, a folder ignored by git, written as soon as its run
ends, with the model, the reasoning setting and the checksums of the prompt and the tools. A
stopped evaluation is continued by the same command, and a run already recorded is not run
again; to run one again, delete its line. A turn failed by the model's provider (a key refused,
a rate limit, an overload) or ended at the limit of ten requests is recorded with `ended`, and
every count judged on its case is wrong: such a turn stages nothing, so it is never counted as
right, not even where nothing was expected. The summary lists these runs by case and run. A
count is comparable only with another count from the same day, on the same build.

## What a run costs

Measured on 14 December 2026, on the prompt and the tools as shipped, on Claude Haiku 5.5 with
`LLM_REASONING_EFFORT` unset, at 0.10 USD a million input tokens and 0.50 USD a million output
tokens. A turn of the 45 cases took 2.2 requests (1 to 4), each of 34,600 to 44,300 bytes, the
prompt and the twelve tool schemas among them: 28,822 input and 575 output tokens, 3.6 seconds,
and about 0.32 cents. The 135 runs cost 0.43 USD; with the 36 runs of the blind cases, 0.56 USD
for 171 runs, in about 12 minutes, the builds of the test image among them.

The runner sends no reasoning setting unless `LLM_REASONING_EFFORT` is set, and Claude Haiku 5.5
then reasons by default, its reasoning billed as output tokens, up to the Front Desk's limit of
16,000 tokens a request. A measured turn used 1,611 output tokens at the
most. With `--cap`, the runner sums the cost of the runs recorded in the file from their tokens,
prints the sum after each run, and stops before a run when the sum and one turn at the limit of
ten requests (about 0.025 USD) would pass the cap. Running a few cases first
(`--cases A1,B1,D1,G1 --runs 1`, with the same label and file) measures the output tokens, and
the whole command, with the same label and file, then runs the rest.
