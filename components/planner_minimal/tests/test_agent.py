"""Unit tests for the chapter 1 Planner: the LLM is mocked, the broker is a stub."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from agentic_eda.broker import WireEvent
from planner_minimal import agent
from travel_agency.event_types import PLAN_PROPOSED, PLAN_REQUESTED

FAKE_ALTERNATIVES = [
    {
        "label": "best value",
        "rationale": "Nonstop to Madrid, three days there, then on to Lisbon and home.",
        "offered": {
            "kind": "flights",
            "journeys": [
                {
                    "journey": 1,
                    "segments": [
                        {
                            "carrier": "WW",
                            "number": "421",
                            "origin": "JFK",
                            "destination": "MAD",
                            "departs": "2027-05-10T08:30:00Z",
                            "arrives": "2027-05-10T15:40:00Z",
                        }
                    ],
                }
            ],
        },
        "breaks": [],
        "fares": [
            {
                "kind": "flights",
                "tickets": [
                    {
                        "journeys": [1],
                        "fare_conditions": "exchange for 150, no refund",
                        "offer": None,
                    }
                ],
                "total": {"amount": "1840.00", "currency": "USD"},
                "bases": [],
                "breaks": [],
            }
        ],
    }
]
FAKE_REPLY = json.dumps({"alternatives": FAKE_ALTERNATIVES})


class Calls(list):
    """The calls made to the fake model; `reply`, where set, is the text of its answer."""

    reply: str | None = None


@pytest.fixture
def llm(monkeypatch):
    """Replace litellm.acompletion with a deterministic fake and record the call."""
    calls = Calls()

    async def fake_acompletion(*, model, messages, response_format=None, **settings):
        calls.append(
            {"model": model, "messages": messages, "response_format": response_format, **settings}
        )
        message = SimpleNamespace(content=calls.reply or FAKE_REPLY)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    monkeypatch.setattr(agent.litellm, "acompletion", fake_acompletion)
    monkeypatch.delenv("PLANNER_MODEL", raising=False)
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("PLANNING_SECONDS", "0")
    return calls


def plan_requested() -> WireEvent:
    return WireEvent(
        id="req-42",
        type=PLAN_REQUESTED,
        source="RequestTripScript",
        data={"kind": "flights", "destination": "Lisbon", "people": 2},
    )


async def test_replies_with_a_plan_carrying_the_request_id(broker, llm):
    await agent.plan(broker, plan_requested())

    (reply,) = broker.published
    assert reply.type == PLAN_PROPOSED
    assert reply.source == agent.SOURCE == "PlannerAgent"
    assert reply.data == {"request_id": "req-42", "alternatives": FAKE_ALTERNATIVES}


def test_the_plan_has_the_shape_of_every_later_chapter():
    """One alternative of one fare for one flights item, and no offers: the contract of chapter 2."""
    from travel_agency.events.planning import Alternative

    (alternative,) = [Alternative.model_validate(a) for a in FAKE_ALTERNATIVES]
    assert alternative.offered.kind == "flights" and len(alternative.fares) == 1
    asked = agent.PROMPT.format(request="")
    assert "offered" in asked and '"kind": "flights"' in asked
    assert '"fares": [' in asked and '"tickets": [' in asked and '"bases": []' in asked
    assert '"journeys": [' in asked and '"journey": 1' in asked  # the contract's shape
    assert "trip" not in asked.lower()  # one item is planned, of nothing named
    assert '"basis"' not in asked and '"total": {' in asked
    assert "one ticket covering every journey" in asked
    assert "booking" not in asked.lower()


async def test_its_log_lines_name_the_request_by_its_event_id(broker, llm, caplog):
    with caplog.at_level("INFO", logger=agent.log.name):
        await agent.plan(broker, plan_requested())

    said = [record.getMessage() for record in caplog.records]
    assert "planning request req-42 ..." in said
    assert any(line.endswith("for request req-42") for line in said)


async def test_the_answer_is_read_by_its_typed_class_from_the_providers_structured_output(broker, llm):  # fmt: skip
    """The typed class is the request's `response_format`, so the provider answers with JSON of
    its schema alone, and the answer is read by the class: the plan published is its dump."""
    await agent.plan(broker, plan_requested())

    (call,) = llm
    schema = call["response_format"].model_json_schema()
    assert set(schema["properties"]) == {"alternatives"} and "oneOf" not in json.dumps(schema)
    (reply,) = broker.published
    assert reply.data["alternatives"][0]["fares"][0]["total"] == {"amount": "1840.00", "currency": "USD"}  # fmt: skip


# The classes of a supplier's values, by their names in a JSON schema.
SUPPLIED = {"Stay", "StayFare"}


def classes_in(schema: dict) -> set[str]:
    """The names of the classes held by a JSON schema at any depth: its own and its
    definitions'."""
    defined = schema.get("$defs", {})
    names = {schema.get("title"), *(d.get("title") for d in defined.values())}
    return {*(key.rsplit("__", 1)[-1] for key in defined), *names} - {None}


