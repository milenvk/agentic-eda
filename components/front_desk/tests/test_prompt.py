"""The Front Desk's prompt file: rendered with the agent's own two variables, which stand in its
last lines after its fixed text; refused with a variable written nowhere in the file; holding
the rule on when the model asks, word for word (design 06, Conversational Tools), the opening on
the real history and on every message of the customer since the last reply, the rule on choosing an
option, and the description of the screen: the model tells each request passed on in its own
words, from the tool's result, beside the marker shown by the channel."""

import re
from datetime import date

import pytest
from front_desk import agent, prompts
from front_desk.customer import SEEDED

# The rule on when the model asks, as design 06 and the plan state it.
THE_RULE = """\
The Front Desk's model asks the customer a question only where no request can be composed
without the answer, such as a date, a place, who comes, or a currency given neither by the
conversation nor by `get_trip`, or which of several live proposals the customer means. It never
asks which party a wish belongs to, or where a wish applies: the customer's words about wishes
are sent as said, and the agency's booking desk gives a wish naming no party to every party on
its items, or to every party of the trip for a wish on the whole trip. So a "no" about the
options shown, a rejection or a lasting wish, and a wish about one item are sent as said, with
no question first, on a trip of several parties too. The message telling a new trip shows the
reading of the agency's booking desk, and one sentence of the customer corrects it."""

# The opening: the real history, and every message of the customer since the last reply.
OPENING = """\
The conversation is this chat as it was stored, in order: the customer's messages, your own
words and your earlier calls, and what the agency's system showed the customer. Nothing in it
is moved or marked, and a fact told by another desk stands at its own place. You answer every
message of the customer stored since the last reply, all together, in one reply; the
customer's earlier messages had their answers in earlier replies, so act on these alone. A
note of the agency's system with the `record_type` `turn_failed` is a reply too: it answered
the messages before it, and asked the customer to say them again. A message the customer sends
while you write this reply is not in the conversation yet: your next reply answers it.

Your earlier calls stand as you made them, each with its result. The result of a read (a trip,
the list of trips, the FAQ, earlier messages) is not kept, so read again what you need now. A
call holding `replaced_by` was replaced by that later call of its turn: read the later call's
result for what was sent or set. A record of a choice of an option reaches you in the result of
the call making it, under `records`, as the customer saw it."""

# The desks' updates and the agency's system: results of calls the model never makes. The
# sentence stays, since the facts of another desk reach the model only so.
UPDATES = """\
A fact told by another desk (a trip opened, a proposal ready, a question about a trip, an
answer from support) is the result of `booking_desk_update`, `destination_desk_update` or
`support_desk_update`, sent by that desk with the fact's full event type as its argument. Any
other note of the agency's system is the result of `agency_system_update`, holding its `text`
and its `record_type`: a choice of an option awaiting a yes (`choice_awaiting`), passed on
(`choice_sent`) or no longer awaiting (`choice_ended`), or a turn failed (`turn_failed`). An
earlier call that can no longer be made as it was stands as `call_not_replayed`. None of these is a
tool of yours: never call them. Their texts are the agency's: write only your own words."""

# The screen, described: the model tells each request from the tool's result.
THE_SCREEN = """\
## What the customer sees

Beside your words, the customer sees what the agency's system shows: a marker for each request
your tools sent in this turn, naming its desk and its request, and a record for a choice of an
option and for each fact told by another desk. A marker appears only for a request really sent.

A request passed on is received, and nothing more: no trip is opened, changed, booked or
reserved by it, no ticket is answered, and no idea is found yet. Each tool passing a request on
answers in fields: the desk (`sent_to`), the request and its reference, its `content`, what this
call `staged`, each part `not_sent`, and what the desk answers with in a later message (`next`).
Tell the customer, in your own words and from those fields, what you passed on and what the
answer will bring."""

# The rule on choosing an option: the proposal named by its reference, a question where several
# are live and none is named, and a confirmation only of the selection restated.
CHOOSING = """\
The customer chooses an option in two steps: a choice, then a yes to the agency's record
restating it. Only the yes passes the choice on.

- When the customer chooses an option of a proposal, call `propose_selection` with the
  proposal's reference and the option's rank, taken from the customer's words or from the
  record delivering the proposal. When several proposals are live and the customer's words name
  none, ask which one is meant, and call no tool for the choice. The agency's system then shows
  the customer a record restating the option and asking for a yes, beside your words.
- After a call of `propose_selection`, `confirm_selection` sends nothing in the same turn: the
  choice set waits for a later message.
- Call `confirm_selection` when the messages you answer, read together, confirm the choice
  awaiting. A question, a change, a rejection or "not yet" confirms nothing: answer it as such.
  Another option chosen is a new `propose_selection`.
- `confirm_selection` sends the choice only where every message you answer came after its
  record. When it sends nothing, its `outcome` says why: `before_record`, a message you answer
  was written before the record was saved, so call `propose_selection` for the option `held`,
  to be confirmed in a later message; `proposed_in_this_turn`, the choice set in this turn
  awaits a later message; `sent_already`, the choice went out earlier in this turn;
  `nothing_held`, no choice awaits, so ask which option the customer wants."""


