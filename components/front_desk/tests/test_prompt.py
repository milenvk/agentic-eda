"""The Front Desk's prompt file: rendered with the agent's own two variables, which stand in its
last lines after its fixed text; refused with a variable written nowhere in the file; holding
the rule on when the model asks, word for word (design 06, Conversational Tools), the rule on
a message told while the customer's message waited, and the rule on what code tells the
customer of the requests passed on, which the model never states."""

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

# The rule on a message told while the customer's message waited, marked so by code.
TOLD_MEANWHILE = """\
A message of the agency marked as told while the customer's message below was waiting came
after the customer wrote it: the customer had not seen it. So a proposal told so was not seen
by the customer, and when the customer's words fit it and an older proposal too, ask which
one is meant."""

# What code tells the customer of the requests passed on, and what the model tells.
CODE_TELLS = """\
## What code tells the customer

When a tool passes a request on, the request is received, and nothing more: no trip is opened,
changed, booked or reserved by it, no ticket is answered, and no idea is found yet. Code writes
the lines telling the customer of each request passed on in this turn, before your reply: the
desk it went to, and for a change, the items and budgets leaving the trip with it, an approved
trip reopened by it, and each part not sent. So never state that anything was passed on, sent,
opened, changed, booked or reserved: what this turn passed on, code tells. Beside that, tell
what the agency's next message will bring, answer the customer's questions, and ask what a
request still needs. A fact told earlier in the conversation may be repeated. When a tool answers with an error, nothing of that call was
passed on: mend the call, or tell the customer what was not sent."""

# The rule on choosing an option: the proposal named by its reference, a question where several
# are live and none is named, and a confirmation only of the selection restated.
CHOOSING = """\
The customer chooses an option in two messages, and only the second passes the choice on.

- When the customer's message chooses an option of a proposal, call `propose_selection` with
  the proposal's reference and the option's rank. Take the reference from the customer's words
  or from the message delivering the proposal. When several proposals are live and the
  customer's words name none, ask which one is meant, and call no tool for the choice. Code
  restates the option to the customer as this turn's reply, in place of yours.
- Call `confirm_selection` only when the customer's message confirms the selection restated in
  the agency's last message. A question, a change, a rejection or "not yet" confirms nothing:
  answer it as such. Another option chosen is a new `propose_selection`. Never call
  `confirm_selection` in a turn calling `propose_selection`.
- When `confirm_selection` answers that nothing was passed on, do as its answer says."""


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


def test_the_prompt_holds_the_rule_on_a_message_told_while_the_customers_waited():
    assert words(TOLD_MEANWHILE) in words(prompts.text("front_desk"))


def test_the_prompt_leaves_telling_the_requests_passed_on_to_code_word_for_word():
    text = words(prompts.text("front_desk"))

    assert words(CODE_TELLS) in text
    assert "A request passed on is only received" not in text
    assert "Say only what this turn's tools did" not in text
    assert "Tell only what" not in text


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
    "Every change asked in one message goes in one `change_trip` call for its trip",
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
    "On a change, it holds the new words of this message alone, never the wishes the trip holds "
    "already; leave it out where the message states none.",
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
