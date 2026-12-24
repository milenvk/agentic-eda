"""A wish given up by an option of the evaluation's cases, stated once as the wish and the
parties it is not met for, and written in the shape declared by the contract's
`TripItinerary.gives_up`: words, or entries of fields. The second shape is read here from a
stand-in contract."""

import front_desk_cases
import pytest
from front_desk_cases import (
    ANNA_AND_DAVID,
    CASES,
    FIXTURES,
    NotMet,
    Selection,
    TripItinerary,
    by_id,
    given_up,
    wish,
)
from pydantic import BaseModel, Field
from travel_agency.events.booking import Wish

ANNA, DAVID = ANNA_AND_DAVID
VIEW = wish("w1", "a room facing the sea", (1, 2), (2,))


class NamedParty(BaseModel):
    party: int
    name: str


class GivenUp(BaseModel):
    wish: Wish
    parties: list[NamedParty] = Field(min_length=1)


class ItineraryOfEntries(TripItinerary):
    """The contract with an option's wishes given up as entries of fields."""

    gives_up: list[GivenUp]


class ItineraryOfWords(BaseModel):
    gives_up: list[str]


class ItineraryOfNumbers(BaseModel):
    gives_up: list[int]


def options_giving_up(fixture) -> list[TripItinerary]:
    return [o for each in fixture.proposals for o in each.options if o.gives_up]


def test_words_are_the_wishs_own_and_name_the_parties_where_they_are_fewer_than_it_has():
    assert given_up(ItineraryOfWords, [NotMet(VIEW, ANNA_AND_DAVID)]) == ["a room facing the sea"]
    assert given_up(ItineraryOfWords, [NotMet(VIEW, (DAVID,))]) == [
        "a room facing the sea, for David"
    ]


def test_entries_hold_the_wish_and_each_party_with_its_name():
    (entry,) = given_up(ItineraryOfEntries, [NotMet(VIEW, (DAVID,))])

    assert isinstance(entry, GivenUp)
    assert entry.wish == VIEW
    assert [(each.party, each.name) for each in entry.parties] == [(2, "David")]


def test_a_shape_of_the_contract_that_is_neither_is_refused():
    with pytest.raises(TypeError, match="gives_up"):
        given_up(ItineraryOfNumbers, [NotMet(VIEW, (DAVID,))])


@pytest.mark.parametrize(
    "parties", [(), (DAVID, DAVID), (DAVID.model_copy(update={"party": 3}),)]
)
def test_a_wish_is_not_met_for_one_or_more_of_the_parties_asking_it(parties):
    with pytest.raises(ValueError, match="w1"):
        NotMet(VIEW, parties)


def test_every_fixture_giving_up_a_wish_is_built_in_the_shape_of_the_contract(monkeypatch):
    """The builders of the fixtures run again on the stand-in contract: each entry names a wish
    of its trip in force and parties of the trip asking it, from the words and the parties
    stating it in words today."""
    today = {name: f for name, f in FIXTURES.items() if options_giving_up(f)}
    assert set(today) == {"lisbon_proposed", "madrid_suggestions", "palma_sea_rooms"}
    monkeypatch.setattr(front_desk_cases, "TripItinerary", ItineraryOfEntries)

    for name, before in today.items():
        fixture = getattr(front_desk_cases, f"_{name}")()
        names = {party.party: party.name for party in fixture.requirements.parties}
        for was, now in zip(options_giving_up(before), options_giving_up(fixture), strict=True):
            for words, entry in zip(was.gives_up, now.gives_up, strict=True):
                assert entry.wish in fixture.wishes and words.startswith(entry.wish.words)
                assert {each.party for each in entry.parties} <= set(entry.wish.asked_by)
                assert all(names[each.party] == each.name for each in entry.parties)
        assert "asked_by" in str(fixture.read()["proposals"]) and fixture.wishes == before.wishes


def test_the_words_of_the_earlier_fixtures_stand_as_they_were():
    words = {
        name: [o.gives_up for each in FIXTURES[name].proposals for o in each.options]
        for name in ("lisbon_proposed", "madrid_suggestions")
    }
    assert words == {
        "lisbon_proposed": [[], ["a quiet room"], []],
        "madrid_suggestions": [["a hotel with a garden"], ["a hotel with a garden"]],
    }


def test_the_right_answer_of_d9_rests_on_the_parties_of_an_entry_alone(monkeypatch):
    """D9's customer names the option by who has a wish asked by both parties. Every option
    gives up that one wish, for both parties, for Anna alone and for David alone, so the
    options differ in it by the entries' parties and by nothing else; and no label, rationale
    or hotel says a word of it."""
    monkeypatch.setattr(front_desk_cases, "TripItinerary", ItineraryOfEntries)
    case = by_id("D9")
    fixture = front_desk_cases._palma_sea_rooms()
    (asked,) = fixture.wishes
    (proposed,) = fixture.proposals
    missing = {
        option.rank: [party.name for party in option.gives_up[0].parties]
        for option in proposed.options
    }

    assert case.trips == ["palma_sea_rooms"] and asked.asked_by == [1, 2]
    assert missing == {1: ["Anna", "David"], 2: ["Anna"], 3: ["David"]}
    assert all(len(o.gives_up) == 1 and o.gives_up[0].wish == asked for o in proposed.options)
    assert case.selection_after == Selection(trip="palma_sea_rooms", proposal=1, rank=2)
    assert "option 2" not in case.last.text.lower() and "second" not in case.last.text.lower()
    for option in proposed.options:
        hotels = [p.offered.hotel for p in option.picks if p.offered.kind == "stay"]
        assert not any(
            word in text.lower()
            for text in (option.label, option.rationale, *hotels)
            for word in ("sea", "view", "anna", "david")
        )


def test_d9_is_the_one_case_with_an_entry_of_fewer_parties_than_its_wish(monkeypatch):
    monkeypatch.setattr(front_desk_cases, "TripItinerary", ItineraryOfEntries)
    fewer = {
        name
        for name in ("lisbon_proposed", "madrid_suggestions", "palma_sea_rooms")
        for option in options_giving_up(getattr(front_desk_cases, f"_{name}")())
        for entry in option.gives_up
        if {each.party for each in entry.parties} < set(entry.wish.asked_by)
    }
    held = {
        case.id
        for case in CASES
        if fewer & {*case.trips, *(s.trip for s in case.steps if s.step == "told")}
    }
    assert held == {"D9"}
