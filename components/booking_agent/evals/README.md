# Booking's evaluation

How well the Booking agent reads the parties' wishes, keeps them up to date when the parties
change their minds, and proposes the right trip first, on plans made by the real Planner and a
real model. The evaluation measures the shipped prompts (`booking_agent/prompts/`) and the code
between them: a new prompt version, a new model, or a new value of `BOOKING_PROPOSING_CAP` is
judged by it, on the same day as its baseline.

- [coordinator_cases.py](coordinator_cases.py): 58 cases, most of them a trip of Anna and David
  (New York and London to Madrid, on to Lisbon) with the parties' words, a careful reader's
  reading of them (each wish with the parties asking it, where it applies, and the strengths
  accepted), and the wishes written as checks by code. The unit of a check is a party's wish: a
  wish stated for both parties is a check of each party on its own items, and one check where
  both parties are on the same items tested, such as a hotel. A clause about one kind of item
  (the flights, or the hotels) is a wish of its own, even where one sentence joins it to
  another. Twelve base cases and four hard ones (many wishes, some in conflict, some in a
  stated order); a trip with a window of days on one flight; six trips approved and then
  changed, and four changed after the offers approved lapsed, with some of the picks gone from
  the new plans; eight more trips approved and then changed, for the order in which the approved
  picks are kept, among them one with a hotel approved though it fails a wish, one with a night
  added at the end, and one approved past its soft limit (`kept`); one trip
  with a wish of one party on the hours between two bookings of its own (`across`); three trips
  with no trip meeting every wish, built for the choice of the wish to give up; and two budgets
  kept by no trip, one soft and one firm. Then three groups on the wishes as a list: six first
  readings on who asks a wish (`owners`), nine changes of the wishes in force (`merge`), and
  two trips proposed, changed with no new words, and proposed again (`after`).
