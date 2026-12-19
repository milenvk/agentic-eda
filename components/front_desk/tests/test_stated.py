"""Nothing stated is changed (design 06, Asking, refusing and showing): a value the customer
states is sent as stated, or the tool refuses the call. Over 2,000 seeded calls of `request_trip`
and 2,000 seeded changes of seeded trips, each composed by the Front Desk's own functions, each
field stated by an accepted call equals the field staged (the projection below), up to the
contract's own form of a value: an amount is compared to the cent, a window of 0 days is no
window, a name is read with the spaces around it cut, the items of a budget are a set, a party's
held infants are a count, and a wish of spaces alone is no wish.

- a party: its name, its adults, its seated children's ages in order, and its held infants;
- a journey: its route, its day and its window, staged once on an item of exactly its parties,
  and every journey staged is one stated by the call or one of an item left by the call;
- journeys asked as one booking (a group of a new trip, a flights addition or replacement):
  exactly one item, holding those journeys alone;
- a stay: its city, its dates and their windows, its rooms, its parties and their own dates;
  rooms stated as null, as not known, are no value stated, and a stay accepted with them holds
  one room, written by code;
- a budget: what it covers (a target; the items written from a group or an addition, together;
  a stay; the items named), its currency, and each end stated with its firmness;
- the words of the wishes.

The seeds reach calls accepted and calls refused, among them the refusals of journeys asked as
one booking past the limit, of an end of a budget stated twice, and of rooms not known where
more than one adult stays: a call refused stages nothing, and is read no further here.
"""

import collections
import random
from datetime import date, timedelta
from decimal import Decimal

from front_desk import agent, coverage, operations
from front_desk import requirements as composing
from front_desk.requirements import Refused
from pydantic import ValidationError
from travel_agency.events.booking import TripRequirements
from trips_read import trip_read

TODAY = date(2027, 2, 1)
START = date(2027, 4, 1)  # the first day a seeded date may take
CITIES = ["LIS", "NYC", "MAD", "BCN", "ROM", "PAR", "BER", "AMS", "OPO", "FAO"]
NAMES = ["Anna", "David", "Lea"]
ADDED_NAMES = ["Mia", "Noah"]
SEEDS = range(2000)


# --- the values of a call, seeded


def an_end(chance: random.Random) -> dict:
    amount = chance.choice(["900", "1200.50", "750.5", "3000.00", "480"])
    return {"amount": amount, "firm": chance.random() < 0.5}


def a_limit(chance: random.Random, currency: str | None = None) -> dict:
    """A price range stating one end or both, in US dollars mostly."""
    ends = chance.choice([("at_most",), ("at_least",), ("at_most", "at_least")])
    stated = {"currency": currency or chance.choice(["USD", "USD", "EUR"])}
    for end in ("at_most", "at_least"):
        stated[end] = an_end(chance) if end in ends else None
    return stated


def a_party(chance: random.Random, name: str) -> dict:
    """A party, its name written with spaces around it at times."""
    return {
        "name": chance.choice([name, f" {name} "]),
        "adults": chance.randint(1, 3),
        "children": [chance.randint(2, 17) for _ in range(chance.randint(0, 2))],
        "infants_held": chance.randint(0, 1),
    }


def a_journey(chance: random.Random, taken: set) -> dict:
    """A journey of a route and a day not `taken`, with a window at times."""
    while True:
        origin, destination = chance.sample(CITIES, 2)
        day = START + timedelta(days=chance.randint(0, 120))
        if (origin, destination, day) not in taken:
            taken.add((origin, destination, day))
            break
    return {
        "origin": origin,
        "destination": destination,
        "departure_date": day.isoformat(),
        "days_before": chance.choice([0, 0, 0, 1, 2]),
        "days_after": chance.choice([0, 0, 0, 1]),
    }


