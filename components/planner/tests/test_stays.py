"""Unit tests for the stays specialist's pipeline, on fake hotels and a scripted model.

The fake hotels, in every city and on every night: Casa do Bairro (3 stars, 100 a night),
Grande Avenida (5 stars, 180), Palácio Verde (4 stars, 150), and Pensão Central (2 stars, 70),
each on a NONREF rate and a FLEXIBLE one (20 a night more). Their codes follow their names:
H1 Casa do Bairro, H2 Grande Avenida, H3 Palácio Verde, H4 Pensão Central. A stay of three
nights on its dates is therefore 4 rows, each with 2 rate plans.
"""

from collections import Counter
from datetime import date
from decimal import Decimal
from string import Formatter

import conftest
import pytest
from conftest import (
    GONE,
    HOTELS,
    ROUND_TRIP,
    bases_of,
    graph,
    holding,
    line_of,
    liking,
    ordering,
    planned,
    price_range,
    ranked_stay,
    request,
    rows_in,
    stay,
    translated,
)
from conftest import predicate as flights_predicate

from planner import notes
from planner import plan as planner_plan
from planner import stays as stays_module
from planner import suppliers
from planner.notes import NOT_TRANSLATED, STAYS_NOT_RANKED
from planner.narrowing import Order, narrow
from planner.prompts import render
from planner.ranking import Ranked
from planner.suppliers import HotelOffer
from planner.wishes import Wishes, read

ASKED = (date(2026, 10, 1), date(2026, 10, 4))
# Three days to begin (30 September to 2 October) and two to end (4 and 5 October): 6 pairs.
RANGED = stay(
    earliest_check_in="2026-09-30", latest_check_in="2026-10-02", latest_check_out="2026-10-05"
)


def predicate(*written, **more):
    """A predicate on a stay: every field of a stay is the whole item's."""
    return flights_predicate(*written, **{"level": "item", **more})


async def planned_stay(compiled, wanted=None, thread="[1,2]", **changes):
    """The plan of a stay, the item's second, on a thread of its own."""
    return await planned(compiled, request(wanted or stay(), **changes), thread)


def hotels_of(alternatives) -> list[str]:
    return [a.offered.hotel for a in alternatives]


# The search


async def test_every_pair_of_dates_of_the_range_is_searched_the_dates_asked_for_first(
    model, airline, hotels
):
    await planned_stay(graph(model, airline, hotels), RANGED)

    pairs = [(q.check_in, q.check_out) for q in hotels.asked]
    assert pairs[0] == ASKED and len(pairs) == len(set(pairs)) == 6
    assert set(pairs) == {
        (i, o)
        for i in (date(2026, 9, 30), date(2026, 10, 1), date(2026, 10, 2))
        for o in (date(2026, 10, 4), date(2026, 10, 5))
    }
    assert len(rows_in(model.variables("rank_stays")["lines"])) == 24  # 4 hotels on 6 pairs


async def test_the_requests_to_the_hotels_are_bounded_by_the_constant_of_the_airline(
    model, airline, hotels
):
    hotels.delay = 0.01
    week = stay(
        check_in="2026-10-04",
        check_out="2026-10-11",
        earliest_check_in="2026-10-01",
        latest_check_in="2026-10-07",
        earliest_check_out="2026-10-08",
        latest_check_out="2026-10-14",
    )

    await planned_stay(graph(model, airline, hotels), week)

    assert len(hotels.asked) == 49  # seven days to begin, seven to end
    assert hotels.most_in_flight == suppliers.AT_ONCE == 8


async def test_a_range_of_seven_days_is_searched_and_one_of_eight_is_not(model, airline, hotels):
    seven = stay(
        check_in="2026-10-04",
        earliest_check_in="2026-10-01",
        latest_check_in="2026-10-07",
        check_out="2026-10-10",
    )
    plan = await planned_stay(graph(model, airline, hotels), seven)
    assert plan.alternatives and len(hotels.asked) == 7

    eight = stay(
        check_in="2026-10-04",
        earliest_check_in="2026-10-01",
        latest_check_in="2026-10-08",
        check_out="2026-10-10",
    )
    plan = await planned_stay(graph(model, airline, hotels), eight, event_id="req-2")
    assert plan.alternatives == [] and "more than 3 days either way" in plan.unavailable_reason
    assert len(hotels.asked) == 7  # nothing more asked


async def test_rooms_refused_as_too_few_are_searched_one_more_at_a_time_and_said_in_the_note(
    model, airline, hotels
):
    hotels.fewest_rooms = 2

    plan = await planned_stay(graph(model, airline, hotels), stay(rooms=1))

    assert [q.rooms for q in hotels.asked] == [1, 2]
    assert {a.offered.rooms for a in plan.alternatives} == {2}  # one number of rooms in a plan
    assert "planned with 2 rooms" in plan.note
    assert "rooms: 2" in model.variables("translate_stays")["item"]


def test_a_stay_stating_no_rooms_asks_for_one():
    assert stays_module.asked_rooms(request(stay(rooms=None)).wanted) == 1
    assert stays_module.asked_rooms(request(stay(rooms=3)).wanted) == 3


async def test_a_stay_stating_no_rooms_is_searched_with_one_and_its_note_says_no_rooms_raised(
    model, airline, hotels
):
    plan = await planned_stay(graph(model, airline, hotels), stay(rooms=None))

    assert {q.rooms for q in hotels.asked} == {1}
    assert "is planned with" not in plan.note  # one room asked, one searched: none raised


async def test_rooms_settled_on_the_dates_asked_for_are_asked_on_every_other_pair(
    model, airline, hotels
):
    hotels.fewest_rooms = 2

    plan = await planned_stay(graph(model, airline, hotels), RANGED)

    assert [q.rooms for q in hotels.asked] == [1, 2, 2, 2, 2, 2, 2]
    assert {a.offered.rooms for a in plan.alternatives} == {2}


