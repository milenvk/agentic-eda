"""The mock handset's script, run in V8 (`mini-racer`) on a stand-in for the browser
(`handset.js`): the script served, whole. The test answers each fetch and lets the time pass."""

import json
from pathlib import Path

import pytest
from py_mini_racer import MiniRacer
from sms_channel import page

BROWSER = (Path(__file__).parent / "handset.js").read_text()
SCRIPT = page.PAGE.split("<script>")[1].split("</script>")[0]
ANNA = "+14155550101"
ENTRIES = {
    "messages": [
        {"seq": 1, "kind": "customer", "segments": ["Two weeks in <b>Lisbon</b>."]},
        {"seq": 3, "kind": "agent", "sender": "Travel Agency front desk",
         "segments": ["1/2 Noted.", "2/2 More."]},
        {"seq": 4, "kind": "record", "sender": "Travel Agency records", "segments": ["Open."]},
    ]
}  # fmt: skip


class Handset:
    """The page open in the stand-in, at an address holding `search`."""

    def __init__(self, search: str = "") -> None:
        self._v8 = MiniRacer()
        self._v8.eval(BROWSER)
        self._v8.eval(f"location.search = {json.dumps(search)}")
        self._v8.eval(SCRIPT)

    def __getattr__(self, name: str):
        """Each function of the stand-in, called with values passed as JSON."""

        def called(*values):
            self._v8.eval(f"{name}({', '.join(map(json.dumps, values))}); undefined")

        return called

    @property
    def seen(self) -> dict:
        return json.loads(self._v8.eval("seen()"))


def test_the_page_shows_each_segment_in_a_bubble_of_its_own_under_its_sender():
    handset = Handset()
    assert handset.seen["asked"] == [{"url": "/phones/%2B14155550101/messages", "body": None}]

    handset.answered(200, ENTRIES)

    assert handset.seen["phone"] == ANNA
    assert handset.seen["bubbles"] == [
        ["customer", "Two weeks in <b>Lisbon</b>."],
        ["agency", "Travel Agency front desk", "1/2 Noted."],
        ["agency", "Travel Agency front desk", "2/2 More."],
        ["agency", "Travel Agency records", "Open."],
    ]


def test_the_page_reads_the_texts_again_every_two_seconds_and_after_a_failure_too():
    handset = Handset()
    handset.answered(200, ENTRIES)
    assert handset.seen["timers"] == [2000]
    handset.waited()
    handset.unreachable()
    assert handset.seen["timers"] == [2000]
    assert len(handset.seen["bubbles"]) == 4  # the texts shown stand
    assert handset.seen["logged"] == ["the server cannot be reached"]
    handset.waited()
    handset.answered(200, {"messages": ENTRIES["messages"][:1]})
    assert len(handset.seen["bubbles"]) == 1


def test_a_text_typed_is_posted_as_a_gateway_posts_it_and_the_box_is_emptied():
    handset = Handset("?phone=%2B14155550102")
    handset.answered(200, {"messages": []})
    handset.typed("Make it five nights.")

    (posted,) = handset.seen["asked"]
    body = json.loads(posted["body"])
    assert posted["url"] == "/webhooks/sms"
    assert body.pop("message_id")
    assert body == {"from_phone": "+14155550102", "text": "Make it five nights."}

    handset.answered(200, {"accepted": True})
    assert (handset.seen["box"], handset.seen["status"]) == ("", "")


def test_the_reply_to_a_number_of_no_customer_is_shown():
    handset = Handset("?phone=%2B14155550199")
    handset.answered(404, {"detail": "no customer holds this phone number"})
    handset.typed("Hello?")
    handset.answered(200, {"accepted": False, "reply": "For registered customers only."})
    assert handset.seen["status"] == "For registered customers only."


@pytest.mark.parametrize(
    "search, status, line",
    [
        ("?phone=%2B14155550199", 404, "No customer holds this phone number."),
        (
            "?phone=+14155550102",
            422,
            "This is not a phone number: write its + as %2B in the address.",
        ),
    ],
    ids=["a number of no customer", "a plus not encoded"],
)
def test_the_page_says_on_a_line_of_its_own_why_it_reads_no_texts(search, status, line):
    """The line stands apart from the webhook's reply, so a later reading leaves the reply, and
    it goes once the texts are read."""
    handset = Handset(search)
    assert handset.seen["unread"] == ""
    handset.answered(status, {"detail": "refused"})
    assert (handset.seen["unread"], handset.seen["status"]) == (line, "")
    assert handset.seen["timers"] == [2000]

    handset.waited()
    handset.answered(200, ENTRIES)
    assert handset.seen["unread"] == ""


@pytest.mark.parametrize("fails", ["refused", "unreachable"])
def test_a_text_not_taken_stays_in_the_box(fails):
    handset = Handset()
    handset.answered(200, {"messages": []})
    handset.typed("Hello?")
    if fails == "refused":
        handset.answered(422, {"detail": []})
    else:
        handset.unreachable()
    assert handset.seen["box"] == "Hello?"
    assert handset.seen["status"] == "The text is not sent, and it stays in the box."
