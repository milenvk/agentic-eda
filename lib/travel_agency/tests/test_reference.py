"""The trip reference: one-to-one with the trip's id, in both directions."""

import pytest

from travel_agency.reference import (
    ALPHABET,
    LARGEST_TRIP_ID,
    proposal_of,
    proposal_reference,
    trip_id_of,
    trip_reference,
)


def test_the_first_five_trips_have_the_references_the_design_walks_through():
    assert [trip_reference(trip_id) for trip_id in range(1, 6)] == [
        "4SZLCW", "SGS8YK", "QF5EL2", "QFREML", "GKVL2S",
    ]  # fmt: skip


def test_a_reference_is_six_characters_of_the_alphabet():
    for trip_id in (1, 2, 1000, 123_456_789, LARGEST_TRIP_ID):
        reference = trip_reference(trip_id)
        assert len(reference) == 6 and set(reference) <= set(ALPHABET)


def test_every_reference_turns_back_into_its_id_and_no_two_ids_share_one():
    ids = [*range(1, 20_001), *range(LARGEST_TRIP_ID - 2_000, LARGEST_TRIP_ID + 1)]
    references = [trip_reference(trip_id) for trip_id in ids]
    assert len(set(references)) == len(ids)
    assert [trip_id_of(reference) for reference in references] == ids


@pytest.mark.parametrize("trip_id", [0, -1, LARGEST_TRIP_ID + 1, 1_796_305_800_000_000_000])
def test_an_id_outside_the_range_is_refused(trip_id):
    """A larger id would share a reference with a smaller one, silently."""
    with pytest.raises(ValueError, match="between 1 and"):
        trip_reference(trip_id)


def test_a_reference_is_read_as_a_person_types_it():
    assert trip_id_of(" 4szlcw ") == 1


@pytest.mark.parametrize("text", ["", "4SZLC", "4SZLCWW", "4SZLC0", "4SZLCI", "4SZL-W", "trip 1", "AAAAAA", "43"])  # fmt: skip
def test_a_string_that_is_no_reference_is_no_trip(text):
    assert trip_id_of(text) is None


def test_a_proposal_reference_is_the_trip_reference_a_dash_and_the_number():
    assert proposal_reference(1, 2) == "4SZLCW-2"
    assert proposal_of("4SZLCW-2") == (1, 2) and proposal_of(" 4szlcw-12 ") == (1, 12)
    with pytest.raises(ValueError, match="numbered from 1"):
        proposal_reference(1, 0)


@pytest.mark.parametrize("text", ["4SZLCW", "4SZLCW-", "4SZLCW-0", "4SZLCW-two", "4SZLCW-2-1", "-2", "AAAAAA-1", "4SZLCW-²"])  # fmt: skip
def test_a_string_that_is_no_proposal_reference_is_no_proposal(text):
    assert proposal_of(text) is None