def a_stay(chance: random.Random, parties: list) -> dict:
    """A stay of the parties given, its rooms stated, null at times, with own dates and a budget
    at times."""
    check_in = START + timedelta(days=chance.randint(0, 120))
    nights = chance.randint(1, 6)
    check_out = check_in + timedelta(days=nights)
    own = []
    if len(parties) > 1 and nights > 1 and chance.random() < 0.3:
        own = [{"party": parties[0], "from_date": (check_in + timedelta(days=1)).isoformat(),
                "to_date": None}]  # fmt: skip
    return {
        "parties": list(parties),
        "own_dates": own,
        "city": chance.choice(CITIES),
        "check_in": check_in.isoformat(),
        "check_out": check_out.isoformat(),
        "check_in_days_before": chance.choice([0, 0, 0, 1]),
        "check_in_days_after": 0,
        "check_out_days_before": 0,
        "check_out_days_after": chance.choice([0, 0, 0, 1]),
        "rooms": None if chance.random() < 0.15 else chance.randint(1, 3),
        "budget": a_limit(chance) if chance.random() < 0.3 else None,
    }


def a_new_trip(chance: random.Random) -> dict:
    """The arguments of a call of `request_trip`: up to three parties, up to twelve journeys of
    their sets, up to two groups asked, each as one booking or not, with a budget at times, up to
    two stays, a stay for each party on no other item, up to two budgets for a target, one at
    times stated twice, and words about wishes."""
    names = NAMES[: chance.randint(1, 3)]
    sets = [[name] for name in names] + ([list(names)] if len(names) > 1 else [])
    taken: set = set()
    journeys = [
        {**a_journey(chance, taken), "parties": chance.choice(sets)}
        for _ in range(chance.randint(0, 12))
    ]
    groups, free = [], list(range(1, len(journeys) + 1))
    for _ in range(chance.randint(0, 2)):
        if not free:
            break
        parties = journeys[chance.choice(free) - 1]["parties"]
        same = [place for place in free if journeys[place - 1]["parties"] == parties]
        places = chance.sample(same, chance.randint(1, len(same)))
        budget = a_limit(chance) if chance.random() < 0.3 else None
        groups.append({"journeys": places, "one_booking": chance.random() < 0.5, "budget": budget})
        free = [place for place in free if place not in places]
    stays = [a_stay(chance, chance.choice(sets)) for _ in range(chance.randint(0, 2))]
    on = {name for each in [*journeys, *stays] for name in each["parties"]}
    stays += [a_stay(chance, [name]) for name in names if name not in on]
    budgets = []
    for _ in range(chance.randint(0, 2)):
        target = chance.choice(["everything", "flights", "stays"])
        budgets.append({"target": target, **a_limit(chance, "USD")})
    if budgets and chance.random() < 0.3:
        budgets.append({**budgets[0], **a_limit(chance, chance.choice(["USD", "USD", "EUR"]))})
    return {
        "parties": [a_party(chance, name) for name in names],
        "journeys": journeys,
        "bought_together": groups,
        "stays": stays,
        "budgets": budgets,
        "wishes": chance.choice([None, "Quiet rooms.", "  A view of the sea.  ", "   "]),
    }


def opened(arguments: dict) -> composing.Opened:
    """A new trip composed from the arguments, as `request_trip` composes it."""
    return composing.opened(
        [composing.PartyStated.model_validate(each) for each in arguments["parties"]],
        [composing.JourneyStated.model_validate(each) for each in arguments["journeys"]],
        [composing.FlightsGroup.model_validate(each) for each in arguments["bought_together"]],
        [composing.StayStated.model_validate(each) for each in arguments["stays"]],
        [composing.BudgetStated.model_validate(each) for each in arguments["budgets"]],
        None,
        TODAY,
    )


# --- the projection: each value as stated, and as staged


def day(value: str | None) -> date | None:
    return None if value is None else date.fromisoformat(value)


def journey_stated(journey: dict, parties) -> tuple:
    return (journey["origin"], journey["destination"], day(journey["departure_date"]),
            journey.get("days_before", 0), journey.get("days_after", 0),
            frozenset(parties))  # fmt: skip


