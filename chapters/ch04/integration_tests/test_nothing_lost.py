"""Nothing lost and nothing told twice, read at the end of a phase from the audit record
and the Front Desk's table of messages: every customer's message stored once and answered once,
every fact of a stored message's workflow told once, every `seq` once with no gap, and every
message's row at version 1, since a message is never committed again.
"""

import pytest
from records import nothing_lost_and_nothing_told_twice

pytestmark = pytest.mark.nothing_lost


def test_nothing_is_lost_and_nothing_is_told_twice():
    assert nothing_lost_and_nothing_told_twice() == []
