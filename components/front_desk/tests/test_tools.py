"""The seven tools of the turn other than the trip tools, each called by the scripted model in a
turn of the running Front Desk, its answer read back from the model's next request (design 06,
Conversational Tools 1 to 5, 9 and 12):

- `get_trip` and `list_customer_trips` show trips by reference, never by id; a reference of
  another customer's trip, or a string that is no reference, is a tool message; a `TripsView`
  that does not answer in time, or answers with an error other than a trip not found, is a
  tool observation, and the turn goes on;
- the trip shown to the model holds its parts in the form taken by an operation, each budget
  by its coverage and each limit passed with its coverage in the form of its key, joins no
  limit to a budget in force, and numbers no budget; it shows each suggestion by its number,
  label and summary, without its requirements; it holds the wishes in force, each under its
  id with the numbers of the parties asking it, and each wish given up by an option as the
  option holds it; and a plan is shown apart from every option;
- `lookup_agency_faq` answers the topic chosen by the model among its entries and none, with
  no model call of its own and no word of the customer's read, and states no fee and no term
  not shown by the agency's messages; `reject_proposal`,
  `request_inspiration` and `request_support` stage their requests, or stage nothing and say
  what is wrong.
"""

import ast
import json
import pathlib
import typing

import pytest
import scripted
from agentic_eda.publishing import derived_id
from conftest import ANNA, DAVID, SOURCE
from facts import (
    TRIP_ID,
    everything,
    given_up,
    items,
    kinds,
    option,
    passed,
    requirements,
    suggestion,
    the_picks,
    wish,
)
from front_desk import agent, sentences
from front_desk import trips as shown
from scripted import call
from travel_agency.reference import trip_reference
from trips_read import REFERENCE, budget, limit, plan, proposal, trip_read

RECEIVED = "customer.MessageReceived"
SAID = "Hello, a question about my trips."


def answer_of(message: dict):
    """A tool's answer as the model read it: JSON where it is JSON, else the text."""
    try:
        return json.loads(message["content"])
    except json.JSONDecodeError:
        return message["content"]


async def a_turn(talking, *calls, said: str = SAID, id: str = "chat-1") -> list:
    """One message of Anna's: the scripted model calls the tools given in one response, then
    answers with text. Returns the tools' answers, in order, as the model read them."""
    scripted.script(
        scripted.answers(*calls, last_contains=[said]),
        scripted.says("Here is what I found."),
    )
    await talking.say(ANNA, said, id)
    await talking.settled()
    assert talking.broker.failed == [] and talking.broker.unprocessable == []
    first, second = scripted.requests()
    return [answer_of(m) for m in second["messages"] if m.get("role") == "tool"]


def received(talking) -> str:
    (event,) = talking.broker.of_type(RECEIVED)
    return event.id


def staged(talking, event_type: str) -> list:
    return [event for event in talking.broker.of_type(event_type)]


# --- list_customer_trips and get_trip


async def test_list_customer_trips_returns_each_trip_by_its_reference_and_status_with_no_id(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read())
    trips.add(ANNA, 4818, trip_read(trip_id=4818, status="planning"))
    trips.add(DAVID, 4819, trip_read(trip_id=4819, customer_id=DAVID))

    (listed,) = await a_turn(talking, call("list_customer_trips"))

    assert [(t["trip_reference"], t["status"]) for t in listed["trips"]] == [
        (REFERENCE, "proposed"),
        (trip_reference(4818), "planning"),
    ]
    text = json.dumps(listed)
    assert "trip_id" not in text and str(TRIP_ID) not in text and "customer_id" not in text
    first = listed["trips"][0]
    assert first["parties"] == [{"party": ANNA, "name": "Anna"}, {"party": DAVID, "name": "David"}]
    assert [each["flights"] for each in first["flights"]] == [1]
    assert [(each["stay"], each["parties"]) for each in first["stays"]] == [
        (2, [ANNA, DAVID]),
        (3, [ANNA, DAVID]),
    ]
    assert set(first) == {"trip_reference", "status", "parties", "flights", "stays"}
    assert trips.calls == [("list_customer_trips", ANNA)]


