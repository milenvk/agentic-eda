"""The segments of a text: one of up to 160 characters, or several, split between words, each
prefixed `k/N ` and holding 160 characters at most with its prefix."""

import re

import pytest
from sms_channel.segments import SEGMENT, segments


def joined(split: list[str]) -> list[str]:
    """The words of the segments, their prefixes left out."""
    return [word for each in split for word in each.split(" ", 1)[1].split()]


@pytest.mark.parametrize("length", [1, 159, 160])
def test_a_text_of_up_to_160_characters_is_one_segment_with_no_prefix(length):
    assert segments("a" * length) == ["a" * length]


def test_the_spaces_around_a_text_fill_no_segment():
    assert segments("  " + "a" * 158 + "\n\n") == ["a" * 158]


def test_a_text_of_161_characters_is_two_segments_split_between_words():
    text = "a" * 100 + " " + "b" * 60
    assert len(text) == 161
    assert segments(text) == ["1/2 " + "a" * 100, "2/2 " + "b" * 60]


def test_a_segment_is_filled_to_160_characters_with_its_prefix_and_no_further():
    """The first segment's words and prefix hold exactly 160 characters; with a word one
    character longer, that word opens the second segment."""
    fits = "a" * 100 + " " + "b" * 55
    assert segments(f"{fits} cccc") == [f"1/2 {fits}", "2/2 cccc"]
    assert len(f"1/2 {fits}") == SEGMENT == 160
    assert segments(f"{fits}b cccc") == ["1/2 " + "a" * 100, "2/2 " + "b" * 56 + " cccc"]


def test_a_word_longer_than_a_segment_is_cut_where_the_segment_is_full():
    first, second = segments("a" * 200)
    assert first == "1/2 " + "a" * 156
    assert second == "2/2 " + "a" * 44


def test_the_line_breaks_within_a_segment_stand():
    text = "Option 1: 1,490.00 USD.\n" + "word " * 40 + "word\nOption 2."
    assert segments(text)[0].startswith("1/2 Option 1: 1,490.00 USD.\nword")
    assert segments(text)[-1].endswith("word\nOption 2.")


@pytest.mark.parametrize("words", [40, 300, 312, 320, 400, 3100, 3300])
def test_no_word_is_lost_and_every_segment_is_numbered_and_within_the_limit(words):
    """Among the lengths, those where the count of segments gains a digit, which takes one more
    character of each prefix."""
    text = " ".join(f"w{n:03d}" for n in range(words))
    split = segments(text)
    count = len(split)
    assert [re.match(r"(\d+)/(\d+) ", each).groups() for each in split] == [
        (str(k), str(count)) for k in range(1, count + 1)
    ]
    assert max(map(len, split)) <= SEGMENT
    assert joined(split) == text.split()
