"""Telling a fact, on in-memory ports: each of the eight facts is told once on the channel of the
customer's message starting its workflow, found by the routing lookup, as one outbound
`Message` and one `ChatFrontDeskSent`, its text written by code, with references and never an
id. A fact of a workflow started by no stored message is told on no channel; a fact naming a
customer missing from the store is a poison pill.
"""

import re
from datetime import timedelta, timezone

import pytest
from agentic_eda.publishing import derived_id
from conftest import ANNA, DAVID, SOURCE, iso
from facts import (
    CONVERSATION,
    TICKET,
    TRIP_ID,
    clarification_requested,
    flights_pick,
    itinerary_approved,
    moved,
    option,
    proposal_ready,
    requirements,
    stay_pick,
    suggestion,
    suggestion_pack_ready,
    support_ticket_resolved,
    the_picks,
    trip_action_refused,
    trip_created,
    trip_request_rejected,
    varied_picks,
    wish,
)

SENT = "customer.ChatFrontDeskSent"

PROPOSAL = """\
Proposal 79K4LU-1 is ready, with 1 option.

Option 1: Lowest price, 1,490.00 USD.
  The lowest total, with both stays near the river.
  item 1: flights for 620.00 USD: JFK 10 March 08:00 UTC to LIS 10 March 15:00 UTC, nonstop \
(WW401); LIS 17 March 08:00 UTC to JFK 17 March 15:00 UTC, nonstop (WW402)
  item 2: Hotel Alfama, 4 stars, in LIS from 10 March 2027 to 14 March 2027, 1 double room, \
FLEXIBLE (free until the day before), 480.00 USD
  item 3: Casa Baixa, 4 stars, in LIS from 14 March 2027 to 17 March 2027, 1 double room, \
FLEXIBLE (free until the day before), 390.00 USD
    does not meet: a quiet room
  Prices held until 3 February 2027 at 12:00 UTC."""

QUESTION = (
    "A question about your trip: No hotel in Lisbon has a room from 14 to 17 March. "
    "Would other dates do?"
)

# Each of the eight facts, and its text as told.
TOLD_TEXTS = {
    "booking.TripCreated": (
        trip_created(),
        "Your trip is open, under the reference 79K4LU. Its options follow once they are planned, "
        "or a question where none is found.",
    ),
    "booking.TripRequestRejected": (
        trip_request_rejected(),
        "Your trip could not be opened: the stay ends before it starts.",
    ),
    "booking.ProposalReady": (proposal_ready(), PROPOSAL),
    "booking.ClarificationRequested": (clarification_requested(), QUESTION),
    "booking.ItineraryApproved": (
        itinerary_approved(),
        "Your selection is recorded: option 2 of proposal 79K4LU-1. Nothing is reserved yet.",
    ),
    "booking.TripActionRefused": (
        trip_action_refused(),
        "Your request about the trip was refused: the offers of option 2 have expired.",
    ),
    "destination.SuggestionPackReady": (
        suggestion_pack_ready(),
        "Some ideas for your trip:\n"
        "- Old towns by the sea: Lisbon, about 2,400 USD. Trams, tiled streets and the river at "
        "sunset.\n"
        "- Islands: Madeira, about 3,100 USD. Mountain walks above the Atlantic.",
    ),
    "support.SupportTicketResolved": (
        support_ticket_resolved(),
        "Support answered your request: Your refund of 120.00 USD was sent today.",
    ),
}

# The ids held by a fact, none of them told: the trip's, the request's, the ticket's, the wishes'.
IDS = (str(TRIP_ID), CONVERSATION, TICKET, "w1", "w2", "w3")


async def told(desk, fact, *, said: str = "chat-1", id: str = "fact-1") -> str:
    """Anna's message starting the workflow, then the fact in that workflow: the text told."""
    await desk.say(ANNA, "A trip to Lisbon, please.", said)
    await desk.settled()
    await desk.tell(fact, id, correlation=said)
    await desk.settled()
    (sent,) = desk.answered(id)
    assert sent.type == SENT
    return sent.data["text"]


