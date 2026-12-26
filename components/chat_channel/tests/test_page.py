"""The chat page. Its script runs in V8 on a stand-in for the browser (`browser.py`), and frames
from the app's socket reach it through the socket's `onmessage`: the page places each entry by its
`seq`, chooses its element from its `kind` alone, gives each part of a record an element of its
own in the record's order, and writes one marker for each `sent` item, under the model's words,
from its own table. No text of an entry decides an element, and an allowlist over the script's
text holds every field it reads. The socket's life runs on the stand-in too, with the test as the
server and the clock: the socket opens before anything is fetched, the stored entries load once
it is open, a close loads them again and connects again two seconds later unless the account
is unknown, and a message typed while the socket is not open stays in the box."""

import json
import re
from typing import get_args

import pytest
from browser import Page, element
from chat_channel import app as served
from chat_channel import page
from sockets import frames_of
from travel_agency.events.customer import SENT_TO, Source, WishShown

SCRIPT = page.PAGE[page.PAGE.index("<script>") :]
REFERENCE = "QFREML"


def customer(seq: int, text: str) -> dict:
    return element("li", "customer", text, seq=str(seq))


def own_message(text: str, client_msg_id: str, **data: str) -> dict:
    """The customer's words sent from this page: with no `seq` until their frame comes."""
    return element("li", "customer", text, clientMsgId=client_msg_id, **data)


def agent(seq: int, text: str, *markers: str) -> dict:
    """The front desk's element: the model's words, then one marker for each request sent."""
    shown = [element("p", "marker", words) for words in markers]
    return element("li", "agent", "", element("p", "words", text), *shown, seq=str(seq))


def record(seq: int, *parts: dict) -> dict:
    return element("li", "record", "", *parts, seq=str(seq))


def own(text: str) -> dict:
    """A part of a record in code's own words."""
    return element("p", "own", text)


def quoted(source: str, text: str) -> dict:
    """A text of a desk, or a party's name under the page's label for the request."""
    label = [element("cite", "source", page.NAMED)] if source == "request" else []
    form = "quoted named" if source == "request" else "quoted said"
    words = element("p", "words", text)
    return element("blockquote", form, "", *label, words, quotedFrom=source)


def ask(text: str) -> dict:
    """A part asking the customer for an answer: a paragraph of its own, set apart by the page."""
    return element("p", "ask", text)


def unmet(text: str) -> dict:
    """A wish not met, after the page's mark."""
    mark = element("span", "mark", "\N{CROSS MARK}")
    words = element("p", "words", text)
    return element("blockquote", "quoted wish", "", mark, words, quotedFrom="booking_desk")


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
        {"text": "a pool (for Anna)", "quoted_from": "booking_desk", "wish": "not_met"},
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
            quoted("booking_desk", "A quiet hotel near the river"),
            quoted("destination_desk", "Shut on Mondays"),
            unmet("a pool (for Anna)"),
            own("Option 2 costs 40 EUR more."),
        ),
    ]
    assert {shown["class"] for shown in chat.entries()} == served.SHOWN
    assert chat.logged() == []


@pytest.mark.parametrize("before", ["a line of code's", "a wish not met"])
async def test_an_ask_is_a_paragraph_of_its_own_below_a_blank_line(before, opened, stored, relay):
    """The record's parts end in the blank line, as the Front Desk writes them: at the end of
    code's own part, or alone after a quoted one. A browser shows neither a line break ending a
    paragraph nor a paragraph with no text, so the page's style sets the ask one line apart."""
    if before == "a line of code's":
        parts = [{"text": "Prices held until 3 February.\n", "quoted_from": None}]
        shown = [own("Prices held until 3 February.\n")]
    else:
        wish = {"text": "a pool", "quoted_from": "booking_desk", "wish": "not_met"}
        parts = [wish, {"text": "", "quoted_from": None}]
        shown = [unmet("a pool"), own("")]
    asked = {"text": "Answer yes.", "quoted_from": None, "ask": "confirm_choice"}
    await stored.record(1, 1, [*parts, asked])
    chat = Page()

    (frame,) = await frames_of(relay, 1)
    chat.receive(frame)

    assert chat.entries() == [record(1, *shown, ask("Answer yes."))]
    assert "li p.ask { padding-top: 1lh; }" in page.PAGE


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


@pytest.mark.parametrize("source", get_args(Source))
def test_a_part_quoted_from_each_source_stands_in_the_form_of_its_source(source):
    """A desk's text alone, since a line of the record names the desk above it, and a party's name
    in the record of what was sent under the page's label: any other source is refused by the
    channel (`test_app.py`)."""
    chat = Page()

    chat.receive(
        {
            "seq": 1,
            "kind": "record",
            "text": "Ask again later",
            "parts": [{"text": "Ask again later", "quoted_from": source}],
        }
    )

    assert chat.entries() == [record(1, quoted(source, "Ask again later"))]


