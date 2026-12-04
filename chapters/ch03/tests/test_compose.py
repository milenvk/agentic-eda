"""The chapter's compose file and the shared fragments, against the rule on restarts.

A long-running service is started again after a failure, so a component that ends its
process on a stopped delivery loop comes back by itself. A one-shot service never carries
the policy: a failing demo script or preparation step would otherwise run again without end.
"""

from pathlib import Path

import pytest
import yaml

CHAPTER = Path(__file__).parent.parent
FRAGMENTS = Path("/compose")  # mounted by compose.tests.yaml
FILES = [CHAPTER / "compose.yaml", CHAPTER / "compose.integration.yaml", *sorted(FRAGMENTS.glob("*.yaml"))]  # fmt: skip
# What the integration gate sets in place of the reader's `.env`: the scripted LLM.
MODEL_SETTINGS = {"LLM_MODEL", "OPENAI_API_BASE", "OPENAI_API_KEY"}


def one_shot(name: str, service: dict) -> bool:
    """A demo script or a test run, started once, or a component's preparation step."""
    return bool({"demo", "tests"} & set(service.get("profiles", []))) or name.endswith("-prepare")


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
def test_long_running_services_restart_after_a_failure_and_one_shot_services_do_not(path):
    services = yaml.safe_load(path.read_text()).get("services", {})
    assert services, f"{path} defines no service"
    for name, service in services.items():
        if one_shot(name, service):
            assert "restart" not in service, f"{name} runs once and must not be started again"
        else:
            assert service.get("restart") == "on-failure", f"{name} lacks restart: on-failure"


def test_the_integration_gate_runs_the_components_as_the_chapter_defines_them():
    """Apart from its model settings, a component is the same service in both files, so
    what the gate certifies is the stack the reader runs."""
    chapter = yaml.safe_load((CHAPTER / "compose.yaml").read_text())["services"]
    gate = yaml.safe_load((CHAPTER / "compose.integration.yaml").read_text())["services"]
    shared = sorted(set(chapter) & set(gate))
    assert shared == ["airline-reservation-system", "audit-consumer", "booking-agent", "hotel-reservation-system", "itinerary-planner"]  # fmt: skip
    for name in shared:
        ours, theirs = chapter[name], gate[name]
        for setting in ("build", "restart", "stop_grace_period", "command"):
            assert ours.get(setting) == theirs.get(setting), f"{name}: {setting}"
        without_model = {k: v for k, v in theirs.get("environment", {}).items() if k not in MODEL_SETTINGS}  # fmt: skip
        assert without_model == ours.get("environment", {}), f"{name}: environment"
        assert not theirs.get("ports"), f"{name} publishes a host port in the gate"
