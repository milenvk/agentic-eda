"""`Message`: one message of a customer's conversation, a state of its own, created with the
`Customer` by the activation storing it and never committed again.

Declared here, as `Customer` is in `customer.py`, and imported by no other component: a reader
in another component, such as the chat channel, reads plain values through a `StateView`.

A message of the Front Desk keeps, beside its whole text, which part was written by code and
which part is the model's words, each set by its writer when the message is staged. The model
reads as its own words only the second part (`agent.conversation`). The two fields were added
to the class after messages without them were stored: such a message holds neither, and is read
as wholly the model's words, as every message of the Front Desk was read before.
"""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator


class CodePart(BaseModel):
    """One text of code's in a message of the Front Desk, and the call showing it in the
    model's window, both set by the message's writer from the request, the fact or the option
    told, never from words: the call of the tool staging a request or restating an option, the
    call of a desk's update telling a fact of that desk, or the call of the agency's system for
    the reply at the limit."""

    tool: str = Field(description="The name of the call showing the text.")
    arguments: dict = Field(
        default={}, description="The call's arguments, rebuilt from the fields told."
    )
    text: str = Field(description="Code's text, as the customer reads it in `content`.")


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
    code_parts: list[CodePart] | None = Field(
        default=None,
        description="For a message of the Front Desk, code's texts in it, in order: a line for "
        "each request passed on, a restatement, the reply at the limit, or a fact told. None for "
        "a message of the customer, and for a message stored before the field was added.",
    )
    model_words: str | None = Field(
        default=None,
        description="For a message of the Front Desk, the model's words in it, after code's "
        "texts; None where the model's words are no part of it.",
    )

    @model_validator(mode="after")
    def _parts_of_its_writer(self):
        """A message of the Front Desk names at least one part, so no writer leaves its parts
        out; a message of the customer names none."""
        named = bool(self.code_parts) or self.model_words is not None
        if self.direction == "outbound" and not named:
            raise ValueError("a message of the Front Desk holds code's texts or the model's words")
        if self.direction == "inbound" and (self.code_parts is not None or named):
            raise ValueError("a message of the customer holds neither code's texts nor model words")
        return self
