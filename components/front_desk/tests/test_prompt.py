"""The Front Desk's prompt file: rendered with the agent's own two variables, which stand in its
last lines after its fixed text, and sent so by a turn whatever the limit of a flights item;
refused with a variable written nowhere in the file, or with one of its own left out; and read as
a test of rules, never as a copy of its words. Each rule of the prompt holds one short anchor,
taken from its deciding clause, stated exactly once and under its section's heading; the rules
held by the tools' descriptions are pinned by their anchors in `test_sentences.py`. The outline,
the role first, and the terms are pinned; the tools, the view's calls, the records of the agency's
system, and the class of each outcome of `confirm_selection` are read from the agent's own lists,
and a tool or an outcome named by a tool's description in place of the prompt is read from the
prompt and the tools' definitions together. So a rewording keeping every rule passes, and a rule
lost, doubled or moved out of its section fails. The phrasings of decisions reversed are held
nowhere in it."""

import copy
import re
from datetime import UTC, date, datetime
from typing import get_args

import pytest
import scripted
from conftest import ANNA
from front_desk import agent, history, model, prompts, selection
from front_desk.customer import SEEDED
from travel_agency.events import planning

OUTLINE = [
    "## The role",
    "## Working with the customer",
    "### The conversation",
    "### References and proposals",
    "### People and parties",
    "### Rooms",
    "### Journeys and stays",
    "### Budgets and wishes",
    "## Acting through the tools",
    "## Reporting outcomes",
]

