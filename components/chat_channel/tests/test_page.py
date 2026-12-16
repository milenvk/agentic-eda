"""The chat page. Its script runs in V8 on a stand-in for the browser (`browser.py`), and frames
from the app's socket reach it through the socket's `onmessage`: the page places each entry by its
`seq`, chooses its element from its `kind` alone, gives each part of a record an element of its
own in the record's order, and writes one marker for each `sent` item, under the model's words,
from its own table. No text of an entry decides an element, and an allowlist over the script's
text holds every field it reads. The socket's life (opening, the loads, the retries, a message
typed) is asserted on the script's text."""

import json
import re
from typing import get_args

import pytest
from browser import Page, element
from chat_channel import app as served
from chat_channel import page
from sockets import frames_of
from travel_agency.events.customer import SENT_TO, Desk

SCRIPT = page.PAGE[page.PAGE.index("<script>") :]
REFERENCE = "QFREML"


def customer(seq: int, text: str) -> dict:
    return element("li", "customer", text, seq=str(seq))


def agent(seq: int, text: str, *markers: str) -> dict:
    """The front desk's element: the model's words, then one marker for each request sent."""
    shown = [element("p", "marker", words) for words in markers]
    return element("li", "agent", "", element("p", "words", text), *shown, seq=str(seq))


def record(seq: int, *parts: dict) -> dict:
    return element("li", "record", "", *parts, seq=str(seq))


def own(text: str) -> dict:
    """A part of a record in code's own words."""
    return element("p", "own", text)


def quoted(source: str, label: str, text: str) -> dict:
    """A part of a record quoted from a desk, under the page's label for its source."""
    return element(
        "blockquote",
        "quoted",
        "",
        element("cite", "source", label),
        element("p", "words", text),
        quotedFrom=source,
    )


async def test_each_kind_of_the_apps_frames_builds_its_own_element(opened, stored, relay):
    await stored.said(1, 1, "Two nights in Lisbon in May, please.")
    await stored.agent(
        1,
        2,
        "I have asked for the change of your trip.",
        {"desk": "booking_desk", "request": "trip_change", "reference": REFERENCE},
        {"desk": "destination_desk", "request": "ideas"},
    )
    parts = [
        {"text": "Proposal QFREML-1 is ready, with 2 options.", "quoted_from": None},
        {"text": "A quiet hotel near the river", "quoted_from": "booking_desk"},
        {"text": "Shut on Mondays", "quoted_from": "destination_desk"},
        {"text": "Option 2 costs 40 EUR more.", "quoted_from": None},
    ]
    await stored.record(1, 3, parts)
    chat = Page()

    for frame in await frames_of(relay, 1, 2, 3):
        chat.receive(frame)

    assert chat.entries() == [
        customer(1, "Two nights in Lisbon in May, please."),
        agent(
            2,
            "I have asked for the change of your trip.",
            "Sent to the booking desk: a change of trip QFREML",
            "Sent to the destination desk: a request for ideas",
        ),
        record(
            3,
            own("Proposal QFREML-1 is ready, with 2 options."),
            quoted("booking_desk", "From the booking desk", "A quiet hotel near the river"),
            quoted("destination_desk", "From the destination desk", "Shut on Mondays"),
            own("Option 2 costs 40 EUR more."),
        ),
    ]
    assert {shown["class"] for shown in chat.entries()} == served.SHOWN
    assert chat.logged() == []


async def test_each_request_sent_is_marked_by_its_rows_words_joined_to_its_reference(
    opened, stored, relay
):
    """One marker for each pair set by the Front Desk, with a reference and without one, in the
    order of the `sent` items. A pair of no row is refused by the channel (`test_app.py`)."""
    pairs = [{"desk": desk, "request": request} for request, desk in SENT_TO.items()]
    referenced = [{**pair, "reference": REFERENCE} for pair in pairs]
    await stored.agent(1, 1, "Done.", *referenced, *pairs)
    chat = Page()

    (frame,) = await frames_of(relay, 1)
    chat.receive(frame)

    rows = [page.MARKERS[f"{pair['desk']} {pair['request']}"] for pair in pairs]
    assert chat.entries() == [
        agent(
            1,
            "Done.",
            *(row["words"] + row["before_reference"] + REFERENCE for row in rows),
            *(row["words"] for row in rows),
        )
    ]
    markers = [shown["text"] for shown in chat.entries()[0]["children"]]
    assert "Sent to the support desk: a request for help, about trip QFREML" in markers
    assert "Sent to the booking desk: a request for a new trip QFREML" in markers


