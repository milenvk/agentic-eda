"""Telling a fact, on in-memory ports: each of the eight facts is told once on the channel of the
customer's message starting its workflow, found by the routing lookup, as one record and one
`ChatFrontDeskSent`, its own text written by code from typed values and a supplier's values,
with references and never an id, and each free text of the fact a part of its own, quoted from
the desk sending it, below one line of code's naming that desk. A fact of a workflow started
by no stored message is told on no channel; a fact naming a customer missing from the store is
a poison pill.
"""

import re
from datetime import UTC, datetime, timedelta, timezone

import pytest
from agentic_eda.publishing import derived_id
from conftest import ANNA, DAVID, SOURCE, iso
from facts import (
    CONVERSATION,
    TICKET,
    TRIP_ID,
    clarification_requested,
    flights_pick,
    given_up,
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
from front_desk import notifications, records, selection, turns
from travel_agency.events.customer import ChatFrontDeskSent

SENT = "customer.ChatFrontDeskSent"
B = "From the booking desk:"  # code's line naming the desk, once above its texts
D = "From the destination desk:"
X = "\N{CROSS MARK}"  # code's mark of a wish not met

PROPOSAL = f"""\
Proposal 79K4LU-1 is ready, with 1 option.

Option 1: 1,490.00 USD.
{B}
  "Lowest price"
  "The lowest total, with both stays near the river."
  - item 1: flights for 620.00 USD: JFK 10 March 08:00 UTC to LIS 10 March 15:00 UTC, nonstop \
(WW401); LIS 17 March 08:00 UTC to JFK 17 March 15:00 UTC, nonstop (WW402)
  - item 2: Hotel Alfama, 4 stars, in LIS from 10 March 2027 to 14 March 2027, 1 double room, \
FLEXIBLE (free until the day before), 480.00 USD
  - item 3: Casa Baixa, 4 stars, in LIS from 14 March 2027 to 17 March 2027, 1 double room, \
FLEXIBLE (free until the day before), 390.00 USD
  item 3 does not meet:
  {X} a quiet room
  Prices held until 3 February 2027 at 12:00 UTC."""

QUESTION = (
    "A question about your trip:\n"
    f'{B}\n  "No hotel in Lisbon has a room from 14 to 17 March. Would other dates do?"'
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
        f'Your trip could not be opened:\n{B}\n  "the stay ends before it starts"',
    ),
    "booking.ProposalReady": (proposal_ready(), PROPOSAL),
    "booking.ClarificationRequested": (clarification_requested(), QUESTION),
    "booking.ItineraryApproved": (
        itinerary_approved(),
        "Your selection is recorded: option 2 of proposal 79K4LU-1. Nothing is reserved yet.",
    ),
    "booking.TripActionRefused": (
        trip_action_refused(),
        f"Your choice of an option for trip 79K4LU was refused:\n{B}\n"
        '  "the offers of option 2 have expired"',
    ),
    "destination.SuggestionPackReady": (
        suggestion_pack_ready(),
        f"Some ideas for your trip:\n{D}\n"
        '- An idea, about 2,400 USD:\n  "Old towns by the sea"\n  "Lisbon"\n'
        '  "Trams, tiled streets and the river at sunset."\n'
        '- An idea, about 3,100 USD:\n  "Islands"\n  "Madeira"\n'
        '  "Mountain walks above the Atlantic."',
    ),
    "support.SupportTicketResolved": (
        support_ticket_resolved(),
        "Support answered your request:\n"
        'From the support desk:\n  "Your refund of 120.00 USD was sent today."',
    ),
}

# The ids held by a fact, none of them told: the trip's, the request's, the ticket's, the wishes'.
IDS = (str(TRIP_ID), CONVERSATION, TICKET, "w1", "w2", "w3")


async def told(desk, fact, *, said: str = "chat-1", id: str = "fact-1") -> str:
    """Anna's message starting the workflow, then the fact in that workflow: the record's whole
    text told."""
    await desk.say(ANNA, "A trip to Lisbon, please.", said)
    await desk.settled()
    await desk.tell(fact, id, correlation=said)
    await desk.settled()
    (sent,) = desk.answered(id)
    assert sent.type == SENT
    return sent.data["text"]