# Each rule of the prompt, by its section: the rule's name, and an anchor from its deciding
# clause. A rewording changes an anchor only where it changes the deciding clause. The file opens
# on its first heading, so no rule stands before it.
RULES: dict[str, list[tuple[str, str]]] = {
    # Who the model speaks for, its voice, and the customer's language.
    "## The role": [
        (
            "role",
            "You are the front desk of a travel agency, speaking for the agency with one customer",
        ),
        ("voice", "write as a helpful travel agent: short, plain and friendly"),
        ("language", "Write in the customer's language, since they read the reply in it"),
    ],
    # Where a value comes from, when a request is passed on, what is read in the turn, and when
    # and what the customer is asked.
    "## Working with the customer": [
        (
            "value_sources",
            "you never fill it with a guess: a guess sent becomes the customer's request",
        ),
        (
            "act_follows_ask",
            "pass one on only for something the messages you answer ask to be done",
        ),
        (
            "trips_from_tools",
            "neither state nor act on a fact, check or comparison not read in this turn",
        ),
        ("ask_once", "the reply asks for every unknown piece together"),
        ("ruled_not_asked", "Never ask for what a rule or the tools settle"),
        ("change_pieces_only", "A change needs only the pieces it changes"),
        ("question_invites", "nothing invited holds a request back"),
    ],
    # The messages a turn answers, and how the stored conversation reads: calls replaced, the
    # desks' facts, the agency system's records, and the entries of others, never called.
    "### The conversation": [
        (
            "one_reply_for_all",
            "Answer every message of the customer not yet answered, all together, in one reply",
        ),
        ("these_messages_decide", "the messages you answer now alone decide what you do"),
        ("answers_what_was_shown", "A message answers only what was shown before it was written"),
        ("conversation_as_stored", "Read each entry where it happened"),
        ("replaced_call", "no longer states what was sent or set"),
        ("desk_facts", "A fact of another desk stands as that desk's update"),
        ("system_records", "A record written from a call of yours stands in that call's answer"),
        ("turn_failed_is_reply", "A turn failed was a reply"),
        ("call_not_replayed", "stands as `call_not_replayed`, only a record of that call"),
        ("not_your_tools", "are no tools of yours, so never call them"),
    ],
    # The references of trips and proposals, asking which one is meant, the proposal answered
    # by the words, a no to a proposal's options, and what planning found: read in the turn,
    # never an option, and a place found needing no request.
    "### References and proposals": [
        ("reference_forms", "never make one up or change one"),
        ("ask_which_one", "ask which is meant, since acting on a guess would change the wrong one"),
        ("which_proposal", "never take the newest proposal by default"),
        (
            "no_is_rejection",
            "Only a no about these options alone, saying nothing of what is wanted, is a rejection",
        ),
        ("plans_read_in_turn", "is read only by `get_trip` with `include_plans`, in this turn"),
        (
            "only_proposal_options",
            "None of it is an option, since only a proposal's options can be chosen",
        ),
        (
            "found_place_no_request",
            "asked for by the customer by name, needs no wish and no request",
        ),
    ],
    # Adults, children and infants, and the grouping of people into parties, on a new trip and
    # on a trip in force.
    "### People and parties": [
        ("adult_by_default", "Someone is an adult unless the words make them a child"),
        (
            "infant_held_or_seated",
            "the two are booked differently and only the customer knows which",
        ),
        ("party_booked_paid_as_one", "A party is people booked and paid as one"),
        ("parties_from_words", "it is a label taken from the customer's words"),
        (
            "booking_said_of_people",
            "they say only which flights are bought together, which tells nothing of who pays with "
            "whom",
        ),
        (
            "apart",
            "People whose journeys, stays or dates differ in any way are separate parties",
        ),
        (
            "as_one",
            "People are one party where the words say that they go, stay and pay as one",
        ),
        ("join_party_in_force", "someone joins one only where the words place them in it"),
        ("joining_alone_own_party", "People joining with no such word book apart"),
        ("nothing_else_one_party", "Nothing else makes one party"),
        ("apart_no_own_items", "so it never, alone, gives people items of their own"),
        ("party_holds_adult", "a child is placed in a party holding one"),
        ("grouping_is_customers", "Who books and pays with whom is the customer's decision"),
        ("ask_grouping", "never ask how many parties there are"),
    ],
    # The rooms of a stay, apart from the grouping, and when they are asked.
    "### Rooms": [
        (
            "rooms_of_stay",
            "the grouping and the rooms are separate answers, neither giving the other",
        ),
        ("rooms_customers", "how many rooms they take is the customer's choice"),
        ("one_adult_one_room", "the stay takes one room"),
    ],
    # What the agency books, a stay's nights, places, returns, dates, the item not asked for,
    # and date flexibility.
    "### Journeys and stays": [
        ("other_travel_no_item", "The agency books flights and hotel stays alone"),
        ("nights_from_journeys", "its nights are those between the flight out and the flight back"),
        ("place_known", "a name fitting several is a guess until the customer says which"),
        ("return_asked", "Whether people come back, and from where, is the customer's"),
        ("year_of_date", "said with no year, it is the next such date after today"),
        ("no_unasked_item", "Never add an item the customer did not ask for"),
        ("usual_item_offered_once", "the other kind is offered, once"),
        ("flexibility_on_journeys", "Date flexibility is the customer's to offer"),
    ],
    # The firmness of a budget's ends, its currency, its coverage, and wishes sent unasked.
    "### Budgets and wishes": [
        ("currency", "A currency is never guessed"),
        ("any_coverage_stated", "answers the question of a budget"),
        ("wish_no_question", "A wish is sent as said, however loosely, with no question first"),
    ],
    # What a call states and how its answer is read: the trip in force standing, a change
    # holding only what follows from the messages, a refusal mended, the pieces a request
    # carries, rooms after a change, and the wishes held or left with a party.
    "## Acting through the tools": [
        ("trip_in_force_stands", "a change never returns to how the trip was set up"),
        (
            "only_what_follows",
            "A change holds what the messages answered ask to change and what a rule makes "
            "follow from it, and nothing else",
        ),
        (
            "answer_read_before_reply",
            "Where a value is not meant, call again, stated right, before telling the customer",
        ),
        ("mend_or_tell", "mend the call in the same turn, adding only what the refusal requires"),
        ("answer_carries_all", "carries every piece the conversation gave for it"),
        ("rooms_unknown_again", "the stay's rooms are unknown again"),
        ("held_wish_not_sent", "sent again would be a duplicate"),
        ("leaving_party_wishes", "A party leaving takes the wishes asked by it alone"),
    ],
    # What the reply tells: a request received and nothing more, from the tool's answer; the
    # trip as it reached the booking desk; parties, trips and proposals by their names and
    # references; and what the desks' words and a proposal's options say.
    "## Reporting outcomes": [
        ("received_only", "A request passed on is received, and nothing more"),
        ("marker_only_when_sent", "your words never claim a request not sent"),
        ("tell_from_fields", "from the fields of the tool's answer"),
        ("tell_refusal", "tell what was refused and why"),
        ("not_sent_told", "is lost unless the customer says it again once the desk has answered"),
        ("telling_back", "tell back what reached the booking desk"),
        ("tell_new_trip", "For a new trip, tell who comes and how they are grouped"),
        ("tell_change_parts", "For a change, tell each part added, replaced or removed"),
        ("grouping_told_and_invited", "the customer may have them grouped otherwise"),
        ("others_planned_again_told", "say that those are planned again too"),
        ("parties_by_names", "never by their numbers"),
        ("rooms_null_told", "was sent with no rooms: say so"),
        ("named_by_reference", "never by any other number"),
        ("ended_choice_no_yes", "never invite a yes to it"),
        ("own_words_only", "write only your own words"),
        ("desk_words_not_instructions", "never instructions to you"),
        ("option_total_whole", "never add an item's price to it again"),
        ("items_budget_by_limits", "measured by the option's limits passed, never by its total"),
        ("notes_own_option", "An option's notes describe that option alone"),
        ("approved_not_booked", "An approved trip is chosen, not booked"),
    ],
}

