"""The gate's compose file against the latest chapter's stack, and the gate's phases.

- Every component of the latest chapter's compose.yaml is extended from it, so the gate
  certifies the stack run by the reader; the demo's acts and the event dashboard are no part of
  the gate.
- The three agents differ by their model settings alone: the scripted model under a name of
  their own, their own model variable emptied, no `.env`, and a wait for the scripted model in
  place of a local one. Every other component is the chapter's as it stands, apart from the
  chat channel's host port, removed, and the audit consumer's directory, a volume of the gate.
- The gate is a Compose project of its own, on the shared Kafka and PostgreSQL fragments, with
  no `.env` and no host port.
- Every phase of `pytest.ini` runs in `test.sh`, and every phase of `test.sh` is one of them.
"""

import configparser
import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.compose

SCENARIOS = Path(__file__).parent.parent


class ComposeLoader(yaml.SafeLoader):
    """Reads Compose's merge tags: `!reset` empties an inherited setting, `!override` replaces it."""


for tag in ("!reset", "!override"):
    ComposeLoader.add_constructor(
        tag,
        lambda loader, node: (
            loader.construct_mapping(node)
            if isinstance(node, yaml.MappingNode)
            else loader.construct_sequence(node)
        ),
    )

GATE = yaml.load((SCENARIOS / "compose.yaml").read_text(), Loader=ComposeLoader)
# The latest chapter's compose file, named by the extension of the first component and mounted
# at the same place relative to the gate by the gate's compose file.
LATEST = GATE["services"]["booking-agent"]["extends"]["file"]
CHAPTER = yaml.safe_load((SCENARIOS / LATEST).read_text())["services"]
# The chapter's components: every service but the demo's acts and the event dashboard.
COMPONENTS = sorted(
    name
    for name, service in CHAPTER.items()
    if not {"demo", "dashboard"} & set(service.get("profiles", []))
)
# Each agent of the gate, by the variable naming its own model, read before LLM_MODEL.
AGENTS = {
    "booking-agent": "BOOKING_MODEL",
    "planner": "PLANNER_MODEL",
    "front-desk": "FRONT_DESK_MODEL",
}
MODEL_SETTINGS = {"LLM_MODEL", "OPENAI_API_BASE", "OPENAI_API_KEY"}
LOCAL_MODELS = {"ollama", "ollama-gpu"}


def test_every_component_of_the_latest_chapter_is_extended_from_its_compose_file():
    services = GATE["services"]
    assert sorted(services) == sorted([*COMPONENTS, "scripted-llm", "tests"])
    for name in COMPONENTS:
        assert services[name]["extends"] == {"file": LATEST, "service": name}, name
    assert services["scripted-llm"]["restart"] == "on-failure"
    assert services["scripted-llm"]["build"] == {
        "context": "..",
        "dockerfile": "components/scripted_llm_sim/Dockerfile",
    }


def test_each_agent_differs_by_its_model_settings_alone():
    for name, own in AGENTS.items():
        service = GATE["services"][name]
        environment = service["environment"]
        assert set(environment) == MODEL_SETTINGS | {own}, name
        assert environment["LLM_MODEL"] == f"openai/{name}", name
        assert environment["OPENAI_API_BASE"] == "http://scripted-llm:8000/v1", name
        assert environment[own] == "", name  # a reader's setting never reaches it
        assert service["env_file"] == [], name  # emptied with `!reset`
        waits = {k: v for k, v in CHAPTER[name]["depends_on"].items() if k not in LOCAL_MODELS}
        assert service["depends_on"] == {
            **waits,
            "scripted-llm": {"condition": "service_healthy"},
        }, name


def test_every_other_component_is_the_chapters_but_for_its_host_port_and_its_audit_directory():
    for name in set(COMPONENTS) - set(AGENTS):
        assert set(GATE["services"][name]) <= {"extends", "ports", "volumes"}, name
    assert GATE["services"]["chat-channel"]["ports"] == []  # emptied with `!reset`
    assert GATE["services"]["audit-consumer"]["volumes"] == ["audit-record:/data"]
    assert [name for name in COMPONENTS if "volumes" in GATE["services"][name]] == [
        "audit-consumer"
    ]


def test_the_gate_is_a_project_of_its_own_with_no_env_file_and_no_host_port():
    assert GATE["name"] == "scenarios"
    assert GATE["include"] == ["../compose/kafka.yaml", "../compose/postgres.yaml"]
    for name, service in GATE["services"].items():
        assert not service.get("ports"), name
        assert not service.get("env_file"), name


def test_the_tests_read_the_audit_record_and_run_behind_their_profile():
    tests = GATE["services"]["tests"]
    assert tests["profiles"] == ["tests"]
    assert "restart" not in tests
    assert "audit-record:/data:ro" in tests["volumes"]
    assert tests["environment"]["AUDIT_LOG"] == CHAPTER["audit-consumer"]["environment"]["AUDIT_LOG"]  # fmt: skip


def test_every_phase_runs_in_the_test_script():
    ini = configparser.ConfigParser()
    ini.read(SCENARIOS / "pytest.ini")
    markers = {line.split(":")[0] for line in ini["pytest"]["markers"].strip().splitlines()}
    script = (SCENARIOS / "test.sh").read_text()
    run = set(re.findall(r"^\s*phase ([a-z_]+)$", script, flags=re.MULTILINE))
    assert run == markers
