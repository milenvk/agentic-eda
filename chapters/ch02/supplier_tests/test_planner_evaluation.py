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
"""

import json
from types import SimpleNamespace

import plan_requests
import planner_eval
import pytest
from conftest import HOTELS, ROUND_TRIP, FakeAirline, FakeHotels, request, translated
from conftest import stay as stay_wanted
from planner_cases import CASES, GEMS, ITEMS, hard, soft, stay, translation

from planner import candidates, flights, prompts, suppliers_clients
from planner.concerns import miss
from planner.funnel import by_group
from planner.graph import build_graph
from planner.ranking import Ranked, Ranking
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
        found = await flights.search(suppliers_clients.airline(), request, of)
        offers = by_group(
            [
                GroupOffers(group=list(g), offers=candidates.valid(o))
                for g, o in found.offers.items()
            ]
        )
        built = candidates.build(of, offers)

        assert (
            len(own) == len(built) == sum(candidates.count(split, offers) for split in of) > 1000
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


def test_a_cases_wish_is_one_wish_judged_on_the_item_and_its_id_is_the_requests_event_id():
    """One wish of ordinary strength judged on the item, as fields. The Planner's own renderer
    (`prompts.item_wishes`) writes it under the heading of `item_wishes.v1.md`, with no
    paragraph of wishes judged across the whole."""
    from travel_agency.events.planning import Wish

    request = planner_eval.request_of(CASES[0])
    assert request.wishes == [Wish(words=CASES[0].wishes, strength="important", judged="item")]
    assert prompts.item_wishes(request.wishes) == (
        f"The parties' wishes that apply to this item:\n  1. {CASES[0].wishes}"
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


def test_the_set_option_chooses_the_cases_the_gem_cases_or_both():
    assert planner_eval.chosen("cases") == CASES
    assert planner_eval.chosen("gems") == GEMS
    assert planner_eval.chosen("all") == CASES + GEMS
    assert planner_eval.chosen("gems", [GEMS[1].id]) == [GEMS[1]]
    assert len({case.id for case in CASES + GEMS}) == len(CASES) + len(GEMS)  # no id in both sets
    with pytest.raises(LookupError):
        planner_eval.chosen("cases", [GEMS[0].id])  # a gem case's id names no case of the other set


# Where a right answer is lost, as the evaluation records it


def case(case_id: str):
    return next(c for c in CASES + GEMS if c.id == case_id)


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
        code = lines.splitlines()[0].split(" | ")[-2].split(" ")[0]
        return answer.model_validate({"order": [{"code": code, "gives_up": "it costs 9 more"}]})

    record = await lost(gem, scripted(perfect, first_line))
    assert record["lost_at"] is planner_eval.Step.RANKING_ORDER
    assert (record["gives_up_said"], record["gives_up_with_a_figure"]) == (1, 1)


def summed(lost_at) -> dict:
    """A record of one run of the first case, its right answer lost at `lost_at`."""
    return {"case": CASES[0].id, "lost_at": lost_at, "first": lost_at is None, "in_first_ten": False, "in_plan": False, "invalid": 0, "gives_up_said": 0, "gives_up_with_a_figure": 0, "calls": 2, "input_tokens": 0, "output_tokens": 0, "seconds": 1.0}  # fmt: skip


def test_the_summary_counts_each_step_by_its_member_and_a_value_of_no_step_is_an_error():
    """A value naming no step is never counted under another: the earlier record's string, the
    step and the plan's reason in one, is an error."""
    counted = planner_eval.summary([summed("no alternative"), summed("hard filter"), summed(None)])

    assert "| hard filter 1, no alternative 1 |" in counted
    with pytest.raises(ValueError, match="no alternative: The hotels refused"):
        planner_eval.summary([summed("no alternative: The hotels refused to search LIS")])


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
    """A plan of stays, each alternative given by its fares' offer ids."""
    from travel_agency.events.planning import PlanProposed

    stay = {"kind": "stay", "city": "LIS", "hotel": "Casa", "stars": 3, "area": "Alfama", "amenities": [], "rooms": 1, "check_in": "2026-10-01", "check_out": "2026-10-04"}  # fmt: skip

    def fare(offer_id: str) -> dict:
        offer = {"supplier": "Hotel", "offer_id": offer_id, "price": {"amount": "300.00", "currency": "USD"}, "valid_until": "2026-09-20T22:30:00Z"}  # fmt: skip
        return {"kind": "stay", "room": "double", "rate_plan": "FLEXIBLE", "cancellation": "none", "offer": offer, "backup": None, "total": {"amount": "300.00", "currency": "USD"}, "bases": [], "breaks": []}  # fmt: skip

    shaped = [{"label": "x", "rationale": "y", "offered": stay, "breaks": [], "fares": [fare(i) for i in ids]} for ids in alternatives]  # fmt: skip
    return PlanProposed.model_validate({"alternatives": shaped})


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

    with pytest.raises(SystemExit, match="written before a right answer's place named its fare"):
        planner_eval.records_in(old)
    assert [r["fare"] for r in planner_eval.records_in(new)] == [2]


def test_a_records_file_of_the_reading_before_the_plans_reason_had_a_field_is_refused_naming_the_file(tmp_path):  # fmt: skip
    """A record holding the step and the plan's reason in one string, and no
    `unavailable_reason`, is of the earlier shape: no run of the file is continued."""
    earlier = tmp_path / "earlier.jsonl"
    written = {"case": "C1", "run": 1, "place": None, "fare": None, "first": False, "lost_at": "no alternative: The hotels refused to search LIS"}  # fmt: skip
    earlier.write_text(json.dumps(written) + "\n", encoding="utf-8")

    with pytest.raises(SystemExit, match=f"{earlier}.*predates"):
        planner_eval.records_in(earlier)