# The call showing each fact in the model's window, named for the desk sending it, and the
# fact's type, its argument.
SHOWN = {
    "booking.TripCreated": ("booking_desk_update", "TripCreated"),
    "booking.TripRequestRejected": ("booking_desk_update", "TripRequestRejected"),
    "booking.ProposalReady": ("booking_desk_update", "ProposalReady"),
    "booking.ClarificationRequested": ("booking_desk_update", "ClarificationRequested"),
    "booking.ItineraryApproved": ("booking_desk_update", "ItineraryApproved"),
    "booking.TripActionRefused": ("booking_desk_update", "TripActionRefused"),
    "destination.SuggestionPackReady": ("destination_desk_update", "SuggestionPackReady"),
    "support.SupportTicketResolved": ("support_desk_update", "SupportTicketResolved"),
}


@pytest.mark.parametrize("event_type", list(TOLD_TEXTS))
async def test_each_fact_is_told_once_on_chat_with_its_text_and_no_id(desk, event_type):
    """The message is wholly code's: its one part is shown in the model's window as the result
    of a call of its desk's update, with the fact's type."""
    fact, text = TOLD_TEXTS[event_type]
    tool, name = SHOWN[event_type]
    await desk.say(ANNA, "A trip to Lisbon, please.", "chat-1")
    await desk.settled()
    await desk.tell(fact, "fact-1", correlation="chat-1")
    await desk.settled()

    (sent,) = desk.answered("fact-1")
    assert sent.type == SENT
    assert sent.data == {"customer_id": ANNA, "seq": 2, "text": text}
    assert sent.id == derived_id(SOURCE, "fact-1", SENT, 0)
    assert sent.correlationid == "chat-1"
    inbound, outbound = desk.messages(ANNA)
    assert outbound == {
        "customer_id": ANNA,
        "seq": 2,
        "created_at": iso(desk.clock.readings[-1]),
        "channel": "chat",
        "direction": "outbound",
        "content": text,
        "correlation_id": "chat-1",
        "code_parts": [{"tool": tool, "arguments": {"event": name}, "text": text}],
        "model_words": None,
    }
    assert not [id for id in IDS if id in text]
    assert desk.broker.failed == [] and desk.broker.poisoned == []


async def test_a_fact_delivered_again_is_told_once(desk):
    await told(desk, itinerary_approved())
    await desk.tell(itinerary_approved(), "fact-1", correlation="chat-1")
    await desk.settled()

    assert len(desk.broker.of_type(SENT)) == 1
    assert [m["direction"] for m in desk.messages(ANNA)] == ["inbound", "outbound"]


# --- a new trip, and the wishes as Booking read them

ITEM_1 = "item 1 (flights from NYC to LIS on 10 March 2027, then from LIS to NYC on 17 March 2027)"
ITEM_2 = "item 2 (a stay in LIS from 10 March 2027 to 14 March 2027)"
ITEM_3 = "item 3 (a stay in LIS from 14 March 2027 to 17 March 2027)"


async def test_a_new_trip_tells_its_wishes_as_booking_read_them(desk):
    text = await told(
        desk,
        trip_created(
            wish("w1", "a quiet hotel", by=[ANNA, DAVID], items=[2, 3], strength="must"),
            wish("w2", "window seats", by=[ANNA], items=[1]),
            wish("w3", "time for museums", by=[DAVID], strength="nice to have"),
        ),
    )

    assert text == (
        "Your trip is open, under the reference 79K4LU. Its options follow once they are "
        "planned, or a question where none is found.\n"
        "The wishes as we read them:\n"
        f'- "a quiet hotel", a must, asked by Anna and David, for {ITEM_2} and {ITEM_3}\n'
        f'- "window seats", asked by Anna, for {ITEM_1}\n'
        '- "time for museums", nice to have, asked by David, for the whole trip'
    )


