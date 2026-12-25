"""Generated trips and plans, for the comparison of `combinations.py` with a brute-force listing.

A trip has two to six items, its stays linked to its journeys most of the time, with or
without windows; each plan has one to three alternatives of two to four fares, each fare on
coarse prices so that ties are common; and the budgets are soft and firm, among them firm
lowest totals on one item and on several, beside firm highest totals of overlapping budgets.
"""

import random
from datetime import date, timedelta

from booking_agent.timeline import Ambiguous, links, links_of, planned_days, window
from conftest import J, P, budget, flights, flown, limit, stay, stayed, trip, usd
from travel_agency.events.booking import BrokenLimit, Pick

START = date(2027, 3, 10)
DAY = timedelta(days=1)
MOST_COMBINATIONS = 3000  # the fares of a generated trip, multiplied: the listing's size


def _day(day: date) -> int:
    """The day of March of a date, as the builders take it."""
    return (day - date(2027, 3, 1)).days + 1


def _some(rng: random.Random, values: list) -> list:
    while True:
        chosen = [value for value in values if rng.random() < 0.6]
        if chosen:
            return chosen


def requirements_of(rng: random.Random, n_items: int, windows: bool):
    """Requirements of `n_items`, with no ambiguous link, budgets aside."""
    for _ in range(200):
        parties = list(range(1, rng.choice([1, 1, 2, 2, 3]) + 1))
        kinds = [rng.choice(["flights", "stay"]) for _ in range(n_items)]
        if "stay" not in kinds and rng.random() < 0.8:
            kinds[rng.randrange(n_items)] = "stay"
        stays = []
        for _ in range(kinds.count("stay")):
            check_in = START + rng.randint(0, 8) * DAY
            stays.append((check_in, check_in + rng.randint(1, 4) * DAY))
        likely = [day for check_in, out in stays for day in (check_in, check_in - DAY, out)]
        made = []
        for kind in kinds:
            taking = _some(rng, parties)
            if kind == "stay":
                check_in, check_out = stays.pop()
                nights = (check_out - check_in).days
                parts = []
                for party in taking:
                    first = last = None
                    if rng.random() < 0.15 and nights >= 2:
                        first = rng.randint(0, nights - 2)
                        last = rng.randint(first + 1, nights)
                    elif rng.random() < 0.1 and nights >= 2:
                        first = rng.randint(1, nights - 1)
                    parts.append(
                        P(
                            party,
                            _day(check_in + first * DAY) if first is not None else None,
                            _day(check_in + last * DAY) if last is not None else None,
                        )
                    )
                made.append(("stay", parts, (_day(check_in), _day(check_out))))
            else:
                journeys = []
                for _ in range(rng.randint(1, 3)):
                    if likely and rng.random() < 0.8:
                        day = rng.choice(likely)
                    else:
                        day = START + rng.randint(-1, 12) * DAY
                    before = after = 0
                    if windows and rng.random() < 0.7:
                        before, after = rng.randint(0, 2), rng.randint(0, 2)
                    journeys.append((day, before, after))
                journeys.sort()
                made.append(("flights", [P(party) for party in taking], journeys))
        rng.shuffle(made)
        items = []
        for number, (kind, parts, what) in enumerate(made, 1):
            if kind == "stay":
                items.append(stay(number, parts, *what))
            else:
                items.append(flights(number, parts, *(J(_day(d), b, a) for d, b, a in what)))
        requirements = trip(*items)
        try:
            found = links(requirements)
        except Ambiguous:
            continue
        if windows:  # an end of a stay with no link may have a range of its own
            ranged = []
            for item in requirements.items:
                if item.wanted.kind == "stay":
                    ends = {link.end for link in links_of(found, item.item)}
                    fields = {}
                    if "arriving" not in ends and rng.random() < 0.5:
                        fields["earliest_check_in"] = item.wanted.check_in - rng.randint(0, 2) * DAY
                        fields["latest_check_in"] = item.wanted.check_in + rng.randint(0, 2) * DAY
                    if "leaving" not in ends and rng.random() < 0.5:
                        out = item.wanted.check_out
                        fields["earliest_check_out"] = out - rng.randint(0, 2) * DAY
                        fields["latest_check_out"] = out + rng.randint(0, 2) * DAY
                    item = item.model_copy(update={"wanted": item.wanted.model_copy(update=fields)})
                ranged.append(item)
            requirements = requirements.model_copy(update={"items": ranged})
        return requirements
    raise RuntimeError("no trip without an ambiguous link")


def _days_between(first: date, last: date) -> list[date]:
    return [first + n * DAY for n in range((last - first).days + 1)]


