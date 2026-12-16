"""The budgets stated by the trip tools (design 06, Conversational Tools 6 and 7: a budget on
chosen items, and a removal and the budgets), each called by the scripted model in a turn of
the running Front Desk:

- a budget on one item is stated on that item's own entry, and Python writes the item's number
  into it; a budget on items of the trip names them by number in `set_item_budgets`; a budget
  for everything, the flights or the stays is stated by its target;
- an entry meets the budget in force of the same key, the Front Desk's own key of a coverage:
  each end stated replaces that end, an end not stated stays, and the budget keeps its
  coverage as stored; with no such budget, one is added, its coverage written in the form of
  the key;
- a removal takes the removed item out of every budget naming it, and a budget left covering
  no item leaves the requirements, named in the tool's result by its coverage before the
  removal; a budget for a kind leaves only where no item of that kind is left once the items
  added by the call are in;
- an entry stating neither end stages nothing;
- what stays the Booking agent's to refuse is staged as composed.

No test reads a budget by its place in the list: each finds a budget by its key, through
`budget_on`.
"""

import json

import pytest
from conftest import ANNA, DAVID
from facts import TRIP_ID, everything, items, kinds, requirements
from front_desk import coverage, requirements as composing
from pydantic import ValidationError
from scripted import call
from test_trip_tools import (
    CHANGE,
    REQUESTED,
    a_turn,
    both,
    change,
    flights,
    flights_item,
    party,
    schemas,
    stated_of,
    stay,
    stay_item,
    staged,
)
from travel_agency.events.booking import Budget, TripRequirements
from travel_agency.events.planning import Money, PriceLimit
from trips_read import budget, limit, trip_read


def budget_on(stated: TripRequirements, covers) -> Budget | None:
    """The one budget of the requirements whose key is the key of `covers`, found by its key and
    never by its place; None where no budget has it. Two budgets of one key fail the test."""
    found = [each for each in stated.budgets if coverage.key(each.covers) == coverage.key(covers)]
    assert len(found) <= 1, found
    return next(iter(found), None)


def usd(amount: str, firm: bool = False) -> dict:
    """One end of a limit, as a model writes it."""
    return {"amount": amount, "firm": firm}


def held(amount, firm: bool = False) -> PriceLimit:
    return PriceLimit(amount=Money(amount=str(amount), currency="USD"), firm=firm)


def covered_items(stated: TripRequirements, each: Budget) -> set[int]:
    """The items of the trip covered by a budget, by the test's own reading."""
    covers = each.covers
    if covers.kind == "everything":
        return {item.item for item in stated.items}
    if covers.kind == "kinds":
        return {item.item for item in stated.items if item.wanted.kind in covers.kinds}
    return set(covers.items) & {item.item for item in stated.items}


def four_and_five() -> TripRequirements:
    """The trip of `facts` with its stays numbered 4 and 5: stays 2 and 3 left in earlier
    changes, and the same stays added again."""
    stated = requirements()
    return stated.model_copy(
        update={
            "items": [
                flights_item(1, both()),
                stay_item(4, 10, 14, both()),
                stay_item(5, 14, 17, both()),
            ]
        }
    )


# --- request_trip


# The firmness of an end, as the field's description tells it: what the field means alone, the
# rule of firmness being the prompt's (design 06, Budgets).
FIRM = "Whether this end binds: true for a bound not to pass, false for a liking."


def test_the_description_of_firm_says_only_what_the_field_means():
    assert composing.Total.model_fields["firm"].description == FIRM


def test_an_end_states_its_firmness_and_none_is_filled_by_default():
    """A default would fill a fact decided by the customer's words: an end without `firm` is
    refused where the model writes it."""
    assert composing.Total.model_fields["firm"].is_required()
    with pytest.raises(ValidationError, match="firm"):
        composing.Total.model_validate({"amount": "900.00"})


