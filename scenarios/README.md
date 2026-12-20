# The application gate

The walks of [design 07](../design/07_scenarios.adoc) belong to the application, not to a
chapter, so they are tested here, on the latest chapter's stack: today Chapter 4's. The gate's
components are extended from `chapters/ch04/compose.yaml` and differ from the reader's stack
only by their model settings: a scripted model (`components/scripted_llm_sim`) answers in the
place of every model, so every run reads the same answers. The tests stand in for the customer at
the chat channel's routes, and read their outcomes from the audit record, the stores, TripsView,
and the scripted model's record of requests.

One test module a walk, for the walks built so far:

- [test_walk_1_one_trip_in_one_chat.py](test_walk_1_one_trip_in_one_chat.py),
  [test_walk_5_two_parties_and_flexible_dates.py](test_walk_5_two_parties_and_flexible_dates.py)
  and [test_walk_6_a_trip_that_does_not_fit.py](test_walk_6_a_trip_that_does_not_fit.py), with
  [test_the_walks_amounts.py](test_the_walks_amounts.py), which checks each walk's premise on a
  price of the simulators, on the trips of two years of days.

And the paths around them, one module each: a trip of nine flights, stated in one call and split
by the tool into two flights items, both planned (`test_long_trip.py`); what happens around a
turn, such as a message stored before its turn's model is asked, a message delivered twice, and
the answers of the two components not built yet (`test_around.py`); a backlog of messages
published while the Front Desk is stopped, answered by one turn (`test_backlog.py`); a change
refused as stale while the Booking agent is stopped (`test_stale.py`); and a turn failing until a
model answers (`test_failing.py`). After each phase, `test_nothing_lost.py` checks that no
message and no fact was lost or told twice. Before any component starts,
[tests/test_compose.py](tests/test_compose.py) compares the gate's compose file with the latest
chapter's.

## Running it

The gate needs Docker alone: no `.env`, no API key, and no host port. Run it from the
repository's root:

```sh
./scenarios/test.sh
```

The gate is a Compose project of its own, `scenarios`, so a run neither adopts nor removes the
containers and the data of a chapter's stack, and a demo started by hand keeps running beside
it. It removes its containers and volumes when it ends, however it ends; on a failure, it first
prints the components' last log lines. Once the images are built, a run takes about three
minutes.
