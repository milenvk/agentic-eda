"""The chapter's compose file and the shared fragments, against the rule on restarts, and the
event dashboard's wiring.

A long-running service is started again after a failure, so a component that ends its
process on a stopped delivery loop comes back by itself. A one-shot service never carries
the policy: a failing demo script or preparation step would otherwise run again without end.

The event dashboard runs behind its profile, its port published on this machine only, and
every service opening the broker reports each event received, apart from the audit consumer
and the dashboard, neither of them drawn.
"""

from pathlib import Path

import pytest
import yaml

CHAPTER = Path(__file__).parent.parent
FRAGMENTS = Path("/compose")  # mounted by compose.tests.yaml
FILES = [CHAPTER / "compose.yaml", *sorted(FRAGMENTS.glob("*.yaml"))]


def one_shot(name: str, service: dict) -> bool:
    """A demo script, run once per act, or a component's preparation step."""
    return "demo" in service.get("profiles", []) or name.endswith("-prepare")


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
def test_long_running_services_restart_after_a_failure_and_one_shot_services_do_not(path):
    services = yaml.safe_load(path.read_text()).get("services", {})
    assert services, f"{path} defines no service"
    for name, service in services.items():
        if one_shot(name, service):
            assert "restart" not in service, f"{name} runs once and must not be started again"
        else:
            assert service.get("restart") == "on-failure", f"{name} lacks restart: on-failure"


# The event dashboard: behind its profile, on this machine only, showing the chapter's contexts.
CONTEXTS = "planning"
# Every service opening the broker and drawn as a receiver on the dashboard. The audit consumer
# and the dashboard open the broker too, and are left without the setting: neither is drawn.
REPORTING = ["planner", "demo", "demo-malformed", "demo-overlapping"]
NOT_REPORTING = ["audit-consumer", "event-dashboard"]


def test_the_event_dashboard_runs_behind_its_profile_on_this_machine_only():
    chapter = yaml.safe_load((CHAPTER / "compose.yaml").read_text())["services"]
    dashboard = chapter["event-dashboard"]
    assert dashboard["profiles"] == ["dashboard"]
    assert dashboard["ports"] == ["127.0.0.1:8088:8000"]
    assert dashboard["environment"]["DASHBOARD_CONTEXTS"] == CONTEXTS


@pytest.mark.parametrize("name", REPORTING)
def test_a_service_opening_the_broker_reports_each_event_received(name):
    chapter = yaml.safe_load((CHAPTER / "compose.yaml").read_text())["services"]
    assert chapter[name].get("environment", {}).get("REPORT_RECEIVED_EVENTS") == "1", name


@pytest.mark.parametrize("name", NOT_REPORTING)
def test_the_audit_consumer_and_the_dashboard_report_nothing(name):
    """Neither carries the setting in its environment, and neither reads an `env_file`, where
    the setting could be set out of this file's sight."""
    service = yaml.safe_load((CHAPTER / "compose.yaml").read_text())["services"][name]
    environment = service.get("environment", {})
    assert isinstance(environment, dict), f"{name}: environment is not a mapping"
    assert "REPORT_RECEIVED_EVENTS" not in environment, name
    assert "env_file" not in service, name
