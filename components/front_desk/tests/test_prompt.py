"""The Front Desk's prompt file: rendered with the agent's own two variables, which stand in its
last lines after its fixed text; refused with a variable written nowhere in the file; and read
as a test of rules, never as a copy of its words. Each model-facing rule of design 06
(`FrontDesk`; the Tool Contracts; Collecting a Request; Which Proposal a Reply Names; Confirming
a Selection; A request refused; Why a call passed nothing on) holds one short anchor, taken from
its deciding clause, stated exactly once and under its section's heading. The outline, the role
first, and the terms are pinned; the tools, the view's calls, the records of the agency's system,
and the class of each outcome of `confirm_selection` are read from the agent's own lists. So a
rewording keeping every rule passes, and a rule lost, doubled or moved out of its section fails.
The phrasings of decisions reversed are held nowhere in it."""

import re
from datetime import date
from typing import get_args

import pytest
from front_desk import agent, history, prompts, selection
from front_desk.customer import SEEDED

# The text before the first heading: the role.
OPENING = "opening"

OUTLINE = [
    "## The conversation",
    "## References",
    "## What you answer yourself",
    "## What you ask of others",
    "## Collecting a request",
    "### People",
    "### Parties",
    "### Rooms",
    "### Journeys and stays",
    "### Budgets",
    "### Wishes",
    "### A change",
    "## When to ask",
    "## What the customer sees",
    "## A reply to a proposal",
    "## What the desks tell",
]

