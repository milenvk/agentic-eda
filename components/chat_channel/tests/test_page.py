"""The page's script, asserted on its text: no image of the book holds a JavaScript runtime, so
its functions are run by hand in a browser. The page places each entry by its `seq`, chooses its
element from its `kind` alone, gives each quoted part of a record an element of its own, and
writes one marker for each `sent` item from its own table: every choice is made from a field, and
no text of an entry is tested."""

import json
import re
from typing import get_args

from chat_channel import page
from travel_agency.events.customer import SENT_TO, Desk

SCRIPT = page.PAGE[page.PAGE.index("<script>") :]


def body_of(marker: str) -> str:
    """The text between the first brace after the marker and the brace closing it."""
    start = page.PAGE.index("{", page.PAGE.index(marker))
    depth = 0
    for end, character in enumerate(page.PAGE[start:], start):
        depth += {"{": 1, "}": -1}.get(character, 0)
        if depth == 0:
            return page.PAGE[start : end + 1]
    raise AssertionError(f"no closing brace after {marker}")


def element_of(kind: str) -> str:
    """The function building the element of one kind of entry, in the table `ELEMENTS`."""
    elements = body_of("const ELEMENTS")
    start = elements.index(f"\n  {kind}: (entry) =>")
    following = [
        elements.find(f"\n  {other}: (entry) =>", start + 1) for other in ("agent", "record")
    ]
    ends = [at for at in following if at > start]
    return elements[start : min(ends) if ends else len(elements)]


def test_one_function_places_an_entry_by_its_seq():
    assert page.PAGE.count("function place(") == 1
    place = body_of("function place(")
    assert "entry.seq" in place
    assert "insertBefore" in place


def test_it_ignores_a_seq_already_shown_and_goes_before_the_first_later_seq():
    place = body_of("function place(")
    assert 'if (list.querySelector(`[data-seq="${entry.seq}"]`)) return;' in place
    assert "Number(other.dataset.seq) > entry.seq" in place
    assert "insertBefore(item, later" in place


def test_the_element_of_an_entry_is_chosen_by_its_kind_alone():
    place = body_of("function place(")
    assert "if (!Object.hasOwn(ELEMENTS, entry.kind)) return;" in place
    assert "ELEMENTS[entry.kind](entry)" in place
    kinds = re.findall(r"^  (\w+): \(entry\) =>", body_of("const ELEMENTS"), re.MULTILINE)
    assert kinds == ["customer", "agent", "record"]
    assert "direction" not in page.PAGE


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


def test_a_quoted_part_is_an_element_of_its_own_marked_by_quoted_from():
    record = element_of("record")
    assert "for (const part of entry.parts ?? [])" in record
    assert "partOf(part)" in record
    part = body_of("function partOf(")
    assert "if (!part.quoted_from)" in part
    assert "quoted.dataset.quotedFrom = part.quoted_from;" in part
    assert "SOURCES[part.quoted_from]" in part


def test_a_marker_is_written_from_the_items_fields_alone():
    marker = body_of("function marker(")
    for field in ("sent.desk", "sent.request", "sent.reference"):
        assert field in marker, field
    assert "entry" not in marker and ".text" not in marker
    assert "for (const sent of entry.sent ?? [])" in element_of("agent")
    assert "marker(sent)" in element_of("agent")


def test_words_forged_as_a_record_or_a_marker_build_neither():
    """The model's words are set as the text of the front desk's element alone: a part is built
    for a record's entry and a marker for a `sent` item, never from the words."""
    agent = element_of("agent")
    assert 'element("p", "words", entry.text)' in agent
    assert "parts" not in agent and "partOf(" not in agent
    assert "entry.text" not in element_of("record")
    assert "marker(" not in element_of("customer") and "partOf(" not in element_of("customer")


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
