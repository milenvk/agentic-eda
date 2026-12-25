"""The judge of Booking's evaluation (`evals/judge.py`) against a listing of every combination.

The judge finds every set of a case's checks met by some valid combination, by a build of its
own over the trip's items; the listing finds them by trying every combination of fares. On
2,000 generated trips of at most four items of at most six fares each, with firm and soft
limits and checks drawn at random, the largest sets found by both are equal. So are they on 2,000
more, with wishes judged on several items together. The measure of the right first options on a trip
approved earlier (`closest`) equals the listing's on 1,000 more.
"""

import random
from collections import Counter
from dataclasses import astuple, replace
from decimal import Decimal

import brute_force
import generated
import pytest
from booking_agent.requirements import budget_name, coverage
from conftest import ANNA, DAVID, J, P, budget, d, flights, flown, limit, stay, stayed, trip
from judge import (
    Closeness,
    ItemTest,
    Limits,
    NotJudged,
    SoftLimit,
    Together,
    Wish,
    closeness,
    closest,
    dates_or_rooms_changed,
    failing,
    judge,
    largest,
    met,
)

TRIPS = 2_000
MOST_FARES = 6  # an item's fares, over its alternatives


def plans_of(rng: random.Random, requirements) -> dict:
    """One plan an item: one to three alternatives, at most six fares in all."""
    from booking_agent.timeline import links, planned_days, window

    found = links(requirements)
    plans = {}
    for item in requirements.items:
        counts = []
        for _ in range(rng.randint(1, 3)):
            left = MOST_FARES - sum(counts)
            if left <= 0:
                break
            counts.append(rng.randint(1, min(3, left)))
        alternatives = []
        if item.wanted.kind == "flights":
            for count in counts:
                days = [
                    rng.choice(generated._days_between(*window(j))) for j in item.wanted.journeys
                ]
                fares = [rng.randrange(100, 600, 50) * len(days) for _ in range(count)]
                alternatives.append(flown(days, fares, [60] * len(days)))
        else:
            planned = planned_days(requirements, found, item.item)
            pairs = [
                (a, b)
                for a in generated._days_between(planned.earliest_check_in, planned.latest_check_in)
                for b in generated._days_between(
                    planned.earliest_check_out, planned.latest_check_out
                )
                if a < b
            ]
            for count in counts if pairs else []:
                check_in, check_out = rng.choice(pairs)
                nights = (check_out - check_in).days
                fares = [rng.randrange(80, 300, 40) * nights for _ in range(count)]
                alternatives.append(stayed(check_in, check_out, fares))
        plans[item.item] = alternatives
    return plans


def checks_of(rng: random.Random, requirements, plans) -> list:
    """Tests of one item, wishes over several, and a soft limit for every soft end."""
    numbers = [item.item for item in requirements.items]
    passing = {}  # id of a fare -> the checks' draws, kept on the fare's identity

    def drawn(share: float):
        chosen = {
            id(fare)
            for alternatives in plans.values()
            for alternative in alternatives
            for fare in alternative.fares
            if rng.random() < share
        }
        passing[len(passing)] = chosen
        return lambda offered, fare: id(fare) in chosen

    checks = []
    for n in range(rng.randint(0, 3)):
        checks.append(
            ItemTest(f"test {n}", rng.choice(numbers), drawn(rng.choice([0.3, 0.6, 0.9])))
        )
    for n in range(rng.randint(0, 2)):
        named = rng.sample(numbers, rng.randint(1, len(numbers)))
        test = drawn(rng.choice([0.4, 0.7, 0.9]))
        checks.append(Wish(f"wish {n}", {item: test for item in named}))
    for budget in requirements.budgets:
        for end in ("at_most", "at_least"):
            limit = getattr(budget, end)
            if limit is not None and not limit.firm:
                name = f"{budget_name(budget.covers)} {end}"
                checks.append(SoftLimit(name, coverage(budget.covers), end))
    return checks


def listed_sets(requirements, plans, checks) -> set[frozenset[int]]:
    """The largest sets of checks met by a valid combination, by listing every combination."""
    found = set()
    for each in brute_force.listing(requirements, plans):
        if each.past != 0:
            continue
        picks = {}
        for item, alternative, fare in each.choices:
            chosen = plans[item][alternative]
            picks[item] = (chosen.offered, chosen.fares[fare])
        found.add(met(requirements, checks, picks))
    return largest(found)


