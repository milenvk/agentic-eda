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
