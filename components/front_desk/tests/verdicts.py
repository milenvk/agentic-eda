"""A verdict of the model judge written by hand, for the tests reading count 2's part (c) with
fixed answers: no model is asked."""

from judged import final, item_sha256, items_of


def joined(record: dict, script, **answer: str) -> dict:
    """The record with a verdict joined to its one `request_words` item (`judged.final`): each
    unit answered with its clean value (every wish due as said, no wish in force restated, no
    piece and no extra words), but those given by their keys."""
    (item,) = items_of(record, script)
    lists = item["lists"]
    settled = {
        **{f"wish_due_{each['key']}": "as_said" for each in lists["wishes_due"]},
        **{f"in_force_{each['key']}": "not_restated" for each in lists["wishes_in_force"]},
        **{f"piece_{each['key']}": "absent" for each in lists["pieces"]},
        "extra_words": "none",
        **answer,
    }
    verdict = {
        "item_id": item["item_id"],
        "rubric": "request_words",
        "item_sha256": item_sha256(item),
        "request_sha256": "a" * 64,
        "development": False,
        "at": "2026-12-21T00:00:00+00:00",
        "votes_asked": 3,
        "votes": [],
        "settled": settled,
        "unanimous": True,
    }
    return final(record, script, {verdict["item_sha256"]: verdict})
