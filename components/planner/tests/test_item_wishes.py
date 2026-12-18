"""The wishes of a plan request, rendered by the Planner's own template (`item_wishes`): the
same text for every request as Booking composed it up to the move, but for the one heading on
the wishes judged across the whole."""

import pytest

from planner.prompts import item_wishes, text
from travel_agency.events.planning import Wish


def wishes(applying: list[str], across: list[str], strength: str = "important") -> list[Wish]:
    """The request's wishes: those judged on the item, then those judged across the whole."""
    return [
        *(Wish(words=words, strength=strength, judged="item") for words in applying),
        *(Wish(words=words, strength=strength, judged="whole") for words in across),
    ]


# Twenty texts of plan requests recorded by Booking's evaluation, by case, revision and item:
# the words of the wishes judged on the item, those of the wishes judged across the whole, and
# the text composed for them by the tree at commit 06aff02, its one heading on the wishes judged
# across the whole reworded since.
ORDINARY = [
    (  # base-1, revision 1, item 4
        [],
        [],
        "No wish of the parties applies to this item.",
    ),
    (  # base-12, revision 1, item 1
        [],
        ["Keep the total as low as possible."],
        (
            "No wish of the parties applies to this item.\n"
            "\n"
            "The parties' wishes that are judged across several items together, not on this item alone:\n"
            "  1. Keep the total as low as possible."
        ),
    ),
    (  # hard-23, revision 1, item 4
        [],
        [
            "A five-star hotel in one city, not both: whichever city works out cheaper.",
            "In the other city something simple and walkable.",
            "Please do not go over 5,500 all in.",
        ],
        (
            "No wish of the parties applies to this item.\n"
            "\n"
            "The parties' wishes that are judged across several items together, not on this item alone:\n"
            "  1. A five-star hotel in one city, not both: whichever city works out cheaper.\n"
            "  2. In the other city something simple and walkable.\n"
            "  3. Please do not go over 5,500 all in."
        ),
    ),
    (  # base-1, revision 1, item 1
        ["Anna flies nonstop only, on every flight she takes, the shared one included."],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. Anna flies nonstop only, on every flight she takes, the shared one included."
        ),
    ),
    (  # base-12, revision 1, item 4
        ["The Madrid hotel must be cancellable without penalty."],
        ["Keep the total as low as possible."],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. The Madrid hotel must be cancellable without penalty.\n"
            "\n"
            "The parties' wishes that are judged across several items together, not on this item alone:\n"
            "  1. Keep the total as low as possible."
        ),
    ),
    (  # hard-23, revision 1, item 1
        ["No flights for Anna that land in the middle of the night."],
        [
            "A five-star hotel in one city, not both: whichever city works out cheaper.",
            "In the other city something simple and walkable.",
            "Please do not go over 5,500 all in.",
        ],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. No flights for Anna that land in the middle of the night.\n"
            "\n"
            "The parties' wishes that are judged across several items together, not on this item alone:\n"
            "  1. A five-star hotel in one city, not both: whichever city works out cheaper.\n"
            "  2. In the other city something simple and walkable.\n"
            "  3. Please do not go over 5,500 all in."
        ),
    ),
    (  # base-13, revision 1, item 4
        [
            "We are light sleepers and want a quiet hotel in Madrid.",
            "Both hotels must be cancellable without penalty and every flight changeable without a fee.",
        ],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. We are light sleepers and want a quiet hotel in Madrid.\n"
            "  2. Both hotels must be cancellable without penalty and every flight changeable without a fee."
        ),
    ),
    (  # hard-21, revision 1, item 3
        ["No flight before 10 in the morning for David.", "Nonstop flights for Anna."],
        ["Otherwise keep it as cheap as you can."],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. No flight before 10 in the morning for David.\n"
            "  2. Nonstop flights for Anna.\n"
            "\n"
            "The parties' wishes that are judged across several items together, not on this item alone:\n"
            "  1. Otherwise keep it as cheap as you can."
        ),
    ),
    (  # hard-23, revision 1, item 3
        [
            "No flights for Anna that land in the middle of the night.",
            "Not the early flight to Lisbon on the 13th.",
        ],
        [
            "A five-star hotel in one city, not both: whichever city works out cheaper.",
            "In the other city something simple and walkable.",
            "Please do not go over 5,500 all in.",
        ],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. No flights for Anna that land in the middle of the night.\n"
            "  2. Not the early flight to Lisbon on the 13th.\n"
            "\n"
            "The parties' wishes that are judged across several items together, not on this item alone:\n"
            "  1. A five-star hotel in one city, not both: whichever city works out cheaper.\n"
            "  2. In the other city something simple and walkable.\n"
            "  3. Please do not go over 5,500 all in."
        ),
    ),
    (  # hard-21, revision 1, item 1
        [
            "Anna has to fly back into the same airport she leaves from.",
            "Both of us need to have landed in Madrid by 6 pm on the 10th.",
            "Nonstop flights for Anna.",
        ],
        ["Otherwise keep it as cheap as you can."],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. Anna has to fly back into the same airport she leaves from.\n"
            "  2. Both of us need to have landed in Madrid by 6 pm on the 10th.\n"
            "  3. Nonstop flights for Anna.\n"
            "\n"
            "The parties' wishes that are judged across several items together, not on this item alone:\n"
            "  1. Otherwise keep it as cheap as you can."
        ),
    ),
    (  # base-6, revision 1, item 1
        [],
        [
            "What matters most to us is the shortest total time spent travelling. Price comes second."
        ],
        (
            "No wish of the parties applies to this item.\n"
            "\n"
            "The parties' wishes that are judged across several items together, not on this item alone:\n"
            "  1. What matters most to us is the shortest total time spent travelling. Price comes second."
        ),
    ),
    (  # hard-24, revision 1, item 5
        [],
        ["We will not pay more than 2,800 dollars in total."],
        (
            "No wish of the parties applies to this item.\n"
            "\n"
            "The parties' wishes that are judged across several items together, not on this item alone:\n"
            "  1. We will not pay more than 2,800 dollars in total."
        ),
    ),
    (  # base-1, revision 1, item 2
        ["David wants the cheapest option for his own ticket."],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. David wants the cheapest option for his own ticket."
        ),
    ),
    (  # base-10, revision 1, item 4
        ["In Madrid we want to be in the middle of things, close to tapas bars."],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. In Madrid we want to be in the middle of things, close to tapas bars."
        ),
    ),
    (  # base-10, revision 1, item 5
        ["We want a quiet hotel in Lisbon."],
        [],
        ("The parties' wishes that apply to this item:\n  1. We want a quiet hotel in Lisbon."),
    ),
    (  # base-11, revision 1, item 2
        ["David wants to fly home nonstop at the end of the trip."],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. David wants to fly home nonstop at the end of the trip."
        ),
    ),
    (  # base-13, revision 1, item 1
        [
            "Both hotels must be cancellable without penalty and every flight changeable without a fee."
        ],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. Both hotels must be cancellable without penalty and every flight changeable without a fee."
        ),
    ),
    (  # base-2, revision 1, item 1
        [
            "Anna and David want to meet in Madrid: both should land there on 10 May between 6 am and noon."
        ],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. Anna and David want to meet in Madrid: both should land there on 10 May between 6 am and noon."
        ),
    ),
    (  # base-3, revision 1, item 4
        ["In Madrid we want a hotel in a quiet area, away from bars and nightlife."],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. In Madrid we want a hotel in a quiet area, away from bars and nightlife."
        ),
    ),
    (  # base-4, revision 1, item 1
        [
            "Our plans may change. We want to be able to cancel both hotels without any penalty, and to change every flight without a change fee."
        ],
        [],
        (
            "The parties' wishes that apply to this item:\n"
            "  1. Our plans may change. We want to be able to cancel both hotels without any penalty, and to change every flight without a change fee."
        ),
    ),
]