async def test_request_trip_writes_a_budget_on_one_stay_under_the_number_python_gave_it(talking):
    """The budget of the second of two stays covers item 3, the flights numbered first;
    the call's arguments hold no item number."""
    arguments = {
        "parties": [party("Anna")],
        "stays": [
            stay("Anna", check_in=10, check_out=14),
            {
                **stay("Anna", check_in=14, check_out=17),
                "budget": {"currency": "USD", "at_most": usd("900.00", firm=True)},
            },
        ],
        "flights": [flights("Anna")],
    }

    await a_turn(talking, [call("request_trip", **arguments)])

    (request,) = staged(talking, REQUESTED)
    stated = stated_of(request)
    assert [(item.item, item.wanted.kind) for item in stated.items] == [
        (1, "flights"),
        (2, "stay"),
        (3, "stay"),
    ]
    assert stated.budgets == [budget(items(3), at_most=held("900.00", firm=True))]
    assert '"item' not in json.dumps(arguments)


async def test_request_trip_writes_each_target_in_the_form_of_its_key(talking):
    targets = [
        {"target": "everything", "currency": "USD", "at_most": usd("3000")},
        {"target": "flights", "currency": "USD", "at_least": usd("400")},
        {"target": "stays", "currency": "USD", "at_most": usd("1500", firm=True)},
    ]
    arguments = {
        "parties": [party("Anna")],
        "flights": [flights("Anna")],
        "stays": [stay("Anna")],
        "budgets": targets,
    }

    await a_turn(talking, [call("request_trip", **arguments)])

    (request,) = staged(talking, REQUESTED)
    stated = stated_of(request)
    assert sorted(stated.budgets, key=lambda each: coverage.key(each.covers)) == [
        budget(everything(), at_most=held(3000)),
        budget(kinds("flights"), at_least=held(400)),
        budget(kinds("stay"), at_most=held(1500, firm=True)),
    ]


# --- set_item_budgets


async def test_set_item_budgets_adds_a_budget_on_an_item_with_no_budget_of_that_coverage(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read(budgets=[budget(everything(), at_most=limit(3000))]))
    entry = {"items": [2], "currency": "USD", "at_most": usd("900")}

    await a_turn(talking, [change(set_item_budgets=[entry])])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert budget_on(stated, items(2)) == budget(items(2), at_most=held(900))
    assert budget_on(stated, everything()) == budget(everything(), at_most=limit(3000))
    assert len(stated.budgets) == 2


async def test_set_item_budgets_replaces_the_end_stated_and_keeps_the_other(talking, trips):
    """The highest total raised, the lowest total kept, and no budget added."""
    held_budget = budget(items(2), at_most=limit(900), at_least=limit(300, firm=True))
    trips.add(ANNA, TRIP_ID, trip_read(budgets=[held_budget]))
    entry = {"items": [2], "currency": "USD", "at_most": usd("1100.50")}

    await a_turn(talking, [change(set_item_budgets=[entry])])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert stated.budgets == [
        budget(items(2), at_most=held("1100.50"), at_least=limit(300, firm=True))
    ]


@pytest.mark.parametrize("named", [[4, 5], [5, 5, 4]])
async def test_an_entry_naming_a_budgets_items_in_another_order_changes_that_budget(
    talking, trips, named
):
    """A budget stored on items 5, 4, 5, met by its key; its coverage kept as stored."""
    stored = budget(items(5, 4, 5), at_most=limit(2000))
    trips.add(
        ANNA, TRIP_ID, trip_read(stated=four_and_five().model_copy(update={"budgets": [stored]}))
    )
    entry = {"items": named, "currency": "USD", "at_least": usd("800")}

    await a_turn(talking, [change(set_item_budgets=[entry])])

    (request,) = staged(talking, CHANGE)
    assert stated_of(request).budgets == [
        budget(items(5, 4, 5), at_most=limit(2000), at_least=held(800))
    ]


async def test_an_entry_on_items_with_no_budget_writes_them_sorted_each_once(talking, trips):
    """Items 5, 4, 4 are written as items 4 and 5."""
    trips.add(ANNA, TRIP_ID, trip_read(stated=four_and_five()))
    entry = {"items": [5, 4, 4], "currency": "USD", "at_most": usd("2000")}

    await a_turn(talking, [change(set_item_budgets=[entry])])

    (request,) = staged(talking, CHANGE)
    assert stated_of(request).budgets == [budget(items(4, 5), at_most=held(2000))]