def journeys_staged(staged: TripRequirements, by) -> dict[int, collections.Counter]:
    """The journeys of each flights item staged, by number, each with its parties read by `by`
    (a party's number to what a stated journey names it by)."""
    return {
        item.item: collections.Counter(
            (j.origin, j.destination, j.departure_date, j.days_before or 0, j.days_after or 0,
             frozenset(by(part.party) for part in item.parties))
            for j in item.wanted.journeys
        )  # fmt: skip
        for item in staged.items
        if item.wanted.kind == "flights"
    }


def every_journey(by_item: dict[int, collections.Counter]) -> collections.Counter:
    return sum(by_item.values(), collections.Counter())


def one_item_holding(by_item: dict[int, collections.Counter], stated: collections.Counter) -> bool:
    """Whether one item holds exactly the journeys stated, and no other item holds any of them."""
    holding = [number for number, held in by_item.items() if held & stated]
    return len(holding) == 1 and by_item[holding[0]] == stated


def items_holding(by_item: dict[int, collections.Counter], stated: collections.Counter) -> tuple:
    return tuple(sorted(number for number, held in by_item.items() if held & stated))


def budget_on(staged: TripRequirements, key: coverage.Key):
    found = [each for each in staged.budgets if coverage.key(each.covers) == key]
    assert len(found) == 1, (key, staged.budgets)
    return found[0]


def end_equal(held, stated: dict | None, currency: str) -> bool:
    if stated is None:
        return held is None
    return held is not None and (held.amount.currency, held.amount.amount, held.firm) == (
        currency, Decimal(stated["amount"]), stated["firm"]
    )


def limit_kept(held, stated: dict, whole: bool) -> bool:
    """Each end of the limit stated equal to the budget staged; where the limit is not stated
    `whole`, an end stated null is no end stated."""
    return all(
        end_equal(getattr(held, end), stated[end], stated["currency"])
        for end in ("at_most", "at_least")
        if whole or stated[end] is not None
    )


def party_kept(held, stated: dict) -> bool:
    seated = [child.age for child in held.children if child.own_seat]
    infants = sum(1 for child in held.children if not child.own_seat)
    return (held.name, held.adults, seated, infants) == (
        stated["name"].strip(), stated["adults"], list(stated["children"]),
        stated.get("infants_held", 0),
    )  # fmt: skip


def stay_kept(held, stated: dict, by) -> bool:
    """A stay staged as stated: `by` reads a party's number as the stay names it."""
    wanted = held.wanted
    own = {by(part.party): (part.from_date, part.to_date) for part in held.parties
           if part.from_date is not None or part.to_date is not None}  # fmt: skip
    stated_own = {each["party"]: (day(each["from_date"]), day(each["to_date"]))
                  for each in stated.get("own_dates", [])}  # fmt: skip
    windows = (
        composing.days(wanted.check_in, wanted.earliest_check_in),
        composing.days(wanted.latest_check_in, wanted.check_in),
        composing.days(wanted.check_out, wanted.earliest_check_out),
        composing.days(wanted.latest_check_out, wanted.check_out),
    )
    stated_windows = tuple(stated.get(field, 0) for field in (
        "check_in_days_before", "check_in_days_after", "check_out_days_before",
        "check_out_days_after"))  # fmt: skip
    rooms = stated.get("rooms")
    return (
        (wanted.city, wanted.check_in, wanted.check_out) ==
        (stated["city"], day(stated["check_in"]), day(stated["check_out"]))
        and windows == stated_windows
        and wanted.rooms == (1 if rooms is None else rooms)
        and {by(part.party) for part in held.parties} == set(stated["parties"])
        and own == stated_own
    )  # fmt: skip


# --- a new trip


