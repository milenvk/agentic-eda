"""The event dashboard: each event with its publisher, its receivers, and its content on both
sides of each delivery, on one page.

A tool of this repository beside the Travel Agency. It consumes the ``EventBroker`` port as
any component does (``reader``), turns each event into an entry kept in a bounded history
(``entries``), and serves the history and the live entries to a page (``app``).
"""
