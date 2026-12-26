"""Generated sequences of operations on a Trip's wishes, with no model: a first reading, then
changes (parties and items removed, added or changed, wishes withdrawn, new words), merges
accepted, refused and left unanswered, proposals, and the approval of an option of a past
proposal, in any order. After every step no id has been generated twice in the trip, every id is
`w` and a whole number, and every wish in force names only parties in force and applies to the
whole trip or to items in force. Each sequence is seeded, and a failure names its seed."""

import random
import re

import pytest
from agentic_eda.state import Refused
from booking_agent import trip as trip_module
from booking_agent.trip import ChangedWish, ItemAnswer, Proposal, ReadWish, Trip
from conftest import J, P, d, flights, stay, stayed, usd
from pydantic import ValidationError
from travel_agency.events.booking import (
    Party,
    Pick,
    TripItinerary,
    TripRequirements,
    Wish,
)
from trips import NOW, change_requested, requested, selected
from trips import ids as request_ids

SEQUENCES = 2000
STRENGTHS = ["must", "important", "nice to have"]


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(trip_module, "now", lambda: NOW)


def first_requirements(rng: random.Random) -> TripRequirements:
    """Two or three parties, each with a ticket of its own, a flight shared by all, and two
    shared stays."""
    parties = list(range(1, rng.choice([2, 3]) + 1))
    items = [flights(n, [P(n)], J(10), J(17)) for n in parties]
    following = len(parties) + 1
    items.append(flights(following, [P(n) for n in parties], J(13)))
    items.append(stay(following + 1, [P(n) for n in parties], 10, 13))
    items.append(stay(following + 2, [P(n) for n in parties], 13, 17))
    return TripRequirements(
        parties=[Party(party=n, name=f"Party {n}", adults=1, children=[]) for n in parties],
        items=items,
        budgets=[],
    )


def _some(rng: random.Random, values: list) -> list:
    """A subset of the values, never empty when they are not."""
    chosen = [value for value in values if rng.random() < 0.5]
    return chosen or ([rng.choice(values)] if values else [])


def _parties_of(requirements: TripRequirements) -> list[int]:
    return [party.party for party in requirements.parties]


def _items_of(requirements: TripRequirements) -> list[int]:
    return [item.item for item in requirements.items]


def a_reading(rng: random.Random, requirements: TripRequirements, words: str) -> ReadWish:
    """A wish as a model might read it: valid, on some items of the trip or across it."""
    parties, items = _parties_of(requirements), _items_of(requirements)
    asked_by, strength = _some(rng, parties), rng.choice(STRENGTHS)
    if rng.random() < 0.3:
        return ReadWish(wish=words, asked_by=asked_by, strength=strength, scope="trip", items=[])
    applying = _some(rng, items)
    answers = [ItemAnswer(item=n, applies=n in applying, reason="read") for n in items]
    return ReadWish(wish=words, asked_by=asked_by, strength=strength, scope="items", items=answers)


def restated(rng: random.Random, requirements: TripRequirements, wish: Wish) -> ChangedWish:
    """A wish in force as a model might state it in `changed`: as it stands, or read again."""
    if rng.random() < 0.4:
        fresh = a_reading(rng, requirements, "")
        words = rng.choice([None, f"{wish.words}, reworded"])
        return ChangedWish(id=wish.id, wish=words, **fresh.model_dump(exclude={"wish"}))
    items = _items_of(requirements)
    if wish.applies_to.kind == "trip":
        scope, answers = "trip", []
    else:
        scope = "items"
        answers = [
            ItemAnswer(item=n, applies=n in wish.applies_to.items or rng.random() < 0.3, reason="")
            for n in items
        ]
    return ChangedWish(
        id=wish.id,
        wish=None,
        asked_by=list(wish.asked_by),
        strength=rng.choice([wish.strength, *STRENGTHS]),
        scope=scope,
        items=answers,
    )


