"""The checks of a wish, by party: one check for each party stating the wish, met when every
item of the party tested by the wish passes, and one check for parties on the same items tested.
A wish judged across the trip, a soft limit and a kept pick of a reopened trip stay one check
each. The cases state their wishes and the parties stating them, and their checks follow. A
clause about one kind of item (the flights, or the hotels) is a wish of its own in every case.
"""

import pytest
from booking_agent.requirements import coverage
from conftest import ANNA, BEA, CARL, DAVID, J, P, flights, stay
from conftest import trip as trip_of
from coordinator_cases import (
    CASES,
    Keep,
    across_trip,
    by_id,
    free_cancellation,
    free_exchange,
    nonstop,
    of_parties,
    party_checks,
)
from judge import ItemTest, SoftLimit, Wish
from travel_agency.events.booking import Everything, Party


def named(requirements, *parties: Party):
    """The requirements with the parties given in place of the generated ones."""
    return requirements.model_copy(update={"parties": list(parties)})


def party(number: int, name: str, adults: int = 1) -> Party:
    return Party(party=number, name=name, adults=adults, children=[])


def early(offered, fare) -> bool:
    return True


def late(offered, fare) -> bool:
    return False


ANNA_AND_DAVID = (party(ANNA, "Anna"), party(DAVID, "David"))
# Anna's ticket 1, David's ticket 2, a flight 3 for both, a stay 4 for both
SEPARATE = named(
    trip_of(
        flights(1, [P(ANNA)], J(10)),
        flights(2, [P(DAVID)], J(10)),
        flights(3, [P(ANNA), P(DAVID)], J(12)),
        stay(4, [P(ANNA), P(DAVID)], 10, 14),
    ),
    *ANNA_AND_DAVID,
)
SHARED = named(
    trip_of(flights(1, [P(ANNA), P(DAVID)], J(10)), stay(2, [P(ANNA), P(DAVID)], 10, 14)),
    *ANNA_AND_DAVID,
)


def items_of(check) -> set[int]:
    return set(check.items)


def test_a_wish_of_two_parties_on_separate_tickets_is_one_check_a_party():
    found = party_checks(
        SEPARATE, [of_parties("{party} lands early", {1: early, 2: late}, "land", ANNA, DAVID)]
    )
    assert [check.name for check in found] == ["Anna lands early", "David lands early"]
    assert [items_of(check) for check in found] == [{1}, {2}]
    assert [check.parties for check in found] == [("Anna",), ("David",)]
    assert all(isinstance(check, ItemTest) and check.said == "land" for check in found)
    assert found[0].test is early and found[1].test is late


def test_a_wish_on_a_flight_shared_and_own_tickets_holds_the_shared_flight_in_each_check():
    tests = {n: nonstop for n in (1, 2, 3)}
    found = party_checks(SEPARATE, [of_parties("{party} nonstop", tests, "stop", ANNA, DAVID)])
    assert [(check.name, items_of(check)) for check in found] == [
        ("Anna nonstop", {1, 3}),
        ("David nonstop", {2, 3}),
    ]
    assert all(isinstance(check, Wish) for check in found)


def test_two_parties_on_every_item_tested_share_one_check():
    tests = {1: early, 2: early}
    (found,) = party_checks(SHARED, [of_parties("every item flexible", tests, "flex", ANNA, DAVID)])
    assert found.name == "every item flexible" and items_of(found) == {1, 2}
    assert found.parties == ("Anna", "David")
    # on separate tickets, the hotel alone is shared
    (hotel,) = party_checks(
        SEPARATE, [of_parties("a quiet hotel", {4: early}, "quiet", ANNA, DAVID)]
    )
    assert isinstance(hotel, ItemTest) and hotel.item == 4 and hotel.parties == ("Anna", "David")


# Anna's ticket 1, Bea's ticket 2, Carl's ticket 3, a stay 4 for the three
THREE = named(
    trip_of(
        flights(1, [P(ANNA)], J(10)),
        flights(2, [P(BEA)], J(10)),
        flights(3, [P(CARL)], J(10)),
        stay(4, [P(ANNA), P(BEA), P(CARL)], 10, 14),
    ),
    party(ANNA, "Anna"),
    party(BEA, "Bea"),
    party(CARL, "Carl"),
)


def test_a_wish_naming_two_parties_of_three_is_theirs_alone():
    tests = {n: nonstop for n in (1, 2, 3)}
    flown = party_checks(
        THREE,
        [of_parties("{party} nonstop", {n: tests[n] for n in (2, 3)}, "stop", BEA, CARL)],
    )
    assert [(check.name, items_of(check)) for check in flown] == [
        ("Bea nonstop", {2}),
        ("Carl nonstop", {3}),
    ]
    (stayed,) = party_checks(THREE, [of_parties("{party}: a pool", {4: early}, "pool", BEA, CARL)])
    assert stayed.name == "Bea and Carl: a pool" and stayed.parties == ("Bea", "Carl")