@pytest.mark.parametrize("applying, across, composed", ORDINARY)
def test_the_text_of_wishes_of_ordinary_strength_is_byte_equal_to_the_text_of_06aff02_but_its_heading(
    applying, across, composed
):
    assert item_wishes(wishes(applying, across)) == composed


def test_the_wishes_are_listed_by_where_they_are_judged_each_list_in_the_requests_order():
    mixed = [
        Wish(words="under 2,000 overall", strength="important", judged="whole"),
        Wish(words="a nonstop flight", strength="important", judged="item"),
        Wish(words="landing together", strength="important", judged="whole"),
    ]
    assert item_wishes(mixed) == (
        "The parties' wishes that apply to this item:\n"
        "  1. a nonstop flight\n\n"
        "The parties' wishes that are judged across several items together, not on this item alone:\n"
        "  1. under 2,000 overall\n"
        "  2. landing together"
    )


def test_a_must_and_a_nice_to_have_carry_their_labels_after_their_words():
    composed = item_wishes(
        [
            Wish(words="a nonstop flight", strength="must", judged="item"),
            Wish(words="an aisle seat", strength="important", judged="item"),
            Wish(words="under 2,000 overall", strength="must", judged="whole"),
            Wish(words="landing together", strength="nice to have", judged="whole"),
        ]
    )
    assert composed == (
        "The parties' wishes that apply to this item:\n"
        "  1. a nonstop flight (a must)\n"
        "  2. an aisle seat\n\n"
        "The parties' wishes that are judged across several items together, not on this item alone:\n"
        "  1. under 2,000 overall (a must)\n"
        "  2. landing together (nice to have)"
    )
    assert item_wishes([Wish(words="a view", strength="nice to have", judged="item")]) == (
        "The parties' wishes that apply to this item:\n  1. a view (nice to have)"
    )


def test_a_wish_of_a_strength_with_no_label_raises():
    unknown = Wish.model_construct(words="a view", strength="essential", judged="whole")
    with pytest.raises(KeyError, match="essential"):
        item_wishes([unknown])


def test_the_template_is_in_the_planners_package_with_its_two_labels_after_a_wishs_words():
    labels = text("item_wishes").strip().split("\n\n")[3:]
    assert labels == ["{wish} (a must)", "{wish} (nice to have)"]
