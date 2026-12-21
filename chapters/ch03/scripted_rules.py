"""The scripted model's rules for the five acts of the demo, loaded by `demos.py`.

The Planner's rules answer every item with no filter and no order, so code's own order stands.
The Booking agent's rules read the scripts' wishes as a careful reader reads them, and present
one option of the first fare of every item. Each rule is built with the generic builders of
`gate_support.scripted`, matching each turn by its tools or its answer schema.
"""

from decimal import Decimal

from customer_channel import LISBON
from gate_support.scripted import (
    flights_later,
    merging,
    option,
    planner,
    presenting,
    scoping,
    wish,
)
from second_thoughts import NEW_WORDS

ITEMS = 5  # the items of Anna and David's trip

# The scripts' wishes, read as a careful reader reads them: who asks each, how firm, and where.
SCOPE = [
    wish("Anna: I only fly nonstop, the flight we share included.", 1, 3, by=[1], items=ITEMS, strength="must"),  # fmt: skip
    wish("David: the cheapest fare for my own flights is fine.", 2, by=[2], items=ITEMS),
    wish("A quiet hotel in Madrid.", 4, by=[1, 2], items=ITEMS),
    wish("A hotel with a pool in Lisbon.", LISBON, by=[1, 2], items=ITEMS),
]
FIRST_FARES = ["1-01a", "2-01a", "3-01a", "4-01a", "5-01a"]  # the first fare of every item
EARLIER_AND_LATER = ["S3", "S4"]  # the suggestions of every date a day earlier, and a day later

# In the third proposing request of Act 5, David has left: the heading of item 3 in the list of
# alternatives names Anna alone.
ANNA_ALONE_ON_ITEM_3 = "Item 3, flights for Anna:"
FLIGHTS_LATER = 15  # seconds: in Act 2 the flights are planned last, after the Lisbon hotel


def booking() -> list[dict]:
    """The Booking agent's rules: the scope above, and one option of every item's first fare."""
    return [
        scoping(*SCOPE, times=None),
        presenting(option(FIRST_FARES, "option 1"), times=None),
    ]


def act_rules(act: int) -> list[dict]:
    """The act's rules. Act 2 plans the flights last, so that `pool_in_lisbon` can be added from
    the hotel's plan before the proposing turn asks. Act 5 adds the merge of Anna's words, which
    withdraw her wish to fly nonstop, `w1`, and the proposal of the four items left once David
    has left."""
    rules = planner() + booking()
    if act == 2:
        rules = flights_later(FLIGHTS_LATER) + rules
    if act == 5:
        four = FIRST_FARES[:1] + FIRST_FARES[2:]
        alone = presenting(option(four, "option 1"), contains=[ANNA_ALONE_ON_ITEM_3])
        rules = [alone, *rules, merging(NEW_WORDS, withdrawn=["w1"])]
    return rules


def pool_in_lisbon(alternative: str, fare: str, hotel: str) -> list[dict]:
    """The Booking agent's proposing rule for Act 2: one option, every item's first fare and the
    hotel with a pool, and two suggestions of the list. It matches the request showing the hotel
    under the code given, read from the hotel's plan, so a wrong code finds no rule."""
    chosen = option([*FIRST_FARES[:-1], alternative + fare], "option 1")
    showing = f"{alternative}: {hotel},"
    return [presenting(chosen, suggestions=EARLIER_AND_LATER, contains=[showing], times=None)]


def cheapest_with_a_pool(plan: dict) -> tuple[Decimal, str]:
    """The cheapest fare of a hotel with a pool in a plan of the Lisbon stay, and the hotel."""
    return min(
        (Decimal(fare["total"]["amount"]), alternative["offered"]["hotel"])
        for alternative in plan["alternatives"]
        if "pool" in alternative["offered"]["amenities"]
        for fare in alternative["fares"]
    )


def code_of(item: int, plan: dict, hotel: str, total: Decimal) -> tuple[str, str]:
    """The code of a hotel's alternative in the plan of the item given, and the letter of its
    fare at this total, as the proposing request names them."""
    for place, alternative in enumerate(plan["alternatives"], 1):
        if alternative["offered"]["hotel"] == hotel:
            for letter, fare in zip("abcdefgh", alternative["fares"], strict=False):
                if Decimal(fare["total"]["amount"]) == total:
                    return f"{item}-{place:02d}", letter
    raise ValueError(f"{hotel} at {total} is not in the plan")
