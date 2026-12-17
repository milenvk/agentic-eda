"""No record read tolerantly by the Planner nests a class keeping undeclared fields: no
consumed event's data, the Planner holding no state.

The library reads an inbound event with every field unknown to its class ignored, and that
reading also drops the undeclared fields of a nested class declaring ``extra="allow"``. The
walk names every such class reached from each class handed by the app to ``eda.attach``,
recorded as in the app's own test, so a class consumed later is walked with no edit here. A
consumed class's own ``attributes_`` is left out: the activator hands it whole.
"""

import importlib
import sys

import pytest
from agentic_eda import console, eda
from agentic_eda.envelope import ContextAttributes
from planner import prompts
from travel_agency.events.planning import PriceLimit


@pytest.fixture
def declared(monkeypatch) -> dict:
    attached = []
    attach = eda.attach

    def recorded(app, agent, **declarations):
        attached.append(declarations)
        return attach(app, agent, **declarations)

    monkeypatch.setattr(eda, "attach", recorded)
    monkeypatch.setattr(console, "configure_logging", lambda: None)  # the tests' logging kept
    monkeypatch.setattr(
        prompts.litellm,
        "get_supported_openai_params",
        lambda **_: ["response_format", "max_tokens"],
    )
    monkeypatch.setenv("PLANNER_MODEL", "some/model")
    monkeypatch.setenv("COMPONENT_NAME", "PlannerAgent")
    monkeypatch.delitem(sys.modules, "planner.app", raising=False)
    importlib.import_module("planner.app")
    (declarations,) = attached
    return declarations


def test_nothing_read_by_the_planner_holds_a_class_keeping_undeclared_fields(declared):
    walked = {cls: eda.keeping_undeclared(cls, skip=("attributes_",)) for cls in declared["consumes"].classes}  # fmt: skip
    walked |= {declared[role].cls: eda.keeping_undeclared(declared[role].cls) for role in ("state", "created") if declared.get(role)}  # fmt: skip

    assert walked == dict.fromkeys(walked, [])


def test_the_walk_reads_into_the_classes_declared(declared):
    consumed = declared["consumes"].classes[0]

    assert eda.keeping_undeclared(consumed) == [ContextAttributes]
    assert PriceLimit in eda.classes_reached(consumed)
