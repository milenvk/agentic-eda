"""No event read tolerantly by the agent nests a class keeping undeclared fields.

The library reads an inbound event with every field unknown to its class ignored, and that
reading also drops the undeclared fields of a nested class declaring ``extra="allow"``. The
walk names every such class reached from each class handed by the app to ``eda.attach``,
recorded where the app is imported, so a class consumed or a state declared later is walked
with no edit here. A consumed class's own ``attributes_`` is left out: the activator hands
it whole. An agent of your own keeps this test as it is.
"""

import importlib
import sys

import pytest

from agentic_eda import console, eda
from agentic_eda.envelope import ContextAttributes


@pytest.fixture
def declared(monkeypatch) -> dict:
    attached = []
    attach = eda.attach

    def recorded(app, agent, **declarations):
        attached.append(declarations)
        return attach(app, agent, **declarations)

    monkeypatch.setattr(eda, "attach", recorded)
    monkeypatch.setattr(console, "configure_logging", lambda: None)  # the tests' logging kept
    monkeypatch.delitem(sys.modules, "review_triage.app", raising=False)
    importlib.import_module("review_triage.app")
    (declarations,) = attached
    return declarations


def test_nothing_read_by_the_agent_holds_a_class_keeping_undeclared_fields(declared):
    walked = {cls: eda.keeping_undeclared(cls, skip=("attributes_",)) for cls in declared["consumes"].classes}  # fmt: skip
    walked |= {declared[role].cls: eda.keeping_undeclared(declared[role].cls) for role in ("state", "created") if declared.get(role)}  # fmt: skip

    assert walked == dict.fromkeys(walked, [])


def test_the_walk_reads_into_the_classes_declared(declared):
    assert eda.keeping_undeclared(declared["consumes"].classes[0]) == [ContextAttributes]
