"""What the application gate's tests share: the customer at the chat, and their phone.

The tests stand in for the customer at the chat channel's HTTP routes, and for the SMS gateway at
the SMS channel's webhook. Everything else is the real thing: the components in their own images,
the two simulators, Kafka, and PostgreSQL. Only the model is scripted, so every run reads the same
answers (`gate_support.scripted`), unless the gate runs on the models of the repository's .env
(`./test.sh --real`). The tests read the audit record, the stores and TripsView (`records.py`), and
the simulators' public routes for the walks' premises (`suppliers.py`, `walks.py`). A run's days are
counted from the day of the run (`gate_support.days`).

On a real model, a check resting on the scripted model's answers, such as an option chosen, the
wishes read, a request's text or a count of model requests, is passed over: a step or a check
within a test by `scripted_only`, a whole test by `on_the_scripted_model`. A check of the walk's
outcome runs on both: each step finished, each aggregate in the state named by the walk, the
events in their order, and nothing lost and nothing told twice.
"""

import pytest
from chat import Chat
from phone import Phone

from gate_support.scripted import answering

ANNA_ID, DAVID_ID = 1, 2  # the two seeded customers
ANNAS_NUMBER = "+14155550101"  # as seeded

# A test resting on the scripted model's answers from its first step, skipped on a real model.
on_the_scripted_model = pytest.mark.skipif(
    not answering(), reason="rests on the scripted model's answers"
)


@pytest.fixture
def anna() -> Chat:
    return Chat("anna")


@pytest.fixture
def david() -> Chat:
    return Chat("david")


@pytest.fixture
def annas_phone() -> Phone:
    return Phone(ANNAS_NUMBER)
