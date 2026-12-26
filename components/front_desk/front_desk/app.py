"""The app hosting the Front Desk, with the activator attached to it. It serves no route of the
customer's: a customer's messages reach the Front Desk as events, from the channels."""

import os
from contextlib import asynccontextmanager

from agentic_eda import connect, console, eda
from fastapi import FastAPI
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
    ChatCustomerSent,
    ChatFrontDeskSent,
    MessageReceived,
    SmsCustomerSent,
    SmsFrontDeskSent,
)
from travel_agency.events.destination import InspirationRequested, SuggestionPackReady
from travel_agency.events.support import SupportRequested, SupportTicketResolved

from . import model, turns
from .customer import Customer
from .messages import Message
from .trips import TripsViewClient

MESSAGES = "messages"  # the table of the messages, states created with the Customer
TRIPS_VIEW = "http://trips-view:8000"  # TripsView's address, where TRIPS_VIEW_URL is unset

console.configure_logging()


@asynccontextmanager
async def lifespan(app):
    """Check the model's route, then open the view of the committed messages and the client of
    `TripsView` while the app runs. With no model named, the app does not start. The view
    creates nothing: the preparation step creates the tables."""
    model.check_route()
    address = os.environ.get("TRIPS_VIEW_URL", TRIPS_VIEW)
    turns.opened.trips = TripsViewClient(f"{address}/mcp")
    async with connect.state_view(os.environ["COMPONENT_NAME"], table=MESSAGES) as view:
        turns.opened.messages = view
        yield


app = FastAPI(title="Front Desk", lifespan=lifespan)

# Everything event-driven about this component: a customer's message on each channel, the Front
# Desk's own event of a message stored, and the eight facts told to the customer, each under its
# own context's type and key; the events of its answers; and its state, the Customer, seeded
# before the Front Desk starts, with the messages created with it.
activator = eda.attach(
    app,
    turns.handle,
    consumes=eda.consumes(
        ChatCustomerSent,
        SmsCustomerSent,
        MessageReceived,
        TripCreated,
        TripRequestRejected,
        ProposalReady,
        ClarificationRequested,
        ItineraryApproved,
        TripActionRefused,
        SuggestionPackReady,
        SupportTicketResolved,
    ),
    produces=eda.produces(
        MessageReceived,
        ChatFrontDeskSent,
        SmsFrontDeskSent,
        TripRequested,
        TripChangeRequested,
        OptionSelectionRequested,
        ProposalRejectionRequested,
        InspirationRequested,
        SupportRequested,
        eda.Nothing,  # a fact of a workflow with no reply of the Front Desk's
    ),
    state=eda.state(Customer, key="customer_id", read_only=False),
    created=eda.created(Message, table=MESSAGES),
)
