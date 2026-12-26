"""The chapter's compose file and the shared fragments, against the rule on restarts, and the
event dashboard's wiring.

A long-running service is started again after a failure, so a component that ends its
process on a stopped delivery loop comes back by itself. A one-shot service never carries
the policy: a failing demo script or preparation step would otherwise run again without end.

The event dashboard runs behind its profile, its port published on this machine only, and
every service opening the broker reports each event received, apart from the audit consumer
and the dashboard, neither of them drawn.

The Ollama blocks of `.env.example` set the limits of the long requests, for the context length
of the shared fragment.
"""

import re
from pathlib import Path

import pytest
import yaml

CHAPTER = Path(__file__).parent.parent
FRAGMENTS = Path("/compose")  # mounted by compose.tests.yaml
FILES = [CHAPTER / "compose.yaml", *sorted(FRAGMENTS.glob("*.yaml"))]
ENV_EXAMPLE = Path("/env.example")  # mounted by compose.tests.yaml
# The reader's settings of the two agents, read from `.env` alone.
READERS_SETTINGS = {
    "LLM_MODEL",
    "BOOKING_MODEL",
    "PLANNER_MODEL",
    "LLM_FALLBACK_MODEL",
    "BOOKING_FALLBACK_MODEL",
    "PLANNER_FALLBACK_MODEL",
    "BOOKING_PROPOSING_CAP",
    "PLANNER_RANK_ROWS",
    "LLM_TEMPERATURE",
    "LLM_REASONING_EFFORT",
}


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


def test_the_readers_settings_reach_booking_and_the_planner_from_env():
    """The model of each agent, its fallback, and the settings of Booking and the Planner
    (`BOOKING_PROPOSING_CAP`, `PLANNER_RANK_ROWS`, `LLM_TEMPERATURE`, `LLM_REASONING_EFFORT`)
    are read from the repository's `.env`, and no compose file sets one."""
    chapter = yaml.safe_load((CHAPTER / "compose.yaml").read_text())["services"]
    for name in ("booking-agent", "planner"):
        assert chapter[name]["env_file"] == [{"path": "../../.env", "required": False}], name
        assert not READERS_SETTINGS & set(chapter[name].get("environment", {})), name


def ollama_blocks() -> list[dict[str, str]]:
    """The settings of each block of `.env.example` naming a local model as LLM_MODEL, every
    line of it commented out. A block is one paragraph, with no empty line in it."""
    blocks = [
        dict(re.findall(r"^# ([A-Z_]+)=(.*)$", block, re.MULTILINE))
        for block in ENV_EXAMPLE.read_text().split("\n\n")
    ]
    return [block for block in blocks if block.get("LLM_MODEL", "").startswith("ollama")]


def test_every_ollama_block_bounds_the_long_request_of_each_agent():
    """Ollama cuts a request longer than its context length with no error, so each block sets
    the most alternatives of Booking's proposing request and the most rows of the Planner's
    ranking request, the same in every block: a reader copies one block alone."""
    blocks = ollama_blocks()
    assert len(blocks) == 3
    for name in ("BOOKING_PROPOSING_CAP", "PLANNER_RANK_ROWS"):
        values = {block.get(name) for block in blocks}
        assert len(values) == 1 and int(values.pop() or 0) > 0, name


def test_every_ollama_block_starting_a_container_sets_the_fragments_context_length():
    """The two limits were chosen for one context length. An Ollama on the host reads its own
    environment, so its block sets none."""
    fragment = yaml.safe_load((FRAGMENTS / "ollama.yaml").read_text())["services"]
    for block in ollama_blocks():
        in_container = {"OLLAMA_ENABLED", "OLLAMA_GPU"} & set(block)
        assert ("OLLAMA_CONTEXT_LENGTH" in block) == bool(in_container)
        for service in fragment.values() if in_container else ():
            default = f"${{OLLAMA_CONTEXT_LENGTH:-{block['OLLAMA_CONTEXT_LENGTH']}}}"
            assert service["environment"]["OLLAMA_CONTEXT_LENGTH"] == default


def test_the_audit_record_is_written_to_a_directory_named_by_a_variable_data_by_default():
    chapter = yaml.safe_load((CHAPTER / "compose.yaml").read_text())["services"]
    assert chapter["audit-consumer"]["volumes"] == ["${AUDIT_DIR:-./data}:/data"]


