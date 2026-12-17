"""The budgets stated by the trip tools (design 06, Conversational Tools 6 and 7: a budget on
chosen items, and a removal and the budgets), each called by the scripted model in a turn of
the running Front Desk:

- a budget on one item is stated on that item's own entry, and Python writes the item's number
  into it; a budget on items of the trip names them by number; a budget for everything, the
  flights or the stays is named by its target;
- a change adds a budget for a coverage holding none, and replaces or removes a budget by its
  coverage: a replacement writes each end differing, and the budget keeps its coverage as
  stored; two entries of a new trip for one target are one budget;
- a removal leaving a budget covering nothing, or naming an item gone, stages nothing: code
  drops no budget, and the call removing the budget too passes;
- an entry stating neither end stages nothing;
- what stays the Booking agent's to refuse is staged as composed.

No test reads a budget by its place in the list: each finds a budget by its key, through
`budget_on`.
"""

import json

import pytest
from conftest import ANNA
from facts import TRIP_ID, everything, items, kinds
from front_desk import coverage, sentences
from front_desk import requirements as composing
from pydantic import ValidationError
from scripted import call
from test_trip_tools import (
    CHANGE,
    REQUESTED,
    a_turn,
    add,
    change,
    flights,
    listed_items,
    party,
    read_trip,
    refused,
    remove,
    schemas,
    staged,
    stated_of,
    stay,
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


def replace_budget(kind: str, covered, whole: dict) -> dict:
    """A budget replaced by its coverage: a target, or the numbers of its items."""
    named = "target" if kind == "budget" else "items"
    return {"replace": {kind: {named: covered, "with": whole}}}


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


# --- an item added with a budget of its own


async def test_a_stay_added_with_a_budget_names_the_number_given_to_it(talking, trips):
    """The next number never used, read from `TripsView`, written by Python."""
    trips.add(ANNA, TRIP_ID, trip_read(next_item=7))
    added = {
        **stay(ANNA, check_in=17, check_out=19),
        "budget": {"currency": "USD", "at_most": usd("400"), "at_least": usd("150")},
    }

    await a_turn(talking, [change(add("stay", added))])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert [item.item for item in stated.items] == [1, 2, 3, 7]
    assert stated.budgets == [budget(items(7), at_most=held(400), at_least=held(150))]


async def test_two_items_added_each_with_a_budget_take_their_own_numbers(talking, trips):
    """The items added are numbered in the order of the operations."""
    trips.add(ANNA, TRIP_ID, trip_read())
    limit_of = {"currency": "USD", "at_most": usd("400")}
    operations = [
        add("stay", {**stay(ANNA, check_in=17, check_out=19), "budget": limit_of}),
        add("flights", {**flights(ANNA), "budget": {**limit_of, "at_most": usd("700")}}),
    ]

    await a_turn(talking, [change(*operations)])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert budget_on(stated, items(4)) == budget(items(4), at_most=held(400))
    assert budget_on(stated, items(5)) == budget(items(5), at_most=held(700))


# --- a budget added, replaced and removed by its coverage


async def test_a_limit_is_written_in_the_currency_stated(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())
    entry = {"target": "stays", "currency": "EUR", "at_most": usd("850"), "at_least": usd("400")}

    await a_turn(talking, [change(add("budget", entry))])

    (request,) = staged(talking, CHANGE)
    (written,) = stated_of(request).budgets
    assert (written.at_most.amount, written.at_least.amount) == (
        Money(amount="850", currency="EUR"),
        Money(amount="400", currency="EUR"),
    )


async def test_a_budget_replaced_by_its_target_and_one_removed_by_its_items(talking, trips):
    """Each budget named by its coverage, as `get_trip` shows it: the end changed is written, the
    end stated as it stands is kept, and the budget on items leaves whole."""
    in_force = [budget(kinds("stay"), at_most=limit(900)), budget(items(2, 3), at_most=limit(500))]
    trips.add(ANNA, TRIP_ID, trip_read(budgets=in_force))
    stays = {"currency": "USD", "at_most": usd("900.00"), "at_least": usd("300", firm=True)}

    _, answer = await a_turn(
        talking,
        [read_trip()],
        [change(replace_budget("budget", "stays", stays), remove("items_budget", [3, 2]))],
    )

    (request,) = staged(talking, CHANGE)
    assert stated_of(request).budgets == [
        budget(kinds("stay"), at_most=limit(900), at_least=held(300, firm=True))
    ]
    (replaced,) = answer["content"]["replaced"]
    assert replaced == {
        "budget": "stays",
        "was": {"at_least": None},
        "now": {"at_least": {"amount": "300.00", "firm": True}},
    }
    assert [part.get("items_budget") for part in answer["content"]["removed"]] == [[2, 3]]


@pytest.mark.parametrize(
    "operation,expected",
    [
        (
            add("budget", {"target": "stays", "currency": "USD", "at_most": usd("9")}),
            refused("budget_in_force", "budget_in_force", coverage="the stays"),
        ),
        (
            remove("budget", "flights"),
            refused("no_such_budget", "no_such_budget", coverage="the flights"),
        ),
    ],
    ids=["added where one stands", "removed where none stands"],
)
async def test_a_budget_named_by_a_coverage_held_or_not_held_stages_nothing(
    talking, trips, operation, expected
):
    trips.add(ANNA, TRIP_ID, trip_read(budgets=[budget(kinds("stay"), at_most=limit(900))]))

    (answer,) = await a_turn(talking, [change(operation)])

    assert answer == expected
    assert staged(talking, CHANGE) == []


# --- a removal and the budgets: nothing dangling, and no budget dropped by code


async def test_a_budget_on_both_kinds_stays_when_one_of_its_kinds_leaves(talking, trips):
    """The flights removed, a budget on the flights and the stays still covers the stays, as the
    Booking agent reads it."""
    both_kinds = budget(kinds("flights", "stay"), at_most=limit(3000))
    trips.add(ANNA, TRIP_ID, trip_read(budgets=[both_kinds]))

    (answer,) = await a_turn(talking, [change(remove("flights", 1))])

    (request,) = staged(talking, CHANGE)
    assert stated_of(request).budgets == [both_kinds]
    assert [part.get("flights") for part in answer["content"]["removed"]] == [1]


async def test_a_removal_leaving_a_budget_covering_nothing_stages_nothing_until_it_leaves_too(
    talking, trips
):
    """The flights' budget would cover no item once the flights leave: code drops no budget, and
    the call removing both passes."""
    flown = budget(kinds("flights"), at_most=limit(900))
    trips.add(ANNA, TRIP_ID, trip_read(budgets=[flown]))

    first, passed = await a_turn(
        talking,
        [change(remove("flights", 1))],
        [change(remove("flights", 1), remove("budget", "flights"))],
    )

    assert first == refused(
        "budget_covers_nothing", "budget_covers_nothing", coverage="the flights"
    )
    (request,) = staged(talking, CHANGE)
    assert stated_of(request).budgets == []
    assert [part.get("budget") for part in passed["content"]["removed"]] == [None, "flights"]


async def test_a_removal_leaving_a_budget_naming_an_item_gone_stages_nothing(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read(budgets=[budget(items(2, 3), at_most=limit(1500))]))

    (answer,) = await a_turn(talking, [change(remove("stay", 2))])

    assert answer == refused(
        "budget_names_absent_item",
        "budget_names_absent_item",
        coverage=coverage.words(items(2, 3)),
        number=2,
    )
    assert staged(talking, CHANGE) == []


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
        (
            [budget(everything(), at_most=limit(3000)), budget(items(1, 2), at_most=limit(2000))],
            [3],
        ),
    ],
)
async def test_a_removal_leaving_two_budgets_on_the_same_items_is_staged_as_composed(
    talking, trips, in_force, removed
):
    """A removal leaving two budgets on the same items, in three of its forms (the third: a
    budget for everything beside a budget on items 1 and 2, item 3 removed): the refusal is the
    Booking agent's, which compares the items covered."""
    trips.add(ANNA, TRIP_ID, trip_read(budgets=in_force))

    await a_turn(talking, [change(*(remove("stay", number) for number in removed))])

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert len(stated.budgets) == 2
    first, second = (covered_items(stated, each) for each in stated.budgets)
    assert first == second


