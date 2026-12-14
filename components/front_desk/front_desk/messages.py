"""`Message`: one message of a customer's conversation, a state of its own, created with the
`Customer` by the activation storing it and never committed again.

Declared here, as `Customer` is in `customer.py`, and imported by no other component: a reader
in another component, such as the chat channel, reads plain values through a `StateView`.
"""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field


class Message(BaseModel):
    customer_id: int
    seq: int = Field(description="The message's position in the customer's conversation.")
    created_at: AwareDatetime = Field(
        description="For a customer's message, the `time` of the event carrying it, stamped by "
        "its channel; for a message of the Front Desk, the time its activation staged it."
    )
    channel: Literal["chat", "email", "sms"]
    direction: Literal["inbound", "outbound"]
    content: str
    correlation_id: str = Field(
        description="The correlation id of the event causing the message: for a customer's "
        "message, the id of the workflow started by it; for a message of the Front Desk, the "
        "correlation id of the fact or the message answered."
    )
