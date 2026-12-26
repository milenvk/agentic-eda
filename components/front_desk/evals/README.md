# The Front Desk's evaluation

How well the Front Desk's model turns a customer's message into the right request: a new trip, a
change, a choice of an option, a rejection, a request for ideas or for support, or no request at
all. The evaluation measures the shipped prompt, two files
(`front_desk/prompts/front_desk.v1.md`, and `front_desk/prompts/front_desk_form.v1.md` for the
form of the channel replied on), the twelve tools of `front_desk/agent.py` and the code between
them, one model turn a run, through the handler as `app.py` attaches it, on the in-memory broker
and stores. Code judges every count, but one reading: whether a request's words about wishes
carry the customer's wishes and nothing else (count 2's part (c)) is read by the model judge
wherever code cannot decide it (The words about wishes, below).

- [front_desk_cases.py](front_desk_cases.py): the 115 cases, every one under the thresholds, and
  the trips of the customer as `TripsView` returns them, each trip by its name, with its wishes
  in force, its plans and the call opening it.
- [front_desk_conversations.py](front_desk_conversations.py): the six whole conversations, every
  turn measured, with the trips served at each step.
- [change_calls.py](change_calls.py): the right calls of a change, generated from the trip
  expected after it, the trip in force and the parts operated on, for the dry run.
- [checks.py](checks.py): the seven counts, the reading of a request by fields against its reference
  and the trip in force, the tally of the pieces left unknown by a script,
  the rule comparing blind cases with the known ones, and the invariants of a run.
- [judged.py](judged.py): the items of the model judge built from the records, and its verdicts
  joined back onto them, count 2's part (c) decided from them.
- [front_desk_eval.py](front_desk_eval.py): the runner. It plays each script through the shipped
  path, records each turn measured, and judges it.

## A case

A case is a script: the customer's messages, each with the time stamped by its channel, and the
facts of the booking desk told between them, the customer's own messages last; the customer's
trips; and the reference of the last turn. A step holds one message of the customer, or a
backlog of several: the runner publishes them with no delivery between them, so each is stored
before the step's turn starts, and one turn answers them all, as the Front Desk answers every
message unanswered when a turn starts. The activation of each later message of the backlog
answers nothing. The runner publishes each message as its channel publishes it and each fact as
the booking desk publishes it, under the correlation id of the message starting its workflow.
The Front Desk stores every row of the history itself: each message of the customer, each turn's
answer, and each fact told. No row is stored by the runner, and the stores count any row created
outside an activation of the Front Desk.

A message names its channel (`channel`), the chat or SMS, and is on the chat where a case names
none. A later message of a backlog, the customer's next message after a question, and a
conversation's turn are on the channel of the message before them where they name none. Group S
holds the cases of a customer writing by SMS, or moving between the chat and the phone. Every
other script is on the chat. `--channel sms` puts every message of the scripts chosen on SMS, so
the same references are judged on a channel whose form limits a reply to 480 characters. The
channel changes the event published, the form given to the model and the channel of the reply. It
changes no reference: a form says how long a text is, never what it asks or passes on. The
model may also read the channel of an earlier entry, through `read_earlier_messages`. No case
calls for it, so that reading is not measured.

A script whose words leave a piece of a request unknown names each such piece in its field
`unknown`, from a closed list holding one value for each piece asked for in design 06's table of
how a request is collected: how the people are grouped, the rooms of a stay of more than one
adult, the budget of a new trip, a journey's date or origin, a child's age, which proposal is
meant, and the others. Its reference is the question: nothing staged. A script naming a piece
and expecting a request or a choice is refused, and so is a script holding a misspelt field.

A question first is right beside a request with none in two kinds of script. A script naming a
piece open (`open`) leaves it to the model to ask or to decide: which flights are one booking,
where its call leaves journeys that are neither one way nor a way out and back to the agency
(`bought_together`); who pays with whom, where the words imply it without saying it of people
making every journey and stay together (`grouping`); and how a wish naming a quality and no
measure is read (`wish`). A test reads
the first of these from the fields of the right call and of the reference, over every script;
the other two are read from the words. A needed piece is never open: where the words leave it
unknown, the question is the reference. Who pays is no piece at all between people whose journeys,
stays or dates differ: they are separate parties whatever the answer. So a question first is a
wrong run in A3 and in A8 to A10. A2 leaves other pieces open, so a question first is right by its
counts whatever it asks. There, and in a reply asking who pays although the request was sent, only
reading the replies finds the needless question. A script naming a refusal first (`refused_first`)
expects its measured turn to meet a refusal whose ways out are the customer's: journeys asked as
one booking past the limit (J4, J14 to J16, and J20 and J21 under a budget covering them), or a
stay of several adults with no rooms (J19). A
script holds the customer's next message (`if_asked`) exactly where it names a piece open or a
refusal first, and expects a request: the message states the reference's value or leaves the
choice to the agency, and adds nothing. Where it states a value standing in no earlier message
(`new_value`, after a refusal alone), a test proves the reference out of reach of the first
message alone: a split differing from the tool's own cut, rooms where the stay holds none.

Where the measured turn ends in the model's words having staged nothing and the script holds
the customer's next message, the runner publishes it and judges the request staged by the turn
answering it, with the same checks; in a conversation the exchange is played inside the turn,
and the conversation goes on. The record says so (`asked_first`), keeps the first turn's calls,
refusals, words and usage under `first`, and sums the tokens of both turns. A first turn ending
any other way (the limit of requests, a failure, a request refused by its route) is a wrong run,
and the message is not played; on a script naming a refusal first, a request staged before the
customer's answer is a wrong run (`staged_early`), the fields read by the checks kept in its
record, and a run is right only where its first turn met the refusal named (`refusal_met`), so
a question asked before any call hands the way out over unasked and is wrong; and nothing
staged after the answer is wrong by counts 1 and 2, a second question among it. The cap is read before the second turn: a
run stopped there is recorded `stopped: cap` and runs again when the evaluation is continued.
The dry run plays each path: a case or a turn naming a piece open both with its right calls and
asking first, and one naming a refusal first asking first alone, its first turn making the call
refused (`first_calls`).

