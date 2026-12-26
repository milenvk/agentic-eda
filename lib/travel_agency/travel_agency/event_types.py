"""Every event type in the system, declared once, grouped by bounded context.

Components import these constants and never retype the strings. The catalog in
design/02_workflows_and_events.adoc is the authority on names and ownership.
"""

# booking: the requests of booking's published language, written by whoever asks, and the
# Booking agent's events about the trip
TRIP_REQUESTED = "booking.TripRequested"
TRIP_REQUEST_REJECTED = "booking.TripRequestRejected"
TRIP_CREATED = "booking.TripCreated"
OPTION_SELECTION_REQUESTED = "booking.OptionSelectionRequested"
PROPOSAL_REJECTION_REQUESTED = "booking.ProposalRejectionRequested"
TRIP_CHANGE_REQUESTED = "booking.TripChangeRequested"
PROPOSAL_READY = "booking.ProposalReady"
ITINERARY_APPROVED = "booking.ItineraryApproved"
PROPOSAL_REJECTED = "booking.ProposalRejected"
TRIP_CHANGED = "booking.TripChanged"
CLARIFICATION_REQUESTED = "booking.ClarificationRequested"
TRIP_ACTION_REFUSED = "booking.TripActionRefused"

# planning: the request for a plan of one item, written by whoever asks, and its answer
PLAN_REQUESTED = "planning.PlanRequested"
PLAN_PROPOSED = "planning.PlanProposed"

# customer: a customer's message on the web chat or by SMS, the storing of a customer's message
# of any channel by the Front Desk, and the Front Desk's message to the customer on each channel
CHAT_CUSTOMER_SENT = "customer.ChatCustomerSent"
SMS_CUSTOMER_SENT = "customer.SmsCustomerSent"
MESSAGE_RECEIVED = "customer.MessageReceived"
CHAT_FRONT_DESK_SENT = "customer.ChatFrontDeskSent"
SMS_FRONT_DESK_SENT = "customer.SmsFrontDeskSent"

# destination: a request for destination ideas, written by whoever asks, and its answer
INSPIRATION_REQUESTED = "destination.InspirationRequested"
SUGGESTION_PACK_READY = "destination.SuggestionPackReady"

# support: a customer's request for help, written by whoever asks, and its resolution
SUPPORT_REQUESTED = "support.SupportRequested"
SUPPORT_TICKET_RESOLVED = "support.SupportTicketResolved"