def test_the_judges_sets_equal_a_listing_of_every_combination_on_generated_trips():
    seen: Counter = Counter()
    wrong = []
    for seed in range(TRIPS):
        rng = random.Random(7_000 + seed)
        windows = rng.random() < 0.5
        requirements = generated.requirements_of(rng, rng.randint(1, 4), windows)
        plans = plans_of(rng, requirements)
        requirements = requirements.model_copy(
            update={"budgets": generated.budgets_of(rng, requirements, plans)}
        )
        checks = checks_of(rng, requirements, plans)
        judged = judge(requirements, plans, checks, limits=None)
        listed = listed_sets(requirements, plans, checks)
        if judged.sets != listed:
            wrong.append(seed)
        seen["valid"] += judged.valid
        seen["several largest sets"] += len(listed) > 1
        seen["a check met by no valid combination"] += judged.valid and judged.best < len(checks)
        seen["soft limits"] += sum(isinstance(check, SoftLimit) for check in checks)
        seen["firm limits"] += sum(
            1
            for budget in requirements.budgets
            for end in (budget.at_most, budget.at_least)
            if end is not None and end.firm
        )
        seen["windows"] += windows
    print(f"\n{TRIPS} generated trips: {dict(sorted(seen.items()))}")
    assert wrong == []
    assert seen["valid"] >= TRIPS // 2
    assert seen["several largest sets"] >= 200
    assert seen["a check met by no valid combination"] >= 200
    assert seen["soft limits"] >= 300 and seen["firm limits"] >= 300


def test_a_wish_over_several_items_holds_only_when_every_named_item_passes():
    requirements = trip(flights(1, [P(ANNA)], J(10)), stay(2, [P(ANNA)], 10, 12))
    plans = {
        1: [flown([d(10)], [100, 200])],
        2: [stayed(d(10), d(12), [300, 400])],
    }
    second = {id(plans[1][0].fares[1]), id(plans[2][0].fares[1])}
    both = Wish(
        "the second fare of each",
        {1: lambda o, f: id(f) in second} | {2: lambda o, f: id(f) in second},
    )
    judged = judge(requirements, plans, [both], limits=None)
    assert judged.sets == {frozenset({0})}
    first = {
        1: (plans[1][0].offered, plans[1][0].fares[0]),
        2: (plans[2][0].offered, plans[2][0].fares[1]),
    }
    assert met(requirements, [both], first) == frozenset()


def test_a_wish_on_items_together_is_judged_on_each_combination_and_never_item_by_item():
    requirements = trip(flights(1, [P(ANNA)], J(10)), stay(2, [P(ANNA)], 10, 12))
    plans = {1: [flown([d(10)], [100, 200])], 2: [stayed(d(10), d(12), [300, 400])]}

    def total(offered, fare):
        return fare.total.amount

    alike = Together("500 in all", {1: total, 2: total}, lambda f: f[1] + f[2] == 500)
    assert judge(requirements, plans, [alike], limits=None).sets == {frozenset({0})}
    found = {
        (one, two): met(
            requirements,
            [alike],
            {n: (plans[n][0].offered, plans[n][0].fares[f]) for n, f in ((1, one), (2, two))},
        )
        for one in (0, 1)
        for two in (0, 1)
    }
    # Either fare of either item may meet it: which ones do is told by the two together.
    assert [pair for pair, each in found.items() if each] == [(0, 1), (1, 0)]


def test_the_items_failing_a_missed_check_are_told_by_its_kind():
    cheap = lambda offered, fare: fare == "cheap"
    picks = {1: (None, "cheap"), 2: (None, "dear"), 3: (None, "dear")}
    assert failing(ItemTest("one", 2, cheap), picks) == {2}
    assert failing(Wish("each", {1: cheap, 2: cheap}), picks) == {2}
    assert failing(Wish("each", {1: cheap, 2: cheap, 3: cheap}), picks) == {2, 3}
    read = lambda offered, fare: fare
    alike = Together("alike", {1: read, 2: read}, lambda facts: facts[1] == facts[2])
    assert failing(alike, picks) == {1, 2}  # told by no item alone, so every item fails it