async def test_the_answer_of_the_model_reaches_no_supplier_value_through_its_schema(broker, llm):
    """The premise of the class "supplier value" of Chapter 4's records: no model writes a
    `Stay` or a `StayFare`. The response format holds flights alone."""
    from travel_agency.events.planning import Alternative

    await agent.plan(broker, plan_requested())

    (call,) = llm
    assert SUPPLIED <= classes_in(Alternative.model_json_schema())  # the search finds them
    assert not SUPPLIED & classes_in(call["response_format"].model_json_schema())


@pytest.mark.parametrize("said", [f"```json\n{FAKE_REPLY}\n```", f"Here is the plan: {FAKE_REPLY}"], ids=["fenced", "prefixed"])  # fmt: skip
async def test_an_answer_of_text_around_the_json_is_refused_by_the_typed_class_and_nothing_is_published(broker, llm, said):  # fmt: skip
    llm.reply = said

    with pytest.raises(ValidationError, match="Invalid JSON"):
        await agent.plan(broker, plan_requested())

    assert broker.published == []  # the broker delivers the request again


async def test_an_answer_refused_by_the_contract_is_refused_by_the_typed_class_and_nothing_is_published(broker, llm):  # fmt: skip
    """The answer's class runs the contract's own check of an alternative: a fare whose one
    ticket leaves a journey of the flights uncovered is no plan."""
    (alternative,) = json.loads(FAKE_REPLY)["alternatives"]
    second = {"journey": 2, "segments": [{**alternative["offered"]["journeys"][0]["segments"][0], "number": "422", "origin": "MAD", "destination": "LIS"}]}  # fmt: skip
    alternative["offered"]["journeys"].append(second)  # the ticket still covers journey 1 alone
    llm.reply = json.dumps({"alternatives": [alternative]})

    with pytest.raises(ValidationError, match="journey 2 is covered by no ticket"):
        await agent.plan(broker, plan_requested())

    assert broker.published == []


async def test_reasons_over_the_request_with_the_configured_model(broker, llm):
    await agent.plan(broker, plan_requested())

    (call,) = llm
    assert call["model"] == "test-model"
    assert "Lisbon" in call["messages"][0]["content"]
    assert call["response_format"] is agent.Proposal  # the provider's structured output
    assert call["num_retries"] == 2
    assert "temperature" not in call and "api_base" not in call


async def test_the_planners_own_model_comes_before_the_general_one(broker, llm, monkeypatch):
    monkeypatch.setenv("PLANNER_MODEL", "planner-model")

    await agent.plan(broker, plan_requested())

    assert llm[0]["model"] == "planner-model"


async def test_a_fast_model_is_held_to_the_45_second_mark(broker, llm, monkeypatch, caplog):
    import logging

    monkeypatch.setenv("PLANNING_SECONDS", "45")
    naps = []

    async def fake_sleep(seconds):
        naps.append(seconds)

    monkeypatch.setattr(agent.asyncio, "sleep", fake_sleep)
    with caplog.at_level(logging.INFO, logger=agent.SOURCE):
        await agent.plan(broker, plan_requested())

    (nap,) = naps
    assert 40 < nap <= 45  # the instant fake inference leaves nearly the full hold
    assert broker.published  # the reply still goes out, after the hold
    assert "reasoning finished in" in caplog.text  # the real inference time is reported


async def test_no_hold_when_planning_seconds_is_zero(broker, llm, monkeypatch):
    naps = []

    async def fake_sleep(seconds):
        naps.append(seconds)

    monkeypatch.setattr(agent.asyncio, "sleep", fake_sleep)
    await agent.plan(broker, plan_requested())

    assert naps == []


class FailingProvider(BaseHTTPRequestHandler):
    """A provider down: every request is answered with HTTP 500, and counted."""

    requests = 0

    def do_POST(self):
        type(self).requests += 1
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(500)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"error": {"message": "down", "type": "server_error"}}')

    def log_message(self, *args):
        pass


async def test_a_failing_call_is_tried_again_before_the_activation_fails(broker, monkeypatch):
    """On the `openai/` route the client's own two retries come first, then LiteLLM's two,
    which need `tenacity`: five requests in all."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), FailingProvider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.delenv("PLANNER_MODEL", raising=False)
    monkeypatch.setenv("LLM_MODEL", "openai/planner")
    monkeypatch.setenv("OPENAI_API_BASE", f"http://127.0.0.1:{server.server_port}/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "a-placeholder")
    try:
        with pytest.raises(Exception):
            await agent.plan(broker, plan_requested())
    finally:
        server.shutdown()

    assert FailingProvider.requests == 5
    assert broker.published == []  # nothing is answered; the broker delivers the request again
