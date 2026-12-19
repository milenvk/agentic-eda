"""The sentences of the tools' refusals (design 06, Why a call passed nothing on): each a named
template of one module, `sentences.py`, declaring its slots.

- a template whose fields are not exactly its declared slots, or whose name is taken, raises
  where it is constructed;
- a template is filled from typed values alone, each slot once, and the filling holds the
  sentence, the values and the text;
- a refusal takes a filled sentence, and a plain string given to one raises;
- every sentence standing before the operations of a change keeps its words (the golden table
  below), but the nine written anew, each for a rule of the business or of the tools; every
  sentence waiting for its words holds its placeholder (the set below); and every other
  sentence and fragment holds its words; each uses each of its declared slots;
- every new or changed description of the operations' and entries' fields holds its words, but
  those waiting for their words, and every description waiting for its words holds its
  placeholder (the set below); the field saying whether the customer asked that some journeys
  be one booking has one description on its three entries;
- the descriptions of `list_customer_trips`, `get_trip` and `change_trip`, and of each parameter
  of `change_trip`, hold their words;
- each rule held by a tool's description stands, by its anchor, exactly once in that tool's
  definition as sent (the descriptions' table below);
- no description of how journeys make flights items states the limit or the first count past
  it, by its digits or its word;
- no sentence or fragment but those waiting for their words, and no description of any tool but
  those waiting for their words, holds a placeholder, in the form of a sentence (its name, a
  colon, and its slots) or in the form of a description (`placeholder: ` and a path);
- a turn answers every message stored since the last reply, so no description of `change_trip`
  and no `no_change` sentence speaks of one message.
"""

import re
import string
from datetime import date

import pytest
from front_desk import agent, causes, operations, requirements, sentences
from front_desk.sentences import Said, Sentence

# The sentences standing before the operations of a change, each with its words as they stood:
# the tools' own and those of `requirements.py`, moved to the module unchanged. Nine sentences
# standing are written anew, each for a rule of the business or of the tools, and so are not
# here: `writer_not_a_party` (`written_by` is required in a change), `limit_without_end` (a
# budget replaced states both ends), `not_a_trip_reference` and `not_a_proposal_reference` (a
# sentence holds no example), `contract_error` (a call refused may leave an earlier call's
# request standing, so the sentence speaks of this call alone), `no_such_party.name` (get_trip
# names a party by its number), `party_named_twice.name` (a stay's own dates name each party
# once too), and `told_after_messages.proposals` and `told_after_messages.suggestions` (a call
# made all the same is refused, and the sentence gives the mend: ask which proposal or list is
# meant, naming each).
GOLDEN = {
    "no_such_trip": "No trip of this customer has the reference {reference}.",
    "read_timed_out": "TripsView did not answer in time. Try again, or tell the customer.",
    "read_failed": "TripsView could not read the trip now. Try again, or tell the customer.",
    "no_such_proposal": "No proposal of this customer has the reference {reference}.",
    "no_such_option": "Proposal {proposal} has no option {rank}: its options are {ranks}.",
    "no_suggestion": "Trip {reference} holds no suggestion to take.",
    "no_such_suggestion": "No suggestion {number}: the suggestions of trip {reference} are "
    "numbered 1 to {count}.",
    "no_origin": "The call holds no origin, so nothing was passed on: ask the customer which "
    "city the trip starts from.",
    "budget_not_above_zero": "The budget is not above zero: ask the customer for it in US dollars.",
    "name_taken.new": "Two parties of the call have one name, {name!r}: give each party a name "
    "of its own, since an item names its parties by their names.",
    "count_below_zero.infants": "infants_held of {name!r} is a count, 0 for none.",
    "count_below_zero.journey": "{field} of the journey {origin} to {destination} on {date} "
    "counts days, 0 for none.",
}