def test_the_sets_with_wishes_on_items_together_equal_a_listing_on_generated_trips():
    seen: Counter = Counter()
    for seed in range(TRIPS):
        rng = random.Random(90_000 + seed)
        requirements = generated.requirements_of(rng, rng.randint(2, 4), seed % 2 == 0)
        plans = plans_of(rng, requirements)
        requirements = requirements.model_copy(
            update={"budgets": generated.budgets_of(rng, requirements, plans)}
        )
        checks = checks_of(rng, requirements, plans)
        numbers = [item.item for item in requirements.items]
        for n in range(rng.randint(1, 2)):
            named = rng.sample(numbers, rng.randint(2, len(numbers)))
            drawn = {
                id(fare): rng.randrange(3)
                for alternatives in plans.values()
                for alternative in alternatives
                for fare in alternative.fares
            }
            facts = {item: lambda o, f, drawn=drawn: drawn[id(f)] for item in named}
            checks.insert(
                rng.randint(0, len(checks)),
                Together(f"together {n}", facts, lambda f: sum(f.values()) % 3 == 0),
            )
        judged = judge(requirements, plans, checks, limits=None)
        assert judged.sets == listed_sets(requirements, plans, checks), seed
        seen["valid"] += judged.valid
        seen["met by some combination and not by all"] += len(judged.sets) > 1
    assert seen["valid"] >= TRIPS // 2 and seen["met by some combination and not by all"] >= 100


def test_a_soft_limit_is_a_check_and_a_firm_limit_is_validity():
    plans = {1: [flown([d(10)], [100, 300])]}
    soft = trip(flights(1, [P(ANNA)], J(10)), budgets=[budget(at_most=limit(200, firm=False))])
    check = SoftLimit("the budget", coverage(soft.budgets[0].covers), "at_most")
    judged = judge(soft, plans, [check], limits=None)
    assert judged.sets == {frozenset({0})} and judged.valid
    firm = trip(flights(1, [P(ANNA)], J(10)), budgets=[budget(at_most=limit(50))])
    judged = judge(firm, plans, [], limits=None)
    assert not judged.valid and judged.sets == set()


def test_a_soft_limit_is_the_limit_of_the_budget_covering_what_it_names():
    """Two budgets, the soft limit on the second: it is found by what it covers, not by place.
    Every combination passes the first budget's soft limit (the whole trip at most 350.00 USD,
    the cheapest at 400.00 USD), and the cheap stay keeps within the second (at most 400.00
    USD), so the check read against the first budget is never met."""
    plans = {1: [flown([d(10)], [100])], 2: [stayed(d(10), d(12), [300, 500])]}
    on_stay = budget([2], at_most=limit(400, firm=False))
    requirements = trip(
        flights(1, [P(ANNA)], J(10)),
        stay(2, [P(ANNA)], 10, 12),
        budgets=[budget(at_most=limit(350, firm=False)), on_stay],
    )
    check = SoftLimit("the stay's budget", coverage(on_stay.covers), "at_most")
    assert judge(requirements, plans, [check], limits=None).sets == {frozenset({0})}
    on_trip = SoftLimit("the whole trip's budget", coverage(budget().covers), "at_most")
    assert judge(requirements, plans, [on_trip], limits=None).sets == {frozenset()}
    dear = {1: (plans[1][0].offered, plans[1][0].fares[0])}
    dear[2] = (plans[2][0].offered, plans[2][0].fares[1])
    assert met(requirements, [check], dear) == frozenset()  # 500 past the stay's 400
    cheap = {**dear, 2: (plans[2][0].offered, plans[2][0].fares[0])}
    assert met(requirements, [check], cheap) == frozenset({0})


def test_a_soft_limit_holds_its_budgets_coverage_as_a_hashable_key():
    check = SoftLimit("the stays' budget", coverage(budget("stay").covers), "at_most")
    assert check in {SoftLimit("the stays' budget", coverage(budget("stay").covers), "at_most")}


def test_a_build_past_its_limits_is_not_judged():
    requirements = trip(*(flights(n, [P(ANNA)], J(10)) for n in range(1, 5)))
    plans = {n: [flown([d(10)], [100 + 10 * k for k in range(4)])] for n in range(1, 5)}
    many = [
        ItemTest(f"fare {k} of {n}", n, lambda o, f, k=k: f.total.amount == Decimal(100 + 10 * k))
        for n in range(1, 5)
        for k in range(4)
    ]
    with pytest.raises(NotJudged):
        judge(requirements, plans, many, limits=Limits(partials=10, seconds=60))