async def test_a_must_is_named_as_one(desk):
    text = await told(desk, trip_created(wish("w1", "a quiet hotel", strength="must")))
    assert '"a quiet hotel", a must, asked by Anna' in text


async def test_an_important_wish_carries_no_word_of_strength(desk):
    text = await told(desk, trip_created(wish("w1", "a quiet hotel", strength="important")))
    assert '- "a quiet hotel", asked by Anna, for the whole trip' in text
    assert "important" not in text


async def test_a_wish_of_two_parties_is_told_under_both_names(desk):
    text = await told(desk, trip_created(wish("w1", "a pool", by=[ANNA, DAVID])))
    assert '"a pool", asked by Anna and David,' in text


async def test_a_wish_judged_across_the_trip_is_told_as_the_whole_trips(desk):
    text = await told(desk, trip_created(wish("w1", "no early starts")))
    assert text.endswith('- "no early starts", asked by Anna, for the whole trip')


async def test_a_wish_on_items_is_told_with_each_items_number_and_words(desk):
    text = await told(desk, trip_created(wish("w1", "aisle seats", items=[1])))
    assert text.endswith(f'- "aisle seats", asked by Anna, for {ITEM_1}')


async def test_two_stays_in_one_city_are_told_apart_by_their_dates(desk):
    text = await told(
        desk,
        trip_created(
            wish("w1", "a view of the river", items=[2]),
            wish("w2", "a bath", items=[3]),
        ),
    )
    assert f'- "a view of the river", asked by Anna, for {ITEM_2}\n' in text
    assert text.endswith(f'- "a bath", asked by Anna, for {ITEM_3}')


async def test_a_fact_holding_no_wish_is_told_with_no_line_on_wishes(desk):
    text = await told(desk, trip_created())
    assert "wish" not in text.lower()
    assert len(text.splitlines()) == 1


async def test_a_wish_asked_by_a_party_missing_from_the_requirements_names_it_by_its_number(desk):
    # a fact of another writer, never one of the Booking agent's
    text = await told(desk, trip_created(wish("w1", "a cot", by=[ANNA, 3])))
    assert text.endswith('- "a cot", asked by Anna and party 3, for the whole trip')
    assert desk.broker.failed == [] and desk.broker.poisoned == []


async def test_a_wish_on_an_item_missing_from_the_requirements_names_it_by_its_number(desk):
    # a fact of another writer, never one of the Booking agent's
    text = await told(desk, trip_created(wish("w1", "a sea view", items=[2, 4])))
    assert text.endswith(f'- "a sea view", asked by Anna, for {ITEM_2} and item 4')
    assert desk.broker.failed == [] and desk.broker.poisoned == []


# --- the reasons of the Booking agent, each told with one period


@pytest.mark.parametrize(
    "reason", ["the stay ends before it starts", "the stay ends before it starts."]
)
async def test_a_trip_not_opened_is_told_with_its_reason_ending_in_one_period(desk, reason):
    text = await told(desk, trip_request_rejected(reason))
    assert text == "Your trip could not be opened: the stay ends before it starts."


@pytest.mark.parametrize("reason", ["the offers have expired", "the offers have expired."])
async def test_a_request_refused_is_told_with_its_reason_ending_in_one_period(desk, reason):
    text = await told(desk, trip_action_refused(reason))
    assert text == "Your request about the trip was refused: the offers have expired."


async def test_a_pack_holding_no_idea_is_told_as_none_found(desk):
    text = await told(desk, suggestion_pack_ready(found=False))
    assert text == "No destination ideas were found this time."


# --- a proposal and a question: the picks by item number, the limits by coverage


def limits_told(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if " the soft " in line]


