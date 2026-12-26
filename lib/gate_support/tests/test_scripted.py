"""The scripted model's switch: a run knows whether a scripted model answers by its address, and
everything resting on the scripted model's answers runs only where one does."""

import pytest
from gate_support import scripted as module
from gate_support.scripted import answering, scripted_only

URL = "http://scripted-llm:8000"


@pytest.fixture
def requests_sent(monkeypatch) -> list[tuple]:
    """The requests sent to the scripted model, in place of the HTTP calls."""
    sent = []
    monkeypatch.setattr(module, "scripted", lambda *request: sent.append(request) or {})
    return sent


@pytest.mark.parametrize("address, answers", [(URL, True), ("", False), (None, False)])
def test_a_scripted_model_answers_where_its_address_is_set(monkeypatch, address, answers):
    if address is None:
        monkeypatch.delenv("SCRIPTED_LLM_URL", raising=False)
    else:
        monkeypatch.setenv("SCRIPTED_LLM_URL", address)
    assert answering() is answers


def test_rules_are_loaded_where_a_scripted_model_answers(monkeypatch, requests_sent):
    monkeypatch.setenv("SCRIPTED_LLM_URL", URL)
    rule = module.says(module.PLANNER, {"order": []})
    module.script([rule])
    module.also([rule])
    assert [(method, path) for method, path, _ in requests_sent] == [
        ("PUT", "/rules"),
        ("POST", "/rules"),
    ]


def test_loading_rules_does_nothing_without_a_scripted_model(monkeypatch, requests_sent):
    monkeypatch.delenv("SCRIPTED_LLM_URL", raising=False)
    rule = module.says(module.PLANNER, {"order": []})
    module.script([rule])
    module.also([rule], ahead=[rule])
    assert requests_sent == []


def test_a_request_to_no_scripted_model_is_an_error_naming_the_switch(monkeypatch):
    monkeypatch.setenv("SCRIPTED_LLM_URL", "")
    with pytest.raises(RuntimeError, match="SCRIPTED_LLM_URL"):
        module.record()


def test_steps_resting_on_the_script_run_where_a_scripted_model_answers(monkeypatch):
    monkeypatch.setenv("SCRIPTED_LLM_URL", URL)
    ran = []

    @scripted_only
    def the_scripted_answers(value: int) -> int:
        ran.append(value)
        return value + 1

    assert the_scripted_answers(1) == 2
    assert ran == [1]


def test_steps_resting_on_the_script_are_passed_over_on_a_real_model_and_said(monkeypatch, capsys):
    monkeypatch.delenv("SCRIPTED_LLM_URL", raising=False)
    ran = []

    @scripted_only
    def the_scripted_answers(value: int) -> int:
        ran.append(value)
        return value + 1

    assert the_scripted_answers(1) is None
    assert ran == []
    assert "the_scripted_answers" in capsys.readouterr().out


def turn_opening(text: str, *after: str) -> dict:
    """The first request of a turn: the customer's message `text`, then the log's own calls."""
    messages = [{"role": "system", "content": "The role."}, {"role": "user", "content": text}]
    for n, name in enumerate(after, 1):
        call = {"id": f"fd_{n}_0", "function": {"name": name, "arguments": "{}"}}
        messages.append({"role": "assistant", "content": None, "tool_calls": [call]})
        messages.append({"role": "tool", "tool_call_id": call["id"], "content": "{}"})
    return {"messages": messages}


@pytest.mark.parametrize("name", module.LOG_CALLS)
def test_a_request_ending_in_the_customers_message_and_an_update_opens_a_turn(name):
    """A fact of another channel stored between a message and its turn stands after the message
    with the update of the move, and a rule of the turn's opening fits by the same list."""
    assert module.opens(turn_opening("Yes.", name), "Yes.")
    assert module.opens(turn_opening("Yes.", "channel_update", name), "Yes.")
    assert name in module.opening("Yes.")["after_opening"]
    assert name in module.read_then_change("Yes.", "K7M2QX")[0]["after_opening"]


def test_a_request_holding_a_call_of_the_turns_own_after_the_message_opens_no_turn():
    assert not module.opens(turn_opening("Yes.", "channel_update", "get_trip"), "Yes.")
    assert not module.opens(turn_opening("No.", "channel_update"), "Yes.")


def test_planner_and_booking_rules_name_each_turn_by_its_schema_or_tools_never_prompt_sentences():
    string_constants = {
        name for name, value in vars(module).items() if name.isupper() and isinstance(value, str)
    }
    assert string_constants == {
        "FRONT_DESK",
        "PLANNER",
        "BOOKING",
        "REPLY",
        "TRANSLATION_SCHEMA",
        "RANKING_SCHEMA",
        "FLIGHTS_ITEM",
    }

    translation, ranking = module.planner()
    assert translation["answer_schema"] == "Translation" and "contains" not in translation
    assert ranking["answer_schema"] == "Ranking" and "contains" not in ranking

    (delayed,) = module.flights_later(5, "aisle")
    assert delayed["answer_schema"] == "Translation"
    assert delayed["contains"] == ["journey 1: ", "aisle"]

    scoped = module.scoping(module.wish("quiet", 2, by=[1], items=2), times=None)
    assert (
        scoped["tools"] == ["scope_wishes"] and scoped["times"] is None and "contains" not in scoped
    )

    merged = module.merging("a pool", withdrawn=["w1"])
    assert merged["tools"] == ["merge_wishes"] and merged["contains"] == ["a pool"]

    giving_up = module.option(["1-02a"], "second", [module.giving_up("w2", 1, 3)])
    presented = module.presenting(
        module.option(["1-01a"], "first"), giving_up, suggestions=["S1"], times=None
    )
    assert presented["tools"] == ["present", "request_clarification"]
    assert presented["times"] is None and "contains" not in presented
    assert presented["answer"]["tool_calls"][0]["arguments"]["suggestions"] == ["S1"]
    first, second = presented["answer"]["tool_calls"][0]["arguments"]["options"]
    assert (first["gives_up"], second["gives_up"]) == ([], [{"wish": "w2", "parties": [1, 3]}])

    asked = module.asking("Which?", ["S1"], ["firm limit"])
    assert asked["tools"] == ["present", "request_clarification"]
    assert asked["contains"] == ["firm limit"]


def test_holding_filters_recorded_requests_by_tools_and_answer_schema(monkeypatch):
    monkeypatch.setenv("SCRIPTED_LLM_URL", URL)
    recorded = [
        {
            "model": module.PLANNER,
            "tools": [],
            "answer_schema": "Translation",
            "messages": [{"role": "user", "content": "journey 1: NYC to LIS\naisle"}],
        },
        {
            "model": module.PLANNER,
            "tools": [],
            "answer_schema": "Translation",
            "messages": [{"role": "user", "content": "stay in LIS: asked from"}],
        },
        {
            "model": module.BOOKING,
            "tools": ["request_clarification", "present"],
            "answer_schema": None,
            "messages": [{"role": "user", "content": "1-01a"}],
        },
        {
            "model": module.BOOKING,
            "tools": ["scope_wishes"],
            "answer_schema": None,
            "messages": [{"role": "user", "content": "1-01a"}],
        },
    ]
    monkeypatch.setattr(module, "record", lambda: {"answered": recorded, "unanswered": []})

    assert len(module.flights_translated()) == 1
    assert len(module.flights_translated("aisle")) == 1
    assert len(module.flights_translated("river")) == 0
    assert len(module.proposing_requests()) == 1
    assert len(module.proposing_requests("1-01a")) == 1
