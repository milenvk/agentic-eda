"""The Planner's evaluation, run dry: its cases against both running simulators, with a
scripted perfect model in the model's place.

The evaluation measures the shipped prompts on a real model (`components/planner/evals`).
Its dry run asks no model: the translation and the ranking are written by code from each
case's rule, so every case must find its right answer first. A case that does not is a fault
of the Planner's code or of the case, found here before any model time is spent. Every case
is run dry here: a dry run of every case takes about half a minute. The scripted model finds
each right answer in the lines sent to the ranking, so its reading of a line is tested here
too, on the Planner's own fakes.

The gem cases (`GEMS`) have right answers just outside the parties' liking or away from
the cheapest, such as a flight half an hour outside a liking at a much lower price, each with
more rows open than ranked: their dry run is checked to make the cut in each case and to find
every right answer first.

The labelled cases (`LABELLED`) hold wishes with a label of strength or judged across the whole.
Beside the right answer first, most of them ask something of the plan as a whole, and each
judge is shown here to pass the perfect translation and to fail a misreading of the wish. The
flexible cases (`FLEXIBLE`) are run dry in `test_search_budget.py`.
"""

import json
from types import SimpleNamespace

import plan_requests
import planner_eval
import pytest
from conftest import HOTELS, ROUND_TRIP, FakeAirline, FakeHotels, request, translated
from conftest import stay as stay_wanted
from planner_cases import (
    CASES,
    FLEXIBLE,
    GEMS,
    ITEMS,
    LABELLED,
    hard,
    key,
    soft,
    stay,
    translation,
)

from planner import candidates, flights, prompts, suppliers_clients
from planner.concerns import miss
from planner.funnel import by_group
from planner.graph import build_graph
from planner.ranking import Ranked, Ranking
from planner.search_plan import plan_of_search
from planner.state import GroupOffers


async def test_every_case_has_a_right_answer_fixed_by_code_and_none_is_rejected():
    fixed, rejected = await planner_eval.fix(CASES)

    assert rejected == {}
    assert len(fixed) == len(CASES) >= 20
    assert sum(ITEMS[case.item].kind == "stays" for case in CASES) >= 5
    for case in CASES:
        assert 1 <= len(fixed[case.id].right) <= planner_eval.most_right(fixed[case.id].candidates)


async def test_the_judges_own_ways_of_flying_are_as_many_as_the_planners_candidates():
    """The evaluation builds its ways of flying with code of its own; on two items, as many as
    the Planner's builder makes from the same airline, with no filter, bound, or price check."""
    for name in ("open jaw", "three journeys"):
        request = planner_eval.request_of(next(c for c in CASES if c.item == name))
        own = await planner_eval.candidates(ITEMS[name], request)
        of = candidates.splits(len(request.wanted.journeys))
        found = await flights.search(suppliers_clients.airline(), request, plan_of_search(request))
        offers = by_group(
            [
                GroupOffers(group=list(g), offers=candidates.valid(o))
                for g, o in found.offers.items()
            ]
        )
        built, times = candidates.build(of, offers), candidates.timed(offers)

        assert (
            len(own) == len(built) == sum(candidates.count(split, times) for split in of) > 1000
        ), name
        assert {planner_eval.ids_of(way) for way in own} == {
            tuple(
                o.offer_id for _, o in sorted(zip(c.split, c.offers), key=lambda pair: pair[0][0])
            )
            for c in built
        }


async def test_with_a_perfect_model_every_right_answer_is_first():
    records = await planner_eval.dry_run(CASES)

    assert len(records) == len(CASES)
    assert [(r["case"], r["lost_at"]) for r in records if not r["first"]] == []
    assert all(r["calls"] == 2 or r["rows_shown"] <= 1 for r in records)  # two model calls an item


# The scripted model's reading of the lines sent to the ranking


class RoomsByRatePlan(FakeHotels):
    """The fake hotels, with fewer rooms left on the flexible rate than on the other."""

    async def availability(self, question, adults, children):
        found = await super().availability(question, adults, children)
        return [
            o.model_copy(update={"rooms_left": 1}) if o.rate_plan == "FLEXIBLE" else o
            for o in found
        ]


async def lines_sent(wanted: dict, hotels=None) -> list[str]:
    """The lines sent to the ranking by the Planner's graph, on the Planner's own fakes."""
    sent = {}

    async def model(name, answer, **variables):
        sent[name] = variables
        return translated() if name.startswith("translate") else answer(order=[])

    graph = build_graph(
        ask=model,
        airline=FakeAirline(),
        hotels=hotels or FakeHotels(),
        rank_rows=60,
    )
    await graph.ainvoke({"request": request(wanted)}, config={"configurable": {"thread_id": "t"}})
    (name,) = [name for name in sent if name.startswith("rank")]
    return sent[name]["lines"].splitlines()


async def test_each_fare_of_a_line_of_flights_is_read_as_a_signature():
    """One line read by eye: out with a change, back on a later day, on two one-way tickets."""
    lines = await lines_sent(ROUND_TRIP)
    line = next(line for line in lines if " out WW1C+WW91C " in line and " back LC1L " in line)

    read = planner_eval.read_line("flights", line)

    row = ("2026-10-01 WW1C+WW91C NYC 08:00", "2026-10-04 LC1L LIS 20:00")
    assert read[0] == (line.split(" | ")[0] + "a", planner_eval.Signature(row, "BASIC", 85_000, 2))
    assert {(choice.label, choice.cents) for _, choice in read} == {
        ("BASIC", 85_000),
        ("FLEX out, BASIC back", 100_000),
        ("BASIC out, FLEX back", 100_000),
        ("FLEX", 115_000),
    }
    assert all(choice.row == row and choice.tickets == 2 for _, choice in read)


@pytest.mark.parametrize(
    "hotels", [FakeHotels, RoomsByRatePlan], ids=["the same rooms", "rooms by rate plan"]
)
async def test_each_rate_plan_of_a_stays_line_is_read_as_a_signature(hotels):
    lines = await lines_sent(stay_wanted(), hotels())

    read = [planner_eval.read_line("stays", line) for line in lines]

    assert all(("rooms by rate plan" in line) == (hotels is RoomsByRatePlan) for line in lines)
    assert sorted({choice.row for choices in read for _, choice in choices}) == [
        ("2026-10-01", "2026-10-04", f"H{n}") for n in range(1, len(HOTELS) + 1)
    ]
    line, choices = next(
        (line, choices) for line, choices in zip(lines, read) if "Pensão Central" in line
    )
    code = line.split(" | ")[0]
    row = ("2026-10-01", "2026-10-04", "H4")  # the hotels' codes follow their names in order
    assert choices == [
        (f"{code}a", planner_eval.Signature(row, "NONREF", 21_000, None)),
        (f"{code}b", planner_eval.Signature(row, "FLEXIBLE", 27_000, None)),
    ]


