"""The trip reference and the proposal reference: a trip's id as people read and type it.

Inside the system a trip is its `trip_id`, an integer: in event data, as the ordering key,
in the store, and in the logs. A person is shown the trip reference, six characters such as
`4SZLCW`, and a proposal of that trip as `4SZLCW-2`, the trip reference, a dash, and the
proposal's number within the trip.

The reference is generated from the id by a fixed scramble, one-to-one in both directions,
so it needs no stored field, no query, and no check for a clash, and a request delivered
twice cannot produce two references. Consecutive ids give references that do not look
like a sequence. A reference identifies a trip and never authorizes anyone: whoever has
this module can compute it from the id.
"""

# Thirty-two characters, so each one carries five bits: no I, O, 0, or 1, which people
# misread, and no dash, which the proposal reference keeps for itself.
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
LENGTH = 6
BITS = 5 * LENGTH
LARGEST_TRIP_ID = (1 << BITS) - 1  # 1,073,741,823

# Multiplying by an odd number is one-to-one modulo a power of two, and so is folding the
# high half of a number onto its low half. Two rounds of both spread neighbouring ids apart.
_FIRST, _SECOND = 0x2C9277B5, 0x1B873593
_FIRST_UNDONE, _SECOND_UNDONE = pow(_FIRST, -1, 1 << BITS), pow(_SECOND, -1, 1 << BITS)


def trip_reference(trip_id: int) -> str:
    """The reference of a trip, such as `4SZLCW` for trip 1."""
    if not 1 <= trip_id <= LARGEST_TRIP_ID:
        raise ValueError(f"a trip id is between 1 and {LARGEST_TRIP_ID:,}, not {trip_id}")
    n = (trip_id * _FIRST) & LARGEST_TRIP_ID
    n ^= n >> 15
    n = (n * _SECOND) & LARGEST_TRIP_ID
    n ^= n >> 15
    return "".join(ALPHABET[(n >> shift) & 31] for shift in range(BITS - 5, -1, -5))


def trip_id_of(text: str) -> int | None:
    """The trip id behind a reference, or None for a string that is no reference.

    A person typed it, so case and surrounding spaces are forgiven and nothing else is.
    """
    reference = text.strip().upper()
    if len(reference) != LENGTH or any(character not in ALPHABET for character in reference):
        return None
    n = 0
    for character in reference:
        n = (n << 5) | ALPHABET.index(character)
    n ^= n >> 15  # the fold undoes itself
    n = (n * _SECOND_UNDONE) & LARGEST_TRIP_ID
    n ^= n >> 15
    trip_id = (n * _FIRST_UNDONE) & LARGEST_TRIP_ID
    return trip_id or None  # no trip has the id 0


def proposal_reference(trip_id: int, number: int) -> str:
    """The reference of a trip's proposal number `number`, such as `4SZLCW-2`."""
    if number < 1:
        raise ValueError(f"a trip's proposals are numbered from 1, not {number}")
    return f"{trip_reference(trip_id)}-{number}"


def proposal_of(text: str) -> tuple[int, int] | None:
    """The trip id and the proposal's number behind a proposal reference, or None."""
    reference, dash, number = text.strip().partition("-")
    trip_id = trip_id_of(reference)
    if (
        trip_id is None
        or not dash
        or not number.isascii()
        or not number.isdigit()
        or int(number) < 1
    ):
        return None
    return trip_id, int(number)