def test_a_soft_limit_at_an_end_no_budget_has_is_refused():
    with pytest.raises(ValueError, match="below"):
        SoftLimit("under 600", ("everything", ()), "below")


# --- the first option on a trip approved earlier


def approved(day_out: int = 10, day_home: int = 14, last: int = 14, **changed):
    """Flights out and home and a stay between, as one plan each of one fare: the option approved,
    or, on other days or with the hotel's fields changed, one alternative of a later plan."""
    stay_ = stayed(d(10), d(last), [1000])
    stay_ = stay_.model_copy(update={"offered": stay_.offered.model_copy(update=changed)})
    return {1: [flown([d(day_out), d(day_home)], [500])], 2: [stay_]}


def picks_of(plans) -> dict:
    """The first fare of each item's first alternative."""
    return {item: (found[0].offered, found[0].fares[0]) for item, found in plans.items()}


def asked(last: int = 14, rooms: int | None = None, **more):
    return trip(flights(1, [P(ANNA)], J(10), J(last)), stay(2, [P(ANNA)], 10, last, rooms), **more)


def on_terms(alternative, terms: str):
    """The alternative with every fare on other terms: a rate plan, or the fare conditions."""
    fares = []
    for fare in alternative.fares:
        if fare.kind == "stay":
            fares.append(fare.model_copy(update={"rate_plan": terms}))
        else:
            tickets = [t.model_copy(update={"fare_conditions": terms}) for t in fare.tickets]
            fares.append(fare.model_copy(update={"tickets": tickets}))
    return alternative.model_copy(update={"fares": fares})


def flown_as(alternative, **changed):
    """The alternative with its last flight changed: its number, or its carrier."""
    *before, last = alternative.offered.journeys
    (segment,) = last.segments
    last = last.model_copy(update={"segments": [segment.model_copy(update=changed)]})
    offered = alternative.offered.model_copy(update={"journeys": [*before, last]})
    return alternative.model_copy(update={"offered": offered})


def test_the_hotel_approved_is_kept_through_a_night_added_before_another_on_the_same_terms():
    earlier = picks_of(approved())
    longer = approved(day_home=15, last=15)
    other = approved(last=15, hotel="Hotel Chiado")
    requirements = asked(last=15)
    plans = {1: longer[1], 2: [other[2][0], longer[2][0]]}
    best = closest(requirements, plans, [], earlier, moved=True, limits=None)
    # The flight out stands as approved; the flight home and the hotel are kept on other days, and
    # both items on their terms.
    assert best == Closeness(wishes=0, things=1, things_on_any_days=3, terms=2)
    assert closeness(requirements, [], earlier, picks_of(longer), moved=True) == best
    left = closeness(requirements, [], earlier, picks_of({1: longer[1], 2: other[2]}), moved=True)
    assert left == Closeness(wishes=0, things=1, things_on_any_days=2, terms=2)


def test_the_hotel_approved_is_kept_through_a_room_added():
    earlier = picks_of(approved())
    requirements = asked(rooms=2)
    both = approved(rooms=2)[2][0]
    other = approved(rooms=2, hotel="Hotel Chiado")[2][0]
    plans = {1: approved()[1], 2: [other, both]}
    best = closest(requirements, plans, [], earlier, moved=True, limits=None)
    assert best == Closeness(wishes=0, things=2, things_on_any_days=3, terms=2)


def test_a_hotel_of_the_same_name_in_another_city_is_another_hotel():
    earlier = picks_of(approved())
    elsewhere = picks_of(approved(last=15, city="OPO"))
    assert closeness(asked(), [], earlier, elsewhere, moved=True).things_on_any_days == 2


@pytest.mark.parametrize(
    "changed, kept",
    [({}, 2), ({"number": "999"}, 1), ({"carrier": "ZZ"}, 1)],
    ids=["the flight home on another day", "another number", "the number of another carrier"],
)
def test_flights_are_the_same_on_any_days_by_every_carrier_and_number(changed, kept):
    earlier = {1: picks_of(approved())[1]}
    later = {1: [flown_as(approved(day_home=15)[1][0], **changed)], 2: approved(last=15)[2]}
    found = closeness(asked(last=15), [], earlier, picks_of(later), moved=True)
    assert (found.things, found.things_on_any_days) == (1, kept)  # the flight out as approved