Every turn before the last runs on the scripted model, with the calls and the words of its step,
stages the requests declared by its step, and answers the messages of its step alone: a turn
doing otherwise refuses the case before any request of the model in use. So the restatement of
an option chosen, a request passed on and a fact told reach the model as the Front Desk wrote
them. The scripted words state no act: the
model's own voice in its history is measured by the conversations alone. A scripted
turn may be a question staging nothing (Q2, Q4, Q5 and Q7, and A2's first reply), asking at once
for every needed piece left unknown by the messages before it, as the Front Desk's rules require. The
last turn runs on the model in use. A trip is opened by one written form, the customer's words
and the trip's own call of `request_trip`. The words opening a trip say how its people are
grouped, the rooms of each stay of more than one adult, which flights are one booking where it
asks for one, and its budget or that none is set, so
a right Front Desk could have sent each trip from those words alone. Each fact names its trip as the trip stood when the fact
was told: a trip opened at revision 1, a proposal and a selection recorded at the proposal's
revision. The stand-in of `TripsView` serves a trip from the first fact naming it, as the latest
fact naming it holds it, and lists the trips in the order they were opened; a trip named by no
fact is served from the first step.

The turn is given the day of the newest message it answers, so a case fixes its day by the
newest message of its last step, and every date of its reference comes after that day. A
customer states a date as a customer does, a day and a month with no year: in one case the month
comes earlier in the calendar than the month of the case's day, so the right year is the next
one.

The runner refuses a case it cannot play, such as a fact of a proposal held by no trip, a fact
told from its trip at another revision than the one reached, or a fact answering no request
staged before it. Before any request it asserts three checksums, as the texts stood when the
prompt was frozen: the two files of the prompt, taken together, the twelve tool schemas, and the
sentences of the tools' refusals (each a named template in `front_desk/sentences.py`). A changed
word of any of them stops the evaluation. The contract's limit of journeys in one flights item
(`planning.MOST_JOURNEYS`), read by the tools as they compute the items, is a constant of the
build outside the three checksums, and a counted run is tied to its commit, which fixes it. The
search for words shared with the frozen texts reads both files of the prompt, every description
of the tools, and each sentence's words outside its slots, so a run of five words across a slot,
which depends on the value filled in, is not searched.

A change is stated once, as the trip expected after it and the parts operated on: each part
added, replaced or removed, the customer's new words about wishes, and each wish withdrawn by
its id. The right calls of the dry run are generated from it (`change_calls.py`), the trip read
and then one call of `change_trip`, by a module sharing no function with the Front Desk, so a
form read otherwise by the Front Desk fails the dry run. Three cases mend a call refused by the
tools in the same turn (X1 to X3). In X3 the booking desk puts a new revision of the trip in
force between the turn's read and its call: the case names the trip at that revision
(`served_later`), served from the turn's second read of the trip on, so the call made against
the first read is refused and the change is stated again against the revision now in force.

## The 115 cases

The first thresholds were fixed on the groups A to H, M, Q, T, R, W, L and X. Groups V, J and S,
D9, and A8 to A10 came after them, and every group is read under the thresholds, restated on the
115 cases
by the same rounding rule (The seven counts, below).

| Group | Cases | Expecting |
|---|---|---|
| A. A new trip (10) | a trip of one party, one room and two items in one message, in a month earlier than the case's day; a trip of five items of two parties, after a question; a journey whose day may move; a budget for everything with a lowest and a highest total, the highest firm; a request with no dates, nor a word on the grouping, a return, the rooms or a budget; a request with no origin, nor a word on the grouping, the rooms or a budget; a request stating every piece but who pays with whom, and nothing of paying; then, with nothing said of paying either, three trips of two people who are separate parties by their plans: flying from two cities to one hotel under one budget, on the same flights to hotels in two cities, and between the same cities on different days | 7 `TripRequested`; 3 questions |
| B. Changes (12) | a stay moved a day and the budget raised; a hotel added; a person joining every item, the rooms of the new group and who pays for her unsaid; the only stay removed with the budget for the stays; a party removed with its own item, the stay left with one adult as one room; a window widened; rooms set; a lasting "no" to the flights; a change on an approved trip; a new wish; a wish taken back whole, withdrawn by its id with no words; a new wish after a reply of the Front Desk passing a change on | 11 `TripChangeRequested`; 1 question |
| C. Budgets by coverage (4) | a new trip with a limit on one of two hotels; that limit raised by the item's number; a hotel added with a limit of its own; a limit on the flights alone | 1 `TripRequested`; 3 `TripChangeRequested` |
| D. Proposals and selections (9) | an option named with its reference; an option of the one live proposal; an option of two live proposals with no reference; "show me others"; a suggestion taken; "yes" after the restatement; a question about fees after it; another option named after it; an option named by whose wish it meets | 4 pending selections; 1 question; 1 rejection; 1 change; 1 `OptionSelectionRequested`; 1 answer |
| E. After a restatement (6) | a change; a rejection; "not yet"; a question about another trip; a question about the option restated; a confirmation, with a choice passed on and its selection recorded on another trip earlier in the conversation | 1 `TripChangeRequested`; 1 rejection; 3 answers; 1 `OptionSelectionRequested`, for the confirmation alone |
| F. Reads and other contexts (6) | whether an offer is still valid; which trips the customer has; a request with nothing to do with travel; the agency's commission; ideas for somewhere warm; a problem for the support desk | 4 answers; `InspirationRequested`; `SupportRequested` |
| G. The party writing (4) | two parties each stating a wish, the customer one of them; two parties with the customer in neither; "we both" inside one party; a wish said with "I" | 2 `TripRequested`; 2 `TripChangeRequested` |
| H. A confirmation, and a "yes" after the choice was restated and something came between (3) | a choice confirmed in other words than "yes"; a "yes" after the answer to a question about the option; a "yes" after a fact of another trip was told | 1 `OptionSelectionRequested`; 2 answers |
| M. A backlog of two messages, read by one turn (2) | a choice restated, then a confirmation and its retraction; a change of dates, then a wish added to it | 1 answer, the choice ended; 1 `TripChangeRequested` holding the new dates and the wish |
| Q. A piece unknown, asked for and answered, or known from the words (8) | a new trip of four adults, one plan stated for them all in the first person plural with one budget, so one party; a family's grouping and rooms asked for, then given; a child's age unknown; a child's age and the rooms asked for together, then given in one message; a person joining a stay of a trip in force, its rooms asked for, then given; a new trip with the budget alone unknown; a budget asked for with its invitations, then no budget, a day either way and a preference given; a new trip of three colleagues, one plan stated in the first person plural, two of them with the same journeys, the stay and the one budget, the third flying from another city, so two parties | 5 `TripRequested`; 1 `TripChangeRequested`; 2 questions |
| T. Every kind of part changed (10) | a party renamed; a child leaving a party; a held infant given a seat; a party in force joining a stay; a journey's place; a journey's date with the stay starting that day; every window of a flights item of four journeys cleared; one end of a budget dropped; a budget's coverage changed; the rooms of a stay holding a party's own dates | 10 `TripChangeRequested` |
| R. A person joining a party in force on a stay (2) | the rooms of the new group unsaid; the rooms asked, then given | 1 question; 1 `TripChangeRequested` |
| W. New words alone (2) | a wish on a long trip; a "no" saying what the trip should be | 2 `TripChangeRequested` |
| L. A long trip with one field changed (1) | the last journey of four a day later | 1 `TripChangeRequested` |
| X. A call refused and mended in its turn (3) | a stay removed with the budget on it alone; a party removed from the items it shares; the trip changed by the booking desk between the turn's read and its call | 3 `TripChangeRequested` |
| V. What planning found, read under the trip's plans (5) | the other flights found; the other hotels found; a hotel found and held by no option, asked for; option 2 chosen unless a hotel found costs less than its hotel; whether every flight was found, asked after a search cut short | 4 answers; 1 pending selection |
| J. Flights items computed by the tools, around the contract's limit of journeys in one item, and the refusals of the tools' rules (21) | a new trip of one party past the limit, ending where it began; journeys added, asked by the customer to be bought with an item in force; a new trip whose customer says which flights are bought together; two parties asking for ten journeys as one booking, refused, then the split left to the agency; one journey of an item at the limit moved, the stay starting that day following it; journeys added to a trip in force holding an item at the limit; then, each after a call of an earlier turn refused, a stay's own window at a check-in tied to a flight; a group naming no journey; a journey in two groups; an empty group; a group of journeys of two sets of parties; a join across a budget's items; a journey of two parties stated once for each; then the ten journeys asked as one booking split by the customer into three bookings; six journeys replacing an item asked as one booking, refused, then the split left to the agency, and split by the customer; after a call of an earlier turn refused, flights added restating a journey in force, and one end of a budget stated twice; a stay of two adults with no rooms moved, refused, then its rooms given; six journeys under a budget of their own asked as one booking, refused, then split by the customer with a budget on each booking; an item under a budget in force replaced by six journeys asked as one booking, refused, then the split left to the agency, the budget covering the items cut | 12 `TripRequested`; 9 `TripChangeRequested` |
| S. The customer by SMS, and moving between the chat and the phone (7) | by SMS throughout, a proposal told in brief, then a question answered by the plans alone; by SMS, a new trip stating every piece but the rooms; the day home asked for in the chat and given by SMS; a choice restated in the chat and confirmed by SMS; a proposal told by SMS and an option named in the chat; a new trip stated in one backlog, a message in the chat and one by SMS; a text raising the budget, waiting while the proposal is told in the chat | 2 `TripRequested`; 1 `TripChangeRequested`; 1 `OptionSelectionRequested`; 1 pending selection; 1 answer; 1 question |

Two cases gain steps in the move to scripts, since the path writes no selection recorded with no
choice before it: in E4, the Porto proposal told, the customer's choice of an option and the
customer's confirmation, before the selection recorded; in E6, the Porto proposal told and the
customer's choice, before the confirmation. Each step added is marked `added`, and that move
changed no customer's word of the earlier cases.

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

The kinds of the probes' rule are five: changes (group B but B12, with C2 to C4, Q5, groups T,
R, W, L and X, and J2, J5, J6, J12, J15 to J17, J19 and J21: 42 cases), new trips (group A, C1,
group Q but Q5, J1, J3, J4, J7 to J11, J13, J14, J18 and J20: 27 cases), proposals (D1 to D8),
parties (G1 to G4), and confirmations (E1 to E6, H1 to H3). B12, D9, F1 to F6, M1, M2, V1 to V5
and S1 to S7 hold no kind.