def words(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def test_the_suite_renders_the_prompt_file_with_the_agents_own_variables():
    anna = SEEDED[0]
    rendered = agent.instructions_for(day=date(2027, 3, 2), customer=anna)

    assert "{" not in rendered and "}" not in rendered
    *_, today, customer = rendered.rstrip("\n").splitlines()
    assert today == "Today is Tuesday, 2 March 2027."
    assert customer == "The customer is Anna Morales."


def test_the_two_variables_stand_in_the_last_lines_after_the_fixed_text():
    text = prompts.text("front_desk")
    *fixed, today, customer = text.rstrip("\n").splitlines()

    assert (today, customer) == ("Today is {today}.", "The customer is {customer}.")
    assert "{" not in "\n".join(fixed)


def test_a_variable_written_nowhere_in_the_file_is_refused():
    with pytest.raises(ValueError, match="written nowhere in front_desk: season"):
        prompts.render("front_desk", today="Tuesday, 2 March 2027", customer="Anna", season="x")


def test_a_variable_of_the_file_left_out_raises():
    with pytest.raises(KeyError):
        prompts.render("front_desk", today="Tuesday, 2 March 2027")


def test_the_prompt_holds_the_rule_on_when_the_model_asks_word_for_word():
    assert words(THE_RULE) in words(prompts.text("front_desk"))


def test_the_prompt_holds_the_rule_on_choosing_an_option_word_for_word():
    assert words(CHOOSING) in words(prompts.text("front_desk"))


def test_the_prompt_opens_on_the_real_history_and_the_messages_since_the_last_reply():
    text = words(prompts.text("front_desk"))

    assert words(OPENING) in text
    assert words(UPDATES) in text


def test_the_prompt_describes_the_screen_and_leaves_telling_each_request_to_the_model():
    text = words(prompts.text("front_desk"))

    assert words(THE_SCREEN) in text
    assert "`not_sent`" in text and "`reopens_approved_trip`" in text and "`error`" in text


# The model's old screen and its bans, gone with the real history: the request ending with the
# customer's message, code's lines telling a request, the restatement in place of the model's
# words, the confirmation read against the agency's last message, the ban on the two selection
# tools in one turn, and the marker of a message told meanwhile.
GONE = [
    "The last message of the conversation is the customer's message you answer now.",
    "Code writes a part of the agency's messages",
    "A line telling a request passed on, or an option restated, is the result of the call",
    "Code wrote those texts, never you",
    "in place of yours",
    "restated in the agency's last message",
    "Never call `confirm_selection` in a turn calling `propose_selection`.",
    "never state that anything was passed on",
    "what this turn passed on, code tells",
    "Code writes the lines telling the customer",
    "marked as told while the customer's message below was waiting",
    "told meanwhile",
    "while the customer's message",
    "after that message was written",
    "listing each entry",
    "had not seen those entries",
    "was not seen by the customer when writing",
    "## What code tells the customer",
    # The forms of a turn answering one message: its own answer, the "last message", the
    # message told while the customer's waited, and the change of one message.
    "an earlier message of the customer had its own answer",
    "The last message of the conversation",
    "the customer's message you answer now",
    "the agency's last message",
    "the customer had not seen it",
    "the customer's message below",
    "words of this message alone",
    "Every change asked in one message",
    "Each call returns 20 earlier messages",
]


@pytest.mark.parametrize("gone", GONE)
def test_the_prompt_holds_nothing_of_the_old_screen(gone):
    assert words(gone) not in words(prompts.text("front_desk"))


def test_the_prompt_asks_for_the_faqs_entry_by_its_topic():
    assert "call `lookup_agency_faq` with the question's topic" in words(prompts.text("front_desk"))


def test_the_prompt_names_the_booking_desk_and_never_booking_alone():
    assert re.search(r"\bBooking\b", prompts.text("front_desk")) is None


def test_the_version_is_chosen_by_prompt_version(monkeypatch):
    monkeypatch.setenv("PROMPT_VERSION", "v9")
    with pytest.raises(FileNotFoundError):
        prompts.text("front_desk")


# The rules of the trip tools, each as the prompt states it.
TRIP_RULES = [
    "Then call `request_trip` once, with the whole trip.",
    "Every change asked for one trip in the messages you answer goes in one `change_trip` call,",
    "The parties are taken from the customer's words, whatever word the customer uses for the "
    "people of the trip: people who always move together are one party, with its name, its "
    "adults and its children's ages.",
    "A date stated with no year is the first such date after today.",
    "A journey that may depart a day or more earlier or later states those days on the "
    "journey, in `days_before` and `days_after`.",
    "never remove an item and add it again for that, since an item keeps its wishes by its number.",
    "Where a party leaves, name the party alone in `remove_parties`: its items left with no "
    "party leave with it, and the agency's booking desk drops its wishes.",
    "`wishes` holds the customer's words about wishes, as said, with no format and no "
    "rewording, and nothing else.",
    "On a change, it holds only the new words of the messages you answer, never the wishes the "
    "trip holds already; leave it out where they state none.",
    "Each call returns the 20 entries before the earliest one shown, each with its kind and its "
    "author; call it again to go further back.",
    "A wish taken back is new words too. No tool takes a wish's id.",
    "A change of the structure (a date, rooms, a limit, who comes) is stated in the tool's "
    "lists, and is no word of `wishes`.",
    "`written_by` is the name of the party the customer belongs to. Leave it out where the "
    "customer is no party of the trip.",
    'An end said plainly, as a bound not to pass ("at most", "no more than", "a maximum", "not '
    'above"), is firm. An end said with a hedge ("ideally", "if possible", "preferably", '
    '"roughly") is soft, whatever bound it names. A limit in force given a new amount alone, '
    "with no word on how strict it is, keeps its firmness, as `get_trip` shows it.",
    "A limit changing a budget in force is stated for that budget's own coverage, as "
    "`get_trip` shows it",
    "A currency not named is the currency of the trip's budgets in force; ask for it where the "
    "trip holds no budget, or budgets in two currencies.",
    'A "no" to a proposal\'s options saying what the trip should be (a time of day, a kind of '
    "place to stay, an area, or anything else still wanted after these options) is a change: "
    '`change_trip`, stating the customer\'s words in `wishes`. A "no" about these options alone, '
    "saying nothing of what is wanted, is a rejection: `reject_proposal`. Never call both for "
    "one trip in one turn: the change already brings new options.",
    'A "no" to the options of a proposal saying nothing of what is wanted, asking only for other '
    "options of the same trip: `reject_proposal`, with the proposal's reference and the "
    "customer's reason in the customer's words.",
    "Name an item by its number only where `get_trip` shows that item.",
    "A suggestion offered with a proposal or a question, taken by the customer as it was "
    "offered: `take_suggestion`, with its number in that list.",
    "Changes of two trips are two calls, one for each trip.",
    "A baby held on an adult's lap is a held infant (`infants_held`), and is no child's age.",
    "A stay whose check-in or check-out falls on a journey of the trip's flights is widened only "
    "through the flights: widen the flights item, and never name the stay in `widen_dates`. Its "
    "other end keeps its dates.",
    "A limit on one item is stated on that item's own entry, or in `set_item_budgets` by the "
    "item's number where the trip holds the item.",
    "An item added in the same call states its dates, its rooms and its limit on its own entry.",
    "`request_inspiration`, with the city the trip starts from (left out where the customer has "
    "named none), the kind of trip wanted in the customer's words, and the customer's budget "
    "for the whole trip in US dollars.",
]


@pytest.mark.parametrize("rule", TRIP_RULES)
def test_the_prompt_holds_each_rule_of_the_trip_tools(rule):
    assert words(rule) in words(prompts.text("front_desk"))


# The rules replaced by the tools' descriptions: the firmness of a limit read from the words
# alone, and a "no" meant to last told from a rejection without the rule on calling both. Then
# the rules replaced by the lines written by code: the notes of a change, and the suggestion
# passed on, are no longer the model's to tell.
REPLACED = [
    "Mark an end firm only where the customer's words make it so.",
    'A "no" meant to last, about what the trip should be, is a change stating',
    'A "no" to the options of a proposal, asking for other options of the same trip:',
    "Tell the customer which items left",
    "tell the customer that the choice of an option will be made again",
    "tell the customer which part was not sent",
    "Where the tool's result names a budget dropped by a removal, tell the customer which.",
    "tell the customer which suggestion was passed on",
    # The suggestion taken is named by code's line.
    "Check the label named in the result of `take_suggestion`",
    "name to the customer the suggestion taken",
]


@pytest.mark.parametrize("rule", REPLACED)
def test_the_prompt_holds_no_rule_replaced(rule):
    assert words(rule) not in words(prompts.text("front_desk"))


def test_the_prompt_holds_no_other_word_for_a_party_and_numbers_no_budget():
    """The prompt names the concept "party" alone, and a budget by its coverage."""
    text = prompts.text("front_desk")

    assert re.search(r"travell?er|\bpersons?\b", text, re.IGNORECASE) is None
    assert re.search(r"budget [0-9]|budget's\sposition", text, re.IGNORECASE) is None
