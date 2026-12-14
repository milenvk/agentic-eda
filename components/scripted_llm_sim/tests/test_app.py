"""Unit tests for the scripted LLM, called over HTTP as LiteLLM would call a provider."""

import json

import pytest
from fastapi.testclient import TestClient

from scripted_llm_sim import app as scripted


@pytest.fixture
def client() -> TestClient:
    client = TestClient(scripted.app)
    client.put("/rules", json=[])
    return client


def ask(client: TestClient, model: str, *said: str, **more):
    messages = [{"role": "user", "content": text} for text in said]
    return client.post("/v1/chat/completions", json={"model": model, "messages": messages, **more})


def says(text: str, **rule) -> dict:
    return {"answer": {"content": text}, **rule}


def test_a_rule_answers_the_component_it_names_with_text():
    client = TestClient(scripted.app)
    client.put("/rules", json=[says("Noted.", model="front-desk", contains=["Lisbon"])])

    answer = ask(client, "front-desk", "I want to go to Lisbon.").json()

    choice = answer["choices"][0]
    assert choice["message"] == {"role": "assistant", "content": "Noted."}
    assert choice["finish_reason"] == "stop" and answer["object"] == "chat.completion"


def test_a_tool_call_is_answered_in_the_providers_shape(client):
    approve = {"name": "approve", "arguments": {"proposal_reference": "p-1", "rank": 2}}
    client.put("/rules", json=[{"model": "booking-agent", "answer": {"tool_calls": [approve]}}])

    choice = ask(client, "booking-agent", "The second one.").json()["choices"][0]

    (call,) = choice["message"]["tool_calls"]
    assert call["type"] == "function" and call["function"]["name"] == "approve"
    assert json.loads(call["function"]["arguments"]) == {"proposal_reference": "p-1", "rank": 2}
    assert choice["finish_reason"] == "tool_calls" and choice["message"]["content"] is None


def test_every_text_of_a_rule_must_appear_and_any_message_may_hold_it(client):
    client.put("/rules", json=[says("Both.", model="planner", contains=["flights", "Madrid"])])

    assert ask(client, "planner", "You search flights.", "To Lisbon.").status_code == 500
    assert ask(client, "planner", "You search flights.", "To Madrid.").status_code == 200


def test_a_rule_is_used_as_many_times_as_it_says_and_then_the_next_one_answers(client):
    client.put(
        "/rules",
        json=[says("first", model="a", times=1), says("then always", model="a", times=None)],
    )

    said = [ask(client, "a", "hello").json()["choices"][0]["message"]["content"] for _ in range(3)]

    assert said == ["first", "then always", "then always"]


def test_a_request_no_rule_fits_is_refused_and_recorded(client):
    client.put("/rules", json=[says("Noted.", model="front-desk", contains=["Lisbon"])])

    refused = ask(client, "booking-agent", "The cheapest one, please.")

    assert refused.status_code == 500 and "no rule answers" in refused.text
    record = client.get("/requests").json()
    assert record["answered"] == []
    (unanswered,) = record["unanswered"]
    assert unanswered.pop("size") > 0
    assert unanswered == {
        "model": "booking-agent",
        "last_message": "The cheapest one, please.",
        "tools": [],
        "messages": [{"role": "user", "content": "The cheapest one, please."}],
    }


def test_the_record_holds_every_message_and_the_requests_size_in_bytes(client):
    client.put("/rules", json=[says("ok", model="a")])
    messages = [{"role": "user", "content": "Café?"}, {"role": "user", "content": "Yes."}]
    body = json.dumps({"model": "a", "messages": messages}, ensure_ascii=False).encode()

    client.post("/v1/chat/completions", content=body, headers={"content-type": "application/json"})

    (record,) = client.get("/requests").json()["answered"]
    assert record["messages"] == messages
    assert record["size"] == len(body)  # the bytes sent, not the characters


def test_the_record_names_the_tools_a_component_offered(client):
    client.put("/rules", json=[says("ok", model="a")])
    tool = {"type": "function", "function": {"name": "approve", "parameters": {}}}

    ask(client, "a", "hello", tools=[tool])

    assert client.get("/requests").json()["answered"][0]["tools"] == ["approve"]


def test_a_rule_reads_the_tool_calls_and_tool_results_of_the_exchange(client):
    client.put("/rules", json=[says("After the refusal.", model="a", contains=["no itinerary ranked 9"])])  # fmt: skip
    called = {"id": "c1", "type": "function", "function": {"name": "approve", "arguments": '{"rank": 9}'}}  # fmt: skip
    messages = [
        {"role": "user", "content": "The ninth."},
        {"role": "assistant", "content": None, "tool_calls": [called]},
        {"role": "tool", "tool_call_id": "c1", "content": "proposal p-1 has no itinerary ranked 9"},
    ]

    answered = client.post("/v1/chat/completions", json={"model": "a", "messages": messages})

    assert answered.json()["choices"][0]["message"]["content"] == "After the refusal."


def test_rules_added_later_answer_before_the_ones_loaded_first(client):
    client.put("/rules", json=[says("the standing answer", model="a", times=None)])
    client.post("/rules", json=[says("this once", model="a")])

    said = [ask(client, "a", "hello").json()["choices"][0]["message"]["content"] for _ in range(2)]

    assert said == ["this once", "the standing answer"]


def test_new_rules_start_an_empty_record(client):
    client.put("/rules", json=[says("ok", model="a")])
    ask(client, "a", "hello")
    client.put("/rules", json=[])

    assert client.get("/requests").json() == {"answered": [], "unanswered": []}


def test_a_streamed_answer_is_refused(client):
    client.put("/rules", json=[says("ok", model="a")])

    assert ask(client, "a", "hello", stream=True).status_code == 400


def test_a_rule_may_ask_for_a_text_in_the_last_message_only(client):
    """A conversation's history repeats what was said before, so a rule about what is asked
    now looks at the last message."""
    client.put(
        "/rules", json=[says("About the fee.", model="a", last_contains=["fee"], times=None)]
    )

    assert ask(client, "a", "What is your fee?").status_code == 200
    assert ask(client, "a", "What is your fee?", "And the baggage?").status_code == 500
