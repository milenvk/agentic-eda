"""The scripted LLM, in the place of the model provider of the three agents.

The simulator's address is `SCRIPTED_LLM_URL`, read at each request, so the module can be
imported where no simulator runs. A test loads the rules of a scenario and reads back every
request answered or refused. Each rule matches the request of one component by texts of its own:

- the Front Desk's turns by the customer's last message opening the turn's first request,
  followed there by nothing but a fact stored after it, at its place in the log, behind the update
  of a move where the fact is told on another channel, and by the tool's answer, the last message of
  the request after a tool call. A turn reading a trip before changing it is matched by both: its
  change answers the read's answer in the turn opened by the customer's message
  (`read_then_change`). Every rule of the Front Desk answers any number of requests (`times` null),
  so that a turn run again is answered the same and leaves no request unanswered;
- the Planner's translation and ranking steps, matched by the typed answer's schema, each
  answered for every plan with no filter and no order so code's own order stands;
- the Booking agent's three turns, matched by the tools offered in each (`scope_wishes`;
  `merge_wishes`; `present` and `request_clarification`). Its answers are written as Chapter
  3's gate writes them: every wish of a scope states who asks it and how strong it is, an added
  or changed wish gives words, and where an item is new or changed, the merge answer writes
  every wish on items in force into `changed`, with an answer for every item of the trip.

The answers are composed from the content of each request, never from the fare codes of a day:
where a proposing answer needs codes, the walk reads them from the plans of its own run before
the turn asks, and loads the rule then.

A run on a real model sets no `SCRIPTED_LLM_URL`, or sets it empty: loading rules then does
nothing, and the steps and checks resting on the scripted model's answers or its record of
requests are passed over (`scripted_only`).
"""

import functools
import json
import os
import urllib.request
from collections.abc import Callable, Sequence


FRONT_DESK, BOOKING, PLANNER = "front-desk", "booking-agent", "planner"


def says(model: str, answer: dict, **rule) -> dict:
    """A rule answering with text: `answer` is the text's JSON, or a reply of the Front Desk."""
    content = answer if isinstance(answer, str) else json.dumps(answer)
    return {"model": model, "answer": {"content": content}, **rule}


def calls(model: str, tool: str, arguments: dict, **rule) -> dict:
    """A rule answering with one call of a tool."""
    call = {"name": tool, "arguments": arguments}
    return {"model": model, "answer": {"tool_calls": [call]}, **rule}


def answering() -> bool:
    """Whether a scripted model answers in this run: its address, `SCRIPTED_LLM_URL`, is set."""
    return bool(os.environ.get("SCRIPTED_LLM_URL"))


def scripted_only[**P, T](steps: Callable[P, T]) -> Callable[P, T | None]:
    """Steps or checks resting on the scripted model's answers or on its record of requests: run
    where a scripted model answers, and passed over on a real model, with a line naming them."""

    @functools.wraps(steps)
    def run(*args: P.args, **kwargs: P.kwargs) -> T | None:
        if answering():
            return steps(*args, **kwargs)
        print(f"passed over on a real model: {steps.__name__}")
        return None

    return run


def scripted(method: str, path: str, body=None) -> dict:
    if not answering():
        raise RuntimeError("no scripted model answers in this run: SCRIPTED_LLM_URL is unset")
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        os.environ["SCRIPTED_LLM_URL"] + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


def script(rules: list[dict]) -> None:
    """Start a scenario: these rules and an empty record. Nothing on a real model."""
    if answering():
        scripted("PUT", "/rules", rules)


def also(rules: list[dict], ahead: list[dict] = ()) -> None:
    """Add rules once their answers can be written, ahead of the ones loaded. The Front Desk's
    reply rules are added again in front of them, so they stand first (`replies`), behind the
    rules `ahead` alone: those of a turn reading a trip before changing it, each fitting that
    turn alone (`read_then_change`). Nothing on a real model."""
    if answering():
        scripted("POST", "/rules", [*ahead, *replies(), *rules])


def record() -> dict:
    return scripted("GET", "/requests")


def unanswered() -> list[dict]:
    return record()["unanswered"]


def answered(model: str) -> list[dict]:
    """The requests of one component answered so far, in order."""
    return [r for r in record()["answered"] if r["model"] == model]


