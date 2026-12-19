"""The chapter's compose files and the shared fragments, against the rules of the chapter's stack.

- A long-running service is started again after a failure, and a one-shot service never is:
  a failing preparation step or test run would otherwise run again without end.
- A component reading a store waits for the preparation step creating its tables.
- The integration gate runs each component as the chapter defines it, apart from a named set of
  differences (`ALLOWED`), so the gate certifies the stack run by the reader.
- No compose file of the chapter sets a prompt version or a behaviour flag: Chapter 4 adds no
  flag, prompt or operation to the Booking agent.
- The audit consumer's contexts are one list, set alike in both compose files, each name a
  context of the event types. A later chapter adding a context keeps these properties.
- Every suite of `compose.tests.yaml` runs in `test.sh`.
- The demo's four acts are one-shot services of the `demo` profile in the Python image. The
  customer of Acts 1 and 2 reads the reader's model from `.env` as the agents do, and LiteLLM
  asks the network for nothing at import, there and in the chapter's own tests; the two fixed
  acts read no `.env`.
- The event dashboard runs behind its profile, its port published on this machine only, on the
  audit consumer's contexts; every service opening the broker reports each event received,
  apart from the audit consumer and the dashboard, neither of them drawn.
"""

import re
from pathlib import Path

import pytest
import yaml

from travel_agency import event_types

CHAPTER = Path(__file__).parent.parent
FRAGMENTS = Path("/compose")  # mounted by compose.tests.yaml
STACKS = [CHAPTER / "compose.yaml", CHAPTER / "compose.integration.yaml"]
FILES = [*STACKS, *sorted(FRAGMENTS.glob("*.yaml"))]
# The integration gate's settings in place of the reader's `.env`: the scripted LLM.
MODEL_SETTINGS = {"LLM_MODEL", "OPENAI_API_BASE", "OPENAI_API_KEY"}
# The three components calling a model, each under a model name of its own in the gate.
AGENTS = ("booking-agent", "planner", "front-desk")
# The reader's settings of the three agents, read from `.env` alone.
READERS_SETTINGS = {
    "LLM_MODEL",
    "BOOKING_MODEL",
    "PLANNER_MODEL",
    "FRONT_DESK_MODEL",
    "LLM_FALLBACK_MODEL",
    "BOOKING_FALLBACK_MODEL",
    "PLANNER_FALLBACK_MODEL",
    "FRONT_DESK_FALLBACK_MODEL",
    "BOOKING_PROPOSING_CAP",
    "PLANNER_RANK_ROWS",
    "LLM_TEMPERATURE",
    "LLM_REASONING_EFFORT",
    "LLM_TIMEOUT_SECONDS",
}
# A prompt version, and the behaviour flags of design 06, switched on by later chapters.
NOT_IN_CHAPTER_4 = {
    "PROMPT_VERSION",
    "EMAIL_OUTREACH_ENABLED",
    "INTERRUPTING_ENABLED",
    "PREFERENCES_ENABLED",
    "RESERVATION_ENABLED",
    "OUTBOX_ENABLED",
    "SCHEDULER_ADAPTER",
    "POLICY_ENABLED",
    "SAGA_ENABLED",
    "IDEMPOTENCY_ADAPTER",
}
# Each reader of a store, by the preparation step creating its tables.
PREPARED_BY = {
    "booking-agent": "booking-agent-prepare",
    "trips-view": "booking-agent-prepare",
    "front-desk": "front-desk-prepare",
    "chat-channel": "front-desk-prepare",
}
# The model's service in each file, waited for by an agent and no part of the comparison.
MODELS = {"ollama", "ollama-gpu", "scripted-llm"}
# The keys of a service allowed to differ between the chapter and the gate, besides the model
# settings in `environment` and the model's services in `depends_on`: the reader's `.env` and
# the host's address for an Ollama on the host (`env_file`, `extra_hosts`), and the host port.
ALLOWED = {"env_file", "extra_hosts", "ports"}


def services_of(path: Path) -> dict:
    return yaml.safe_load(path.read_text()).get("services", {})


def one_shot(name: str, service: dict) -> bool:
    """A demo script or a test run, started once, or a component's preparation step."""
    return bool({"demo", "tests"} & set(service.get("profiles", []))) or name.endswith("-prepare")


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
def test_long_running_services_restart_after_a_failure_and_one_shot_services_do_not(path):
    services = services_of(path)
    assert services, f"{path} defines no service"
    for name, service in services.items():
        if one_shot(name, service):
            assert "restart" not in service, f"{name} runs once and must not be started again"
        else:
            assert service.get("restart") == "on-failure", f"{name} lacks restart: on-failure"