async def test_set_budgets_for_the_stays_meets_a_budget_stored_with_a_repeat(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read(budgets=[budget(kinds("stay", "stay"), at_most=limit(900))]))
    entry = {"target": "stays", "currency": "USD", "at_most": usd("950")}

    await a_turn(talking, [change(set_budgets=[entry])])

    (request,) = staged(talking, CHANGE)
    assert stated_of(request).budgets == [budget(kinds("stay", "stay"), at_most=held(950))]


# --- an item added with a budget of its own


async def test_a_stay_added_with_a_budget_names_the_number_given_to_it(talking, trips):
    """The next number never used, read from `TripsView`, written by Python."""
    trips.add(ANNA, TRIP_ID, trip_read(next_item=7))
    added = {
        **stay("Anna", check_in=17, check_out=19),
        "budget": {"currency": "USD", "at_most": usd("400"), "at_least": usd("150")},
    }

    await a_turn(talking, [change(add_stays=[added])])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert [item.item for item in stated.items] == [1, 2, 3, 7]
    assert stated.budgets == [budget(items(7), at_most=held(400), at_least=held(150))]


async def test_two_items_added_each_with_a_budget_take_their_own_numbers(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())
    limit_of = {"currency": "USD", "at_most": usd("400")}
    lists = {
        "add_flights": [{**flights("Anna"), "budget": {**limit_of, "at_most": usd("700")}}],
        "add_stays": [{**stay("Anna", check_in=17, check_out=19), "budget": limit_of}],
    }

    await a_turn(talking, [change(**lists)])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert budget_on(stated, items(4)) == budget(items(4), at_most=held(700))
    assert budget_on(stated, items(5)) == budget(items(5), at_most=held(400))


# --- a removal and the budgets


async def test_an_item_removed_leaves_every_budget_naming_it(talking, trips):
    """A budget on two items names the other, and a budget on that item alone leaves."""
    in_force = [budget(items(2, 3), at_most=limit(1500)), budget(items(2), at_most=limit(900))]
    trips.add(ANNA, TRIP_ID, trip_read(budgets=in_force))

    (answer,) = await a_turn(talking, [change(remove_items=[2])])

    (request,) = staged(talking, CHANGE)
    assert stated_of(request).budgets == [budget(items(3), at_most=limit(1500))]
    assert answer["content"]["budgets_dropped"] == ["item 2"]


async def test_a_removal_cuts_a_budget_stored_with_a_repeat_to_the_items_left(talking, trips):
    """A budget stored on items 5, 4, 5, item 5 removed, covers item 4 alone."""
    stored = budget(items(5, 4, 5), at_most=limit(2000))
    trips.add(
        ANNA, TRIP_ID, trip_read(stated=four_and_five().model_copy(update={"budgets": [stored]}))
    )

    (answer,) = await a_turn(talking, [change(remove_items=[5])])

    (request,) = staged(talking, CHANGE)
    assert stated_of(request).budgets == [budget(items(4), at_most=limit(2000))]
    assert answer["content"]["budgets_dropped"] == []


async def test_a_removal_keeps_the_rest_of_a_budgets_items_as_stored(talking, trips):
    """Rule 1 takes the removed item out and nothing else: the items left keep their order and
    their repeat."""
    trips.add(ANNA, TRIP_ID, trip_read(budgets=[budget(items(3, 1, 3, 2), at_most=limit(2000))]))

    await a_turn(talking, [change(remove_items=[2])])

    (request,) = staged(talking, CHANGE)
    assert stated_of(request).budgets == [budget(items(3, 1, 3), at_most=limit(2000))]


def one_stay() -> TripRequirements:
    """The flights of `facts` and one stay, under a budget for the stays and one for
    everything."""
    stated = requirements()
    return stated.model_copy(
        update={
            "items": [flights_item(1, both()), stay_item(2, 10, 17, both())],
            "budgets": [
                budget(kinds("stay"), at_most=limit(800)),
                budget(everything(), at_most=limit(3000)),
            ],
        }
    )