VARIED = """\
Proposal 79K4LU-1 is ready, with 1 option.

Option 1: Lowest price, 1,280.00 USD.
  The lowest total, with both stays near the river.
  item 1: flights for 590.00 USD: JFK 10 March 08:00 UTC to LIS 10 March 17:30 UTC, 1 stop \
(WW401, WW411); LIS 17 March 08:00 UTC to JFK 17 March 15:00 UTC, nonstop (WW402)
  item 2: Residencial Rio, 1 star, in LIS from 10 March 2027 to 14 March 2027, 1 double room, \
FLEXIBLE (free until the day before), 300.00 USD
  item 3: Casa Baixa, 4 stars, in LIS from 14 March 2027 to 17 March 2027, 2 double rooms, \
FLEXIBLE (free until the day before), 390.00 USD
    does not meet: a quiet room; a late checkout
  Wishes not met: a quiet hotel; a pool.
  Prices of items 1 and 2 held until 2 February 2027 at 12:00 UTC."""


async def test_a_proposal_tells_connections_stars_rooms_and_the_picks_quoted(desk):
    """A journey with a connection is told from its first origin to its last destination; the
    validity told is the earliest of every ticket's and stay's offer, in UTC, and names the
    items quoted where an item has no quote; a stay planned without a quote is told all the
    same."""
    text = await told(
        desk, proposal_ready([option(1, varied_picks(), gives_up=["a quiet hotel", "a pool"])])
    )

    assert text == VARIED
    assert desk.broker.failed == []


async def test_flight_times_written_outside_utc_are_told_in_utc(desk):
    new_york_in_winter = timezone(timedelta(hours=-5))
    picks = [flights_pick(zone=new_york_in_winter), *the_picks()[1:]]
    assert picks[0].offered.journeys[0].segments[0].departs.hour == 3  # 08:00 UTC

    text = await told(desk, proposal_ready([option(1, picks)]))

    assert text == PROPOSAL


async def test_an_option_with_no_pick_quoted_tells_no_validity(desk):
    picks = [stay_pick(2, 10, 14, "Hotel Alfama", 480, quoted=False)]
    text = await told(desk, proposal_ready([option(1, picks)]))

    assert "held until" not in text
    assert text.endswith("FLEXIBLE (free until the day before), 480.00 USD")


async def proposal_text(desk, *broken, suggestions=()) -> str:
    return await told(
        desk, proposal_ready([option(1, the_picks(), broken=broken)], suggestions=suggestions)
    )


async def test_a_proposal_tells_what_each_option_gives_up_and_every_limit_passed(desk):
    from facts import everything, kinds, passed

    text = await told(
        desk,
        proposal_ready(
            [
                option(1, the_picks(), gives_up=["a quiet hotel"]),
                option(
                    2,
                    the_picks(),
                    broken=[
                        passed(everything(), 1400, 90),
                        passed(kinds("stay"), 900, 30, end="at_least"),
                    ],
                    label="The central hotels",
                ),
            ]
        ),
    )

    assert "Proposal 79K4LU-1 is ready, with 2 options." in text
    assert "  Wishes not met: a quiet hotel." in text
    assert "Option 2: The central hotels, 1,490.00 USD." in text
    assert limits_told(text) == [
        "Over the soft highest total of 1,400.00 USD on the whole trip, by 90.00 USD.",
        "Under the soft lowest total of 900.00 USD on the stays, by 30.00 USD.",
    ]


@pytest.mark.parametrize(
    "covers, words",
    [
        (("everything",), "the whole trip"),
        (("kinds", "flights"), "the flights"),
        (("kinds", "stay"), "the stays"),
        (("kinds", "flights", "stay"), "the flights and the stays"),
        (("kinds", "stay", "flights"), "the flights and the stays"),
        (("items", 2), "item 2"),
        (("items", 2, 3), "items 2 and 3"),
        (("items", 1, 2, 3), "items 1, 2 and 3"),
    ],
)
async def test_a_limit_passed_is_told_by_what_its_budget_covers(desk, covers, words):
    from facts import everything, items, kinds, passed

    kind, *parts = covers
    written = {"everything": everything, "kinds": kinds, "items": items}[kind](*parts)
    text = await proposal_text(desk, passed(written, 800, 70))

    assert limits_told(text) == [
        f"Over the soft highest total of 800.00 USD on {words}, by 70.00 USD."
    ]