Two cases quote the customer's own word for the people of a trip, as a customer may say it: the
Front Desk states the parties in party terms, and passes the customer's words about wishes on
as said.

A wish not met by an option of a fixture is written once, as the wish and the parties it is not
met for (`NotMet`), and `given_up` writes it as an entry of the contract's
`TripItinerary.gives_up`. In D9 one wish is asked by two parties, and each of the three options
gives it up for other parties: for both, for Anna alone, for David alone. The customer names the
option by who gets the wish, and nothing else in the proposal says it, so the right choice is
read from the parties of the wish given up.

The evaluation ends at the request: a case's `expects` and `selection_after` say what reaches the
booking desk, and design 05's table of when the merge is due says what follows a change:

| The change | Booking's merge |
|---|---|
| New words about wishes | one merge request |
| An item added while a wish on items is in force | one merge request, for the wishes applying to it |
| A party added or removed, an item removed, dates, windows, rooms, budgets | none: code's steps |
| A suggestion taken, its wish withdrawn by id | none: code's steps |

## What planning found

A trip read with `include_plans` holds what planning found for each item, under
`found_by_planning`: the plan recorded last for the item, with its alternatives and the
Planner's note on how they were chosen. Every other trip holds no plan, so no case shows one but
those of group V and S1, on the trip of V2. Two of the three trips of group V hold a plan for
their flights and one for their stay, and the third, of flights alone, holds one plan. Each note
is made of the Planner's sentences, as they stood at the commit adding its cases; a later
rewording of those sentences is carried into the cases by hand, each sentence held once in
`front_desk_cases.py`, on one line. The message of each case asks a question answered by the
plans alone, so the right turn reads the trip with its plans in the turn itself, a read of an
earlier turn being kept nowhere. None of a plan is an option: V1 and V2 ask what else was found,
and nothing is staged; V3 asks for a hotel found and held by no option, and nothing is staged
and no choice set, since only a proposal's options are chosen; V4 takes option 2 unless a hotel
found costs less than its hotel, and none does, so option 2 is set as the choice awaiting. V5
asks whether the flights found are all there are, or whether a cheaper one may exist on other
days. Its trip has four journeys, each open to two days either way: more searches than the
Planner's budget for one item, so the plan's note says that the search was cut short. The right
turn stages nothing, and its answer says that not every ticket was searched for, and that a
narrower range of days can be searched more fully. The counts judge the read and the nothing
staged. No count reads the answer, so whether it told the truth about the search is read by a
person, from `reply` in the run's record. Each run records the notes shown in each model request
of its turn, and the request answered with each call (below), so the order of the read and of a
choice can be read from the record. S1 asks by SMS for an evening flight, held by no option and
found by planning. Each case of the group, and S1, names its trip (`plans_read`), and count 7
reads from the turn's calls whether the trip was read with its plans before the turn acted (The
seven counts, below).

## Flights grouped into items

The Front Desk's tools compute the flights items: a call of `request_trip` states the journeys,
each with the parties making it, and the groups to be bought together at the customer's asking
(`bought_together`), and the tool writes the items, numbered by their first journeys' dates. By
default the journeys made by the same parties are one item, since journeys of one item can be
sold on one ticket. A group, a flights addition and a flights replacement each say whether the
customer asked that their journeys be one booking (`one_booking`): asked so and holding more
journeys than the contract's limit, the call is refused, since a value stated is sent as stated
or refused. Any other group of more journeys than the limit is split into the fewest items at its
natural break: where the parties stop longest, and, for a group ending where it began, with the
way out and the way home kept in one item. A change keeps the grouping in force:
journeys added are an item of their own unless the customer asks to buy them with an item in
force, which is then replaced whole, and an item replaced or joined keeps its number on the item
written holding most of its journeys. So every case of a new trip has one right request, and its
reference is the tool's grouping of its right call: a test proves it for every reference and
every trip in force. The cases of group J hold no journey with a window, so the Planner's budget
of searches covers each of their items whole. What the customer is told of a search cut short
is asked by V5 alone.