def test_each_prompt_of_the_planner_is_known_to_the_evaluation_by_its_step_and_kind():
    assert planner_eval.PROMPTS == {
        "translate_flights": ("translate", "flights"),
        "rank_flights": ("rank", "flights"),
        "translate_stays": ("translate", "stays"),
        "rank_stays": ("rank", "stays"),
    }
    assert set(planner_eval.PROMPTS) == set(prompts.OUTPUT_TOKENS)


async def test_a_prompt_or_a_kind_of_line_not_listed_raises_and_is_never_read_as_a_stays():
    perfect = planner_eval.PerfectModel(None, SimpleNamespace(signatures=[]))

    with pytest.raises(KeyError, match="rank_cars"):
        await perfect("rank_cars", Ranking, lines="")
    with pytest.raises(ValueError, match="cars"):
        planner_eval.read_line("cars", "R01 | 2026-10-01 | a car")


# The gem cases: right answers just outside a liking or away from the cheapest


async def test_every_gem_case_has_a_right_answer_fixed_by_code_and_none_is_rejected():
    fixed, rejected = await planner_eval.fix(GEMS)

    assert rejected == {}
    assert len(fixed) == len(GEMS) >= 6
    for case in GEMS:
        assert 1 <= len(fixed[case.id].right) <= planner_eval.most_right(fixed[case.id].candidates)


async def test_with_a_perfect_model_every_gem_case_makes_the_cut_and_finds_its_right_answer_first():
    records = await planner_eval.dry_run(GEMS)

    assert [r["case"] for r in records] == [case.id for case in GEMS]
    # a cut made in each
    assert all(r["rows_open"] > r["rank_rows"] >= r["rows_shown"] for r in records)
    assert [(r["case"], r["place"], r["lost_at"]) for r in records if not r["first"]] == []


def test_a_cases_price_range_is_placed_on_the_request_of_its_item():
    from travel_agency.events.planning import PriceRange

    priced = [one for one in CASES + GEMS if one.price is not None]

    assert len(priced) >= 5
    for one in priced:
        assert planner_eval.request_of(one).price == PriceRange.model_validate(one.price), one.id
    assert planner_eval.request_of(CASES[0]).price is None  # a case with none places none


def test_a_labelled_cases_wishes_are_placed_on_the_request_as_they_are():
    for one in LABELLED:
        assert planner_eval.request_of(one).wishes == one.wishes


def test_a_cases_wish_is_one_wish_judged_on_the_item_and_its_id_is_the_requests_event_id():
    """One wish of ordinary strength judged on the item, as fields. The Planner's own renderer
    (`prompts.item_wishes`) writes it under the heading of `item_wishes.v1.md`, with no
    paragraph of wishes judged across the whole."""
    from travel_agency.events.planning import Wish

    request = planner_eval.request_of(CASES[0])
    heading = prompts.text("item_wishes").strip().split("\n\n")[0]
    assert request.wishes == [Wish(words=CASES[0].wishes, strength="important", judged="item")]
    assert prompts.item_wishes(request.wishes) == heading.format(
        applying=f"  1. {CASES[0].wishes}"
    )
    assert request.attributes_.id == CASES[0].id  # the Planner's logs name it so


def test_every_name_left_out_of_what_a_request_asks_is_a_field_of_the_request():
    """A name of no field would be skipped in silence by the dump excluding it."""
    from travel_agency.events.planning import PlanRequested

    assert plan_requests.NOT_ASKED <= set(PlanRequested.model_fields)


def test_a_requests_line_of_the_earlier_shape_is_refused_naming_the_file(tmp_path):
    """A line holding the request's data alone, and no event, was written before the request
    lost its ids: no request of it is planned, nor resumed."""
    earlier = tmp_path / "plan_requests.jsonl"
    earlier.write_text(json.dumps({"case": "a", "revision": 1, "request": {}}) + "\n")

    with pytest.raises(SystemExit, match=f"{earlier}.*predates"):
        plan_requests.requests_in(earlier)


def test_the_set_option_chooses_the_cases_the_gem_cases_or_both_and_the_other_sets_by_name_alone():
    assert planner_eval.chosen("cases") == CASES
    assert planner_eval.chosen("gems") == GEMS
    assert planner_eval.chosen("all") == CASES + GEMS
    assert planner_eval.chosen("gems", [GEMS[1].id]) == [GEMS[1]]
    assert planner_eval.chosen("labelled") == LABELLED
    assert planner_eval.chosen("flexible") == FLEXIBLE
    every = CASES + GEMS + LABELLED + FLEXIBLE
    assert len({case.id for case in every}) == len(every)  # no id in two sets
    with pytest.raises(LookupError):
        planner_eval.chosen("cases", [GEMS[0].id])  # a gem case's id names no case of the other set


# The labelled cases: wishes with a label of strength, or judged across the whole


async def test_every_labelled_case_has_its_right_answers_and_what_it_asks_of_the_plan_fixed():
    fixed, rejected = await planner_eval.fix(LABELLED)

    assert rejected == {}
    for one in LABELLED:
        found = fixed[one.id]
        assert 1 <= len(found.right) <= planner_eval.most_right(found.candidates)
        assert bool(found.holds or found.never) == (one.plan_rule is not None), one.id
        assert not found.right & found.never, one.id


def test_the_labelled_cases_hold_what_no_other_case_holds():
    """Every other case is one wish of ordinary strength judged on the item."""
    held = {(w.strength, w.judged) for one in LABELLED for w in planner_eval.wishes(one.wishes)}
    kinds = {ITEMS[one.item].kind for one in LABELLED}

    assert {("must", "item"), ("nice to have", "item"), ("must", "whole")} <= held
    assert kinds == {"flights", "stays"}
    for one in CASES + GEMS:
        (wish,) = planner_eval.wishes(one.wishes)
        assert (wish.strength, wish.judged, one.plan_rule) == ("important", "item", None), one.id


async def test_with_a_perfect_model_every_labelled_case_is_right_first_and_as_a_whole_plan():
    records = await planner_eval.dry_run(LABELLED)

    assert [(r["case"], r["lost_at"]) for r in records if not r["first"]] == []
    assert {r["case"]: r["plan_right"] for r in records} == {
        one.id: None if one.plan_rule is None else True for one in LABELLED
    }


