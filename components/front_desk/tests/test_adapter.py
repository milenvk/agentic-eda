"""The adapter, the one glue between the Front Desk's records and PydanticAI (design 06, What a
model turn answers and reads, The adapter), and the fact about PydanticAI 2.80.0 it rests on:

- the view's plain shape becomes PydanticAI's messages, each call with its arguments as
  stored, byte for byte;
- a run's new messages become the steps of a `run` entry: each response holding calls, its
  text beside them, each call with its name and its arguments as the model gave them, its
  answer (none for a read), the records written from it, and the position of a later call
  replacing its request; a call sent back by the framework holds its mark, read from the
  framework's typed part, and none of the framework's text; the final words are no step;
- a run with no user prompt continues from a history ending in a request, the user's words or
  a tool's result;
- no module but the adapter and `model.py` imports PydanticAI's message types, and a call part
  is built in those two alone.
"""

import ast
import json
import pathlib

import pytest
from front_desk import adapter, agent
from front_desk.history import Call, Response, Result, Results, Said
from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    RetryInfo,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

PACKAGE = pathlib.Path(adapter.__file__).parent
# The class of each tool of the samples here: a kept answer, or a read.
CLASSES = {"change_trip": "kept", "get_trip": "read"}


def test_the_views_shape_becomes_pydantic_ais_messages_with_the_arguments_as_stored():
    arguments = '{"trip_reference": "QFREML",  "operations": [{"remove": {"stay": 2}}]}'
    view = [
        Said("Move the hotel, please."),
        Response("Reading it.", (Call("fd_2_1", "change_trip", arguments),)),
        Results((Result("fd_2_1", "change_trip", {"sent_to": "booking_desk"}),)),
        Response("Done.", ()),
        Said("Thanks."),
    ]

    shown = adapter.messages(view)

    assert [type(m) for m in shown] == [
        ModelRequest, ModelResponse, ModelRequest, ModelResponse, ModelRequest
    ]  # fmt: skip
    (asked,) = shown[0].parts
    assert isinstance(asked, UserPromptPart) and asked.content == "Move the hotel, please."
    text, called = shown[1].parts
    assert text == TextPart(content="Reading it.")
    assert (called.tool_name, called.tool_call_id, called.args) == (
        "change_trip",
        "fd_2_1",
        arguments,
    )
    # PydanticAI 2.80.0 sends every call's arguments as compact JSON, the turn's own calls too.
    assert called.args_as_json_str() == json.dumps(json.loads(arguments), separators=(",", ":"))
    (answered,) = shown[2].parts
    assert isinstance(answered, ToolReturnPart)
    assert (answered.tool_call_id, answered.content) == ("fd_2_1", {"sent_to": "booking_desk"})
    assert shown[3].parts == [TextPart(content="Done.")]


def test_a_response_with_calls_and_no_text_holds_the_calls_alone():
    called = Response(None, (Call("fd_1_1", "get_trip", "{}"),))
    answered = Results((Result("fd_1_1", "get_trip", {"not_kept": "x"}),))

    shown, _ = adapter.messages([called, answered])

    assert [type(part) for part in shown.parts] == [ToolCallPart]


def sent_back(name: str, id: str, cause: str, content) -> ToolReturnPart:
    """A call sent back by PydanticAI 2.80.0 before its tool ran: the call's own return,
    retried, with the framework's typed cause and its text."""
    return ToolReturnPart(
        name, content, tool_call_id=id, outcome="retried", retry=RetryInfo(cause=cause)
    )


def new_messages() -> list:
    """A run's new messages: text beside two calls, one a read; a call refused by its schema and
    one of an unknown name, each answered by a retry; then the final words."""
    return [
        ModelResponse(
            parts=[
                TextPart(content="Let me look."),
                ToolCallPart("get_trip", '{"trip_reference": "QFREML"}', tool_call_id="p1"),
                ToolCallPart(
                    "change_trip", '{"trip_reference":"QFREML", "reason":"x"}', tool_call_id="p2"
                ),
            ]
        ),
        ModelRequest(
            parts=[
                ToolReturnPart("get_trip", {"status": "proposed", "secret": 7}, tool_call_id="p1"),
                ToolReturnPart("change_trip", {"sent_to": "booking_desk"}, tool_call_id="p2"),
            ]
        ),
        ModelResponse(
            parts=[
                ToolCallPart(
                    "change_trip", {"trip_reference": "QFREML", "b": 2}, tool_call_id="p3"
                ),
                ToolCallPart("no_such_tool", "not json", tool_call_id="p4"),
            ]
        ),
        ModelRequest(
            parts=[
                sent_back("change_trip", "p3", "validation_error", [{"msg": "Wrong."}]),
                sent_back("no_such_tool", "p4", "unknown_tool", "Unknown tool name."),
            ]
        ),
        ModelResponse(parts=[TextPart(content="Passed on.")]),
    ]