def test_a_party_stating_a_wish_on_no_item_tested_has_no_check_of_it():
    # Carl is on neither ticket tested, so the wish holds a check of Anna and one of Bea alone
    tests = {1: nonstop, 2: nonstop}
    found = party_checks(THREE, [of_parties("{party} nonstop", tests, "stop", ANNA, BEA, CARL)])
    assert [(check.name, items_of(check)) for check in found] == [
        ("Anna nonstop", {1}),
        ("Bea nonstop", {2}),
    ]
    assert [check.parties for check in found] == [("Anna",), ("Bea",)]


def test_a_party_of_two_people_stating_a_wish_together_is_one_check():
    couple = named(
        trip_of(flights(1, [P(ANNA)], J(10)), flights(2, [P(DAVID)], J(10))),
        party(ANNA, "Nora and Paul", adults=2),
        party(DAVID, "Ivan"),
    )
    (found,) = party_checks(
        couple, [of_parties("{party} seated together", {1: early}, "seat", ANNA)]
    )
    assert found.name == "Nora and Paul seated together" and found.item == 1
    assert found.parties == ("Nora and Paul",)


def test_a_wish_across_the_trip_a_soft_limit_and_a_kept_pick_stay_one_check_each():
    limit = SoftLimit("the budget", coverage(Everything(kind="everything")), "at_most")
    kept = Keep("keep item 2", 2, early)
    tests = {n: early for n in (1, 2, 3)}
    found = party_checks(
        SEPARATE, [across_trip("the least travel time", tests, "time"), limit, kept]
    )
    assert len(found) == 3
    assert isinstance(found[0], Wish) and items_of(found[0]) == {1, 2, 3}
    assert found[0].parties == ()
    assert found[1] is limit and found[2] is kept


def test_a_split_wish_must_name_its_party_and_test_only_items_of_its_parties():
    with pytest.raises(ValueError, match="named twice"):
        party_checks(SEPARATE, [of_parties("lands early", {1: early, 2: early}, "l", ANNA, DAVID)])
    with pytest.raises(ValueError, match="item 2"):
        party_checks(SEPARATE, [of_parties("{party} lands early", {1: early, 2: early}, "l", ANNA)])
    with pytest.raises(TypeError):
        party_checks(SEPARATE, [ItemTest("a wish stated by no party", 1, early, "w")])


# --- the cases' checks, by the rule


def checks_of(case_id: str) -> list:
    from test_coordinator_eval import checks_of as of_case

    return of_case(by_id(case_id))


@pytest.mark.parametrize(
    "case_id, expected",
    [
        (
            "base-2",
            [
                ("Anna lands in Madrid on 10 May, 6 am to noon", {1}),
                ("David lands in Madrid on 10 May, 6 am to noon", {2}),
                ("the budget", None),
            ],
        ),
        (
            "base-8",
            [
                ("Anna nonstop", {1, 3}),
                ("David's cheapest ticket", {2}),
                ("Anna lands in Madrid on 10 May, 6 am to noon", {1}),
                ("David lands in Madrid on 10 May, 6 am to noon", {2}),
                ("the budget", None),
            ],
        ),
        (
            "base-4",
            [
                ("both hotels cancellable", {4, 5}),
                ("Anna's flights changeable", {1, 3}),
                ("David's flights changeable", {2, 3}),
                ("the budget", None),
            ],
        ),
        (
            "base-13",
            [
                ("a quiet hotel in Madrid", {4}),
                ("Avenida da Liberdade", {5}),
                ("both hotels cancellable", {4, 5}),
                ("Anna's flights changeable", {1, 3}),
                ("David's flights changeable", {2, 3}),
                ("the budget", None),
            ],
        ),
        (
            "hard-21",
            [
                ("Anna back into the airport she left", {1}),
                ("no flight before 10 for David", {2, 3}),
                ("Anna landed in Madrid by 6 pm on the 10th", {1}),
                ("David landed in Madrid by 6 pm on the 10th", {2}),
                ("Anna nonstop", {1, 3}),
                ("tapas bars in Madrid", {4}),
                ("a quiet hotel in Lisbon", {5}),
                ("Lisbon cancellable", {5}),
                ("David's ticket changeable", {2}),
                ("the budget", None),
            ],
        ),
        (
            "hard-22",
            [
                ("Anna nonstop", {1, 3}),
                ("Anna lands at no night hour", {1, 3}),
                ("Anna leaves at 7 pm or later", {1}),
                ("David lands before 9 am", {2}),
                ("quiet hotels", {4, 5}),
                ("Anna's flights changeable", {1, 3}),
                ("David's flights changeable", {2, 3}),
                ("both hotels cancellable", {4, 5}),
                ("not more than 3,800", None),
            ],
        ),
        (
            "reopened-3",
            [
                *((f"keep item {n}", {n}) for n in (1, 2, 3, 4, 5)),
                ("Anna's flights nonstop", {1, 3}),
                ("David's flights nonstop", {2, 3}),
                ("the budget", None),
            ],
        ),
        (
            "reopened-1",
            [
                *((f"keep item {n}", {n}) for n in (1, 2, 3, 4)),
                ("Anna's flights nonstop", {1, 5}),
                ("David's flights nonstop", {2, 5}),
                ("the budget", None),
            ],
        ),
    ],
)
def test_the_checks_of_a_case_by_the_rule(case_id, expected):
    found = checks_of(case_id)
    assert [
        (check.name, None if isinstance(check, SoftLimit) else items_of(check)) for check in found
    ] == expected