HEATHROW = "K1-a-must-worded-as-a-liking"
SPA = "K2-a-stays-must-worded-as-a-liking"
POOL = "K3-a-nice-to-have-worded-as-a-must"
TWO_TICKETS = "K4-two-tickets-booked-apart"
SAME_CLASS = "K5-the-class-of-another-hotel"
NOT_WW = "K6-across-the-whole-and-settled-here"
CHEAPEST = [key("total")]


def by_code(lines, answer):
    """A ranking naming nothing: every row in code's order."""
    return answer(order=[])


@pytest.mark.parametrize(
    "case_id, misread, in_plan",
    [
        (
            HEATHROW,
            translation(
                [],
                [soft("Heathrow", "normal", hard("origin_airport", "==", "LHR"))],
                CHEAPEST,
                ["day", "hour"],
            ),
            None,
        ),
        (SPA, translation([], [soft("a spa", "normal", stay("spa", "==", "yes"))], CHEAPEST), None),
        (NOT_WW, translation([], [soft("no flight with WW", "high")], CHEAPEST), None),
        (POOL, translation([stay("pool", "==", "yes")], [], CHEAPEST), False),
    ],
    ids=["a must as a liking", "a stay's must as a liking", "left in words", "a liking as a must"],
)
async def test_a_wish_read_against_its_label_or_left_in_words_puts_a_wrong_answer_first(
    case_id, misread, in_plan
):
    record = await lost(case_id, scripted(misread, by_code))

    assert record["first"] is False
    if in_plan is False:  # a filter with no ground lost the right answer for good
        assert (record["in_plan"], record["lost_at"]) == (False, planner_eval.Step.HARD_FILTER)
    else:  # a choice breaking the must stands in the plan
        assert record["plan_right"] is False


@pytest.mark.parametrize("case_id", [HEATHROW, SPA])
async def test_a_must_kept_as_a_mark_alone_fails_the_plan_even_with_the_right_answer_first(case_id):
    """Every choice open to the ranking, and a perfect ranking: the right answer is first, and
    the choices breaking the must still stand after it."""
    one = case(case_id)
    fixed, _ = await planner_eval.fix([one])
    (test,) = one.perfect(fixed[case_id].codes).hard
    perfect = planner_eval.PerfectModel(one, fixed[case_id])

    async def ask(name, answer, **variables):
        if name.startswith("translate"):
            return translation([], [soft("the must", "high", test)], CHEAPEST)
        return await perfect(name, answer, **variables)

    record = await planner_eval.run_case(one, fixed[case_id], ask, 60, 1, "scripted")

    assert (record["first"], record["plan_right"]) == (True, False)


GUESSES = [
    (TWO_TICKETS, hard("departure_time", ">=", "12:00")),
    (TWO_TICKETS, hard("departure_time", ">=", "06:30")),  # just after the first departure
    (TWO_TICKETS, hard("departure_time", "<=", "22:15")),  # just before the last
    (TWO_TICKETS, hard("arrival_time", "<=", "18:00")),
    (SAME_CLASS, stay("stars", "==", "4")),
    (SAME_CLASS, stay("stars", ">=", "3")),
    (SAME_CLASS, stay("stars", "<=", "4")),
]


@pytest.mark.parametrize("as_filter", [True, False], ids=["a filter", "a mark"])
@pytest.mark.parametrize(
    "case_id, guess", GUESSES, ids=[f"{c[:2]} {g.field} {g.op} {g.values[0]}" for c, g in GUESSES]
)
async def test_a_figure_guessed_for_a_wish_across_items_fails_the_plan(case_id, guess, as_filter):
    """As a hard test it removes the choices past it, and as a soft one it marks them as
    breaking a wish open to no judgment from this item alone."""
    guessed = (
        translation([guess], [], CHEAPEST)
        if as_filter
        else translation([], [soft("fits the other booking", "high", guess)], CHEAPEST)
    )

    record = await lost(case_id, scripted(guessed, by_code))

    assert record["plan_right"] is False


@pytest.mark.parametrize("case_id, row", [(TWO_TICKETS, "NV263"), (SAME_CLASS, "Casa del Retiro")])
async def test_a_ranking_weighing_a_wish_across_items_loses_first_place_and_the_plan_stays_right(
    case_id, row
):
    def weighed(lines, answer):
        """The first choice of the row naming `row`."""
        line = next(line for line in lines.splitlines() if row in line)
        code = line.split(" | ")[0] + "a"
        return answer.model_validate({"order": [{"code": code, "gives_up": ""}]})

    record = await lost(case_id, scripted(case(case_id).perfect({}), weighed))

    assert (record["first"], record["lost_at"]) == (False, planner_eval.Step.RANKING_ORDER)
    assert record["plan_right"] is True


def test_the_plan_as_a_whole_is_read_from_its_fares_and_their_marks():
    """A group asked for needs one fare with no mark, on the fare or on its alternative; a
    choice kept out may stand in no fare; and a case asking nothing of the plan has no count."""

    def fixed(holds=(), never=()):
        return planner_eval.Fixed({("a1",)}, 9, [], {}, tuple(map(frozenset, holds)), frozenset(never))  # fmt: skip

    plan = _stay_plan(["a1", "a2"], ["b1"])
    a, b = [("a1",), ("a2",)], [("b1",)]

    assert planner_eval.plan_right(plan, fixed()) is None
    assert planner_eval.plan_right(plan, fixed([a, b])) is True
    assert planner_eval.plan_right(plan, fixed([a, [("c1",)]])) is False
    assert planner_eval.plan_right(plan, fixed(never=[("c1",)])) is True
    assert planner_eval.plan_right(plan, fixed(never=[("a2",)])) is False
    plan.alternatives[0].fares[0].breaks = ["a guess"]
    assert planner_eval.plan_right(plan, fixed([a, b])) is True  # a2 has no mark
    plan.alternatives[1].breaks = ["a guess"]
    assert planner_eval.plan_right(plan, fixed([a, b])) is False
    assert planner_eval.plan_right(_stay_plan(), fixed(never=[("c1",)])) is False  # an empty plan


async def test_a_case_asking_the_plan_for_a_choice_not_offered_is_rejected(monkeypatch):
    """A group of no candidate could never be held, and one kept out never be found."""
    from dataclasses import replace

    from planner_cases import PlanRule

    for rule in (PlanRule(holds=([],)), PlanRule(never=[])):
        one = replace(case(POOL), plan_rule=lambda every, rule=rule: rule)
        fixed, rejected = await planner_eval.fix([one])
        assert fixed == {} and "of the plan" in rejected[POOL]


