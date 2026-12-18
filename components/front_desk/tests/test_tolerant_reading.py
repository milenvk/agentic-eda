"""No record read tolerantly by the Front Desk nests a class keeping undeclared fields:
neither a consumed event's data nor its `Customer`, nor the messages created with it.

The library reads an inbound event and a stored document with every field unknown to its
class ignored, and that reading also drops the undeclared fields of a nested class declaring
``extra="allow"``. The walk names every such class reached from each class handed by the
app to ``eda.attach``, recorded as in the app's own test, so a class consumed or stored later
is walked with no edit here. A consumed class's own ``attributes_`` is left out: the
activator hands it whole.
"""

import importlib
import sys

import pytest
from agentic_eda import console, eda
from agentic_eda.envelope import ContextAttributes
from front_desk.customer import PendingSelection


@pytest.fixture
def declared(monkeypatch) -> dict:
    attached = []
    attach = eda.attach

    def recorded(app, agent, **declarations):
        attached.append(declarations)
        return attach(app, agent, **declarations)

    monkeypatch.setattr(eda, "attach", recorded)
    monkeypatch.setattr(console, "configure_logging", lambda: None)  # the tests' logging kept
    monkeypatch.setenv("COMPONENT_NAME", "FrontDesk")
    monkeypatch.delitem(sys.modules, "front_desk.app", raising=False)
    importlib.import_module("front_desk.app")
    (declarations,) = attached
    return declarations


def test_nothing_read_by_the_front_desk_holds_a_class_keeping_undeclared_fields(declared):
    walked = {cls: eda.keeping_undeclared(cls, skip=("attributes_",)) for cls in declared["consumes"].classes}  # fmt: skip
    walked |= {declared[role].cls: eda.keeping_undeclared(declared[role].cls) for role in ("state", "created")}  # fmt: skip

    assert walked == dict.fromkeys(walked, [])


def test_the_walk_reads_into_the_classes_declared(declared):
    assert eda.keeping_undeclared(declared["consumes"].classes[0]) == [ContextAttributes]
    assert PendingSelection in eda.classes_reached(declared["state"].cls)