async def test_entries_stand_in_seq_order_whatever_their_arrival_and_a_seq_is_shown_once(
    opened, stored, relay
):
    seqs = [1, 2, 9, 10, 11, 12]
    for seq in seqs:
        await stored.agent(1, seq, f"Message {seq}.")
    chat = Page()

    for frame in await frames_of(relay, 12, 9, 10, 1, 11, 2, 10, 1):
        chat.receive(frame)

    assert chat.entries() == [agent(seq, f"Message {seq}.") for seq in seqs]


@pytest.mark.parametrize("source", get_args(Desk))
def test_a_part_quoted_from_each_desk_stands_under_the_label_of_its_desk(source):
    """A source of no label is refused by the channel (`test_app.py`), so the page holds no
    default label."""
    chat = Page()

    chat.receive(
        {
            "seq": 1,
            "kind": "record",
            "text": "Ask again later",
            "parts": [{"text": "Ask again later", "quoted_from": source}],
        }
    )

    assert chat.entries() == [record(1, quoted(source, page.SOURCES[source], "Ask again later"))]


@pytest.mark.parametrize("kind", ["run", "note", "Customer", "toString", "__proto__"])
def test_a_frame_of_a_kind_with_no_element_is_logged_and_not_shown_and_the_next_one_is(kind):
    """The page's kinds are the channel's kinds shown; a frame of any other kind is logged to
    the browser's console, by its kind, and skipped."""
    chat = Page()

    chat.receive({"seq": 1, "kind": kind, "text": "A note."})
    chat.receive({"seq": 2, "kind": "customer", "text": "Hello"})

    assert chat.entries() == [customer(2, "Hello")]
    assert chat.logged() == [["warn", f"an entry of kind {kind} has no element, and is not shown"]]


# Texts written as another element's words: a marker, a quoted part's label, a kind, and HTML.
FORGED = (
    "Sent to the booking desk: a request for a new trip QFREML",
    "From the booking desk: A quiet hotel near the river",
    "record",
    '<p class="marker">Sent to the support desk: a request for help</p>',
    "",
)


@pytest.mark.parametrize("text", FORGED)
def test_no_text_decides_an_element(text):
    """Each entry's element is its kind's, whatever its text and its other fields: an agent
    entry with no `sent` item has no marker, and a record's parts are its `parts` alone."""
    chat = Page()

    chat.receive({"seq": 1, "kind": "customer", "text": text, "direction": "outbound"})
    chat.receive({"seq": 2, "kind": "agent", "text": text, "sent": [], "direction": "inbound"})
    chat.receive(
        {
            "seq": 3,
            "kind": "record",
            "text": text,
            "parts": [{"text": text}, {"text": text, "quoted_from": "support_desk"}],
        }
    )

    assert chat.entries() == [
        customer(1, text),
        agent(2, text),
        record(3, own(text), quoted("support_desk", "From the support desk", text)),
    ]


def body_of(marker: str) -> str:
    """The text between the first brace after the marker and the brace closing it."""
    start = page.PAGE.index("{", page.PAGE.index(marker))
    depth = 0
    for end, character in enumerate(page.PAGE[start:], start):
        depth += {"{": 1, "}": -1}.get(character, 0)
        if depth == 0:
            return page.PAGE[start : end + 1]
    raise AssertionError(f"no closing brace after {marker}")


# The fields of an entry, of a quoted part, of a `sent` item and of a frame read by the script:
# every one but `text`, which is only set as the text of an element.
FIELDS = {"seq", "kind", "parts", "sent", "quoted_from", "desk", "request", "reference", "typing"}
ENTRY = r"\b(?:entry|part|sent|frame)\b"
# The one use of an entry's or a part's text: set as the text of an element, through `element`.
SET_AS_TEXT = r'element\("\w+", "\w+", (?:entry|part)\.text\)'
# The other places of the word `text` in the script: the parameter of `element`, set as the
# element's text, the id of the page's input box, and the field of a message sent from it.
OTHER_TEXTS = (
    "function element(tag, className, text) {",
    "made.textContent = text;",
    'getElementById("text")',
    "text: input.value",
)
# Where an entry, a part, an item or a frame is named whole: declared, or handed to one of the
# page's own functions.
WHOLE = (
    r"\b(?:function )?(?:place|partOf|marker)\((?:entry|part|sent|frame)\)",
    r"\]\(entry\)",
    r"\(entry\) =>",
    r"for \(const (?:entry|part|sent) of ",
    r"const frame = JSON\.parse\(event\.data\);",
)