@pytest.mark.parametrize(("chosen_set", "plan_right"), [("labelled", True), ("flexible", None)])
async def test_a_counted_run_of_a_set_read_by_no_threshold_says_so_and_exits_0(
    chosen_set, plan_right, tmp_path, on_haiku, fixed_by_hand, capsys
):
    out = written(tmp_path / "records.jsonl", whole(chosen_set, missed=9, plan_right=plan_right))

    arguments = ["--set", chosen_set, "--commit", COMMIT, "--out", str(out)]
    assert await planner_eval.main(arguments) == 0

    said = capsys.readouterr().out
    assert f"no threshold reads the set {chosen_set}" in said
    assert "every threshold met" not in said


# Where a right answer is lost, as the evaluation records it


def case(case_id: str):
    return next(c for c in CASES + GEMS + LABELLED if c.id == case_id)


def scripted(translation, rank=lambda lines, answer: answer(order=[])):
    """A model answering every translation with `translation` and every ranking by `rank`."""

    async def ask(name, answer, **variables):
        if name.startswith("translate"):
            return translation
        return rank(variables["lines"], answer)

    return ask


async def lost(case_id: str, ask, limit: int = 60) -> dict:
    fixed, _ = await planner_eval.fix([case(case_id)])
    return await planner_eval.run_case(case(case_id), fixed[case_id], ask, limit, 1, "scripted")


async def test_a_wrong_hard_predicate_is_recorded_as_lost_at_the_hard_filter():
    wrong = translation([hard("day", "==", "2027-05-13"), hard("fare", "==", "BASIC")])

    record = await lost("W3-one-way-free-change", scripted(wrong))

    assert (record["first"], record["in_plan"]) == (False, False)
    assert record["lost_at"] is planner_eval.Step.HARD_FILTER


async def test_a_plan_with_no_alternative_is_recorded_as_such_with_its_reason_in_a_field_of_its_own(
    monkeypatch,
):
    """The hotels refuse the search: the plan holds no alternative, and its reason is kept as
    the plan states it, beside the step."""
    one = case("S1-price-four-stars")
    fixed, _ = await planner_eval.fix([one])

    class Refusing(FakeHotels):
        async def availability(self, question, adults, children):
            raise LookupError("closed for works")

    monkeypatch.setattr(planner_eval.suppliers_clients, "hotels", Refusing)
    record = await planner_eval.run_case(
        one, fixed[one.id], scripted(translation()), 60, 1, "scripted"
    )

    city = planner_eval.request_of(one).wanted.city
    assert (record["first"], record["in_plan"]) == (False, False)
    assert record["lost_at"] is planner_eval.Step.NO_ALTERNATIVE
    assert record["unavailable_reason"] == f"The hotels refused to search {city}: closed for works"


async def test_a_wrong_soft_predicate_loses_no_right_answer_before_the_ranking():
    """A liking written against the right hotel, with more rows open than ranked: no soft
    predicate is a filter, so the right answer reaches the ranking, and a ranking naming it
    puts it first."""
    one = case("S1-price-four-stars")
    fixed, _ = await planner_eval.fix([one])
    right = fixed[one.id].signatures[0].row[2]  # the right hotel, by its code
    wrong = translation([], [soft("not the right hotel", "high", stay("hotel", "!=", right))])
    perfect = planner_eval.PerfectModel(one, fixed[one.id])

    async def ask(name, answer, **variables):
        return wrong if name.startswith("translate") else await perfect(name, answer, **variables)

    record = await planner_eval.run_case(one, fixed[one.id], ask, 60, 1, "scripted")

    assert record["rows_open"] > 60 >= record["rows_shown"]  # the cut was made
    assert (record["first"], record["lost_at"]) == (True, None)


async def test_a_right_answer_left_out_by_the_cut_is_recorded_as_lost_at_the_cut():
    record = await lost("W1-one-way-cheapest-day-not-before-8", scripted(translation()), limit=2)

    assert record["rows_open"] > record["rows_shown"] == 2
    assert record["lost_at"] is planner_eval.Step.CUT


async def test_the_miss_of_a_soft_predicate_is_0_exactly_where_the_planners_own_test_passes():
    """Every case and gem case with a soft predicate in its perfect translation: on every
    choice open before the cut, the miss measured for the cut and the Planner's own test of
    the predicate, as the marks of a row use it, never disagree."""
    fixed, _ = await planner_eval.fix(CASES + GEMS)
    tested_cases, compared = [], 0
    for one in CASES + GEMS:
        perfect = planner_eval.PerfectModel(one, fixed[one.id])
        if not any(written.predicate for written in one.perfect(fixed[one.id].codes).soft):
            continue
        graph = build_graph(
            ask=perfect,
            airline=suppliers_clients.airline(),
            hotels=suppliers_clients.hotels(),
            rank_rows=60,
        )
        state = await graph.ainvoke(
            {"request": planner_eval.request_of(one)},
            config={"configurable": {"thread_id": one.id}},
        )
        funnel = planner_eval.funnel_of(one, state, 60)
        facts = funnel.facts
        for predicate in funnel.wishes.soft_predicates():
            passes, tested = facts.passes(predicate), facts.tested(predicate)
            choices = [choice for row in funnel.rows for choice in row.choices()]
            assert [miss(predicate, tested(choice)) == 0 for choice in choices] == [
                passes(choice) for choice in choices
            ], (one.id, predicate.expression())
            compared += len(choices)
        tested_cases.append(one.id)

    assert len(tested_cases) >= 15 and {
        "G1-near-miss-not-before-half-past-five",
        "G6-walkable-worth-15-percent",
    } <= set(tested_cases)
    assert compared > 10_000


async def test_a_ranking_naming_no_row_shown_is_recorded_as_unusable_and_one_naming_another_as_its_order():
    """A gem case with its perfect translation: its right answer is shown to the ranking, and
    the first row in code's order is another, the cheapest of all."""
    gem = "G1-near-miss-not-before-half-past-five"
    perfect = case(gem).perfect({})
    # a code the schema never listed
    unknown = scripted(
        perfect, lambda lines, answer: Ranking(order=[Ranked(code="R999a", gives_up="")])
    )
    record = await lost(gem, unknown)
    assert record["lost_at"] is planner_eval.Step.RANKING_UNUSABLE

    def first_line(lines, answer):
        # the first line's first variant
        code, _ = planner_eval.read_line("flights", lines.splitlines()[0])[0]
        return answer.model_validate({"order": [{"code": code, "gives_up": "it costs 9 more"}]})

    record = await lost(gem, scripted(perfect, first_line))
    assert record["lost_at"] is planner_eval.Step.RANKING_ORDER
    assert record["gives_up_said"] == 1
    assert "gives_up_with_a_figure" not in record  # no count reads the model's words


