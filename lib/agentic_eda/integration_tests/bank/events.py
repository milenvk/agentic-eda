"""The bank's events: a transfer requested, its checks asked and answered, and the transfer cleared.

Two contexts, two topics: `payments` for the transfers, and `checks` for the checks asked of
the services checking a transfer. A check's request and its answers keep their order by two
fields, the transfer and the check, so the answers of one check are handled in order, and the
checks of one transfer side by side.
"""

from typing import Literal, get_args

from agentic_eda.contracts import EventContract, event

TRANSFER_REQUESTED = "payments.TransferRequested"
TRANSFER_CLEARED = "payments.TransferCleared"
CHECK_REQUESTED = "checks.CheckRequested"
CHECK_ANSWERED = "checks.CheckAnswered"

# The checks every transfer passes before it clears, each answered by a service of its own.
Check = Literal["balance", "limit", "sanctions"]
CHECKS: tuple[str, ...] = get_args(Check)


@event(TRANSFER_REQUESTED, order_per="from_account")
class TransferRequested(EventContract):
    """A customer asked to move an amount from one account to another."""

    from_account: str
    to_account: str
    amount: int  # in cents


@event(CHECK_REQUESTED, order_per=("transfer_id", "check"))
class CheckRequested(EventContract):
    """The Transfer desk asks one check of a transfer."""

    transfer_id: int
    check: Check
    from_account: str
    amount: int


@event(CHECK_ANSWERED, order_per=("transfer_id", "check"))
class CheckAnswered(EventContract):
    """A service answers one check of a transfer: passed, or held for now."""

    transfer_id: int
    check: Check
    outcome: Literal["passed", "held"]


@event(TRANSFER_CLEARED, order_per="transfer_id")
class TransferCleared(EventContract):
    """Every check of a transfer passed, and the amount may move."""

    transfer_id: int
    from_account: str
    to_account: str
    amount: int