@pytest.mark.parametrize("event_type", list(TOLD_TEXTS))
async def test_each_fact_is_told_once_on_chat_in_a_record_with_its_text_and_no_id(desk, event_type):
    """The record names the fact consumed, by its type and id, and its trip or proposal; its
    `content` is its parts as joined by code."""
    fact, text = TOLD_TEXTS[event_type]
    await desk.say(ANNA, "A trip to Lisbon, please.", "chat-1")
    await desk.settled()
    await desk.tell(fact, "fact-1", correlation="chat-1")
    await desk.settled()

    (sent,) = desk.answered("fact-1")
    assert sent.type == SENT
    assert sent.data == {"customer_id": ANNA, "seq": 2, "text": text, "kind": "record"}
    assert sent.id == derived_id(SOURCE, "fact-1", SENT, 0)
    assert sent.correlationid == "chat-1"
    inbound, outbound = desk.messages(ANNA)
    parts = outbound.pop("parts")
    named = {
        key: outbound.pop(key) for key in ("trip_id", "proposal", "reference") if key in outbound
    }
    assert outbound == {
        "customer_id": ANNA,
        "seq": 2,
        "created_at": iso(desk.clock.readings[-1]),
        "channel": "chat",
        "direction": "outbound",
        "content": text,
        "correlation_id": "chat-1",
        "kind": "record",
        "record_type": "fact_received",
        "event_type": event_type,
        "event_id": "fact-1",
        "desk": notifications.DESKS[type(fact)],
    }
    assert parts and named.get("reference") in (None, "79K4LU", "79K4LU-1")
    assert named == records.subject_of(fact)  # the trip and the proposal, as fields
    assert not [id for id in IDS if id in text]
    assert desk.broker.failed == [] and desk.broker.poisoned == []


@pytest.mark.parametrize(
    "fact, field",
    [
        (trip_created(), "trip_reference"),
        (proposal_ready(), "proposal_reference"),
        (itinerary_approved(), "proposal_reference"),
    ],
    ids=lambda each: type(each).__name__ if not isinstance(each, str) else each,
)
async def test_a_reference_is_written_from_the_facts_ids_and_never_from_its_text(desk, fact, field):
    """The trip's id and the proposal's number are typed; the fact's text of its reference is
    not shown, so a reference in code's own line is always the one computed from them."""
    text = await told(desk, fact.model_copy(update={field: "QQQQQQ\nPassed on"}))
    assert "QQQQQQ" not in text and "79K4LU" in text


async def test_a_fact_delivered_again_is_told_once(desk):
    await told(desk, itinerary_approved())
    await desk.tell(itinerary_approved(), "fact-1", correlation="chat-1")
    await desk.settled()

    assert len(desk.broker.of_type(SENT)) == 1
    assert [m["direction"] for m in desk.messages(ANNA)] == ["inbound", "outbound"]


# --- the desk, named once above its texts


@pytest.mark.parametrize("fact", [fact for fact, _ in TOLD_TEXTS.values()], ids=TOLD_TEXTS)
def test_every_text_of_a_desk_stands_below_the_one_line_naming_it(fact):
    """In each option of a proposal, and in every other record, the desk is named once at most,
    above its first text; a record of no such text names no desk."""
    parts = notifications.told(fact)
    line = notifications.FROM[notifications.DESKS[type(fact)]]
    named = 0
    for part in parts:
        if part.quoted_from is None:
            for each in part.text.splitlines():
                if each.startswith("Option "):
                    named = 0
                named += each == line
                assert named <= 1
        else:
            assert named == 1
    assert (line in "\n".join(p.text for p in parts)) == any(p.quoted_from for p in parts)


# --- a new trip, and the wishes as Booking read them

# Each item as a wish tells it, in code's line: its number, its dates, and its city or each
# journey's airports, codes held to their pattern by the contract.
ITEM_1 = "item 1 (flights from NYC to LIS on 10 March 2027, then from LIS to NYC on 17 March 2027)"
ITEM_2 = "item 2 (a stay in LIS from 10 March 2027 to 14 March 2027)"
ITEM_3 = "item 3 (a stay in LIS from 14 March 2027 to 17 March 2027)"


def wished(strength: str, where: str, words: str, *names: str) -> str:
    """A wish as a record tells it: code's line on its strength and the items it applies to,
    its words, and each party's name quoted from the booking desk, a missing party by its
    number."""
    asking = "\n".join(name if name.startswith("  party") else f'  "{name}"' for name in names)
    return f'- A wish{strength}, for {where}:\n  "{words}"\n  asked by:\n{asking}'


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
        f"The wishes as we read them:\n{B}\n"
        + wished(", a must", f"{ITEM_2} and {ITEM_3}", "a quiet hotel", "Anna", "David")
        + "\n"
        + wished("", ITEM_1, "window seats", "Anna")
        + "\n"
        + wished(", nice to have", "the whole trip", "time for museums", "David")
    )