async def test_get_trip_shows_the_trip_under_its_reference_with_no_id_and_no_next_number(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, [option(1, the_picks())])]))

    (trip,) = await a_turn(talking, call("get_trip", trip_reference=REFERENCE))

    assert trip["trip_reference"] == REFERENCE and trip["status"] == "proposed"
    for absent in ("trip_id", "customer_id", "next_item", "next_party"):
        assert absent not in trip
    (shown_proposal,) = trip["proposals"]
    assert shown_proposal["proposal_reference"] == f"{REFERENCE}-1"
    assert [each["flights"] for each in trip["flights"]] == [1]
    assert [each["stay"] for each in trip["stays"]] == [2, 3]
    assert [each["party"] for each in trip["parties"]] == [ANNA, DAVID]
    assert trips.calls == [("get_trip", ANNA, TRIP_ID, False)]


async def test_get_trip_with_another_customers_reference_returns_a_tool_message(talking, trips):
    trips.add(DAVID, TRIP_ID, trip_read(customer_id=DAVID))

    (answer,) = await a_turn(talking, call("get_trip", trip_reference=REFERENCE))

    assert answer == {
        "cause": "no_such_trip",
        "error": f"No trip of this customer has the reference {REFERENCE}.",
    }
    assert talking.broker.of_type("customer.ChatFrontDeskSent")


async def test_get_trip_with_a_string_that_is_no_reference_returns_a_tool_message(talking, trips):
    (answer,) = await a_turn(talking, call("get_trip", trip_reference="my Lisbon trip"))

    assert "is no trip reference" in answer["error"]
    assert trips.calls == []


@pytest.mark.parametrize(
    "tool,arguments",
    [("get_trip", {"trip_reference": REFERENCE}), ("list_customer_trips", {})],
)
async def test_a_trips_view_not_answering_in_time_is_a_tool_observation_and_the_turn_goes_on(
    talking, trips, monkeypatch, tool, arguments
):
    monkeypatch.setattr(shown, "TIMEOUT", 0.05)
    trips.delay = 0.5
    trips.add(ANNA, TRIP_ID, trip_read())

    (answer,) = await a_turn(talking, call(tool, **arguments))

    assert answer == {
        "cause": "read_timed_out",
        "error": "TripsView did not answer in time. Try again, or tell the customer.",
    }
    (sent,) = talking.broker.of_type("customer.ChatFrontDeskSent")
    assert sent.data["text"] == "Here is what I found."


@pytest.mark.parametrize(
    "tool,arguments",
    [
        ("get_trip", {"trip_reference": REFERENCE}),
        ("list_customer_trips", {}),
        ("reject_proposal", {"proposal_reference": f"{REFERENCE}-1", "reason": "No."}),
        ("request_support", {"summary": "A", "details": "B", "trip_reference": REFERENCE}),
    ],
)
async def test_a_trips_view_error_other_than_a_trip_not_found_is_a_tool_observation(
    talking, trips, tool, arguments
):
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, [])]))
    trips.failure = shown.Unread("the store is not reachable")

    (answer,) = await a_turn(talking, call(tool, **arguments))

    assert answer == {
        "cause": "read_failed",
        "error": "TripsView could not read the trip now. Try again, or tell the customer.",
    }
    assert "has the reference" not in json.dumps(answer)
    (sent,) = talking.broker.of_type("customer.ChatFrontDeskSent")
    assert sent.data["text"] == "Here is what I found."
    assert talking.broker.of_type("booking.ProposalRejectionRequested") == []
    assert talking.broker.of_type("support.SupportRequested") == []


