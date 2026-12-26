"""The three requests of the Booking agent's model, rendered from the prompt files of the
installed package with values formatted by code. Today is 1 February 2027 on the Trip's clock;
the trips travel in March 2027."""

import dataclasses
import logging
import re
import typing
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from booking_agent import requests as requests_module
from booking_agent import trip as trip_module
from booking_agent.catalogue import CLOSEST, EarlierPick, Kept
from booking_agent.prompts import render, text
from booking_agent.requests import (
    PASSED_WHEN_APPROVED,
    merge_request,
    planning_wish,
    propose_request,
    scope_request,
)
from booking_agent.trip import ItemAnswer, ReadWish, Trip
from conftest import ANNA, BEA, CARL, DAVID, J, P, budget, d, flights, flown, limit, stay, stayed
from conftest import trip as trip_of
from travel_agency.events import planning
from travel_agency.events.booking import Items, Party, Pick, Strength, WholeTrip, Wish
from trips import (
    NOW,
    STATED,
    answer_with,
    answered,
    change_requested,
    ids,
    option,
    planned,
    quoted,
    rejected,
    requested,
    selected,
)

# The first measurements ran on one trip of five items and one budget, and their texts said so;
# a request for any other trip says nothing of it.
FIRST_MEASURED = ("five", "the trip's budget", "every such choice")


def line_of(name: str, slot: str) -> str:
    """The one line of the prompt file holding `{slot}`."""
    token = f"{{{slot}}}"
    (line,) = [each for each in text(name).splitlines() if token in each]
    return line


def heading_of(name: str, slot: str) -> str:
    """The heading introducing `{slot}`: the part before `{slot}` on its line, or the line above
    where `{slot}` stands alone."""
    token = f"{{{slot}}}"
    lines = text(name).splitlines()
    (index,) = [i for i, each in enumerate(lines) if token in each]
    if lines[index] == token:
        return lines[index - 1]
    return lines[index].split(token)[0]


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(trip_module, "now", lambda: NOW)


TWO = trip_of(
    flights(1, [P(ANNA)], J(10), J(14)),
    stay(2, [P(ANNA)], 10, 14),
    budgets=[budget(at_most=limit(900, firm=False))],
)
SIX = trip_of(
    flights(1, [P(ANNA)], J(10, 1, 1), J(20)),
    flights(2, [P(DAVID)], J(11, 0, 2), J(20)),
    flights(3, [P(BEA), P(CARL)], J(12), J(18)),
    stay(4, [P(ANNA), P(DAVID)], 10, 15),
    stay(5, [P(BEA), P(CARL)], 12, 18, rooms=2),
    stay(6, [P(ANNA), P(DAVID)], 15, 20),
    budgets=[
        budget(at_most=limit(9000), at_least=limit(2000, firm=False)),
        budget("stay", at_most=limit(4000, firm=False)),
        budget([3], at_most=limit(1500)),
    ],
)
# The parties' words of each trip, by its count of items.
WORDS = {2: "an early flight out", 6: "a hotel near the river; a direct flight for Bea"}


def proposing_turn(requirements, found):
    trip, plans = planned(requirements, found, wishes=_wishes(requirements))
    assert trip.combine(plans, ids=ids) == []
    return trip


def scoping(requirements) -> Trip:
    """A trip opened on a request stating its words, waiting for the scoping turn."""
    trip = Trip(trip_id=1)
    trip.open(requested(requirements, preferences=WORDS[len(requirements.items)]))
    return trip


def _wishes(requirements) -> list[ReadWish]:
    items = [item.item for item in requirements.items]
    return [
        ReadWish(
            wish=wish.strip(),
            asked_by=[ANNA],
            strength="important",
            scope="items",
            items=[ItemAnswer(item=n, applies=n == items[-1], reason="read") for n in items],
        )
        for wish in WORDS[len(requirements.items)].split(";")
    ]


def found_for(requirements) -> dict:
    """Two alternatives of two fares for every item, on the days asked for."""
    found = {}
    for item in requirements.items:
        wanted = item.wanted
        if wanted.kind == "flights":
            days = [j.departure_date for j in wanted.journeys]
            found[item.item] = [flown(days, [300, 340], best=0), flown(days, [280, 320])]
        else:
            found[item.item] = [
                stayed(wanted.check_in, wanted.check_out, [400, 380], best=0),
                stayed(wanted.check_in, wanted.check_out, [420, 390]),
            ]
    return found


@pytest.mark.parametrize("requirements", [TWO, SIX], ids=["two items", "six items"])
def test_no_request_holds_a_constant_of_the_one_trip_measured_first(requirements):
    trip = proposing_turn(requirements, found_for(requirements))
    for request in (scope_request(scoping(requirements)), propose_request(trip)):
        for constant in FIRST_MEASURED:
            assert constant not in request.lower()
    assert "{" not in propose_request(trip) and "}" not in propose_request(trip)


def test_every_prompt_renders_from_the_installed_package_with_the_agents_variables():
    trip = proposing_turn(SIX, found_for(SIX))
    assert scope_request(scoping(SIX)).startswith(text("scope").splitlines()[0])
    merged = merge_request(merging(NAMED, NAMED_WISHES, preferences="a pool"))
    assert merged.startswith(text("merge").splitlines()[0]) and "{" not in merged
    assert propose_request(trip).startswith(text("propose").splitlines()[0])
    assert all(isinstance(wish, planning.Wish) for wish in trip.brief(6).wishes)  # fields
    with pytest.raises(KeyError):
        render("propose")  # a variable missing from the caller fails, never renders empty
    with pytest.raises(ValueError, match="written nowhere in scope: rooms"):
        render("scope", parties="", items="", text="", rooms="")  # nor one the file lacks
    with pytest.raises(KeyError, match="changed_items"):
        render("merge", parties="", items="", text="", writer="", wishes="", wish_reading="")


def test_a_scoping_request_holds_no_budget():
    said = scope_request(scoping(SIX))
    assert "a hotel near the river; a direct flight for Bea" in said
    assert "9,000" not in said and "1,500" not in said and "budget" not in said.lower()
    assert "4. a stay in LIS for Party 1 and Party 2" in said


def test_the_proposing_request_names_no_other_tool():
    trip = proposing_turn(TWO, found_for(TWO))
    said = " ".join(propose_request(trip).split())
    assert "`price`" not in said and "two passes" not in said


def test_a_sentence_about_something_absent_is_left_out():
    trip = proposing_turn(TWO, found_for(TWO))
    said = propose_request(trip)
    assert heading_of("propose", "cut") not in said  # nothing was cut
    assert heading_of("propose", "rejected") not in said
    assert heading_of("propose", "earlier") not in said
    assert heading_of("propose", "cause") not in said


@pytest.mark.parametrize("cause", ["nothing further found", "a new cause"])
def test_a_proposing_turn_of_a_cause_the_request_does_not_name_raises(cause):
    trip = proposing_turn(TWO, found_for(TWO))
    trip._proposing = dataclasses.replace(trip.proposing, cause=cause)
    with pytest.raises(ValueError, match=cause):
        propose_request(trip)