def holding(
    model: str,
    *texts: str,
    tools: Sequence[str] | None = None,
    answer_schema: str | None = None,
) -> list[dict]:
    """The requests of one component answered so far holding every text given, and, where
    given, offering the tools named or asking for the answer schema named."""
    return [
        r
        for r in answered(model)
        if (tools is None or set(r["tools"]) == set(tools))
        and (answer_schema is None or r.get("answer_schema") == answer_schema)
        and all(any(text in str(m.get("content")) for m in r["messages"]) for text in texts)
    ]


# --- the Front Desk


# The calls of the log, standing for a fact, a note of the agency's system or a move to another
# channel: a fact stored after the customer's last message stands after it in the turn's request,
# behind the update of a move where it is told on another channel.
LOG_CALLS = [
    "booking_desk_update",
    "destination_desk_update",
    "support_desk_update",
    "agency_system_update",
    "channel_update",
]


def opens(request: dict, text: str) -> bool:
    """Whether a request opens a turn answering the customer's messages, the last of them `text`:
    the message is the request's last of the user's, followed by nothing but the log's own
    calls. A turn's later requests end with its own calls' answers."""
    messages = request["messages"]
    users = [n for n, m in enumerate(messages) if m.get("role") == "user"]
    if not users or messages[users[-1]].get("content") != text:
        return False
    return all(
        m.get("role") == "tool"
        or not m.get("content")
        and all(c["function"]["name"] in LOG_CALLS for c in m.get("tool_calls") or [])
        for m in messages[users[-1] + 1 :]
    )


def turns_of(text: str, among: str = "answered") -> list[dict]:
    """The first requests of the Front Desk's turns answering a customer's message, answered or
    refused."""
    return [r for r in record()[among] if r["model"] == FRONT_DESK and opens(r, text)]


# The Front Desk's words after a tool's answer. Code's records are entries of their own, and
# each request sent is a `sent` item of the entry holding these words, never a line of them.
REPLY = "Thank you. The answer follows in a later message."


def replies() -> list[dict]:
    """The Front Desk's replies after the tools' answers, read by their fields: a request passed
    on (`sent_to`), an option set as the choice awaiting (`confirmed_by`), a trip read. Loaded
    first, so no rule of a customer's message answers a tool's answer holding the same words."""
    return [
        says(FRONT_DESK, REPLY, last_contains=['"sent_to"'], times=None),
        says(FRONT_DESK, REPLY, last_contains=['"confirmed_by"'], times=None),
        says(FRONT_DESK, REPLY, last_contains=['"requirements_revision"'], times=None),
    ]


def opening(text: str) -> dict:
    """The match of a turn's first request answering the customer's messages, the last of them
    holding `text`."""
    return {"opening": [text], "after_opening": LOG_CALLS}


def on_message(text: str, tool: str | None = None, reply: str | None = None, **arguments) -> dict:
    """The Front Desk's rule for a customer's message: a call of the tool, or a reply alone."""
    if tool is None:
        return says(FRONT_DESK, reply, **opening(text), times=None)
    return calls(FRONT_DESK, tool, arguments, **opening(text), times=None)


def read_then_change(text: str, trip_reference: str, **arguments) -> list[dict]:
    """The Front Desk's rules for a customer's message answered by a change replacing a part of
    the trip. A `change_trip` call holding a `replace` needs a read of the trip in an earlier
    model request of the turn, so the turn calls `get_trip` on the message, then `change_trip`
    with the arguments given on the read's answer. The rule of the change fits the read's answer
    by the turn's opening message too, so it fits this turn alone, and it must stand before the
    general reply after a read (`replies`), which fits every read: load these rules `ahead`."""
    read = {"opening": [text], "after_opening": [*LOG_CALLS, "get_trip"]}
    changing = {"trip_reference": trip_reference, **arguments}
    return [
        calls(
            FRONT_DESK,
            "change_trip",
            changing,
            last_contains=['"requirements_revision"'],
            **read,
            times=None,
        ),
        on_message(text, "get_trip", trip_reference=trip_reference),
    ]


# --- the Planner

TRANSLATION_SCHEMA, RANKING_SCHEMA = "Translation", "Ranking"
FLIGHTS_ITEM = "journey 1: "  # code's line opening a flights item's description
# A translation naming no filter, no soft requirement and no order, and a ranking naming no row:
# code's own order stands, and the plan says the rows were not ranked.
NO_TRANSLATION = {"hard": [], "soft": [], "order": [], "does_not_matter": []}