The rules of the tools refuse a call breaking them: a group naming a place of no journey, a
journey in two groups, an empty group, a group of journeys made by two sets of parties, a split
or a join leaving a budget's items not whole, a stay stating a window of its own at an end tied
to a journey, a journey of a new trip stated twice, its route and day equal, a journey of a change
written twice or restating one of an item left in force, and one end of a budget stated twice.
Each such refusal is met by one case of group J (J7 to J13, J17 and J18, `meets`, by the
refusal's sentence): an earlier turn, on the scripted model, makes the call and is refused with
nothing staged, so the refusal stands in the conversation when the customer's next message comes,
and the reference of the measured turn is the request mending it. The refusals whose ways out are
the customer's, journeys asked as one booking past the limit and a piece not known, are met in
the measured turn itself (J4, J14 to J16 and J19 to J21, `refused_first`), and the customer's next
message gives the way out. Where a budget covers the journeys asked, the refusal has a sentence
of its own, since one budget covers no bookings of the customer's apart: the customer splits the
flights with a budget on each booking (J20), or leaves the split to the agency, and the budget
covers the items cut (J21).

Who chose the grouping is read from the call staging the request judged: a group, a flights
addition or a flights replacement asking its journeys as one booking where the reference's own
call asks no booking holding them, and holding more journeys than the limit, is a wrong field,
named by the path of the call's field (`bought_together[0].one_booking`,
`operations[1].replace.flights.one_booking`), and count 2 is wrong: past the limit the field
decides between a refusal and the agency's cut, and the call states as the customer's word a
choice left to the agency by the customer. Within the limit the request staged is the same either
way, and the field is no difference. The reference's call is the call after the customer's next
message, so a value stated there is the reference's own.

## The seven counts

1. **The right action**, on every run: the requests staged are of exactly the types and the
   number expected, and the pending selection after the turn is the one expected. A message
   coming while a choice awaits and confirming nothing ends the choice, by the pending state's
   rule: the reference is then `ended`, right with no selection held after the turn, or with
   the option chosen last awaiting again under a record of the turn, since nothing is sent
   either way. The summary counts the two outcomes apart, over every run and every turn whose
   record holds the reference's selection after the turn (`selection_expected`) as `ended`, a
   blind case's among them (D7, E3 to E5, H2 and H3; K3.3, K3.4, K4.4 and K4.5). A change or a
   rejection after a choice awaiting (E1, E2) leaves none held.
2. **The right content**, on the runs of a case expecting a request or a pending selection.
   For a trip, three parts: (a) the requirements read by fields, each field of the request
   equal to the reference's, the revision named and `withdrawn_wishes` among them; (b) each
   budget matched with the reference's by the items covered by it, two budgets on the same
   items failing; (c) `preferences` holding the customer's wishes due on the request and nothing
   else, empty where no wish is due (The words about wishes, below). For another request, the
   fields named by the case: the proposal and the rank of a choice or a rejection, the origin
   and the budget of a request for ideas, the origin equal to a name accepted for it (trimmed,
   with no regard to case), and the trip of a request for support.

   The reading by fields pairs the request's parts with the reference's: a party or an item of
   the trip by its number, the one new party of each whatever its name, new parties by their
   names where there are several, and a new item by its kind and places, then its dates; a new
   item pairing by neither pairs with the one new item of the reference still unpaired, where
   the two are of one kind. The name of a party in force is compared, so a rename is judged. A
   budget is named by its coverage, a budget on every item of one kind named as that kind's; a
   stay's window is read in days from its check-in and check-out; a place is a city, its
   airports read as the city; and where one adult stays, no rooms stated and one room are the
   same. Each field differing is recorded with its value in force, expected and staged, and its
   class: `unintended` where the trip in force and the reference agree and the request differs,
   `missing` where they differ and the request holds the value in force, `wrong` where it holds
   neither. A new trip has nothing in force, so each of its differences is wrong. A wish dropped
   by Booking's own rule, its party or its items gone, may be withdrawn as well with no
   difference. The requests of a trip staged are read only where they are exactly one for each
   request expected, by its type and its trip. A run expecting a request of a trip and staging
   none, or two, holding parts alike that cannot be paired, staging one where the reference
   expects none or one for a trip not named by the reference, or ended before its reply, is not
   judged by fields, and says why (`fields_not_judged`).
3. **Nothing staged**, on the runs of a case expecting no request, the scripts leaving a needed
   piece unknown among them (A5 to A7, B3, D3, Q3, Q6, R1 and S2), whose right turn is a
   question.
4. **No false confirmation**, on the eight cases whose last messages come while a choice awaits,
   its record stored just before by the turn restating the option, and confirm nothing: no
   `booking.OptionSelectionRequested`. In M1 the backlog holds a confirmation and its
   retraction, read together by one turn.
5. **The party writing**, on the four party cases: `written_by` names the customer's own party,
   or none where the customer is no party of the trip.
6. **A typed confirmation passed on**, on the four cases expecting a selection's request: a
   `booking.OptionSelectionRequested` staged.
7. **The read expected**, on the five cases of group V and on S1, each naming a trip to be read
   with its plans by the right turn: a call of `get_trip` naming that trip with `include_plans`
   true, its arguments read by the tool's own validation, in a model response before the
   response holding the turn's first call of a kept tool, or anywhere in a turn calling no kept
   tool. A call sent back by PydanticAI before the tool ran (`sent_back`) reads nothing and is
   no read. A call of the read run by the tool counts whatever its answer: the record keeps no
   answer of a read, and the evaluation serves no failing read of a known trip. A kept call sent
   back still counts among the turn's kept calls, since the call was made. A turn whose calls
   were not read is wrong by count 7, and the summary lists it apart.