@pytest.mark.parametrize(
    "stated,lists",
    [
        (one_stay(), {"remove_items": [2]}),
        (
            one_stay().model_copy(
                update={
                    "parties": requirements().parties,
                    "items": [flights_item(1, both(ANNA)), stay_item(2, 10, 17, both(DAVID))],
                }
            ),
            {"remove_parties": ["David"]},
        ),
    ],
)
async def test_the_last_stay_removed_drops_the_budget_for_the_stays_and_says_so(
    talking, trips, stated, lists
):
    """By an item removed, and by a party removed with its only stay; every budget left
    covers an item."""
    trips.add(ANNA, TRIP_ID, trip_read(stated=stated))

    (answer,) = await a_turn(talking, [change(**lists)])

    (request,) = staged(talking, CHANGE)
    stated_after = stated_of(request)
    assert budget_on(stated_after, kinds("stay")) is None
    assert budget_on(stated_after, everything()) == budget(everything(), at_most=limit(3000))
    assert all(covered_items(stated_after, each) for each in stated_after.budgets)
    assert answer["content"]["budgets_dropped"] == ["the stays"]


@pytest.mark.parametrize(
    "kind,removed,added",
    [
        ("stay", 2, {"add_stays": [stay("Anna", "David", check_in=10, check_out=17)]}),
        ("flights", 1, {"add_flights": [flights("Anna", "David")]}),
    ],
)
async def test_the_only_item_of_a_kind_swapped_in_one_call_keeps_the_budget_for_that_kind(
    talking, trips, kind, removed, added
):
    """A budget for a kind leaves only where no item of that kind is left once the items added
    by the call are in. Accepted by the Booking agent's checks."""
    for_kind = budget(kinds(kind), at_most=limit(800))
    in_force = [for_kind, budget(everything(), at_most=limit(3000))]
    stated = one_stay().model_copy(update={"budgets": in_force})
    trips.add(ANNA, TRIP_ID, trip_read(stated=stated, next_item=3))

    (answer,) = await a_turn(talking, [change(remove_items=[removed], **added)])

    (request,) = staged(talking, CHANGE)
    stated_after = stated_of(request)
    assert sorted(item.item for item in stated_after.items) == sorted({1, 2, 3} - {removed})
    assert budget_on(stated_after, kinds(kind)) == for_kind
    assert budget_on(stated_after, everything()) == budget(everything(), at_most=limit(3000))
    assert answer["content"]["budgets_dropped"] == []


@pytest.mark.parametrize(
    "added,expected,left",
    [
        (
            {"add_stays": [stay("Anna", "David", check_in=10, check_out=17)]},
            budget(kinds("stay"), at_most=held(700), at_least=limit(200)),
            [],
        ),
        ({}, None, ["the stays"]),
    ],
)
async def test_the_last_stay_removed_with_an_entry_for_the_stays_is_told_as_staged(
    talking, trips, added, expected, left
):
    """The entry meets the budget for the stays; with a stay added that budget stays, and with
    none it leaves with the removal, and the tool's result says so. Both are accepted by the
    Booking agent's checks."""
    stays = budget(kinds("stay"), at_most=limit(800), at_least=limit(200))
    trips.add(
        ANNA,
        TRIP_ID,
        trip_read(stated=one_stay().model_copy(update={"budgets": [stays]}), next_item=3),
    )
    entry = {"target": "stays", "currency": "USD", "at_most": usd("700")}

    (answer,) = await a_turn(talking, [change(remove_items=[2], set_budgets=[entry], **added)])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert budget_on(stated, kinds("stay")) == expected
    assert all(covered_items(stated, each) for each in stated.budgets)
    assert answer["content"]["budgets_dropped"] == left


async def test_a_budget_on_both_kinds_stays_when_one_of_its_kinds_leaves(talking, trips):
    """The flights removed, a budget on the flights and the stays still covers the stays, as the
    Booking agent reads it."""
    both_kinds = budget(kinds("flights", "stay"), at_most=limit(3000))
    trips.add(ANNA, TRIP_ID, trip_read(budgets=[both_kinds]))

    (answer,) = await a_turn(talking, [change(remove_items=[1])])

    (request,) = staged(talking, CHANGE)
    assert stated_of(request).budgets == [both_kinds]
    assert answer["content"]["budgets_dropped"] == []