def test_the_request_shows_every_budget_with_its_firmness_and_codes_combinations_priced():
    trip = proposing_turn(SIX, found_for(SIX))
    said = propose_request(trip)
    budgets = said.split(heading_of("propose", "budgets"))[1].split(heading_of("propose", "items"))[
        0
    ]
    assert budgets.splitlines()[1:4] == [
        (
            "  the budget on the whole trip: a firm highest total of 9,000.00 USD and a soft "
            "lowest total of 2,000.00 USD"
        ),
        "  the budget on the stays: a soft highest total of 4,000.00 USD",
        "  the budget on item 3: a firm highest total of 1,500.00 USD",
    ]
    assert not re.search(r"budget \d", said)  # a budget is named by what it covers
    computed = said.split(heading_of("propose", "computed"))[1]
    assert re.search(r"  the cheapest[^:\n]*: (\d-\d\d[a-d] ){5}\d-\d\d[a-d]: total ", computed)
    assert said.rstrip().splitlines()[-1].startswith("    6-02")  # the catalogue last


def test_plans_of_more_alternatives_than_the_cap_show_each_items_first_with_codes_four_kept(
    caplog,
):
    """At a cap of 80, two items of 64 alternatives each show 40 each: the first ones in
    planning's order, and the alternatives of code's four combinations of a trip never
    approved, placed last here."""
    requirements = trip_of(flights(1, [P(ANNA)], J(10, 0, 1), J(14)), stay(2, [P(ANNA)], 10, 14))
    out = [flown([d(10), d(14)], [500 - n], [60 + n, 60]) for n in range(60)] + [
        flown([d(11), d(14)], [100], [200, 200]),  # 1-61: the cheapest, a day late
        flown([d(10), d(14)], [150], [200, 200]),  # 1-62: the cheapest on the days asked for
        flown([d(10), d(14)], [460], [20, 20]),  # 1-63: the fastest
        flown([d(10), d(14)], [470], [300, 300], best=0),  # 1-64: of best value
    ]
    stays = [stayed(d(10), d(14), [900 - n]) for n in range(61)] + [
        stayed(d(11), d(14), [150]),  # 2-62: the cheapest, a day late
        stayed(d(10), d(14), [200]),  # 2-63: the cheapest on the days asked for
        stayed(d(10), d(14), [800], best=0),  # 2-64: of best value
    ]
    trip, plans = planned(requirements, {1: out, 2: stays})
    with caplog.at_level(logging.INFO):
        assert trip.combine(plans, cap=80, ids=ids) == []

    said = propose_request(trip)
    counts = "item 1, 40 of 64 shown; item 2, 40 of 64 shown"
    cut_line = line_of("propose", "cut").format(cut=counts)
    catalogue_heading = heading_of("propose", "catalogue")
    assert f"{cut_line}\n\n{catalogue_heading}" in said  # the cut, recorded
    assert counts in caplog.text
    catalogue = said.split(catalogue_heading)[1]
    shown = re.findall(r"^  (\d-\d\d): ", catalogue, flags=re.MULTILINE)
    assert len(shown) == 80
    assert [code for code in shown if code.startswith("1-")] == [
        *(f"1-{n:02d}" for n in range(1, 37)),
        "1-61",
        "1-62",
        "1-63",
        "1-64",
    ]
    assert [code for code in shown if code.startswith("2-")] == [
        *(f"2-{n:02d}" for n in range(1, 38)),
        "2-62",
        "2-63",
        "2-64",
    ]
    computed = said.split(heading_of("propose", "computed"))[1]
    assert "  the cheapest: 1-61a 2-62a: total 250.00 USD" in computed
    assert "  the cheapest on the dates asked for: 1-62a 2-63a: total 350.00 USD" in computed
    assert "  the fastest: 1-63a 2-63a: total 660.00 USD" in computed
    assert "  the one of best-value fares: 1-64a 2-64a: total 1,270.00 USD" in computed


def test_the_request_of_a_reopened_trip_names_each_earlier_pick_with_its_facts():
    """A pick with its fare gone is shown with what it was; the reason of the change since the
    approval and every rejection's reason are shown too."""
    requirements = trip_of(flights(1, [P(ANNA)], J(10), J(14)), stay(2, [P(ANNA)], 10, 14))
    found = {
        1: [
            quoted(flown([d(10), d(14)], [300, 340], best=0), "f-1", "f-2"),
            quoted(flown([d(10), d(14)], [280]), "f-3"),
        ],
        2: [
            quoted(stayed(d(10), d(14), [400, 380], best=0), "h-1", "h-2"),
            quoted(stayed(d(10), d(14), [420]), "h-3"),
        ],
    }
    trip, plans = planned(requirements, found)
    trip.combine(plans, ids=ids)
    trip.present([option("1-01a", "2-01a"), option("1-02a", "2-02a")])
    trip.reject(rejected(trip, 1, "the hotel is too far out"))
    trip.combine(plans, ids=ids)
    trip.present([option("1-01b", "2-01b")])
    trip.approve(selected(trip, 2), ids=ids)
    later = requirements.model_copy(update={"budgets": [budget([2], at_most=limit(395))]})
    trip.change(change_requested(trip, later, reason="the hotel must cost less"))
    (again,) = trip.request_planning(plans, reason="the hotel must cost less", ids=ids)
    gone = quoted(stayed(d(10), d(14), [390]), "h-9")  # the earlier hotel's rate is gone
    plans.append(trip.record_answer(answered(again, gone)))
    assert trip.combine(plans, ids=ids) == []

    said = propose_request(trip)
    earlier = said.split(heading_of("propose", "earlier"))[1]
    earlier = earlier.split("\n\n")[0]
    assert (
        "  item 1: 1-01b, journey 1 on 2027-03-10: WW401 JFK 08:00 to LIS 09:00, nonstop" in earlier
    )
    assert (
        "  item 2: its fare is no longer offered, but the same hotel still is, on the same dates "
        "with as many rooms, as 2-01; it was Hotel Alfama, 4 stars, Alfama, amenities: none "
        "stated; check-in 2027-03-10, check-out 2027-03-14, 1 room; double room, rate FLEXIBLE, "
        "free until the day before"
    ) in earlier
    changes = said.split(heading_of("propose", "changes"))[1].split("\n\n")[0]
    assert changes == "\n  the hotel must cost less"
    reasons = said.split(heading_of("propose", "rejections"))[1].split("\n\n")[0]
    assert reasons == "\n  2027-02-01 09:30 UTC, before the approval: the hotel is too far out"


def test_the_line_of_an_earlier_pick_tells_its_fare_gone_from_its_flights_or_hotel_gone():
    flown_then, slept = flown([d(10), d(14)], [300]), stayed(d(10), d(14), [400])
    picks = [
        Pick(item=item, offered=each.offered, fare=each.fares[0])
        for item, each in ((1, flown_then), (2, slept))
    ]

    def lines(**found) -> list[str]:
        """The line of each pick, without what the pick was."""
        earlier = [EarlierPick(pick=pick, **{"place": None, **found}) for pick in picks]
        said = requests_module._earlier_lines(TWO, earlier)
        facts = [requests_module._pick_facts(pick) for pick in picks]
        assert all(line.endswith(was) for line, was in zip(said, facts, strict=True))
        return [line.removesuffix(was) for line, was in zip(said, facts, strict=True)]

    assert lines(place=(4, 1)) == ["item 1: 1-05b, ", "item 2: 2-05b, "]
    assert lines(alternative=2) == [
        "item 1: its fare is no longer offered, but the same flights still are, on the same days, "
        "as 1-03; it was ",
        "item 2: its fare is no longer offered, but the same hotel still is, on the same dates "
        "with as many rooms, as 2-03; it was ",
    ]
    assert lines() == [
        "item 1: its flights are no longer offered together on the same days; it was ",
        "item 2: its hotel is no longer offered on the same dates with as many rooms; it was ",
    ]


