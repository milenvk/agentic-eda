"""SmsChannel: the texts between a customer's phone and the agency.

The channel turns a registered customer's text into the event `customer.SmsCustomerSent`, and each
stored entry of the Front Desk's by SMS into segments of up to 160 characters. It reads the Front
Desk's tables `customers` and `messages` through `StateView`, as plain values, and imports no class
of the Front Desk. It calls no model and reads no trip.
"""