# The lines of the record of what was sent (`shown.py`).
SHOWN_LINES = (
    "shown.new_trip",
    "shown.change",
    "shown.party",
    "shown.children",
    "shown.children.none",
    "shown.infants_held",
    "shown.infants_held.none",
    "shown.item",
    "shown.days.one",
    "shown.days.many",
    "shown.journey_window",
    "shown.check_in_window",
    "shown.check_out_window",
    "shown.own_dates",
    "shown.own_dates.none",
    "shown.at_check_in",
    "shown.at_check_out",
    "shown.rooms",
    "shown.rooms.none",
    "shown.rooms.arranged",
    "shown.budget",
    "shown.at_most",
    "shown.at_least",
    "shown.end",
    "shown.end.none",
    "shown.firm",
    "shown.not_firm",
    "shown.cut_at_limit",
    "shown.coverage_followed",
    "shown.wishes_passed_on",
    "shown.wishes_withdrawn",
    "shown.reopens",
    "shown.planned_again",
    "shown.added",
    "shown.replaced",
    "shown.removed",
    "shown.parties",
    "shown.party_named",
    "shown.replaced.party",
    "shown.replaced.flights",
    "shown.replaced.stay",
    "shown.replaced.budget",
    "shown.leg",
    "shown.journey",
    "shown.journey.no_window",
    "shown.changed",
    "shown.journey_changed",
    "shown.name_was",
    "shown.field.adults",
    "shown.field.children",
    "shown.field.infants_held",
    "shown.field.parties",
    "shown.field.journeys",
    "shown.field.own_dates",
    "shown.field.city",
    "shown.field.check_in",
    "shown.field.check_out",
    "shown.field.check_in_days_before",
    "shown.field.check_in_days_after",
    "shown.field.check_out_days_before",
    "shown.field.check_out_days_after",
    "shown.field.rooms",
    "shown.field.currency",
    "shown.field.at_most",
    "shown.field.at_least",
    "shown.field.origin",
    "shown.field.destination",
    "shown.field.departure_date",
    "shown.field.days_before",
    "shown.field.days_after",
)

# The sentences waiting for their words, each holding its placeholder: none.
WAITING: set[str] = set()

# The descriptions waiting for their words, each by the path in its placeholder: none.
WAITING_DESCRIPTIONS: set[str] = set()

# Every sentence and fragment named by the tables of the refusals and of the fragments.
NAMED = {
    *GOLDEN,
    "not_a_trip_reference",
    "not_a_proposal_reference",
    "contract_error",
    "told_after_messages.proposals",
    "told_after_messages.suggestions",
    "no_such_party.name",
    "party_named_twice.name",
    "operation_not_one.two_verbs",
    "operation_not_one.no_verb",
    "operation_not_one.two_kinds",
    "operation_not_one.no_kind",
    "change_widened",
    "trip_not_read",
    "trip_changed_since_read",
    "part_named_twice",
    "no_such_party.number",
    "no_such_party.number_none",
    "not_that_kind",
    "no_such_item",
    "no_items_named",
    "budget_in_force",
    "no_such_budget",
    "no_such_wish.some",
    "no_such_wish.none",
    "count_below_zero.stay",
    "name_taken.change",
    "date_before_today",
    "no_such_party.added",
    "party_named_twice.number",
    "no_such_party.own_dates_number",
    "no_such_party.own_dates_name",
    "item_names_removed_party",
    "party_on_no_item",
    "budget_names_absent_item",
    "budget_covers_nothing",
    "limit_without_end",
    "writer_not_a_party",
    "no_change",
    "journeys_grouped_wrong.place",
    "journeys_grouped_wrong.twice",
    "journeys_grouped_wrong.empty",
    "journeys_grouped_wrong.parties",
    "journeys_grouped_wrong.stated_twice",
    "journeys_grouped_wrong.budget",
    "stay_window_at_tied_end",
    *WAITING,
    "part.party",
    "part.flights",
    "part.stay",
    "part.wish",
    "part.budget",
    *(
        f"added.{kind}.{count}"
        for kind in ("party", "flights", "stay", "budget", "wish")
        for count in ("one", "many")
    ),
    "listed.party",
    "listed.item",
    "listed.operation",
    "journeys_grouped_wrong.limit",
    "journeys_grouped_wrong.limit_change",
    "journeys_grouped_wrong.stated_twice_change",
    "budget_in_force.twice",
    "piece_unknown",
    "piece.rooms",
    "piece.child_age",
    "piece.currency",
    "piece.budget",
    "journeys_grouped_wrong.limit_budget",
    "journeys_grouped_wrong.limit_change_budget",
    "piece.rooms",
    "listed.stay",
    "shown.item",
    "shown.days.one",
    "shown.days.many",
    "shown.journey_window",
    "shown.check_in_window",
    "shown.check_out_window",
    "shown.journey",
    *SHOWN_LINES,
}