def kept_by_a_new_trip(arguments: dict, made: composing.Opened) -> list[str]:
    """Each stated value of a new trip found changed in what is staged."""
    staged = made.requirements
    names = {party.party: party.name for party in staged.parties}
    found = []
    for stated in arguments["parties"]:
        (held,) = [p for p in staged.parties if p.name == stated["name"].strip()]
        if not party_kept(held, stated):
            found.append(f"party {stated['name']!r}")
    by_item = journeys_staged(staged, names.__getitem__)
    stated_journeys = [journey_stated(j, j["parties"]) for j in arguments["journeys"]]
    if every_journey(by_item) != collections.Counter(stated_journeys):
        found.append("the journeys")
    for place, group in enumerate(arguments["bought_together"], 1):
        held = collections.Counter(stated_journeys[p - 1] for p in group["journeys"])
        if group["one_booking"] and not one_item_holding(by_item, held):
            found.append(f"group {place}, one booking, cut")
        if group["budget"] is not None:
            key = ("items", items_holding(by_item, held))
            if not limit_kept(budget_on(staged, key), group["budget"], whole=True):
                found.append(f"the budget of group {place}")
    first_stay = len(by_item) + 1
    items = {item.item: item for item in staged.items}
    for number, stated in enumerate(arguments["stays"], first_stay):
        if not stay_kept(items[number], stated, names.__getitem__):
            found.append(f"stay {number}")
        if stated["budget"] is not None:
            held = budget_on(staged, ("items", (number,)))
            if not limit_kept(held, stated["budget"], whole=True):
                found.append(f"the budget of stay {number}")
    for stated in arguments["budgets"]:
        held = budget_on(staged, coverage.key(composing.TARGETS[stated["target"]]))
        if not limit_kept(held, stated, whole=False):
            found.append(f"the budget for {stated['target']}")
    if agent.words_of(arguments["wishes"]) != (arguments["wishes"] or "").strip():
        found.append("the wishes")
    return found


def new_trips():
    """Each seed's new trip, and what composing it gave: the trip composed, or the refusal."""
    for seed in SEEDS:
        arguments = a_new_trip(random.Random(seed))
        try:
            yield seed, arguments, opened(arguments)
        except (Refused, ValidationError) as refusal:
            yield seed, arguments, refusal


def reading(made) -> str:
    """What composing a call gave: accepted, or the sentence of its refusal."""
    if isinstance(made, Refused):
        return made.said.sentence.name
    return "contract_error" if isinstance(made, ValidationError) else "accepted"


def test_each_value_a_new_trip_states_is_staged_as_stated():
    reached = collections.Counter()
    for seed, arguments, made in new_trips():
        reached[reading(made)] += 1
        if reading(made) == "accepted":
            assert kept_by_a_new_trip(arguments, made) == [], seed
    assert reached["accepted"] >= 1000, reached
    assert reached["journeys_grouped_wrong.limit"] and reached["budget_in_force.twice"], reached
    assert reached["piece_unknown"], reached


# --- a change of a seeded trip


def trips_opened():
    """The new trips accepted, from the seeds after those of the new trips."""
    seed = len(SEEDS)
    while True:
        seed += 1
        arguments = a_new_trip(random.Random(seed))
        try:
            yield opened(arguments)
        except (Refused, ValidationError):
            continue


def whole_of(part: dict) -> dict:
    """A part shown, less its first key: the whole entry of its replacement."""
    return dict(list(part.items())[1:])