async def test_never_more_rooms_than_adults(model, airline, hotels):
    hotels.fewest_rooms = 3  # two adults: two rooms at most

    plan = await planned_stay(graph(model, airline, hotels), stay(rooms=1))

    assert [q.rooms for q in hotels.asked] == [1, 2]
    assert plan.alternatives == [] and "too few rooms for the parties" in plan.unavailable_reason
    assert model.prompts() == []


@pytest.mark.parametrize(
    "refused", [ASKED, (date(2026, 10, 2), date(2026, 10, 5))], ids=["asked for", "another"]
)
async def test_the_hotels_refusal_of_any_pair_of_dates_is_a_plan_with_no_alternative_and_its_reason(
    model, airline, hotels, refused
):
    hotels.refused = {refused}

    plan = await planned_stay(graph(model, airline, hotels), RANGED)

    assert plan.alternatives == []
    assert plan.unavailable_reason == (
        f"The hotels refused to search LIS: no stay from {refused[0]} to {refused[1]}"
    )
    assert {q.rooms for q in hotels.asked} == {1}  # no more rooms asked for after a refusal
    assert model.prompts() == []


async def test_with_no_stay_on_the_dates_asked_for_the_plan_holds_other_dates_and_no_basis(
    model, airline, hotels
):
    hotels.full = {(hotel, ASKED[0]) for hotel, *_ in HOTELS}  # nothing begins on 1 October

    plan = await planned_stay(graph(model, airline, hotels), RANGED)

    assert plan.alternatives and plan.unavailable_reason is None
    assert ASKED[0] not in {a.offered.check_in for a in plan.alternatives}
    assert bases_of(plan) == {}


async def test_a_stay_ending_on_or_before_its_first_day_is_a_plan_with_no_alternative_and_its_reason(
    model, airline, hotels
):
    # Dates in order are the Trip's check: the Planner answers the request as sent, and never fails.
    for n, (check_in, check_out) in enumerate(
        [("2026-10-04", "2026-10-01"), ("2026-10-04", "2026-10-04")]
    ):
        plan = await planned_stay(
            graph(model, airline, hotels),
            stay(check_in=check_in, check_out=check_out),
            event_id=f"req-{n}",
        )

        assert plan.alternatives == [] and "no night" in plan.unavailable_reason
    assert hotels.asked == []  # no question with no night is sent to the hotels


async def test_a_stay_ending_on_or_before_its_first_day_is_refused_before_any_search_whatever_its_ranges(
    model, airline, hotels
):
    backwards = stay(
        check_in="2026-10-04",
        check_out="2026-10-01",
        earliest_check_in="2026-10-01",
        latest_check_out="2026-10-07",
    )

    plan = await planned_stay(graph(model, airline, hotels), backwards)

    assert plan.alternatives == []
    assert (
        plan.unavailable_reason
        == "The stay in LIS has no night: it ends on 2026-10-01, not after it begins on 2026-10-04."
    )
    assert hotels.asked == [] and model.prompts() == []


async def test_a_ranking_of_stays_naming_no_usable_row_is_codes_order_and_the_note_says_so(
    model, airline, hotels
):
    model.rank_stays = lambda lines: [ranked_stay("R01", "FREE")]

    plan = await planned_stay(graph(model, airline, hotels))

    assert STAYS_NOT_RANKED in plan.note and "the model gave no usable answer" in STAYS_NOT_RANKED
    assert (
        "The model's ranking named no row usable: "
        "1 entry of it was dropped, 1 naming a code not shown."
    ) in plan.note


async def test_the_stays_ranking_is_asked_for_the_codes_shown_and_its_choice_read_by_its_code(
    model, airline, hotels
):
    model.rank_stays = lambda lines: [Ranked(code="R02b", gives_up="a dearer hotel")]

    plan = await planned_stay(graph(model, airline, hotels))

    lines = model.variables("rank_stays")["lines"]
    answered = model.answers["rank_stays"]
    assert answered.model_json_schema()["$defs"]["Ranked"]["properties"]["code"]["enum"] == [
        f"R0{n}{v}" for n in range(1, 5) for v in "ab"
    ]
    first = plan.alternatives[0]
    assert f" {first.offered.hotel} (" in line_of(lines, "R02")
    assert first.fares[0].rate_plan == "FLEXIBLE" and "R02b FLEXIBLE " in line_of(lines, "R02")
    assert first.rationale.endswith("It gives up: a dearer hotel.")


async def test_a_stay_whose_ranges_miss_its_days_is_planned_on_its_days(model, airline, hotels):
    # A range holding the day asked for is the Trip's check: the Planner plans the stay as sent.
    odd = stay(earliest_check_in="2026-10-02", latest_check_out="2026-10-03")

    plan = await planned_stay(graph(model, airline, hotels), odd)
    assert len(plan.alternatives) == 4
    assert {(q.check_in, q.check_out) for q in hotels.asked} == {ASKED}

    hotels.nothing = True
    plan = await planned_stay(graph(model, airline, hotels), odd, event_id="req-2")
    assert plan.alternatives == [] and "no room in LIS" in plan.unavailable_reason


async def test_every_stay_expired_ends_in_a_plan_with_no_alternative_and_its_reason(
    model, airline, hotels
):
    hotels.valid_until = GONE

    plan = await planned_stay(graph(model, airline, hotels))

    assert plan.alternatives == [] and "expired" in plan.unavailable_reason
    assert model.prompts() == []


async def test_an_expired_stay_is_dropped_and_the_others_are_put_forward(model, airline, hotels):
    hotels.expired = {"Pensão Central"}  # the cheapest hotel, on both rates

    plan = await planned_stay(graph(model, airline, hotels))

    assert len(plan.alternatives) == 3 and "Pensão Central" not in hotels_of(plan.alternatives)
    assert holding(plan, "cheapest")[0].offered.hotel == "Casa do Bairro"


# The translation