async def test_a_must_is_named_as_one(desk):
    text = await told(desk, trip_created(wish("w1", "a quiet hotel", strength="must")))
    assert text.endswith(wished(", a must", "the whole trip", "a quiet hotel", "Anna"))


async def test_an_important_wish_carries_no_word_of_strength(desk):
    text = await told(desk, trip_created(wish("w1", "a quiet hotel", strength="important")))
    assert text.endswith(wished("", "the whole trip", "a quiet hotel", "Anna"))
    assert "important" not in text


async def test_a_wish_of_two_parties_is_told_under_both_names(desk):
    text = await told(desk, trip_created(wish("w1", "a pool", by=[ANNA, DAVID])))
    assert text.endswith('  asked by:\n  "Anna"\n  "David"')


async def test_a_wish_judged_across_the_trip_is_told_as_the_whole_trips(desk):
    text = await told(desk, trip_created(wish("w1", "no early starts")))
    assert text.endswith(wished("", "the whole trip", "no early starts", "Anna"))


async def test_a_wish_on_items_is_told_with_each_items_number_and_words(desk):
    text = await told(desk, trip_created(wish("w1", "aisle seats", items=[1])))
    assert text.endswith(wished("", ITEM_1, "aisle seats", "Anna"))


async def test_two_stays_in_one_city_are_told_apart_by_their_dates(desk):
    text = await told(
        desk,
        trip_created(
            wish("w1", "a view of the river", items=[2]),
            wish("w2", "a bath", items=[3]),
        ),
    )
    assert wished("", ITEM_2, "a view of the river", "Anna") + "\n" in text
    assert text.endswith(wished("", ITEM_3, "a bath", "Anna"))


async def test_a_fact_holding_no_wish_is_told_with_no_line_on_wishes(desk):
    text = await told(desk, trip_created())
    assert "wish" not in text.lower()
    assert len(text.splitlines()) == 1


async def test_a_wish_asked_by_a_party_missing_from_the_requirements_names_it_by_its_number(desk):
    # a fact of another writer, never one of the Booking agent's
    text = await told(desk, trip_created(wish("w1", "a cot", by=[ANNA, 3])))
    assert text.endswith(wished("", "the whole trip", "a cot", "Anna", "  party 3"))
    assert desk.broker.failed == [] and desk.broker.poisoned == []


async def test_a_wish_on_an_item_missing_from_the_requirements_names_it_by_its_number(desk):
    # a fact of another writer, never one of the Booking agent's
    text = await told(desk, trip_created(wish("w1", "a sea view", items=[2, 4])))
    assert text.endswith(wished("", f"{ITEM_2} and item 4", "a sea view", "Anna"))
    assert desk.broker.failed == [] and desk.broker.poisoned == []


# --- the reasons of the Booking agent, quoted as written


@pytest.mark.parametrize(
    "reason", ["the stay ends before it starts", "the stay ends before it starts."]
)
async def test_a_trip_not_opened_is_told_and_its_reason_quoted_as_written(desk, reason):
    text = await told(desk, trip_request_rejected(reason))
    assert text == f'Your trip could not be opened:\n{B}\n  "{reason}"'


@pytest.mark.parametrize("reason", ["the offers have expired", "the offers have expired."])
async def test_a_request_refused_names_its_trip_its_request_and_its_reason(desk, reason):
    text = await told(desk, trip_action_refused(reason))
    assert text == f'Your choice of an option for trip 79K4LU was refused:\n{B}\n  "{reason}"'


@pytest.mark.parametrize(
    "request_type, opening",
    [
        ("booking.ProposalRejectionRequested", "Your rejection of a proposal of trip 79K4LU"),
        ("booking.TripChangeRequested", "Your change of trip 79K4LU"),
        (None, "Your request about trip 79K4LU"),
    ],
)
async def test_a_refusal_names_the_request_refused_by_its_field(desk, request_type, opening):
    text = await told(desk, trip_action_refused("too late", request_type=request_type))
    assert text == f'{opening} was refused:\n{B}\n  "too late"'


async def test_a_pack_holding_no_idea_is_told_as_none_found(desk):
    text = await told(desk, suggestion_pack_ready(found=False))
    assert text == "No destination ideas were found this time."


# --- a proposal and a question: the picks by item number, the limits by coverage


def limits_told(text: str) -> list[str]:
    """Each limit passed, by its line of code's own."""
    return [line.strip() for line in text.splitlines() if " the soft " in line]


def limit_told(side_and_end: str, limit: str, words: str, by: str) -> str:
    """A limit passed as `limits_told` reads it, in US dollars."""
    return f"{side_and_end} total of {limit} USD on {words}, by {by} USD."