async def test_the_trip_shown_holds_a_limit_passed_by_its_coverage_and_numbers_no_budget(
    talking, trips
):
    """An earlier proposal passed the soft limit on the stays, a budget no longer in force; the
    budgets in force are one for everything and one stored on items 5, 4, 5, each shown under
    its coverage, its key in an operation."""
    earlier = option(1, the_picks(), broken=[passed(kinds("stay", "stay"), 800, 70)])
    trips.add(
        ANNA,
        TRIP_ID,
        trip_read(
            budgets=[budget(everything(), at_most=limit(3000)), budget(items(5, 4, 5), limit(900))],
            proposals=[proposal(1, [earlier])],
        ),
    )

    (trip,) = await a_turn(talking, call("get_trip", trip_reference=REFERENCE))

    assert trip["budgets"] == [
        {
            "budget": "everything",
            "currency": "USD",
            "at_most": {"amount": "3000.00", "firm": False},
            "at_least": None,
        }
    ]
    assert trip["items_budgets"] == [
        {
            "items_budget": [4, 5],
            "currency": "USD",
            "at_most": {"amount": "900.00", "firm": False},
            "at_least": None,
        }
    ]
    (limit_passed,) = trip["proposals"][0]["options"][0]["broken_limits"]
    assert limit_passed["covers"] == {"kind": "kinds", "kinds": ["stay"]}
    assert (limit_passed["end"], limit_passed["limit"]["amount"]) == ("at_most", "800.00")
    assert "budget" not in json.dumps(trip["proposals"])


async def test_the_trip_shown_holds_a_wish_given_up_as_the_option_holds_it(talking, trips):
    """Its id, its words, the parties asking it, and the parties left without it by number and
    name, with no projection of the Front Desk's own."""
    quiet = wish("w1", "a quiet hotel", by=[ANNA, DAVID], items=[2, 3])
    giving_up = option(1, the_picks(), gives_up=[given_up(quiet, David=DAVID)])
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, [giving_up])]))

    (trip,) = await a_turn(talking, call("get_trip", trip_reference=REFERENCE))

    assert trip["proposals"][0]["options"][0]["gives_up"] == [
        {
            "wish": {
                "id": "w1",
                "words": "a quiet hotel",
                "asked_by": [ANNA, DAVID],
                "applies_to": {"kind": "items", "items": [2, 3]},
                "strength": "important",
            },
            "parties": [{"party": DAVID, "name": "David"}],
        }
    ]


def with_budgets(*budgets):
    """The requirements of `facts`, with the budgets given."""
    return requirements().model_copy(update={"budgets": list(budgets)})


async def test_every_suggestion_is_shown_without_its_requirements(talking, trips):
    """A proposal's suggestion and the open question's suggestion each carry whole
    requirements, a budget among them stored on items 5, 4, 5: each is shown by its number, its
    label, its summary and the wishes withdrawn by it, so no second trip is copied into a change."""
    stored_so = budget(items(5, 4, 5), limit(900))
    offered = suggestion("Cheaper stays", "Stays under 900 USD.", with_budgets(stored_so))
    question = {
        "requirements_revision": 1,
        "cause": "firm budget not met",
        "items": [2],
        "question": "May the stays cost more?",
        "suggestions": [offered.model_dump(mode="json")],
    }
    trips.add(
        ANNA,
        TRIP_ID,
        trip_read(
            proposals=[proposal(1, [], suggestions=[offered])],
            clarification=question,
        ),
    )

    (trip,) = await a_turn(talking, call("get_trip", trip_reference=REFERENCE))

    (in_proposal,) = trip["proposals"][0]["suggestions"]
    (in_question,) = trip["clarification"]["suggestions"]
    for shown_suggestion in (in_proposal, in_question):
        assert shown_suggestion == {
            "suggestion": 1,
            "label": "Cheaper stays",
            "summary": "Stays under 900 USD.",
            "withdrawn_wishes": [],
        }
    assert trip["clarification"]["question"] == "May the stays cost more?"