def test_the_days_approved_come_before_other_days_and_other_days_before_the_terms():
    assert Closeness(1, 1, 1, 0) > Closeness(1, 0, 2, 2)
    assert Closeness(1, 0, 1, 0) > Closeness(1, 0, 0, 2)
    earlier = picks_of(approved())
    requirements = asked(last=15)
    kept = on_terms(approved(last=15)[2][0], "SAVER")  # the hotel approved, on other terms
    other = approved(last=15, hotel="Hotel Chiado")[2][0]  # another, on the terms approved
    plans = {1: approved(day_home=15)[1], 2: [other, kept]}
    best = closest(requirements, plans, [], earlier, moved=True, limits=None)
    picks = picks_of({1: plans[1], 2: [kept]})
    assert best == closeness(requirements, [], earlier, picks, moved=True)
    assert (best.things_on_any_days, best.terms) == (3, 1)


def test_a_wish_settled_is_met_by_the_hotel_approved_on_other_days_too():
    """The hotel approved is not quiet, and a night is added: the wish known at the approval does
    not put another hotel before it, and one raised again does."""
    earlier = picks_of(approved(area="bars"))
    requirements = asked(last=15)
    kept = approved(last=15, area="bars")[2][0]
    quiet = approved(last=15, hotel="Hotel Chiado", area="quiet lanes")[2][0]
    plans = {1: approved(day_home=15)[1], 2: [quiet, kept]}
    wish = ItemTest("quiet", 2, lambda o, f: "quiet" in o.area, settled=frozenset({2}))

    def first(check, stay_) -> bool:
        best = closest(requirements, plans, [check], earlier, moved=True, limits=None)
        picks = picks_of({1: plans[1], 2: [stay_]})
        return closeness(requirements, [check], earlier, picks, moved=True) == best

    assert first(wish, kept) and not first(wish, quiet)
    raised = replace(wish, settled=frozenset())
    assert first(raised, quiet) and not first(raised, kept)


def test_a_wish_on_items_together_settled_is_met_by_every_pick_kept_on_other_days():
    def booked(day: int, last: int, **changed) -> dict:
        """A flight out alone, on a day, and the stay."""
        return {1: [flown([d(day)], [500])], 2: approved(last=last, **changed)[2]}

    earlier = picks_of(booked(10, 14))
    requirements = trip(flights(1, [P(ANNA)], J(9)), stay(2, [P(ANNA)], 9, 15))
    kept = booked(9, 15)
    fact = lambda offered, fare: fare.total.amount
    never = Together("alike", {1: fact, 2: fact}, lambda f: f[1] == f[2], settled=frozenset({1, 2}))
    assert closeness(requirements, [never], earlier, picks_of(kept), moved=True).wishes == 1
    other = booked(9, 15, hotel="Hotel Chiado")
    assert closeness(requirements, [never], earlier, picks_of(other), moved=True).wishes == 0
    raised = replace(never, settled=frozenset())
    assert closeness(requirements, [raised], earlier, picks_of(kept), moved=True).wishes == 0


def test_a_soft_limit_settled_counts_against_no_first_option_and_in_every_other_count():
    """The option approved, 1,500, passed the soft limit of 1,200. Another hotel keeps within it."""
    earlier = picks_of(approved())
    requirements = asked(budgets=[budget(at_most=limit(1200, firm=False))])
    cheap = stayed(d(10), d(14), [600])
    cheap = cheap.model_copy(
        update={"offered": cheap.offered.model_copy(update={"hotel": "Hotel Chiado"})}
    )
    plans = {1: approved()[1], 2: [cheap, approved()[2][0]]}
    held = SoftLimit("the budget", coverage(requirements.budgets[0].covers), "at_most")
    settled = replace(held, settled=True)

    def first(check, stay_) -> bool:
        best = closest(requirements, plans, [check], earlier, moved=False, limits=None)
        picks = picks_of({1: plans[1], 2: [stay_]})
        return closeness(requirements, [check], earlier, picks, moved=False) == best

    assert first(settled, plans[2][1]) and not first(settled, cheap)
    assert first(held, cheap) and not first(held, plans[2][1])
    # Every other count reads the limit as it stands: passed by the option approved.
    assert judge(requirements, plans, [settled], limits=None).sets == {frozenset({0})}
    assert met(requirements, [settled], earlier) == frozenset()