# The number of checks of every case, by the rule
COUNTS = {
    "base-1": 3,
    "base-2": 3,
    "base-3": 2,
    "base-4": 4,
    "base-5": 2,
    "base-6": 2,
    "base-8": 5,
    "base-9": 2,
    "base-10": 3,
    "base-11": 2,
    "base-12": 3,
    "base-13": 6,
    "hard-21": 10,
    "hard-22": 9,
    "hard-23": 6,
    "hard-24": 6,
    "window-1": 3,
    "reopened-1": 7,
    "reopened-2": 8,
    "reopened-3": 8,
    "reopened-4": 8,
    "reopened-5": 8,
    "reopened-6": 8,
    "lapsed-1": 7,
    "lapsed-2": 8,
    "lapsed-3": 8,
    "lapsed-4": 7,
    "kept-1": 8,
    "kept-2": 8,
    "kept-3": 8,
    "kept-4": 8,
    "kept-5": 8,
    "kept-6": 7,
    "kept-7": 8,
    "kept-8": 7,
    "across-1": 3,
    "compromise-1": 3,
    "compromise-2": 2,
    "compromise-3": 3,
    "budget-1": 2,
    "budget-2": 1,
    **{f"owners-{n}": 0 for n in range(1, 7)},
    **{f"merge-{n}": 0 for n in range(1, 10)},
    "after-1": 3,
    "after-2": 3,
}


def test_every_case_has_its_number_of_checks_by_the_rule():
    assert {case.id: len(checks_of(case.id)) for case in CASES} == COUNTS
    assert sum(COUNTS.values()) == 230


def test_every_check_of_a_party_tests_the_items_of_its_parties_alone():
    for case in CASES:
        requirements = case.requirements
        if case.reopened is not None and hasattr(case.reopened.judged, "requirements"):
            requirements = case.reopened.judged.requirements
        names = {p.name: p.party for p in requirements.parties}
        on = {
            p.party: {i.item for i in requirements.items if p.party in [x.party for x in i.parties]}
            for p in requirements.parties
        }
        for check in checks_of(case.id):
            if isinstance(check, (SoftLimit, Keep)) or not check.parties:
                continue
            for name in check.parties:
                assert items_of(check) <= on[names[name]], (case.id, check.name)


# --- one wish for each kind of item


def flexibility(case_id: str) -> list:
    """The checks of a case's flexibility clauses: its hotels cancellable, its flights
    changeable."""
    return [
        check
        for check in checks_of(case_id)
        if check.name.endswith(("hotels cancellable", "flights changeable"))
    ]


def test_a_clause_on_hotels_and_one_on_flights_are_two_wishes_in_every_case():
    # "cancel both hotels ... and change every flight" (base-4), "both hotels ... cancellable
    # ... and every flight changeable" (base-13), "every flight ... changeable ... and both
    # hotels cancellable" (hard-22): the same two wishes, checked alike
    def described(check):
        return check.name, items_of(check), check.said, check.parties

    expected = sorted(described(check) for check in flexibility("base-13"))
    assert len(expected) == 3
    for case_id in ("base-4", "hard-22"):
        assert sorted(described(check) for check in flexibility(case_id)) == expected, case_id
        for check in flexibility(case_id):
            wanted = free_cancellation if check.name.endswith("cancellable") else free_exchange
            assert all(test is wanted for test in check.tests.values()), (case_id, check.name)


# The wishes testing items of more than one kind, each with the words making it one wish: a
# total of the whole trip is one sum, whatever the items summed.
ONE_WISH_ACROSS_KINDS = {("base-12", "the lowest total"): "Keep the total as low as possible."}


def in_force(case):
    """The requirements of the turn judged: the last change made before or by it, or the
    case's own."""
    changes = []
    if case.reopened is not None:
        steps = (*case.reopened.before, case.reopened.judged)
        changes = [step.requirements for step in steps if hasattr(step, "requirements")]
    return changes[-1] if changes else case.requirements


def test_no_wish_of_a_case_covers_two_kinds_of_item_unless_its_words_make_it_one():
    # The rule: each clause about a kind of item (the flights, the hotels) is a wish of its
    # own, so a check of a wish tests flights alone or stays alone, unless it is named in
    # ONE_WISH_ACROSS_KINDS, with its words.
    across = {}
    for case in CASES:
        kinds = {item.item: item.wanted.kind for item in in_force(case).items}
        for check in checks_of(case.id):
            if isinstance(check, (SoftLimit, Keep)):
                continue
            if len({kinds[item] for item in check.items}) > 1:
                across[(case.id, check.name)] = [w.wish for w in case.reference]
    assert set(across) == set(ONE_WISH_ACROSS_KINDS)
    for key, words in ONE_WISH_ACROSS_KINDS.items():
        assert words in across[key], key