# --- a part above its whole

PART = budget(items(1, 2), at_least=limit(1000))
WHOLE = budget(kinds("stay"), at_most=limit(800))


async def test_a_change_leaving_a_part_above_its_whole_is_staged_as_composed(talking, trips):
    """The flights removed, and the budget on items 1 and 2 restated on stay 2 alone, inside the
    budget for the stays, its lowest total above that budget's highest."""
    trips.add(ANNA, TRIP_ID, trip_read(budgets=[PART, WHOLE]))
    stay_2 = {"items": [2], "currency": "USD", "at_least": usd("1000")}

    await a_turn(
        talking,
        [change(remove("flights", 1), remove("items_budget", [1, 2]), add("items_budget", stay_2))],
    )

    (request,) = staged(talking, CHANGE)
    stated = stated_of(request)
    assert budget_on(stated, items(2)) == budget(items(2), at_least=limit(1000))
    assert budget_on(stated, kinds("stay")) == WHOLE


# --- two entries of one key in a call


STAYS_TWICE = [
    {"target": "stays", "currency": "USD", "at_most": usd("900")},
    {"target": "stays", "currency": "USD", "at_least": usd("300")},
]


async def test_a_second_entry_of_a_new_trip_meets_the_budget_composed_by_the_first(talking):
    """Reading 4: an entry meets a budget composed earlier in the same call."""
    opened = call(
        "request_trip",
        parties=[party("Anna")],
        flights=[flights("Anna")],
        stays=[stay("Anna")],
        budgets=STAYS_TWICE,
    )

    await a_turn(talking, [opened])

    (request,) = staged(talking, REQUESTED)
    assert stated_of(request).budgets == [
        budget(kinds("stay"), at_most=held(900), at_least=held(300))
    ]