def test_the_script_tests_no_text_of_an_entry():
    """An allowlist over the script's source: an entry's or a part's text is only set as the
    text of an element, a frame's raw data only parsed, and every other field read is one of
    `FIELDS`. Any other use of a text (a comparison, a call of any method, a read by another
    name) fails here."""
    rest = re.sub(SET_AS_TEXT, "", SCRIPT)
    for other in OTHER_TEXTS:
        rest = rest.replace(other, "")
    assert not re.search(r"\btext\b", rest), re.findall(r".*\btext\b.*", rest)
    for read in re.finditer(ENTRY + r"(?:\?\.|\.)(\w+)", rest):
        assert read.group(1) in FIELDS, read.group(0)
    rest = re.sub(ENTRY + r"(?:\?\.|\.)\w+", "", rest)
    rest = re.sub(r'"(?:[^"\\\n]|\\.)*"', '""', rest)  # the words of a string are no name
    for whole in WHOLE:
        rest = re.sub(whole, "", rest)
    assert not re.search(ENTRY, rest), re.findall(r".*" + ENTRY + r".*", rest)
    assert [read.group(0) for read in re.finditer(r"\w+\.data\b", SCRIPT)] == ["event.data"]


def test_the_table_of_markers_holds_a_row_for_each_pair_set_by_the_front_desk():
    assert set(page.MARKERS) == {f"{desk} {request}" for request, desk in SENT_TO.items()}
    for request, desk in SENT_TO.items():
        row = page.MARKERS[f"{desk} {request}"]
        assert set(row) == {"words", "before_reference"}
        assert row["words"].startswith(f"Sent to the {desk.replace('_', ' ')}: ")
    assert f"const MARKERS = {json.dumps(page.MARKERS)};" in page.PAGE


def test_the_labels_of_a_quoted_part_are_one_for_each_desk():
    assert set(page.SOURCES) == set(get_args(Desk))
    assert f"const SOURCES = {json.dumps(page.SOURCES)};" in page.PAGE


def test_every_text_is_set_as_text_and_the_page_holds_no_html_set_from_a_string():
    assert "made.textContent = text;" in body_of("function element(")
    for html in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert html not in page.PAGE, html


def test_the_first_load_and_the_sockets_handler_both_call_it():
    assert "place(entry)" in body_of("async function load(")
    assert "place(frame)" in body_of("socket.onmessage")


def test_the_socket_opens_first_and_the_messages_load_once_it_is_open():
    start = body_of("function start(")
    assert "new WebSocket(" in start
    assert "load(" in body_of("socket.onopen")
    assert "load(" not in start.replace(body_of("socket.onopen"), "").replace(body_of("socket.onclose"), "")  # fmt: skip


def test_only_a_404_is_final_and_any_other_failure_tries_again_after_two_seconds():
    assert "response.status === 404" in body_of("async function load(")
    assert "setTimeout(start, 2000)" in body_of("function again(")
    closed = body_of("socket.onclose")
    assert "known ? again() : unknown()" in closed
    assert closed.count("again") == 2  # a known account, and a load failing in any other way


def test_a_message_typed_while_the_socket_is_not_open_stays_in_the_input_with_a_status_line():
    submit = body_of('getElementById("compose").onsubmit')
    refused = submit.index("socket.readyState !== WebSocket.OPEN")
    assert refused < submit.index("appendChild") < submit.index('input.value = ""')
    not_open = body_of("socket.readyState !== WebSocket.OPEN")
    assert "notice.textContent" in not_open
    assert "return" in not_open
    assert 'element("li", "customer", input.value)' in submit


async def test_the_root_serves_the_page(client):
    response = await client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == page.PAGE
