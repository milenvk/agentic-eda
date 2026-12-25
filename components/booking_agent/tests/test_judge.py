"""The judge of Booking's evaluation (`evals/judge.py`) against a listing of every combination.

The judge finds every set of a case's checks met by some valid combination, by a build of its
own over the trip's items; the listing finds them by trying every combination of fares. On
2,000 generated trips of at most four items of at most six fares each, with firm and soft
limits and checks drawn at random, the largest sets found by both are equal. So are they on 2,000
more, with wishes judged on several items together.
"""

import random
from collections import Counter
from decimal import Decimal

import brute_force
import generated
import pytest
from booking_agent.requirements import budget_name, coverage
from conftest import flown, stayed
from judge import (
    ItemTest,
    Limits,
    NotJudged,
    SoftLimit,
    Together,
    Wish,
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
    from conftest import ANNA, J, P, d, flights, stay, trip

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
    from conftest import ANNA, J, P, d, flights, stay, trip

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
    from conftest import ANNA, J, P, budget, d, flights, limit, trip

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
    from conftest import ANNA, J, P, budget, d, flights, limit, stay, trip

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
    from conftest import budget

    check = SoftLimit("the stays' budget", coverage(budget("stay").covers), "at_most")
    assert check in {SoftLimit("the stays' budget", coverage(budget("stay").covers), "at_most")}


def test_a_build_past_its_limits_is_not_judged():
    from conftest import ANNA, J, P, d, flights, trip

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
