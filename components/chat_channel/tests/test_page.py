"""The page's half of the ordering by `seq`, asserted on its text: no image of the book holds a
JavaScript runtime, so the function itself is run by hand in a browser."""

from chat_channel import page


def body_of(marker: str) -> str:
    """The text between the first brace after the marker and the brace closing it."""
    start = page.PAGE.index("{", page.PAGE.index(marker))
    depth = 0
    for end, character in enumerate(page.PAGE[start:], start):
        depth += {"{": 1, "}": -1}.get(character, 0)
        if depth == 0:
            return page.PAGE[start : end + 1]
    raise AssertionError(f"no closing brace after {marker}")


def test_one_function_places_a_message_by_its_seq():
    assert page.PAGE.count("function place(") == 1
    place = body_of("function place(")
    assert "seq" in place
    assert "insertBefore" in place


def test_it_sets_the_text_as_text_and_the_page_holds_no_html_set_from_a_string():
    place = body_of("function place(")
    assert "item.textContent = text" in place
    assert "innerHTML" not in page.PAGE


def test_it_ignores_a_seq_already_shown_and_goes_before_the_first_later_seq():
    place = body_of("function place(")
    assert 'if (list.querySelector(`[data-seq="${seq}"]`)) return;' in place
    assert "Number(other.dataset.seq) > seq" in place
    assert "insertBefore(item, later" in place


def test_the_first_load_and_the_sockets_handler_both_call_it():
    assert "place(" in body_of("async function load(")
    assert "place(" in body_of("socket.onmessage")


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


async def test_the_root_serves_the_page(client):
    response = await client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == page.PAGE
