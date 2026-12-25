"""The one rule judging a combination of fares, for `present` and for code's combinations: a good
combination answered with its total and each budget's sum and distances to the cent, and every
bad one with every reason. Every expected value is written by hand."""

from decimal import Decimal

from booking_agent.combinations import Choice
from booking_agent.pricing import (
    BudgetSum,
    Distance,
    Priced,
    Unpriced,
    choice_of,
    fare_code,
    fare_key,
    fare_offers,
    offer_ids,
    price,
)
from conftest import ANNA, J, P, budget, d, flights, flown, limit, stay, stayed, trip, usd
from travel_agency.events.booking import BrokenLimit, Everything
from trips import quoted

# Anna flies from New York to Lisbon on the 10th and home on the 14th, staying between. The
# whole trip has a highest total of 600 as a liking; the stay a firm highest total of 450 and
# a lowest total of 300 as a liking.
ROUND = trip(
    flights(1, [P(ANNA)], J(10), J(14)),
    stay(2, [P(ANNA)], 10, 14),
    budgets=[
        budget(at_most=limit(600, firm=False)),
        budget([2], at_most=limit(450), at_least=limit(300, firm=False)),
    ],
)
WINDOW_SEAT = "a window seat"
PLANS = {
    1: [
        quoted(flown([d(10), d(14)], [300, 250]), "f1a", "f1b").model_copy(
            update={"breaks": [WINDOW_SEAT]}
        ),
        quoted(flown([d(10), d(14)], [200]), "f2a"),
    ],
    2: [
        quoted(stayed(d(10), d(14), [400, 350]), "h1a", "h1b"),
        quoted(stayed(d(10), d(14), [500]), "h2a"),
        quoted(stayed(d(11), d(14), [300]), "h3a"),
    ],
}
EVERY_FARE = {1: {(0, 0), (0, 1), (1, 0)}, 2: {(0, 0), (0, 1), (1, 0), (2, 0)}}


def priced(*codes: str, on_offer=EVERY_FARE, rejected=None, shown=None):
    return price(
        codes,
        requirements=ROUND,
        plans=PLANS,
        on_offer=on_offer,
        rejected=rejected or {},
        shown=shown,
    )


def test_a_fares_code_is_its_item_its_alternatives_place_from_01_and_a_letter():
    assert fare_code(2, 4, 1) == "2-05b"
    assert choice_of("2-05b") == Choice(2, 4, 1)
    assert choice_of(" 12-10d ") == Choice(12, 9, 3)
    assert [choice_of(code) for code in ("2-5b", "2-05e", "two", "2-05bb")] == [None] * 4


def test_a_fare_is_known_by_its_supplier_offer_ids():
    assert offer_ids(PLANS[1][0].fares[1]) == ("f1b",)
    assert offer_ids(PLANS[2][2].fares[0]) == ("h3a",)


def test_a_fares_offers_are_one_for_each_ticket_of_flights_or_the_stays():
    flights_fare, stay_fare = PLANS[1][0].fares[1], PLANS[2][2].fares[0]
    assert fare_offers(flights_fare) == tuple(ticket.offer for ticket in flights_fare.tickets)
    assert fare_offers(stay_fare) == (stay_fare.offer,)
    assert [offer.offer_id for offer in fare_offers(flights_fare)] == ["f1b"]


def test_a_good_combination_has_its_total_and_each_budgets_sum_and_distances_to_the_cent():
    assert priced("1-02a", "2-01b") == Priced(
        choices=(Choice(1, 1, 0), Choice(2, 0, 1)),
        codes=("1-02a", "2-01b"),
        total=usd("550.00"),
        budgets=(
            BudgetSum(
                ROUND.budgets[0].covers,
                usd("550.00"),
                (Distance("at_most", limit(600, firm=False), False, Decimal("50.00")),),
            ),
            BudgetSum(
                ROUND.budgets[1].covers,
                usd("350.00"),
                (
                    Distance("at_most", limit(450), False, Decimal("100.00")),
                    Distance("at_least", limit(300, firm=False), False, Decimal("50.00")),
                ),
            ),
        ),
    )


def test_a_combination_past_a_soft_limit_is_priced_with_the_limit_broken():
    found = priced("2-01b", "1-01a")  # in any order: 300 + 350 = 650, 50 past the liking of 600
    assert found.codes == ("1-01a", "2-01b") and found.total == usd("650.00")
    assert found.budgets[0].ends == (
        Distance("at_most", limit(600, firm=False), True, Decimal("50.00")),
    )
    assert found.broken_limits() == [
        BrokenLimit(
            covers=Everything(kind="everything"), end="at_most", limit=usd(600), by=usd("50.00")
        )
    ]


def test_no_word_of_a_wish_is_in_the_answer():
    found = priced("1-01a", "2-01b")
    assert isinstance(found, Priced) and WINDOW_SEAT not in repr(found)


def test_a_code_of_no_fare_on_offer_is_answered_so():
    shown = {1: {(1, 0)}, 2: {(0, 1)}}  # the fares shown in the turn: 1-02a and 2-01b
    assert priced("1-01a", "2-01b", on_offer=shown) == Unpriced(("1-01a names no fare on offer",))
    assert priced("1-03a", "2-01b") == Unpriced(("1-03a names no fare on offer",))
    assert priced("1-02a", "flights") == Unpriced(
        ("flights names no fare on offer", "item 2 is not named: add one fare for it")
    )