async def test_the_trip_shown_holds_the_wishes_in_force_each_under_its_id(talking, trips):
    wishes = [
        wish("w1", "a quiet room", by=[ANNA, DAVID], items=[2, 3], strength="must"),
        wish("w2", "no early starts", by=[DAVID], strength="nice to have"),
    ]
    trips.add(ANNA, TRIP_ID, trip_read(wishes=wishes))

    (trip,) = await a_turn(talking, call("get_trip", trip_reference=REFERENCE))

    assert trip["wishes"] == [
        {
            "wish": "w1",
            "words": "a quiet room",
            "asked_by": [ANNA, DAVID],
            "applies_to": {"kind": "items", "items": [2, 3]},
            "strength": "must",
        },
        {
            "wish": "w2",
            "words": "no early starts",
            "asked_by": [DAVID],
            "applies_to": {"kind": "trip"},
            "strength": "nice to have",
        },
    ]
    assert all("wishes" not in item for item in trip["flights"] + trip["stays"])


async def test_plans_asked_for_are_shown_apart_from_every_option(talking, trips):
    """A plan recorded last for an item may answer an earlier revision's brief: it is
    shown under its own key, as found and not proposed, and no proposal's options change."""
    options = [option(1, the_picks())]
    alternative = {"rank": 1, "note": "found by an earlier planning"}
    trips.add(
        ANNA,
        TRIP_ID,
        trip_read(proposals=[proposal(1, options)], plans=[plan(2, [alternative])]),
    )

    (with_plans,) = await a_turn(
        talking, call("get_trip", trip_reference=REFERENCE, include_plans=True)
    )

    (found,) = with_plans["found_by_planning"]
    assert found == {
        "item": 2,
        "alternatives": [alternative],
        "unavailable_reason": None,
        "note": None,
    }
    assert "plans" not in with_plans
    assert (
        with_plans["proposals"]
        == shown.shown_trip(trip_read(proposals=[proposal(1, options)]))["proposals"]
    )
    assert trips.calls == [("get_trip", ANNA, TRIP_ID, True)]


# --- lookup_agency_faq


TOPICS = {
    "fees": "Fees:",
    "cancellation": "Cancellation:",
    "baggage": "Baggage:",
    "booking": "Booking:",
}
NO_ENTRY = "The agency's FAQ holds no entry on that question."


@pytest.mark.parametrize("topic, opening", TOPICS.items())
async def test_the_faq_returns_the_entry_of_the_topic_chosen_with_no_model_call_of_its_own(
    talking, topic, opening
):
    (answer,) = await a_turn(talking, call("lookup_agency_faq", topic=topic))

    assert answer.startswith(opening)
    assert answer == agent.FAQ[topic]
    assert len(scripted.requests()) == 2  # the turn's own two, and none of the tool's


async def test_the_faq_says_so_for_the_topic_of_none_of_its_entries(talking):
    (answer,) = await a_turn(talking, call("lookup_agency_faq", topic="none"))

    assert answer == NO_ENTRY


def test_the_faq_holds_one_entry_a_topic_and_each_entry_differs():
    """Every topic of the tool's parameter has its entry, `none` the entry of no topic, and the
    entry is read by its topic, with no default."""
    assert list(agent.FAQ) == list(typing.get_args(agent.Topic)) == [*TOPICS, "none"]
    assert agent.FAQ["none"] == NO_ENTRY
    assert len(set(agent.FAQ.values())) == len(TOPICS) + 1


def test_every_read_of_a_trip_goes_through_one_function_of_its_refusals():
    """The refusals of a read of `TripsView` (not answered in time, not read, not found) are
    written once: `trips.read` is called by one function of the agent's alone."""
    tree = ast.parse(pathlib.Path(agent.__file__).read_text())
    callers = {
        function.name
        for function in ast.walk(tree)
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "read"
        and getattr(node.func.value, "id", None) == "trips"
    }
    assert callers == {"read_of"}