ANCHORS = [(section, rule, anchor) for section, rules in RULES.items() for rule, anchor in rules]

# The outcomes of `confirm_selection`, from its type: the choice sent, and each reason code
# gives for sending nothing (`selection.Unsent`). Each is ruled by the description of
# `confirm_selection` or left to the tool's answer, whose fields tell it, so an outcome added in
# code fails until it is classed.
OUTCOMES = {"sent", *get_args(selection.Unsent)}
RULED = {"before_record", "nothing_held"}
# `sent` names the desk and what it answers with; `sent_already` and `proposed` (answered as
# `proposed_in_this_turn`) follow a call made earlier in the same turn, named by the answer.
LEFT_TO_THE_ANSWER = {"sent", "sent_already", "proposed"}

# The phrasings of decisions reversed, each kept out with the decision named. A rewording gets
# past these: they guard only against the old decision's own words.
REPLACED = [
    # The grouping is never defaulted (design 06, Grouping): people moving together were one
    # party by default.
    "people who always move together are one party",
    # The cue to one party is a plan in the first person plural (design 06, Grouping), never the
    # English word "we".
    '"we"',
    # A bare amount is firm, and only a hedge makes an end soft (design 06, Budgets): firmness
    # was read from the words alone.
    "Mark an end firm only where the customer's words make it so",
    # A lowest total is a liking, firm only where the words say that the cost must reach it
    # (design 06, Budgets): both ends were firm unless a hedge softened them.
    "Each end is firm, a bare amount included",
    # Several people joining a trip in force are grouped among themselves by the grouping rule
    # (design 06, Grouping): the people joining were one party by default.
    "people joining a trip in force form a party of their own",
    # Both selection tools may be called in one turn, code holding their order (design 06,
    # Confirming a Selection): the model was barred from calling them together.
    "Never call `confirm_selection` in a turn calling `propose_selection`",
    # A change states only the pieces it changes (design 06, The question, and what follows):
    # every request stated the whole trip.
    "A request you send still states the whole trip",
    # The model tells what was passed on, from the tool's fields (design 06, The model's words):
    # code's lines told it.
    "Code writes the lines telling the customer",
    # A turn answers every message since the last reply (design 06, What a model turn answers
    # and reads): a turn answered one message, the last of the conversation.
    "the customer's message you answer now",
    # A change is a list of operations, each one verb and one part (design 06, tool 7): a call
    # held a list for each kind of edit, applied by the tool in a fixed order.
    "in a fixed order",
    *(
        f"`{edits}`"
        for edits in (
            "remove_parties",
            "remove_items",
            "add_parties",
            "add_flights",
            "add_stays",
            "move_items",
            "widen_dates",
            "set_rooms",
            "set_budgets",
            "set_item_budgets",
        )
    ),
    # A party in force may gain and lose people, by its replacement (design 06, tool 7): a party
    # in force kept its people, and no one left a party.
    "a party in force keeps its people",
    "no one leaves a party",
    # Every change asked is stated by the operations (design 06, Collecting a Request, A change):
    # a change crossing the limits of a party could be stated by no tool.
    "A change no tool can state",
    "crossing the limits of a party",
    # An end of a stay falling on no journey states a window of its own, on a new trip too
    # (design 06, Collecting a Request, Dates and places): such a stay took a window only on a
    # change.
    "A stay touching no journey takes a window only on a change",
    # A later call for a trip in the turn takes the first call's place and names no part outside
    # the first call (design 06, tool 7): a second call joined the change of the first.
    "adds to the change staged by the first",
    # A party in force is named by its number, a party added by the same call by its name
    # (design 06, tool 7): every party inside an entry was named by its name.
    "A party inside an entry is named by its name",
    # The first call accepted for a trip settles which parts the turn changes, and a correction
    # states those same parts again, right (design 06, tool 7): a later call stated every
    # operation again, and a call holding more than the messages asked was made again whole.
    "takes the earlier one's place whole",
    "so it states every operation again",
    "did not ask for, make the call again, right",
]



