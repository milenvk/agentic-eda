"""A customer's phone: the SMS channel's webhook, called as an SMS gateway calls it, and the stored
texts of the phone.

A text is posted under a `message_id` generated here, and the webhook answers whether it is taken,
with no event's id. The channel generates the id from the phone and the `message_id` by the
library's own rule, and the same rule generates it here, so a test follows the text's workflow in
the audit record.
"""

import json
import os
import urllib.request
from uuid import uuid4

from agentic_eda.publishing import derived_id
from travel_agency import event_types

SMS_CHANNEL = os.environ["SMS_CHANNEL_URL"]


def _route(path: str, body=None) -> dict:
    request = urllib.request.Request(
        f"{SMS_CHANNEL}{path}",
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


class Phone:
    """One phone, by its number in the E.164 form."""

    def __init__(self, number: str) -> None:
        self.number = number

    def text(self, words: str, message_id: str) -> dict:
        """The webhook's answer to a text sent from the phone."""
        body = {"message_id": message_id, "from_phone": self.number, "text": words}
        return _route("/webhooks/sms", body)

    def post(self, words: str) -> str:
        """Send a text, taken by the channel; the id of the event published, also the correlation
        id of the workflow started by it."""
        message_id = uuid4().hex[:12]
        assert self.text(words, message_id) == {"accepted": True}
        cause = f"{self.number}:{message_id}"
        return derived_id("SmsChannel", cause, event_types.SMS_CUSTOMER_SENT, 0)

    def messages(self, last: int = 50) -> list[dict]:
        """The entries of the customer's latest stored rows by SMS, ordered by `seq`, each with its
        segments."""
        return _route(f"/phones/{self.number}/messages?last={last}")["messages"]