@pytest.fixture
def apart(monkeypatch):
    """The module's register copied, so a template made by a test is registered apart."""
    monkeypatch.setattr(sentences, "ALL", dict(sentences.ALL))


# --- a template, constructed


def test_a_template_registers_under_its_name(apart):
    made = Sentence("test.made", ("name",), "Made for {name}.")

    assert sentences.ALL["test.made"] is made


def test_a_field_of_the_text_not_declared_raises(apart):
    with pytest.raises(ValueError):
        Sentence("test.undeclared", ("name",), "{name} and {number}.")


def test_a_declared_slot_left_out_of_the_text_raises(apart):
    with pytest.raises(ValueError):
        Sentence("test.unused", ("name", "number"), "Only {name}.")


def test_a_field_with_no_name_raises(apart):
    with pytest.raises(ValueError):
        Sentence("test.positional", (), "A field {} of no name.")


def test_a_name_taken_raises(apart):
    Sentence("test.once", (), "Once.")

    with pytest.raises(ValueError):
        Sentence("test.once", (), "Twice.")
    with pytest.raises(ValueError):
        Sentence("no_change", (), "Another sentence of a name taken.")


def test_a_slot_declared_twice_raises(apart):
    with pytest.raises(ValueError):
        Sentence("test.twice", ("name", "name"), "{name}.")


def test_a_placeholder_is_the_name_and_the_slots_in_the_order_declared(apart):
    two = Sentence("test.two", ("b", "a"), "{a} then {b}.")
    none = Sentence("test.none", (), "Nothing.")

    assert two.placeholder == "test.two: {b} {a}"
    assert none.placeholder == "test.none:"


# --- a template, filled


def test_a_filling_holds_the_sentence_the_values_and_the_text(apart):
    made = Sentence("test.filled", ("name", "number", "day"), "{name!r}, {number}, {day}.")

    said = made.of(name="Ada", number=2, day=date(2027, 3, 1))

    assert said == Said(made, {"name": "Ada", "number": 2, "day": date(2027, 3, 1)},
                        "'Ada', 2, 2027-03-01.")  # fmt: skip


def test_a_slot_missing_or_unknown_raises(apart):
    made = Sentence("test.slots", ("name",), "{name}.")

    with pytest.raises(TypeError):
        made.of()
    with pytest.raises(TypeError):
        made.of(name="Ada", number=1)


@pytest.mark.parametrize("value", [None, True, ["a"], {"a": 1}, 1.5])
def test_a_value_of_no_type_of_a_slot_raises(apart, value):
    made = Sentence("test.typed", ("value",), "{value}.")

    with pytest.raises(TypeError):
        made.of(value=value)


def test_a_fragment_fills_a_slot_with_its_text(apart):
    part = Sentence("test.part", ("number",), "part {number}")
    whole = Sentence("test.whole", ("part",), "Named: {part}.")

    said = whole.of(part=part.of(number=3))

    assert said.text == "Named: part 3."


# --- a refusal takes a filled sentence


def test_a_refusal_answers_with_the_cause_and_the_text():
    said = sentences.ALL["no_such_trip"].of(reference="ABC234")

    assert causes.refusal("no_such_trip", said) == {
        "cause": "no_such_trip",
        "error": "No trip of this customer has the reference ABC234.",
    }


def test_refused_holds_the_cause_and_the_filled_sentence():
    said = sentences.ALL["no_change"].of()

    refused = requirements.Refused("no_change", said)

    assert (refused.cause, refused.said, str(refused)) == ("no_change", said, said.text)


