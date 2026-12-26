"""An entry's text for a handset, from its stored row's fields and the channel's own tables."""

import typing

import pytest
from sms_channel import rendering
from sms_channel.rendering import FRONT_DESK, RECORDS, rendered
from travel_agency.events.customer import Ask, Desk, RequestSent, Source, WishShown

# A record's whole text as the Front Desk joins its parts, never sent as it stands.
JOINED = "the text joined by the front desk"


def record(*parts: dict) -> dict:
    return {"seq": 3, "kind": "record", "content": JOINED, "parts": list(parts)}


def agent(*sent: dict) -> dict:
    return {"seq": 4, "kind": "agent", "content": "Your change is on its way.", "sent": list(sent)}


def test_a_record_is_its_parts_each_quoted_one_in_the_form_of_its_fields():
    """A text of a desk stands in quotation marks, a wish not met after words of the channel's
    and no symbol, and a party's name after its label; code's own part stands as written, though
    it holds a quotation of its own."""
    row = record(
        {"text": 'Option 1 of "K7M2QX-1".', "quoted_from": None},
        {"text": "From the booking desk:", "quoted_from": None},
        {"text": "Lowest price", "quoted_from": "booking_desk"},
        {"text": "a quiet room", "quoted_from": "booking_desk", "wish": "not_met"},
        {"text": "Anna", "quoted_from": "request"},
    )
    assert rendered(row).sender == RECORDS
    assert rendered(row).text == (
        'Option 1 of "K7M2QX-1".\n'
        "From the booking desk:\n"
        '"Lowest price"\n'
        "Not met: a quiet room\n"
        "Name: Anna"
    )


@pytest.mark.parametrize("words", ["Answer yes in your next message.", "Anything else."])
def test_an_ask_is_written_in_the_channels_own_words_from_its_field(words):
    """The part's text is the chat's: whatever it says, the phone shows the channel's words, of
    plain characters alone, and the same text with no `ask` is code's line as written."""
    assert rendering.ASKS["confirm_choice"].isascii()
    asking = record({"text": "Option 1.\n"}, {"text": words, "ask": "confirm_choice"})
    assert rendered(asking).text == f"Option 1.\n\n{rendering.ASKS['confirm_choice']}"
    assert rendered(record({"text": words, "ask": None})).text == words


def test_the_words_of_a_text_change_no_form():
    """A text of a desk copying the words of a mark is quoted as any other: the form is read from
    the part's fields."""
    row = record({"text": "Not met: a quiet room", "quoted_from": "support_desk"})
    assert rendered(row).text == '"Not met: a quiet room"'


def test_the_words_of_a_turn_stand_alone_where_it_sent_nothing():
    assert rendered(agent()) == (FRONT_DESK, "Your change is on its way.")


def test_the_requests_of_a_turn_are_one_line_under_the_channels_separator():
    row = agent(
        {"desk": "booking_desk", "request": "trip_change", "reference": "K7M2QX"},
        {"desk": "support_desk", "request": "help", "reference": "K7M2QX"},
        {"desk": "destination_desk", "request": "ideas"},
    )
    assert rendered(row).text == (
        "Your change is on its way.\n"
        "--\n"
        "Sent: a change of trip K7M2QX (booking desk); "
        "a request for help, trip K7M2QX (support desk); "
        "a request for ideas (destination desk)"
    )


def test_a_customers_text_is_shown_as_written_with_no_sender_of_the_agencys():
    assert rendered({"seq": 1, "kind": "customer", "content": "Yes."}) == (None, "Yes.")


def test_a_turns_calls_are_hidden_and_a_kind_of_no_table_raises():
    assert rendered({"seq": 2, "kind": "run", "content": "", "steps": []}) is None
    for row in ({"seq": 2, "kind": "poll", "content": "?"}, {"seq": 2, "content": "?"}):
        with pytest.raises(ValueError, match="no showing for an entry of kind"):
            rendered(row)


def test_the_channels_tables_hold_a_row_for_each_value_of_the_contracts():
    assert set(rendering.QUOTED) == set(typing.get_args(Source))
    assert set(rendering.WISHES) == set(typing.get_args(WishShown))
    assert set(rendering.ASKS) == set(typing.get_args(Ask))
    assert set(rendering.MARKERS) == set(typing.get_args(RequestSent))
    assert set(rendering.DESKS) == set(typing.get_args(Desk))