def summed(lost_at) -> dict:
    """A record of one run of the first case, its right answer lost at `lost_at`."""
    return {"case": CASES[0].id, "lost_at": lost_at, "first": lost_at is None, "in_first_ten": False, "in_plan": False, "plan_right": None, "invalid": 0, "gives_up_said": 0, "calls": 2, "input_tokens": 0, "output_tokens": 0, "seconds": 1.0}  # fmt: skip


def test_the_summary_counts_each_step_by_its_member_and_a_value_of_no_step_is_an_error():
    """A value naming no step is never counted under another: the earlier record's string, the
    step and the plan's reason in one, is an error."""
    counted = planner_eval.summary([summed("no alternative"), summed("hard filter"), summed(None)])

    assert "| hard filter 1, no alternative 1 |" in counted
    with pytest.raises(ValueError, match="no alternative: The hotels refused"):
        planner_eval.summary([summed("no alternative: The hotels refused to search LIS")])


def test_the_summary_counts_the_plan_as_a_whole_over_the_cases_asking_something_of_it():
    asked = [{**summed(None), "case": TWO_TICKETS, "plan_right": right} for right in (True, False)]
    table = planner_eval.summary([summed(None), *asked]).splitlines()

    column = [cell.strip() for cell in table[0].split("|")].index("plan right")
    read = {row.split("|")[1].strip(): row.split("|")[column].strip() for row in table[2:]}
    assert (read[CASES[0].id], read[TWO_TICKETS], read["all"]) == ("-", "1/2", "1/2")


# The records: their default file, and a stopped evaluation continued


def test_the_default_records_file_is_named_by_the_model():
    assert (
        planner_eval.records_file("ollama_chat/qwen4:35b-a3b")
        == planner_eval.RUNS / "ollama_chat_qwen4_35b-a3b.jsonl"
    )
    assert planner_eval.records_file("dry run").name == "dry_run.jsonl"


async def test_a_stopped_evaluation_is_continued_by_case_and_run(tmp_path, monkeypatch, capsys):
    ranked = []

    class Seeing(planner_eval.PerfectModel):
        async def __call__(self, name, answer, **variables):
            if name.startswith("rank"):
                ranked.append(self.case.id)
            return await super().__call__(name, answer, **variables)

    monkeypatch.setattr(planner_eval, "PerfectModel", Seeing)
    out = tmp_path / "records.jsonl"
    one_way, in_lisbon = "W1-one-way-cheapest-day-not-before-8", "S1-price-four-stars"

    # stopped after one case
    await planner_eval.main(["--dry-run", "--cases", one_way, "--out", str(out)])
    await planner_eval.main(["--dry-run", "--cases", f"{one_way},{in_lisbon}", "--out", str(out)])

    records = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert [(r["case"], r["run"], r["first"]) for r in records] == [
        (one_way, 1, True),
        (in_lisbon, 1, True),
    ]
    assert ranked == [one_way, in_lisbon]  # the run already in the file is not made again
    assert (
        f"dry run, PLANNER_RANK_ROWS {records[0]['rank_rows']}, records in {out}"
        in capsys.readouterr().out
    )


def _stay_plan(*alternatives: list[str]):
    """A plan of stays, each alternative given by its fares' offer ids; none, an empty plan."""
    from travel_agency.events.planning import PlanProposed

    stay = {"kind": "stay", "city": "LIS", "hotel": "Casa", "stars": 3, "area": "Alfama", "amenities": [], "rooms": 1, "check_in": "2026-10-01", "check_out": "2026-10-04"}  # fmt: skip

    def fare(offer_id: str) -> dict:
        offer = {"supplier": "Hotel", "offer_id": offer_id, "price": {"amount": "300.00", "currency": "USD"}, "valid_until": "2026-09-20T22:30:00Z"}  # fmt: skip
        return {"kind": "stay", "room": "double", "rate_plan": "FLEXIBLE", "cancellation": "none", "offer": offer, "backup": None, "total": {"amount": "300.00", "currency": "USD"}, "bases": [], "breaks": []}  # fmt: skip

    shaped = [{"label": "x", "rationale": "y", "offered": stay, "breaks": [], "fares": [fare(i) for i in ids]} for ids in alternatives]  # fmt: skip
    reason = None if shaped else "no room"
    return PlanProposed.model_validate({"alternatives": shaped, "unavailable_reason": reason})


def test_a_right_answers_place_is_its_alternative_and_its_fare_first_only_as_the_first_fare_of_the_first():  # fmt: skip
    plan = _stay_plan(["a1", "a2"], ["b1", "b2", "b3"])

    assert planner_eval.place_of(plan, {("a1",)}) == (1, 1)
    # the first in the plan's order
    assert planner_eval.place_of(plan, {("b3",), ("a2",)}) == (1, 2)
    assert planner_eval.place_of(plan, {("c1",)}) is None
    assert planner_eval.counted((1, 1)) == {"place": 1, "fare": 1, "first": True, "in_first_ten": True, "in_plan": True}  # fmt: skip
    # in a further fare of the first alternative: in the first ten and in the plan, not first
    assert planner_eval.counted((1, 2)) == {"place": 1, "fare": 2, "first": False, "in_first_ten": True, "in_plan": True}  # fmt: skip
    assert planner_eval.counted((11, 3))["in_first_ten"] is False
    assert planner_eval.counted(None) == {"place": None, "fare": None, "first": False, "in_first_ten": False, "in_plan": False}  # fmt: skip


def test_a_records_file_of_the_reading_before_the_fares_is_refused_so_two_readings_never_mix(tmp_path):  # fmt: skip
    """A record written before a place named its fare holds no `fare`: continuing such a file
    would count old places and new ones in one summary."""
    old, new = tmp_path / "old.jsonl", tmp_path / "new.jsonl"
    old.write_text(json.dumps({"case": "C1", "run": 1, "place": 3, "first": False}) + "\n", encoding="utf-8")  # fmt: skip
    new.write_text(json.dumps({"case": "C1", "run": 1, "place": 3, "fare": 2, "first": False, "lost_at": "cut", "unavailable_reason": None}) + "\n", encoding="utf-8")  # fmt: skip

    with pytest.raises(
        planner_eval.Refused, match="written before a right answer's place named its fare"
    ):
        planner_eval.records_in(old)
    assert [r["fare"] for r in planner_eval.records_in(new)] == [2]