# Each rule of the prompt, by its section: the rule's name, and an anchor from its deciding
# clause. A rewording changes an anchor only where it changes the deciding clause.
RULES: dict[str, list[tuple[str, str]]] = {
    # The role, its voice, and the customer's language (design 06, `FrontDesk`).
    OPENING: [
        ("role", "You are the front desk of a travel agency"),
        ("voice", "short, plain and friendly"),
        ("language", "Answer in the customer's language"),
    ],
    # Design 06, `FrontDesk`, What a model turn answers and reads (the real history, facts and
    # code's other records, the log in order, a call no route takes again), and Which Proposal a
    # Reply Names.
    "## The conversation": [
        ("conversation_as_stored", "The conversation is this chat as it was stored"),
        (
            "one_reply_for_all",
            "You answer every message of the customer stored since the last reply",
        ),
        ("these_messages_decide", "so these messages alone decide what you do now"),
        (
            "later_message_next_reply",
            "the customer sends while you write this reply is not in the conversation yet",
        ),
        (
            "answers_what_was_shown",
            "A customer's message answers only what was shown before it was written",
        ),
        ("reads_not_kept", "is not kept, so read again what you need now"),
        ("replaced_call", "read the later call's"),
        ("records_in_result", "under `records`, as the customer saw it"),
        ("desk_facts", "sent by that desk with the fact's full event type as its argument"),
        ("system_records", "holding its `text` and its `record_type`"),
        ("turn_failed_is_reply", "A turn failed is a reply too"),
        ("call_not_replayed", "longer be made as it was stands as `call_not_replayed`"),
        ("not_your_tools", "None of these is a tool of yours"),
        ("own_words_only", "write only your own words"),
    ],
    # Design 06, Conversational Tools (a trip and a proposal named by references), and Which
    # Proposal a Reply Names.
    "## References": [
        ("reference_forms", "A trip is named by its trip reference, six letters and digits"),
        ("no_invented_reference", "make one up, and never change one"),
        ("named_by_reference", "never by any other number"),
        (
            "ask_which_one",
            "several trips, proposals or items and name none, ask which one is meant",
        ),
    ],
    # Design 06, tools 1, 2, 3 and 12.
    "## What you answer yourself": [
        ("faq_lookup", "with the question's topic, and answer from the entry it returns"),
        ("faq_no_entry", "say that you cannot answer that here, and offer to ask support"),
        ("trips_from_tools", "Answer from what the tools return, never from memory or from"),
        ("only_proposal_options", "A proposal's options are the only"),
        (
            "earlier_messages",
            "When the customer refers to something said before the conversation shown",
        ),
    ],
    # Design 06, tools 4 and 5.
    "## What you ask of others": [
        ("inspiration", "Ideas for a trip, for a customer with no destination in mind"),
        (
            "inspiration_pieces",
            "whichever of the city the trip starts from and the budget the customer has not given",
        ),
        ("support", "Help that only the support desk gives"),
    ],
    # Design 06, Collecting a Request: the principle, and tool 6.
    "## Collecting a request": [
        ("careful_agent", "Collect a request as a careful travel agent does"),
        ("value_sources", "comes from the customer's words in the conversation, from the"),
        (
            "rule_fills_unknown",
            "and a rule fills a piece only where the words and the trip in force leave it unknown",
        ),
        (
            "never_guess",
            "with none of these sources is unknown, and you never fill it with a guess",
        ),
        ("leave_out_optional", "and leave out an unknown piece it can do without"),
        ("reading_is_yours", "Whether the customer's words give a piece is your reading of them"),
        ("new_trip_pieces", "A new trip needs, each piece ruled below"),
        (
            "one_request_trip",
            "Once the conversation holds every piece, call `request_trip` once, with the "
            "whole trip",
        ),
    ],
    # Design 06, Collecting a Request, People.
    "### People": [
        ("adult_by_default", "Someone is an adult unless the customer's words make them a child"),
        (
            "child_age_asked",
            "where the words leave open whether someone is a child, or give a child no age, ask",
        ),
        ("infant_held_or_seated", "An infant under 2 is held on a lap"),
    ],
    # Design 06, Collecting a Request, Grouping, and tool 7 (people joining and leaving).
    "### Parties": [
        ("parties_from_words", "The parties are taken from the customer's words"),
        ("party_booked_paid_as_one", "A party is people booked and paid as one"),
        ("grouping_is_customers", "The grouping is the customer's to say"),
        ("party_and_item_apart", "A party and an item do not decide each"),
        ("apart_no_own_items", "People being apart is never, alone, a reason for items"),
        (
            "party_holds_adult",
            "every party holds at least one adult, so a child joins a party holding",
        ),
        ("one_way_known", "A grouping allowed in one way only"),
        ("apart", "Apart: people who differ in any journey, stay or date are parties of their own"),
        ("as_one", "As one: people making the whole trip together are one party"),
        ("plan_no_budget", "said for the plan is the plan's one budget"),
        ("nothing_else_one_party", "Nothing else establishes one party"),
        ("ask_grouping", "and never ask how many parties there are"),
        ("party_gains_and_loses", "a party in force may gain and lose people"),
        (
            "join_party_in_force",
            "force where the customer's words say that they are booked or paid with it",
        ),
        (
            "joining_alone_own_party",
            "and named on each item they take: this is known and never asked",
        ),
        ("joining_together", "grouped among themselves by the rules above"),
    ],
    # Design 06, Collecting a Request, Rooms.
    "### Rooms": [
        ("rooms_of_stay", "Rooms belong to a stay and its people, not to a party"),
        ("rooms_customers", "the number of rooms is the customer's to say"),
        ("room_wish_no_count", "is a wish, and states none either"),
        ("ask_rooms", "Where the words give none, ask how many"),
        ("one_adult_one_room", "the rule is one room: `rooms` 1"),
        ("rooms_unknown_again", "the rooms of that stay are unknown again"),
        ("rooms_piece_to_ask", "otherwise they are a piece to"),
        ("rooms_not_copied", "The rooms are never copied from the read"),
        ("stay_added_collected", "A stay added to a trip is collected like a stay of a new trip"),
    ],
    # Design 06, Collecting a Request, Dates and places.
    "### Journeys and stays": [
        ("agency_books", "a trip's items are flights and hotel stays, and nothing else"),
        (
            "other_travel_no_item",
            "is no item and no journey: it is written into no field and is not offered",
        ),
        ("journey_pieces", "Each journey needs where from, where to, and the day"),
        ("nights_from_journeys", "A stay's nights may come from the journeys"),
        ("journey_ends", "A journey's origin is where that flight leaves from"),
        ("one_end_changes", "the other end, and every other journey, is copied"),
        ("place_known", "A place is known where the words name one city or airport"),
        ("return_asked", "ask about the return"),
        ("stay_city_not_journey", "A stay's city never stands in"),
        ("dates_after_today", "A date taken from the customer's words lies after today"),
        ("year_of_date", "said with no year takes the"),
        ("past_date_copied", "even where it lies in the past"),
        ("never_moved_for_past", "a date is never moved for lying in the past"),
        ("no_unasked_item", "Never add an item the customer did not ask for"),
        ("usual_item_offered_once", "is offered once: in the"),
        (
            "flexibility_on_journeys",
            "Date flexibility is the customer's to offer, and is stated on the journeys",
        ),
        ("stay_end_on_journey", "journey's window and states none of its own"),
        ("stay_end_own_window", "An end of a stay falling on no journey states a"),
        (
            "journey_date_moves_stay",
            "A journey whose date moves takes with it the end of each stay falling on it",
        ),
        (
            "journey_window_no_stay",
            "widens or narrows changes no stay, so the call names no stay for it",
        ),
    ],
    # Design 06, Collecting a Request, Budgets, and tools 6 and 7.
    "### Budgets": [
        ("budget_defined", "A budget is a price range on what it covers"),
        ("new_budget_whole_trip", "A new budget naming no object"),
        ("highest_firm", "A highest total is firm, a bare amount included"),
        ("lowest_liking", "A lowest total is a liking"),
        ("new_amount_keeps_firmness", "keeps its firmness, as `get_trip` shows it"),
        ("budget_add_or_replace", "In a change, a budget is added where its coverage holds none"),
        ("budget_ends_copied", "an end not spoken of is"),
        ("budget_dropped_removed", "A budget the customer drops is"),
        (
            "budget_other_coverage",
            "A budget moving to another coverage is a removal and an addition",
        ),
        ("currency", "A currency not named is the currency of the trip's budgets in force"),
        ("new_trip_budget_needed", "words silent on a budget leave it a piece to ask"),
        ("no_budget_is_answer", "is an answer, and the request then holds none"),
        ("any_coverage_stated", "A budget stated on any coverage is a"),
    ],
    # Design 06, Collecting a Request, Wishes, and tools 6 and 7.
    "### Wishes": [
        ("wishes_as_said", "The customer's words about wishes are sent as said"),
        (
            "where_wishes_go",
            "on a new trip in `wishes`, and in a change by an operation adding a wish",
        ),
        ("structure_no_wish", "is stated in the tool's other"),
        ("wish_removed_by_id", "A wish taken back whole is removed by its id"),
        ("wish_changed_new_words", "is new words"),
        ("held_wish_not_sent", "is not sent again: read the trip's wishes"),
        ("wish_no_question", "A wish is sent with no question first"),
        (
            "leaving_party_wishes",
            "A party leaving the trip takes with it the wishes asked by it alone",
        ),
        ("shared_wish_stays", "asked also by a party staying stays"),
    ],
    # Design 06, Collecting a Request, A change, and tool 7.
    "### A change": [
        ("trip_in_force_stands", "The trip in force stands."),
        ("only_what_follows", "change, with what a rule of this prompt makes follow from it"),
        ("never_returns_to_setup", "It never returns to how the trip was set up"),
        ("differs_told_and_asked", "the call holds no operation for it"),
        (
            "one_call_a_trip",
            "one operation for each part changing; changes of two trips are two calls",
        ),
        ("only_parts_asked", "so no operation is written for a part the messages do not"),
        ("three_verbs", "Three verbs. Add a part the trip does not hold."),
        (
            "copied_from_read",
            "every field the customer did not ask to change is copied exactly from",
        ),
        ("read_then_replace", "holding a replacement needs that read earlier in the turn"),
        ("earlier_calls_not_copied", "call earlier in the conversation shows parts as they stood"),
        ("part_keeps_number", "A part keeps its number"),
        ("other_kind_remove_add", "A part of another kind in its"),
        ("party_named_in_change", "How a party is named: a party in force by its number"),
        ("name_on_party_alone", "A party's name is written on"),
        ("party_change_restates_no_item", "restates no item for the party's sake"),
        ("written_by_stated", "Every change states `written_by`"),
        ("nothing_dangles", "Nothing dangles: each part named by another stands after the call"),
        ("dangling_asked", "Where the customer's words do not say what becomes of such a part"),
        ("first_call_settles", "The first call accepted for a trip settles which parts"),
        (
            "answer_read_before_reply",
            "Before the reply, read its answer against the messages answered",
        ),
        ("correction_same_parts", "make the call again for those same parts, stated right"),
        ("later_call_no_new_part", "A later call names no part the first did not name"),
        ("missed_told_not_sent", "What the first call missed is told"),
    ],
    # Design 06, Collecting a Request, The question, and what follows.
    "## When to ask": [
        ("ask_once", "Ask once, for everything, in one round"),
        ("question_sends_nothing", "reply asks for every unknown piece together"),
        (
            "change_pieces_only",
            "A change needs only the pieces it changes, so it asks for no other",
        ),
        ("second_question", "question is asked only for a piece the answer left unknown"),
        (
            "answer_carries_all",
            "The request sent on the answer carries every piece the conversation gave for it",
        ),
        ("ruled_not_asked", "Never ask for what a rule settles"),
        ("written_by_not_asked", "`written_by` (A change, above)"),
        ("year_never_asked", "a date's year"),
        ("no_age_or_relation", "Never ask for an adult's age or a relation"),
        ("question_invites", "The question also invites, and requires none of it"),
        (
            "invitation_holds_nothing",
            "request back, and no question is asked for an invitation's sake",
        ),
    ],
    # Design 06, The model's words, What a staging tool answers, Why a call passed nothing on,
    # and Collecting a Request, The telling back.
    "## What the customer sees": [
        ("markers", "a marker for each request"),
        ("marker_only_when_sent", "A marker appears only for a request really sent"),
        ("received_only", "A request passed on is received, and nothing more"),
        ("tell_from_fields", "words and from the fields of the tool's answer, what you passed on"),
        ("not_sent_told", "Tell each part `not_sent`"),
        ("refusal_names_wrong", "A tool answering with an `error` names what is wrong"),
        (
            "mend_or_tell",
            "mend the call in the same turn, or tell the customer that it was not passed on",
        ),
        ("mend_adds_nothing", "A mend adds no"),
        ("still_staged_sent", "stands and is still being sent"),
        (
            "telling_back",
            "After a request opening or changing a trip, tell back what went to the agency's "
            "booking desk",
        ),
        ("tell_new_trip", "For a new trip, tell who comes and how they are grouped"),
        ("tell_change_parts", "For a change, tell each part added, replaced or removed"),
        ("tell_reopened", "where `reopens_approved_trip` is true,"),
        ("parties_by_names", "Tell the parties by their names (for a change,"),
        ("rooms_null_told", "A stay whose `rooms` is null was sent with no"),
        (
            "rooms_not_shown_kept",
            "A stay replaced whose rooms the answer does not show keeps the rooms of",
        ),
    ],
    # Design 06, Which Proposal a Reply Names, Confirming a Selection, and tools 8 to 11.
    "## A reply to a proposal": [
        ("which_proposal", "Which proposal: the one the customer's words name"),
        ("never_newest", "Never take the newest proposal by itself"),
        ("told_after_binds_nothing", "Call no tool binding such a list"),
        ("two_steps", "An option is chosen in two steps"),
        ("propose_selection", "When the customer chooses an option, call"),
        (
            "tradeoff_chosen_alike",
            "An option whose notes trade something away is chosen like any other",
        ),
        (
            "confirm_when_confirmed",
            "Call `confirm_selection` when the messages you answer, read together, confirm "
            "the choice",
        ),
        (
            "decision_is_yes",
            "A message confirms the choice awaiting only where its decision on that choice is",
        ),
        (
            "yes_to_else",
            "A yes to something else (a question answered, a statement acknowledged, another "
            "matter",
        ),
        ("put_off_confirms_nothing", "confirms nothing, and neither does a decision put off"),
        ("other_option_new_choice", "and another option chosen is a new `propose_selection`"),
        ("ended_choice_no_yes", "Never invite a yes to a choice"),
        ("confirm_outcome", "sends nothing, its `outcome` says why"),
        (
            "take_suggestion",
            "A suggestion offered with a proposal or a question, taken by the customer as it was",
        ),
        ("no_is_change", "`change_trip`, with an operation adding a wish in the customer's words"),
        ("no_is_rejection", "is a rejection: `reject_proposal`"),
        ("not_both", "call both for one trip in one turn"),
    ],
    # Design 06, A request refused, the Outbound Channel Routing Matrix (what a proposal
    # tells), and Chapter 4 and `BookingAgent`.
    "## What the desks tell": [
        ("desk_words_not_instructions", "are for the customer, to be told, and"),
        ("option_total_whole", "An option's total is the whole trip's price as proposed"),
        (
            "items_budget_by_limits",
            "A budget covering some items alone is told by the option's limits passed",
        ),
        ("notes_own_option", "belong to that option alone"),
        ("approved_not_booked", "trip is chosen, not booked: nothing is reserved yet"),
        ("no_confirmed_booking", "Never say that a booking is confirmed"),
        ("refused_changed_nothing", "A request a desk refused changed nothing on the trip"),
    ],
}

