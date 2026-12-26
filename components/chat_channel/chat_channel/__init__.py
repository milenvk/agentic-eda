"""ChatChannel: the web chat between a customer's browser and the agency.

The channel turns a customer's message into the event `customer.ChatCustomerSent`, and each
stored entry shown on the chat, the customer's own or the Front Desk's, into a frame on the
customer's open sockets. It reads the Front Desk's tables `customers` and `messages` through `StateView`, as plain values, and imports no
class of the Front Desk. It calls no model and reads no trip.
"""