@pytest.mark.parametrize("path", STACKS, ids=lambda path: path.name)
def test_every_reader_of_a_store_waits_for_the_step_creating_its_tables(path):
    services = services_of(path)
    for reader, step in PREPARED_BY.items():
        waits = services[reader]["depends_on"].get(step)
        assert waits == {"condition": "service_completed_successfully"}, f"{reader} on {step}"


@pytest.mark.parametrize("path", STACKS, ids=lambda path: path.name)
def test_a_preparation_step_runs_its_components_image_on_the_components_tables(path):
    services = services_of(path)
    for component, module in (("booking-agent", "booking_agent"), ("front-desk", "front_desk")):
        step = services[f"{component}-prepare"]
        assert step["build"] == services[component]["build"], component
        assert step["command"] == ["python", "-m", f"{module}.prepare"], component
        for setting in ("STATE_STORE_URL", "STATE_STORE_SCHEMA", "STATE_STORE_TABLE"):
            ours = step["environment"][setting]
            assert ours == services[component]["environment"][setting], f"{component}: {setting}"


@pytest.mark.parametrize("path", STACKS, ids=lambda path: path.name)
def test_one_replica_of_each_component(path):
    for name, service in services_of(path).items():
        assert service.get("deploy", {}).get("replicas", 1) == 1, name
        assert "scale" not in service, name


def test_the_chat_channel_and_the_dashboard_alone_publish_a_host_port():
    services = services_of(CHAPTER / "compose.yaml")
    published = {name: service["ports"] for name, service in services.items() if "ports" in service}
    assert published == {
        "chat-channel": ["8000:8000"],
        "event-dashboard": ["127.0.0.1:8088:8000"],
    }


def compared(name: str, service: dict) -> dict:
    """A service as the comparison reads it: without the keys of `ALLOWED`, the model settings,
    and the model's services; and for the audit consumer, without its volume, a directory of the
    host in the chapter and a volume of the project in the gate."""
    kept = {key: value for key, value in service.items() if key not in ALLOWED}
    if "environment" in kept:
        kept["environment"] = {
            k: v for k, v in kept["environment"].items() if k not in MODEL_SETTINGS
        }
    if "depends_on" in kept:
        kept["depends_on"] = {k: v for k, v in kept["depends_on"].items() if k not in MODELS}
    if name == "audit-consumer":
        kept.pop("volumes", None)
    return kept


def test_the_integration_gate_runs_the_components_as_the_chapter_defines_them():
    """Each component is the same whole service in both files, apart from the differences
    allowed, so the gate certifies the stack run by the reader; and the gate publishes no host
    port."""
    chapter = services_of(CHAPTER / "compose.yaml")
    gate = services_of(CHAPTER / "compose.integration.yaml")
    shared = sorted(set(chapter) & set(gate))
    assert shared == [
        "airline-reservation-system",
        "audit-consumer",
        "booking-agent",
        "booking-agent-prepare",
        "chat-channel",
        "front-desk",
        "front-desk-prepare",
        "hotel-reservation-system",
        "planner",
        "trips-view",
    ]
    for name in shared:
        assert compared(name, chapter[name]) == compared(name, gate[name]), name
        assert not gate[name].get("ports"), f"{name} publishes a host port in the gate"


def test_the_gate_puts_the_scripted_llm_in_the_place_of_each_agents_model():
    """Each agent reads the scripted LLM under a model name of its own, and nothing of the
    reader's `.env`."""
    gate = services_of(CHAPTER / "compose.integration.yaml")
    for name in AGENTS:
        environment = gate[name]["environment"]
        assert MODEL_SETTINGS <= set(environment), name
        assert environment["LLM_MODEL"] == f"openai/{name}"
        assert environment["OPENAI_API_BASE"] == "http://scripted-llm:8000/v1"
        assert gate[name]["depends_on"]["scripted-llm"] == {"condition": "service_healthy"}
    assert not any("env_file" in service for service in gate.values())


def test_the_readers_settings_reach_the_agents_from_env():
    """The model of each agent, its fallback, and the settings of the model calls are read from
    the repository's `.env`, and no compose file sets one."""
    chapter = services_of(CHAPTER / "compose.yaml")
    for name in AGENTS:
        assert chapter[name]["env_file"] == [{"path": "../../.env", "required": False}], name
        assert not READERS_SETTINGS & set(chapter[name].get("environment", {})), name


@pytest.mark.parametrize("path", STACKS, ids=lambda path: path.name)
def test_no_prompt_version_and_no_behaviour_flag(path):
    for name, service in services_of(path).items():
        assert not NOT_IN_CHAPTER_4 & set(service.get("environment", {})), name