@pytest.mark.parametrize(
    "in_force,removed",
    [
        ([budget(kinds("stay"), at_most=limit(900)), budget(items(3), at_most=limit(500))], [2]),
        (
            [
                budget(everything(), at_most=limit(3000)),
                budget(kinds("flights"), at_most=limit(900)),
            ],
            [2, 3],
        ),
        ([budget(items(2, 3), at_most=limit(1500)), budget(items(3), at_most=limit(500))], [2]),
        (
            [budget(everything(), at_most=limit(3000)), budget(items(1, 2), at_most=limit(2000))],
            [3],
        ),
    ],
)
async def test_a_removal_leaving_two_budgets_on_the_same_items_is_staged_as_composed(
    talking, trips, in_force, removed
):
    """A removal leaving two budgets on the same items, in four of its forms (the fourth: a
    budget for everything beside a budget on items 1 and 2, item 3 removed): the refusal is the
    Booking agent's, which compares the items covered; the tool's result names no budget
    dropped."""
    trips.add(ANNA, TRIP_ID, trip_read(budgets=in_force))

    (answer,) = await a_turn(talking, [change(remove_items=removed)])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert len(stated.budgets) == 2
    first, second = (covered_items(stated, each) for each in stated.budgets)
    assert first == second
    assert answer["content"]["budgets_dropped"] == []


# --- a part above its whole, mended by a new end

PART = budget(items(1, 2), at_least=limit(1000))
WHOLE = budget(kinds("stay"), at_most=limit(800))


async def test_a_removal_leaving_a_part_above_its_whole_is_staged_as_composed(talking, trips):
    """The flights removed, the budget on items 1 and 2 covers stay 2 alone, inside the
    budget for the stays, its lowest total above that budget's highest."""
    trips.add(ANNA, TRIP_ID, trip_read(budgets=[PART, WHOLE]))

    await a_turn(talking, [change(remove_items=[1])])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert budget_on(stated, items(2)) == budget(items(2), at_least=limit(1000))
    assert budget_on(stated, kinds("stay")) == WHOLE


async def test_a_new_lowest_total_with_the_removal_replaces_that_end_alone(talking, trips):
    """How the customer mends the Booking agent's refusal. Accepted by its checks."""
    trips.add(ANNA, TRIP_ID, trip_read(budgets=[PART, WHOLE]))
    entry = {"items": [2], "currency": "USD", "at_least": usd("700")}

    await a_turn(talking, [change(remove_items=[1], set_item_budgets=[entry])])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert budget_on(stated, items(2)) == budget(items(2), at_least=held(700))
    assert budget_on(stated, kinds("stay")) == WHOLE


# --- set_budgets


@pytest.mark.parametrize(
    "target,covers",
    [("everything", everything()), ("flights", kinds("flights")), ("stays", kinds("stay"))],
)
@pytest.mark.parametrize(
    "in_force,ends,expected",
    [
        (None, {"at_most": usd("900")}, {"at_most": held(900)}),
        (
            None,
            {"at_most": usd("900", firm=True), "at_least": usd("100")},
            {"at_most": held(900, firm=True), "at_least": held(100)},
        ),
        (
            {"at_most": limit(900), "at_least": limit(100, firm=True)},
            {"at_most": usd("1200")},
            {"at_most": held(1200), "at_least": limit(100, firm=True)},
        ),
        (
            {"at_most": limit(900, firm=True), "at_least": limit(100)},
            {"at_least": usd("250", firm=True)},
            {"at_most": limit(900, firm=True), "at_least": held(250, firm=True)},
        ),
    ],
)
async def test_set_budgets_adds_or_replaces_end_by_end_for_each_target(
    talking, trips, target, covers, in_force, ends, expected
):
    """One end or both, firm and not, added, and replaced end by end."""
    other = budget(items(2), at_most=limit(600))
    budgets = [other] if in_force is None else [other, budget(covers, **in_force)]
    trips.add(ANNA, TRIP_ID, trip_read(budgets=budgets))

    await a_turn(talking, [change(set_budgets=[{"target": target, "currency": "USD", **ends}])])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert budget_on(stated, covers) == budget(covers, **expected)
    assert budget_on(stated, items(2)) == other
    assert len(stated.budgets) == 2