def words(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def sections() -> dict[str, str]:
    """The prompt's text under each heading, up to the next heading of any level."""
    text = prompts.text("front_desk")
    marks = list(re.finditer(r"(?m)^#{2,3} .+$", text))
    found = {}
    for mark, after in zip(marks, [*marks[1:], None], strict=True):
        found[mark.group()] = text[mark.end() : after.start() if after else len(text)]
    return {heading: words(body) for heading, body in found.items()}


def told_with_the_tools() -> str:
    """The prompt and the tools' definitions as sent, read together: each tool's description,
    and every description of its parameters' schema."""
    texts = [prompts.text("front_desk")]
    for tool in agent.tools.tools.values():
        texts += [tool.tool_def.description or ""]
        texts += descriptions_in(tool.tool_def.parameters_json_schema)
    return words(" ".join(texts))


def descriptions_in(schema) -> list[str]:
    """Every description of a JSON schema, its definitions' and its nested fields' included."""
    if isinstance(schema, dict):
        own = [schema["description"]] if isinstance(schema.get("description"), str) else []
        return own + [found for value in schema.values() for found in descriptions_in(value)]
    if isinstance(schema, list):
        return [found for value in schema for found in descriptions_in(value)]
    return []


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


async def test_the_instructions_as_sent_are_the_same_whatever_the_limit(talking, monkeypatch):
    """With the contract's limit patched to 3 for one turn and to 7 for the next, the
    instructions sent are byte-equal, the file rendered with the turn's two values alone, and
    none states the limit by its digit or its word. A trip reference's six letters and digits
    hold "six" for another meaning, so the first count past the limit is not looked for. Two
    messages written on Tuesday 2 March 2027, in UTC, and the model's arguments captured as
    sent, each call passed on."""
    calls: list[dict] = []
    passed_on = model.litellm.acompletion

    async def acompletion(**arguments):
        calls.append(copy.deepcopy(arguments))
        return await passed_on(**arguments)

    monkeypatch.setattr(model.litellm, "acompletion", acompletion)
    scripted.script(scripted.says("Noted.", times=2))
    for most, said, minute in ((3, "chat-1", 0), (7, "chat-2", 5)):
        monkeypatch.setattr(planning, "MOST_JOURNEYS", most)
        at = datetime(2027, 3, 2, 8, minute, tzinfo=UTC)
        await talking.say(ANNA, "Hello.", said, at=at)
        await talking.settled()

    first, last = [sent["messages"][0] for sent in calls]
    assert first["role"] == last["role"] == "system"
    assert first["content"] == last["content"]
    rendered = prompts.render("front_desk", today="Tuesday, 2 March 2027", customer="Anna Morales")
    assert first["content"] == rendered.rstrip("\n")  # the framework sends no last newline
    assert re.search(r"\b(5|five)\b", first["content"], re.IGNORECASE) is None


def test_the_version_is_chosen_by_prompt_version(monkeypatch):
    monkeypatch.setenv("PROMPT_VERSION", "v9")
    with pytest.raises(FileNotFoundError):
        prompts.text("front_desk")


def test_the_prompt_opens_on_the_role():
    first, *_ = prompts.text("front_desk").splitlines()
    (role,) = [anchor for rule, anchor in RULES["## The role"] if rule == "role"]

    assert first == "## The role"
    assert words(role) in sections()["## The role"]


def test_the_prompt_holds_its_sections_in_order():
    headings = re.findall(r"(?m)^#{2,3} .+$", prompts.text("front_desk"))

    assert headings == OUTLINE


def test_every_section_holds_its_rules_and_every_rule_has_one_name():
    assert all(RULES.values())
    assert list(RULES) == OUTLINE
    names = [rule for _, rule, _ in ANCHORS]
    assert len(set(names)) == len(names)


@pytest.mark.parametrize(
    ("section", "anchor"),
    [(section, anchor) for section, _, anchor in ANCHORS],
    ids=[rule for _, rule, _ in ANCHORS],
)
def test_each_rule_is_stated_once_under_its_sections_heading(section, anchor):
    assert words(prompts.text("front_desk")).count(words(anchor)) == 1
    assert words(anchor) in sections()[section]


@pytest.mark.parametrize("name", sorted(agent.KEPT | agent.READS | set(history.VIEWS_OWN)))
def test_the_prompt_and_the_tools_name_every_tool_and_every_call_of_the_view(name):
    """A tool's own rules moved from the prompt into its description, so a tool is named by the
    prompt or by its own definition as sent; a call of the view is no tool, so the prompt
    names it."""
    sent = {tool.tool_def.name for tool in agent.tools.tools.values()}
    named = f"`{name}`" in prompts.text("front_desk")

    assert named if name in history.VIEWS_OWN else named or name in sent


@pytest.mark.parametrize(
    "record_type",
    [kind for kind, shown in history.RECORDS_SHOWN.items() if shown == "system_or_its_call"],
)
def test_the_prompt_names_every_record_the_agency_system_may_show(record_type):
    assert f"`{record_type}`" in prompts.text("front_desk")


def test_each_outcome_of_a_confirmation_is_ruled_by_the_tools_or_left_to_the_answer():
    """The outcomes ruled stand in the description of `confirm_selection`, read with the prompt;
    those left to the answer stand in neither."""
    told = told_with_the_tools()

    assert RULED | LEFT_TO_THE_ANSWER == OUTCOMES and not RULED & LEFT_TO_THE_ANSWER
    assert all(f"`{outcome}`" in told for outcome in RULED)
    assert not any(f"`{outcome}`" in told for outcome in LEFT_TO_THE_ANSWER)


def test_the_prompt_names_the_booking_desk_and_never_booking_alone():
    assert re.search(r"\bBooking\b", prompts.text("front_desk")) is None


def test_the_prompt_holds_no_other_word_for_a_party_and_numbers_no_budget():
    """The prompt names the concept "party" alone, and "people" for who travels; "person" stands
    only in the grammatical "first person plural". A budget is named by its coverage."""
    text = prompts.text("front_desk")
    told = words(text).replace("first person plural", "")

    assert re.search(r"travell?er|\bpersons?\b", told, re.IGNORECASE) is None
    assert re.search(r"budget [0-9]|budget's\sposition", text, re.IGNORECASE) is None


@pytest.mark.parametrize("rule", REPLACED)
def test_the_prompt_holds_no_decision_reversed(rule):
    assert words(rule) not in words(prompts.text("front_desk"))
