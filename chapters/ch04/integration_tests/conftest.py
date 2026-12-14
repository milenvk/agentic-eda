"""What the integration tests share: the chapter's days, and the customer at the chat channel.

The tests stand in for the customer at the chat channel's HTTP routes. Everything else is the
real thing: the components in their own images, the two simulators, Kafka, and PostgreSQL. Only
the model is scripted, so every run reads the same answers (`scripted.py`). The tests read the
audit record, the stores and TripsView (`records.py`), and the simulators' public routes for the
walks' premises (`suppliers.py`, `walks.py`).
"""

import sys
from pathlib import Path

import pytest

# The chapter's own modules, `days.py` among them, are located in the chapter directory.
sys.path.insert(0, str(Path(__file__).parent.parent))

from chat import Chat  # noqa: E402

ANNA_ID, DAVID_ID = 1, 2  # the two seeded customers


@pytest.fixture
def anna() -> Chat:
    return Chat("anna")


@pytest.fixture
def david() -> Chat:
    return Chat("david")