async def test_the_translation_is_shown_the_item_its_rate_plans_the_schema_and_the_wishes(
    model, airline, hotels
):
    await planned_stay(graph(model, airline, hotels), RANGED, price=price_range(900))

    asked = model.variables("translate_stays")
    assert "stay in LIS: asked from Thu 2026-10-01 to Sun 2026-10-04, 3 nights" in asked["item"]
    assert (
        "it may begin any day from Wed 2026-09-30 to Fri 2026-10-02, "
        "and end any day from Sun 2026-10-04 to Mon 2026-10-05"
    ) in asked["item"]
    assert "budget on this item: at most 900.00 USD (a liking)" in asked["item"]
    assert "- FLEXIBLE: free cancellation until 48 hours before arrival" in asked["rate_plans"]
    assert (
        "- hotel (level item; a code; ops == != in not_in): "
        "the hotel, listed with its name, its stars, and its area. Values: "
        "H1 (Casa do Bairro, 3 stars, Alfama, quiet hillside lanes); "
        "H2 (Grande Avenida, 5 stars, Avenida, a busy boulevard);"
    ) in asked["schema"]
    assert (
        "- nights (level item; a whole number; ops == != < <= > >= in not_in): "
        "the nights of the stay. Values: 2, 3, 4, 5."
    ) in asked["schema"]
    assert "- rooms_left (level item; a whole number;" in asked["schema"]
    assert "- total (level item; an amount in USD;" in asked["schema"]
    text = render("translate_stays", **asked)
    assert "write no predicate and no order key from it" in text  # a budget is no filter
    assert "is LOW: the later step is shown that it matters less." in text
    assert "nonstop if we can" in text  # the wishes, as the Planner renders them


async def test_each_amenity_found_is_a_field_of_yes_or_no_and_a_wish_for_it_an_exact_predicate(
    model, airline, hotels
):
    hotels.amenities = {
        "Palácio Verde": ["pool", "breakfast included"],
        "Casa do Bairro": ["breakfast included"],
    }
    model.stays_translation = translated(
        hard=[predicate("pool", "==", "yes", reading="a swimming pool")]
    )

    plan = await planned_stay(graph(model, airline, hotels))

    schema = model.variables("translate_stays")["schema"]
    pool = (
        "- pool (level item; a code; ops == != in not_in): "
        "whether the hotel has a swimming pool. Values: no, yes."
    )
    breakfast = (
        "- breakfast_included (level item; a code; ops == != in not_in): "
        "whether breakfast is included in the price. Values: no, yes."
    )
    assert pool in schema and breakfast in schema
    # after the stars, in the order of the hotels' list; an amenity absent from every hotel is a
    # field too
    assert schema.index("- stars ") < schema.index(pool) < schema.index(breakfast)
    assert schema.index(breakfast) < schema.index("- room ")
    assert (
        "- gym (level item; a code; ops == != in not_in): "
        "whether the hotel has a gym. Values: no, yes."
    ) in schema
    assert set(hotels_of(plan.alternatives)) == {"Palácio Verde"}
    assert plan.alternatives[0].offered.amenities == ["pool", "breakfast included"]


def test_an_amenity_of_no_known_words_is_a_field_named_as_the_hotels_name_it():
    offer = offer_of("Casa A", 3, 70, *ASKED).model_copy(update={"amenities": ["rooftop bar"]})
    specialist = stays_module.Stays(request(stay()), [offer])

    (field,) = specialist.schema().named("rooftop_bar")
    assert (field.kind, field.about, field.get(offer)) == (
        "code",
        "whether the hotel has rooftop bar",
        "yes",
    )


# The hard filter


async def test_a_hard_predicate_removes_every_stay_breaking_it(model, airline, hotels):
    model.stays_translation = translated(
        hard=[predicate("stars", ">=", "4", reading="four stars at least")]
    )

    plan = await planned_stay(graph(model, airline, hotels))

    assert set(hotels_of(plan.alternatives)) == {"Grande Avenida", "Palácio Verde"}
    # a stay has no journey
    assert model.variables("rank_stays")["hard"] == "four stars at least (stars >= 4)"
    # the must was met; the note says only that no row was ranked
    assert "set aside" not in plan.note


async def test_a_hard_predicate_on_the_hotel_names_it_by_its_code(model, airline, hotels):
    model.stays_translation = translated(hard=[predicate("hotel", "in", "H1", "H3")])

    plan = await planned_stay(graph(model, airline, hotels))

    assert set(hotels_of(plan.alternatives)) == {"Casa do Bairro", "Palácio Verde"}


async def test_a_hard_predicate_leaving_nothing_is_set_aside_and_said_in_the_note(
    model, airline, hotels
):
    model.stays_translation = translated(hard=[predicate("stars", ">=", "6", reading="six stars")])

    plan = await planned_stay(graph(model, airline, hotels))

    assert len(plan.alternatives) == 4
    assert (
        "No stay met this must of the wishes, so it was set aside: six stars (stars >= 6)."
        in plan.note
    )


async def test_a_must_for_an_amenity_absent_from_every_stay_is_set_aside_and_said_in_the_note(
    model, airline, hotels
):
    """Every amenity is a field of the schema, whether any hotel of the item has it or not, so
    a must for a pool, absent from every hotel, is kept and set aside, never dropped as an
    unknown field."""
    model.stays_translation = translated(
        hard=[predicate("pool", "==", "yes", reading="a swimming pool")]
    )

    plan = await planned_stay(graph(model, airline, hotels))

    assert len(plan.alternatives) == 4
    assert (
        "No stay met this must of the wishes, so it was set aside: "
        "a swimming pool (pool == yes)." in plan.note
    )
    assert "dropped" not in plan.note