def test_a_code_of_a_fare_on_offer_but_not_shown_is_answered_so():
    shown = {1: {(1, 0)}, 2: {(0, 1)}}  # the fares shown in the turn: 1-02a and 2-01b
    assert isinstance(priced("1-02a", "2-01b", shown=shown), Priced)
    assert priced("1-01a", "2-01b", shown=shown) == Unpriced(("1-01a names no fare shown",))
    assert priced("1-03a", "2-01a", shown=shown) == Unpriced(
        ("1-03a names no fare on offer", "2-01a names no fare shown")
    )


def test_an_item_left_out_is_answered_so():
    assert priced("1-02a") == Unpriced(("item 2 is not named: add one fare for it",))


def test_an_item_named_twice_is_answered_so():
    assert priced("1-02a", "1-01b", "2-01b") == Unpriced(
        ("item 1 is named more than once: keep one fare for it",)
    )


def test_a_bad_combination_gets_every_reason():
    assert priced("1-09a", "1-02a", "1-01a") == Unpriced(
        (
            "1-09a names no fare on offer",
            "item 1 is named more than once: keep one fare for it",
            "item 2 is not named: add one fare for it",
        )
    )


def test_a_combination_with_dates_not_lining_up_is_answered_with_the_items_and_the_days():
    assert priced("1-02a", "2-03a") == Unpriced(
        ("the dates do not line up: stay 2 checks in on 2027-03-11, the first night is 2027-03-10",)
    )


def test_a_combination_past_a_firm_limit_is_answered_with_the_limit_the_sum_and_the_difference():
    assert priced("1-02a", "2-02a") == Unpriced(
        (
            (
                "the budget on item 2 sums to 500.00 USD, 50.00 USD above its firm highest total "
                "of 450.00 USD"
            ),
        )
    )


def test_a_rejected_combination_is_answered_with_the_parties_reason():
    rejected = {((("f2a",), None), (("h1b",), None)): "the hotel is too far"}
    assert priced("1-02a", "2-01b", rejected=rejected) == Unpriced(
        ("the parties rejected this, so choose another combination: the hotel is too far",)
    )
    assert isinstance(priced("1-02a", "2-01a", rejected=rejected), Priced)


def test_a_firm_lowest_total_passed_is_answered_below_it():
    requirements = ROUND.model_copy(update={"budgets": [budget([2], at_least=limit(380))]})
    found = price(
        ["1-02a", "2-01b"],
        requirements=requirements,
        plans=PLANS,
        on_offer=EVERY_FARE,
        rejected={},
    )
    assert found == Unpriced(
        (
            (
                "the budget on item 2 sums to 350.00 USD, 30.00 USD below its firm lowest total "
                "of 380.00 USD"
            ),
        )
    )


def test_a_combination_failing_every_check_of_meaning_gets_every_reason_in_order():
    """Dates not lining up, a firm limit passed, and a rejection, in one combination."""
    late_and_dear = quoted(stayed(d(11), d(14), [600]), "h4a")
    plans = {**PLANS, 2: [*PLANS[2], late_and_dear]}
    on_offer = {**EVERY_FARE, 2: {*EVERY_FARE[2], (3, 0)}}
    rejected = {((("f2a",), None), (("h4a",), None)): "the hotel is too far"}
    found = price(
        ["1-02a", "2-04a"],
        requirements=ROUND,
        plans=plans,
        on_offer=on_offer,
        rejected=rejected,
    )
    assert found == Unpriced(
        (
            (
                "the dates do not line up: stay 2 checks in on 2027-03-11, the first night is "
                "2027-03-10"
            ),
            (
                "the budget on item 2 sums to 600.00 USD, 150.00 USD above its firm highest "
                "total of 450.00 USD"
            ),
            "the parties rejected this, so choose another combination: the hotel is too far",
        )
    )


def test_a_fare_planned_without_a_quote_is_known_by_its_code_and_never_by_no_id():
    assert fare_key(("f1b",), "1-01b") == (("f1b",), None)
    assert fare_key((), "2-01a") == ((), "2-01a")
    unquoted = {**PLANS, 2: [stayed(d(10), d(14), [400, 350])]}
    rejected = {((("f2a",), None), ((), "2-01a")): "the hotel is too far"}
    found = price(
        ["1-02a", "2-01a"],
        requirements=ROUND,
        plans=unquoted,
        on_offer=EVERY_FARE,
        rejected=rejected,
    )
    assert found == Unpriced(
        ("the parties rejected this, so choose another combination: the hotel is too far",)
    )
    other = price(
        ["1-02a", "2-01b"],
        requirements=ROUND,
        plans=unquoted,
        on_offer=EVERY_FARE,
        rejected=rejected,
    )
    assert isinstance(other, Priced)


def test_a_soft_limit_passed_names_its_budget_by_what_it_covers_whatever_its_place():
    """The budgets in the other order: the limit passed is still the one on item 2."""
    lower = budget([2], at_most=limit(300, firm=False))
    requirements = ROUND.model_copy(update={"budgets": [lower, budget(at_most=limit(900))]})
    found = price(
        ["1-02a", "2-01b"], requirements=requirements, plans=PLANS, on_offer=EVERY_FARE, rejected={}
    )
    assert found.broken_limits() == [
        BrokenLimit(covers=lower.covers, end="at_most", limit=usd(300), by=usd("50.00"))
    ]
    assert [sums.covers for sums in found.budgets] == [lower.covers, Everything(kind="everything")]