def test_the_audit_consumers_contexts_are_one_list_of_contexts_of_the_event_types():
    """Both files set one list, no name stands in it twice, and each name is the context of an
    event type: a context left out of the list, or one named wrongly, fails here or at start."""
    contexts = {
        value.partition(".")[0]
        for name, value in vars(event_types).items()
        if name.isupper() and isinstance(value, str)
    }
    lists = [
        services_of(path)["audit-consumer"]["environment"]["AUDIT_CONTEXTS"] for path in STACKS
    ]
    assert lists[0] == lists[1]
    named = lists[0].split(",")
    assert len(named) == len(set(named)), named
    assert set(named) <= contexts, set(named) - contexts


def test_the_audit_record_is_written_to_a_directory_named_by_a_variable_data_by_default():
    chapter = services_of(CHAPTER / "compose.yaml")
    assert chapter["audit-consumer"]["volumes"] == ["${AUDIT_DIR:-./data}:/data"]


def test_every_suite_of_the_tests_file_runs_in_the_test_script():
    suites = set(services_of(CHAPTER / "compose.tests.yaml"))
    tests = {name for name in suites if name.startswith("tests-")}
    script = (CHAPTER / "test.sh").read_text()
    listed = set(re.findall(r"^ +(tests-[a-z-]+)$", script, flags=re.MULTILINE))
    assert listed == tests


# The demo's four acts, each a service of its own under the `demo` profile: the customer of
# Acts 1 and 2 with its goal, and the two fixed acts.
ACTS = {
    "demo": ["python", "customer.py", "a_trip_in_one_chat"],
    "demo-parties": ["python", "customer.py", "two_parties"],
    "demo-redelivered": ["python", "delivered_twice.py"],
    "demo-other-trip": ["python", "another_customers_trip.py"],
}
CUSTOMERS = ("demo", "demo-parties")  # the two acts whose customer asks a model
# LiteLLM's two tables read from its package, so that an import asks the network for nothing.
LITELLM_LOCAL = {
    "LITELLM_LOCAL_MODEL_COST_MAP": "True",
    "LITELLM_LOCAL_ANTHROPIC_BETA_HEADERS": "True",
}


def test_each_act_is_a_one_shot_service_of_the_demo_profile_in_the_python_image():
    services = services_of(CHAPTER / "compose.yaml")
    demos = {name for name, service in services.items() if "demo" in service.get("profiles", [])}
    assert demos == set(ACTS)
    for name, command in ACTS.items():
        act = services[name]
        assert act["profiles"] == ["demo"], name
        assert act["build"] == {"context": "../..", "dockerfile": "docker/python.Dockerfile"}, name
        assert act["command"] == command, name
        assert (act["volumes"], act["working_dir"]) == ([".:/chapter"], "/chapter"), name
        assert "restart" not in act, name
        environment = act["environment"]
        assert environment["KAFKA_BOOTSTRAP_SERVERS"] == "kafka:9092", name
        assert environment["CHAT_CHANNEL_URL"] == "http://chat-channel:8000", name
        assert act["depends_on"]["chat-channel"] == {"condition": "service_healthy"}, name


def test_the_customers_acts_read_the_readers_model_from_env_as_the_agents_do():
    """The customer's model is `LLM_MODEL`, with the reader's key and base address, from `.env`
    alone; it waits for a local model where one is enabled, and LiteLLM reads its tables from
    its package."""
    services = services_of(CHAPTER / "compose.yaml")
    for name in CUSTOMERS:
        act = services[name]
        assert act["env_file"] == [{"path": "../../.env", "required": False}], name
        assert act["extra_hosts"] == services["front-desk"]["extra_hosts"], name
        assert not READERS_SETTINGS & set(act["environment"]), name
        assert LITELLM_LOCAL.items() <= act["environment"].items(), name
        for model in ("ollama", "ollama-gpu"):
            waits = act["depends_on"][model]
            assert waits == {"condition": "service_healthy", "required": False}, (name, model)


def test_the_fixed_acts_read_no_env_and_name_no_model():
    services = services_of(CHAPTER / "compose.yaml")
    for name in set(ACTS) - set(CUSTOMERS):
        act = services[name]
        assert "env_file" not in act, name
        assert not (READERS_SETTINGS | MODEL_SETTINGS) & set(act["environment"]), name
        assert not {"ollama", "ollama-gpu"} & set(act["depends_on"]), name
    # Act 4 reads Anna's trips from TripsView.
    assert services["demo-other-trip"]["environment"]["TRIPS_VIEW_URL"] == "http://trips-view:8000"
    assert services["demo-other-trip"]["depends_on"]["trips-view"] == {
        "condition": "service_healthy"
    }