async def test_a_limit_is_written_in_the_currency_stated(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())
    entry = {"target": "stays", "currency": "EUR", "at_most": usd("850"), "at_least": usd("400")}

    await a_turn(talking, [change(set_budgets=[entry])])

    (request,) = staged(talking, CHANGE)
    (written,) = stated_of(request).budgets
    assert (written.at_most.amount, written.at_least.amount) == (
        Money(amount="850", currency="EUR"),
        Money(amount="400", currency="EUR"),
    )


async def test_a_budget_on_both_kinds_by_another_writer_is_met_by_no_target(talking, trips):
    """An entry for everything adds a budget beside it, as composed; the Booking agent
    refuses the two on the same items."""
    both_kinds = budget(kinds("flights", "stay"), at_most=limit(3000))
    trips.add(ANNA, TRIP_ID, trip_read(budgets=[both_kinds]))
    entry = {"target": "everything", "currency": "USD", "at_most": usd("3500")}

    await a_turn(talking, [change(set_budgets=[entry])])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert budget_on(stated, kinds("flights", "stay")) == both_kinds
    assert budget_on(stated, everything()) == budget(everything(), at_most=held(3500))


# --- two entries of one key in a turn


STAYS_TWICE = [
    {"target": "stays", "currency": "USD", "at_most": usd("900")},
    {"target": "stays", "currency": "USD", "at_least": usd("300")},
]


@pytest.mark.parametrize(
    "tool",
    [
        call(
            "request_trip",
            parties=[party("Anna")],
            flights=[flights("Anna")],
            stays=[stay("Anna")],
            budgets=STAYS_TWICE,
        ),
        change(set_budgets=STAYS_TWICE),
    ],
)
async def test_a_second_entry_of_one_call_meets_the_budget_composed_by_the_first(
    talking, trips, tool
):
    """Reading 4: an entry meets a budget composed earlier in the same call, as one in force."""
    trips.add(ANNA, TRIP_ID, trip_read())

    await a_turn(talking, [tool])

    (request,) = [*staged(talking, REQUESTED), *staged(talking, CHANGE)]
    assert stated_of(request).budgets == [
        budget(kinds("stay"), at_most=held(900), at_least=held(300))
    ]


async def test_a_second_call_meets_the_budget_composed_by_the_first(talking, trips):
    """A second call of the turn starts from the budgets staged by the first."""
    trips.add(ANNA, TRIP_ID, trip_read())

    await a_turn(
        talking,
        [change(set_item_budgets=[{"items": [2], "currency": "USD", "at_most": usd("900")}])],
        [change(set_item_budgets=[{"items": [2], "currency": "USD", "at_least": usd("300")}])],
    )

    (request,) = staged(talking, CHANGE)
    assert stated_of(request).budgets == [budget(items(2), at_most=held(900), at_least=held(300))]


# --- an entry stating neither end


@pytest.mark.parametrize(
    "tool",
    [
        call(
            "request_trip",
            parties=[party("Anna")],
            stays=[stay("Anna")],
            budgets=[{"target": "stays", "currency": "USD"}],
        ),
        change(set_budgets=[{"target": "stays", "currency": "USD"}]),
        change(set_item_budgets=[{"items": [2], "currency": "USD"}]),
        change(set_item_budgets=[{"items": [3], "currency": "USD", "at_most": None}]),
        change(
            add_stays=[{**stay("Anna", check_in=17, check_out=19), "budget": {"currency": "USD"}}]
        ),
    ],
)
async def test_an_entry_stating_neither_end_stages_nothing_and_says_so(talking, trips, tool):
    """On an approved trip whose budgets in force the entries name: a request changing nothing
    of a budget would reopen the trip for nothing."""
    in_force = [budget(kinds("stay"), at_most=limit(900)), budget(items(2), at_most=limit(500))]
    trips.add(ANNA, TRIP_ID, trip_read(budgets=in_force, status="approved"))

    (answer,) = await a_turn(talking, [tool])

    assert "neither end" in answer["error"]
    assert staged(talking, CHANGE) == [] and staged(talking, REQUESTED) == []