def revised(rng: random.Random, trip: Trip) -> TripRequirements:
    """The requirements in force with one to three edits: a party removed or added, an item
    removed or added, a staying party leaving a shared item, a stay moved to another city."""
    requirements = trip.requirements
    parties = list(requirements.parties)
    items = list(requirements.items)
    used_parties = {n for r in trip.revisions for n in _parties_of(r.requirements)}
    used_items = {n for r in trip.revisions for n in _items_of(r.requirements)}
    for _ in range(rng.randint(1, 3)):
        edit = rng.choice(["remove party", "add party", "remove item", "add item", "leave", "move"])
        if edit == "remove party" and len(parties) > 1:
            gone = rng.choice(parties).party
            parties = [p for p in parties if p.party != gone]
            items = [
                item.model_copy(update={"parties": [p for p in item.parties if p.party != gone]})
                for item in items
            ]
            items = [item for item in items if item.parties]
        elif edit == "add party":
            number = max(used_parties | {p.party for p in parties}) + 1
            parties.append(Party(party=number, name=f"Party {number}", adults=1, children=[]))
            used_parties.add(number)
            item = max(used_items | {i.item for i in items}) + 1
            items.append(stay(item, [P(number)], 17, 19))
            used_items.add(item)
        elif edit == "remove item" and len(items) > 1:
            items.remove(rng.choice(items))
        elif edit == "add item":
            item = max(used_items | {i.item for i in items}) + 1
            taking = _some(rng, [p.party for p in parties])
            items.append(stay(item, [P(n) for n in taking], 17, 19))
            used_items.add(item)
        elif edit == "leave":
            shared = [item for item in items if len(item.parties) > 1]
            if shared:
                item = rng.choice(shared)
                left = item.parties[1:] if rng.random() < 0.5 else item.parties[:-1]
                items[items.index(item)] = item.model_copy(update={"parties": left})
        elif edit == "move":
            stays = [item for item in items if item.wanted.kind == "stay"]
            if stays:
                item = rng.choice(stays)
                wanted = item.wanted.model_copy(update={"city": rng.choice(["OPO", "LIS"])})
                items[items.index(item)] = item.model_copy(update={"wanted": wanted})
    # Validated as the contract validates a request: no party or no item left is no change.
    return TripRequirements.model_validate(
        {**requirements.model_dump(), "parties": parties, "items": items}
    )


def merged(rng: random.Random, trip: Trip, steps: list) -> None:
    """The merge due, answered: a call refused first now and then, then an accepted call, or the
    fallback. A refused call changes nothing."""
    requirements, turn = trip.requirements, trip.merging
    in_force = list(trip.revision.wishes)
    if rng.random() < 0.2:
        trip.merge_unanswered()
        steps.append("merge unanswered")
        return
    withdrawn = [wish.id for wish in in_force if rng.random() < 0.25]
    must_name = [
        wish
        for wish in in_force
        if turn.items and wish.applies_to.kind == "items" and wish.id not in withdrawn
    ]
    others = [w for w in in_force if w.id not in withdrawn and w not in must_name]
    named = must_name + [w for w in others if rng.random() < 0.3]
    changed = [restated(rng, requirements, wish) for wish in named]
    added = [a_reading(rng, requirements, f"added {n}") for n in range(rng.choice([0, 0, 1, 2]))]
    if rng.random() < 0.25:
        wrong = rng.choice(["absent id", "twice", "both", "no party"])
        call = (list(added), list(changed), list(withdrawn))
        if wrong == "absent id":
            call[2].append(f"w{trip.wishes_read + 7}")
        elif wrong == "twice" and in_force:
            call[2].extend([in_force[0].id, in_force[0].id])
        elif wrong == "both" and changed:
            call[2].append(changed[0].id)
        else:
            call[0].append(
                a_reading(rng, requirements, "nobody's").model_copy(update={"asked_by": []})
            )
        before = trip.model_dump()
        with pytest.raises(Refused):
            trip.merge_wishes(*call)
        assert trip.model_dump() == before and trip.merge_due
        steps.append(f"merge refused ({wrong})")
    trip.merge_wishes(added, changed, withdrawn)
    steps.append(f"merge: {len(added)} added, {len(changed)} changed, withdrawn {withdrawn}")


def proposed(trip: Trip) -> None:
    """A proposal of one option on the revision in force."""
    alternative = stayed(d(10), d(13), [100])
    picks = [
        Pick(item=n, offered=alternative.offered, fare=alternative.fares[0])
        for n in _items_of(trip.requirements)
    ]
    option = TripItinerary(
        rank=1,
        label="an option",
        rationale="planned",
        picks=picks,
        total=usd(100),
        gives_up=[],
        broken_limits=[],
    )
    trip.proposals.append(
        Proposal(
            requirements_revision=trip.requirements_revision,
            proposed_at=NOW,
            plans=[],
            options=[option],
            codes=[[f"{n}-01a" for n in _items_of(trip.requirements)]],
            suggestions=[],
        )
    )