def approved_then_lowered(reject: bool) -> Trip:
    """A trip approved with its flights and its flexible hotel rate, then reopened by a firm
    limit reached by another rate of the same hotel, its proposing turn open; with `reject`,
    after a proposal on these requirements was rejected."""
    requirements = trip_of(flights(1, [P(ANNA)], J(10), J(14)), stay(2, [P(ANNA)], 10, 14))
    hotel = quoted(stayed(d(10), d(14), [400, 380]), "h-1", "h-2")
    saver = hotel.fares[1].model_copy(update={"rate_plan": "SAVER"})
    found = {
        1: [
            quoted(flown([d(10), d(14)], [300]), "f-1"),
            quoted(flown([d(10), d(14)], [100], [90, 90]), "f-2"),
        ],
        2: [
            hotel.model_copy(update={"fares": [hotel.fares[0], saver]}),
            quoted(stayed(d(10), d(14), [200]), "h-3"),
        ],
    }
    found[1][1] = found[1][1].model_copy(update={"offered": flown_as("WW", "777", found[1][1])})
    elsewhere = found[2][1].offered.model_copy(update={"hotel": "Hotel Chiado"})
    found[2][1] = found[2][1].model_copy(update={"offered": elsewhere})
    trip, plans = planned(requirements, found)
    trip.combine(plans, ids=ids)
    trip.present([option("1-01a", "2-01a")])
    trip.approve(selected(trip, 1), ids=ids)
    lower = requirements.model_copy(update={"budgets": [budget(at_most=limit(690))]})
    assert trip.change(change_requested(trip, lower)) is None
    assert trip.request_planning(plans, ids=ids) == []
    assert trip.combine(plans, ids=ids) == []
    if reject:
        trip.present([option("1-01a", "2-02a")])
        trip.reject(rejected(trip, 2, "not that hotel"))
        assert trip.combine(plans, ids=ids) == []
    return trip


def flown_as(carrier: str, number: str, alternative):
    """The flights of an alternative, every one under the number given."""
    journeys = [
        journey.model_copy(
            update={
                "segments": [
                    s.model_copy(update={"carrier": carrier, "number": number})
                    for s in journey.segments
                ]
            }
        )
        for journey in alternative.offered.journeys
    ]
    return alternative.offered.model_copy(update={"journeys": journeys})


def test_the_request_of_a_reopened_trip_shows_the_closest_combination_with_what_it_keeps():
    said = propose_request(approved_then_lowered(reject=False))
    computed = said.split(heading_of("propose", "computed"))[1].split("\n\n")[0].splitlines()
    assert computed[-1] == (
        "  the closest to the option approved earlier: 1-01a 2-01b: total 680.00 USD; the budget "
        "on the whole trip, 680.00 USD, 10.00 USD below its firm highest total of 690.00 USD; "
        "beside the option approved: item 1, the pick approved; item 2, the same hotel on other "
        "terms"
    )
    assert sum("the option approved" in line for line in computed) == 1


def test_the_closest_line_names_the_items_held_to_marks_with_the_wishes_stated_since():
    trip = approved_then_lowered(reject=False)
    computed = trip.proposing.catalogue.computed[-1]
    line = requests_module._computed_line(trip.requirements, computed)
    assert "since the approval" not in line
    held = dataclasses.replace(computed, held_to_marks={1: ("w10",), 2: ("w2", "w10")})
    before, after = line.split("beside the option approved")
    assert requests_module._computed_line(trip.requirements, held) == (
        f"{before}for w2 and w10, stated or changed since the approval, code counted the broken "
        "wishes on items 1 and 2 together: no combination within the limits has fewer; beside the "
        f"option approved{after}"
    )
    alone = dataclasses.replace(computed, held_to_marks={2: ("w2",)})
    assert (
        "; for w2, stated or changed since the approval, code counted the broken wishes on item 2: "
        "no combination within the limits has fewer; "
    ) in requests_module._computed_line(trip.requirements, alone)


def test_a_reopened_trip_holding_a_rejected_option_computes_and_shows_no_closest_combination():
    """Code reads no word, so it cannot tell which pick a rejection speaks against. The option
    approved and the option rejected are shown; and a later change, whose revision holds no
    rejected option, has the closest combination again."""
    trip = approved_then_lowered(reject=True)
    assert trip.proposing.answers.valid and trip.proposing.answers.closest is None
    said = propose_request(trip)
    assert CLOSEST not in said
    assert "beside the option approved" not in said
    assert heading_of("propose", "earlier") in said and heading_of("propose", "rejected") in said

    plans = list(trip.proposing.plans.values())
    lower = trip.requirements.model_copy(update={"budgets": [budget(at_most=limit(685))]})
    trip.propose_unanswered()
    assert trip.change(change_requested(trip, lower, id="change-2")) is None
    trip.request_planning(plans, ids=ids)
    assert trip.combine(plans, ids=ids) == []
    assert "the closest to the option approved earlier: 1-01a 2-01b" in propose_request(trip)


def approved_past_a_liking() -> tuple[Trip, list]:
    """A trip approved at 700.00 past a liking of 600.00, then planned again for a night more:
    the hotel approved is there at 500.00, and another at 200.00. Its plans too."""
    requirements = trip_of(
        flights(1, [P(ANNA)], J(10), J(14)),
        stay(2, [P(ANNA)], 10, 14),
        budgets=[budget(at_most=limit(600, firm=False))],
    )
    found = {
        1: [quoted(flown([d(10), d(14)], [300]), "f-1")],
        2: [quoted(stayed(d(10), d(14), [400, 380]), "h-1", "h-2")],
    }
    trip, plans = planned(requirements, found)
    trip.combine(plans, ids=ids)
    trip.present([option("1-01a", "2-01a")])
    trip.approve(selected(trip, 1), ids=ids)
    longer = [flights(1, [P(ANNA)], J(10), J(15)), stay(2, [P(ANNA)], 10, 15)]
    assert (
        trip.change(change_requested(trip, requirements.model_copy(update={"items": longer})))
        is None
    )
    asked = trip.request_planning(plans, ids=ids)
    hotel = stayed(d(10), d(15), [200])
    elsewhere = hotel.offered.model_copy(update={"hotel": "Hotel Chiado"})
    again = {
        1: [quoted(flown([d(10), d(15)], [310]), "f-9")],
        2: [
            quoted(hotel.model_copy(update={"offered": elsewhere}), "h-8"),
            quoted(stayed(d(10), d(15), [500]), "h-9"),
        ],
    }
    plans = answer_with(trip, asked, again)
    assert trip.combine(plans, ids=ids) == []
    return trip, plans