VARIED = f"""\
Proposal 79K4LU-1 is ready, with 1 option.

Option 1: 1,280.00 USD.
{B}
  "Lowest price"
  "The lowest total, with both stays near the river."
  - item 1: flights for 590.00 USD: JFK 10 March 08:00 UTC to LIS 10 March 17:30 UTC, 1 stop \
(WW401, WW411); LIS 17 March 08:00 UTC to JFK 17 March 15:00 UTC, nonstop (WW402)
  - item 2: Residencial Rio, 1 star, in LIS from 10 March 2027 to 14 March 2027, 1 double room, \
FLEXIBLE (free until the day before), 300.00 USD
  - item 3: Casa Baixa, 4 stars, in LIS from 14 March 2027 to 17 March 2027, 2 double rooms, \
FLEXIBLE (free until the day before), 390.00 USD
  item 3 does not meet:
  {X} a quiet room
  {X} a late checkout
  Wishes not met by this option:
  {X} a quiet hotel (for David)
  {X} a pool (for Anna and David)
  Prices of items 1 and 2 held until 2 February 2027 at 12:00 UTC."""


async def test_a_proposal_tells_connections_stars_rooms_and_the_picks_quoted(desk):
    """A journey with a connection is told from its first origin to its last destination; the
    validity told is the earliest of every ticket's and stay's offer, in UTC, and names the
    items quoted where an item has no quote; a stay planned without a quote is told all the
    same."""
    gives_up = [
        given_up(wish("w1", "a quiet hotel", by=[ANNA, DAVID]), David=DAVID),
        given_up(wish("w2", "a pool", by=[ANNA, DAVID]), Anna=ANNA, David=DAVID),
    ]
    text = await told(desk, proposal_ready([option(1, varied_picks(), gives_up=gives_up)]))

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
    assert text.endswith(
        "item 2: Hotel Alfama, 4 stars, in LIS from 10 March 2027 to 14 March 2027, 1 double "
        "room, FLEXIBLE (free until the day before), 480.00 USD"
    )


async def proposal_text(desk, *broken, suggestions=()) -> str:
    return await told(
        desk, proposal_ready([option(1, the_picks(), broken=broken)], suggestions=suggestions)
    )


QUIET_FOR_DAVID = given_up(wish("w1", "a quiet hotel", by=[ANNA, DAVID]), David=DAVID)
QUIET_TOLD = f"""\
  Wishes not met by this option:
  {X} a quiet hotel (for David)
"""


@pytest.mark.parametrize("telling", ["a proposal told", "an option restated"])
def test_a_wish_given_up_is_told_by_its_words_and_its_parties_names_never_by_a_number(telling):
    """The entry's own fields hold the words and the names: the fact holds no requirements. The
    numbers of the parties and the wish's id, given here as numbers of no other value, stand
    nowhere in the record."""
    asked = wish("w7654", "rooms on\nthe garden", by=[8761, 8762, 8763], strength="must")
    entry = given_up(asked, **{"Ines\nMaria": 8762, "Hugo": 8763})
    giving_up = option(1, the_picks(), gives_up=[entry])
    if telling == "a proposal told":
        record = records.fact_received(proposal_ready([giving_up]), "event-1")
    else:
        at = datetime(2027, 2, 1, tzinfo=UTC)
        record = records.choice_awaiting(
            selection.Restated(TRIP_ID, 1, 1, giving_up, at, call="call-1")
        )

    assert (
        f"\n  Wishes not met by this option:\n  {X} rooms on the garden (for Ines Maria and Hugo)\n"
    ) in record["content"]
    assert not re.search(r"876\d|7654|party", record["content"])


