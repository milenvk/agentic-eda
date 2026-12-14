"""The settings and their refusals, the client name, the opening at the beginning, and the subscriptions."""

import asyncio
import re
from contextlib import asynccontextmanager

import pytest
from agentic_eda.memory_broker import InMemoryBroker

from event_dashboard import reader
from event_dashboard.reader import Settings, SettingError, read_settings


def test_the_contexts_are_read_comma_separated_with_surrounding_spaces_ignored():
    settings = read_settings({"DASHBOARD_CONTEXTS": " planning , booking "})

    assert settings == Settings(contexts=("planning", "booking"), history=5000)


def test_the_history_bound_is_read():
    settings = read_settings({"DASHBOARD_CONTEXTS": "planning", "DASHBOARD_HISTORY": "200"})

    assert settings.history == 200


@pytest.mark.parametrize("value", [None, "", " ", ",", " , "])
def test_contexts_unset_or_naming_none_are_refused_by_name(value):
    environ = {} if value is None else {"DASHBOARD_CONTEXTS": value}

    with pytest.raises(SettingError, match="DASHBOARD_CONTEXTS"):
        read_settings(environ)


@pytest.mark.parametrize("value", ["log", "planning,log", " log ,booking"])
def test_contexts_naming_log_are_refused_by_name(value):
    with pytest.raises(SettingError, match="DASHBOARD_CONTEXTS names log"):
        read_settings({"DASHBOARD_CONTEXTS": value})


@pytest.mark.parametrize("value", ["", " ", "\t"])
def test_an_empty_or_blank_history_means_unset(value):
    settings = read_settings({"DASHBOARD_CONTEXTS": "planning", "DASHBOARD_HISTORY": value})

    assert settings.history == 5000


@pytest.mark.parametrize("value", ["1", "0", "yes"])
def test_reporting_received_events_is_refused_on_the_dashboard_by_name(value):
    with pytest.raises(SettingError, match="REPORT_RECEIVED_EVENTS"):
        read_settings({"DASHBOARD_CONTEXTS": "planning", "REPORT_RECEIVED_EVENTS": value})


def test_reporting_left_empty_is_unset():
    settings = read_settings({"DASHBOARD_CONTEXTS": "planning", "REPORT_RECEIVED_EVENTS": ""})

    assert settings.contexts == ("planning",)


@pytest.mark.parametrize("value", ["0", "-1", "abc", "1.5", "5,000", "+5", " 0 "])
def test_a_history_other_than_a_positive_integer_is_refused_by_name(value):
    with pytest.raises(SettingError, match="DASHBOARD_HISTORY"):
        read_settings({"DASHBOARD_CONTEXTS": "planning", "DASHBOARD_HISTORY": value})


def test_a_client_name_is_generated_at_each_start():
    names = {reader.client_name() for _ in range(20)}

    assert len(names) == 20
    assert all(re.fullmatch(r"EventDashboard-[0-9a-f]{8}", name) for name in names)


def test_the_subscriptions_are_each_context_and_log():
    assert reader.subscriptions(("planning", "booking")) == ["planning.*", "booking.*", "log.*"]


async def test_the_broker_is_opened_at_the_beginning_subscribed_and_delivered():
    broker = InMemoryBroker()
    opened: list[tuple[str, str]] = []

    @asynccontextmanager
    async def open_broker(client_name, start="beginning"):
        opened.append((client_name, start))
        yield broker

    received = []

    async def handle(event):
        received.append(event.type)

    async with reader.reading(Settings(contexts=("planning", "booking")), handle, open_broker):
        assert sorted(broker._handlers) == ["booking.*", "log.*", "planning.*"]
        await broker.publish("planning.PlanRequested", "Planner", {})
        await broker.publish("log.EventReceived", "Planner", {})
        await broker.publish("customer.PreferencesUpdated", "FrontDesk", {})
        await asyncio.wait_for(broker.settled(), 5)

    [(client_name, start)] = opened
    assert client_name.startswith("EventDashboard-")
    assert start == "beginning"
    assert received == ["planning.PlanRequested", "log.EventReceived"]
