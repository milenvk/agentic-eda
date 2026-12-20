"""What the application gate's tests share: the customer at the chat channel.

The tests stand in for the customer at the chat channel's HTTP routes. Everything else is the
real thing: the components in their own images, the two simulators, Kafka, and PostgreSQL. Only
the model is scripted, so every run reads the same answers (`gate_support.scripted`). The tests
read the audit record, the stores and TripsView (`records.py`), and the simulators' public
routes for the walks' premises (`suppliers.py`, `walks.py`). A run's days are counted from the
day of the run (`gate_support.days`).
"""

import pytest
from chat import Chat

ANNA_ID, DAVID_ID = 1, 2  # the two seeded customers


@pytest.fixture
def anna() -> Chat:
    return Chat("anna")


@pytest.fixture
def david() -> Chat:
    return Chat("david")