def kept_after(moved_home: int, *again) -> str:
    """What the request says is kept of a ticket approved, WW610 on the 10th and WW620 on the
    14th, and of the hotel approved beside it, once the flight home and the stay's end are asked
    for on another day and the flights given are the ones planned."""
    asked = trip_of(flights(1, [P(ANNA)], J(10), J(14)), stay(2, [P(ANNA)], 10, 14))
    found = {
        1: [quoted(numbered("610", "620", flown([d(10), d(14)], [300])), "f-1")],
        2: [quoted(stayed(d(10), d(14), [400, 420]), "h-1", "h-2")],
    }
    trip, plans = planned(asked, found)
    trip.combine(plans, ids=ids)
    trip.present([option("1-01a", "2-01a")])
    trip.approve(selected(trip, 1), ids=ids)
    items = [
        flights(1, [P(ANNA)], J(10), J(moved_home)),
        stay(2, [P(ANNA)], 10, moved_home),
    ]
    later = change_requested(trip, asked.model_copy(update={"items": items}))
    assert trip.change(later) is None
    hotel = quoted(stayed(d(10), d(moved_home), [500, 510]), "h-8", "h-9")
    answers = {1: [quoted(each, f"f-{n}") for n, each in enumerate(again, 8)], 2: [hotel]}
    plans = answer_with(trip, trip.request_planning(plans, ids=ids), answers)
    assert trip.combine(plans, ids=ids) == []
    computed = propose_request(trip).split(heading_of("propose", "computed"))[1].split("\n\n")[0]
    (line,) = [each for each in computed.splitlines() if CLOSEST in each]
    return line.split("beside the option approved: ")[1]


def numbered(out: str, home: str, alternative):
    """The flights of an alternative under the numbers given, one a journey."""
    journeys = [
        j.model_copy(update={"segments": [j.segments[0].model_copy(update={"number": number})]})
        for j, number in zip(alternative.offered.journeys, (out, home), strict=True)
    ]
    offered = alternative.offered.model_copy(update={"journeys": journeys})
    return alternative.model_copy(update={"offered": offered})


THE_HOTEL = (
    "item 2, the same hotel on other days or with another number of rooms, on the same terms"
)


def test_the_request_tells_the_journeys_of_an_item_apart_where_one_flight_alone_is_kept():
    """The flight out is kept on a dearer ticket, and the flight home is another."""
    cheaper = numbered("930", "940", flown([d(10), d(15)], [200]))
    kept = numbered("610", "940", flown([d(10), d(15)], [600]))
    assert kept_after(15, cheaper, kept) == (
        "item 1, journey 1, the same flight on the same terms; item 1, journey 2, another flight; "
        + THE_HOTEL
    )


def test_the_request_tells_a_flight_kept_on_another_day_from_the_flight_kept_on_its_day():
    same_numbers = numbered("610", "620", flown([d(10), d(15)], [600]))
    assert kept_after(15, same_numbers) == (
        "item 1, journey 1, the same flight on the same terms; item 1, journey 2, the same flight "
        "on another day, on the same terms; " + THE_HOTEL
    )


@pytest.mark.parametrize(
    ("keeps", "words"),
    [
        ("the same flight", "the same flight on the same terms"),
        ("other terms", "the same flight on other terms"),
        ("other days or rooms", "the same flight on another day, on the same terms"),
        ("other days or rooms, on other terms", "the same flight on another day, on other terms"),
        ("another flight", "another flight"),
        ("no earlier flight", "no earlier flight"),
    ],
)
def test_what_is_kept_of_one_journey_is_said_of_one_flight(keeps, words):
    kept = Kept(3, keeps, journey=2)
    assert requests_module._kept(kept, "flights") == f"item 3, journey 2, {words}"


PASSED_THEN = (
    "\n  the budget on the whole trip: a soft highest total of 600.00 USD (already passed by the "
    "option approved, and unchanged since)"
)


def budgets_said(trip: Trip) -> str:
    return propose_request(trip).split(heading_of("propose", "budgets"))[1].split("\n\n")[0]


def test_a_limit_passed_by_the_option_approved_is_said_and_does_not_replace_its_picks():
    trip, _ = approved_past_a_liking()
    assert budgets_said(trip) == PASSED_THEN
    computed = propose_request(trip).split(heading_of("propose", "computed"))[1]
    assert computed.split("\n\n")[0].splitlines()[-1] == (
        "  the closest to the option approved earlier: 1-01a 2-02a: total 810.00 USD; the budget "
        "on the whole trip, 810.00 USD, past its soft highest total of 600.00 USD by 210.00 USD; "
        "beside the option approved: item 1, journey 1, the same flight on the same terms; item 1, "
        "journey 2, the same flight on another day, on the same terms; item 2, the same hotel on other days or with another number of rooms, on the same terms"
    )


def test_a_hotel_gone_from_its_days_is_replaced_where_no_date_and_no_room_changed():
    """A stay ending on the 14th or a day later: a budget alone changed, and the hotel approved is
    left for a night more alone, at 210.00. Another at 220.00 is there on the days approved. Then
    the dates change, and the hotel approved comes first."""
    requirements = trip_of(stay(1, [P(ANNA)], 10, 14, latest_check_out=15))
    trip, plans = planned(
        requirements, {1: [quoted(stayed(d(10), d(14), [200, 205]), "h-1", "h-2")]}
    )
    trip.combine(plans, ids=ids)
    trip.present([option("1-01a")])
    trip.approve(selected(trip, 1), ids=ids)
    chiado = stayed(d(10), d(14), [220])
    elsewhere = chiado.offered.model_copy(update={"hotel": "Hotel Chiado"})
    left = [
        quoted(chiado.model_copy(update={"offered": elsewhere}), "h-8"),
        quoted(of_plan("SAVER", stayed(d(10), d(15), [210])), "h-9"),
    ]

    def closest_after(changed) -> str:
        assert (
            trip.change(change_requested(trip, changed, id=f"change-{len(trip.revisions)}")) is None
        )
        found = answer_with(trip, trip.request_planning(plans, ids=ids), {1: left})
        assert found and trip.combine(found, ids=ids) == []
        said = propose_request(trip).split(heading_of("propose", "computed"))[1].split("\n\n")[0]
        (line,) = [each for each in said.splitlines() if CLOSEST in each]
        return line

    budgets = [budget([1], at_most=limit(900))]
    said = closest_after(requirements.model_copy(update={"budgets": budgets}))
    assert not trip.dates_or_rooms_changed_since_approval
    assert "1-01a" in said and said.endswith("beside the option approved: item 1, another pick")

    trip.propose_unanswered()
    later = trip_of(stay(1, [P(ANNA)], 10, 15, earliest_check_out=14), budgets=budgets)
    said = closest_after(later)
    assert trip.dates_or_rooms_changed_since_approval
    assert "1-02a" in said and said.endswith("another number of rooms, on other terms")


def of_plan(rate_plan: str, alternative):
    """The hotel with every fare on the rate plan given."""
    fares = [fare.model_copy(update={"rate_plan": rate_plan}) for fare in alternative.fares]
    return alternative.model_copy(update={"fares": fares})


def test_a_limit_passed_by_the_option_approved_is_said_after_a_rejection_too():
    trip, plans = approved_past_a_liking()
    trip.present([option("1-01a", "2-02a")])
    trip.reject(rejected(trip, 2, "not that hotel"))
    assert trip.combine(plans, ids=ids) == []
    assert trip.proposing.answers.closest is None
    assert budgets_said(trip) == PASSED_THEN