async def test_a_limit_on_items_listed_out_of_order_or_twice_is_told_as_the_sorted_one(desk):
    from facts import items, passed

    text = await proposal_text(desk, passed(items(3, 2, 3), 800, 70), passed(items(2, 3), 800, 70))

    first, second = limits_told(text)
    sorted_one = "Over the soft highest total of 800.00 USD on items 2 and 3, by 70.00 USD."
    assert first == second == sorted_one


async def test_a_limit_on_the_stays_written_twice_is_told_as_the_stays(desk):
    from facts import kinds, passed

    text = await proposal_text(desk, passed(kinds("stay", "stay"), 800, 70))

    assert limits_told(text) == [
        "Over the soft highest total of 800.00 USD on the stays, by 70.00 USD."
    ]


async def test_each_pick_is_told_under_its_items_number(desk):
    """So a suggestion's label naming items by number, and a limit on items, name numbers shown
    on the picks."""
    from facts import items, passed

    later = suggestion(
        "Items 2 and 3 a day later", "Every date of items 2 and 3, one day later.", moved(1, 2, 3)
    )
    text = await proposal_text(desk, passed(items(2, 3), 800, 70), suggestions=[later])

    shown = re.findall(r"^  item (\d+): ", text, flags=re.MULTILINE)
    assert shown == ["1", "2", "3"]
    options, suggested = text.split("\nSuggestions:\n")
    named_in_limits = re.findall(r"on items (\d+) and (\d+)", options)
    assert named_in_limits == [("2", "3")]
    assert suggested == "1. Items 2 and 3 a day later: Every date of items 2 and 3, one day later."
    assert set(named_in_limits[0]) <= set(shown)


async def test_a_coverage_naming_an_item_with_no_pick_is_told_by_its_number(desk):
    from facts import items, passed

    text = await proposal_text(desk, passed(items(9), 300, 20))

    assert limits_told(text) == [
        "Over the soft highest total of 300.00 USD on item 9, by 20.00 USD."
    ]
    assert desk.broker.failed == []


async def test_a_suggestions_label_holding_a_line_break_is_told_as_written(desk):
    label = "Without the wish: a quiet hotel\nnear the river"
    summary = 'The parties\' wishes without "a quiet hotel\nnear the river".'
    left_out = suggestion(label, summary, requirements(), withdrawn=["w1"])
    text = await told(desk, clarification_requested([left_out]))

    assert text == f"{QUESTION}\nSuggestions:\n1. {label}: {summary}"


async def test_a_question_tells_its_suggestions_by_number(desk):
    text = await told(
        desk,
        clarification_requested(
            [
                suggestion(
                    "Item 3 a day later", "Every date of item 3, one day later.", moved(1, 3)
                ),
                suggestion(
                    "Item 3 a day earlier", "Every date of item 3, one day earlier.", moved(-1, 3)
                ),
            ]
        ),
    )

    assert text == (
        f"{QUESTION}\nSuggestions:\n"
        "1. Item 3 a day later: Every date of item 3, one day later.\n"
        "2. Item 3 a day earlier: Every date of item 3, one day earlier."
    )


async def test_no_text_numbers_a_budget(desk):
    from facts import everything, items, kinds, passed

    broken = [
        passed(everything(), 1400, 90),
        passed(kinds("flights"), 500, 120),
        passed(kinds("flights", "stay"), 1300, 190),
        passed(items(3), 300, 90, end="at_least"),
    ]
    text = await proposal_text(desk, *broken)

    assert len(limits_told(text)) == 4
    assert not re.search(r"budgets?\s*(no\.?\s*)?\d", text, flags=re.IGNORECASE)
    ordinal = r"(first|second|third|fourth|last)\s+budget"
    assert not re.search(ordinal, text, flags=re.IGNORECASE)


# --- the routing lookup, and the facts told on no channel