def planner() -> list[dict]:
    """The Planner's rules, for every item of every trip."""
    return [
        says(PLANNER, NO_TRANSLATION, answer_schema=TRANSLATION_SCHEMA, times=None),
        says(PLANNER, {"order": []}, answer_schema=RANKING_SCHEMA, times=None),
    ]


def flights_later(seconds: float, *texts: str) -> list[dict]:
    """The translation of a flights item holding the texts given, taking the seconds given: the
    other items are planned first. Loaded ahead of `planner()`."""
    return [
        says(
            PLANNER,
            NO_TRANSLATION,
            answer_schema=TRANSLATION_SCHEMA,
            contains=[FLIGHTS_ITEM, *texts],
            times=None,
            delay_seconds=seconds,
        )
    ]


def flights_translated(*texts: str) -> list[dict]:
    """The flights translations answered so far holding every text given."""
    return holding(PLANNER, FLIGHTS_ITEM, *texts, answer_schema=TRANSLATION_SCHEMA)


# --- the Booking agent

SCOPE_TOOLS = ["scope_wishes"]
MERGE_TOOLS = ["merge_wishes"]
PROPOSE_TOOLS = ["present", "request_clarification"]

# The tools offered by each turn: the proposing turn is one pass, with no tool but its two ends.
TURNS = {
    ("scope_wishes",): "scope",
    ("merge_wishes",): "merge",
    ("present", "request_clarification"): "propose",
}


def booking_turns() -> list[str]:
    """The turn of each request of the Booking agent answered so far, by the tools offered in it;
    a request offering other tools is named by them, and fails every test comparing turns."""
    return [TURNS.get(tuple(sorted(r["tools"])), f"tools {r['tools']}") for r in answered(BOOKING)]


def proposing_requests(*texts: str) -> list[dict]:
    """The proposing requests of the Booking agent answered so far holding every text given."""
    return holding(BOOKING, *texts, tools=PROPOSE_TOOLS)


def wish(text: str, *applies: int, by: list[int], items: int, strength: str = "important") -> dict:
    """A wish as the scoping or merge turn reads it: who asks it, how strong it is, and for each
    of the trip's items whether it applies."""
    answers = [
        {"item": n, "applies": n in applies, "reason": "as written"} for n in range(1, items + 1)
    ]
    return {"wish": text, "asked_by": by, "strength": strength, "scope": "items", "items": answers}


def changed(id: str, *applies: int, by: list[int], items: int, strength: str = "important") -> dict:
    """A wish in force restated by the merge turn under its id, its words kept."""
    restated = wish("", *applies, by=by, items=items, strength=strength)
    return {**restated, "id": id, "wish": None}


def scoping(*wishes: dict, times: int | None = 1) -> dict:
    return calls(BOOKING, "scope_wishes", {"wishes": list(wishes)}, tools=SCOPE_TOOLS, times=times)


def merging(words: str, added=(), restated=(), withdrawn=()) -> dict:
    """The merge rule for a change stating the words given, once."""
    answer = {"added": list(added), "changed": list(restated), "withdrawn": list(withdrawn)}
    return calls(BOOKING, "merge_wishes", answer, tools=MERGE_TOOLS, contains=[words])


def giving_up(id: str, *parties: int) -> dict:
    """An entry of an option's `gives_up`: a wish in force by its id, and the numbers of the
    parties left without it."""
    return {"wish": id, "parties": list(parties)}


def option(fares: list[str], label: str, gives_up: Sequence[dict] = ()) -> dict:
    return {"fares": fares, "label": label, "rationale": "as read", "gives_up": list(gives_up)}


def presenting(
    *options: dict,
    suggestions: Sequence[str] = (),
    contains: Sequence[str] = (),
    times: int | None = 1,
) -> dict:
    """The proposing rule presenting the options given."""
    answer = {"options": list(options), "suggestions": list(suggestions)}
    extra = {"contains": list(contains)} if contains else {}
    return calls(BOOKING, "present", answer, tools=PROPOSE_TOOLS, times=times, **extra)


def asking(question: str, suggestions: list[str], contains: Sequence[str] = ()) -> dict:
    """The proposing rule asking the parties, with the suggestions named by their codes, once."""
    answer = {"question": question, "suggestions": suggestions}
    extra = {"contains": list(contains)} if contains else {}
    return calls(BOOKING, "request_clarification", answer, tools=PROPOSE_TOOLS, **extra)