def test_a_soft_limit_settled_leaves_another_soft_limit_counted():
    earlier = picks_of(approved())
    on_stay = budget([2], at_most=limit(700, firm=False))
    requirements = asked(budgets=[budget(at_most=limit(1200, firm=False)), on_stay])
    whole, stays = (
        SoftLimit(name, coverage(each.covers), "at_most")
        for name, each in zip(("the trip", "the stay"), requirements.budgets, strict=True)
    )
    checks = [replace(whole, settled=True), stays]
    found = closeness(requirements, checks, earlier, earlier, moved=False)
    assert found.wishes == 1


def wanted(*budgets, **changed):
    """A trip of a ticket out and home and a stay, with fields of the first journey, of the stay,
    or of its parties changed."""
    journey = {k: changed.pop(k) for k in list(changed) if k in J(10).model_fields_set}
    parties = changed.pop("parties", [P(ANNA)])
    ticket, room = flights(1, [P(ANNA)], J(10), J(14)), stay(2, parties, 10, 14)
    out, home = ticket.wanted.journeys
    ticket.wanted.journeys = [out.model_copy(update=journey), home]
    room = room.model_copy(update={"wanted": room.wanted.model_copy(update=changed)})
    return trip(ticket, room, budgets=budgets)


@pytest.mark.parametrize(
    "changed",
    [
        {"departure_date": d(9)},
        {"days_after": 1},
        {"days_before": 2},
        {"check_out": d(15)},
        {"earliest_check_in": d(9)},
        {"latest_check_out": d(15)},
        {"rooms": 2},
        {"parties": [P(ANNA), P(DAVID)]},  # no rooms stated: a room for each party
        {"parties": [P(ANNA, 11)]},  # her own first night, the stay's dates as they were
    ],
    ids=str,
)
def test_an_item_asked_on_other_dates_or_with_other_rooms_is_a_change_of_them(changed):
    assert dates_or_rooms_changed(wanted(), wanted(**changed)) is True
    assert dates_or_rooms_changed(wanted(**changed), wanted()) is True


def test_an_item_added_or_removed_a_budget_or_the_same_dates_stated_is_no_change_of_them():
    approved_on = wanted()
    added = trip(*approved_on.items, flights(3, [P(ANNA)], J(12)))
    limited = wanted(budget(at_most=limit(900, firm=False)))
    # The same dates and rooms, stated where the trip approved left them out.
    stated = wanted(
        days_before=0, days_after=0, rooms=1, earliest_check_in=d(10), latest_check_out=d(14)
    )
    own = wanted(parties=[P(ANNA, 10, 14)])  # her own nights, equal to the stay's
    for now in (approved_on, added, limited, stated, own):
        assert dates_or_rooms_changed(approved_on, now) is False
        assert dates_or_rooms_changed(now, approved_on) is False


def test_a_party_joining_a_stay_of_stated_rooms_for_some_nights_is_no_change_of_its_dates():
    alone = wanted(rooms=2)
    joined = wanted(rooms=2, parties=[P(ANNA), P(DAVID, 11, 13)])
    assert dates_or_rooms_changed(alone, joined) is False
    assert dates_or_rooms_changed(joined, alone) is False


def test_where_no_date_or_room_changed_a_pick_on_another_day_is_another_pick():
    """The flight approved is sold out on its day and offered the day after, in a window the
    parties gave from the start: it comes before no other flight, and excuses no wish."""
    requirements = trip(flights(1, [P(ANNA)], J(10, 0, 1)))
    earlier = picks_of({1: [flown([d(10)], [500])]})
    next_day, other = flown([d(11)], [500]), flown_as(flown([d(10)], [500]), number="999")
    is_other = lambda offered, fare: offered.journeys[0].segments[0].number == "999"
    wish = ItemTest("the other flight", 1, is_other, settled=frozenset({1}))
    plans = {1: [next_day, other]}
    best = closest(requirements, plans, [wish], earlier, moved=False, limits=None)
    assert best == Closeness(wishes=1, things=0, things_on_any_days=0, terms=1)
    found = [
        closeness(requirements, [wish], earlier, picks_of({1: [each]}), moved=False)
        for each in plans[1]
    ]
    assert found == [Closeness(0, 0, 0, 1), best]
    # Where the parties changed the dates, the same flight on another day is the pick kept.
    kept = closeness(requirements, [wish], earlier, picks_of({1: [next_day]}), moved=True)
    assert kept == Closeness(1, 0, 1, 1)