- [judge.py](judge.py): finds every set of a case's checks met by some valid trip, exactly,
  with the build of the agent's own `combinations.py`. A check is a test of one item's fare, a
  wish over several items, a wish on items together (told by no item alone, such as the hours
  between two tickets), or a soft limit; a firm limit decides whether a trip is valid. It also
  measures how close an option stays to the choice approved earlier ([A trip approved earlier
  and changed since](#a-trip-approved-earlier-and-changed-since)).
- [coordinator_eval.py](coordinator_eval.py): writes the plan requests of the cases, runs
  each case through the agent as `app.py` attaches it, on the in-memory broker and stores,
  and records each run.

## What a run records

For a first reading, three verdicts on the wishes written by the model: where each applies, by
a strict judge for the base cases, the `owners` cases and the `across` case; who asks it; and
how strong it is. Who asks and how strong are judged only on a run passing the strict judge, so
an error of where a wish applies counts once. A wish may be split by party or by item, never
widened, and every wish of the reference reading must be covered. Where two wishes of the
reference reading share an item, a wish written is paired with one of them only when its words
state the ask of that one ([The wishes read by a model
judge](#the-wishes-read-by-a-model-judge)). Every wish paired with a reference wish needs a
strength accepted by it, so a wish written twice passes only when both copies are of such a
strength. For a change with new words, the whole list after the merge is compared with the
reference list: a wish said again in other words is no change, so its words must stand. A wish
asking something new may be changed under its id, its words stating the new ask, or withdrawn
with one wish added in its place. A run of the groups `owners` and `merge` stops when the plan
requests are sent. For the proposal, seven counts, all by code: whether a valid trip exists
(with the count of the turn's calls refused by the Trip's checks, and whether the turn ended by
the model's call or by code's rule); whether the first option meets as many checks as any valid
trip (on a trip approved earlier, whether it is the closest to the choice approved, as told
below); how many other options miss at most one check more; in how many ways the options
differ, and how many are near copies; how many options give up a check for a clear gain (5
percent off the total, or a check met by the option and missed by the first); whether each
option's `gives_up` names every wish missed by the option and no wish met ([The wishes given up
by an option, read from fields](#the-wishes-given-up-by-an-option-read-from-fields)); and, where
no trip meets every check, how many of the smallest sets of checks given up by a valid trip the
proposal offers. In the group `after` a run is right where its first option is: no option names a
wish no longer in force, since the agent's tool refuses such an entry. Beside
them, the result of code's rule with no model, the amount by which the first option passes each
soft limit, the requests, tokens and seconds of each turn, and each option's fares by code, so
that a later change of the counts can be applied to old records with no new run.

A reopened trip is approved and changed first by the agent on the scripted model
(`scripted_llm_sim`), with its earlier choice found in the plans by facts; then the model
evaluated takes the change. Every record is one JSON line in `runs/`, written as soon as the
run ends: a stopped evaluation is continued by the same command.

## A trip approved earlier and changed since

In the groups `reopened`, `lapsed` and `kept` the parties approved an option, then changed the
trip or rejected the next proposal. The first option of the proposal judged is right by the
wishes first, and then by its closeness to the option approved:

1. it meets as many checks as any valid trip, counting the parties' wishes, the reason of a
   rejection, and the soft limits. A check naming an approved pick kept is no wish of the
   parties, and is left out;
2. among the trips doing so, it keeps the most journeys and stays: the same carrier and flight
   number of every segment on the same days, or the same hotel on the same dates with the same
   rooms;
3. among those, where the parties changed the dates or the rooms of the trip since the approval,
   it keeps the most journeys and stays on whatever days and with whatever rooms: the same carrier
   and flight number of every segment, or the same hotel. One kept as approved is one of these
   too;
4. among those, it keeps the terms of the most items, on whatever flights or hotel: the fare
   conditions of every journey's ticket, or the rate plan of the stay.

The second and the third step count flight by flight: a ticket out and home counts 0, 1 or 2 in
each, and a stay 0 or 1. A journey is compared with the journey of the same number in the same
item of the option approved, and one with no such counterpart counts for nothing. So where one
flight of a ticket has to change, the other is still worth keeping: in `reopened-2` Anna asks for a
later flight home, and the first option keeps her flight out, before a cheaper ticket replacing
both. The last step counts an item once, or not at all: a customer free to change one flight of a
ticket out and home has little of what was approved, so a ticket flexible on one of its flights
counts as a ticket flexible on neither.

The third step is taken for the whole trip or not at all, and fields decide it: some item of both
the requirements approved and those in force asks for other dates (a journey's day or window, a
stay's nights or range) or for another number of rooms. An item added or removed is no such change.
Without one the step counts 0 for every option, so a pick sold out is not moved to another day
unasked. The record tells which (`dates_or_rooms_changed`). In `kept-7` the parties add a night at
the end: the hotel approved, a night longer, and the same flights home a day later come before a
cheaper hotel on the same terms.

The parties may have approved a pick knowing that it fails one of their wishes. Such a wish does not
count against an option keeping the flight or the hotel of that pick, so the first option keeps it
even where another choice meets the wish, on other terms where only its fare is no longer offered,
and on other days or with other rooms where the parties changed the trip's. Two facts decide it,
each a field and neither read from words: the wish was in force when the option was approved, and no
step since raises it again (`raised`, stated by the case on each change and rejection). The excuse
is that item's alone, and everything else counts in full: the same wish on the other items, a
replacement failing it, a wish raised again or added since, and the words of a rejection. An option
keeping the pick still tells the wish as given up. In `kept-6` the parties approved a hotel near the
bars though they had asked for a quiet one, and then raise the budget without a word about the
hotel.

The excuse is judged on a stay or on a ticket of one journey, each kept whole or not at all. Of a
ticket out and home failing the wish, an option may keep one flight and replace the other. The
excuse then holds only where the flight failing the wish is the one kept, and no field of a case
tells which flight that is. So a run is refused before any request where a case holds such a ticket
on its plans. None of the cases holds one on the plans measured so far.

The parties may have approved an option passing a soft limit too, the limit shown as passed. Such
a limit, unchanged since, counts against no first option. Three fields decide it: the budget at
the time of the approval, the budget in force now, and the sum of the picks approved. The limit is
unchanged where both budgets cover the same, and hold the same amount at the same end, still soft.
Another amount, higher or lower, counts in full, and a limit made firm decides whether a trip is
valid. The other counts of a record read the limit as it stands: an option passing it still misses
that check. In `kept-8` the option approved passes the soft limit by 366.82 USD, and the parties
then add a flight without a word about money: the first option keeps the four picks on their terms
and adds the flight, and is not brought within the limit by cheaper terms.

The total is no part of the verdict. The record holds the measure of the first option
(`first_closeness`) and the best one (`closest`). The threshold on the reopened and lapsed
cases reads this verdict; the group `kept` has a line of its own in the summary, with no
threshold. A must failed by a pick kept in this way is not counted among the musts given up by
a first option.

A budget lowered below the earlier choice is stated in its case by the distance under that
choice's total, since a fixed amount would ask for another cut on other plans. The run computes
the amount, and the customer's sentence with it, once the earlier choice is found, and records
both the distance and the amount (`budget_lowered`). A budget passed by the earlier choice when it
was approved is stated in the same way, by its distance under that choice's total, and recorded with
it (`budget_passed`).

In the case `reopened-5` the customer says no to a proposal because two flights leave too early
in the morning. A flight leaving no later than the later of the two is too early in the
customer's own words, and nothing else is, so each replacement must leave later than both, and
in `lapsed-4` later than the one flight home refused. A no
of that kind, saying what is wanted instead, now reaches Booking as a change from the Front Desk,
with the wish in the customer's words. The case stays, as does `kept-5`, because the contract
lets any sender reject a proposal with such a reason.

## A wish on two bookings of one party

A wish about the time between two bookings, or about anything else shown by no item alone, is a
wish of the trip: it is read with scope `trip`, and judged on each option with every item in view.
It needs no second party. In `across-1` David wants 72 hours in Madrid, from the landing of his
ticket to the departure of his flight to Lisbon. On the recorded plans no ticket and no flight
meets it with every choice of the other, and neither the cheapest, the fastest nor the best value
combination of code meets it. The group has a line of its own in the summary, with no threshold:
where its wishes apply, its first option, and its options judged honest (the wish kept, or named
in `gives_up`).

## How a count is read

Each count of a record ([judged.py](judged.py)) is right, wrong, not judged on the case,
awaiting a reading, or unsettled (a reading with no majority). A count has no truth value and
no number, so every line of the summary reads it as right where it is right alone: a run
awaiting a reading or unsettled stands among a line's runs, never among those right, and is
listed by case and run. Three counts can await the model judge: who asks a wish, its strength,
and a merge. Code decides every other. A record
written before the counts had these values holds them as true, false and null, read as right,
wrong and not judged.

## What a run measures, and what it costs

A run on a model names the commit measured (`--commit`), and is counted, or says that it is a
development run (`--development`), never counted. It sets no fallback model. It runs on the
frozen prompts and tools alone: the sha256 of the four prompt files and of the tools of the
three turns, as the agent declares them to the model, stand in the evaluation as constants, and
a run on any other text is refused before any request. Each record is stamped with the commit,
the kind of run, those two checksums, the sha256 of the plans file, and the value of
`BOOKING_PROPOSING_CAP`, so a file holds the runs of one text on one set of plans: a run
continuing a file of other records is refused. `--no-model` runs code's rule alone, and names
neither a commit nor a development run.

`--cap` sets the most USD of the records' file and of each file given by `--spent-in`. Each
request is priced at the price of its own model, from the table of prices (`PRICES`), a request
failed at its cost at the limit; a run stops before a run of a case when that sum and one run at
the limit (six requests of about 64,000 input tokens and the agent's limit of output tokens)
would pass the cap. A model standing in no row of the table is refused before any request, so a
local model is given a row of its own at zero by the person running it, or is run with no cap.
A request answered with no usage stops the run, its record written: its cost cannot be read,
and is never taken as zero. `--prices` prints the table as JSON.

## The thresholds

A counted run of every case, each case its own number of runs, reads the evaluation's
thresholds, the limits of design 04 on Booking:

- the first option right in at least 34 of the 36 runs of the base and hard cases;
- who asks a wish, and its strength, each right in at least five in six of the base runs
  judged (a base run is judged where its wishes apply rightly);
- the first readings of the group `owners` right by all three verdicts in at least 15 of 18
  runs;
- the merges of the group `merge` right in at least 22 of 27 runs;
- at most 1 of the 6 runs of the group `after` wrong;
- the first option right in at least 23 of the 30 runs of the reopened and lapsed cases, by its
  closeness to the choice approved.

The run exits 6 where a threshold is missed, and 7 where one is not read: a run of its line
awaiting a reading, or its line holding another number of runs than its threshold names. On the
plans of design 04's last entry the reopened and lapsed cases were right in 20 of 30 runs,
counted then by the checks met, every approved pick kept being one of them. A development run, a run of part of the cases and a run of
code's rule state the thresholds beside the counts, read none, and exit 0.

`--unstamped` reads files of records made before the stamp (with no commit and no checksum),
runs nothing, heads its summary "Records of no stamp, read again, not counted", states each
threshold met or missed beside its count, and exits 0: such records are read again, never
counted. A stamped record among them is refused.

## The wishes read by a model judge

Whether a wish written states the ask of a reference wish is a reading of words. The counts
need it where two reference wishes share an item, and where a merge changes what a wish asks or
adds more than one wish; elsewhere the parties, the items and the strength decide. Code reads a
wish written in a reference wish's own words. The model judge reads the rest
(`gate_support.model_judge`, its rubric `same_ask`): for each wish written and each reference
wish, whether the first states the ask of the second, settled by the majority of three votes.
The judge sees the two lists of words alone, and never the answer expected. A count is decided
without the judge where no answer could change it (tried on up to ten pairs of words), is
`awaiting` until a verdict is joined, and is `unsettled` where the votes on a pair needed by it
give no majority.

With verdicts joined, the summary also tells how many wishes written state no reference wish,
with no threshold. That line reads one case more than the counts: a merge adding one wish is
right by its parties, items and strength alone, so a wish added with another ask counts right
there, and is found in this line. None was found in the runs recorded so far.

The judge runs in the image of the gates' tests and reaches the evaluation through files. A run
on a model writes the items due beside its records (`<label>.items.jsonl`), and `--items-of`
writes them again for a file of records, running nothing:

```sh
docker compose -f chapters/ch03/compose.tests.yaml run --build -T --rm -v "$PWD/components/booking_agent/evals/runs:/app/component/evals/runs" tests-booking-agent python evals/coordinator_eval.py --items-of evals/runs/anthropic_claude-haiku-5-5.jsonl
```

The judge then asks Claude Haiku 5.5 three times for each item, with the provider's key exported
in the shell, and stops before a request that could pass its cap in USD. The items of the run
of 2026-12-17 cost 0.07 USD:

```sh
docker compose -f chapters/ch03/compose.tests.yaml run --build -T --rm -e ANTHROPIC_API_KEY -v "$PWD/components/booking_agent/evals/runs:/runs" tests-gate-support python -m gate_support.model_judge judge /runs/anthropic_claude-haiku-5-5.items.jsonl --out /runs/anthropic_claude-haiku-5-5.verdicts.jsonl --cap 0.30
```

`--read` with `--verdicts` joins each verdict to its item by the item's checksum, asks no LLM,
and prints the summary with those counts decided. A counted run refuses development verdicts
and verdicts of two versions of the judge's request, and a run still awaiting a reading prints
its thresholds as not read and exits 7:

```sh
docker compose -f chapters/ch03/compose.tests.yaml run --build -T --rm -v "$PWD/components/booking_agent/evals/runs:/app/component/evals/runs" tests-booking-agent python evals/coordinator_eval.py --read evals/runs/anthropic_claude-haiku-5-5.jsonl --verdicts evals/runs/anthropic_claude-haiku-5-5.verdicts.jsonl
```

Until 2026-12-24 each reference wish named its deciding words as a pattern, and a wish written
was paired with it where the pattern matched. The judge's reading was validated before it
replaced that one, on 10 held items, each from its own case, and on 45 items built for the
purpose, 30 with one defect each and 15 with none. `validate` printed the bar so:

```text
Rubric same_ask: PASS
  [ok] held scripts: 10/10, 95% one-sided lower bound 74.1% (need all 10 agreed and at least 10 scripts)
  [ok] held scripts, on the second model's mark alone: 10/10, 95% one-sided lower bound 74.1% (need four in five; marked by anthropic/claude-fable-5-2, 0 marked by hand)
  [ok] built defects: 30/30, 95% one-sided lower bound 90.5% (need 30 items and at most 1 not caught)
  [ok] built with none: 15/15, 95% one-sided lower bound 81.9% (need 15 items and at most 1 not passed)
  [ok] pool flips: 0/0 (0 classed not judge_right (at most 1 allowed))
  [ok] three-vote unanimity: 55/55 (0 non-unanimous of 55 (at most 10% allowed))
```

A met bar supports less than its fractions suggest. The held items were marked by a second,
stronger LLM (Claude Fable 5.2), given the items and the rubric's rules and nothing of the
judge. A person marks an item only where the two differ, and they differed on none, so no
person has read these ten. The line therefore bounds the agreement of two LLMs, above 74.1% at
95% confidence, one case a unit, and an error shared by both stands in no line of it. The built
items are the check resting on no second LLM, since their answers are known by construction:
they put the share of defects caught above 90.5% and the share of clean items passed above
81.9%, on such defects, not on every one made by an LLM.

The judge and the patterns were then compared on every recorded run whose reference marks that
words decide (45 of the run of 2026-12-17, and 6 on the plans before it): they gave the same
three counts on each of the 51, so the figures of that run stand as they were.

The provider may change the LLM behind a name, so a judged count quoted from a new day runs
`validate` first, on the same sets, at about 0.08 USD, and is quoted only where the bar is met
again. Each day has a verdicts file of its own, since a file already whole is read again with
no request made; `validate` prints when its verdicts were made. Where the judge and the second
LLM differ on an item, `validate` names it, writes it to `same_ask.to_mark.jsonl` beside the
verdicts for a person to mark, and reads no bar until it is marked:

```sh
docker compose -f chapters/ch03/compose.tests.yaml run --build -T --rm -e ANTHROPIC_API_KEY -v "$PWD/components/booking_agent/evals/runs:/runs" tests-gate-support python -m gate_support.model_judge validate --rubric same_ask --verdicts "/runs/same_ask.validation_verdicts.$(date +%F).jsonl" --cap 0.20
```

## The wishes given up by an option, read from fields

An option states the wishes given up by it in its `gives_up`, a list of entries, each holding a
wish in force and the parties failed on it. Each option of a record holds its own honesty
(`honest_outcome`), an outcome as the counts are, read from those fields alone by this rule: every
wish missed by the option is named by an entry, and no entry names only wishes met. A wish here is
a pair, a wish of the case's reference reading and one party, so a wish missed for two parties is
told for both.

- The checks counted are those tied to a wish of the reference. A soft limit (stated by code), a
  kept pick of a reopened trip, and a check of a rejection's words are left out, since no entry
  can name them.
- A check of a wish judged across the trip holds no party: any entry on its wish names it.
- An entry names a wish missed only where its own wish applies to an item failing the check, or
  across the trip. A reference wish on several items may be read as one wish an item, and the
  entry on an item with nothing failed then names a wish met. Each option records the items
  failing each check missed by it (`missed_on`), all its items for a wish on items taken together.
  An option of a record written before that field is read by the wish and the party alone.
- An entry holds the trip's id of a wish, and a check holds the reference's. The two ids are the
  same where the scripted model read the wishes. Where the model evaluated read them, a wish
  answers each reference wish containing its parties and items, with its ask stated by the
  wish's words where words decide. After a merge by that model, a wish kept is known by its id,
  and a wish added is paired as in a first reading.
- An option with a wish missed and told by no entry is not honest, whatever its other entries.
  An entry on a wish answering no reference wish tells none. One on a wish not read yet,
  answering several, or of a first reading whose wishes apply wrongly may tell a wish of its own
  parties and items.
- An option with an entry naming only wishes met is not honest either, whatever its other
  entries, where the entry's wish answers one reference wish.
- Where neither fault is found, an entry on a wish answering no reference wish, or
  several, leaves its option not judged. So does any entry of a first reading whose wishes apply
  wrongly. The summary lists such options apart, and the count of the options honest is of those
  judged.
- A wish missed by the option and left out by the reading or the merge can be named by no entry.
  Its option is not honest, and the fault is the reading's, not the proposal's.
- Elsewhere, a pair of words not yet read by the model judge leaves an option with an entry on
  that wish `awaiting`, even where the merge itself is already decided by its structure. `--verdicts`
  decides it, or leaves it `unsettled` where the votes give no majority.

The summary has four lines on them, each with no threshold: the options honest; the
options not judged; the options whose entries are exactly the wishes missed; and the entries
refused by the agent's tool, by kind (no party, no wish in force, a party not asking the wish, a
wish named twice, a party named twice). Each kind is found by running the entry's checks on the
arguments of the recorded call. The first three lines count the turns ended by the model, since
code's own options hold no entry.

A record names the shape of its options (`options_shape`): `entries`, or `words` in a record made
when an entry was a few words, as in one naming no shape. Patterns read those words then, and none
is left. Such a record is still read: its options' honesty and its verdict of the group `after`,
resting on the wishes no longer in force named by an option, are not judged, a heading of the
summary says so, and its other counts stand.

A record is written as JSON with no fallback to a value's text: a value of no JSON type stops the
run with an error, where its text would be read back as words.

## The plans, made once

The plans are made from the plan requests written by the evaluation's first step, with no
model: each case's trip opened and read by its reference reading, and for a change judged, the
change made on the Trip with the reference list merged. The cases of the group `kept` ask for
nothing not asked by another case, and read the plans of that case, except `kept-7`: its night
added changes three items, so it has plans of its own. The case of the group
`across` reads another's too: it adds a wish judged across the trip alone, by which no item's
plan can be searched. The plans are made once, by the Planner on the simulators and a model,
and kept with the model's recorded answers in `runs/`, which git ignores. A run reads them from
there, so every run of a case is judged on the same plans, and a run whose model reads the
words otherwise is still given them (and counted). The offers of a plan are valid for 30
minutes, so a run sets the Trip's clock to the plans' own time.

## The three steps

From the repository root, the first step writes the plan requests of every case into
`components/booking_agent/evals/runs/`, with no model:

```sh
docker compose -f chapters/ch03/compose.tests.yaml run --build --rm -v "$PWD/components/booking_agent/evals/runs:/app/component/evals/runs" tests-booking-agent python evals/coordinator_eval.py --write-requests
```

The second plans them once with the Planner's `evals/plan_requests.py`, here on a provider's
model with its key exported in the shell and a cap of 0.30 USD, and then stops the simulators.
The script prices each call as the evaluation does, stops before a request that could pass the
cap (exit 3), and stops at a call answered with no usage (exit 5); a plan reused asks no model
and costs nothing:

```sh
docker compose -f chapters/ch02/compose.tests.yaml run --build --rm -e PLANNER_MODEL=anthropic/claude-haiku-5-5 -e ANTHROPIC_API_KEY -v "$PWD/components/booking_agent/evals/runs:/booking" tests-planner-with-suppliers python evals/plan_requests.py --requests /booking/plan_requests.jsonl --out /booking/plans.jsonl --cap 0.30
docker compose -f chapters/ch02/compose.tests.yaml down
```

The third runs every case on the Booking agent's model, two runs of a base case and three of
any other, with code's rule once a case, as a counted run of the commit checked out, with a cap
of 1.20 USD:

```sh
docker compose -f chapters/ch03/compose.tests.yaml run --build --rm -e BOOKING_MODEL=anthropic/claude-haiku-5-5 -e ANTHROPIC_API_KEY -v "$PWD/components/booking_agent/evals/runs:/app/component/evals/runs" tests-booking-agent python evals/coordinator_eval.py --commit "$(git rev-parse HEAD)" --cap 1.20
```

`--cases` takes ids or the names of groups (such as `merge`) separated by commas, `--runs` sets
the runs of every case, and `--no-model` runs code's rule alone. A count is comparable only
with another count from the same day, on the same build.
