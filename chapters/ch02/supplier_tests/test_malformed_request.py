"""Act 2's request at the Planner's own declarations: the chapter's script, read from the
chapter's directory, beside the Planner's package.

The request is published as the script publishes it, a plain dictionary with a
`correlationid` and no key. The Planner echoes a request's key on its plan, and still the
request is refused for its data first: the error says that it never validates, and the
log names the three fields broken, never the key.
"""

import logging

import pytest
from pydantic import ValidationError
from conftest import FakeAirline, FakeHotels, FakeModel, declarations, graph
from malformed_request import NOT_A_PLAN_REQUEST, SOURCE

from agentic_eda.activator import Activator
from agentic_eda.broker import InvalidEventFormat
from agentic_eda.memory_broker import InMemoryBroker
from travel_agency.event_types import PLAN_REQUESTED


async def test_act_twos_request_is_refused_for_its_data_before_its_missing_key(
    monkeypatch, caplog
):
    model, airline = FakeModel(), FakeAirline()
    activator = Activator(graph(model, airline, FakeHotels()), **declarations(monkeypatch), source="PlannerAgent")  # fmt: skip
    request = await InMemoryBroker().publish(
        PLAN_REQUESTED, SOURCE, NOT_A_PLAN_REQUEST, attributes={"correlationid": "act-2"}
    )

    with caplog.at_level(logging.WARNING):
        with pytest.raises(InvalidEventFormat, match="never validates") as parked:
            await activator.activate(request)

    assert "partitionkey" not in str(parked.value)
    # The activator logs the validation error itself, so its errors are read as fields.
    (error,) = [a for r in caplog.records for a in r.args or () if isinstance(a, ValidationError)]
    assert {each["loc"][0] for each in error.errors()} == {"wanted", "adults", "price"}
    assert "partitionkey" not in "".join(r.getMessage() for r in caplog.records)
    assert model.asked == [] and airline.searches == []