async def test_predicates_dropped_as_invalid_are_counted_in_the_note(model, airline, hotels):
    model.stays_translation = translated(
        hard=[
            predicate("area", "==", "Alfama"),
            predicate("stars", ">=", "4", journey=1),
            predicate("hotel", "==", "Casa do Bairro"),
        ],
        order=[ordering("hotel")],
    )

    plan = await planned_stay(graph(model, airline, hotels))

    assert len(plan.alternatives) == 4  # nothing filtered
    assert (
        "4 of the filters, orderings, and terms said not to matter, as written from the wishes, "
        "did not fit the offers' fields or the terms open to dismissal and were dropped."
    ) in plan.note


# The rows, the fork, and the cut above it


async def test_a_row_is_one_hotel_on_one_pair_of_dates_with_each_rate_plan(model, airline, hotels):
    await planned_stay(graph(model, airline, hotels))

    lines = model.variables("rank_stays")["lines"]
    assert rows_in(lines) == ["R01", "R02", "R03", "R04"]  # by the dates, then the hotel's code
    assert line_of(lines, "R04") == (
        "R04 | Thu 2026-10-01 to Sun 2026-10-04, 3 nights | H4 Pensão Central (2 stars; "
        "Baixa, the centre) | 1 double room, 3 left | R04a NONREF 210.00; "
        "R04b FLEXIBLE 270.00 | breaks: nothing"
    )


async def test_a_rows_hotel_is_shown_with_its_amenities_where_it_has_some(model, airline, hotels):
    hotels.amenities = {"Palácio Verde": ["pool", "breakfast included"]}

    await planned_stay(graph(model, airline, hotels))

    lines = model.variables("rank_stays")["lines"]
    assert (
        " | H3 Palácio Verde (4 stars; Lapa, leafy and calm; amenities: pool, breakfast "
        "included) | "
    ) in line_of(lines, "R03")
    assert " | H4 Pensão Central (2 stars; Baixa, the centre) | " in line_of(lines, "R04")


async def test_a_soft_requirement_marks_the_rate_plans_breaking_it(model, airline, hotels):
    model.stays_translation = translated(
        soft=[
            liking(
                "free cancellation",
                "normal",
                predicate("rate_plan", "==", "FLEXIBLE", reading="free cancellation"),
            )
        ]
    )

    await planned_stay(graph(model, airline, hotels))

    lines = model.variables("rank_stays")["lines"].splitlines()
    assert all(line.endswith("| breaks: free cancellation (NONREF only)") for line in lines)


UNBEATEN = "beaten by no other choice on price, stars, dates, nights and flexibility together"
UNBEATEN_WITH_A_LIKING = (
    "beaten by no other choice on price, stars, dates, nights, "
    "flexibility and how far each soft requirement is missed together"
)


@pytest.mark.parametrize("importance", ["high", "normal", "low"])
async def test_more_rows_than_ranked_are_cut_to_those_beaten_by_no_other_and_a_soft_requirement_removes_none(
    model, airline, hotels, importance
):
    """Of the six pairs of dates, a hotel's stay on the dates asked for and its shortest stay
    are beaten by no other: 8 rows of 24, the cheapest hotel's included, against the liking."""
    model.stays_translation = translated(
        soft=[
            liking(
                "not the cheapest hotel",
                importance,
                predicate("hotel", "!=", "H4", reading="not Pensão"),
            )
        ]
    )

    plan = await planned_stay(graph(model, airline, hotels, rank_rows=10), RANGED)

    asked = model.variables("rank_stays")
    assert (asked["open"], asked["count"]) == (24, 8)
    assert "applied" not in asked  # no soft predicate removes a stay, so none is told
    assert (
        asked["cut"]
        == f"none; instead, code kept the 8 choices of a hotel and dates {UNBEATEN_WITH_A_LIKING}"
    )
    assert (
        f"Of 24 choices of a hotel and dates open, code kept the 8 {UNBEATEN_WITH_A_LIKING}, "
        "for the model to rank."
    ) in plan.note
    lines = asked["lines"].splitlines()
    assert sum(" | H4 " in line for line in lines) == 2
    assert all(line.endswith("| breaks: not Pensão") == (" | H4 " in line) for line in lines)


async def test_more_rows_beaten_by_no_other_than_ranked_are_cut_to_the_limit_and_the_note_says_so(
    model, airline, hotels
):
    plan = await planned_stay(graph(model, airline, hotels, rank_rows=5), RANGED)

    asked = model.variables("rank_stays")
    best_first = "the best on each of these first, then the most balanced"
    assert (asked["open"], asked["count"]) == (24, 5)
    assert asked["cut"] == (
        f"none; instead, code kept 5 of the 8 choices of a hotel and dates {UNBEATEN}: {best_first}"
    )
    assert (
        f"Of 24 choices of a hotel and dates open, 8 were {UNBEATEN}; "
        f"code kept 5 of them for the model to rank: {best_first}."
    ) in plan.note
    lines = asked["lines"].splitlines()
    assert any(" | H4 " in line and "2 nights" in line for line in lines)  # the cheapest
    # the cheapest of the most stars
    assert any(" | H2 " in line and "2 nights" in line for line in lines)
    # the cheapest on the dates asked for
    assert any(" | H4 " in line and "Thu 2026-10-01 to Sun 2026-10-04" in line for line in lines)


async def test_the_rows_kept_by_the_cut_are_listed_by_the_parties_keys(model, airline, hotels):
    model.stays_translation = translated(
        order=[ordering("stars", "higher", reading="the more stars the better")]
    )

    await planned_stay(graph(model, airline, hotels, rank_rows=8), RANGED)

    asked = model.variables("rank_stays")
    hotel_codes = [line.split(" | ")[2].split(" ")[0] for line in asked["lines"].splitlines()]
    # two of each, the most stars first
    assert hotel_codes == ["H2", "H2", "H3", "H3", "H1", "H1", "H4", "H4"]
    # the dates asked for first
    assert "Thu 2026-10-01 to Sun 2026-10-04" in line_of(asked["lines"], "R01")
    assert asked["listing"].startswith(
        "The lines are in the parties' own order, as stated above: by stars, higher first"
    )
    # the key repeats the stars
    assert asked["cut"] == f"none; instead, code kept the 8 choices of a hotel and dates {UNBEATEN}"