def test_the_faq_takes_its_topic_from_an_enum_of_its_entries_and_none_and_no_words():
    """The model chooses the topic: no text of the customer's reaches the tool, so no keyword
    is matched."""
    definition = agent.tools.tools["lookup_agency_faq"].tool_def
    parameters = definition.parameters_json_schema

    assert list(parameters["properties"]) == ["topic"]
    assert parameters["required"] == ["topic"]
    assert parameters["properties"]["topic"]["enum"] == [*TOPICS, "none"]


def test_the_faq_tools_description_names_each_topic_in_one_short_phrase():
    description = agent.tools.tools["lookup_agency_faq"].tool_def.description
    named = [line for line in description.splitlines() if line.startswith("- ")]

    assert [line.split(":")[0].removeprefix("- ") for line in named] == [*TOPICS, "none"]
    assert all(len(line.split()) <= 15 for line in named)


def test_the_faqs_booking_topic_names_how_long_prices_are_held():
    """The entry on booking tells that a proposal's prices are held until a stated time, so its
    phrase names it: a question on price holds is of the topic booking, and not of none. The time
    is read with `get_trip`: a proposal told in brief does not show it."""
    description = agent.tools.tools["lookup_agency_faq"].tool_def.description
    (booking,) = [line for line in description.splitlines() if line.startswith("- booking:")]

    assert "and how long prices are held" in booking
    assert "prices are held until a stated time" in agent.FAQ["booking"]


def test_the_faq_sends_a_question_on_a_detail_left_out_in_brief_to_the_read_of_the_trip():
    """A stay's cancellation terms and the validity of the prices stand in a proposal told in full
    alone, so no entry says that a proposal shows them."""
    for topic in ("booking", "cancellation"):
        assert "`get_trip`" in agent.FAQ[topic]
        assert "shows" not in agent.FAQ[topic]


async def test_a_topic_outside_the_enum_is_sent_back_by_the_tools_schema(talking):
    (answer,) = await a_turn(talking, call("lookup_agency_faq", topic="umbrellas"))

    assert isinstance(answer["error"], list)  # PydanticAI's list of the validation errors
    assert NO_ENTRY not in str(answer)


def test_the_faq_states_no_fee_of_the_agency():
    """No fee exists anywhere in the system, and no total holds one."""
    for entry in agent.FAQ.values():
        assert "USD" not in entry and not any(character.isdigit() for character in entry)
        assert "service fee of" not in entry


async def test_the_faq_on_cancellations_names_the_stays_terms_and_nothing_of_the_flights(talking):
    """A read of the trip shows the cancellation terms of each stay; no text tells the fare rules of
    the flights."""
    (answer,) = await a_turn(talking, call("lookup_agency_faq", topic="cancellation"))

    assert answer.startswith("Cancellation:")
    assert "stay" in answer
    for unsaid in ("ticket", "flight", "fare"):
        assert unsaid not in answer.lower()


# --- reject_proposal


async def test_reject_proposal_stages_the_rejection_with_the_trip_the_proposal_and_the_reason(
    talking, trips
):
    trips.add(ANNA, TRIP_ID, trip_read(proposals=[proposal(1, [option(1, the_picks())])]))

    (answer,) = await a_turn(
        talking,
        call("reject_proposal", proposal_reference=f"{REFERENCE}-1", reason="Show me others."),
    )

    (rejection,) = staged(talking, "booking.ProposalRejectionRequested")
    assert rejection.data == {
        "trip_id": TRIP_ID,
        "customer_id": ANNA,
        "proposal": 1,
        "reason": "Show me others.",
    }
    assert (answer["sent_to"], answer["request"], answer["reference"]) == (
        "booking_desk",
        "proposal_rejection",
        f"{REFERENCE}-1",
    )
    assert answer["content"] == {"proposal": f"{REFERENCE}-1"}
    assert "Show me others." not in str(answer)


ANNAS = trip_reference(4818)  # a trip of Anna's, holding one proposal