def test_a_runs_new_messages_become_steps_with_each_call_as_made():
    steps = adapter.steps(
        new_messages(), classes=CLASSES, records={"p2": [7, 8]}, replaced={"p2": "p3"}
    )

    assert [step.text for step in steps] == ["Let me look.", None]
    calls = [call for step in steps for call in step.calls]
    assert [(c.name, c.arguments) for c in calls] == [
        ("get_trip", '{"trip_reference": "QFREML"}'),
        ("change_trip", '{"trip_reference":"QFREML", "reason":"x"}'),
        ("change_trip", '{"trip_reference": "QFREML", "b": 2}'),
        ("no_such_tool", "not json"),
    ]
    assert calls[0].answer is None  # a read's answer is not kept
    assert calls[1].answer == {"sent_to": "booking_desk"}
    assert calls[1].records == [7, 8] and calls[1].replaced_by == 3
    assert (calls[2].sent_back, calls[3].sent_back) == ("schema_refused", "unknown_tool")
    assert calls[2].answer is None and calls[3].answer is None
    assert all(c.sent_back is None for c in calls[:2])
    assert all(c.replaced_by is None for c in calls if c is not calls[1])


def test_no_text_of_the_frameworks_is_stored_for_a_call_sent_back():
    """The mark is read from the framework's typed part: its text, the validation's details or
    the unknown name's sentence, is kept nowhere in the steps."""
    steps = adapter.steps(new_messages(), CLASSES, {}, {})

    stored = json.dumps([step.model_dump(mode="json") for step in steps])
    assert "Wrong." not in stored and "Unknown tool name." not in stored


@pytest.mark.parametrize("cause", ["model_retry", "unavailable_tool"])
def test_a_call_sent_back_for_a_cause_of_no_mark_raises(cause):
    """No tool of the Front Desk asks for a retry, and none is hidden: a call sent back for a
    cause the enumeration holds no mark for is no call to store with a guess."""
    new = [
        ModelResponse(parts=[ToolCallPart("get_trip", "{}", tool_call_id="p1")]),
        ModelRequest(parts=[sent_back("get_trip", "p1", cause, "Try again.")]),
    ]

    with pytest.raises(ValueError):
        adapter.steps(new, CLASSES, {}, {})


def test_a_deprecated_retry_part_answering_a_call_raises():
    """PydanticAI 2.80.0 answers a call sent back with the call's own return, retried: a
    `RetryPromptPart` answering a call holds no typed cause, so it is refused."""
    new = [
        ModelResponse(parts=[ToolCallPart("get_trip", "{}", tool_call_id="p1")]),
        ModelRequest(parts=[RetryPromptPart("Wrong.", tool_name="get_trip", tool_call_id="p1")]),
    ]

    with pytest.raises(TypeError):
        adapter.steps(new, CLASSES, {}, {})


def test_the_final_words_are_no_step_and_a_run_with_no_call_has_none():
    assert adapter.steps([ModelResponse(parts=[TextPart(content="Hi.")])], CLASSES, {}, {}) == []


def test_a_read_kept_nowhere_holds_none_of_its_values():
    steps = adapter.steps(new_messages(), CLASSES, {}, {})

    stored = json.dumps([step.model_dump(mode="json") for step in steps])
    assert "secret" not in stored and "proposed" not in stored


STAGING = {"request_trip", "change_trip", "take_suggestion", "reject_proposal"}
STAGING |= {"request_inspiration", "request_support"}


def test_every_tool_offered_is_named_kept_or_read_in_one_list_alone():
    assert agent.KEPT == STAGING | {"propose_selection", "confirm_selection"}
    assert agent.READS == {
        "get_trip", "list_customer_trips", "lookup_agency_faq", "read_earlier_messages"
    }  # fmt: skip
    assert agent.KEPT | agent.READS == set(agent.tools.tools)
    assert not agent.KEPT & agent.READS
    assert agent.TOOL_CLASSES == {name: "kept" for name in agent.KEPT} | {
        name: "read" for name in agent.READS
    }


