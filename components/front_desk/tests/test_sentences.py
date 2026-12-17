"""The sentences of the tools' refusals (design 06, Why a call passed nothing on): each a named
template of one module, `sentences.py`, declaring its slots.

- a template whose fields are not exactly its declared slots, or whose name is taken, raises
  where it is constructed;
- a template is filled from typed values alone, each slot once, and the filling holds the
  sentence, the values and the text;
- a refusal takes a filled sentence, and a plain string given to one raises;
- every sentence standing before the operations of a change keeps its words (the golden table
  below), but the seven written anew, each for a rule of the business or of the tools, and every
  other sentence and fragment holds its words, using each of its declared slots;
- every new or changed description of the operations' and entries' fields holds its words;
- the descriptions of `list_customer_trips`, `get_trip` and `change_trip`, and of each parameter
  of `change_trip`, hold their words; the description of `request_trip`'s `budgets` keeps its
  words but the one sentence naming a later change, and the description of `reject_proposal`
  its words but the one sentence on how a change states the customer's words, each such
  sentence written anew; every other description of the three tools keeps its words;
- no sentence, fragment or description of any tool holds a placeholder, in the form of a
  sentence (its name, a colon, and its slots) or in the form of a description
  (`placeholder: ` and a path);
- a turn answers every message stored since the last reply, so no description of `change_trip`
  and no `no_change` sentence speaks of one message.
"""

import string
from datetime import date

import pytest
from front_desk import agent, causes, operations, requirements, sentences
from front_desk.sentences import Said, Sentence

# The sentences standing before the operations of a change, each with its words as they stood:
# the tools' own and those of `requirements.py`, moved to the module unchanged. Seven sentences
# standing are written anew, each for a rule of the business or of the tools, and so are not
# here: `writer_not_a_party` (`written_by` is required in a change), `limit_without_end` (a
# budget replaced states both ends), `not_a_trip_reference` and `not_a_proposal_reference` (a
# sentence holds no example), `contract_error` (a call refused may leave an earlier call's
# request standing, so the sentence speaks of this call alone), `no_such_party.name` (get_trip
# names a party by its number) and `party_named_twice.name` (a stay's own dates name each party
# once too).
GOLDEN = {
    "no_such_trip": "No trip of this customer has the reference {reference}.",
    "read_timed_out": "TripsView did not answer in time. Try again, or tell the customer.",
    "read_failed": "TripsView could not read the trip now. Try again, or tell the customer.",
    "no_such_proposal": "No proposal of this customer has the reference {reference}.",
    "no_such_option": "Proposal {proposal} has no option {rank}: its options are {ranks}.",
    "no_suggestion": "Trip {reference} holds no suggestion to take.",
    "no_such_suggestion": "No suggestion {number}: the suggestions of trip {reference} are "
    "numbered 1 to {count}.",
    "told_after_messages.proposals": "Every message answered was written before the proposals "
    "in told_after were told.",
    "told_after_messages.suggestions": "Every message answered was written before the list of "
    "suggestions in told_after was told.",
    "no_origin": "The call holds no origin, so nothing was passed on: ask the customer which "
    "city the trip starts from.",
    "budget_not_above_zero": "The budget is not above zero: ask the customer for it in US dollars.",
    "name_taken.new": "Two parties of the call have one name, {name!r}: give each party a name "
    "of its own, since an item names its parties by their names.",
    "count_below_zero.infants": "infants_held of {name!r} is a count, 0 for none.",
    "count_below_zero.journey": "{field} of the journey {origin} to {destination} on {date} "
    "counts days, 0 for none.",
}

# Every sentence and fragment named by the tables of the refusals and of the fragments.
NAMED = {
    *GOLDEN,
    "not_a_trip_reference",
    "not_a_proposal_reference",
    "contract_error",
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


@pytest.mark.parametrize("name", sorted(NAMED - set(GOLDEN)))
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
        assert not waiting(description), path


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
    description = tool_of(name).description

    assert description and description.strip() and not waiting(description)


@pytest.mark.parametrize("parameter", ["trip_reference", "reason", "operations", "written_by"])
def test_each_parameter_of_change_trip_holds_its_words(parameter):
    description = described("change_trip", parameter)

    assert description and not waiting(description)


def test_the_description_of_reject_proposal_keeps_its_words_but_the_sentence_on_a_change():
    """Its sentence on how a change states the customer's words is written anew: a wish is an
    operation of a change."""
    kept = "Reject every option of a proposal, so that the booking desk proposes others for the "
    kept += "same trip. "
    description = " ".join(tool_of("reject_proposal").description.split())

    assert description.startswith(kept) and description[len(kept) :].strip()
    assert not waiting(description)


def test_the_budgets_of_request_trip_keep_their_words_but_the_sentence_on_a_later_change():
    kept = "Each budget for the whole trip, for the flights or for the stays. Empty for none. "
    description = described("request_trip", "budgets")

    assert description.startswith(kept) and description[len(kept) :].strip()
    assert not waiting(description)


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
def test_no_description_of_a_tool_holds_a_placeholder(name):
    assert [text for text in tool_texts(name) if waiting(text)] == []


def test_change_trip_and_its_no_change_sentence_speak_of_the_messages_the_turn_answers():
    """A turn answers every message stored since the last reply together (design 06, `FrontDesk`,
    What a model turn answers and reads), so no description of `change_trip` and no `no_change`
    sentence speaks of one message."""
    one = ("the customer's message", "this message", "the message you answer")
    texts = [*tool_texts("change_trip"), sentences.ALL["no_change"].text]

    assert [(text, words) for text in texts for words in one if words in text] == []


# The descriptions of the three tools kept with their words as they stood.
KEPT = {
    ("request_trip", None): "Open a new trip, stated whole in one call: its parties, its items "
    "and its budgets. The tool numbers the parties and the items; the booking desk's answer, the "
    "trip opened or the reason of a refusal, arrives in a later message.",
    ("request_trip", "parties"): "Every party of the trip, with its name, its adults, its "
    "children's ages and its infants held on a lap. A party's people make every journey and "
    "every stay of the trip together.",
    ("request_trip", "flights"): "Each flights item, with the names of its parties, its journeys "
    "in travel order, and optionally the price range of that item alone. Empty for none.",
    ("request_trip", "stays"): "Each stay, with the names of its parties, the city, the check-in "
    "and check-out dates, the number of rooms for the stay (null states none), and optionally "
    "the price range of that item alone. Empty for none.",
    ("request_trip", "wishes"): "The customer's words about wishes, every wish of the "
    "conversation, as said, with no format and nothing else. Left out where the customer states "
    "none.",
    ("request_trip", "written_by"): "The name of the customer's own party. Left out where the "
    "customer is no party of the trip.",
    ("reject_proposal", "proposal_reference"): "The proposal's reference: its trip's reference, "
    "a dash, and the proposal's number.",
    ("reject_proposal", "reason"): "Why, in the customer's words.",
    ("get_trip", "trip_reference"): "The trip's reference, six letters and digits.",
    ("get_trip", "include_plans"): "Also return what planning found for each item, under "
    "`found_by_planning`. It may answer an earlier version of the trip, and none of it is an "
    "option: only a proposal's options can be chosen.",
}


@pytest.mark.parametrize("name, parameter", KEPT)
def test_every_other_description_of_the_three_tools_keeps_its_words(name, parameter):
    if parameter is None:
        assert " ".join(tool_of(name).description.split()) == KEPT[(name, parameter)]
    else:
        assert described(name, parameter) == KEPT[(name, parameter)]