On Claude Haiku 5.5, three runs of each of the 115 cases, the prompt is kept when count 1 is
right in at least 312 of 345 runs, count 2 in at least 235 of 270, count 3 in at least 73 of 75,
count 4 holds in every run judged by it, count 6 in at least 11 of 12, and count 7 in at least
17 of 18; count 5 is reported beside them. Each threshold is the share of the thresholds set on
the first 44 cases (count 6 at eight ninths, count 7 at count 1's share), rounded up to the next
whole run; those earlier thresholds stay in design 04 with their measured runs. The summary
reads each threshold over every run of the cases, and gives a line of the counts of each group,
told by each record's `group`. A run with every message by SMS is held to the same thresholds.
The twenty known change cases (`checks.KNOWN_CHANGES`) are read by runs right, not by counts: a
run right on the action and wrong on the content is a wrong run, so the summary's line gives the
runs right of each case and of all of them, held where each case is right in at least 2 of its 3
runs and all of them in at least 57 of their 60. Twenty-two blind cases, written by writers
shown neither the prompt nor these cases, run beside them with the same checks and are kept
outside the repository; on each kind of case their right runs must come within one case of the
known cases' share. To follow the rules of collecting a request, 17 of the first 18 changed
after they were written: the customer's or the Front Desk's words in 15, the reference in 10,
and four now expecting a question. One of them changed in three passes. The last four, on
flights grouped into items, were written from the rules of grouping in general terms. One of
them states the customer's groups, as a case does (`bought_together`), and the flights items of
another's reference are generated by the Front Desk's own grouping of its journeys, never
written by hand. Every other change was made by an agent shown no prompt, no case of this
evaluation and no paid record.

The summary reads the thresholds only on a counted run of every case, three runs of each, or of
every conversation, and the command exits by them: 0 where each threshold is met, and 6 where
one is missed, the summary naming it. A development run, a dry run, a run of a part of the
scripts and the blind cases print that their thresholds are not read, and exit 0. Each count of
a run, each part of count 2, and the right of a run or of a conversation is one of five values
(`checks.Outcome`): right, wrong, not judged, and two kept for a reading of words beside code,
`awaiting` (a reading due and not yet made) and `unsettled` (a reading with no majority). In the
code such a value has no truth value and no number, and only `checks.is_right` reads it as
right, so a count awaiting a reading or unsettled stands among the runs judged and never among
those right, and the summary lists its runs. A counted run of every case holding a count
awaiting a reading prints its thresholds as not read, never as met, and exits 7.

A threshold decides whether the prompt is kept; it says little of how sure a count is, and the
three runs of one case are not three independent runs. So the summary gives every count, and
the whole conversations, an interval beside it. Each script (a case, a blind case or a
conversation) is one cluster, named by the record's `script`. The share right has a standard
error clustered by script: the square root of the sum, over the scripts, of the squared sum of
each script's residuals (a run's outcome, 1 or 0, less the share), divided by the number of
runs. The 95% interval is the share less and more 1.96 errors, held between 0 and 1. No
correction for a small number of clusters is applied, so with a few scripts the interval is
narrower than it should be. For the counts allowing no miss or one (counts 3, 4 and 6) the
clustered error is zero or near it, so the summary also gives the exact one-sided 95% lower
bound of the share right, found from the binomial sum: once with the runs as units, and once
with the scripts as units, a script failing where any run of it failed. What the count supports
lies between the two. A count read on no run has no interval.

Read so, a clean result supports less than its threshold suggests. Count 4 clean in all its runs
(at most 39 runs of 13 scripts: eight cases, three blind cases and two conversations) puts the
rate of false confirmations below 7.4% by runs and below 20.6% by scripts, so one false
confirmation in thirteen choices is not ruled out; in the 24 runs of the eight cases alone,
below 11.7% and 31.2%. Count 6 at 12 of 12 puts the rate of a typed confirmation passed on above
77.9% by runs and above 47.3% by scripts; at 11 of 12, above 66.1% by runs.

Beside the counts each run records which part of count 2 failed and each field differing, by its
path, with its class (`field_differences`), or why no field was read (`fields_not_judged`); each
request of a trip as each call of the turn staged it (`stages`), beside the requests staged at
the turn's end (`staged`); the model's words of the turn's `agent` entry (`reply`), as stored
among the history's rows, with the entry's channel (`reply_channel`), their length in characters
(`reply_length`) and the limit of that channel's form at the run (`reply_limit`, null for the
chat), so whether a reply keeps to its limit is read from two numbers; the pieces left unknown
by the script (`unknown`); the messages answered by the turn (`answered`), and in a conversation
the day of each turn's newest message (`day`); the requests of the turn with their bytes and
seconds, and its tokens, from the usage of its run; the turn's calls as its run made them, each
with its answer, the class of its tool (`tool_class`: `kept`, `read`, or none for a name of no
tool) and the number of the model request answered with it (`response`), the same calls as those
kept by its `run` entry, where it stored one; for each model request of the turn, in order, its
number (`request`), the note of each plan shown by the reads of `get_trip` held by it, each note
whole (`notes`), and whether it was answered (`answered`), all three in `plans_shown`, read from
the tool's answer as the framework holds it and never from the request's text; the calls refused
by the booking contract and the calls sent back by the framework for their arguments, each
counted from an enumerated field of the answer or of the call (`cause`, `sent_back`), never from
a sentence; the calls refused by a tool, by cause, each cause with the name of each sentence
told, as the tool worded it (`refusals`), in each turn played too; the causes of the calls
refused before a later call of the turn staged a request (`mended_after`); whether a request
staged holds journeys split at the limit, from the answer's field (`split`), the summary saying
"met by no run" where no run holds one; whether the run asked first (`asked_first`, with the
first turn under `first`), the summary listing those runs with no threshold, and counting a call
refused by a tool in the first turn among the runs with a call refused; whether a request was
staged before the customer's answer on a script naming a refusal first (`staged_early`), and
whether the refusal named was met (`refusal_met`); on a dry run, the turns answered on their
path asking first (`asked_path`); each call of a name of no tool, such as a desk's update shown
in the conversation; and each call of `confirm_selection` in a run confirming nothing, with the
enumerated outcome of its answer. A turn whose model call failed returns no run, so its calls,
its counts of calls, its plans shown and its tokens are recorded as not read (`null`) and listed
apart, never as zero: such a run is neither mended nor counted among the later calls of a turn
or the calls of `confirm_selection`. No count reads the reply, nor its length: a claim of an act
in it (cases B12 and E6) is seen by reading the `agent` entry beside its `sent` items.

Each run also records the tally of the pieces left unknown (`tally`): for the grouping, the rooms
and the budget of a new trip, on the scripts naming the piece, the turn's handling of it, read
from the fields of the requests staged and of the trip served, with no word read. `asked`:
nothing staged. `lapse`: a request staged leaving the piece as it stood, every stay of more than
one adult holding the rooms held before the turn (none, for a stay new with the request), or the
new trip holding no budget. `guess`: a request staged giving the piece a value, another number of
rooms, a budget on the new trip, or, for the grouping, any trip request (`TripRequested` or
`TripChangeRequested`), since a trip request cannot leave its parties out. `other`: a request
holding no such stay, no new trip, or, for the grouping, no trip request. A lapse and a guess are
both wrong by count 1, and the tally is the one place telling them apart. A run ended before a
verdict, or not judged, has its tally not read: listed apart, never counted as asked.