async def test_a_stay_on_free_cancellation_terms_is_kept_where_its_other_rate_is_beaten(
    model, airline, hotels
):
    """The flexible rate is sold for a stay beginning on 30 September only. On the other rate,
    a hotel's four nights from that day are beaten by its shortest stay, cheaper and as near
    the dates asked for. On the flexible rate, its free cancellation ending 48 hours before
    arrival, they are beaten by no other: 4 rows more are kept, one a hotel, 12 of 24."""
    hotels.flexible_from = {date(2026, 9, 30)}

    await planned_stay(graph(model, airline, hotels, rank_rows=12), RANGED)

    kept = Counter(
        line.split(" | ")[1] for line in model.variables("rank_stays")["lines"].splitlines()
    )
    # the last for their terms
    assert kept == {
        "Thu 2026-10-01 to Sun 2026-10-04, 3 nights": 4,
        "Fri 2026-10-02 to Sun 2026-10-04, 2 nights": 4,
        "Wed 2026-09-30 to Sun 2026-10-04, 4 nights": 4,
    }


def offer_of(hotel: str, stars: int, nightly: int, check_in: date, check_out: date) -> HotelOffer:
    nights = (check_out - check_in).days
    return HotelOffer(
        offer_id=f"{hotel}-{check_in:%m%d}-{check_out:%m%d}",
        supplier="Hotel Reservation System",
        city="LIS",
        hotel=hotel,
        area="Lapa",
        amenities=[],
        stars=stars,
        rooms=1,
        room="double",
        check_in=check_in,
        check_out=check_out,
        rooms_left=2,
        rate_plan="NONREF",
        cancellation="no refund",
        free_cancellation_until=None,
        total={"amount": f"{nightly * nights}.00", "currency": "USD"},
        valid_until=GONE,
    )


RANGED_PAIRS = [
    (i, o)
    for i in (date(2026, 9, 30), date(2026, 10, 1), date(2026, 10, 2))
    for o in (date(2026, 10, 4), date(2026, 10, 5))
]


def test_a_dearer_hotel_of_more_stars_survives_the_many_dates_of_a_cheaper_one():
    """Casa B is beaten by Casa A on every pair of dates. Each of the other two hotels has two
    rows beaten by no other, on the dates asked for and on the shortest stay: the limit keeps
    the cheapest stay, the cheapest of the most stars, and the cheapest on the dates asked for."""
    offers = [
        offer_of(hotel, 3, nightly, *pair)
        for hotel, nightly in (("Casa A", 70), ("Casa B", 75))
        for pair in RANGED_PAIRS
    ]
    offers += [offer_of("Dear C", 5, 200, *pair) for pair in RANGED_PAIRS]
    specialist = stays_module.Stays(request(RANGED), offers)
    shortest = (date(2026, 10, 2), date(2026, 10, 4))

    narrowed = narrow(specialist.rows(offers), 3, Wishes(), specialist)

    assert (narrowed.open, narrowed.unbeaten_rows) == (18, 4)
    assert sorted(row.key for row in narrowed.rows) == [
        ("Casa A", *ASKED),
        ("Casa A", *shortest),
        ("Dear C", *shortest),
    ]


def test_the_concerns_of_a_stay_are_the_price_the_stars_the_dates_the_nights_and_the_flexibility():
    asked = request(RANGED)
    offer = HotelOffer(
        offer_id="x",
        supplier="Hotel Reservation System",
        city="LIS",
        hotel="Palácio Verde",
        area="Lapa",
        amenities=[],
        stars=4,
        rooms=1,
        room="double",
        check_in=date(2026, 9, 30),
        check_out=date(2026, 10, 5),
        rooms_left=2,
        rate_plan="NONREF",
        cancellation="no refund",
        free_cancellation_until=None,
        total={"amount": "750.00", "currency": "USD"},
        valid_until=GONE,
    )
    specialist = stays_module.Stays(asked, [offer])
    flexible = offer.model_copy(
        update={
            "rate_plan": "FLEXIBLE",
            "cancellation": "free cancellation until 48 hours before arrival",
            "free_cancellation_until": 48,
        }
    )
    semi_flex = offer.model_copy(
        update={
            "rate_plan": "SEMI_FLEX",
            "cancellation": "free cancellation until 14 days before arrival",
            "free_cancellation_until": 14 * 24,
        }
    )
    in_words_only = offer.model_copy(update={"cancellation": "free cancellation until 2026-09-28"})

    def names(dismissed=()) -> list[str]:
        return [concern.name for concern in specialist.concerns(list(dismissed))]

    def measured(stay) -> dict:
        return {concern.name: concern.measure(stay) for concern in specialist.concerns([])}

    assert names() == ["price", "stars", "dates", "nights", "flexibility"]
    assert names(["day"]) == ["price", "stars", "nights", "flexibility"]
    # the flexibility is open to no dismissal
    assert names(["day", "nights"]) == ["price", "stars", "flexibility"]
    # A day moved at each end, two nights more, and no free cancellation; the more stars the better
    assert measured(offer) == {
        "price": 75_000,
        "stars": -4,
        "dates": 2,
        "nights": 2,
        "flexibility": stays_module.NO_FREE_CANCELLATION,
    }
    # graded by the last hour of a free cancellation, in hours before arrival, fewer being better
    assert measured(flexible)["flexibility"] == 48 < measured(semi_flex)["flexibility"] == 336
    assert 336 < stays_module.NO_FREE_CANCELLATION
    # the number decides, never the words
    assert measured(in_words_only)["flexibility"] == stays_module.NO_FREE_CANCELLATION


