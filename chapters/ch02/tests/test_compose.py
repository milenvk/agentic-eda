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