def test_the_chapters_own_tests_import_litellm_with_no_network():
    tests = services_of(CHAPTER / "compose.tests.yaml")["tests-chapter"]
    assert LITELLM_LOCAL.items() <= tests["environment"].items()


# Every service opening the broker and drawn as a receiver on the dashboard. The audit consumer
# and the dashboard open the broker too, and are left without the setting: neither is drawn.
REPORTING = ["booking-agent", "planner", "front-desk", "chat-channel", *ACTS]
NOT_REPORTING = ["audit-consumer", "event-dashboard"]


def test_the_event_dashboard_runs_behind_its_profile_on_the_audit_consumers_contexts():
    services = services_of(CHAPTER / "compose.yaml")
    dashboard = services["event-dashboard"]
    assert dashboard["profiles"] == ["dashboard"]
    assert dashboard["build"] == {
        "context": "../..",
        "dockerfile": "components/event_dashboard/Dockerfile",
    }
    contexts = services["audit-consumer"]["environment"]["AUDIT_CONTEXTS"]
    assert dashboard["environment"]["DASHBOARD_CONTEXTS"] == contexts


@pytest.mark.parametrize("name", REPORTING)
def test_a_service_opening_the_broker_reports_each_event_received(name):
    services = services_of(CHAPTER / "compose.yaml")
    assert services[name].get("environment", {}).get("REPORT_RECEIVED_EVENTS") == "1", name


@pytest.mark.parametrize("name", NOT_REPORTING)
def test_the_audit_consumer_and_the_dashboard_report_nothing(name):
    """Neither carries the setting in its environment, and neither reads an `env_file`, where
    the setting could be set out of this file's sight."""
    service = services_of(CHAPTER / "compose.yaml")[name]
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
# The services of the README's acts: every service of compose.yaml but the event dashboard,
# started by no act.
DEMOS_SERVICES = sorted(set(services_of(CHAPTER / "compose.yaml")) - {"event-dashboard"})
# Each model caller of the demos, by the variable naming its own model, read before LLM_MODEL:
# the three agents, and the customer of Acts 1 and 2, which reads LLM_MODEL alone.
DEMO_MODELS = {
    "booking-agent": "BOOKING_MODEL",
    "planner": "PLANNER_MODEL",
    "front-desk": "FRONT_DESK_MODEL",
    "demo": None,
    "demo-parties": None,
}


def test_the_demos_run_the_readmes_services_as_the_chapter_defines_them():
    """Every service of the README's acts is extended from compose.yaml, so the demos certify the
    stack run by the reader; the scripted model is the one service of their own."""
    services = DEMOS["services"]
    assert sorted(services) == sorted([*DEMOS_SERVICES, "scripted-llm"])
    for name in DEMOS_SERVICES:
        assert services[name]["extends"] == {"file": "compose.yaml", "service": name}, name
    assert services["scripted-llm"]["restart"] == "on-failure"
    assert services["scripted-llm"]["build"]["dockerfile"] == "components/scripted_llm_sim/Dockerfile"


def test_the_demos_put_the_scripted_model_in_place_of_each_model_and_read_no_env_file():
    """Each model caller differs by its model settings alone: the scripted model under a name of
    its own, the caller's own model variable emptied, and no `.env`; and it waits for the scripted
    model in place of a local one, beside its other waits."""
    chapter = services_of(CHAPTER / "compose.yaml")
    for name, own in DEMO_MODELS.items():
        service = DEMOS["services"][name]
        environment = service["environment"]
        model = "customer" if own is None else name
        assert environment["LLM_MODEL"] == f"openai/{model}", name
        assert environment["OPENAI_API_BASE"] == "http://scripted-llm:8000/v1", name
        assert set(environment) == MODEL_SETTINGS | ({own} if own else set()), name
        if own:
            assert environment[own] == "", name  # a reader's setting never reaches it
        assert service["env_file"] == [], name  # emptied with `!reset`
        waits = {k: v for k, v in chapter[name]["depends_on"].items() if k not in MODELS}
        assert service["depends_on"] == {
            **waits,
            "scripted-llm": {"condition": "service_healthy"},
        }, name
    for name, service in DEMOS["services"].items():
        if name not in DEMO_MODELS:
            assert set(service) <= {"extends", "ports", "restart", "build"}, name
    assert DEMOS["include"] == ["../../compose/kafka.yaml", "../../compose/postgres.yaml"]


def test_the_demos_are_a_project_of_their_own_and_publish_no_host_port():
    assert DEMOS["name"] == "ch04-demos"
    assert DEMOS["services"]["chat-channel"]["ports"] == []  # emptied with `!reset`
    assert not any(service.get("ports") for service in DEMOS["services"].values())