@pytest.mark.parametrize("changed", [limit(620, firm=False), limit(600)], ids=["raised", "firm"])
def test_a_limit_changed_since_the_approval_is_not_said_to_be_passed_by_it(changed):
    trip, plans = approved_past_a_liking()
    trip.propose_unanswered()
    later = trip.requirements.model_copy(update={"budgets": [budget(at_most=changed)]})
    assert trip.change(change_requested(trip, later, id="change-2")) is None
    assert trip.request_planning(plans, ids=ids) == []
    assert trip.combine(plans, ids=ids) == []
    assert trip.accepted is not None and PASSED_WHEN_APPROVED not in propose_request(trip)
    assert trip.dates_or_rooms_changed_since_approval  # by the change before, a night more
    if not changed.firm:
        closest = trip.proposing.answers.closest
        assert [choice.alternative for choice in closest.choices] == [0, 0]  # within 620.00


def test_a_trip_never_approved_shows_no_closest_combination():
    trip = proposing_turn(TWO, found_for(TWO))
    assert trip.proposing.answers.closest is None
    said = propose_request(trip)
    assert CLOSEST not in said and PASSED_WHEN_APPROVED not in said
    assert not trip.dates_or_rooms_changed_since_approval


def test_the_codes_of_the_request_name_the_fare_by_its_place():
    trip = proposing_turn(TWO, found_for(TWO))
    catalogue = propose_request(trip).split(heading_of("propose", "catalogue"))[1]
    assert "  1-01: journey 1 on 2027-03-10" in catalogue
    assert (
        "    1-01a: journeys 1, 2 on one ticket, no refund. Total 300.00 USD. Bases: best value."
    ) in catalogue
    assert (
        "    2-02b: double room, rate FLEXIBLE, free until the day before. Total 390.00 USD."
    ) in catalogue


def rejected_then_planned_again(monkeypatch, found_again):
    """A trip of a flight and a stay whose option was rejected; the stay's offers lapse, and it
    is planned again with the alternatives given before the next turn opens."""
    requirements = trip_of(flights(1, [P(ANNA)], J(10), J(14)), stay(2, [P(ANNA)], 10, 14))
    soon = NOW + timedelta(hours=1)
    found = {
        1: [quoted(flown([d(10), d(14)], [300, 340], best=0), "f-1", "f-2")],
        2: [quoted(stayed(d(10), d(14), [400, 380], best=0), "h-1", "h-2", valid_until=soon)],
    }
    trip, plans = planned(requirements, found)
    trip.combine(plans, ids=ids)
    trip.present([option("1-01a", "2-01a")])
    trip.reject(rejected(trip, 1, "the hotel is too far out"))
    monkeypatch.setattr(trip_module, "now", lambda: NOW + timedelta(hours=2))
    (again,) = trip.combine(plans, ids=ids)
    plans.append(trip.record_answer(answered(again, *found_again)))
    assert trip.combine(plans, ids=ids) == []
    return propose_request(trip)


def test_a_rejected_option_is_shown_by_its_fares_codes_in_the_plans_in_force(monkeypatch):
    later = NOW + timedelta(days=1)
    moved = [
        quoted(stayed(d(10), d(14), [420]), "h-7", valid_until=later),
        quoted(stayed(d(10), d(14), [400]), "h-1", valid_until=later),  # the hotel rejected
    ]
    said = rejected_then_planned_again(monkeypatch, moved)
    shown = said.split(heading_of("propose", "rejected"))[1].splitlines()[1]
    assert shown == "  1-01a 2-02a: the hotel is too far out"  # its code now, never 2-01a


def test_a_rejected_fare_gone_from_the_plans_is_shown_by_what_it_was(monkeypatch):
    later = NOW + timedelta(days=1)
    gone = [quoted(stayed(d(10), d(14), [420]), "h-7", valid_until=later)]
    said = rejected_then_planned_again(monkeypatch, gone)
    shown = said.split(heading_of("propose", "rejected"))[1].splitlines()[1]
    assert shown == (
        "  1-01a; item 2, no longer in the plans: Hotel Alfama, 4 stars, Alfama, amenities: none "
        "stated; check-in 2027-03-10, check-out 2027-03-14, 1 room; double room, rate FLEXIBLE, "
        "free until the day before: the hotel is too far out"
    )


# --- the scoping request


NAMES = {ANNA: "Anna", DAVID: "David", BEA: "Bea", CARL: "Carl"}
NAMED = SIX.model_copy(
    update={"parties": [p.model_copy(update={"name": NAMES[p.party]}) for p in SIX.parties]}
)


def test_the_scoping_request_names_the_party_writing_after_the_items():
    trip = Trip(trip_id=1)
    trip.open(requested(NAMED, preferences=WORDS[6], written_by=DAVID))
    said = scope_request(trip)
    writer_line = line_of("scope", "writer").format(writer="party 2, David")
    assert said.endswith(
        "  6. a stay in LIS for Anna and David: check-in 2027-03-15, check-out 2027-03-20, "
        "2 rooms\n\n"
        f"{writer_line}\n\n"
        f"{heading_of('scope', 'text')}\n"
        "a hotel near the river; a direct flight for Bea\n"
    )


def test_a_scoping_request_with_no_writer_leaves_the_writers_line_out():
    said = scope_request(scoping(SIX))
    assert heading_of("scope", "writer") not in said and "\n\n\n" not in said
    assert said.endswith(
        "check-out 2027-03-20, 2 rooms\n\n"
        f"{heading_of('scope', 'text')}\n"
        "a hotel near the river; a direct flight for Bea\n"
    )


def test_the_scoping_request_shows_the_words_without_the_spaces_at_their_ends():
    trip = Trip(trip_id=1)
    trip.open(requested(SIX, preferences="  a hotel near the river\n "))
    assert scope_request(trip).endswith(f"{heading_of('scope', 'text')}\na hotel near the river\n")


# --- a wish as planning reads it


def on(words: str, strength: str = "important", *items: int) -> Wish:
    """A wish in force with the words given: on the items named, or across the trip."""
    where = Items(kind="items", items=list(items)) if items else WholeTrip(kind="trip")
    return Wish(id="w1", words=words, asked_by=[ANNA], applies_to=where, strength=strength)


def test_a_wish_reaches_planning_as_its_words_its_strength_and_where_it_is_judged():
    """Booking's own wish mapped to planning's by an exhaustive match: a wish on items is judged
    on the item, a wish on the trip across the whole, and planning declares its own strengths,
    so a member added on either side fails where the two meet."""
    assert planning_wish(on("a nonstop flight", "must", 1)) == planning.Wish(
        words="a nonstop flight", strength="must", judged="item"
    )
    assert planning_wish(on("land together", "nice to have")) == planning.Wish(
        words="land together", strength="nice to have", judged="whole"
    )
    strengths = typing.get_args(planning.Wish.model_fields["strength"].annotation)
    assert set(typing.get_args(Strength)) == set(strengths)
    nowhere = Wish.model_construct(
        id="w1",
        words="a view",
        asked_by=[ANNA],
        applies_to=SimpleNamespace(kind="party"),
        strength="important",
    )
    with pytest.raises(ValueError, match="party"):
        planning_wish(nowhere)


# --- the proposing request: the words said, and the wishes in force


def between(said: str, start: str, end: str) -> str:
    return said.split(start)[1].split(end)[0]


def test_the_proposing_request_shows_each_text_said_on_a_numbered_line_in_the_order_said():
    trip, plans = planned(TWO, found_for(TWO), wishes=_wishes(TWO))
    for words in ("a window seat", "  and a late checkout\n"):
        assert trip.change(change_requested(trip, TWO, preferences=words)) is None
        trip.merge_unanswered()
    plans += answer_with(trip, trip.request_planning(plans, ids=ids), found_for(TWO))
    assert trip.combine(plans, ids=ids) == []
    said = propose_request(trip)
    assert between(said, heading_of("propose", "text"), heading_of("propose", "scoped")) == (
        "\n  1. an early flight out\n  2. a window seat\n  3. and a late checkout\n\n"
    )