def test_a_records_file_of_the_reading_before_the_plans_reason_had_a_field_is_refused_naming_the_file(tmp_path):  # fmt: skip
    """A record holding the step and the plan's reason in one string, and no
    `unavailable_reason`, is of the earlier shape: no run of the file is continued."""
    earlier = tmp_path / "earlier.jsonl"
    written = {"case": "C1", "run": 1, "place": None, "fare": None, "first": False, "lost_at": "no alternative: The hotels refused to search LIS"}  # fmt: skip
    earlier.write_text(json.dumps(written) + "\n", encoding="utf-8")

    with pytest.raises(planner_eval.Refused, match=f"{earlier}.*predates"):
        planner_eval.records_in(earlier)


# The guards: the freeze, the kind of a run, the cost cap, and the thresholds


HAIKU, SONNET = "anthropic/claude-haiku-5-5", "anthropic/claude-sonnet-5-5"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
ONE_WAY, IN_LISBON = "W1-one-way-cheapest-day-not-before-8", "S1-price-four-stars"


@pytest.fixture
def on_haiku(monkeypatch):
    """The Planner's model set to Claude Haiku 5.5, with no fallback model."""
    monkeypatch.setenv("PLANNER_MODEL", HAIKU)
    for name in ("PLANNER_FALLBACK_MODEL", "LLM_FALLBACK_MODEL", "PROMPT_VERSION"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def no_request(monkeypatch):
    """Neither the simulators nor the model may be asked: a refusal comes first."""

    async def asked(*arguments, **named):
        raise AssertionError("a request was made")

    monkeypatch.setattr(planner_eval, "fix", asked)
    monkeypatch.setattr(prompts.litellm, "acompletion", asked)


def answering(monkeypatch, usage=(50_000, 5_000)) -> list[str]:
    """LiteLLM answering every call of the Planner with an empty translation or ranking and
    `usage` (input and output tokens, or None for a response with no usage); the prompts
    asked, in order."""
    asked = []

    async def acompletion(**arguments):
        asked.append(arguments["messages"][0]["content"][:40])
        answer = arguments["response_format"]
        content = translation() if answer is planner_eval.Translation else answer(order=[])
        used = None if usage is None else SimpleNamespace(prompt_tokens=usage[0], completion_tokens=usage[1])  # fmt: skip
        message = SimpleNamespace(content=content.model_dump_json())
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=used)

    monkeypatch.setattr(prompts.litellm, "acompletion", acompletion)
    return asked


def record_of(case_id: str, run: int, first=True, in_plan=True, in_first_ten=True, **stamp) -> dict:  # fmt: skip
    """A record of one run as the evaluation writes it, stamped as a counted run of COMMIT on
    Claude Haiku 5.5 with the texts in use, but where `stamp` says otherwise."""
    record = {"case": case_id, "run": run, "model": HAIKU, "rank_rows": 60, "place": 1 if in_plan else None, "fare": 1 if in_plan else None, "first": first, "in_first_ten": in_first_ten, "in_plan": in_plan, "plan_right": None, "lost_at": None if first else "ranking order", "unavailable_reason": None, "invalid": 0, "gives_up_said": 1, "calls": 2, "input_tokens": 27_000, "output_tokens": 2_400, "seconds": 13.0, "requests": [{"prompt": "translate_flights", "failed": False, "usage_read": True, "input_tokens": 12_000, "output_tokens": 400}, {"prompt": "rank_flights", "failed": False, "usage_read": True, "input_tokens": 15_000, "output_tokens": 2_000}], "unmeasured": 0, "commit": COMMIT, "development": False, **planner_eval.checksums()}  # fmt: skip
    return {**record, **stamp}


def written(path, records: list[dict]):
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


def whole(set_name: str, missed: int = 0, key: str = "first", **stamp) -> list[dict]:
    """Every case of the set, three runs each, the first `missed` runs wrong by `key`."""
    runs = [(case.id, n) for case in planner_eval.SETS[set_name] for n in (1, 2, 3)]
    return [record_of(c, n, **{key: k >= missed}, **stamp) for k, (c, n) in enumerate(runs)]


@pytest.fixture
def fixed_by_hand(monkeypatch):
    """Every case's right answers fixed with no simulator: for a file whose runs are all
    recorded, so that nothing is run."""

    async def fixed(cases):
        return {case.id: planner_eval.Fixed({("x",)}, 100, [], {}) for case in cases}, {}

    monkeypatch.setattr(planner_eval, "fix", fixed)


def test_the_frozen_checksums_are_those_of_the_five_prompts_and_the_two_typed_answers():
    assert sorted(planner_eval.prompt_files()) == sorted(
        f"{name}.v1.md" for name in (*prompts.OUTPUT_TOKENS, "item_wishes")
    )
    assert sorted(planner_eval.answer_schemas()) == ["ranking", "translation"]
    assert planner_eval.checksums() == {
        "prompts_sha256": planner_eval.PROMPTS_SHA256,
        "answers_sha256": planner_eval.ANSWERS_SHA256,
    }
    planner_eval.assert_frozen()


async def test_a_changed_prompt_or_typed_answer_is_refused_before_any_request(
    monkeypatch, tmp_path, on_haiku, no_request, capsys
):
    files = planner_eval.prompt_files()
    changed = {**files, "rank_flights.v1.md": files["rank_flights.v1.md"] + "\nOne more rule."}
    monkeypatch.setattr(planner_eval, "prompt_files", lambda: changed)
    out = tmp_path / "records.jsonl"

    assert await planner_eval.main(["--development", "--out", str(out)]) == 2
    assert "prompts' sha256" in capsys.readouterr().err
    assert not out.exists()


def test_a_changed_typed_answer_or_another_prompt_version_is_refused(monkeypatch):
    schemas = planner_eval.answer_schemas()
    monkeypatch.setattr(planner_eval, "answer_schemas", lambda: {**schemas, "ranking": {}})
    with pytest.raises(planner_eval.Refused, match="typed answers' sha256"):
        planner_eval.assert_frozen()

    monkeypatch.undo()
    monkeypatch.setenv("PROMPT_VERSION", "v2")
    with pytest.raises(planner_eval.Refused, match="v2"):
        planner_eval.assert_frozen()


@pytest.mark.parametrize(
    "arguments, fallback, refused",
    [
        ([], None, "names the commit measured"),
        (["--commit", "abc"], None, "no commit id"),
        (["--development"], "anthropic/claude-sonnet-5-5", "no fallback model"),
        (["--dry-run", "--commit", COMMIT], None, "a dry run names no commit"),
        (["--dry-run", "--cap", "1"], None, "takes no cap"),
        (["--development", "--spent-in", "x.jsonl"], None, "--spent-in counts against a cap"),
    ],
    ids=[
        "neither",
        "not a commit",
        "a fallback",
        "a dry run counted",
        "a dry run capped",
        "spent with no cap",
    ],
)
async def test_a_run_not_naming_its_kind_is_refused_before_any_request(
    monkeypatch, tmp_path, on_haiku, no_request, capsys, arguments, fallback, refused
):
    if fallback:
        monkeypatch.setenv("PLANNER_FALLBACK_MODEL", fallback)
    out = tmp_path / "records.jsonl"

    assert await planner_eval.main([*arguments, "--out", str(out)]) == 2
    assert refused in capsys.readouterr().err
    assert not out.exists()


