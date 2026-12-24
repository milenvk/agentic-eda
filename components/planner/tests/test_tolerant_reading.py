"""No record read tolerantly by the Planner nests a class keeping undeclared fields: no
consumed event's data, the Planner holding no state.

The library reads an inbound event with every field unknown to its class ignored, and that
reading also drops the undeclared fields of a nested class declaring ``extra="allow"``. The
walk names every such class reached from each class handed by the app to ``eda.attach``,
recorded where ``planner.app`` is imported, so a class consumed later is walked with no edit
here. A consumed class's own ``attributes_`` is left out: the activator hands it whole.
"""

import pytest
from conftest import declarations

from agentic_eda import eda
from agentic_eda.envelope import ContextAttributes
from travel_agency.events.planning import PriceLimit


@pytest.fixture
def declared(monkeypatch) -> dict:
    return declarations(monkeypatch)


def test_nothing_read_by_the_planner_holds_a_class_keeping_undeclared_fields(declared):
    walked = {cls: eda.keeping_undeclared(cls, skip=("attributes_",)) for cls in declared["consumes"].classes}  # fmt: skip
    walked |= {declared[role].cls: eda.keeping_undeclared(declared[role].cls) for role in ("state", "created") if declared.get(role)}  # fmt: skip

    assert walked == dict.fromkeys(walked, [])


def test_the_walk_reads_into_the_classes_declared(declared):
    consumed = declared["consumes"].classes[0]

    assert eda.keeping_undeclared(consumed) == [ContextAttributes]
    assert PriceLimit in eda.classes_reached(consumed)