def test_a_predicate_tests_the_whole_stay_and_an_order_key_on_the_lowest_total_or_the_most_stars_repeats_a_concern():
    offers = [offer_of("Casa A", 3, 70, *ASKED)]
    specialist = stays_module.Stays(request(stay()), offers)
    written = translated(
        soft=[liking("four stars", "normal", predicate("stars", ">=", "4"))],
        order=[
            ordering("total"),
            ordering("stars", "higher"),
            ordering("stars"),
            ordering("nights"),
        ],
    )
    wishes = read(written, specialist.schema(), stays_module.VOCABULARY)

    assert specialist.tested(wishes.soft[0].predicate)(offers[0]) == [3]
    assert [specialist.repeats(key) for key in wishes.keys] == ["price", "stars", None, None]


def test_a_stay_of_the_nights_asked_for_comes_before_a_shorter_or_a_longer_one_at_the_same_price_a_night():
    asked = request(
        stay(
            check_out="2026-10-05", latest_check_out="2026-10-06", earliest_check_out="2026-10-04"
        ),
    )
    # 3, 4, 5 nights
    offers = [
        offer_of("Palácio Verde", 4, 150, date(2026, 10, 1), date(2026, 10, n)) for n in (4, 5, 6)
    ]
    specialist = stays_module.Stays(asked, offers)
    rows = specialist.rows(offers)

    by_value = sorted(rows, key=Order(rows, Wishes(), specialist).row)

    # the nights asked for
    assert [stays_module.nights(row.choices()[0]) for row in by_value][0] == 4
    # An order key on the total still orders by the real total: the shortest stay is the cheapest.
    cheaper = read(
        translated(order=[ordering("total")]), specialist.schema(), stays_module.VOCABULARY
    )
    by_total = sorted(rows, key=Order(rows, cheaper, specialist).row)
    assert [stays_module.nights(row.choices()[0]) for row in by_total] == [3, 4, 5]


def test_the_general_value_weighs_the_price_a_night_the_days_moved_the_nights_and_the_stars_and_leaves_out_what_is_dismissed():
    asked = request(RANGED)
    offer = HotelOffer(
        offer_id="x",
        supplier="Hotel Reservation System",
        city="LIS",
        hotel="Palácio Verde",
        area="Lapa",
        amenities=[],
        stars=4,
        rooms=1,
        room="double",
        check_in=date(2026, 9, 30),
        check_out=date(2026, 10, 5),
        rooms_left=2,
        rate_plan="NONREF",
        cancellation="no refund",
        free_cancellation_until=None,
        total={"amount": "750.00", "currency": "USD"},
        valid_until=GONE,
    )
    candidates = stays_module.Stays(asked, [offer])

    # 150 a night times the 3 nights asked for + 25 a day moved (one each end) + 25 a night
    # more (two) - 50 a star (four); the price and the total stay the real 750
    assert candidates.value(offer, [], []) == 45_000 + 100 * (50 + 50 - 200)
    assert candidates.value(offer, ["day"], []) == 45_000 + 100 * (50 - 200)
    assert candidates.value(offer, ["day", "nights"], []) == 45_000 - 100 * 200
    assert candidates.price(offer) == 75_000


# The ranking, and the plan


async def test_the_plan_holds_the_ranked_stays_in_the_models_order_and_rate_plan_then_the_others(
    model, airline, hotels
):
    model.rank_stays = lambda lines: [
        ranked_stay("R03", "FLEXIBLE", "a dearer hotel"),
        ranked_stay("R01"),
    ]

    plan = await planned_stay(graph(model, airline, hotels))

    first, second, *others = plan.alternatives
    assert (first.offered.hotel, first.fares[0].rate_plan, first.fares[0].total.amount) == (
        "Palácio Verde",
        "FLEXIBLE",
        Decimal("510.00"),
    )
    assert first.label == "Put first for the wishes"
    assert (
        first.rationale
        == "Ranked 1 of 4 by the model for the parties' wishes. It gives up: a dearer hotel."
    )
    assert (second.offered.hotel, second.fares[0].rate_plan) == ("Casa do Bairro", "NONREF")
    assert [(a.offered.hotel, a.fares[0].bases) for a in others] == [
        ("Pensão Central", ["cheapest", "best value"]),
        ("Grande Avenida", []),
    ]
    assert others[1].label == "Another stay"
    # the ranked hotel's other rate plan follows its ranked one
    assert [(f.rate_plan, f.bases) for f in first.fares] == [("FLEXIBLE", []), ("NONREF", [])]


async def test_the_bases_of_a_stay_are_the_cheapest_and_the_best_value_on_the_dates_asked_for(
    model, airline, hotels
):
    plan = await planned_stay(graph(model, airline, hotels), RANGED)

    by_basis = bases_of(plan)
    assert set(by_basis) == {"cheapest", "best value"}  # a stay has no fastest
    cheapest = by_basis["cheapest"][0].offered
    assert (cheapest.hotel, cheapest.check_in, cheapest.check_out) == ("Pensão Central", *ASKED)
    # 210 for three nights, less 100 for its two stars: the first by price against the stars
    best, fare = by_basis["best value"]
    assert best.offered.hotel == "Pensão Central" and fare.bases == ["cheapest", "best value"]
    assert best.label == "Cheapest and best value"


async def test_the_best_value_of_a_stay_is_its_price_against_the_stars_with_no_bar_of_stars(
    model, airline, hotels, monkeypatch
):
    # three nights: 300 less 100, 315 less 150, 480 less 200
    hotel_list = [
        ("Dois Irmãos", "Alfama", 2, 100),
        ("Três Torres", "Baixa", 3, 105),
        ("Quatro Ventos", "Lapa", 4, 160),
    ]
    monkeypatch.setattr(conftest, "HOTELS", hotel_list)

    plan = await planned_stay(graph(model, airline, hotels))

    assert holding(plan, "cheapest")[0].offered.hotel == "Dois Irmãos"
    best, fare = holding(plan, "best value")
    assert (best.offered.hotel, fare.rate_plan) == ("Três Torres", "NONREF")
    assert fare.bases == ["best value"]
    assert best.label == "Best value"
    assert best.rationale == (
        "The best price against the hotel's stars of every stay on the dates asked for."
    )