def test_the_proposing_request_shows_one_text_said_as_it_is_and_none_as_none():
    words_said = heading_of("propose", "text")
    in_force = heading_of("propose", "scoped")
    said = propose_request(proposing_turn(TWO, found_for(TWO)))
    assert between(said, words_said, in_force) == "\nan early flight out\n\n"
    trip, plans = planned(TWO, found_for(TWO))
    assert trip.combine(plans, ids=ids) == []
    said = propose_request(trip)
    assert between(said, words_said, "\n\n") == "\nnone"
    assert in_force not in said  # no wish in force, so the heading's line is left out


def test_the_proposing_request_shows_the_one_text_said_without_the_spaces_at_its_ends():
    trip = Trip(trip_id=1)
    trip.open(requested(TWO, preferences="  an early flight out \n"))
    trip.scope_wishes(_wishes(TWO))
    plans = answer_with(trip, trip.request_planning(ids=ids), found_for(TWO))
    assert trip.combine(plans, ids=ids) == []
    said = propose_request(trip)
    assert (
        between(said, heading_of("propose", "text"), heading_of("propose", "scoped"))
        == "\nan early flight out\n\n"
    )


def test_the_proposing_request_shows_each_wish_in_force_under_its_id_with_strength_and_parties():
    def wish(words, asked_by, strength, *applying):
        if not applying:
            return ReadWish(
                wish=words, asked_by=asked_by, strength=strength, scope="trip", items=[]
            )
        answers = [ItemAnswer(item=n, applies=n in applying, reason="read") for n in range(1, 7)]
        return ReadWish(
            wish=words, asked_by=asked_by, strength=strength, scope="items", items=answers
        )

    wishes = [
        wish("Anna only flies nonstop", [ANNA], "must", 1, 4),
        wish("a hotel near the river", [CARL, ANNA, BEA], "nice to have", 5),
        wish("landing together", [DAVID, ANNA], "important"),
    ]
    trip, plans = planned(NAMED, found_for(NAMED), wishes=wishes)
    assert trip.combine(plans, ids=ids) == []
    shown = between(propose_request(trip), heading_of("propose", "scoped"), "\n\n")
    assert shown.splitlines()[1:] == [
        "  w1 (must; asked by party 1, Anna): Anna only flies nonstop: items 1 and 4",
        "  w2 (nice to have; asked by parties 1, 3 and 4, Anna, Bea and Carl): a hotel near the "
        "river: item 5",
        "  w3 (important; asked by parties 1 and 2, Anna and David): landing together: the whole "
        "option",
    ]


# --- the proposing request of a reopened trip: what was said before the approval, and since


def said_of(trip: Trip) -> dict[str, list[str]]:
    """The lines of a proposing request about what the parties said: their words about their
    wishes, the reasons of the rejections, and those of the changes; empty for a heading left
    out."""
    said = propose_request(trip)
    blocks = {}
    for slot in ("text", "rejections", "change", "changes"):
        heading = heading_of("propose", slot)
        assert said.count(heading) <= 1
        found = between(said, heading, "\n\n") if heading in said else ""
        blocks[slot] = [line for line in found.split("\n") if line]
    return blocks


def propose_again(trip: Trip, plans: list) -> list:
    """The items due planned again and the proposing turn opened; every plan so far."""
    plans = plans + answer_with(trip, trip.request_planning(plans, ids=ids), found_for(TWO))
    assert trip.combine(plans, ids=ids) == []
    return plans


def change_stated(trip: Trip, reason: str, words: str = "", **change) -> None:
    """A change of nothing but the reason, the words and the wishes given, its merge ended."""
    stated = change_requested(trip, TWO, preferences=words, reason=reason, **change)
    assert trip.change(stated) is None
    if trip.merge_due:
        trip.merge_unanswered()


def approved_after_a_rejection(wishes=()) -> tuple[Trip, list]:
    """A trip whose first proposal was rejected and whose second was approved, on one revision."""
    trip, plans = planned(TWO, found_for(TWO), wishes=wishes)
    assert trip.combine(plans, ids=ids) == []
    trip.present([option("1-01a", "2-01a")])
    trip.reject(rejected(trip, 1, "too early"))
    assert trip.combine(plans, ids=ids) == []
    trip.present([option("1-02a", "2-01b")])
    trip.approve(selected(trip, 2), ids=ids)
    assert trip.status == "approved"
    return trip, plans


def test_a_reopened_trips_request_marks_what_was_said_before_the_approval_and_since():
    """A rejection and the approval on one revision: the rejection came first, since an approved
    trip takes none."""
    trip, plans = approved_after_a_rejection(_wishes(TWO))
    change_stated(trip, "the hotel must have a pool", "a pool")
    plans = propose_again(trip, plans)
    trip.present([option("1-02a", "2-02b")])
    trip.reject(rejected(trip, 3, "no pool there", at=STATED + timedelta(minutes=5)))
    assert trip.combine(plans, ids=ids) == []
    assert said_of(trip) == {
        "text": [
            "  1. before the approval: an early flight out",
            "  2. since the approval: a pool",
        ],
        "rejections": [
            "  2027-02-01 09:30 UTC, before the approval: too early",
            "  2027-02-01 09:35 UTC, since the approval: no pool there",
        ],
        "change": [],
        "changes": ["  the hotel must have a pool"],
    }


@pytest.mark.parametrize(
    ("wishes", "words", "line"),
    [
        (_wishes(TWO), "", "before the approval: an early flight out"),
        ((), "a pool", "since the approval: a pool"),
        ((), "", "none"),
    ],
    ids=["said before", "said since", "none said"],
)
def test_one_text_said_on_a_reopened_trip_is_marked_and_none_is_none(wishes, words, line):
    trip, plans = approved_after_a_rejection(wishes)
    change_stated(trip, "a change", words)
    propose_again(trip, plans)
    assert said_of(trip)["text"] == [line]


def test_every_reason_of_a_change_since_the_approval_is_shown_in_the_order_said():
    """The first change withdraws a wish and states no words, and the second gives no reason:
    each reason given has a line, and nothing stands for a reason not given."""
    trip, plans = approved_after_a_rejection(_wishes(TWO))
    change_stated(trip, "the early flight no longer matters", withdrawn=["w1"])
    assert trip.revision.wishes == []
    change_stated(trip, " ", id="change-2")
    change_stated(trip, "the total went up", id="change-3")
    propose_again(trip, plans)
    said = said_of(trip)
    assert said["changes"] == ["  the early flight no longer matters", "  the total went up"]
    assert said["change"] == []
    assert said["text"] == ["before the approval: an early flight out"]


def test_a_reopened_trip_with_no_reason_given_since_shows_no_heading_of_the_changes():
    trip, plans = approved_after_a_rejection()
    change_stated(trip, "")
    propose_again(trip, plans)
    assert said_of(trip)["changes"] == said_of(trip)["change"] == []