async def test_a_fact_of_a_trip_opened_by_a_script_says_nothing_stores_nothing_parks_nothing(
    desk,
):
    await desk.say(ANNA, "A trip to Lisbon, please.", "chat-1")
    await desk.settled()

    await desk.tell(trip_created(wish("w1", "a quiet hotel")), "fact-1", correlation="script-7")
    await desk.settled()

    assert desk.answered("fact-1") == []
    assert [m["direction"] for m in desk.messages(ANNA)] == ["inbound"]
    assert desk.broker.poisoned == [] and desk.broker.failed == []


async def test_a_fact_naming_a_customer_missing_from_the_store_is_a_poison_pill(desk):
    missing = trip_action_refused().model_copy(update={"customer_id": 99})
    await desk.tell(missing, "fact-1", correlation="chat-1")
    await desk.settled()

    ((event, _),) = desk.broker.poisoned
    assert event.id == "fact-1"
    assert desk.answered("fact-1") == []


async def test_the_lookup_reads_the_inbound_message_of_the_workflow_alone(desk):
    """A mail of the Front Desk sent beside a chat message of the same workflow holds its
    correlation id, and the second fact is still told on chat."""
    await told(desk, trip_created(), said="chat-1", id="fact-1")
    mailed = await desk.store_message(
        ANNA,
        created_at=iso(desk.clock.now()),
        channel="email",
        direction="outbound",
        content="Your trip is open.",
        correlation_id="chat-1",
    )
    assert mailed == 3

    await desk.tell(proposal_ready(), "fact-2", correlation="chat-1")
    await desk.settled()

    (sent,) = desk.answered("fact-2")
    assert sent.type == SENT and sent.data["text"].startswith("Proposal 79K4LU-1 is ready")
    told_on = [(m["seq"], m["channel"], m["direction"]) for m in desk.messages(ANNA)]
    assert told_on == [
        (1, "chat", "inbound"),
        (2, "chat", "outbound"),
        (3, "email", "outbound"),
        (4, "chat", "outbound"),
    ]


async def test_a_fact_is_told_to_its_own_customer_in_their_own_conversation(desk):
    await desk.say(DAVID, "Rome in May?", "chat-d")
    await desk.say(ANNA, "A trip to Lisbon, please.", "chat-a")
    await desk.settled()

    fact = itinerary_approved().model_copy(update={"customer_id": DAVID})
    await desk.tell(fact, "fact-1", correlation="chat-d")
    await desk.settled()

    (sent,) = desk.answered("fact-1")
    assert (sent.data["customer_id"], sent.data["seq"]) == (DAVID, 2)
    assert [m["seq"] for m in desk.messages(ANNA)] == [1]


# --- the version of the Customer, and the messages' (design 06, One commit mode)


async def test_the_customers_version_rises_by_one_in_every_activation_and_messages_stand_at_1(
    desk,
):
    versions = [(await desk.customer(ANNA))[1]]
    await desk.say(ANNA, "A trip to Lisbon, please.", "chat-1")  # storing, then handling
    await desk.settled()
    versions.append((await desk.customer(ANNA))[1])
    await desk.tell(trip_created(), "fact-1", correlation="chat-1")  # telling
    await desk.settled()
    versions.append((await desk.customer(ANNA))[1])
    await desk.tell(itinerary_approved(), "fact-2", correlation="script-7")  # told on no channel
    await desk.settled()
    versions.append((await desk.customer(ANNA))[1])

    assert versions == [1, 3, 4, 5]
    assert desk.message_versions() == [1, 1]
    assert (await desk.customer(DAVID))[1] == 1


async def test_a_message_is_created_at_the_time_its_activation_stages_it(desk):
    await told(desk, itinerary_approved())

    said, _, told_at = desk.clock.readings  # the message said, the fact published, the telling
    inbound, outbound = desk.messages(ANNA)
    assert inbound["created_at"] == iso(said)
    assert outbound["created_at"] == iso(told_at)