@pytest.mark.parametrize("name", sorted(agent.tools.tools))
def test_a_call_stores_its_tools_class_and_its_answer_where_the_class_is_kept_alone(name):
    """Over every tool of the toolset: the call stores its tool's class, from the two lists,
    and its answer where the class is `kept`, and none otherwise."""
    new = [
        ModelResponse(parts=[ToolCallPart(name, "{}", tool_call_id="p1")]),
        ModelRequest(parts=[ToolReturnPart(name, {"value": "kept?"}, tool_call_id="p1")]),
    ]

    ((made,),) = [step.calls for step in adapter.steps(new, agent.TOOL_CLASSES, {}, {})]
    kept = name in agent.KEPT
    assert made.tool_class == ("kept" if kept else "read")
    assert made.answer == ({"value": "kept?"} if kept else None)


def test_a_call_of_a_tool_named_in_neither_list_raises():
    """A tool added later and named in neither list is no read by default: its call raises."""
    new = [
        ModelResponse(parts=[ToolCallPart("a_tool_named_nowhere", "{}", tool_call_id="p1")]),
        ModelRequest(parts=[ToolReturnPart("a_tool_named_nowhere", "x", tool_call_id="p1")]),
    ]

    with pytest.raises(ValueError, match="a_tool_named_nowhere"):
        adapter.steps(new, agent.TOOL_CLASSES, {}, {})


def test_a_call_sent_back_for_a_name_of_no_tool_holds_no_class():
    calls = [call for step in adapter.steps(new_messages(), CLASSES, {}, {}) for call in step.calls]

    assert [c.tool_class for c in calls] == ["read", "kept", "kept", None]


@pytest.mark.parametrize("outcome", ["failed", "denied", "interrupted", "skipped"])
def test_a_tools_return_of_an_outcome_neither_success_nor_retried_raises(outcome):
    """The framework's outcomes read are named: `success`, the answer, and `retried`, a mark;
    any other outcome raises, and its text is never stored as an answer."""
    new = [
        ModelResponse(parts=[ToolCallPart("change_trip", "{}", tool_call_id="p1")]),
        ModelRequest(
            parts=[ToolReturnPart("change_trip", "Denied.", tool_call_id="p1", outcome=outcome)]
        ),
    ]

    with pytest.raises(ValueError, match=outcome):
        adapter.steps(new, CLASSES, {}, {})


def test_a_view_holding_an_entry_of_no_class_of_the_view_raises():
    with pytest.raises(TypeError, match="str"):
        adapter.messages([Said("Is it ready?"), "an entry of no class of the view"])


@pytest.mark.parametrize(
    "last",
    [Response("Earlier words.", ()), Response(None, (Call("fd_1_1", "get_trip", "{}"),))],
    ids=["words", "a call"],
)
def test_a_view_ending_in_a_response_is_refused(last):
    """The run continues from a history ending in a request: a view ending in the model's own
    response, of words or of calls, is refused before any request."""
    with pytest.raises(ValueError, match="request"):
        adapter.messages([Said("Is it ready?"), last])


@pytest.mark.parametrize("last", ["user", "tool"])
async def test_a_run_with_no_user_prompt_continues_from_a_history_ending_in_a_request(last):
    """The fact relied on by the view, proved on the pinned 2.80.0: the run sends the history as
    it is, with the instructions, and answers."""
    seen = []

    async def model(messages, info: AgentInfo) -> ModelResponse:
        seen.append((messages, info.instructions))
        return ModelResponse(parts=[TextPart(content="Answered.")])

    agent = Agent(FunctionModel(model), output_type=str, instructions="The instructions.")
    view = [Said("Is it ready?")]
    if last == "tool":
        view += [
            Response(None, (Call("fd_2_1", "agency_system_update", "{}"),)),
            Results((Result("fd_2_1", "agency_system_update", {"record_type": "turn_failed"}),)),
        ]

    result = await agent.run(None, message_history=adapter.messages(view))

    assert result.output == "Answered."
    ((messages, instructions),) = seen
    assert instructions == "The instructions."
    assert len(messages) == len(view)
    assert [type(m) for m in result.new_messages()] == [ModelResponse]


def imports_of(path: pathlib.Path) -> set[str]:
    tree = ast.parse(path.read_text())
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
        elif isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
    return found


def test_only_the_adapter_and_model_import_pydantic_ais_message_types():
    importing = sorted(
        path.name for path in PACKAGE.glob("*.py") if "pydantic_ai.messages" in imports_of(path)
    )

    assert importing == ["adapter.py", "model.py"]


def test_a_call_part_is_built_in_the_adapter_and_in_model_alone():
    building = sorted(
        path.name
        for path in PACKAGE.glob("*.py")
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "ToolCallPart"
    )

    assert set(building) == {"adapter.py", "model.py"}