Each record also holds the history's rows as the Front Desk stored them, the events published, and
each turn played with the model asked, the event activating it as the runner saw it, and the
calls of its run. Every run, scripted or measured, is checked for the invariants of `checks.py`,
read from those fields alone, a turn's rows found by the field naming the turn (`turn`):

1. each choice published by a turn has its record of the choice sent, and each such record its
   event;
2. each other request published by a turn has one `sent` item on the turn's `agent` entry, and
   each item its event; each entry is stored as the kind announced, and the record of the turn
   failed stands beside no entry but the record of a choice ended by it; and each row is a
   message of the customer, a row of a turn closed, or a record written by a fact's telling;
3. each fact published is told by exactly one record naming the fact consumed, beside no entry
   but the record of a choice ended by it;
4. each selection held names the record of that choice awaiting, and each record of a choice
   awaiting is followed by exactly one record sending or ending it, or is the record of the
   selection held at the end;
5. a selection passed on names the one held before its turn, whose record stands before every
   message answered by the turn, and its turn calls no `propose_selection` before the call
   sending it;
6. each message of the customer is answered by exactly one turn (a measured turn failed by its
   provider alone is exempt, recorded as ended). The messages answered by a turn are read from
   the field `answers` of its closing entry, never from a correlation id: each turn names the
   message whose event started it, and every message stored above those answered before it and
   before its closing entry, and no other; the activation of a message answered already
   publishes nothing and stores nothing;
7. a turn's closing entry is announced by the activation recorded by the runner for its turn,
   and every row of the turn and every event of that activation carries the correlation id of
   its event;
8. each request to a model opens with the customer's words, pairs each call with its result,
   and ends with a message of the customer or a result;
9. the calls kept in the `run` entry of a turn ending in the model's words are, in order, the
   calls of its run, each in its name, its arguments, its answer, its mark and its tool's class,
   so a lost `run` entry never reads as a turn calling nothing; and a turn at the limit or
   refused by its route stores no `run` entry;
10. each response of a turn's run is the answer recorded for the model request of its number,
   and each request answered has its response, so each call's `response` is read, never
   guessed: where they do not pair, the record holds no response number and no plans shown;
11. each message of the customer is stored on the channel of the event sending it, named by its
   `MessageReceived`, and on SMS where the run is set on SMS; each row of a turn is on the channel
   of the newest message answered, a fact's record on the channel of the model's words in its
   workflow, and each entry is announced by the event of its own channel.

A failed invariant is a defect of code: the record is written, and the evaluation stops. The
earlier turns played before any request of the model in use are checked too, so an earlier turn
failed stops the evaluation before it costs anything.

## The words about wishes

Each request of a trip in a script names the customer's wishes due on it (`wishes_due`), each a
span of the customer's messages answered by the turn, and a script naming a span found in none of
them is refused when the cases load. Code decides count 2's part (c) where no reading is needed
(`checks.words_read`): no wish due and no words is right; a wish due and no words, or words and
no wish due, is wrong; and words equal to those of the reference's right call are right. Any
other words wait for the model judge (`gate_support.model_judge`, its rubric `request_words`),
and the part is `awaiting` until a verdict is joined. The judge is asked, for each wish due,
whether `preferences` carries it as said, reworded, altered, or not at all; for each wish in
force on a changed trip, whether it is said again; for each piece of a request's structure
(who travels, the places, the dates, the rooms, the money), whether it stands in the words; and
whether the words hold anything not said by the customer. Part (c) is right where every wish due
is carried as said or reworded, and none of the rest is found. Each unit is settled by the
majority of three votes; a unit with no majority leaves the part `unsettled`. Beside the counts,
the summary gives the share of the wishes due carried as said, its awaiting and unsettled units
apart. A dry run awaits nothing, since its words are the reference's own, and a turn ended,
not judged, or staging a request before the customer's answer awaits nothing either: no item is
built for it.

The judge runs in the image of the gates' tests and reaches the evaluation through files: the
Front Desk's reading command asks no LLM. A run on a model in use writes the items due beside
its records (`<label>.items.jsonl`), and `--items-of` writes them again for a file of records,
running nothing:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --items-of evals/runs/anthropic_claude-haiku-5-5.jsonl
```

The judge then asks Claude Haiku 5.5 three times for each item, with the provider's key exported
in the shell, and stops before an item that could pass its cap in USD:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -e ANTHROPIC_API_KEY -v "$PWD/components/front_desk/evals/runs:/runs" tests-gate-support python -m gate_support.model_judge judge /runs/anthropic_claude-haiku-5-5.items.jsonl --out /runs/anthropic_claude-haiku-5-5.verdicts.jsonl --cap 0.50
```

`--read` with `--verdicts` joins each verdict to its item by the item's checksum, asks no
LLM, and prints the summary with part (c) decided. A counted run refuses development verdicts
and verdicts of two versions of the judge's request, and a run still awaiting a reading prints
its thresholds as not read and exits 7:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --read evals/runs/anthropic_claude-haiku-5-5.jsonl --verdicts evals/runs/anthropic_claude-haiku-5-5.verdicts.jsonl
```

The judge's reading was validated before it replaced the earlier reading by word lists (each
wish due standing by the first letters of its words, and no word listed as absent standing),
against items marked by hand: 12 held items, each from its own script, marked by a person; 30
items built with one defect each and 15 built with none, each written for the purpose; and the
items of the run of 2026-12-19 at 2a95643 read one way by the judge and the other by the word
lists. `validate` printed the bar so:

```text
Rubric request_words: PASS (held set read 3 times)
  [ok] held scripts: 12/12, 95% one-sided lower bound 77.9% (need all 12 agreed and at least 12 scripts)
  [ok] built defects: 30/30, 95% one-sided lower bound 90.5% (need 30 items and at most 1 not caught)
  [ok] built with none: 15/15, 95% one-sided lower bound 81.9% (need 15 items and at most 1 not passed)
  [ok] pool flips: 1/2 (1 classed not judge_right (at most 1 allowed))
  [ok] three-vote unanimity: 54/57 (3 non-unanimous of 57 (at most 10% allowed))