def test_the_approval_counted_from_is_the_last_one():
    trip, plans = approved_after_a_rejection(_wishes(TWO))
    change_stated(trip, "the hotel must have a pool", "a pool")
    plans = propose_again(trip, plans)
    trip.present([option("1-02a", "2-02b")])
    trip.reject(rejected(trip, 3, "no pool there", at=STATED + timedelta(minutes=5)))
    assert trip.combine(plans, ids=ids) == []
    trip.present([option("1-02a", "2-02a")])
    trip.approve(selected(trip, 4), ids=ids)
    change_stated(trip, "a desk is needed too", "a desk", id="change-2")
    propose_again(trip, plans)
    assert said_of(trip) == {
        "text": [
            "  1. before the approval: an early flight out",
            "  2. before the approval: a pool",
            "  3. since the approval: a desk",
        ],
        "rejections": [
            "  2027-02-01 09:30 UTC, before the approval: too early",
            "  2027-02-01 09:35 UTC, before the approval: no pool there",
        ],
        "change": [],
        "changes": ["  a desk is needed too"],
    }


def minutes_after(n: int) -> datetime:
    """The time of a request's event, so many minutes after the first request."""
    return STATED + timedelta(minutes=n)


def test_what_was_said_between_a_past_proposal_and_its_approval_was_said_before_it():
    """The first proposal is chosen after a change and a rejection of the next one: its revision
    is back in force, and the next change goes on from its words. The reason of the change left
    behind is not shown as said since, and the rejection is marked as said before."""
    trip, plans = planned(TWO, found_for(TWO), wishes=_wishes(TWO))
    assert trip.combine(plans, ids=ids) == []
    trip.present([option("1-01a", "2-01a")])
    change_stated(trip, "the hotel must have a pool", "a pool", at=minutes_after(1))
    plans = propose_again(trip, plans)
    trip.present([option("1-02a", "2-02b")])
    trip.reject(rejected(trip, 2, "no pool there", at=minutes_after(2)))
    trip.approve(selected(trip, 1, at=minutes_after(3)), ids=ids)
    change_stated(trip, "a desk is needed", "a desk", id="change-2", at=minutes_after(4))
    plans = propose_again(trip, plans)
    trip.present([option("1-02a", "2-01b")])
    trip.reject(rejected(trip, 3, "the desk is too small", at=minutes_after(5)))
    assert trip.combine(plans, ids=ids) == []
    assert said_of(trip) == {
        "text": [
            "  1. before the approval: an early flight out",
            "  2. since the approval: a desk",
        ],
        "rejections": [
            "  2027-02-01 09:32 UTC, before the approval: no pool there",
            "  2027-02-01 09:35 UTC, since the approval: the desk is too small",
        ],
        "change": [],
        "changes": ["  a desk is needed"],
    }


def test_of_two_approvals_of_one_past_proposal_only_the_last_counts():
    """The first proposal approved, the trip changed, and the first proposal approved again: what
    was said between the two approvals was said before the last."""
    trip, plans = planned(TWO, found_for(TWO), wishes=_wishes(TWO))
    assert trip.combine(plans, ids=ids) == []
    trip.present([option("1-01a", "2-01a")])
    trip.approve(selected(trip, 1, at=minutes_after(1)), ids=ids)
    change_stated(trip, "the hotel must have a pool", "a pool", at=minutes_after(2))
    plans = propose_again(trip, plans)
    assert said_of(trip)["changes"] == ["  the hotel must have a pool"]
    trip.present([option("1-02a", "2-02b")])
    trip.reject(rejected(trip, 2, "no pool there", at=minutes_after(3)))
    trip.approve(selected(trip, 1, at=minutes_after(4)), ids=ids)
    change_stated(trip, "a desk is needed", id="change-2", at=minutes_after(5))
    propose_again(trip, plans)
    said = said_of(trip)
    assert said["changes"] == ["  a desk is needed"]
    assert said["rejections"] == ["  2027-02-01 09:33 UTC, before the approval: no pool there"]
    assert said["text"] == ["before the approval: an early flight out"]


def test_a_trip_with_no_approved_option_shown_marks_nothing_and_shows_the_last_change_alone():
    """Never approved; and approved, with every item of the option approved removed since, so
    that no option approved is shown and the marks would count from nothing named."""
    never, plans = planned(TWO, found_for(TWO), wishes=_wishes(TWO))
    assert never.combine(plans, ids=ids) == []
    never.present([option("1-01a", "2-01a")])
    never.reject(rejected(never, 1, "too early"))
    change_stated(never, "the hotel must have a pool", "a pool")
    change_stated(never, "a desk is needed too", id="change-2")
    propose_again(never, plans)

    replaced, plans = approved_after_a_rejection(_wishes(TWO))
    change_stated(replaced, "the hotel must have a pool", "a pool")
    others = trip_of(flights(3, [P(ANNA)], J(17), J(21)), stay(4, [P(ANNA)], 17, 21))
    stated = change_requested(replaced, others, reason="a desk is needed too", id="change-2")
    assert replaced.change(stated) is None
    if replaced.merge_due:
        replaced.merge_unanswered()
    plans += answer_with(replaced, replaced.request_planning(plans, ids=ids), found_for(others))
    assert replaced.combine(plans, ids=ids) == []
    assert heading_of("propose", "earlier") not in propose_request(replaced)

    for trip in (never, replaced):
        assert said_of(trip) == {
            "text": ["  1. an early flight out", "  2. a pool"],
            "rejections": ["  2027-02-01 09:30 UTC: too early"],
            "change": ["a desk is needed too"],
            "changes": [],
        }


# --- the merge request


def read_on(words: str, asked_by, strength: str, *applying: int, items=range(1, 7)) -> ReadWish:
    """A wish as the model reads it: on the items named, answering for every item given;
    judged across the trip where none is named."""
    if not applying:
        return ReadWish(wish=words, asked_by=asked_by, strength=strength, scope="trip", items=[])
    answers = [ItemAnswer(item=n, applies=n in applying, reason="read") for n in items]
    return ReadWish(wish=words, asked_by=asked_by, strength=strength, scope="items", items=answers)


NAMED_WISHES = [
    read_on("Anna only flies nonstop", [ANNA], "must", 1),
    read_on("a hotel near the river", [CARL, ANNA, BEA], "nice to have", 5),
    read_on("landing together", [DAVID, ANNA], "important"),
]


def merging(requirements, wishes, changed=None, **change) -> Trip:
    """A trip opened on the requirements given, read as the wishes given, then changed as told
    (to the requirements `changed`, the same where none), the merge due."""
    trip = Trip(trip_id=1)
    trip.open(requested(requirements, preferences="the parties' words"))
    trip.scope_wishes(list(wishes))
    stated = change_requested(trip, requirements if changed is None else changed, **change)
    assert trip.change(stated) is None
    assert trip.merge_due
    return trip