# --- the numbers a call may name


@pytest.mark.parametrize(
    "lists,named",
    [
        (
            {"set_item_budgets": [{"items": [9], "currency": "USD", "at_most": usd("9")}]},
            "No item 9",
        ),
        (
            {
                "add_stays": [stay("Anna", check_in=17, check_out=19)],
                "set_item_budgets": [{"items": [2, 4], "currency": "USD", "at_most": usd("9")}],
            },
            "No item 4",
        ),
        (
            {
                "add_stays": [stay("Anna", check_in=17, check_out=19)],
                "set_rooms": [{"item": 4, "rooms": 2}],
            },
            "No item 4",
        ),
        (
            {
                "remove_items": [2],
                "set_item_budgets": [{"items": [2], "currency": "USD", "at_most": usd("9")}],
            },
            "absent",
        ),
        ({"set_item_budgets": [{"items": [], "currency": "USD", "at_most": usd("9")}]}, "no item"),
    ],
)
async def test_a_budget_naming_a_number_of_no_item_read_stages_nothing(
    talking, trips, lists, named
):
    """A number absent from the trip, the number an item added by the call will take, an
    item removed by the call, and an entry naming no item."""
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(**lists)])

    assert named in answer["error"]
    assert staged(talking, CHANGE) == []


def test_set_item_budgets_tells_the_model_how_to_limit_an_item_added_by_the_call():
    """The tool says what to do in its description."""
    described = schemas()["change_trip"]["properties"]["set_item_budgets"]["description"]
    assert "added by this call is stated on its own entry" in " ".join(described.split())


# --- the contract's error on a budget composed


@pytest.mark.parametrize(
    "lists",
    [
        {"set_budgets": [{"target": "stays", "currency": "USD", "at_most": usd("900.125")}]},
        {"set_item_budgets": [{"items": [2], "currency": "USD", "at_least": usd("12.345")}]},
        {"set_item_budgets": [{"items": [3], "currency": "USD", "at_most": usd("ten")}]},
        {
            "add_stays": [
                {
                    **stay("Anna", check_in=17, check_out=19),
                    "budget": {"currency": "USD", "at_most": usd("1.001")},
                }
            ]
        },
    ],
)
async def test_an_amount_breaking_the_contract_returns_its_error_with_nothing_staged(
    talking, trips, lists
):
    """A budget in force changed in place, and a budget added, each validated with the whole
    requirements: the error names where it lies."""
    in_force = [budget(kinds("stay"), at_most=limit(800)), budget(items(2), at_most=limit(500))]
    trips.add(ANNA, TRIP_ID, trip_read(budgets=in_force))

    (answer,) = await a_turn(talking, [change(**lists)])

    assert "contract" in answer["error"] and "budgets." in answer["error"]
    assert "amount" in answer["error"]
    assert staged(talking, CHANGE) == []


# --- the schemas


def resolved(schema: dict, node: dict) -> dict:
    """A node of a schema with its `$ref` read from `$defs`."""
    if "$ref" in node:
        return schema["$defs"][node["$ref"].split("/")[-1]]
    return node


@pytest.mark.parametrize("tool,name", [("request_trip", "budgets"), ("change_trip", "set_budgets")])
def test_no_entry_of_the_budgets_lists_holds_a_list_of_items(tool, name):
    """Design 04's One tool, one shape: an entry names a target, never items."""
    schema = schemas()[tool]
    entry = resolved(schema, schema["properties"][name]["items"])
    assert "target" in entry["properties"]
    for field, node in entry["properties"].items():
        assert resolved(schema, node).get("type") != "array", field
        assert "items" not in resolved(schema, node), field


def test_the_items_of_a_budget_on_items_are_a_plain_list_of_numbers():
    schema = schemas()["change_trip"]
    entry = resolved(schema, schema["properties"]["set_item_budgets"]["items"])
    assert entry["properties"]["items"] == {
        "description": entry["properties"]["items"]["description"],
        "items": {"type": "integer"},
        "type": "array",
    }