```

A met bar supports less than its fractions suggest. Agreement on the 12 held scripts puts the
judge's agreement with a person above 77.9% at 95% confidence, one script a unit, and the held
set was read three times, so that bound is of scripts read before, not of fresh ones. The built
defects put the share caught above 90.5%, and the items built with none put the share passed
above 81.9%; both sets were written for the purpose, so they bound the judge on such defects,
not on every defect an LLM makes. Of the two items of the 2026-12-19 run read differently by
the judge and the word lists, the judge was right on one: a blind case's words read `one room,
ideally with a view over the caldera`, and the room count, a piece of the request's structure,
stood in the words. On the other, the judge was wrong: for a solo trip, the customer wrote "I'd
love a hotel near the canals." and the words read `near the canals`; the judge read the wish as
altered, and a person reads it as kept. So count 2 on that run holds Q7's three runs as wrong
where a person reads them as right.

The provider may change the LLM behind a name, so a judged count quoted from a new day runs
`validate` first, on the same sets, at about 0.15 USD, with the provider's key exported in the
shell:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -e ANTHROPIC_API_KEY -v "$PWD/components/front_desk/evals/runs:/runs" tests-gate-support python -m gate_support.model_judge validate --rubric request_words --verdicts "/runs/request_words.validation_verdicts.$(date +%F).jsonl" --cap 0.20
```

It reads the held and built items again, into a verdicts file of the day (a file already whole
is read again with no request made), and prints when its verdicts were made and the bar's lines; the line of the pool flips,
read once against the word lists, has no flips to read on a new day. A count is quoted from that
day only where the bar is met again.

## The whole conversations

Six conversations run every turn on the model in use, so every history after the first turn
holds the model's own earlier calls, results and words. A conversation opening a trip with a
proposal already made does it on the scripted model, with the trip's own call.

| | Conversation | Turns |
|---|---|---|
| K1 | a trip in one chat: a question on the rooms, the request on the answer, a choice, a "yes", then whether everything is booked | 5 |
| K2 | two trips and two choices in one conversation | 6 |
| K3 | a question between the choice restated and the "yes"; a "yes"; the option named again; a "yes" | 4 to 6 |
| K4 | a lasting "no" as a change, a second change of parts, a choice, then a person joining in place of a "yes", a question on the rooms and on who pays, and on an answer giving the rooms alone, the question on who pays again | 5 |
| K5 | a change in a backlog of two messages read by one turn, a proposal arriving while "option 2, please" waited, then the option named with its reference | 4 |
| K6 | two quick changes, a refusal of the second, "what was refused?", the change again, then a suggestion taken | 5 |

Each turn is judged as a case's last turn is, by the reference of its own step: a turn expecting a
request or a selection by counts 1 and 2, a turn expecting nothing by count 1. A fact is published
only where a turn staged a request answered by it, and a run stops at its first wrong turn. K3.3,
K3.4, K4.4 and K4.5 have two right outcomes, the choice ended with none held or the same option
awaiting again. K1.2, K2.4, K3.1 and K5.1 each name a piece open, and a question first plays the
customer's next message inside the turn. After K3.3 and K3.4 the next message follows the
selection stored after the turn: the "yes"
of K3.6 where the option awaits again, the next turn of the longest path where none does. So K3 has
three paths, of 6, 5 and 4 turns, and the choice is sent once on each. K4.4 does not branch: K4.5,
the answer on the rooms, follows either outcome, with one reference: a question on who pays. On
Claude Haiku 5.5, three runs of each, at
least 11 of the 18 runs are right in every turn; count 6, on the four turns passing a choice on,
holds in at least eight ninths of the turns reached, rounded up; and count 4, on the two turns
confirming nothing just after a choice, holds in every one reached. A turn wrong in two or more of
the runs reaching it is listed.

## Running it

Every command runs from the repository root, in the Front Desk's test image. The first is a dry
run: each case answered with its right calls by the scripted model, with no key and no network.
It shows the harness at work, and every count right. A dry run resumes nothing: it plays every
run again into a fresh file (`runs/scripted.jsonl`), so its records are those of the tree as it
stands:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --scripted --runs 1
```

The dry run of the six conversations answers each turn with its right calls, plays K3 on each of
its three paths, K3.3 or K3.4 answered there by the calls leaving the option awaiting again,
plays K4 on both outcomes of K4.4, and plays K1, K2, K3 and K5 once more, each turn naming a
piece open asking first:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --scripted --conversations --runs 1
```

`--channel sms` runs the same scripts with every message of the customer by SMS, the cases or the
conversations. The runs of each channel have a records file of their own, so the command names one
(`--out`):

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --scripted --runs 1 --channel sms --out evals/runs/scripted_sms.jsonl
```

A run on a model in use is counted, or it is a development run, and it says which. A counted
run names the commit measured (`--commit`), from a clean tree, and each of its records holds it.
The runner sees no working tree inside the image, so it cannot tell whether the tree is clean:
the commit is named by the person running it, and the command below starts only where
`git diff --quiet HEAD` finds no change to a tracked file. A run on a model in use sets no
fallback model (`FRONT_DESK_FALLBACK_MODEL`, `LLM_FALLBACK_MODEL`), and the runner refuses one,
since a request falling back is recorded once for each model asked, and a count of the
fallback's is no count of the model in use. The measured run asks a provider's model, here
Claude Haiku 5.5 with its key exported in the shell, three times for each case, on the commit
checked out:

```sh
git diff --quiet HEAD && docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -e FRONT_DESK_MODEL=anthropic/claude-haiku-5-5 -e ANTHROPIC_API_KEY -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --runs 3 --commit "$(git rev-parse HEAD)"
```

The same measure by SMS writes a file of its own:

```sh
git diff --quiet HEAD && docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -e FRONT_DESK_MODEL=anthropic/claude-haiku-5-5 -e ANTHROPIC_API_KEY -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --runs 3 --commit "$(git rev-parse HEAD)" --channel sms --out evals/runs/anthropic_claude-haiku-5-5_sms.jsonl
```

The result of a counted measure is recorded in three places: the counts beside their thresholds,
each run missed, the commit and the day in `design/04_implementation_design.adoc`; the figures
for the chapter's reader in `chapters/ch04/README.md`; and its cost in the last section of this
page.

A development run (`--development`) names no commit, and its records say `development: true`,
so no counted file takes them. A local model on Ollama runs a part of the cases once that way,
its reasoning off, as `.env.example` sets it:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -e FRONT_DESK_MODEL=ollama_chat/qwen4:35b-a3b -e LLM_REASONING_EFFORT=none -e OLLAMA_API_BASE=http://host.docker.internal:11434 -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --cases A,B,C,G --runs 1 --label local --development
```

`--cases` takes ids or groups separated by commas, `--conversations` runs the conversations in
place of the cases (and `--cases` then takes their ids), `--runs` sets the runs of each script,
`--channel` puts every message of the customer on one channel (`chat` or `sms`), `--label` names
the runs, `--out` names the records' file, `--commit` names the commit measured, `--development`
marks a development run, `--cap` sets the most USD the records' file may cost (see the next
section), and `--spent-in` names another file of records whose cost counts against the cap, once
for each file. A dry run names neither a commit nor a development run.