@pytest.mark.parametrize(
    "reference,cause,refused",
    [
        (f"{REFERENCE}-1", "no_such_proposal",
         sentences.ALL["no_such_proposal"].of(reference=f"{REFERENCE}-1")),
        (f"{ANNAS}-2", "no_such_proposal",
         sentences.ALL["no_such_proposal"].of(reference=f"{ANNAS}-2")),
        (f"{ANNAS}-0", "not_a_proposal_reference",
         sentences.ALL["not_a_proposal_reference"].of(text=f"{ANNAS}-0")),
        ("option 2 of the first one", "not_a_proposal_reference",
         sentences.ALL["not_a_proposal_reference"].of(text="option 2 of the first one")),
    ],
)  # fmt: skip
async def test_reject_proposal_of_another_customer_or_of_no_proposal_stages_nothing(
    talking, trips, reference, cause, refused
):
    """Proposal 1 of David's trip; proposal 2 of Anna's trip, which holds one; a number held by
    no proposal; and a string that is no reference."""
    trips.add(DAVID, TRIP_ID, trip_read(customer_id=DAVID, proposals=[proposal(1, [])]))
    trips.add(ANNA, 4818, trip_read(trip_id=4818, proposals=[proposal(1, [])]))

    (answer,) = await a_turn(
        talking, call("reject_proposal", proposal_reference=reference, reason="No.")
    )

    assert answer == {"cause": cause, "error": refused.text}
    assert staged(talking, "booking.ProposalRejectionRequested") == []


# --- request_inspiration


@pytest.mark.parametrize("origin", [None, "", "  "], ids=["left out", "empty", "blank"])
async def test_request_inspiration_without_an_origin_asks_for_the_city_and_stages_nothing(
    talking, origin
):
    """The model leaves the origin out where the customer named none, and code refuses the call:
    the tool's message asks for the city."""
    asked = {} if origin is None else {"origin": origin}
    (answer,) = await a_turn(
        talking,
        call("request_inspiration", preferences="somewhere warm", budget_usd=2000, **asked),
    )

    assert answer == {
        "cause": "no_origin",
        "error": "The call holds no origin, so nothing was passed on: ask the customer which "
        "city the trip starts from.",
    }
    assert staged(talking, "destination.InspirationRequested") == []


async def test_request_inspiration_refuses_a_budget_of_zero(talking):
    (answer,) = await a_turn(
        talking,
        call("request_inspiration", origin="New York", preferences="warm", budget_usd=0),
    )

    assert "budget" in answer["error"]
    assert staged(talking, "destination.InspirationRequested") == []


@pytest.mark.parametrize("origin", ["unknown", "TBD", "Somewhere"])
async def test_request_inspiration_reads_no_word_of_the_origin_given(talking, origin):
    """No list of words is held against the origin: an origin given is passed on as given."""
    await a_turn(
        talking,
        call("request_inspiration", origin=origin, preferences="warm", budget_usd=2000),
    )

    (request,) = staged(talking, "destination.InspirationRequested")
    assert request.data["origin"] == origin
    assert not hasattr(agent, "PLACEHOLDERS")


def test_request_inspirations_origin_is_optional_in_its_schema():
    parameters = agent.tools.tools["request_inspiration"].tool_def.parameters_json_schema

    assert "origin" not in parameters["required"]
    assert parameters["properties"]["origin"]["default"] is None
    described = " ".join(parameters["properties"]["origin"]["description"].split())
    assert "Left out where the customer has named none." in described


async def test_three_inspiration_calls_of_one_response_stage_three_requests_of_their_own(talking):
    asked = [
        call("request_inspiration", origin="New York", preferences=kind, budget_usd=2000)
        for kind in ("beaches", "mountains", "old towns")
    ]

    answers = await a_turn(talking, *asked)

    requests = staged(talking, "destination.InspirationRequested")
    anchor = received(talking)
    conversations = [derived_id(SOURCE, anchor, "conversation", n) for n in range(3)]
    assert [r.data["conversation_id"] for r in requests] == conversations
    assert [r.data["preferences"] for r in requests] == ["beaches", "mountains", "old towns"]
    assert {r.data["customer_id"] for r in requests} == {ANNA}
    assert [answer["staged"] for answer in answers] == ["new", "new", "new"]
    assert [answer["content"]["origin"] for answer in answers] == ["New York"] * 3


