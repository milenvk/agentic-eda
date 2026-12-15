"""The app hosting the Front Desk: one activator, declaring the ten classes consumed in Chapter 4,
the classes of its answers, its state, the `Customer`, and the `Message` created with it; on
PostgreSQL as in memory, a customer whose id equals a created message's id is never taken for
handled by that message's note; and on PostgreSQL the app's own
lifespan tells a fact of a chat workflow on chat, and opens the client of `TripsView`."""

import importlib
import os
import sys
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from agentic_eda import connect, console, eda
from agentic_eda.memory_broker import InMemoryBroker
from agentic_eda.postgres_state_store import PostgresStateStore
from conftest import ANNA, DAVID
from facts import itinerary_approved
from front_desk import notifications, prepare, turns
from front_desk.customer import Customer
from front_desk.messages import Message
from travel_agency.events.booking import (
    ClarificationRequested,
    ItineraryApproved,
    OptionSelectionRequested,
    ProposalReady,
    ProposalRejectionRequested,
    TripActionRefused,
    TripChangeRequested,
    TripCreated,
    TripRequested,
    TripRequestRejected,
)
from travel_agency.events.customer import (
    ChatCustomerReceived,
    ChatCustomerSent,
    ChatFrontDeskSent,
)
from travel_agency.events.destination import InspirationRequested, SuggestionPackReady
from travel_agency.events.support import SupportRequested, SupportTicketResolved


def test_the_app_declares_one_activator_with_the_classes_of_chapter_4(monkeypatch):
    attached = []
    attach = eda.attach

    def recorded(app, agent, **declared):
        attached.append({"app": app, "agent": agent, **declared})
        return attach(app, agent, **declared)

    monkeypatch.setattr(eda, "attach", recorded)
    monkeypatch.setattr(console, "configure_logging", lambda: None)  # the tests' logging kept
    monkeypatch.setenv("COMPONENT_NAME", "FrontDesk")
    monkeypatch.delitem(sys.modules, "front_desk.app", raising=False)

    hosting = importlib.import_module("front_desk.app")

    from front_desk import turns

    (declared,) = attached
    assert declared["app"] is hosting.app and declared["agent"] is turns.handle
    assert set(declared["consumes"].classes) == {
        ChatCustomerSent,
        ChatCustomerReceived,
        TripCreated,
        TripRequestRejected,
        ProposalReady,
        ClarificationRequested,
        ItineraryApproved,
        TripActionRefused,
        SuggestionPackReady,
        SupportTicketResolved,
    }
    assert len(declared["consumes"].classes) == 10
    told = set(declared["consumes"].classes) - {ChatCustomerSent, ChatCustomerReceived}
    assert told == set(notifications.DESKS)  # every fact consumed is told, by its desk
    assert set(declared["produces"].__produces__) == {
        ChatCustomerReceived,
        ChatFrontDeskSent,
        TripRequested,
        TripChangeRequested,
        OptionSelectionRequested,
        ProposalRejectionRequested,
        InspirationRequested,
        SupportRequested,
        eda.Nothing,
    }
    state, created = declared["state"], declared["created"]
    assert (state.cls, state.key, state.created_by, state.read_only) == (
        Customer,
        "customer_id",
        (),
        False,
    )
    assert (created.cls, created.table) == (Message, "messages")


async def test_in_memory_a_customer_whose_id_is_a_messages_id_is_not_handled_by_its_note(desk):
    await desk.say(ANNA, "Lisbon in March?", "chat-1")
    await desk.say(ANNA, "For two.", "chat-2")  # stored as the message of id 2, David's id
    await desk.settled()

    customers, messages = desk.journal.state_store, desk.journal.created_store
    assert messages.rows[DAVID]["state"]["seq"] == 2
    assert await messages.handled(DAVID, "chat-2")
    assert await customers.handled(ANNA, "chat-2")
    assert not await customers.handled(DAVID, "chat-2")


@pytest.mark.postgres
async def test_on_postgres_the_app_tells_a_fact_and_a_messages_id_is_not_taken_for_a_customers(
    monkeypatch, scripted_model
):
    """The app's own lifespan checks the model's route, opens the view of the messages and the
    client of `TripsView`, and runs the activator: a fact of a chat workflow is found by the
    routing lookup on PostgreSQL and told once on chat. The model turn is left out."""
    from conftest import Clock, Desk, left_out
    from front_desk import app as served
    from front_desk.trips import TripsViewClient

    schema = f"s_{uuid4().hex[:8]}"
    monkeypatch.setenv("STATE_STORE_SCHEMA", schema)
    monkeypatch.setenv("STATE_STORE_TABLE", "customers")
    await prepare.prepare()
    broker = InMemoryBroker()

    @asynccontextmanager
    async def event_broker(client_name, start="now"):
        yield broker

    monkeypatch.setattr(connect, "event_broker", event_broker)
    monkeypatch.setattr(turns.opened, "messages", None)  # set by the app's lifespan alone
    monkeypatch.setattr(turns.opened, "trips", None)
    monkeypatch.setattr(turns, "turn", left_out)
    async with served.app.router.lifespan_context(served.app):
        assert isinstance(turns.opened.trips, TripsViewClient)
        desk = Desk(broker, journal=None, clock=Clock())
        await desk.say(ANNA, "Lisbon in March?", "chat-1")
        await desk.say(ANNA, "For two.", "chat-2")  # stored as the message of id 2, David's id
        await desk.settled()
        await desk.tell(itinerary_approved(), "fact-1", correlation="chat-1")
        await desk.settled()
    assert broker.failed == [] and broker.poisoned == []
    (sent,) = broker.of_type("customer.ChatFrontDeskSent")
    assert (sent.data["customer_id"], sent.data["seq"]) == (ANNA, 3)
    assert sent.data["text"].startswith("Your selection is recorded: option 2 of proposal")

    url = os.environ["STATE_STORE_URL"]
    async with (
        PostgresStateStore(url, "customers", "FrontDesk", schema=schema) as customers,
        PostgresStateStore(url, "messages", "FrontDesk", schema=schema) as messages,
    ):
        document, version = await messages.load(DAVID)
        assert (document["customer_id"], document["seq"], version) == (ANNA, 2, 1)
        assert await messages.handled(DAVID, "chat-2")
        assert await customers.handled(ANNA, "chat-2")
        assert not await customers.handled(DAVID, "chat-2")
        told, version = await messages.load(3)
        assert (told["channel"], told["direction"], told["correlation_id"], version) == (
            "chat",
            "outbound",
            "chat-1",
            1,
        )
        assert told["content"] == sent.data["text"]
        # seeded, then two storing, two handling and one telling
        assert (await customers.load(ANNA))[1] == 6