def plans_of(rng: random.Random, requirements, empty: float = 0.02) -> dict:
    """One plan an item, of one to three alternatives, each of two to four fares."""
    found = links(requirements)
    shape = {}
    for item in requirements.items:
        shape[item.item] = [rng.randint(2, 4) for _ in range(rng.randint(1, 3))]
    while _size(shape) > MOST_COMBINATIONS:  # fewer fares, then fewer alternatives
        largest = max(shape, key=lambda n: sum(shape[n]))
        fares = shape[largest]
        if max(fares) > 2:
            fares[fares.index(max(fares))] -= 1
        else:
            fares.pop()
    plans = {}
    for item in requirements.items:
        if rng.random() < empty or not shape[item.item]:
            plans[item.item] = []
            continue
        counts = shape[item.item]
        best = _best_places(rng, counts)
        alternatives = []
        if item.wanted.kind == "flights":
            for a, count in enumerate(counts):
                days = [rng.choice(_days_between(*window(j))) for j in item.wanted.journeys]
                minutes = [rng.randrange(60, 900, 30) for _ in days]
                fares = [rng.randrange(100, 600, 25) * len(days) for _ in range(count)]
                first = best.get(a, -1)
                alternatives.append(flown(days, fares, minutes, best=first))
        else:
            planned = planned_days(requirements, found, item.item)
            pairs = [
                (check_in, check_out)
                for check_in in _days_between(planned.earliest_check_in, planned.latest_check_in)
                for check_out in _days_between(planned.earliest_check_out, planned.latest_check_out)
                if check_in < check_out
            ]
            for a, count in enumerate(counts if pairs else []):
                check_in, check_out = rng.choice(pairs)
                nights = (check_out - check_in).days
                fares = [rng.randrange(80, 300, 25) * nights for _ in range(count)]
                first = best.get(a, -1)
                alternatives.append(stayed(check_in, check_out, fares, best=first))
        plans[item.item] = alternatives
    return plans


def _size(shape: dict) -> int:
    size = 1
    for counts in shape.values():
        size *= max(1, sum(counts))
    return size


def _best_places(rng: random.Random, counts: list[int]) -> dict[int, int]:
    """The fares holding best value, by alternative: mostly one in the item, at times none or
    two (the first in the plan's order is then the one taken)."""
    draw = rng.random()
    held = 0 if draw < 0.1 else (2 if draw > 0.95 and len(counts) > 1 else 1)
    chosen = rng.sample(range(len(counts)), held)
    return {a: rng.randrange(counts[a]) for a in chosen}


