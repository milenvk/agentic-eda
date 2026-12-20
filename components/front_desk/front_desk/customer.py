"""The `Customer`, the Front Desk's aggregate: identity, contact, standing preferences, the count
of the customer's messages, the last of them answered, and the pending selection. It holds no
conversation: each message is a state of its own (`messages.py`).

Anna and David are seeded by the preparation step (`prepare.py`) before any replica starts;
nothing else creates a `Customer`. A `Customer` is built strictly, refusing a field it does not
declare, and the library loads its stored document tolerantly (`eda.read_tolerantly`), so a row
of a later build loads.
"""

from typing import Annotated

from pydantic import BaseModel, Field


class PendingSelection(BaseModel):
    """An option restated to the customer in a record of the choice awaiting, and awaiting the
    customer's confirmation: set, sent and ended by code alone (`selection.py`)."""

    trip_id: int
    proposal: int = Field(description="The proposal's number within the trip.")
    rank: int = Field(description="The option's rank in the proposal.")
    restatement_seq: int = Field(
        description="The `seq` of the record of the choice awaiting, restating the option."
    )


class Customer(BaseModel, extra="forbid"):
    schema_version: int = 1
    customer_id: int
    full_name: str
    web_account_id: str
    email: str
    phone: str
    preferences: list[Annotated[str, Field(max_length=200)]] = Field(default=[], max_length=50)
    message_count: int = Field(
        default=0,
        description="The number of messages stored for the customer: each new message takes "
        "the next number as its `seq`.",
    )
    answered_seq: int = Field(
        description="The `seq` of the customer's last message answered by a turn, set in the "
        "turn's commit: a turn answers every message of the customer above it. 0 for a new "
        "`Customer`, with no message answered. No default: a `Customer` of an earlier build, "
        "holding no mark, fails at load, and its volume is started anew.",
    )
    pending_selection: PendingSelection | None = None


# The two registered accounts, in the order seeded: on a new database Anna is 1 and David is 2.
SEEDED = (
    Customer(
        customer_id=1,
        full_name="Anna Morales",
        web_account_id="anna",
        email="anna.morales@example.com",
        phone="+14155550101",
        answered_seq=0,
    ),
    Customer(
        customer_id=2,
        full_name="David Chen",
        web_account_id="david",
        email="david.chen@example.com",
        phone="+14155550102",
        answered_seq=0,
    ),
)