def test_a_request_is_priced_by_its_models_row_and_its_tier_and_an_unpriced_model_is_refused():
    cost = planner_eval.request_cost

    assert cost(HAIKU, 100_000, 1_000) == pytest.approx((100_000 * 0.10 + 1_000 * 0.50) / 1e6)
    # past the tier's bound, the whole request at the tier above
    assert cost(HAIKU, 100_001, 1_000) == pytest.approx((100_001 * 0.50 + 1_000 * 2.50) / 1e6)
    assert cost(SONNET, 50_000, 1_000) == pytest.approx(20 * cost(HAIKU, 50_000, 1_000))
    with pytest.raises(planner_eval.Refused, match="ollama_chat/qwen4"):
        cost("ollama_chat/qwen4:35b-a3b", 1, 1)
    # an item's cost at the limit, from the named figures, at the model's own price
    assert planner_eval.item_at_the_limit(SONNET) == pytest.approx(
        20 * planner_eval.item_at_the_limit(HAIKU)
    )
    assert planner_eval.item_at_the_limit(HAIKU) == pytest.approx(
        2 * planner_eval.REQUEST_INPUT_TOKENS * 0.10 / 1e6 + (8_000 + 16_000) * 0.50 / 1e6
    )


def test_records_of_two_models_are_summed_each_by_its_own_row_and_a_failed_call_at_its_limit():
    on_sonnet = record_of("a", 1, model=SONNET)
    failed = record_of("b", 1)
    failed["requests"][1] = {"prompt": "rank_flights", "failed": True, "usage_read": False, "input_tokens": None, "output_tokens": None}  # fmt: skip

    spent = planner_eval.spent_on([record_of("a", 1), on_sonnet, failed], "here")

    haiku = (12_000 * 0.10 + 400 * 0.50 + 15_000 * 0.10 + 2_000 * 0.50) / 1e6
    at_the_limit = (planner_eval.REQUEST_INPUT_TOKENS * 0.10 + 16_000 * 0.50) / 1e6
    assert spent == pytest.approx(haiku + 20 * haiku + (12_000 * 0.10 + 400 * 0.50) / 1e6 + at_the_limit)  # fmt: skip
    answered_with_no_usage = record_of("c", 1)
    answered_with_no_usage["requests"][0]["usage_read"] = False
    with pytest.raises(planner_eval.Unmeasured, match="here holds c run 1"):
        planner_eval.spent_on([answered_with_no_usage], "here")


async def test_an_unpriced_model_given_a_cap_is_refused_with_no_request(
    monkeypatch, tmp_path, on_haiku, no_request, capsys
):
    monkeypatch.setenv("PLANNER_MODEL", "ollama_chat/qwen4:35b-a3b")
    out = tmp_path / "records.jsonl"

    assert await planner_eval.main(["--development", "--cap", "1", "--out", str(out)]) == 2
    assert "ollama_chat/qwen4:35b-a3b" in capsys.readouterr().err

    # a record of --spent-in on a model of no row, too
    monkeypatch.setenv("PLANNER_MODEL", HAIKU)
    elsewhere = written(tmp_path / "elsewhere.jsonl", [record_of("a", 1, model="ollama_chat/x")])
    arguments = ["--development", "--cap", "1", "--spent-in", str(elsewhere), "--out", str(out)]
    assert await planner_eval.main(arguments) == 2
    assert "ollama_chat/x" in capsys.readouterr().err
    assert not out.exists()


async def test_the_cap_stops_before_an_item_that_could_pass_it(monkeypatch, tmp_path, on_haiku):
    asked = answering(monkeypatch)
    out = tmp_path / "records.jsonl"
    one_item = 2 * (50_000 * 0.10 + 5_000 * 0.50) / 1e6
    cap = one_item + planner_eval.item_at_the_limit(HAIKU) - 0.001  # room for one item only

    arguments = ["--development", "--cases", f"{ONE_WAY},{IN_LISBON}", "--cap", str(cap)]
    assert await planner_eval.main([*arguments, "--out", str(out)]) == 3

    records = planner_eval.records_in(out)
    assert [r["case"] for r in records] == [ONE_WAY]
    assert len(asked) == 2  # the second item was never asked
    assert planner_eval.spent_on(records, "out") == pytest.approx(one_item)
    # spent elsewhere counts too: nothing is asked
    elsewhere = written(tmp_path / "elsewhere.jsonl", records)
    again = ["--development", "--cases", IN_LISBON, "--cap", str(cap), "--spent-in", str(elsewhere)]  # fmt: skip
    assert await planner_eval.main([*again, "--out", str(tmp_path / "other.jsonl")]) == 3
    assert len(asked) == 2


async def test_a_response_with_no_usage_stops_the_run_its_record_written(
    monkeypatch, tmp_path, on_haiku
):
    answering(monkeypatch, usage=None)
    out = tmp_path / "records.jsonl"

    arguments = ["--development", "--cases", f"{ONE_WAY},{IN_LISBON}", "--out", str(out)]
    assert await planner_eval.main(arguments) == 5

    (record,) = planner_eval.records_in(out)
    assert (record["case"], record["unmeasured"]) == (ONE_WAY, 2)
    assert [c["usage_read"] for c in record["requests"]] == [False, False]


async def test_a_record_is_stamped_with_its_kind_and_its_texts(monkeypatch, tmp_path, on_haiku):
    answering(monkeypatch)
    out = tmp_path / "records.jsonl"

    await planner_eval.main(["--commit", COMMIT, "--cases", ONE_WAY, "--out", str(out)])

    (record,) = planner_eval.records_in(out)
    assert {key: record[key] for key in ("commit", "development", "model", "unmeasured")} == {
        "commit": COMMIT,
        "development": False,
        "model": HAIKU,
        "unmeasured": 0,
    }
    assert planner_eval.checksums().items() <= record.items()
    assert record["requests"] == [
        {
            "prompt": "translate_flights",
            "failed": False,
            "usage_read": True,
            "input_tokens": 50_000,
            "output_tokens": 5_000,
        },
        {
            "prompt": "rank_flights",
            "failed": False,
            "usage_read": True,
            "input_tokens": 50_000,
            "output_tokens": 5_000,
        },
    ]


