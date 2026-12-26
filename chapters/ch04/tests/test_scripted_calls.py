"""The scripted model's list of the log's own calls, against the names of the Front Desk's view.

The gates' rules stand apart from the component, and no image installs both, so the Front Desk's
package is mounted beside the chapter (`compose.tests.yaml`, `tests-chapter`). Its module of the
history needs the two libraries alone.
"""

import sys

from gate_support.scripted import LOG_CALLS

sys.path.insert(0, "/front_desk_package")

from front_desk import history


def test_the_scripted_model_takes_every_call_which_may_stand_after_the_customers_message():
    """Each name of the view's own but the stub of a call of the model's, which stands in a turn's
    entry, stored before the messages waiting. A name missing from the list would make a gate's
    rule fit a turn or not by the order of a fact and a message."""
    assert set(LOG_CALLS) == set(history.VIEWS_OWN) - {history.NOT_REPLAYED}
