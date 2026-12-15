"""The scripted LLM, in the place of the model provider of the three agents.

A test loads the rules of a scenario and reads back every request answered or refused. Each rule
matches the request of one component by texts of its own:

- the Front Desk's turns by the customer's message, the last message of the turn's first
  request, and by the tool's answer, the last message of the request after a tool call. Every
  rule of the Front Desk answers any number of requests (`times` null), so that a turn run again
  is answered the same and leaves no request unanswered;
- the Planner's four prompts, each answered for every plan: no filter and no order, so code's
  own order stands;
- the Booking agent's three prompts, the scoping and merge prompts by their first sentences and
  the proposing prompt by a sentence of today's text alone. Its answers are written as Chapter
  3's gate writes them: every wish of a scope states who asks it and how strong it is, an added
  or changed wish gives words, and where an item is new or changed, the merge answer writes
  every wish on items in force into `changed`, with an answer for every item of the trip.

The answers are composed from the content of each request, never from the fare codes of a day:
where a proposing answer needs codes, the walk reads them from the plans of its own run before
the turn asks, and loads the rule then.
"""

import json
import os
import urllib.request

SCRIPTED_LLM = os.environ["SCRIPTED_LLM_URL"]

FRONT_DESK, BOOKING, PLANNER = "front-desk", "booking-agent", "planner"


def says(model: str, answer: dict, **rule) -> dict:
    """A rule answering with text: `answer` is the text's JSON, or a reply of the Front Desk."""
    content = answer if isinstance(answer, str) else json.dumps(answer)
    return {"model": model, "answer": {"content": content}, **rule}


def calls(model: str, tool: str, arguments: dict, **rule) -> dict:
    """A rule answering with one call of a tool."""
    call = {"name": tool, "arguments": arguments}
    return {"model": model, "answer": {"tool_calls": [call]}, **rule}


def scripted(method: str, path: str, body=None) -> dict:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        SCRIPTED_LLM + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


def script(rules: list[dict]) -> None:
    """Start a scenario: these rules and an empty record."""
    scripted("PUT", "/rules", rules)


def also(rules: list[dict]) -> None:
    """Add rules once their answers can be written, ahead of the ones loaded. The Front Desk's
    reply rules are added again in front of them, so they stand first (`replies`)."""
    scripted("POST", "/rules", replies() + rules)


def record() -> dict:
    return scripted("GET", "/requests")


def unanswered() -> list[dict]:
    return record()["unanswered"]


def answered(model: str) -> list[dict]:
    """The requests of one component answered so far, in order."""
    return [r for r in record()["answered"] if r["model"] == model]


def holding(model: str, *texts: str) -> list[dict]:
    """The requests of one component answered so far holding every text given."""
    return [
        r
        for r in answered(model)
        if all(any(text in str(m.get("content")) for m in r["messages"]) for text in texts)
    ]


# --- the Front Desk


def turns_of(text: str, among: str = "answered") -> list[dict]:
    """The first requests of the Front Desk's turns answering a customer's message, answered or
    refused: each request ending with the message itself. A turn's later requests end with a
    tool's answer."""
    return [r for r in record()[among] if r["model"] == FRONT_DESK and r["last_message"] == text]


# The Front Desk's words after a tool's answer. The reply sent opens with code's line for each
# request staged by the turn, before these words; a restating turn sends code's restatement in
# their place.
REPLY = "Thank you. The answer follows in a later message."


def replies() -> list[dict]:
    """The Front Desk's replies after the tools' answers: a request passed on, an option restated,
    a trip read. Loaded first, so no rule of a customer's message answers a tool's answer
    holding the same words."""
    return [
        says(FRONT_DESK, REPLY, last_contains=['"passed_on"'], times=None),
        says(FRONT_DESK, REPLY, last_contains=['"restated"'], times=None),
        says(FRONT_DESK, REPLY, last_contains=['"requirements_revision"'], times=None),
    ]


def on_message(text: str, tool: str | None = None, reply: str | None = None, **arguments) -> dict:
    """The Front Desk's rule for a customer's message: a call of the tool, or a reply alone."""
    if tool is None:
        return says(FRONT_DESK, reply, last_contains=[text], times=None)
    return calls(FRONT_DESK, tool, arguments, last_contains=[text], times=None)


# --- the Planner

TRANSLATE_FLIGHTS = "You prepare one item of a trip for a travel agency: flights"
TRANSLATE_STAYS = "You prepare one item of a trip for a travel agency: a hotel stay"
RANK_FLIGHTS = "You plan one item of a trip for a travel agency: flights"
RANK_STAYS = "You plan one item of a trip for a travel agency: a hotel stay"
# A translation naming no filter, no soft requirement and no order, and a ranking naming no row:
# code's own order stands, and the plan says the rows were not ranked.
NO_TRANSLATION = {"hard": [], "soft": [], "order": [], "does_not_matter": []}


def planner() -> list[dict]:
    """The Planner's rules, for every item of every trip."""
    return [
        says(PLANNER, NO_TRANSLATION, contains=[TRANSLATE_FLIGHTS], times=None),
        says(PLANNER, NO_TRANSLATION, contains=[TRANSLATE_STAYS], times=None),
        says(PLANNER, {"order": []}, contains=[RANK_FLIGHTS], times=None),
        says(PLANNER, {"order": []}, contains=[RANK_STAYS], times=None),
    ]


def flights_later(seconds: float, *texts: str) -> list[dict]:
    """The translation of a flights item holding the texts given, taking the seconds given: the
    other items are planned first. Loaded ahead of `planner()`."""
    held = [TRANSLATE_FLIGHTS, *texts]
    return [says(PLANNER, NO_TRANSLATION, contains=held, times=None, delay_seconds=seconds)]


# --- the Booking agent

SCOPING = "You read the wishes of the parties of a trip"
MERGING = "You keep the list of the wishes of the parties of a trip"
PROPOSING = "A wish held by several parties is each party's own"

# The tools offered by each turn: the proposing turn is one pass, with no tool but its two ends.
TURNS = {("scope",): "scope", ("merge",): "merge", ("present", "request_clarification"): "propose"}


def booking_turns() -> list[str]:
    """The turn of each request of the Booking agent answered so far, by the tools it offers; a
    request offering other tools is named by them, and fails every test comparing turns."""
    return [TURNS.get(tuple(sorted(r["tools"])), f"tools {r['tools']}") for r in answered(BOOKING)]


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


def scoping(*wishes: dict) -> dict:
    return calls(BOOKING, "scope", {"wishes": list(wishes)}, contains=[SCOPING])


def merging(words: str, added=(), restated=(), withdrawn=()) -> dict:
    """The merge rule for a change stating the words given, once."""
    answer = {"added": list(added), "changed": list(restated), "withdrawn": list(withdrawn)}
    return calls(BOOKING, "merge", answer, contains=[MERGING, words])


def option(fares: list[str], label: str, gives_up: list[str] = ()) -> dict:
    return {"fares": fares, "label": label, "rationale": "as read", "gives_up": list(gives_up)}


def presenting(*options: dict, contains: list[str] = ()) -> dict:
    """The proposing rule presenting the options given, once."""
    answer = {"options": list(options), "suggestions": []}
    return calls(BOOKING, "present", answer, contains=[PROPOSING, *contains])


def asking(question: str, suggestions: list[str], contains: list[str] = ()) -> dict:
    """The proposing rule asking the parties, with the suggestions named by their codes, once."""
    answer = {"question": question, "suggestions": suggestions}
    return calls(BOOKING, "request_clarification", answer, contains=[PROPOSING, *contains])