def a_change(chance: random.Random, staged: TripRequirements) -> list[dict]:
    """Up to five operations on a trip, each naming a part named by no other: a party added
    with a stay of its own, or replaced; flights added, replaced or removed, each with journeys
    of routes and days not held by the trip, asked as one booking or not; a stay added or
    replaced; a budget for a target added or replaced; a budget on items added; a wish added."""
    shown = composing.shown(staged)
    numbers = [party["party"] for party in shown["parties"]]
    taken = {(j["origin"], j["destination"], day(j["departure_date"]))
             for item in shown["flights"] for j in item["journeys"]}  # fmt: skip
    held_targets = {each["budget"] for each in shown["budgets"]}
    named, made = set(), []
    for _ in range(chance.randint(1, 5)):
        kind = chance.choice(["add party", "replace party", "add flights", "replace flights",
                              "remove flights", "add stay", "replace stay", "add budget",
                              "replace budget", "add items budget", "add wish"])  # fmt: skip
        if kind == "add party" and "party added" not in named:
            named.add("party added")
            name = chance.choice(ADDED_NAMES)
            stay = {**a_stay(chance, []), "parties_added": [name]}
            made += [{"add": {"party": a_party(chance, name)}}, {"add": {"stay": stay}}]
        elif kind == "replace party":
            number = chance.choice(numbers)
            if ("party", number) in named:
                continue
            named.add(("party", number))
            (now,) = [p for p in shown["parties"] if p["party"] == number]
            whole = a_party(chance, now["name"])
            made.append({"replace": {"party": {"number": number, "with": whole}}})
        elif kind == "add flights":
            parties = chance.sample(numbers, chance.randint(1, len(numbers)))
            journeys = [a_journey(chance, taken) for _ in range(chance.randint(1, 8))]
            entry = {"parties": parties, "journeys": journeys,
                     "one_booking": chance.random() < 0.5,
                     "budget": a_limit(chance) if chance.random() < 0.3 else None}  # fmt: skip
            made.append({"add": {"flights": entry}})
        elif kind in ("replace flights", "remove flights") and shown["flights"]:
            item = chance.choice(shown["flights"])
            if ("item", item["flights"]) in named:
                continue
            named.add(("item", item["flights"]))
            if kind == "remove flights":
                made.append({"remove": {"flights": item["flights"]}})
                continue
            kept = chance.sample(item["journeys"], chance.randint(0, len(item["journeys"])))
            journeys = kept + [a_journey(chance, taken) for _ in range(chance.randint(0, 7))]
            if not journeys:
                journeys = [a_journey(chance, taken)]
            whole = {**whole_of(item), "journeys": journeys}
            made.append({"replace": {"flights": {"number": item["flights"],
                                                 "one_booking": chance.random() < 0.5,
                                                 "with": whole}}})  # fmt: skip
        elif kind == "add stay":
            made.append({"add": {"stay": a_stay(chance, chance.sample(numbers, 1))}})
        elif kind == "replace stay" and shown["stays"]:
            stay = chance.choice(shown["stays"])
            if ("item", stay["stay"]) in named:
                continue
            named.add(("item", stay["stay"]))
            rooms = None if chance.random() < 0.15 else chance.randint(1, 3)
            whole = {**whole_of(stay), "rooms": rooms,
                     "city": chance.choice(CITIES)}  # fmt: skip
            made.append({"replace": {"stay": {"number": stay["stay"], "with": whole}}})
        elif kind == "add budget":
            target = chance.choice(["everything", "flights", "stays"])
            if target in held_targets or ("budget", target) in named:
                continue
            named.add(("budget", target))
            made.append({"add": {"budget": {"target": target, **a_limit(chance)}}})
        elif kind == "replace budget" and shown["budgets"]:
            target = chance.choice(sorted(held_targets))
            if ("budget", target) in named:
                continue
            named.add(("budget", target))
            made.append({"replace": {"budget": {"target": target, "with": a_limit(chance)}}})
        elif kind == "add items budget":
            every = [item.item for item in staged.items]
            chosen = chance.sample(every, chance.randint(1, len(every)))
            if ("items budget", tuple(sorted(chosen))) in named:
                continue
            named.add(("items budget", tuple(sorted(chosen))))
            entry = {"items": chosen + chance.sample(chosen, 1), **a_limit(chance)}
            made.append({"add": {"items_budget": entry}})
        elif kind == "add wish":
            made.append({"add": {"wish": chance.choice(["Near the sea.", "  Late check-in. ",
                                                         "   "])}})  # fmt: skip
    return made