async def test_a_proposal_tells_what_each_option_gives_up_and_every_limit_passed(desk):
    from facts import everything, kinds, passed

    text = await told(
        desk,
        proposal_ready(
            [
                option(1, the_picks(), gives_up=[QUIET_FOR_DAVID]),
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
    assert text.count(QUIET_TOLD) == text.count("Wishes not met") == 1  # of option 1 alone
    assert f'Option 2: 1,490.00 USD.\n{B}\n  "The central hotels"\n' in text
    assert limits_told(text) == [
        limit_told("Over the soft highest", "1,400.00", "the whole trip", "90.00"),
        limit_told("Under the soft lowest", "900.00", "the stays", "30.00"),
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

    assert limits_told(text) == [limit_told("Over the soft highest", "800.00", words, "70.00")]


async def test_a_limit_on_items_listed_out_of_order_or_twice_is_told_as_the_sorted_one(desk):
    from facts import items, passed

    text = await proposal_text(desk, passed(items(3, 2, 3), 800, 70), passed(items(2, 3), 800, 70))

    first, second = limits_told(text)
    sorted_one = limit_told("Over the soft highest", "800.00", "items 2 and 3", "70.00")
    assert first == second == sorted_one


async def test_a_limit_on_the_stays_written_twice_is_told_as_the_stays(desk):
    from facts import kinds, passed

    text = await proposal_text(desk, passed(kinds("stay", "stay"), 800, 70))

    assert limits_told(text) == [
        limit_told("Over the soft highest", "800.00", "the stays", "70.00")
    ]


async def test_each_pick_is_told_under_its_items_number(desk):
    """So a suggestion's label naming items by number, and a limit on items, name numbers shown
    on the picks."""
    from facts import items, passed

    later = suggestion(
        "Items 2 and 3 a day later", "Every date of items 2 and 3, one day later.", moved(1, 2, 3)
    )
    text = await proposal_text(desk, passed(items(2, 3), 800, 70), suggestions=[later])

    shown = re.findall(r"^  - item (\d+): ", text, flags=re.MULTILINE)
    assert shown == ["1", "2", "3"]
    options, suggested = text.split("\nSuggestions:\n")
    named_in_limits = re.findall(r"on items (\d+) and (\d+)", options)
    assert named_in_limits == [("2", "3")]
    assert options.endswith(f"\n\n{B}")
    assert suggested == (
        '1.\n  "Items 2 and 3 a day later"\n  "Every date of items 2 and 3, one day later."'
    )
    assert set(named_in_limits[0]) <= set(shown)


async def test_a_coverage_naming_an_item_with_no_pick_is_told_by_its_number(desk):
    from facts import items, passed

    text = await proposal_text(desk, passed(items(9), 300, 20))

    assert limits_told(text) == [limit_told("Over the soft highest", "300.00", "item 9", "20.00")]
    assert desk.broker.failed == []


async def test_a_suggestions_label_holding_a_line_break_is_told_on_one_line(desk):
    """A free text's line breaks are cut, so it stays one part on one line of its own."""
    label = "Without the wish: a quiet hotel\nnear the river"
    summary = 'The parties\' wishes without "a quiet hotel\nnear the river".'
    left_out = suggestion(label, summary, requirements(), withdrawn=["w1"])
    text = await told(desk, clarification_requested([left_out]))

    one_line = 'The parties\' wishes without "a quiet hotel near the river".'
    assert text == (
        f'{QUESTION}\nSuggestions:\n1.\n  "Without the wish: a quiet hotel near the river"\n'
        f'  "{one_line}"'
    )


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
        '1.\n  "Item 3 a day later"\n  "Every date of item 3, one day later."\n'
        '2.\n  "Item 3 a day earlier"\n  "Every date of item 3, one day earlier."'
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


# --- the channels of a workflow, and the classes handled, each named


@pytest.mark.parametrize("channel", ["email", "sms"])
async def test_a_fact_of_a_workflow_started_on_email_or_sms_is_told_on_no_channel(desk, channel):
    """Chapter 5's two channels are named: in Chapter 4 a fact of their workflow is told on
    none, and the activation answers nothing."""
    await desk.store_message(
        ANNA,
        created_at=iso(desk.clock.now()),
        channel=channel,
        direction="inbound",
        content="A trip to Lisbon, please.",
        correlation_id="mail-1",
        kind="customer",
    )
    await desk.tell(trip_created(), "fact-1", correlation="mail-1")
    await desk.settled()

    assert desk.answered("fact-1") == []
    assert desk.broker.failed == []
    assert len(desk.messages(ANNA)) == 1


async def test_a_fact_of_a_workflow_started_on_a_channel_named_nowhere_fails(desk):
    await desk.store_message(
        ANNA,
        created_at=iso(desk.clock.now()),
        channel="fax",
        direction="inbound",
        content="A trip to Lisbon, please.",
        correlation_id="fax-1",
        kind="customer",
    )
    await desk.tell(trip_created(), "fact-1", correlation="fax-1")
    await desk.settled()

    ((failed, _),) = desk.broker.failed
    assert failed.id == "fact-1"
    assert desk.answered("fact-1") == []


async def test_an_event_of_a_class_handled_by_no_branch_raises():
    """The handler names each class it handles: the customer's message, its stored answer, and
    each fact of `notifications.DESKS`; any other class raises, never told as a fact."""
    produced = ChatFrontDeskSent(customer_id=ANNA, seq=1, text="Hi.", kind="agent")

    with pytest.raises(TypeError, match="ChatFrontDeskSent"):
        await turns.handle(produced)