def test_the_merge_request_shows_the_parties_items_wishes_and_new_words_in_their_order():
    said = merge_request(merging(NAMED, NAMED_WISHES, preferences="  and a pool, please \n"))
    assert said.endswith(
        f"{heading_of('merge', 'parties')}\n"
        "  party 1, Anna: 1 adult\n"
        "  party 2, David: 1 adult\n"
        "  party 3, Bea: 1 adult\n"
        "  party 4, Carl: 1 adult\n"
        "\n"
        f"{heading_of('merge', 'items')}\n"
        "  1. flights for Anna: journey 1, NYC to LIS on 2027-03-10 (or up to 1 day before and "
        "1 day after); journey 2, NYC to LIS on 2027-03-20\n"
        "  2. flights for David: journey 1, NYC to LIS on 2027-03-11 (or up to 0 days before and "
        "2 days after); journey 2, NYC to LIS on 2027-03-20\n"
        "  3. flights for Bea and Carl: journey 1, NYC to LIS on 2027-03-12; journey 2, NYC to "
        "LIS on 2027-03-18\n"
        "  4. a stay in LIS for Anna and David: check-in 2027-03-10, check-out 2027-03-15, 2 rooms\n"
        "  5. a stay in LIS for Bea and Carl: check-in 2027-03-12, check-out 2027-03-18, 2 rooms\n"
        "  6. a stay in LIS for Anna and David: check-in 2027-03-15, check-out 2027-03-20, "
        "2 rooms\n"
        "\n"
        f"{heading_of('merge', 'wishes')}\n"
        "  w1 (must; asked by party 1, Anna; scope items: item 1): Anna only flies nonstop\n"
        "  w2 (nice to have; asked by parties 1, 3 and 4, Anna, Bea and Carl; scope items: "
        "item 5): a hotel near the river\n"
        "  w3 (important; asked by parties 1 and 2, Anna and David; scope trip): landing "
        "together\n"
        "\n"
        f"{heading_of('merge', 'text')}\n"
        "and a pool, please\n"
    )
    assert heading_of("merge", "writer") not in said and "\n\n\n" not in said
    assert heading_of("merge", "changed_items") not in said  # none: the line left out
    assert "9,000" not in said and "budget" not in said.lower()


def test_the_merge_request_shows_the_wishes_in_force_in_the_order_of_their_ids():
    trip = merging(NAMED, NAMED_WISHES, preferences="a pool")
    w2, w10 = (
        Wish(
            id=id,
            words=words,
            asked_by=[DAVID],
            applies_to=Items(kind="items", items=[2, 4]),
            strength="important",
        )
        for id, words in (("w2", "an aisle seat"), ("w10", "a late checkout"))
    )
    trip.revision.wishes = [w10, w2]
    wishes_heading = f"{heading_of('merge', 'wishes')}\n"
    assert between(merge_request(trip), wishes_heading, "\n\n").splitlines() == [
        "  w2 (important; asked by party 2, David; scope items: items 2 and 4): an aisle seat",
        "  w10 (important; asked by party 2, David; scope items: items 2 and 4): a late checkout",
    ]


def test_a_merge_request_with_no_wish_in_force_shows_none():
    trip = merging(NAMED, [], preferences="a pool")
    assert f"{heading_of('merge', 'wishes')}\n  none\n\n" in merge_request(trip)


ANNA_AND_DAVID = trip_of(
    flights(1, [P(ANNA)], J(10), J(14)),
    flights(2, [P(DAVID)], J(10), J(14)),
    stay(3, [P(ANNA), P(DAVID)], 10, 14),
)
ANNA_AND_DAVID = ANNA_AND_DAVID.model_copy(
    update={
        "parties": [p.model_copy(update={"name": NAMES[p.party]}) for p in ANNA_AND_DAVID.parties]
    }
)
THEIR_WISHES = [
    read_on("an aisle seat", [ANNA, DAVID], "important", 1, 2, items=(1, 2, 3)),
    read_on("a quiet hotel", [ANNA, DAVID], "important", 3, items=(1, 2, 3)),
]
# Bea joins, on a stay of her own.
WITH_BEA = ANNA_AND_DAVID.model_copy(
    update={
        "parties": [*ANNA_AND_DAVID.parties, Party(party=BEA, name="Bea", adults=1, children=[])],
        "items": [*ANNA_AND_DAVID.items, stay(4, [P(BEA)], 10, 14)],
    }
)


def test_the_merge_request_names_the_items_new_or_changed_and_none_for_no_new_words():
    said = merge_request(merging(ANNA_AND_DAVID, THEIR_WISHES, WITH_BEA))
    prefix = heading_of("merge", "changed_items")
    (line,) = [each for each in said.splitlines() if each.startswith(prefix)]
    assert line == line_of("merge", "changed_items").format(changed_items="item 4")
    assert said.endswith(f"{heading_of('merge', 'text')}\nnone\n")
    stays = [
        ANNA_AND_DAVID.items[0].model_copy(update={"parties": [P(DAVID)]}),
        ANNA_AND_DAVID.items[1].model_copy(update={"parties": [P(ANNA)]}),
        ANNA_AND_DAVID.items[2],
        stay(4, [P(BEA)], 10, 14),
    ]
    swapped = WITH_BEA.model_copy(update={"items": stays})
    said = merge_request(merging(ANNA_AND_DAVID, THEIR_WISHES, swapped))
    assert line_of("merge", "changed_items").format(changed_items="items 1, 2 and 4") in said


def test_a_writer_added_by_the_change_is_shown_in_the_merge_request():
    """D14: a change adding party 3 and written by party 3, stating new words, is accepted."""
    trip = merging(
        ANNA_AND_DAVID, THEIR_WISHES, WITH_BEA, preferences="I would like a pool.", written_by=BEA
    )
    said = merge_request(trip)
    writer_line = line_of("merge", "writer").format(writer="party 3, Bea")
    assert (f"\n\n{writer_line}\n\n{heading_of('merge', 'text')}\nI would like a pool.\n") in said


def test_a_writer_absent_from_the_trip_after_the_change_is_not_shown_in_the_merge_request():
    without_david = trip_of(flights(1, [P(ANNA)], J(10), J(14)), stay(3, [P(ANNA)], 10, 14))
    without_david = without_david.model_copy(update={"parties": [ANNA_AND_DAVID.parties[0]]})
    trip = merging(
        ANNA_AND_DAVID,
        THEIR_WISHES,
        without_david,
        preferences="I am leaving; Anna wants a pool.",
        written_by=DAVID,
    )
    said = merge_request(trip)
    assert heading_of("merge", "writer") not in said and "\n\n\n" not in said
    assert "  w1 (important; asked by party 1, Anna; scope items: item 1): an aisle seat" in said


def test_a_merge_request_is_written_only_while_a_merge_is_due():
    trip = merging(NAMED, NAMED_WISHES, preferences="a pool")
    trip.merge_unanswered()
    with pytest.raises(RuntimeError, match="not waiting for a merge"):
        merge_request(trip)


# --- the words said, as stored


def test_every_request_shows_the_stored_words_as_they_are():
    """The words are stripped once, where they enter the Trip (`open` and `change`), so no
    request strips them again: words stored with spaces at their ends keep them."""
    trip = scoping(SIX)
    trip.revision.said = [" a hotel near the river "]
    assert scope_request(trip).endswith(
        f"{heading_of('scope', 'text')}\n a hotel near the river \n"
    )
    trip = merging(NAMED, NAMED_WISHES, preferences="a pool")
    trip._merging = dataclasses.replace(trip.merging, words=" a pool ")
    assert merge_request(trip).endswith(f"{heading_of('merge', 'text')}\n a pool \n")
    trip = proposing_turn(TWO, found_for(TWO))
    words_said = heading_of("propose", "text")
    in_force = heading_of("propose", "scoped")
    trip.revision.said = [" an early flight out "]
    assert between(propose_request(trip), words_said, in_force) == "\n an early flight out \n\n"
    trip.revision.said = [" an early flight out ", " a window seat "]
    assert between(propose_request(trip), words_said, in_force) == (
        "\n  1.  an early flight out \n  2.  a window seat \n\n"
    )