async def test_a_ranking_naming_rows_or_rate_plans_never_shown_is_read_for_what_it_names_rightly(
    model, airline, hotels
):
    model.rank_stays = lambda lines: [
        ranked_stay("R99"),
        ranked_stay("R01", "ADVANCE"),
        ranked_stay("R02", "FLEXIBLE", "it costs 60.00 more"),
        ranked_stay("R02"),
    ]

    plan = await planned_stay(graph(model, airline, hotels))

    (only,) = [a for a in plan.alternatives if a.rationale.startswith("Ranked")]
    assert (only.offered.hotel, only.fares[0].rate_plan) == ("Grande Avenida", "FLEXIBLE")
    # a figure kept
    assert only.rationale == (
        "Ranked 1 of 4 by the model for the parties' wishes. It gives up: it costs 60.00 more."
    )


async def test_every_alternative_carries_its_offer_as_quoted(model, airline, hotels):
    plan = await planned_stay(graph(model, airline, hotels), RANGED)

    assert plan.alternatives and len(plan.alternatives) <= 64
    for fare in (f for a in plan.alternatives for f in a.fares):
        assert fare.total == fare.offer.price
        assert fare.offer.supplier == "Hotel Reservation System"


# The plan's places after the rows shown, filled for variety

FILLED = (
    "Then, up to the plan's {places} alternatives: "
    "one stay for each hotel and pair of dates not yet among those above, "
    "the two taking turns{fit}, then the next stays; "
    "each the most balanced of those left on price, stars, dates, nights, "
    "terms and the soft wishes together, every measure scaled and summed, with no weights."
)


def test_a_rate_plan_in_two_kinds_of_room_is_two_variants_the_second_named_with_its_room():
    double = offer_of("Casa A", 3, 70, *ASKED)
    twin = offer_of("Casa A", 3, 80, *ASKED).model_copy(update={"offer_id": "twin", "room": "twin"})
    specialist = stays_module.Stays(request(stay()), [double, twin])

    (row,) = specialist.rows([twin, double])

    assert row.variants == {"NONREF": double, "NONREF (twin)": twin}
    assert specialist.line("R01", row, "breaks: nothing") == (
        "R01 | Thu 2026-10-01 to Sun 2026-10-04, 3 nights | H1 Casa A (3 stars; Lapa) | "
        "rooms by rate plan | R01a NONREF (1 double room, 2 left) 210.00; "
        "R01b NONREF (twin) (1 twin room, 2 left) 240.00 | breaks: nothing"
    )


def test_a_rate_plan_whose_terms_differ_by_hotel_is_listed_once_for_each_hotel_offering_it():
    offers = [
        offer_of("Casa A", 3, 70, *ASKED),
        offer_of("Dear C", 5, 200, *ASKED).model_copy(
            update={"cancellation": "no refund, no change of dates"}
        ),
    ]

    assert stays_module.rate_plans_text(offers) == (
        "- NONREF (Casa A): no refund\n- NONREF (Dear C): no refund, no change of dates"
    )


def test_the_axes_of_variety_are_the_hotel_and_the_pair_of_dates_and_a_near_copy_shares_both():
    offer = offer_of("Casa A", 3, 70, *ASKED)
    specialist = stays_module.Stays(request(stay()), [offer])

    assert specialist.variety(offer) == [{"Casa A"}, {ASKED}]
    # another rate plan, at any price
    assert specialist.near_copy(
        offer,
        offer.model_copy(
            update={
                "rate_plan": "FLEXIBLE",
                "total": offer.total.model_copy(update={"amount": Decimal("900.00")}),
            }
        ),
    )
    assert not specialist.near_copy(offer, offer_of("Casa B", 3, 70, *ASKED))  # another hotel
    # other dates
    assert not specialist.near_copy(offer, offer_of("Casa A", 3, 70, ASKED[0], date(2026, 10, 5)))


async def test_the_places_after_the_stays_shown_are_filled_with_the_other_hotels_and_dates_and_the_note_says_so(
    model, airline, hotels, monkeypatch
):
    """Of the 24 rows of four hotels on six pairs of dates, 5 are shown to the ranking: the
    other 19 follow them, first a row of the hotel not yet in the plan, then a row of each of
    the four pairs of dates not yet in it."""
    model.rank_stays = lambda lines: [
        ranked_stay(rows_in(lines)[4], "FLEXIBLE"),
        ranked_stay(rows_in(lines)[1]),
    ]
    every_row_shown = await planned_stay(
        graph(model, airline, hotels, rank_rows=24), RANGED, "[1,1]"
    )

    plan = await planned_stay(graph(model, airline, hotels, rank_rows=5), RANGED)

    opening = next(Formatter().parse(notes.STAYS_FILLED))[0]
    assert opening not in (every_row_shown.note or "")
    assert opening in plan.note  # where the sentence is due
    shown = [
        (line.split(" | ")[2].split(" ")[0], line.split(" | ")[1])
        for line in model.asked[-1][1]["lines"].splitlines()
    ]
    in_plan = [
        (a.offered.hotel, a.offered.check_in, a.offered.check_out) for a in plan.alternatives
    ]
    assert len(shown) == 5 and len(set(in_plan)) == 24  # every row once
    assert [a.rationale.startswith("Ranked") for a in plan.alternatives[:6]] == [
        True,
        True,
        False,
        False,
        False,
        False,
    ]
    # the rate plan chosen by the model
    assert plan.alternatives[0].fares[0].rate_plan == "FLEXIBLE"
    # the hotels missing among the rows shown come first
    assert {hotel for hotel, *_ in in_plan[:9]} == {name for name, *_ in HOTELS}
    pairs = [(check_in, check_out) for _, check_in, check_out in in_plan]
    # of the rows shown and of the missing hotel's row: the dates asked for, and the shortest stay
    shown_pairs = {ASKED, (date(2026, 10, 2), date(2026, 10, 4))}
    # then a row of each pair of dates missing
    assert (set(pairs[:6]), set(pairs[6:10])) == (shown_pairs, set(RANGED_PAIRS) - shown_pairs)
    assert all(a.label in ("Another stay", "Cheapest", "Best value") for a in plan.alternatives[5:])
    assert FILLED.format(places=64, fit="") in plan.note

    monkeypatch.setattr(planner_plan, "CAP", 6)
    one_place = await planned_stay(graph(model, airline, hotels, rank_rows=5), RANGED, "[1,3]")

    assert FILLED.format(places=6, fit=", as many as fit") in one_place.note