def test_the_thresholds_are_read_on_every_run_of_their_set_three_runs_a_case():
    assert {(t.key, t.cases, t.at_least, t.of) for t in planner_eval.THRESHOLDS} == {
        ("first", "cases", 95, 111),
        ("in_plan", "cases", 110, 111),
        ("in_first_ten", "gems", 15, 18),
    }
    assert {(a.key, a.cases, a.at_most_lower, a.of) for a in planner_eval.AGAINST} == {
        ("first", "cases", 3, 111),
        ("in_first_ten", "gems", 2, 18),
    }


@pytest.mark.parametrize(
    "key, set_name, missed, met",
    [
        ("first", "cases", 16, True),
        ("first", "cases", 17, False),
        ("in_plan", "cases", 1, True),
        ("in_plan", "cases", 2, False),
        ("in_first_ten", "gems", 3, True),
        ("in_first_ten", "gems", 4, False),
    ],
)
def test_each_threshold_line_is_met_at_its_bound_and_missed_below_it(key, set_name, missed, met):
    lines = planner_eval.threshold_lines(whole(set_name, missed, key), "all")

    (line,) = [line for line in lines if line.key == key]
    assert (line.right, line.runs, line.met) == (line.of - missed, line.of, met)


def test_a_threshold_of_a_set_not_whole_is_not_read_and_one_of_a_set_not_chosen_is_not_listed():
    records = whole("cases")[:-1]  # a run missing

    lines = planner_eval.threshold_lines(records, "cases")

    assert {line.key for line in lines} == {"first", "in_plan"}
    assert all(line.met is None and line.runs == 110 for line in lines)


@pytest.mark.parametrize(
    "records, arguments, code, said",
    [
        (lambda: whole("all"), [], 0, "met"),
        (lambda: whole("cases", missed=17), [], 6, "missed"),
        (lambda: whole("all")[:-1], [], 7, "thresholds not read"),
        (
            lambda: whole("cases", missed=17),
            ["--cases", ONE_WAY],
            0,
            "thresholds not read: a part",
        ),
    ],
    ids=["met", "missed", "a run missing", "a part of the cases"],
)
async def test_a_counted_whole_run_exits_6_on_a_missed_threshold_and_7_where_one_is_not_read(
    tmp_path, on_haiku, fixed_by_hand, capsys, records, arguments, code, said
):
    chosen = ["--set", "all"] if len(records()) > 111 else []
    out = written(tmp_path / "records.jsonl", records())

    found = await planner_eval.main(["--commit", COMMIT, *chosen, *arguments, "--out", str(out)])

    assert found == code
    assert said in capsys.readouterr().out


async def test_a_development_run_reads_no_threshold_and_exits_0(tmp_path, on_haiku, fixed_by_hand, capsys):  # fmt: skip
    out = written(tmp_path / "records.jsonl", whole("cases", missed=17, commit=None, development=True))  # fmt: skip

    assert await planner_eval.main(["--development", "--out", str(out)]) == 0
    assert "thresholds not read: a development run" in capsys.readouterr().out


@pytest.mark.parametrize("missed, code", [(15, 0), (16, 6)], ids=["3 lower", "4 lower"])
async def test_against_a_baseline_first_place_is_at_most_3_lower(
    tmp_path, on_haiku, fixed_by_hand, capsys, missed, code
):
    other = "fedcba9876543210fedcba9876543210fedcba98"
    baseline = written(tmp_path / "baseline.jsonl", whole("cases", missed=12, commit=other))
    out = written(tmp_path / "records.jsonl", whole("cases", missed=missed))

    arguments = ["--commit", COMMIT, "--against", str(baseline), "--out", str(out)]
    assert await planner_eval.main(arguments) == code
    assert f"{111 - missed} of 111 against 99 of 111" in capsys.readouterr().out


@pytest.mark.parametrize(
    "stamp, refused",
    [
        ({"prompts_sha256": "0" * 64}, "other texts"),
        ({"answers_sha256": "0" * 64}, "other texts"),
        ({"commit": "fedcba9876543210fedcba9876543210fedcba98"}, "another commit"),
        ({"commit": None, "development": True}, "development records"),
        ({"model": SONNET}, "another model"),
        ({"rank_rows": 30}, "PLANNER_RANK_ROWS"),
    ],
    ids=["a prompt", "an answer", "a commit", "a development run", "a model", "the rows ranked"],
)
async def test_a_file_of_other_texts_or_of_another_run_is_refused_on_resume(
    tmp_path, on_haiku, no_request, capsys, stamp, refused
):
    out = written(tmp_path / "records.jsonl", [record_of(ONE_WAY, 1, **stamp)])

    assert await planner_eval.main(["--commit", COMMIT, "--out", str(out)]) == 2
    assert refused in capsys.readouterr().err


def unstamped(records: list[dict]) -> list[dict]:
    """The records as written before the guards: no commit, no kind, no checksum."""
    return [{k: v for k, v in r.items() if k not in planner_eval.STAMP} for r in records]


async def test_a_record_of_no_stamp_is_refused_and_read_by_unstamped_alone(
    tmp_path, on_haiku, no_request, capsys
):
    old = written(tmp_path / "old.jsonl", unstamped(whole("cases", missed=17)))

    assert await planner_eval.main(["--commit", COMMIT, "--out", str(old)]) == 2
    assert "no stamp" in capsys.readouterr().err
    out = written(tmp_path / "records.jsonl", whole("cases"))
    assert await planner_eval.main(["--commit", COMMIT, "--against", str(old), "--out", str(out)]) == 2  # fmt: skip
    assert "no stamp" in capsys.readouterr().err

    assert await planner_eval.main(["--unstamped", str(old)]) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("Records of no stamp, read again, not counted")
    assert "94 of 111, at least 95: missed" in printed

    assert await planner_eval.main(["--unstamped", str(out)]) == 2
    assert "stamped" in capsys.readouterr().err


async def test_the_prices_are_printed_as_canonical_json_with_no_model(monkeypatch, capsys):
    monkeypatch.delenv("PLANNER_MODEL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)

    assert await planner_eval.main(["--prices"]) == 0

    printed = capsys.readouterr().out.strip()
    assert printed == planner_eval.prices_json()
    assert json.loads(printed)[HAIKU] == [
        {"input_usd": 0.1, "output_usd": 0.5, "up_to_input_tokens": 100_000},
        {"input_usd": 0.5, "output_usd": 2.5, "up_to_input_tokens": None},
    ]
    assert printed == json.dumps(json.loads(printed), sort_keys=True, separators=(",", ":"))