@pytest.mark.parametrize("kind", ["run", "note", "Customer", "toString", "__proto__"])
def test_a_frame_of_a_kind_with_no_element_is_logged_and_not_shown_and_the_next_one_is(kind):
    """The page's kinds are the channel's kinds shown; a frame of any other kind is logged to
    the browser's console, by its kind, and skipped."""
    chat = Page()

    chat.receive({"seq": 1, "kind": kind, "text": "A note."})
    chat.receive({"seq": 2, "kind": "customer", "text": "Hello"})

    assert chat.entries() == [customer(2, "Hello")]
    assert chat.logged() == [["warn", f"an entry of kind {kind} has no element, and is not shown"]]


# Texts written as another element's words: a marker, the line naming a desk, a mark, a kind, and
# HTML.
FORGED = (
    "Sent to the booking desk: a request for a new trip QFREML",
    "From the booking desk:",
    "\N{CROSS MARK} a pool (for Anna)",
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
        record(3, own(text), quoted("support_desk", text)),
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
FIELDS = {"seq", "kind", "parts", "sent", "quoted_from", "wish", "ask"}
FIELDS |= {"desk", "request", "reference", "typing", "client_msg_id"}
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
    r"\b(?:function )?(?:place|partOf|formOf|marker)\((?:entry|part|sent|frame)\)",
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


def test_the_marks_of_a_wish_are_one_for_each_value_shown():
    assert set(page.WISH_MARKS) == set(get_args(WishShown))
    assert f"const WISH_MARKS = {json.dumps(page.WISH_MARKS)};" in page.PAGE
    assert f"const NAMED = {json.dumps(page.NAMED)};" in page.PAGE


def test_every_text_is_set_as_text_and_the_page_holds_no_html_set_from_a_string():
    assert "made.textContent = text;" in body_of("function element(")
    for html in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert html not in page.PAGE, html


SOCKET = "ws://chat-channel/ws/chat?web_account_id=anna"
STORED = "/customers/anna/messages?last=50"
CONNECTING, OPEN, CLOSING, CLOSED = 0, 1, 2, 3
NOT_SENT = "Not connected: the message is not sent, and it stays in the box."
AGAIN = "Not connected. Connecting again..."


def stored(*entries: dict) -> dict:
    """The stored-messages route's answer."""
    return {"messages": list(entries)}


def test_the_page_opens_its_socket_first_and_fetches_nothing_before_it_opens():
    chat = Page()

    assert chat.connection() == {
        "sockets": [{"url": SOCKET, "state": CONNECTING, "sent": []}],
        "fetched": [],
        "timers": [],
        "typing": False,
        "status": "",
        "box": "",
    }


def test_once_the_socket_opens_the_stored_entries_are_loaded_and_placed_by_seq():
    """The load places each stored entry, a frame arrived before it among them, and takes away
    a message shown from the page with no `seq` yet: the stored one stands in its place."""
    chat = Page()
    chat.opened()
    chat.typed("Two nights in Lisbon, please.")
    chat.receive({"seq": 3, "kind": "agent", "text": "Asked."})

    assert chat.connection()["fetched"] == [STORED]
    assert chat.entries() == [
        agent(3, "Asked."),
        own_message("Two nights in Lisbon, please.", sent_ids(chat)[0]),
    ]

    chat.answered(
        200,
        stored(
            {"seq": 2, "kind": "customer", "text": "Two nights in Lisbon, please."},
            {"seq": 3, "kind": "agent", "text": "Asked."},
            {"seq": 1, "kind": "customer", "text": "Hello"},
        ),
    )

    assert chat.entries() == [
        customer(1, "Hello"),
        customer(2, "Two nights in Lisbon, please."),
        agent(3, "Asked."),
    ]
    (socket,) = chat.connection()["sockets"]
    assert socket["state"] == OPEN and len(socket["sent"]) == 1


def test_a_message_sent_on_the_open_socket_shows_at_once_and_leaves_the_box():
    chat = Page()
    chat.opened()

    chat.typed("Two nights in Lisbon, please.")

    (sent,) = chat.connection()["sockets"][0]["sent"]
    assert json.loads(sent)["text"] == "Two nights in Lisbon, please."
    assert set(json.loads(sent)) == {"client_msg_id", "text"}
    assert chat.entries() == [own_message("Two nights in Lisbon, please.", sent_ids(chat)[0])]
    assert chat.connection()["box"] == ""


def sent_ids(chat: Page) -> list[str]:
    """The `client_msg_id` of each message sent on the page's first socket."""
    return [json.loads(sent)["client_msg_id"] for sent in chat.connection()["sockets"][0]["sent"]]


def test_the_frame_naming_a_message_of_this_page_gives_its_element_a_seq_and_adds_none():
    chat = Page()
    chat.opened()
    chat.answered(200, stored({"seq": 1, "kind": "agent", "text": "Hello, Anna."}))
    chat.typed("Lisbon, please.")
    (id,) = sent_ids(chat)

    chat.receive({"seq": 2, "kind": "agent", "text": "Trip #1 is opened."})
    chat.receive({"seq": 3, "kind": "customer", "text": "Lisbon, please.", "client_msg_id": id})

    assert chat.entries() == [
        agent(1, "Hello, Anna."),
        agent(2, "Trip #1 is opened."),
        own_message("Lisbon, please.", id, seq="3"),
    ]


def test_two_messages_sent_in_a_row_keep_their_order_as_each_ones_frame_comes():
    """The first one's frame, and the reply to it, stand before the second message, still with
    no `seq`: a message is stored after every entry holding one."""
    chat = Page()
    chat.opened()
    for text in ("Lisbon, please.", "In May."):
        chat.typed(text)
    first, second = sent_ids(chat)

    chat.receive({"seq": 1, "kind": "customer", "text": "Lisbon, please.", "client_msg_id": first})
    chat.receive({"seq": 2, "kind": "agent", "text": "When?"})

    shown = [own_message("Lisbon, please.", first, seq="1"), agent(2, "When?")]
    assert chat.entries() == [*shown, own_message("In May.", second)]

    chat.receive({"seq": 3, "kind": "customer", "text": "In May.", "client_msg_id": second})

    assert chat.entries() == [*shown, own_message("In May.", second, seq="3")]


def test_a_message_of_another_tab_is_added_and_the_pages_own_waits_for_its_frame():
    """A frame naming no `client_msg_id` is no message of this page, whatever its text."""
    chat = Page()
    chat.opened()
    chat.typed("Lisbon, please.")

    chat.receive({"seq": 1, "kind": "customer", "text": "Lisbon, please."})

    assert chat.entries() == [
        customer(1, "Lisbon, please."),
        own_message("Lisbon, please.", sent_ids(chat)[0]),
    ]


def test_a_customers_message_leaves_the_line_of_a_reply_on_its_way_and_a_reply_hides_it():
    chat = Page()
    chat.receive({"typing": True})

    chat.receive({"seq": 1, "kind": "customer", "text": "Lisbon, please."})
    assert chat.connection()["typing"] is True

    chat.receive({"seq": 2, "kind": "agent", "text": "When?"})
    assert chat.connection()["typing"] is False


@pytest.mark.parametrize("state", ["connecting", "closed"])
def test_a_message_typed_while_the_socket_is_not_open_stays_in_the_box_under_a_status_line(state):
    chat = Page()
    if state == "closed":
        chat.opened()
        chat.closed()

    chat.typed("Two nights in Lisbon, please.")

    shown = chat.connection()
    assert [socket["sent"] for socket in shown["sockets"]] == [[]]
    assert shown["box"] == "Two nights in Lisbon, please."
    assert shown["status"] == NOT_SENT
    assert chat.entries() == []


def test_when_the_socket_closes_and_the_account_is_unknown_the_page_says_so_and_stops():
    """A 404 is final: no timer is set, and no socket is opened again, however long the wait."""
    chat = Page()
    chat.opened()
    chat.closed()

    assert chat.connection()["fetched"] == [STORED, STORED]
    chat.answered(200, stored())  # the load of the open socket
    chat.answered(404, {"detail": "no customer holds the web account anna"})
    chat.waited(60_000)

    shown = chat.connection()
    assert shown["status"] == "No customer holds the web account anna."
    assert shown["timers"] == []
    assert len(shown["sockets"]) == 1


@pytest.mark.parametrize("answer", [200, 500, None], ids=["known", "failing", "unreachable"])
def test_when_the_socket_closes_on_any_other_answer_the_page_connects_again_after_two_seconds(
    answer,
):
    """The load after a close tells a known account (200), a failing route and no answer apart
    from an unknown account alone: each tries again, two seconds later, and the new socket loads
    the stored entries once it is open."""
    chat = Page()
    chat.opened()
    chat.answered(200, stored())
    chat.closed()
    if answer is None:
        chat.unreachable()
    else:
        chat.answered(answer, stored({"seq": 1, "kind": "customer", "text": "Hello"}))

    assert chat.connection()["status"] == AGAIN
    assert chat.connection()["timers"] == [2000]
    chat.waited(1999)
    assert len(chat.connection()["sockets"]) == 1

    chat.waited(2000)
    chat.opened()

    shown = chat.connection()
    assert [socket["state"] for socket in shown["sockets"]] == [CLOSED, OPEN]
    assert shown["sockets"][1]["url"] == SOCKET
    assert shown["fetched"] == [STORED, STORED, STORED]
    assert shown["status"] == ""


@pytest.mark.parametrize("answer", [500, None], ids=["failing", "unreachable"])
def test_a_load_failing_once_the_socket_opens_closes_the_socket_and_the_page_connects_again(
    answer,
):
    chat = Page()
    chat.opened()
    if answer is None:
        chat.unreachable()
    else:
        chat.answered(answer, {"detail": "failing"})

    assert chat.connection()["sockets"][0]["state"] == CLOSING
    chat.closed()
    chat.answered(500, {"detail": "failing"})
    chat.waited(2000)

    shown = chat.connection()
    assert shown["status"] == AGAIN
    assert [socket["state"] for socket in shown["sockets"]] == [CLOSED, CONNECTING]


async def test_the_root_serves_the_page(client):
    response = await client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == page.PAGE