def test_one_demo_service_runs_each_act():
    chapter = yaml.safe_load((CHAPTER / "compose.yaml").read_text())["services"]
    acts = {
        name: service["command"]
        for name, service in chapter.items()
        if "demo" in service.get("profiles", [])
    }
    assert acts == {
        "demo": ["python", "customer_channel.py"],
        "demo-change": ["python", "change_of_mind.py"],
        "demo-redelivered": ["python", "redelivered_request.py"],
        "demo-rejected": ["python", "rejected_request.py"],
        "demo-wishes": ["python", "second_thoughts.py"],
    }
    for command in acts.values():
        assert (CHAPTER / command[1]).is_file()


# The event dashboard: behind its profile, on this machine only, showing the chapter's contexts.
CONTEXTS = "planning,booking"
# Every service opening the broker and drawn as a receiver on the dashboard. The audit consumer
# and the dashboard open the broker too, and are left without the setting: neither is drawn.
REPORTING = [
    "booking-agent",
    "planner",
    "demo",
    "demo-change",
    "demo-redelivered",
    "demo-rejected",
]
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


# --- compose.demos.yaml: the README's demo on the scripted model, for `demos.sh`


class DemosLoader(yaml.SafeLoader):
    """Reads Compose's merge tags: `!reset` empties an inherited setting, `!override` replaces it."""


for tag in ("!reset", "!override"):
    DemosLoader.add_constructor(
        tag,
        lambda loader, node: (
            loader.construct_mapping(node)
            if isinstance(node, yaml.MappingNode)
            else loader.construct_sequence(node)
        ),
    )

DEMOS = yaml.load((CHAPTER / "compose.demos.yaml").read_text(), Loader=DemosLoader)
# The services of the README's five acts, as `compose.yaml` defines them.
README_SERVICES = [
    "airline-reservation-system",
    "audit-consumer",
    "booking-agent",
    "demo",
    "demo-change",
    "demo-redelivered",
    "demo-rejected",
    "demo-wishes",
    "hotel-reservation-system",
    "planner",
]
# The event dashboard, started by the README's command beside the acts.
DASHBOARD = "event-dashboard"
# Each agent's own model setting, read before LLM_MODEL, set empty so that LLM_MODEL decides.
OWN_MODEL = {"booking-agent": "BOOKING_MODEL", "planner": "PLANNER_MODEL"}


def test_the_demos_run_the_readmes_services_as_the_chapter_defines_them():
    """Every service of the README's acts, and the event dashboard, is extended from compose.yaml,
    so the demos certify the stack run by the reader; the scripted model is the one service of
    their own."""
    services = DEMOS["services"]
    assert sorted(services) == sorted([*README_SERVICES, DASHBOARD, "scripted-llm"])
    for name in [*README_SERVICES, DASHBOARD]:
        assert services[name]["extends"] == {"file": "compose.yaml", "service": name}, name
    assert services["scripted-llm"]["restart"] == "on-failure"
    assert services["scripted-llm"]["build"]["dockerfile"] == "components/scripted_llm_sim/Dockerfile"


@pytest.mark.parametrize("name", sorted(OWN_MODEL))
def test_the_demos_put_the_scripted_model_in_each_agents_place_and_read_no_env_file(name):
    agent = DEMOS["services"][name]
    assert agent["environment"] == {
        "LLM_MODEL": f"openai/{name}",
        OWN_MODEL[name]: "",
        "OPENAI_API_BASE": "http://scripted-llm:8000/v1",
        "OPENAI_API_KEY": "scripted",
    }
    assert agent["env_file"] == []  # emptied with `!reset`: the extended service reads `.env`
    assert "ollama" not in agent["depends_on"] and "scripted-llm" in agent["depends_on"]


def test_the_demos_change_nothing_else_of_the_readmes_services():
    for name in README_SERVICES:
        settings = set(DEMOS["services"][name]) - {"extends"}
        assert settings == (set() if name not in OWN_MODEL else {"environment", "env_file", "depends_on"}), name  # fmt: skip


def test_the_demos_take_the_dashboard_as_the_readme_starts_it_less_its_host_port():
    assert DEMOS["services"][DASHBOARD]["ports"] == []  # emptied with `!reset`
    assert set(DEMOS["services"][DASHBOARD]) == {"extends", "ports"}


def test_the_demos_read_no_env_file_and_publish_no_host_port_in_a_project_of_their_own():
    assert DEMOS["name"] == "ch03-demos"
    assert DEMOS["include"] == ["../../compose/kafka.yaml", "../../compose/postgres.yaml"]
    assert not any(service.get("ports") for service in DEMOS["services"].values())
    chapter = yaml.safe_load((CHAPTER / "compose.yaml").read_text())["services"]
    extended = [chapter[name] for name in README_SERVICES]
    assert not any(service.get("ports") for service in extended)  # none to reset
    assert chapter[DASHBOARD]["ports"]  # the one reset