def budgets_of(rng: random.Random, requirements, plans) -> list:
    """Up to three budgets, no two covering the same items, each end soft or firm and drawn
    around the sums reachable by the plans."""
    numbers = [item.item for item in requirements.items]
    shapes = []
    for _ in range(rng.choice([0, 1, 1, 2, 3])):
        draw = rng.random()
        if draw < 0.25:
            shapes.append(("everything", numbers))
        elif draw < 0.5:
            kinds = rng.choice([["flights"], ["stay"], ["flights", "stay"]])
            covered = [i.item for i in requirements.items if i.wanted.kind in kinds]
            shapes.append((" and ".join(kinds), covered))
        elif draw < 0.75:
            one = rng.choice(numbers)
            shapes.append(([one], [one]))
        else:
            several = _some(rng, numbers)
            shapes.append((several, several))
    made, seen = [], set()
    for covers, covered in shapes:
        if not covered or frozenset(covered) in seen:
            continue
        seen.add(frozenset(covered))
        low = sum(_cheapest(plans[n]) for n in covered)
        high = sum(_dearest(plans[n]) for n in covered)
        ends = rng.choice(["at_most", "at_most", "at_least", "both"])
        fields = {}
        if ends in ("at_most", "both"):
            amount = rng.randint(max(1, low - (high - low) // 5), max(1, high))
            fields["at_most"] = limit(amount, firm=rng.random() < 0.6)
        if ends in ("at_least", "both"):
            amount = rng.randint(max(1, low), max(1, high + (high - low) // 5))
            if "at_most" in fields:
                amount = min(amount, int(fields["at_most"].amount.amount))
            fields["at_least"] = limit(amount, firm=rng.random() < 0.6)
        made.append(budget(covers, **fields))
    return made


def _cheapest(alternatives) -> int:
    totals = [fare.total.amount for alt in alternatives for fare in alt.fares]
    return int(min(totals)) if totals else 0


def _dearest(alternatives) -> int:
    totals = [fare.total.amount for alt in alternatives for fare in alt.fares]
    return int(max(totals)) if totals else 0


def case(seed: int, windows: bool):
    """The requirements and plans of one generated trip."""
    rng = random.Random(seed * 2 + int(windows))
    requirements = requirements_of(rng, rng.randint(2, 6), windows)
    plans = plans_of(rng, requirements)
    budgets = budgets_of(rng, requirements, plans)
    return requirements.model_copy(update={"budgets": budgets}), plans


# --- trips approved earlier


def varied(rng: random.Random, plans: dict) -> dict:
    """The plans with flights of several numbers, on one ticket or on one for each journey, and
    with several hotels, counts of rooms and rate plans, each of few values, so that an
    alternative is at times the same as another but for its terms, or in its terms alone."""
    return {
        item: [_varied(rng, alternative) for alternative in alternatives]
        for item, alternatives in plans.items()
    }


def _varied(rng: random.Random, alternative):
    offered = alternative.offered
    if offered.kind == "flights":
        journeys = []
        for journey in offered.journeys:
            segments = [
                s.model_copy(update={"number": rng.choice(["401", "402"])})
                for s in journey.segments
            ]
            journeys.append(journey.model_copy(update={"segments": segments}))
        offered = offered.model_copy(update={"journeys": journeys})
    else:
        named = {"hotel": rng.choice(["Hotel Alfama", "Hotel Chiado"]), "rooms": rng.randint(1, 2)}
        offered = offered.model_copy(update=named)
    fares = [_other_terms(rng, fare) for fare in alternative.fares]
    return alternative.model_copy(update={"offered": offered, "fares": fares})


def _other_terms(rng: random.Random, fare):
    """The fare on terms drawn anew: its total stays."""
    if fare.kind == "stay":
        return fare.model_copy(update={"rate_plan": rng.choice(["FLEXIBLE", "SAVER"])})
    (ticket,) = fare.tickets[:1]
    journeys = [n for each in fare.tickets for n in each.journeys]
    covering = [journeys] if rng.random() < 0.5 else [[n] for n in journeys]
    tickets = [
        ticket.model_copy(
            update={
                "journeys": covered,
                "fare_conditions": rng.choice(["no refund", "full refund"]),
            }
        )
        for covered in covering
    ]
    return fare.model_copy(update={"tickets": tickets})


def earlier_of(rng: random.Random, plans: dict) -> list[Pick]:
    """The picks of an option approved earlier: for most items a fare of the plan, at times on
    terms or with an offer of its own, at times on other days or with other rooms, for some items
    none, and at times a pick of an item no longer in the trip."""
    picks = []
    for item, alternatives in plans.items():
        if not alternatives or rng.random() < 0.15:
            continue
        alternative = rng.choice(alternatives)
        if rng.random() < 0.2:
            alternative = _varied(rng, alternative)
        if rng.random() < 0.4:
            alternative = _moved(rng, alternative)
        fare = rng.choice(alternative.fares)
        picks.append(Pick(item=item, offered=alternative.offered, fare=fare))
    if picks and rng.random() < 0.2:
        picks.append(picks[0].model_copy(update={"item": max(plans) + 1}))
    return picks


def _moved(rng: random.Random, alternative):
    """The same flights with one journey or more on other days, or the same hotel for a night
    more or with a room more."""
    offered = alternative.offered
    if offered.kind == "stay":
        longer = {"check_out": offered.check_out + DAY}
        changed = rng.choice([longer, {"rooms": offered.rooms + 1}])
    else:
        moving = _some(rng, [journey.journey for journey in offered.journeys])
        changed = {
            "journeys": [
                _a_day_later(journey) if journey.journey in moving else journey
                for journey in offered.journeys
            ]
        }
    return alternative.model_copy(update={"offered": offered.model_copy(update=changed)})


def _a_day_later(journey):
    segments = [
        s.model_copy(update={"departs": s.departs + DAY, "arrives": s.arrives + DAY})
        for s in journey.segments
    ]
    return journey.model_copy(update={"segments": segments})


def passed_of(rng: random.Random, requirements) -> list[BrokenLimit]:
    """The soft limits passed by an option approved earlier, as it states them: about half of the
    limits in force, some firm by now and some of another amount by now, and at times a limit no
    longer in force."""
    passed = []
    for each in requirements.budgets:
        for end in ("at_most", "at_least"):
            now = getattr(each, end)
            if now is None or rng.random() < 0.4:
                continue
            amount = now.amount.amount + (rng.choice([-10, 10]) if rng.random() < 0.2 else 0)
            passed.append(BrokenLimit(covers=each.covers, end=end, limit=usd(amount), by=usd(5)))
    if rng.random() < 0.1:
        gone = budget([99], at_most=limit(1)).covers
        passed.append(BrokenLimit(covers=gone, end="at_most", limit=usd(1), by=usd(5)))
    return passed


def marked(rng: random.Random, plans: dict) -> dict:
    """The plans with likings broken, none to two of them by every fare of an alternative and
    none or one by a fare alone."""
    return {
        item: [
            alternative.model_copy(
                update={
                    "breaks": ["a late flight", "a quiet street"][: rng.choice([0, 0, 1, 2])],
                    "fares": [
                        fare.model_copy(update={"breaks": ["a refund"][: rng.choice([0, 0, 1])]})
                        for fare in alternative.fares
                    ],
                }
            )
            for alternative in alternatives
        ]
        for item, alternatives in plans.items()
    }


def approved_case(seed: int, windows: bool):
    """The requirements, the plans, the earlier picks, the limits passed by the option approved,
    and the items held to the likings broken (none in half of the trips), of one generated trip."""
    requirements, plans = case(seed, windows)
    rng = random.Random(f"{seed} {windows}")
    plans = varied(rng, plans)
    earlier, passed = earlier_of(rng, plans), passed_of(rng, requirements)
    held = {item for item in plans if rng.random() < 0.6} if rng.random() < 0.5 else set()
    return requirements, marked(rng, plans), earlier, passed, held