def kept_by_a_change(before: TripRequirements, stated: list[dict], made) -> list[str]:
    """Each stated value of a change found changed in what is staged."""
    staged = made.requirements
    found = []
    parties = {party.party: party for party in staged.parties}
    names = {composing.folded(party.name): number for number, party in parties.items()}
    by_item = journeys_staged(staged, lambda number: number)
    in_force = journeys_staged(before, lambda number: number)
    named_flights = set()
    for op in stated:
        under = op.get("replace") or op.get("remove") or {}
        if "flights" in under:
            named = under["flights"]
            named_flights.add(named if isinstance(named, int) else named["number"])
    expected = collections.Counter()
    for number, held in in_force.items():
        if number not in named_flights:
            expected += held
    items = {item.item: item for item in staged.items}
    stays_before = {item.item for item in before.items if item.wanted.kind == "stay"}
    wishes = []
    for op in stated:
        (verb,) = op
        (kind, value) = next(iter(op[verb].items()))
        if kind == "party" and verb == "replace":
            if not party_kept(parties[value["number"]], value["with"]):
                found.append(f"party {value['number']}")
        elif kind == "party":
            if not party_kept(parties[names[composing.folded(value["name"])]], value):
                found.append(f"party {value['name']!r}")
        elif kind == "flights" and verb != "remove":
            entry = value if verb == "add" else value["with"]
            numbers = set(entry["parties"])
            held = collections.Counter(journey_stated(j, numbers) for j in entry["journeys"])
            expected += held
            if value["one_booking"] and not one_item_holding(by_item, held):
                found.append(f"flights {verb}, one booking, cut")
            if verb == "add" and value["budget"] is not None:
                key = ("items", items_holding(by_item, held))
                if not limit_kept(budget_on(staged, key), value["budget"], whole=True):
                    found.append("the budget of flights added")
        elif kind == "stay" and verb == "replace":
            if not stay_kept(items[value["number"]], value["with"], lambda number: number):
                found.append(f"stay {value['number']}")
        elif kind == "stay":
            added = [names[composing.folded(name)] for name in value.get("parties_added", [])]
            stated_stay = {**value, "parties": [*value["parties"], *added]}
            held = [item for number, item in items.items()
                    if item.wanted.kind == "stay" and number not in stays_before
                    and stay_kept(item, stated_stay, lambda number: number)]  # fmt: skip
            if len(held) != 1:
                found.append("a stay added")
            elif value["budget"] is not None:
                each = budget_on(staged, ("items", (held[0].item,)))
                if not limit_kept(each, value["budget"], whole=True):
                    found.append("the budget of a stay added")
        elif kind == "budget":
            target = value["target"]
            limit = value if verb == "add" else value["with"]
            held = budget_on(staged, coverage.key(composing.TARGETS[target]))
            if not limit_kept(held, limit, whole=True):
                found.append(f"the budget for {target}")
        elif kind == "items_budget":
            key = ("items", tuple(sorted(set(value["items"]))))
            if not limit_kept(budget_on(staged, key), value, whole=True):
                found.append(f"the budget on {key[1]}")
        elif kind == "wish":
            wishes.append(value)
    if every_journey(by_item) != expected:
        found.append("the journeys")
    words = [each.strip() for each in wishes if each.strip()]
    if (made.preferences.split("\n") if made.preferences else []) != words:
        found.append("the wishes")
    return found


def changes():
    """Each seed's change of a seeded trip, and what composing it gave: the change composed, or
    the refusal."""
    trips = trips_opened()
    for seed in SEEDS:
        chance = random.Random(seed)
        made = next(trips)
        before = made.requirements
        stated = a_change(chance, before)
        read = trip_read(stated=before, next_item=len(before.items) + 1,
                         next_party=len(before.parties) + 1)  # fmt: skip
        try:
            named = operations.read([operations.Operation.model_validate(op) for op in stated])
            yield seed, before, stated, operations.changed(
                operations.start(read), named, None, TODAY
            )
        except (Refused, ValidationError) as refusal:
            yield seed, before, stated, refusal


def test_each_value_a_change_states_is_staged_as_stated():
    reached = collections.Counter()
    for seed, before, stated, made in changes():
        reached[reading(made)] += 1
        if reading(made) == "accepted":
            assert kept_by_a_change(before, stated, made) == [], seed
    assert reached["accepted"] >= 1000, reached
    assert reached["journeys_grouped_wrong.limit_change"] and reached["piece_unknown"], reached