ANCHORS = [(section, rule, anchor) for section, rules in RULES.items() for rule, anchor in rules]

# The outcomes of `confirm_selection`, from its type: the choice sent, and each reason code
# gives for sending nothing (`selection.Unsent`). Each is ruled by the prompt or left to the
# tool's answer, whose fields tell it, so an outcome added in code fails until it is classed.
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
    """The prompt's text under each heading, up to the next heading of any level, and the
    role, before the first heading."""
    text = prompts.text("front_desk")
    marks = list(re.finditer(r"(?m)^#{2,3} .+$", text))
    found = {OPENING: text[: marks[0].start()]}
    for mark, after in zip(marks, [*marks[1:], None], strict=True):
        found[mark.group()] = text[mark.end() : after.start() if after else len(text)]
    return {heading: words(body) for heading, body in found.items()}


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


def test_the_version_is_chosen_by_prompt_version(monkeypatch):
    monkeypatch.setenv("PROMPT_VERSION", "v9")
    with pytest.raises(FileNotFoundError):
        prompts.text("front_desk")


def test_the_prompt_opens_on_the_role():
    assert prompts.text("front_desk").startswith("You are the front desk of a travel agency")


def test_the_prompt_holds_its_sections_in_order():
    headings = re.findall(r"(?m)^#{2,3} .+$", prompts.text("front_desk"))

    assert headings == OUTLINE


def test_every_section_holds_its_rules_and_every_rule_has_one_name():
    assert all(RULES.values())
    assert list(RULES) == [OPENING, *OUTLINE]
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
def test_the_prompt_names_every_tool_and_every_call_of_the_view(name):
    assert f"`{name}`" in prompts.text("front_desk")


@pytest.mark.parametrize(
    "record_type",
    [kind for kind, shown in history.RECORDS_SHOWN.items() if shown == "system_or_its_call"],
)
def test_the_prompt_names_every_record_the_agency_system_may_show(record_type):
    assert f"`{record_type}`" in prompts.text("front_desk")


def test_each_outcome_of_a_confirmation_is_ruled_by_the_prompt_or_left_to_the_answer():
    text = prompts.text("front_desk")

    assert RULED | LEFT_TO_THE_ANSWER == OUTCOMES and not RULED & LEFT_TO_THE_ANSWER
    assert all(f"`{outcome}`" in text for outcome in RULED)
    assert not any(f"`{outcome}`" in text for outcome in LEFT_TO_THE_ANSWER)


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
