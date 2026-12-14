# Booking's evaluation

How well the Booking agent reads the parties' wishes, keeps them up to date when the parties
change their minds, and proposes the right trip first, on plans made by the real Planner and a
real model. The evaluation measures the shipped prompts (`booking_agent/prompts/`) and the code
between them: a new prompt version, a new model, or a new value of `BOOKING_PROPOSING_CAP` is
judged by it, on the same day as its baseline.

- [coordinator_cases.py](coordinator_cases.py): 49 cases, most of them a trip of Anna and David
  (New York and London to Madrid, on to Lisbon) with the parties' words, a careful reader's
  reading of them (each wish with the parties asking it, where it applies, and the strengths
  accepted), and the wishes written as checks by code. The unit of a check is a party's
  wish: a wish stated for both parties is a check of each party on its own items, and one
  check where both parties are on the same items tested, such as a hotel. A clause about one
  kind of item (the flights, or the hotels) is a wish of its own, even where one sentence joins
  it to another. Twelve base cases and four hard ones (many wishes, some in conflict, some in a
  stated order); a trip with a window of days on one flight; six trips approved and then
  changed, and four changed after the offers approved lapsed, with some of the picks gone from
  the new plans; three trips with no trip meeting every wish, built for the choice of the wish
  to give up; and two budgets kept by no trip, one soft and one firm. Then three groups on the
  wishes as a list: six first readings on who asks a wish (`owners`), nine changes of the wishes
  in force (`merge`), and two trips proposed, changed with no new words, and proposed again
  (`after`).
- [judge.py](judge.py): finds every set of a case's checks met by some valid trip, exactly,
  with the build of the agent's own `combinations.py`. A check is a test of one item's fare,
  a wish over several items, or a soft limit; a firm limit decides whether a trip is valid.
- [coordinator_eval.py](coordinator_eval.py): writes the plan requests of the cases, runs
  each case through the agent as `app.py` attaches it, on the in-memory broker and stores,
  and records each run.

## What a run records

For a first reading, three verdicts on the wishes written by the model: where each applies, by
a strict judge for the base cases and the `owners` cases; who asks it; and how strong it is.
Who asks and how strong are judged only on a run passing the strict judge, so an error of where
a wish applies counts once. A wish may be split by party or by item, never widened, and every
wish of the reference reading must be covered. Where two wishes of the reference reading share
an item, each names its deciding words, and a wish written is paired with it only when its
words hold them. Every wish paired with a reference wish needs a strength accepted by it, so a
wish written twice passes only when both copies are of such a strength. For a change with new
words, the whole list after the merge is compared with the reference list: a wish said again in
other words is no change, so its words must stand. A wish asking something new may be changed
under its id, its words holding the new ask, or withdrawn with one wish added in its place. A
run of the groups `owners` and `merge` stops when the plan requests are sent. For the proposal,
seven counts, all by code: whether a valid trip exists (with the count of the turn's calls
refused by the Trip's checks, and whether the turn ended by the model's call or by code's
rule); whether the first option meets as many checks as any valid trip; how many other options
miss at most one check more; in how many ways the options differ, and how many are near copies;
how many options give up a check for a clear gain (5 percent off the total, or a check met by
the option and missed by the first); whether each option's `gives_up` names every wish missed
by the option and no wish met, by each wish's own words and the party's name or no name; and,
where no trip meets every check, how many of the smallest sets of checks given up by a valid
trip the proposal offers. In the group `after`, each option is also checked for a `gives_up`
entry naming a wish no longer in force. Beside them, the result of code's rule with no model,
the amount by which the first option passes each soft limit, the requests, tokens and seconds
of each turn, and each option's fares by code, so that a later change of the counts can be
applied to old records with no new run.

A reopened trip is approved and changed first by the agent on the scripted model
(`scripted_llm_sim`), with its earlier choice found in the plans by facts; then the model
evaluated takes the change. Every record is one JSON line in `runs/`, written as soon as the
run ends: a stopped evaluation is continued by the same command.

## The plans, made once

The plans are made from the plan requests written by the evaluation's first step, with no
model: each case's trip opened and read by its reference reading, and for a change judged, the
change made on the Trip with the reference list merged. They are made once, by the Planner on
the simulators and a model, and kept with the model's recorded answers in `runs/`, which git
ignores. A run reads them from there, so every run of a case is judged on the same plans, and a
run whose model reads the words otherwise is still given them (and counted). The offers of a
plan are valid for 30 minutes, so a run sets the Trip's clock to the plans' own time.

## The three steps

From the repository root, the first step writes the plan requests of every case into
`components/booking_agent/evals/runs/`, with no model:

```sh
docker compose -f chapters/ch03/compose.tests.yaml run --build --rm -v "$PWD/components/booking_agent/evals/runs:/app/component/evals/runs" tests-booking-agent python evals/coordinator_eval.py --write-requests
```

The second plans them once with the Planner's `evals/plan_requests.py`, here on a provider's
model with its key exported in the shell, and then stops the simulators:

```sh
docker compose -f chapters/ch02/compose.tests.yaml run --build --rm -e PLANNER_MODEL=anthropic/claude-haiku-5-5 -e ANTHROPIC_API_KEY -v "$PWD/components/booking_agent/evals/runs:/booking" tests-planner-with-suppliers python evals/plan_requests.py --requests /booking/plan_requests.jsonl --out /booking/plans.jsonl
docker compose -f chapters/ch02/compose.tests.yaml down
```

The third runs every case on the Booking agent's model, two runs of a base case and three of
any other, with code's rule once a case:

```sh
docker compose -f chapters/ch03/compose.tests.yaml run --build --rm -e BOOKING_MODEL=anthropic/claude-haiku-5-5 -e ANTHROPIC_API_KEY -v "$PWD/components/booking_agent/evals/runs:/app/component/evals/runs" tests-booking-agent python evals/coordinator_eval.py
```

`--cases` takes ids or the names of groups (such as `merge`) separated by commas, `--runs` sets
the runs of every case, and `--no-model` runs code's rule alone. A count is comparable only with another count from the
same day, on the same build.