def test_a_refusal_given_a_plain_string_raises():
    with pytest.raises(TypeError):
        causes.refusal("no_change", "A sentence composed where the call is refused.")
    with pytest.raises(TypeError):
        requirements.Refused("no_change", "A sentence composed where the call is refused.")


def test_a_cause_outside_the_enumeration_raises_with_a_filled_sentence():
    said = sentences.ALL["no_change"].of()

    with pytest.raises(ValueError):
        causes.refusal("no_such_thing", said)
    with pytest.raises(ValueError):
        requirements.Refused("schema_refused", said)


# --- the sentences of the module


def test_the_module_holds_every_sentence_and_fragment_named_and_no_other():
    assert set(sentences.ALL) == NAMED


@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_a_sentence_standing_keeps_its_words(name):
    assert sentences.ALL[name].text == GOLDEN[name]


def waiting(text: str) -> bool:
    """Whether a text holds a placeholder, in the form of a description or of a sentence."""
    return "placeholder:" in text or any(
        sentence.placeholder in text for sentence in sentences.ALL.values()
    )


def unwaited(text: str) -> str:
    """A text less the placeholders of the descriptions waiting for their words."""
    for path in WAITING_DESCRIPTIONS:
        text = text.replace(f"placeholder: {path}", "")
    return text


@pytest.mark.parametrize("name", sorted(WAITING))
def test_a_sentence_waiting_for_its_words_holds_its_placeholder(name):
    sentence = sentences.ALL[name]

    assert sentence.text == sentence.placeholder


@pytest.mark.parametrize("name", sorted(NAMED - set(GOLDEN) - WAITING))
def test_every_other_sentence_holds_its_words(name):
    sentence = sentences.ALL[name]

    assert sentence.text.strip() and not waiting(sentence.text)


@pytest.mark.parametrize("name", sorted(NAMED))
def test_every_sentence_uses_each_slot_it_declares_and_no_other(name):
    sentence = sentences.ALL[name]
    fields = [field for _, field, _, _ in string.Formatter().parse(sentence.text) if field]

    assert sorted(set(fields)) == sorted(sentence.slots)


def test_every_template_of_the_module_is_registered_under_its_own_name():
    for name, sentence in sentences.ALL.items():
        assert sentence.name == name


# --- the descriptions written anew


def descriptions_of(model) -> dict[str, str]:
    """The description of each field of a model, and of the model itself, by its path."""
    found = {model.__name__: model.model_json_schema().get("description")}
    for field, info in model.model_fields.items():
        found[f"{model.__name__}.{info.alias or field}"] = info.description
    return found


OPERATIONS = [
    operations.Operation,
    operations.Add,
    operations.Replace,
    operations.Remove,
    operations.PartyReplaced,
    operations.FlightsReplaced,
    operations.StayReplaced,
    operations.BudgetReplaced,
    operations.ItemsBudgetReplaced,
]


@pytest.mark.parametrize("model", OPERATIONS, ids=lambda model: model.__name__)
def test_each_description_of_an_operation_holds_its_words(model):
    for path, description in descriptions_of(model).items():
        assert description and description.strip(), path
        assert not waiting(unwaited(description)), path


def test_the_one_booking_field_has_one_description_on_its_three_entries():
    """A group of `bought_together`, a flights addition and a flights replacement each state
    whether the customer asked that their journeys be one booking: one field, one meaning."""
    entries = (requirements.FlightsGroup, requirements.FlightsAdded, operations.FlightsReplaced)
    fields = [entry.model_fields["one_booking"] for entry in entries]

    assert {field.annotation for field in fields} == {bool}
    assert all(field.is_required() for field in fields)
    assert {field.description for field in fields} == {requirements.ONE_BOOKING}
    assert "one_booking" not in requirements.FlightsWhole.model_fields


