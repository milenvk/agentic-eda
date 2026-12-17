"""No record read tolerantly by the Booking agent nests a class keeping undeclared fields:
neither a consumed event's data nor its state, nor the plans created with it.

The library reads an inbound event and a stored document with every field unknown to its
class ignored, and that reading also drops the undeclared fields of a nested class declaring
``extra="allow"``. The walk names every such class reached from each class of the agent's
declarations, read from ``wiring.declarations()``, so a class consumed or stored later is
walked with no edit here. A consumed class's own ``attributes_`` is left out: the activator
hands it whole.
"""

from agentic_eda import eda
from agentic_eda.envelope import ContextAttributes
from booking_agent import wiring
from booking_agent.trip import Brief


def test_nothing_read_by_the_agent_holds_a_class_keeping_undeclared_fields():
    declared = wiring.declarations()
    walked = {cls: eda.keeping_undeclared(cls, skip=("attributes_",)) for cls in declared["consumes"].classes}  # fmt: skip
    walked |= {declared[role].cls: eda.keeping_undeclared(declared[role].cls) for role in ("state", "created")}  # fmt: skip

    assert walked == dict.fromkeys(walked, [])


def test_the_walk_reads_into_the_classes_declared():
    declared = wiring.declarations()

    assert eda.keeping_undeclared(declared["consumes"].classes[0]) == [ContextAttributes]
    assert Brief in eda.classes_reached(declared["state"].cls)