def _settled(rng: random.Random, checks, earlier) -> list:
    """The checks, each settled or not at random, a wish failed by a pick of several journeys
    never: such a wish settled is refused."""

    def refused(check, item: int) -> bool:
        offered, fare = earlier[item]
        several = offered.kind == "flights" and len(offered.journeys) > 1
        return several and not check.tests[item](offered, fare)

    found = []
    for check in checks:
        if isinstance(check, SoftLimit):
            found.append(replace(check, settled=rng.random() < 0.5))
        else:
            drawn = [item for item in sorted(check.items) if rng.random() < 0.6]
            on = frozenset(item for item in drawn if not refused(check, item))
            found.append(replace(check, settled=on))
    return found


def _measure(requirements, checks, earlier, picks, moved: bool) -> tuple[int, int, int, int]:
    """The measure of a whole choice by the rules as the module's docstring states them."""

    def hotel_or_flights(offered, *, days: bool) -> list:
        """What is offered, each journey alone, or the stay."""
        if offered.kind == "stay":
            dated = (offered.check_in, offered.check_out, offered.rooms) if days else ()
            return [(offered.city, offered.hotel, *dated)]
        return [
            [(s.carrier, s.number, s.departs.date() if days else None) for s in journey.segments]
            for journey in offered.journeys
        ]

    def kept(item: int, *, days: bool) -> list[bool]:
        one, other = (hotel_or_flights(each[item][0], days=days) for each in (picks, earlier))
        return [now == before for now, before in zip(one, other, strict=True)]

    def terms(fare):
        if fare.kind == "stay":
            return fare.rate_plan
        return sorted((n, t.fare_conditions) for t in fare.tickets for n in t.journeys)

    wishes = 0
    for check in checks:
        if isinstance(check, SoftLimit):
            wishes += check.settled or bool(met(requirements, [check], picks))
            continue
        excused = {n for n in check.settled if not check.tests[n](*earlier[n])}
        wishes += all(
            test(*picks[item]) or (item in excused and all(kept(item, days=not moved)))
            for item, test in check.tests.items()
        )
    return (
        wishes,
        sum(sum(kept(item, days=True)) for item in earlier),
        sum(sum(kept(item, days=False)) for item in earlier) if moved else 0,
        sum(terms(picks[item][1]) == terms(earlier[item][1]) for item in earlier),
    )


def test_the_closest_equals_a_listing_of_every_combination_on_generated_trips():
    seen: Counter = Counter()
    for seed in range(1_000):
        rng = random.Random(170_000 + seed)
        requirements = generated.requirements_of(rng, rng.randint(2, 4), seed % 2 == 0)
        plans = generated.varied(rng, plans_of(rng, requirements))
        requirements = requirements.model_copy(
            update={"budgets": generated.budgets_of(rng, requirements, plans)}
        )
        listed = [each for each in brute_force.listing(requirements, plans) if each.past == 0]
        if not listed:
            assert closest(requirements, plans, [], {}, moved=True, limits=None) is None, seed
            continue
        earlier = {}
        for item, alternative, fare in rng.choice(listed).choices:
            chosen = plans[item][alternative]
            offered = chosen.offered
            if offered.kind == "stay" and rng.random() < 0.4:  # approved with another room
                offered = offered.model_copy(update={"rooms": offered.rooms + 1})
            earlier[item] = (offered, chosen.fares[fare])
        checks = _settled(rng, checks_of(rng, requirements, plans), earlier)
        moved = rng.random() < 0.7
        measures = set()
        for each in listed:
            picks = {
                item: (plans[item][alternative].offered, plans[item][alternative].fares[fare])
                for item, alternative, fare in each.choices
            }
            measures.add(_measure(requirements, checks, earlier, picks, moved))
        best = closest(requirements, plans, checks, earlier, moved=moved, limits=None)
        assert astuple(best) == max(measures), seed
        seen["valid"] += 1
        seen["no date or room changed"] += not moved
        seen["kept on other days or rooms"] += best.things_on_any_days > best.things
        seen["limits settled"] += any(isinstance(c, SoftLimit) and c.settled for c in checks)
    assert seen["valid"] >= 500, seen
    assert seen["kept on other days or rooms"] >= 100 and seen["limits settled"] >= 100, seen
    assert seen["no date or room changed"] >= 100, seen