@pytest.mark.parametrize(
    "path, description",
    [
        ("FlightsAdded.parties", requirements.FlightsAdded.model_fields["parties"].description),
        (
            "FlightsAdded.parties_added",
            requirements.FlightsAdded.model_fields["parties_added"].description,
        ),
        ("StayAdded.parties", requirements.StayAdded.model_fields["parties"].description),
        (
            "StayAdded.parties_added",
            requirements.StayAdded.model_fields["parties_added"].description,
        ),
        ("OwnDatesNumbered.party", requirements.OwnDatesNumbered.model_fields["party"].description),
        ("OwnDates", requirements.OwnDates.model_json_schema().get("description")),
        ("OwnDatesNumbered", requirements.OwnDatesNumbered.model_json_schema().get("description")),
        *(
            (f"OwnDates.{field}", requirements.OwnDates.model_fields[field].description)
            for field in ("party", "from_date", "to_date")
        ),
        *(
            (f"StayStated.{field}", requirements.StayStated.model_fields[field].description)
            for field in (
                "own_dates",
                "check_in_days_before",
                "check_in_days_after",
                "check_out_days_before",
                "check_out_days_after",
            )
        ),
    ],
)
def test_each_new_description_of_an_entry_holds_its_words(path, description):
    assert description and description.strip()
    assert not waiting(description)


def test_a_whole_twin_keeps_the_descriptions_of_its_entry():
    for twin, entry in [
        (requirements.FlightsWhole, requirements.FlightsAdded),
        (requirements.StayWhole, requirements.StayAdded),
        (requirements.PartyWhole, requirements.PartyStated),
        (requirements.JourneyWhole, requirements.Journey),
        (requirements.LimitWhole, requirements.Limit),
    ]:
        for field, info in twin.model_fields.items():
            assert info.description == entry.model_fields[field].description, (twin, field)


# --- the descriptions of the tools written anew


def tool_of(name: str):
    return agent.tools.tools[name].tool_def


def described(name: str, parameter: str) -> str:
    """A parameter's description, its lines joined as the model reads them."""
    return " ".join(tool_of(name).parameters_json_schema["properties"][parameter]["description"]
                    .split())  # fmt: skip


@pytest.mark.parametrize("name", ["list_customer_trips", "get_trip", "change_trip"])
def test_each_tool_described_by_the_writer_whole_holds_its_words(name):
    description = unwaited(tool_of(name).description)

    assert description and description.strip() and not waiting(description)


@pytest.mark.parametrize("parameter", ["trip_reference", "reason", "operations", "written_by"])
def test_each_parameter_of_change_trip_holds_its_words(parameter):
    description = described("change_trip", parameter)

    assert description and not waiting(description)


def descriptions_in(schema) -> list[str]:
    """Every description of a JSON schema, its definitions' and its nested fields' included."""
    if isinstance(schema, dict):
        own = [schema["description"]] if isinstance(schema.get("description"), str) else []
        return own + [found for value in schema.values() for found in descriptions_in(value)]
    if isinstance(schema, list):
        return [found for value in schema for found in descriptions_in(value)]
    return []


def tool_texts(name: str) -> list[str]:
    """A tool's description and every description of its parameters, as the model reads them."""
    tool = tool_of(name)
    texts = [tool.description or "", *descriptions_in(tool.parameters_json_schema)]
    return [" ".join(text.split()) for text in texts]


@pytest.mark.parametrize("name", sorted(agent.tools.tools))
def test_no_description_of_a_tool_holds_a_placeholder_but_those_waiting(name):
    assert [text for text in tool_texts(name) if waiting(unwaited(text))] == []


# The descriptions of how journeys make flights items, each by its path: a tool, a tool's
# parameter, an entry, or an entry's field.
GROUPING = [
    "request_trip.journeys",
    "request_trip.bought_together",
    "change_trip",
    "JourneyStated",
    "JourneyStated.parties",
    "FlightsGroup",
    "FlightsGroup.journeys",
    "FlightsGroup.budget",
    "FlightsStated.journeys",
]