# --- request_support


async def test_request_supports_ticket_id_is_generated_from_the_turn_and_holds_no_customer_id(
    talking,
):
    await a_turn(
        talking,
        call("request_support", summary="A refund", details="The second stay was cancelled."),
    )

    (ticket,) = staged(talking, "support.SupportRequested")
    expected = "sup-" + derived_id(SOURCE, received(talking), "support.ticket", 0)
    assert ticket.data == {  # a trip of none is left out of the event's data
        "ticket_id": expected,
        "customer_id": ANNA,
        "summary": "A refund",
        "details": "The second stay was cancelled.",
    }


async def test_request_support_on_a_trip_of_another_customer_stages_nothing(talking, trips):
    trips.add(DAVID, TRIP_ID, trip_read(customer_id=DAVID))

    (answer,) = await a_turn(
        talking,
        call("request_support", summary="A refund", details="Hm.", trip_reference=REFERENCE),
    )

    assert answer == {
        "cause": "no_such_trip",
        "error": f"No trip of this customer has the reference {REFERENCE}.",
    }
    assert staged(talking, "support.SupportRequested") == []


async def test_request_support_on_the_customers_own_trip_names_the_trip(talking, trips):
    trips.add(ANNA, TRIP_ID, trip_read())

    await a_turn(
        talking,
        call("request_support", summary="A refund", details="Hm.", trip_reference=REFERENCE),
    )

    (ticket,) = staged(talking, "support.SupportRequested")
    assert ticket.data["trip_id"] == TRIP_ID


def test_the_tools_are_the_twelve_of_design_06_by_name():
    """Design 06, Conversational Tools 1 to 12."""
    assert set(agent.tools.tools) == {
        "lookup_agency_faq",
        "list_customer_trips",
        "get_trip",
        "request_inspiration",
        "request_support",
        "request_trip",
        "change_trip",
        "take_suggestion",
        "reject_proposal",
        "propose_selection",
        "confirm_selection",
        "read_earlier_messages",
    }


def test_each_tool_staging_a_request_runs_alone_and_no_reading_tool_does():
    """A tool reading and then staging, or setting the pending selection, runs alone."""
    tools = agent.tools.tools
    assert {name for name, tool in tools.items() if tool.sequential} == {
        "request_inspiration",
        "request_support",
        "reject_proposal",
        "request_trip",
        "change_trip",
        "take_suggestion",
        "propose_selection",
        "confirm_selection",
    }


# --- the client of TripsView, over MCP


def trips_view_server(not_found_by_error: bool = False):
    """An MCP server answering as `TripsView` does: `get_trip` answers `found` and, where the
    customer holds the trip, the trip; with `not_found_by_error`, a trip not found is a tool
    error in the words `TripsView` once used, which the client must not read as not found."""
    from mcp.server import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    server = MCPServer("TripsView")

    @server.tool()
    async def get_trip(customer_id: int, trip_id: int, include_plans: bool = False) -> dict:
        if customer_id != ANNA:
            if not_found_by_error:
                raise ToolError(f"customer {customer_id} has no trip {trip_id}")
            return {"found": False}
        trip = {"trip_reference": trip_reference(trip_id), "include_plans": include_plans}
        return {"found": True, "trip": trip}

    @server.tool()
    async def list_customer_trips(customer_id: int) -> dict:
        return {"trips": [{"trip_reference": REFERENCE}]}

    return server


