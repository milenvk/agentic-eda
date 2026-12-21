"""The wishes of a plan request, rendered by the Planner's own template (`item_wishes`): those
judged on the item first, then those judged across the whole, each list in the request's order,
each wish carrying its strength label when it is a must or a nice to have."""

import pytest

from planner.prompts import item_wishes, text
from travel_agency.events.planning import Wish


def wishes(applying: list[str], across: list[str], strength: str = "important") -> list[Wish]:
    """The request's wishes: those judged on the item, then those judged across the whole."""
    return [
        *(Wish(words=words, strength=strength, judged="item") for words in applying),
        *(Wish(words=words, strength=strength, judged="whole") for words in across),
    ]


def paragraphs() -> tuple[str, str, str, str, str]:
    heading, none_applies, across_heading, must, nice = text("item_wishes").strip().split("\n\n")
    return heading, none_applies, across_heading, must, nice


# Twenty combinations of wishes judged on the item and across the whole, from recorded plan
# requests of Booking's evaluation.
ORDINARY = [
    ([], []),
    ([], ["Keep the total as low as possible."]),
    (
        [],
        [
            "A five-star hotel in one city, not both: whichever city works out cheaper.",
            "In the other city something simple and walkable.",
            "Please do not go over 5,500 all in.",
        ],
    ),
    (["Anna flies nonstop only, on every flight she takes, the shared one included."], []),
    (
        ["The Madrid hotel must be cancellable without penalty."],
        ["Keep the total as low as possible."],
    ),
    (
        ["No flights for Anna that land in the middle of the night."],
        [
            "A five-star hotel in one city, not both: whichever city works out cheaper.",
            "In the other city something simple and walkable.",
            "Please do not go over 5,500 all in.",
        ],
    ),
    (
        [
            "We are light sleepers and want a quiet hotel in Madrid.",
            "Both hotels must be cancellable without penalty and every flight changeable without a fee.",
        ],
        [],
    ),
    (
        ["No flight before 10 in the morning for David.", "Nonstop flights for Anna."],
        ["Otherwise keep it as cheap as you can."],
    ),
    (
        [
            "No flights for Anna that land in the middle of the night.",
            "Not the early flight to Lisbon on the 13th.",
        ],
        [
            "A five-star hotel in one city, not both: whichever city works out cheaper.",
            "In the other city something simple and walkable.",
            "Please do not go over 5,500 all in.",
        ],
    ),
    (
        [
            "Anna has to fly back into the same airport she leaves from.",
            "Both of us need to have landed in Madrid by 6 pm on the 10th.",
            "Nonstop flights for Anna.",
        ],
        ["Otherwise keep it as cheap as you can."],
    ),
    (
        [],
        [
            "What matters most to us is the shortest total time spent travelling. Price comes second."
        ],
    ),
    ([], ["We will not pay more than 2,800 dollars in total."]),
    (["David wants the cheapest option for his own ticket."], []),
    (["In Madrid we want to be in the middle of things, close to tapas bars."], []),
    (["We want a quiet hotel in Lisbon."], []),
    (["David wants to fly home nonstop at the end of the trip."], []),
    (
        [
            "Both hotels must be cancellable without penalty and every flight changeable without a fee."
        ],
        [],
    ),
    (
        [
            "Anna and David want to meet in Madrid: both should land there on 10 May between 6 am and noon."
        ],
        [],
    ),
    (["In Madrid we want a hotel in a quiet area, away from bars and nightlife."], []),
    (
        [
            "Our plans may change. We want to be able to cancel both hotels without any penalty, and to change every flight without a change fee."
        ],
        [],
    ),
]


@pytest.mark.parametrize("applying, across", ORDINARY)
def test_wishes_of_ordinary_strength_render_from_the_templates_paragraphs(applying, across):
    heading, none_applies, across_heading, _, _ = paragraphs()
    numbered = lambda items: "\n".join(f"  {n}. {w}" for n, w in enumerate(items, 1))
    first = heading.format(applying=numbered(applying)) if applying else none_applies
    expected = f"{first}\n\n{across_heading.format(across=numbered(across))}" if across else first
    assert item_wishes(wishes(applying, across)) == expected


def test_the_wishes_are_listed_by_where_they_are_judged_each_list_in_the_requests_order():
    heading, _, across_heading, _, _ = paragraphs()
    mixed = [
        Wish(words="under 2,000 overall", strength="important", judged="whole"),
        Wish(words="a nonstop flight", strength="important", judged="item"),
        Wish(words="landing together", strength="important", judged="whole"),
    ]
    assert item_wishes(mixed) == (
        f"{heading.format(applying='  1. a nonstop flight')}\n\n"
        f"{across_heading.format(across='  1. under 2,000 overall\n  2. landing together')}"
    )


def test_a_must_and_a_nice_to_have_carry_their_labels_after_their_words():
    heading, _, across_heading, must, nice = paragraphs()
    composed = item_wishes(
        [
            Wish(words="a nonstop flight", strength="must", judged="item"),
            Wish(words="an aisle seat", strength="important", judged="item"),
            Wish(words="under 2,000 overall", strength="must", judged="whole"),
            Wish(words="landing together", strength="nice to have", judged="whole"),
        ]
    )
    applying_lines = f"  1. {must.format(wish='a nonstop flight')}\n  2. an aisle seat"
    across_lines = (
        f"  1. {must.format(wish='under 2,000 overall')}\n"
        f"  2. {nice.format(wish='landing together')}"
    )
    assert composed == (
        f"{heading.format(applying=applying_lines)}\n\n"
        f"{across_heading.format(across=across_lines)}"
    )
    assert item_wishes([Wish(words="a view", strength="nice to have", judged="item")]) == (
        heading.format(applying=f"  1. {nice.format(wish='a view')}")
    )


def test_a_wish_of_a_strength_with_no_label_raises():
    unknown = Wish.model_construct(words="a view", strength="essential", judged="whole")
    with pytest.raises(KeyError, match="essential"):
        item_wishes([unknown])


def test_the_template_is_in_the_planners_package_with_its_five_paragraphs_and_slots():
    found = text("item_wishes").strip().split("\n\n")
    assert len(found) == 5
    heading, none_applies, across_heading, must, nice = found
    assert "{applying}" in heading and "{" not in none_applies and "{across}" in across_heading
    assert must.startswith("{wish}") and must != "{wish}"
    assert nice.startswith("{wish}") and nice != "{wish}" and nice != must