def descriptions_by_path(paths) -> dict[str, str]:
    """The description of each path given, as the model reads it."""
    entries = {}
    models = (
        requirements.JourneyStated,
        requirements.FlightsGroup,
        requirements.FlightsStated,
        requirements.StayStated,
        requirements.PartyStated,
        requirements.Limit,
    )
    for model in models:
        entries.update(descriptions_of(model))
    found = {
        "request_trip": " ".join(tool_of("request_trip").description.split()),
        "request_trip.answer": " ".join(tool_of("request_trip").description.split()),
        "change_trip.answer": " ".join(tool_of("change_trip").description.split()),
        "request_trip.journeys": described("request_trip", "journeys"),
        "request_trip.bought_together": described("request_trip", "bought_together"),
        "request_trip.stays": described("request_trip", "stays"),
        "request_trip.budgets": described("request_trip", "budgets"),
        "change_trip": " ".join(tool_of("change_trip").description.split()),
        "one_booking": requirements.ONE_BOOKING,
    }
    return {path: found.get(path, entries.get(path)) for path in paths}


@pytest.mark.parametrize("path", sorted(WAITING_DESCRIPTIONS))
def test_a_description_waiting_for_its_words_holds_its_placeholder(path):
    assert f"placeholder: {path}" in descriptions_by_path(WAITING_DESCRIPTIONS)[path]


@pytest.mark.parametrize("path", GROUPING)
def test_no_description_of_the_grouping_states_the_limit_or_the_first_count_past_it(path):
    """The limit is the planning contract's, read by code at each call: a description stating it,
    or the first count past it, by its digits or its word, would part from the contract."""
    found = re.search(r"\b(5|five|6|six)\b", descriptions_by_path(GROUPING)[path], re.IGNORECASE)

    assert found is None


def test_change_trip_and_its_no_change_sentence_speak_of_the_messages_the_turn_answers():
    """A turn answers every message stored since the last reply together (design 06, `FrontDesk`,
    What a model turn answers and reads), so no description of `change_trip` and no `no_change`
    sentence speaks of one message."""
    one = ("the customer's message", "this message", "the message you answer")
    texts = [*tool_texts("change_trip"), sentences.ALL["no_change"].text]

    assert [(text, words) for text in texts for words in one if words in text] == []