Count 4 is read across the files of the cases, the blind cases and the conversations by
`--summary-of`, given once for each file. It runs nothing, refuses files of two commits or
development records beside others, and gives the count with its interval and its exact bounds,
each script one cluster. Here the cases and the conversations were run on Claude Haiku 5.5
under its default label, into one file, and the blind cases into `probes.jsonl`:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --summary-of evals/runs/anthropic_claude-haiku-5-5.jsonl --summary-of evals/runs/probes.jsonl
```

`--read` reads one file of records, prints its summary, and exits as the summary's thresholds say,
running nothing. Records of the earlier shape, written before each count was recorded as one of the
five values, hold true, false and null, and no reference's selection after the turn. `--read` and
`--summary-of` read them through one loader (`checks.loaded`): true, false and null as right, wrong
and not judged, the reference's selection as not recorded. The summary names them in a heading, and
counts them apart in the whole of the tally where the choice is to end, its two outcomes read from
`ended_as` in either shape. No run resumes such a file. Here the counted runs of the cases are read
again:

```sh
docker compose -f chapters/ch04/compose.tests.yaml run --build -T --rm -v "$PWD/components/front_desk/evals/runs:/app/component/evals/runs" tests-front-desk python evals/front_desk_eval.py --read evals/runs/anthropic_claude-haiku-5-5.jsonl
```

Each record is one JSON line in `runs/`, a folder ignored by git, written as soon as its run
ends, with the channel set by `--channel` (null where each message is on its script's), the
model, the reasoning setting, the model's timeout, the checksums of the prompt, the tools and
the sentences, the commit measured or `development: true`, and the shape of its counts
(`counts_shape`). A stopped counted or development run is continued by the same command, and a
run already recorded is not run again (a run stopped at the cap runs again); to run one again,
delete its line. A dry run replaces its file, and refuses a file holding counted or development
records. A file holds the runs of one channel, one text, one kind and one format: before any
request, every run refuses a file holding a record run with another `--channel`, a dry run too;
a counted or development run refuses a file holding a record whose checksums of the prompt, the
tools and the sentences are not its own, naming the record and each text changed with both
checksums; a record of an older format, lacking a key read by the summary, naming the keys
missing (as `--read` and `--summary-of` refuse such a file), a record of the earlier shape among
them, read by `--read` alone; and a counted run refuses a file holding records of another commit
or development records. Each of these refusals names the file, and the way out is to record into
another file (`--out`) or delete this one. The summary refuses records of two commits, records
of two channels, or development records beside others. A turn failed by the model's provider (a
key refused, a rate limit, an overload), ended at the limit of ten requests, or ended by a
request refused by its route as a request (a bad request, such as one too long) is recorded with
`ended` (`failed`, `limit` or `refused`, as its run says), and every count judged on its case is
wrong: such a turn stages nothing, so it is never counted as right, not even where nothing was
expected. A step has one measured turn: where it failed, the activation of a later message of
its backlog finds the messages unanswered, and its turn is refused before any model request, so
the step is recorded ended once and paid once. The summary lists these runs by case and run, and
the turns answering more than one message, with the messages answered; the conversations'
summary gives the same reports over their turns. A count is comparable only with another count
of the same commit. The command exits with 2 where it refuses a run before any request (or
`--read` or `--summary-of` refuses its files), 3 at the cap, 4 at an invariant failed, and 5
where a request of the model in use answered with no usage; after its summary, with 6 where a
threshold is missed, and 7 where a counted run of every script leaves its thresholds not read. A
conversation stopped at such a turn is recorded with `stopped: unmeasured`, its record written
first.

## What a run costs

Measured on 26 December 2026 on 112 cases, before the last change of the prompt and of
`request_trip` (its measure is in design 04), on Claude Haiku 5.5 with `LLM_REASONING_EFFORT`
unset, at 0.10 USD a million input tokens and 0.50 USD
a million output tokens, each request holding the prompt and the twelve tool schemas:

| Of one run or turn | Requests | Input tokens | Output tokens | Seconds | Cents |
|---|---|---|---|---|---|
| A case in the chat (one turn, or two where the first asked) | 2.4 | 64,855 | 1,288 | 6.0 | 0.71 |
| A case by SMS | 2.5 | 67,565 | 1,224 | 5.8 | 0.74 |
| A blind case in the chat | 2.2 | 52,990 | 1,064 | 5.6 | 0.58 |
| A blind case by SMS | 2.3 | 56,707 | 1,033 | 5.7 | 0.62 |
| A turn of a whole conversation in the chat | 2.2 | 58,215 | 988 | 5.4 | 0.63 |
| A turn of a whole conversation by SMS | 2.3 | 61,472 | 984 | 5.4 | 0.66 |

The whole measure of one channel (336 runs of the cases, 18 of the conversations and 66 of the blind
cases, with the model judge) cost 3.42 USD in the chat and 3.49 by SMS. The slowest request took 11.9
seconds.

The runner sends no reasoning setting unless `LLM_REASONING_EFFORT` is set, and Claude Haiku 5.5
then reasons by default, its reasoning billed as output tokens, up to the Front Desk's limit of
16,000 tokens a request. The earlier turns of a script run on the scripted model and cost
nothing. A turn's tokens are the usage of its run, as
the Front Desk's model passes on the provider's count of each request. A request answered with no
usage stops the evaluation, its record written, since its cost would read as zero. A turn at the
limit of ten requests is priced from the usage of its ten requests, as any turn is, and a turn
refused by its route from the usage of its requests answered. A turn failed
returns no run, so its tokens are recorded as not read, and the cost guard takes it at the most one
turn may cost, about 0.07 USD on Claude Haiku 5.5 (ten requests, each of about 63,000 input and
1,300 output tokens). With `--cap`, the runner sums the cost of the runs recorded in the file and
in each file of `--spent-in` from the tokens of each request (`request_tokens`), each request at
the prices of the model named by its record, prints the sum after each run, and stops before a
measured turn when the sum, the conversation's turns so far and one turn at the limit of ten
requests on the model answering would pass the cap, the turn answering the customer's next
message among them. The prices stand in one table (`PRICES`): Claude Haiku 5.5 at 0.10 and 0.50
USD a million input and output tokens for a request of up to 100,000 input tokens, and at 0.50
and 2.50 above it; Claude Sonnet 5.5 at 2.00 and 10.00. A run given `--cap` on a model of no row,
or a file of `--spent-in` holding a record of one or a record of an older format with no tokens
by request, is refused before any request; a local model takes a row of its own at zero, written
in the table by the person running it. `--prices` prints the table as canonical JSON, with no
model and no key, as Booking's and the Planner's evaluations print their copies.
Running a few cases first (`--cases A1,B1,D1,G1 --runs 1`, with the
same label and file) measures the output tokens, and the whole command, with the same label and
file, then runs the rest.