async def test_two_budgets_of_one_coverage_added_by_a_change_stage_nothing(talking, trips):
    """A budget is named by its coverage, and no part is named by two operations."""
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(*(add("budget", each) for each in STAYS_TWICE))])

    budget_part = sentences.ALL["part.budget"].of(coverage="the stays")
    assert answer == refused(
        "part_named_twice", "part_named_twice", part=budget_part, first=1, second=2
    )
    assert staged(talking, CHANGE) == []


# --- an entry stating neither end


NO_END = {"currency": "USD", "at_most": None, "at_least": None}


@pytest.mark.parametrize(
    "turn, covered",
    [
        (
            [
                [
                    call(
                        "request_trip",
                        parties=[party("Anna")],
                        stays=[stay("Anna")],
                        budgets=[{"target": "stays", "currency": "USD"}],
                    )
                ]
            ],
            "the stays",
        ),
        ([[read_trip()], [change(replace_budget("budget", "stays", NO_END))]], "the stays"),
        ([[read_trip()], [change(replace_budget("items_budget", [2], NO_END))]], "item 2"),
        ([[change(add("items_budget", {"items": [3], "currency": "USD"}))]], "item 3"),
        (
            [
                [
                    change(
                        add("stay", {**stay(ANNA, check_in=17, check_out=19), "budget": NO_END}),
                    )
                ]
            ],
            "item 4",
        ),
    ],
    ids=["a new trip", "a target replaced", "items replaced", "items added", "an item added"],
)
async def test_an_entry_stating_neither_end_stages_nothing_and_says_so(
    talking, trips, turn, covered
):
    """On an approved trip whose budgets in force the entries name: a request changing nothing
    of a budget would reopen the trip for nothing."""
    in_force = [budget(kinds("stay"), at_most=limit(900)), budget(items(2), at_most=limit(500))]
    trips.add(ANNA, TRIP_ID, trip_read(budgets=in_force, status="approved"))

    *_, answer = await a_turn(talking, *turn)

    assert answer == refused("limit_without_end", "limit_without_end", coverage=covered)
    assert staged(talking, CHANGE) == [] and staged(talking, REQUESTED) == []


# --- the numbers a call may name