# Each rule held by a tool's description: its name, the tool, and an anchor from its deciding
# clause, standing once in the tool's definition as sent. A rewording changes an anchor only where
# it changes the deciding clause.
DESCRIBED = [
    (
        "choice_after_plans_read",
        "propose_selection",
        "A choice resting on what planning found for the trip is set only after get_trip with",
    ),
    (
        "highest_firm",
        "change_trip",
        "a highest total is true, a bare amount included, unless a hedge softens it",
    ),
    (
        "lowest_liking",
        "change_trip",
        "A lowest total is false, since a good option is rarely refused for costing",
    ),
    (
        "faq_lookup",
        "lookup_agency_faq",
        "never your own knowledge, so answer a question on them from the entry returned",
    ),
    (
        "faq_no_entry",
        "lookup_agency_faq",
        "with no entry is the support desk's: say that you cannot answer it here",
    ),
    (
        "earlier_messages",
        "read_earlier_messages",
        "shown are read by this tool alone, so call it when the customer refers to something said",
    ),
    ("inspiration", "request_inspiration", "mind: such ideas are that desk's work"),
    (
        "inspiration_pieces",
        "request_inspiration",
        "budget, and neither is guessed: ask the customer for whichever is not given",
    ),
    ("support", "request_support", "Ask the support desk for the help it alone gives"),
    (
        "new_trip_pieces",
        "request_trip",
        "plans the trip from these pieces alone, so each is known before the trip is passed on",
    ),
    (
        "one_request_trip",
        "request_trip",
        "Open a new trip, stated whole in one call, so that the booking desk opens it once",
    ),
    (
        "party_and_item_apart",
        "request_trip",
        "journey made by several parties, booked apart or together, is stated once, naming",
    ),
    (
        "customers_grouping",
        "request_trip",
        "Which flights are bought together is the customer's where their words",
    ),
    (
        "shared_journey_not_regrouped",
        "request_trip",
        "parties alone: flights of one party are never bought with flights shared with",
    ),
    (
        "stay_end_own_window",
        "request_trip",
        "Only an end tied to no journey takes a window of its own,",
    ),
    ("new_budget_whole_trip", "request_trip", "naming no object covers the whole trip"),
    (
        "flights_budget_once",
        "request_trip",
        "every flight of the trip is the flights' budget, stated here once",
    ),
    (
        "wishes_as_said",
        "request_trip",
        "customer's own words, so a rewording would lose or add a wish",
    ),
    (
        "structure_no_wish",
        "request_trip",
        "(who comes, dates, rooms, budgets) are no wish: they go in fields of their own",
    ),
    (
        "regroup_with_budget",
        "change_trip",
        "the same call leaves every budget's items whole, so one call may remove a budget on items",
    ),
    ("one_call_a_trip", "change_trip", "Every part changing for one trip goes in one call"),
    (
        "still_staged_sent",
        "change_trip",
        "passed on, so tell it as passed on, never that nothing was sent",
    ),
    (
        "three_verbs",
        "change_trip",
        "add a part the trip does not hold, replace a part it holds, stated whole, or",
    ),
    (
        "copied_from_read",
        "change_trip",
        "so every field not asked to change is copied from this turn's get_trip",
    ),
    ("part_keeps_number", "change_trip", "A part's number carries its wishes and budgets"),
    (
        "other_kind_remove_add",
        "change_trip",
        "or a budget moving to another coverage, is another part",
    ),
    (
        "party_gains_and_loses",
        "change_trip",
        "A party gains or loses people by its replacement, stated as they",
    ),
    (
        "party_change_restates_no_item",
        "change_trip",
        "items name parties by number, so renaming a party or changing its",
    ),
    (
        "wish_removed_by_id",
        "change_trip",
        "A wish taken back whole is removed, and a wish changed or",
    ),
    (
        "why_an_item_matters",
        "change_trip",
        "is bought as one: the agency compares its ways of buying, one ticket for all of its",
    ),
    (
        "item_planned_as_one",
        "change_trip",
        "of its journeys replaces the item, stated whole, and each of its journeys is planned",
    ),
    (
        "journeys_added_own_item",
        "change_trip",
        "keep their options unless the customer asks to buy new journeys with them",
    ),
    (
        "same_parties_one_item",
        "change_trip",
        "go in one addition, so that they can be sold on one ticket at one price",
    ),
    (
        "other_parties_own_item",
        "change_trip",
        "journey made by other parties goes in an addition of theirs",
    ),
    (
        "journey_date_moves_stay",
        "change_trip",
        "each end tied to it, by that stay's replacement in the same call, unless the words",
    ),
    (
        "written_by_stated",
        "change_trip",
        "so that the booking desk records which party wrote the change",
    ),
    (
        "two_steps",
        "propose_selection",
        "restating the option beside your words, and the choice passes on only with the customer's",
    ),
    (
        "propose_selection",
        "propose_selection",
        "Set the option the customer chose as the choice awaiting a yes",
    ),
    (
        "tradeoff_chosen_alike",
        "propose_selection",
        "choice and never block it, so an option trading something away is chosen like any other",
    ),
    (
        "confirm_when_confirmed",
        "confirm_selection",
        "Send the choice awaiting a yes on to the booking desk when the messages you answer, read",
    ),
    (
        "decision_is_yes",
        "confirm_selection",
        "together, confirm it: only their yes to that choice does",
    ),
    (
        "confirm_outcome",
        "confirm_selection",
        "Otherwise nothing is sent, and the answer's `outcome` says why, naming the next step",
    ),
    (
        "take_suggestion",
        "take_suggestion",
        "customer takes it as it was offered: a change of the trip of its own",
    ),
]


@pytest.mark.parametrize(
    ("tool", "anchor"),
    [(tool, anchor) for _, tool, anchor in DESCRIBED],
    ids=[name for name, _, _ in DESCRIBED],
)
def test_each_rule_of_a_description_stands_once_in_its_tools_definition_as_sent(tool, anchor):
    assert " ".join(tool_texts(tool)).count(" ".join(anchor.split())) == 1


def test_every_rule_of_a_description_has_one_name():
    names = [name for name, _, _ in DESCRIBED]

    assert len(set(names)) == len(names)