async def test_the_client_reads_both_tools_over_mcp_and_returns_the_trip_found():
    client = shown.TripsViewClient(trips_view_server())

    assert await client.get_trip(ANNA, TRIP_ID, True) == {
        "trip_reference": REFERENCE,
        "include_plans": True,
    }
    assert await client.list_customer_trips(ANNA) == {"trips": [{"trip_reference": REFERENCE}]}


async def test_the_client_reads_a_trip_not_found_from_the_field_found_as_a_lookup_error():
    client = shown.TripsViewClient(trips_view_server())

    with pytest.raises(LookupError) as raised:
        await client.get_trip(DAVID, TRIP_ID)
    assert not isinstance(raised.value, (shown.Unread, KeyError))
    assert str(raised.value) == f"customer {DAVID} has no trip {TRIP_ID}"


async def test_the_client_reads_no_words_of_an_error_as_a_trip_not_found():
    """A tool error is a read failed, whatever its words: only the field `found` says that the
    customer holds no such trip."""
    client = shown.TripsViewClient(trips_view_server(not_found_by_error=True))

    with pytest.raises(shown.Unread) as raised:
        await client.get_trip(DAVID, TRIP_ID)
    assert not isinstance(raised.value, LookupError)


def answering(answer):
    """An MCP server whose `get_trip` answers `answer`, whatever is asked."""
    from mcp.server import MCPServer

    server = MCPServer("TripsView")

    @server.tool()
    async def get_trip(customer_id: int, trip_id: int, include_plans: bool = False) -> dict:
        return answer

    return server


@pytest.mark.parametrize(
    "answer",
    [
        {},
        {"trip": {"trip_reference": REFERENCE}},
        {"found": "yes", "trip": {"trip_reference": REFERENCE}},
        {"found": 1, "trip": {"trip_reference": REFERENCE}},
        {"found": True},
        {"found": True, "trip": None},
        {"found": True, "trip": "a trip"},
    ],
    ids=[
        "empty",
        "no found",
        "found a word",
        "found a number",
        "no trip",
        "trip null",
        "trip text",
    ],
)
async def test_a_malformed_answer_of_trips_view_is_unread_and_never_a_trip_not_found(answer):
    """`found` must be a bool, and `found: true` must come with a trip: any other answer is a
    read failed, and not a trip of no customer."""
    client = shown.TripsViewClient(answering(answer))

    with pytest.raises(shown.Unread) as raised:
        await client.get_trip(ANNA, TRIP_ID)
    assert not isinstance(raised.value, LookupError)


async def test_the_client_raises_another_error_of_trips_view_as_unread_and_not_as_not_found():
    from mcp.server import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    server = MCPServer("TripsView")

    @server.tool()
    async def get_trip(customer_id: int, trip_id: int, include_plans: bool = False) -> dict:
        raise ToolError("the store is not reachable")

    client = shown.TripsViewClient(server)

    with pytest.raises(shown.Unread, match="the store is not reachable") as raised:
        await client.get_trip(ANNA, TRIP_ID)
    assert not isinstance(raised.value, LookupError)


# --- the descriptions of the selection tools and of the earlier messages, as built


def described(name: str) -> str:
    return " ".join(agent.tools.tools[name].tool_def.description.split())


def test_the_selection_tools_describe_the_state_and_not_the_agencys_last_message():
    """`confirm_selection` reads the choice awaiting, held by code, and no last message, and sends
    it only where every message answered came after its record; `propose_selection` sets a choice
    told by a record beside the model's words, never in their place, confirmed by a later
    message written after that record."""
    proposing, confirming = described("propose_selection"), described("confirm_selection")

    assert "last message" not in confirming and "in place of" not in proposing
    assert "choice awaiting" in confirming and "`outcome`" in confirming
    assert "every message you answer came after its record" in confirming
    assert "written after that record" in proposing and "beside your words" in proposing
    assert "next message" not in proposing


def test_read_earlier_messages_describes_entries_with_their_kind_and_their_channel():
    reading = described("read_earlier_messages")

    assert "kind" in reading and "author" in reading and "channel" in reading
    assert "20 stored entries" in reading