@pytest.mark.parametrize(
    "operations,expected",
    [
        (
            [add("items_budget", {"items": [9], "currency": "USD", "at_most": usd("9")})],
            refused("no_such_item", "no_such_item", kind="item", number=9, items=listed_items()),
        ),
        (
            [
                add("stay", stay(ANNA, check_in=17, check_out=19)),
                add("items_budget", {"items": [2, 4], "currency": "USD", "at_most": usd("9")}),
            ],
            refused("no_such_item", "no_such_item", kind="item", number=4, items=listed_items()),
        ),
        (
            [
                remove("stay", 2),
                add("items_budget", {"items": [2], "currency": "USD", "at_most": usd("9")}),
            ],
            refused(
                "budget_names_absent_item",
                "budget_names_absent_item",
                coverage=coverage.words(items(2)),
                number=2,
            ),
        ),
        (
            [add("items_budget", {"items": [], "currency": "USD", "at_most": usd("9")})],
            refused("no_items_named", "no_items_named", place=1),
        ),
    ],
    ids=["no item", "an item added by the call", "an item removed by the call", "no number"],
)
async def test_a_budget_naming_a_number_of_no_item_in_force_stages_nothing(
    talking, trips, operations, expected
):
    """A number absent from the trip, the number an item added by the call will take, an
    item removed by the call, and an entry naming no item."""
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, [change(*operations)])

    assert answer == expected
    assert staged(talking, CHANGE) == []


# --- the contract's error on a budget composed


@pytest.mark.parametrize(
    "turn",
    [
        [
            [
                change(
                    add(
                        "items_budget", {"items": [3], "currency": "USD", "at_least": usd("12.345")}
                    )
                )
            ]
        ],
        [[change(add("items_budget", {"items": [3], "currency": "USD", "at_most": usd("ten")}))]],
        [
            [
                change(
                    add(
                        "stay",
                        {
                            **stay(ANNA, check_in=17, check_out=19),
                            "budget": {"currency": "USD", "at_most": usd("1.001")},
                        },
                    )
                )
            ]
        ],
        [
            [read_trip()],
            [change(replace_budget("budget", "stays", {**NO_END, "at_most": usd("900.125")}))],
        ],
    ],
    ids=["three places", "no number", "an item added", "a budget replaced"],
)
async def test_an_amount_breaking_the_contract_returns_its_error_with_nothing_staged(
    talking, trips, turn
):
    """A budget added, each validated with the whole requirements, and a budget replaced,
    validated as it is compared: the error names where it lies."""
    in_force = [budget(kinds("stay"), at_most=limit(800)), budget(items(2), at_most=limit(500))]
    trips.add(ANNA, TRIP_ID, trip_read(budgets=in_force))

    *_, answer = await a_turn(talking, *turn)

    assert answer["cause"] == "contract_error" and "amount" in answer["error"]
    assert staged(talking, CHANGE) == []


# --- the schemas


def resolved(schema: dict, node: dict) -> dict:
    """A node of a schema with its `$ref` read from `$defs`."""
    if "$ref" in node:
        return schema["$defs"][node["$ref"].split("/")[-1]]
    if "anyOf" in node:
        (inner,) = [each for each in node["anyOf"] if each != {"type": "null"}]
        return resolved(schema, inner)
    return node


@pytest.mark.parametrize("tool", ["request_trip", "change_trip"])
def test_no_budget_for_a_target_holds_a_list_of_items(tool):
    """Design 04's One tool, one shape: a budget for a target names a target, never items."""
    schema = schemas()[tool]
    entry = schema["$defs"]["BudgetStated"]
    assert "target" in entry["properties"]
    for field, node in entry["properties"].items():
        assert resolved(schema, node).get("type") != "array", field
        assert "items" not in resolved(schema, node), field


def test_the_items_of_a_budget_on_items_are_a_plain_list_of_numbers():
    schema = schemas()["change_trip"]
    for entry in (schema["$defs"]["ItemsBudget"], schema["$defs"]["ItemsBudgetReplaced"]):
        assert entry["properties"]["items"] == {
            "description": entry["properties"]["items"]["description"],
            "items": {"type": "integer"},
            "type": "array",
        }