# When a model call fails


async def test_no_translation_is_no_filter_and_the_ranking_is_still_asked(model, airline, hotels):
    model.failing = {"translate_stays"}

    plan = await planned_stay(graph(model, airline, hotels))

    assert len(plan.alternatives) == 4 and NOT_TRANSLATED in plan.note
    assert "rank_stays" in model.prompts()


async def test_no_ranking_is_codes_order_and_the_note_says_the_wishes_were_not_weighed(
    model, airline, hotels
):
    model.failing = {"rank_stays"}

    plan = await planned_stay(graph(model, airline, hotels))

    assert STAYS_NOT_RANKED in plan.note
    assert not any(a.rationale.startswith("Ranked") for a in plan.alternatives)
    # Code's order with no wish: the total less 50 a star, so Pensão (210 - 100) comes first.
    assert hotels_of(plan.alternatives) == [
        "Pensão Central",
        "Casa do Bairro",
        "Palácio Verde",
        "Grande Avenida",
    ]


@pytest.mark.parametrize("wanted", [ROUND_TRIP, stay()])
async def test_one_row_alone_is_not_ranked(model, airline, hotels, wanted):
    if wanted["kind"] == "flights":
        model.translation = translated(
            hard=[flights_predicate("airline", "==", "LC"), flights_predicate("stops", "==", "0")]
        )
    else:
        model.stays_translation = translated(hard=[predicate("hotel", "==", "H1")])

    plan = await planned_stay(graph(model, airline, hotels), wanted)

    assert len(plan.alternatives) >= 1
    assert not {"rank_flights", "rank_stays"} & set(model.prompts())


# The price range placed on a stay


AT_MOST_400 = "the total at most 400.00 USD, the limit placed on this item"
AT_LEAST_400 = "the total at least 400.00 USD, the limit placed on this item"


async def test_a_soft_end_of_a_stays_price_range_removes_no_stay_and_marks_those_past_it(
    model, airline, hotels
):
    plan = await planned_stay(graph(model, airline, hotels), price=price_range(400))

    assert len(plan.alternatives) == 4 and plan.unavailable_reason is None  # every hotel
    for alternative in plan.alternatives:
        for fare in alternative.fares:
            past = fare.total.amount > 400
            assert past == (AT_MOST_400 in fare.breaks + alternative.breaks)
    assert model.variables("rank_stays")["soft"] == (
        f"- the highest total placed on this item (normal; read as: {AT_MOST_400} "
        "(total <= 400.00))"
    )


async def test_a_soft_lowest_total_removes_nothing_and_marks_every_fare_below_it(
    model, airline, hotels
):
    plan = await planned_stay(graph(model, airline, hotels), price=price_range(at_least=400))

    assert len(plan.alternatives) == 4
    fares = [(f, a) for a in plan.alternatives for f in a.fares]
    assert {f.total.amount for f, _ in fares} >= {Decimal("210.00"), Decimal("540.00")}
    for fare, alternative in fares:
        below = fare.total.amount < 400
        assert below == (AT_LEAST_400 in fare.breaks + alternative.breaks)


async def test_a_firm_end_of_a_stays_price_range_filters_and_one_leaving_nothing_is_set_aside(
    model, airline, hotels
):
    firm = await planned_stay(
        graph(model, airline, hotels), price=price_range(at_least=400, firm=("at_least",))
    )
    nothing = await planned_stay(
        graph(model, airline, hotels),
        thread="[1,3]",
        price=price_range(100, firm=("at_most",)),
    )

    assert sorted(hotels_of(firm.alternatives)) == ["Grande Avenida", "Palácio Verde"]
    assert all(f.total.amount >= 400 for a in firm.alternatives for f in a.fares)
    assert model.variables("rank_stays")["hard"] == f"{AT_LEAST_400} (total >= 400.00)"
    assert len(nothing.alternatives) == 4  # set aside: the stays are as they were
    assert (
        "No stay met this must of the wishes, so it was set aside: "
        "the total at most 100.00 USD, the limit placed on this item (total <= 100.00)."
    ) in nothing.note


async def test_a_stay_a_little_past_a_soft_limit_is_kept_by_the_cut_where_one_far_past_is_beaten(
    model, airline, hotels, monkeypatch
):
    """Three nights at a limit of 400: Alto at 405, 5 past, has a star more than Baixo at 300,
    so no other stay beats it; Caro at 600, 200 past, is beaten by Baixo on every concern."""
    hotel_list = [
        ("Alto Mar", "Lapa", 4, 135),
        ("Baixo Rio", "Baixa", 3, 100),
        ("Caro Sol", "Chiado", 3, 200),
    ]
    monkeypatch.setattr(conftest, "HOTELS", hotel_list)

    plan = await planned_stay(graph(model, airline, hotels, rank_rows=2), price=price_range(400))

    lines = model.variables("rank_stays")["lines"].splitlines()
    assert sorted(line.split(" | ")[2].split(" (")[0][3:] for line in lines) == [
        "Alto Mar",
        "Baixo Rio",
    ]
    alto = next(line for line in lines if "Alto Mar" in line)
    assert alto.endswith(f"breaks: {AT_MOST_400}")
    assert "code kept the 2 beaten by no other choice" in plan.note