def ids(trip: Trip) -> set[str]:
    return {wish.id for revision in trip.revisions for wish in revision.wishes}


def check(trip: Trip, read_before: int, ids_before: set[str]) -> None:
    """The invariants of the ids and of the wishes in force, after one step."""
    for revision in trip.revisions:
        held = [wish.id for wish in revision.wishes]
        assert len(held) == len(set(held)), held
        for id in held:
            assert re.fullmatch(r"w[1-9][0-9]*", id), id
            assert int(id[1:]) <= trip.wishes_read, (id, trip.wishes_read)
    generated = sorted(int(id[1:]) for id in ids(trip) - ids_before)
    assert generated == list(range(read_before + 1, trip.wishes_read + 1)), generated
    parties, items = set(_parties_of(trip.requirements)), set(_items_of(trip.requirements))
    for wish in trip.revision.wishes:
        assert wish.asked_by and set(wish.asked_by) <= parties, wish
        if wish.applies_to.kind == "items":
            assert wish.applies_to.items and set(wish.applies_to.items) <= items, wish


def run(rng: random.Random, steps: list) -> None:
    requirements = first_requirements(rng)
    trip = Trip(trip_id=1)
    count = rng.choice([0, 1, 2, 3, 4])
    words = "; ".join(f"wish {n}" for n in range(count)) or rng.choice(["", "we are easy"])
    assert trip.open(requested(requirements, preferences=words)) is None
    if trip.scoping_due:
        if rng.random() < 0.15:
            trip.scope_unanswered()
            steps.append("scope unanswered")
        else:
            trip.scope_wishes([a_reading(rng, requirements, f"wish {n}") for n in range(count)])
            steps.append(f"scope of {count}")
    check(trip, 0, set())
    for _ in range(rng.randint(3, 9)):
        read_before, ids_before = trip.wishes_read, ids(trip)
        step = rng.choice(["change", "change", "change", "propose", "approve"])
        if step == "change":
            in_force = [wish.id for wish in trip.revision.wishes]
            withdrawn = [id for id in in_force if rng.random() < 0.2]
            if rng.random() < 0.05:
                withdrawn.append(f"w{trip.wishes_read + 3}")
            try:
                new = revised(rng, trip) if rng.random() < 0.8 else trip.requirements
            except ValidationError:
                steps.append("no change composed: the contract refuses its requirements")
                continue
            writers = sorted(set(_parties_of(trip.requirements)) | set(_parties_of(new)))
            writer = rng.choice([None, None, *writers])
            said = rng.choice(["", "", "   ", f"new words {len(trip.revisions)}"])
            before = trip.model_dump()
            refusal = trip.change(
                change_requested(
                    trip, new, preferences=said, withdrawn=withdrawn, written_by=writer
                )
            )
            if refusal is not None:
                assert trip.model_dump() == before
                steps.append(f"change refused: {refusal.reason}")
                continue
            steps.append(f"change accepted, the merge {'due' if trip.merge_due else 'not due'}")
            if trip.merge_due:
                merged(rng, trip, steps)
            assert trip.changed().wishes == trip.revision.wishes
        elif step == "propose":
            proposed(trip)
            steps.append(f"proposal {len(trip.proposals)} on revision {trip.requirements_revision}")
        elif step == "approve" and trip.proposals:
            number = rng.randint(1, len(trip.proposals))
            answer = trip.approve(selected(trip, number), ids=request_ids)
            steps.append(f"approve {number}: {type(answer[0]).__name__}")
        check(trip, read_before, ids_before)


def test_no_id_is_generated_twice_and_every_wish_in_force_names_parties_and_items_in_force():
    accepted = 0
    for seed in range(SEQUENCES):
        steps: list = []
        try:
            run(random.Random(seed), steps)
        except AssertionError as error:
            raise AssertionError(f"seed {seed}, after {steps}: {error}") from error
        accepted += sum(step.startswith("change accepted") for step in steps)
    assert accepted > SEQUENCES  # most generated changes pass the checks of a request
