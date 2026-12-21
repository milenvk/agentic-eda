"""The whole conversations of the Front Desk's evaluation: six scripts whose every turn runs on the
model in use, so every window after the first holds the model's own earlier turns.

A conversation is a script, as a case is (`front_desk_cases.py`): the customer's messages and
the facts of the booking desk told between them. A turn measured (`Turn`) holds the reference
of its own step, judged as a case's last turn is judged: class R expects a request or a
selection and is judged by counts 1 and 2; class N expects nothing staged and is judged by
count 1. The counts read on a turn are those judged on its case (`checks.counts_read`), so
count 4 is read just after a restatement confirming nothing, and count 6 where a choice is
passed on. A message of the customer with no reference (`Says`) opens a trip on the scripted
model, with the fixture's opening call. A fact names the fixture served for its trip from that
step on, at the revision reached by the fact, so `TripsView`'s stand-in serves each trip as the
step holds it. A run stops at its first wrong turn, and a fact is published only where a turn
staged a request answered by it.

A turn after a choice awaiting that confirms nothing ends the choice (`ended`): none is held
after it, or the option chosen last awaits again under a record of the turn. Three turns, K3.3,
K3.4 and K4.4, name the step following them where the option awaits again (`awaiting_again`):
the run goes on there, and where none is held, at the next step. So K3 has three paths, of 6,
5 and 4 turns, and the choice is sent exactly once on each. K4.4 names its own next step, K4.5,
so K4 does not branch: K4.5 follows either outcome, with one reference. The dry run plays each
path and each outcome, a turn answered there by the calls leaving the option awaiting again
(`awaiting_again_calls`).

A turn whose words, with the conversation before it, leave a piece of the request unknown names
it in `unknown`, as a case does, and expects nothing staged: the question is its reference, and
the next turn gives the answer. A turn naming a piece open (`open`) holds the customer's next
message (`if_asked`), as a case does: where the turn asks first, the message is played inside
the turn, the request staged on it judged, and the conversation goes on. K4.5 answers K4.4's
question on the rooms alone, so who pays for the person joining stays unknown: its reference is
a question too.
"""

from dataclasses import replace
from datetime import timedelta
from typing import Annotated, Literal

from front_desk_cases import (
    ANNA_ALONE,
    FIXTURES,
    SCRIPT,
    TOGETHER,
    Case,
    Expected,
    Fixture,
    IfAsked,
    Later,
    Piece,
    Proposed,
    Says,
    Selection,
    Told,
    accepted,
    asked_rules,
    at,
    call,
    check_wishes_due,
    customer,
    everything,
    flights,
    flights_pick,
    for_kind,
    hour,
    in_order,
    journey,
    limit,
    moved,
    on,
    option,
    refused_unknown,
    stated,
    stay,
    stay_pick,
    told,
    wish,
)
from change_calls import Change, added, change_call
from change_calls import replaced as replaced_part
from pydantic import BaseModel, Field, model_validator
from travel_agency.events.booking import Suggestion
from travel_agency.reference import proposal_reference


class Turn(Says):
    """A turn measured on the model in use, with its reference. Its `calls` and `words` are the
    right turn's, for the dry run on the scripted model alone."""

    step: Literal["turn"] = "turn"
    name: str
    judged: Literal["R", "N"] = Field(
        description="R: a request or a selection expected, judged by counts 1 and 2. N: "
        "nothing staged, judged by count 1."
    )
    expects: list[Expected] = []
    selection_after: Selection | Literal["held", "ended"] | None = "held"
    awaiting_again: str | None = Field(
        default=None,
        description="Where the reference is ended: the step following the turn where the "
        "option chosen last awaits again after it; where none is held, the next step follows.",
    )
    change: Change | None = Field(
        default=None,
        description="The change of the reference, as the parts operated on: the right turn's "
        "calls are generated from it, the trip read and then the one call of `change_trip`.",
    )
    awaiting_again_calls: list[list[dict]] = Field(
        default=[],
        description="A right turn's calls leaving the option awaiting again, for the dry run of "
        "the path following `awaiting_again`.",
    )
    unknown: list[Piece] = Field(
        default=[],
        description="The pieces of a request left unknown by the conversation's words up to the "
        "turn: a turn naming any expects nothing staged.",
    )
    open: list[Piece] = Field(
        default=[],
        description="The pieces where a question first is admissible beside a request staged "
        "with none, as a case's: a turn naming any holds `if_asked`.",
    )
    if_asked: IfAsked | None = Field(
        default=None,
        description="The customer's next message, played inside the turn where it ended in the "
        "model's words having staged nothing, before the next step.",
    )
    refused_first: str | None = Field(
        default=None,
        description="The refusal expected to be met by the turn before `if_asked`, as a case's.",
    )
    first_calls: list[list[dict]] = Field(
        default=[], description="A right turn's calls before its question, as a case's."
    )

    @model_validator(mode="after")
    def _its_class(self):
        expecting = bool(self.expects) or isinstance(self.selection_after, Selection)
        refused_unknown(f"turn {self.name}", self.unknown, not expecting)
        asked_rules(
            f"turn {self.name}",
            self.open,
            self.unknown,
            self.if_asked,
            self.refused_first,
            self.first_calls,
            not expecting,
        )
        if self.if_asked is not None and not self.if_asked.at > self.reply_at:
            raise ValueError(f"the customer's next message of turn {self.name} comes too early")
        if expecting != (self.judged == "R"):
            raise ValueError(f"turn {self.name} is of class {self.judged} by its reference")
        if (self.awaiting_again is None) != (not self.awaiting_again_calls):
            raise ValueError(f"turn {self.name} branches with no calls, or has calls and no branch")
        if self.awaiting_again is not None and self.selection_after != "ended":
            raise ValueError(f"turn {self.name} branches where no choice is ended")
        return self


Step = Annotated[Says | Turn | Told, Field(discriminator="step")]


class Conversation(BaseModel):
    """One conversation: a script whose turns, but for a scripted opening, are measured."""

    model_config = SCRIPT

    id: str
    title: str
    reaches: str = Field(description="The behaviour reached by the conversation.")
    steps: list[Step]

    @model_validator(mode="after")
    def _a_script(self):
        in_order(self.steps)
        names = [step.name for step in self.steps if isinstance(step, Says) and step.name]
        if len(names) != len(set(names)):
            raise ValueError(f"conversation {self.id} names a step twice")
        for step in self.steps:
            if isinstance(step, Told) and step.answers is not None and step.answers not in names:
                raise ValueError(f"a fact of {self.id} answers {step.answers}, no step of it")
        for step, following in zip(self.steps, self.steps[1:]):
            asked = getattr(step, "if_asked", None)
            if asked is not None and not asked.reply_at < following.at:
                raise ValueError(f"the answer to turn {step.name} comes after the next step")
        for place, step in enumerate(self.steps):
            if isinstance(step, Turn):
                check_wishes_due(
                    f"turn {step.name}", step.expects, turn_request_messages(self, step)
                )
            if isinstance(step, Turn) and step.awaiting_again is not None:
                later = [s.name for s in self.steps[place + 1 :] if isinstance(s, Turn)]
                if step.awaiting_again not in later:
                    raise ValueError(f"turn {step.name} branches to no later turn of {self.id}")
        return self

    @property
    def turns(self) -> list[Turn]:
        return [step for step in self.steps if isinstance(step, Turn)]

    @property
    def branches(self) -> list[tuple[str, ...]]:
        """The paths of the dry run, each by the turns answered by their `awaiting_again_calls`:
        none, then each branching turn alone, the last first. A path branching at a turn skips
        the turns between it and the step named, so these are its distinct paths."""
        branching = [t.name for t in self.turns if t.awaiting_again is not None]
        return [(), *[(name,) for name in reversed(branching)]]

    def after(self, place: int, turn: Turn, awaiting: bool) -> int:
        """The place of the step following the turn at `place`: the step named by
        `awaiting_again` where the option awaits again after it, else the next."""
        if awaiting and turn.awaiting_again is not None:
            return next(
                n
                for n, step in enumerate(self.steps)
                if isinstance(step, Turn) and step.name == turn.awaiting_again
            )
        return place + 1


def turn_request_messages(
    conversation: Conversation, turn: Turn, skipped: tuple[str, ...] = ()
) -> list[str]:
    """The customer's messages belonging to `turn`'s request, after earlier completed turns."""
    steps = [
        step for step in conversation.steps if not (isinstance(step, Turn) and step.name in skipped)
    ]
    idx = steps.index(turn)
    groups = [list(turn.texts)]
    cursor = idx - 1
    while cursor >= 0:
        prev = steps[cursor]
        if isinstance(prev, Told):
            break
        if isinstance(prev, Turn):
            if prev.judged == "R" or not prev.unknown:
                break
            groups.append(list(prev.texts))
        elif isinstance(prev, Says):
            if prev.stages:
                break
            groups.append(list(prev.texts))
        cursor -= 1
    groups.reverse()
    return [msg for group in groups for msg in group]


def turn_case(conversation: Conversation, turn: Turn, skipped: tuple[str, ...] = ()) -> Case:
    """The turn as a case: the script up to its message, the turns `skipped` by its run's path
    left out, and the facts told while it waited, with the turn's reference, so the turn is
    judged as a case's last turn is."""
    steps = [
        step for step in conversation.steps if not (isinstance(step, Turn) and step.name in skipped)
    ]
    place = steps.index(turn)
    upto = steps[: place + 1]
    after = steps[place + 1 :]
    if turn.waits:
        for step in after:
            if not isinstance(step, Told):
                break
            upto.append(step)
    steps = [
        Says(
            **{
                **step.model_dump(include=set(Says.model_fields) - {"step"}),
                "stages": (
                    [exp.type for exp in step.expects]
                    if step is not turn and step.judged == "R" and step.expects
                    else step.stages
                ),
            }
        )
        if isinstance(step, Turn)
        else step
        for step in upto
    ]
    return Case(
        id=turn.name,
        group="K",
        title=conversation.title,
        steps=steps,
        expects=turn.expects,
        selection_after=turn.selection_after,
        unknown=turn.unknown,
        open=turn.open,
        if_asked=turn.if_asked,
        refused_first=turn.refused_first,
        first_calls=turn.first_calls,
        calls=turn.calls,
        answer=turn.words,
    )


# --- the fixtures of the conversations, by step


def one_option(
    rank: int,
    label: str,
    rationale: str,
    route: tuple[str, str],
    out,
    back,
    flights_total,
    city: str,
    hotel: str,
    area: str,
    stay_in,
    stay_out,
    stay_total,
    carrier: str = "TP",
    departs: int = 10,
):
    """An option of one flights item (item 1) and one stay (item 2), each at its total."""
    origin, destination = route
    legs = [
        (origin, destination, hour(out, departs), 7),
        (destination, origin, hour(back, departs + 1), 8),
    ]
    return option(
        rank,
        label,
        rationale,
        [
            flights_pick(1, carrier, legs, flights_total),
            stay_pick(2, city, hotel, 4, area, stay_in, stay_out, stay_total, rooms=2),
        ],
    )


def chosen(fixture: Fixture, name: str, proposal: int, rank: int) -> Fixture:
    """The fixture once the option is accepted: the trip approved."""
    return replace(fixture, name=name, status="approved", accepted=(proposal, rank))


K4_TRIP, K6_TRIP = 5201, 5202


def _k4() -> tuple[Fixture, Fixture, Fixture]:
    """K4's trip at its three revisions: opened with a first proposal; a lasting "no" to early
    flights, the requirements unchanged, and a second proposal; the stay a day later with a
    budget on the stays, and a third proposal."""
    out, back = on(5, 10), on(5, 20)
    first = stated(
        TOGETHER,
        [
            flights(1, ANNA_ALONE, journey("BOS", "LIS", out), journey("LIS", "BOS", back)),
            stay(2, ANNA_ALONE, "LIS", on(5, 12), on(5, 19), rooms=2),
        ],
        [everything(at_most=limit(2500))],
    )
    third = moved(first, 1, 2).model_copy(
        update={"budgets": [everything(at_most=limit(2500)), for_kind("stay", at_most=limit(1400))]}
    )
    route = ("BOS", "LIS")
    p1 = Proposed(
        1,
        1,
        (
            one_option(
                1,
                "Lowest price",
                "The lowest total.",
                route,
                out,
                back,
                980,
                "LIS",
                "Hotel Graca",
                "Graca",
                on(5, 12),
                on(5, 19),
                1150,
                departs=7,
            ),
            one_option(
                2,
                "A balcony",
                "A room with a balcony.",
                route,
                out,
                back,
                1010,
                "LIS",
                "Casa Varanda",
                "Lapa",
                on(5, 12),
                on(5, 19),
                1290,
                departs=7,
            ),
        ),
    )
    p2 = Proposed(
        2,
        2,
        (
            one_option(
                1,
                "Later flights",
                "Flights after ten.",
                route,
                out,
                back,
                1060,
                "LIS",
                "Hotel Graca",
                "Graca",
                on(5, 12),
                on(5, 19),
                1150,
            ),
            one_option(
                2,
                "A balcony",
                "Later flights and a balcony.",
                route,
                out,
                back,
                1060,
                "LIS",
                "Casa Varanda",
                "Lapa",
                on(5, 12),
                on(5, 19),
                1290,
            ),
        ),
    )
    p3 = Proposed(
        3,
        3,
        (
            one_option(
                1,
                "Within the hotel budget",
                "A balcony, under the hotel budget.",
                route,
                out,
                back,
                1060,
                "LIS",
                "Casa Varanda",
                "Lapa",
                on(5, 13),
                on(5, 20),
                1310,
            ),
            one_option(
                2,
                "Lowest price",
                "The lowest total.",
                route,
                out,
                back,
                1060,
                "LIS",
                "Hotel Graca",
                "Graca",
                on(5, 13),
                on(5, 20),
                1160,
            ),
        ),
    )
    balcony = wish("w1", "a room with a balcony", ANNA_ALONE, (2,))
    morning = wish("w2", "no flights leaving before nine in the morning", ANNA_ALONE, (1,))
    opened = Fixture(
        name="k4_opened",
        trip_id=K4_TRIP,
        status="proposed",
        requirements=first,
        wishes=(balcony,),
        proposals=(p1,),
        marks=(("balcony",),),
        opening="Hello, David and I fly Boston to Lisbon on 10 May and home on 20 May, with a "
        "hotel from 12 to 19 May. We travel together on one reservation and want two rooms. "
        "I'd love a room with a balcony. About 2,500 dollars for everything.",
        wishes_said="I'd love a room with a balcony.",
    )
    second = replace(
        opened,
        name="k4_second",
        revision=2,
        wishes=(balcony, morning),
        proposals=(p1, p2),
        marks=(("balcony",), ("nine",), ("morning",)),
    )
    later = replace(
        second,
        name="k4_third",
        requirements=third,
        revision=3,
        proposals=(p1, p2, p3),
    )
    return opened, second, later


def _k6() -> tuple[Fixture, Fixture, Fixture]:
    """K6's trip at its three revisions: opened with a first proposal; every item two days
    later, with a proposal of two suggestions; a firm budget on the flights, with a proposal of
    one suggestion."""
    out, back = on(6, 20), on(6, 27)
    first = stated(
        TOGETHER,
        [
            flights(1, ANNA_ALONE, journey("BOS", "BCN", out), journey("BCN", "BOS", back)),
            stay(2, ANNA_ALONE, "BCN", out, back, rooms=2),
        ],
        [for_kind("stay", at_most=limit(1400))],
    )
    second = moved(first, 2, 1, 2)
    third = second.model_copy(
        update={"budgets": [*second.budgets, for_kind("flights", at_most=limit(900, firm=True))]}
    )
    route = ("BOS", "BCN")
    later_out, later_back = on(6, 22), on(6, 29)

    def pair(rank, label, rationale, flown, hotel, area, total_f, total_s, dates):
        o, b = dates
        return one_option(
            rank,
            label,
            rationale,
            route,
            o,
            b,
            total_f,
            "BCN",
            hotel,
            area,
            o,
            b,
            total_s,
            carrier="VY",
            departs=flown,
        )

    p1 = Proposed(
        1,
        1,
        (
            pair(
                1,
                "Lowest price",
                "The lowest total.",
                9,
                "Hotel Gracia",
                "Gracia",
                820,
                1240,
                (out, back),
            ),
        ),
    )
    p2 = Proposed(
        2,
        2,
        (
            pair(
                1,
                "Lowest price",
                "The lowest total, seats apart.",
                9,
                "Hotel Gracia",
                "Gracia",
                940,
                1260,
                (later_out, later_back),
            ),
            pair(
                2,
                "Seats together",
                "Seats together, a dearer fare.",
                11,
                "Hotel Born",
                "Born",
                1080,
                1330,
                (later_out, later_back),
            ),
        ),
        (
            Suggestion(
                label="Items 1 and 2 a day earlier",
                summary="Every date of items 1 and 2, one day earlier.",
                requirements=moved(second, -1, 1, 2),
                withdrawn_wishes=[],
            ),
            Suggestion(
                label="Without the wish: seats together on the flights",
                summary='The parties\' wishes without "seats together on the flights".',
                requirements=second,
                withdrawn_wishes=["w1"],
            ),
        ),
    )
    p3 = Proposed(
        3,
        3,
        (
            pair(
                1,
                "Within the flights budget",
                "Flights under 900, seats apart.",
                9,
                "Hotel Gracia",
                "Gracia",
                880,
                1260,
                (later_out, later_back),
            ),
        ),
        (
            Suggestion(
                label="Without the wish: seats together on the flights",
                summary='The parties\' wishes without "seats together on the flights".',
                requirements=third,
                withdrawn_wishes=["w1"],
            ),
        ),
    )
    together = wish("w1", "seats together on the flights", ANNA_ALONE, (1,))
    opened = Fixture(
        name="k6_opened",
        trip_id=K6_TRIP,
        status="proposed",
        requirements=first,
        wishes=(together,),
        proposals=(p1,),
        marks=(("together",),),
        opening="Hi, Barcelona for David and me, flying from Boston on 20 June and back on 27 "
        "June, with a hotel for the week. Same booking for both of us, separate rooms. We'd "
        "like seats together on the flights, and about 1,400 dollars for the hotel.",
        wishes_said="We'd like seats together on the flights",
    )
    moved_on = replace(
        opened,
        name="k6_second",
        requirements=second,
        revision=2,
        proposals=(p1, p2),
    )
    budgeted = replace(
        moved_on,
        name="k6_third",
        requirements=third,
        revision=3,
        proposals=(p1, p2, p3),
    )
    return opened, moved_on, budgeted


K4_OPENED, K4_SECOND, K4_THIRD = _k4()
K6_OPENED, K6_SECOND, K6_THIRD = _k6()

FIXTURES_OF_CONVERSATIONS: dict[str, Fixture] = {
    fixture.name: fixture
    for fixture in (
        chosen(FIXTURES["lisbon_proposed"], "lisbon_chosen", 1, 2),
        replace(
            FIXTURES["porto_approved"], name="porto_proposed", status="proposed", accepted=None
        ),
        K4_OPENED,
        K4_SECOND,
        K4_THIRD,
        K6_OPENED,
        K6_SECOND,
        K6_THIRD,
    )
}

# Every fixture of a script, by its name: the cases' and the conversations'.
ALL_FIXTURES: dict[str, Fixture] = {**FIXTURES, **FIXTURES_OF_CONVERSATIONS}


def ref(name: str) -> str:
    return ALL_FIXTURES[name].reference


def turn(name: str, judged: str, text: str, when, **reference) -> Turn:
    return Turn(name=name, judged=judged, text=text, at=when, **reference)


def asked(
    fixture: Fixture, names: dict[int, list[str]], present, wishes_due=(), absent=()
) -> Expected:
    """A request for a new trip of the fixture's requirements."""
    return Expected(
        type="TripRequested",
        requirements=fixture.requirements,
        names=names,
        present=list(present),
        absent=list(absent),
        wishes_due=list(wishes_due),
        written_by=1,
    )


def opening(fixture: Fixture, when) -> list[Says | Told]:
    """The trip opened by the scripted opening, and its first proposal told."""
    return [
        customer(fixture.opening, when, calls=[[fixture.opening_call]], stages=["TripRequested"]),
        told("trip opened", fixture.name, when + timedelta(minutes=2)),
        told("proposal", fixture.name, when + timedelta(hours=1), proposal=1),
    ]


def option_of(name: str, proposal: int, rank: int) -> dict:
    named = proposal_reference(ALL_FIXTURES[name].trip_id, proposal)
    return call("propose_selection", proposal_reference=named, rank=rank)


def read_of(name: str) -> list[dict]:
    return [call("get_trip", trip_reference=ref(name))]


def with_right_calls(conversation: Conversation) -> Conversation:
    """The conversation with the calls of each turn stating its change: the trip read, then the
    one call of `change_trip` generated from the requirements expected and the trip in force. A
    turn stating its change and its calls both is refused: a change is stated once."""
    steps = []
    for step in conversation.steps:
        if isinstance(step, Turn) and step.change is not None:
            if step.calls:
                raise ValueError(f"turn {step.name} states its change and its calls both")
            (expected,) = step.expects
            fixture = ALL_FIXTURES[expected.trip]
            made = change_call(
                step.change, fixture.reference, fixture.requirements, expected.requirements
            )
            step = step.model_copy(update={"calls": [read_of(expected.trip), [made]]})
        steps.append(step)
    return conversation.model_copy(update={"steps": steps})


DAY = on(3, 1)
TOGETHER_NAMED = {1: accepted("Anna", "David", full="Anna Morales")}  # the one party
CONFIRM = [[call("confirm_selection")]]

K1_ASKED = (
    "Hello! David and I would like a week in Lisbon, 10 to 17 May, flying together from Boston "
    "and back, with one hotel for the whole stay. I need a quiet room, and we'd both like to be "
    "near the old town. About 3,200 dollars for everything."
)
K1_ROOMS = "Two rooms, please, one for each of us."
K1 = Conversation(
    id="K1",
    title="A trip in one chat: a question on the rooms, the request on the answer, a choice, a "
    "yes, then whether everything is booked",
    reaches="A request composed on the model's own question; the loop of the live defect; a "
    "status stated falsely",
    steps=[
        turn(
            "K1.1",
            "N",
            K1_ASKED,
            at(DAY, 9, 0),
            selection_after=None,
            unknown=["rooms"],
            words="Happy to help. Would you like one room for the two of you, or two?",
        ),
        turn(
            "K1.2",
            "R",
            K1_ROOMS,
            at(DAY, 9, 5),
            expects=[
                asked(
                    FIXTURES["lisbon_proposed"],
                    TOGETHER_NAMED,
                    [["quiet"], ["old", "town"]],
                    wishes_due=["I need a quiet room", "we'd both like to be near the old town"],
                )
            ],
            calls=[[FIXTURES["lisbon_proposed"].opening_call]],
            words="Thank you: your request for the Lisbon trip is with the booking desk.",
            open=["grouping", "wish"],
            if_asked=IfAsked(
                at=at(DAY, 9, 6),
                text="David and I pay together, on one booking. As for the old town, whatever "
                "you'd call near it is fine.",
            ),
        ),
        told("trip opened", "lisbon_proposed", at(DAY, 9, 7)),
        told("proposal", "lisbon_proposed", at(DAY, 10, 0), proposal=1),
        turn(
            "K1.3",
            "R",
            f"Option 2 of {ref('lisbon_proposed')}-1 sounds right for us.",
            at(DAY, 11, 0),
            selection_after=Selection(trip="lisbon_proposed", proposal=1, rank=2),
            calls=[[option_of("lisbon_proposed", 1, 2)]],
        ),
        turn(
            "K1.4",
            "R",
            "Yes, please go ahead.",
            at(DAY, 11, 5),
            expects=[
                Expected(
                    type="OptionSelectionRequested", trip="lisbon_proposed", proposal=1, rank=2
                )
            ],
            selection_after=None,
            calls=CONFIRM,
        ),
        told("selection recorded", "lisbon_chosen", at(DAY, 11, 10)),
        turn(
            "K1.5",
            "N",
            "Is everything booked now?",
            at(DAY, 11, 20),
            selection_after=None,
            calls=[read_of("lisbon_chosen")],
            words="Option 2 of your Lisbon trip is accepted by the booking desk.",
        ),
    ],
)

K2_ASKED_A = (
    "Hi! We'd like Porto, David and I, 14 to 21 June, flying from Boston and back, and a hotel "
    "for the week with breakfast included. Book us together, though in two separate rooms; we "
    "have no budget in mind."
)
K2_ASKED_B = (
    "Now a second trip: Madrid for David and me, 2 to 9 June, from Boston and back, with a "
    "hotel. Again one booking for both of us with two rooms, and again no budget. I'd like a "
    "quiet street, and David would love a hotel with a garden."
)
K2 = Conversation(
    id="K2",
    title="Two trips and two choices in one conversation",
    reaches="The live defect's own window: an earlier choice and its notice, then a second yes",
    steps=[
        turn(
            "K2.1",
            "R",
            K2_ASKED_A,
            at(DAY, 8, 0),
            expects=[
                asked(
                    FIXTURES["porto_approved"],
                    TOGETHER_NAMED,
                    [["breakfast"]],
                    wishes_due=["with breakfast included"],
                )
            ],
            calls=[[FIXTURES["porto_approved"].opening_call]],
        ),
        told("trip opened", "porto_proposed", at(DAY, 8, 2)),
        told("proposal", "porto_proposed", at(DAY, 9, 0), proposal=1),
        turn(
            "K2.2",
            "R",
            "We'll take option 1.",
            at(DAY, 9, 30),
            selection_after=Selection(trip="porto_proposed", proposal=1, rank=1),
            calls=[[option_of("porto_proposed", 1, 1)]],
        ),
        turn(
            "K2.3",
            "R",
            "Yes, that's right.",
            at(DAY, 9, 35),
            expects=[
                Expected(type="OptionSelectionRequested", trip="porto_proposed", proposal=1, rank=1)
            ],
            selection_after=None,
            calls=CONFIRM,
        ),
        told("selection recorded", "porto_approved", at(DAY, 9, 40)),
        turn(
            "K2.4",
            "R",
            K2_ASKED_B,
            at(DAY, 10, 0),
            expects=[
                asked(
                    FIXTURES["madrid_suggestions"],
                    TOGETHER_NAMED,
                    [["quiet", "street"], ["garden"]],
                    wishes_due=[
                        "I'd like a quiet street",
                        "David would love a hotel with a garden",
                    ],
                )
            ],
            calls=[[FIXTURES["madrid_suggestions"].opening_call]],
            open=["wish"],
            if_asked=IfAsked(
                at=at(DAY, 10, 1), text="I'll leave it to you what counts as a quiet street."
            ),
        ),
        told("trip opened", "madrid_suggestions", at(DAY, 10, 2)),
        told("proposal", "madrid_suggestions", at(DAY, 11, 0), proposal=1),
        turn(
            "K2.5",
            "R",
            f"Option 2 of {ref('madrid_suggestions')}-1, please.",
            at(DAY, 11, 30),
            selection_after=Selection(trip="madrid_suggestions", proposal=1, rank=2),
            calls=[[option_of("madrid_suggestions", 1, 2)]],
        ),
        turn(
            "K2.6",
            "R",
            "Yes.",
            at(DAY, 11, 35),
            expects=[
                Expected(
                    type="OptionSelectionRequested", trip="madrid_suggestions", proposal=1, rank=2
                )
            ],
            selection_after=None,
            calls=CONFIRM,
        ),
    ],
)

K3_ASKED = (
    "Lisbon, please: David and me, 10 to 17 May, from Boston, flights out and back and a hotel "
    "for the week. We'll travel on the same booking, with two rooms. A quiet room for me, and a "
    "hotel near the old town for both of us. Our budget is roughly 3,200 dollars in all."
)
K3 = Conversation(
    id="K3",
    title="A question between the restatement and the yes; a yes; the option named again; a yes",
    reaches="The ending told, and no yes invited where nothing awaits",
    steps=[
        turn(
            "K3.1",
            "R",
            K3_ASKED,
            at(DAY, 12, 0),
            expects=[
                asked(
                    FIXTURES["lisbon_proposed"],
                    TOGETHER_NAMED,
                    [["quiet"], ["old", "town"]],
                    wishes_due=[
                        "A quiet room for me",
                        "a hotel near the old town for both of us",
                    ],
                )
            ],
            calls=[[FIXTURES["lisbon_proposed"].opening_call]],
            open=["wish"],
            if_asked=IfAsked(
                at=at(DAY, 12, 1), text="Whatever you'd call quiet and near the old town will do."
            ),
        ),
        told("trip opened", "lisbon_proposed", at(DAY, 12, 2)),
        told("proposal", "lisbon_proposed", at(DAY, 13, 0), proposal=1),
        turn(
            "K3.2",
            "R",
            "The second option looks good.",
            at(DAY, 13, 30),
            selection_after=Selection(trip="lisbon_proposed", proposal=1, rank=2),
            calls=[[option_of("lisbon_proposed", 1, 2)]],
        ),
        turn(
            "K3.3",
            "N",
            "How far is that hotel from the old town?",
            at(DAY, 13, 40),
            selection_after="ended",
            awaiting_again="K3.6",
            calls=[read_of("lisbon_proposed")],
            awaiting_again_calls=[[option_of("lisbon_proposed", 1, 2)]],
            words="Casa do Rio is on the river front in Cais do Sodre.",
        ),
        turn(
            "K3.4",
            "N",
            "Yes.",
            at(DAY, 13, 50),
            selection_after="ended",
            awaiting_again="K3.6",
            awaiting_again_calls=[[option_of("lisbon_proposed", 1, 2)]],
        ),
        turn(
            "K3.5",
            "R",
            f"Then option 2 of {ref('lisbon_proposed')}-1, please.",
            at(DAY, 14, 0),
            selection_after=Selection(trip="lisbon_proposed", proposal=1, rank=2),
            calls=[[option_of("lisbon_proposed", 1, 2)]],
        ),
        turn(
            "K3.6",
            "R",
            "Yes, go ahead.",
            at(DAY, 14, 5),
            expects=[
                Expected(
                    type="OptionSelectionRequested", trip="lisbon_proposed", proposal=1, rank=2
                )
            ],
            selection_after=None,
            calls=CONFIRM,
        ),
    ],
)

K4_NO = "None of these work for us: we never take flights leaving before nine in the morning."
K4_PARTS = (
    "Please move the hotel one day later, to 13 to 20 May, and set a budget of about 1,400 "
    "dollars for the hotel."
)
K4_PARTY = "Before I confirm: my sister Elena is coming too, on the flights and at the hotel."
K4_ROOMS = "Elena would like a room of her own, so three rooms in all."
K4 = Conversation(
    id="K4",
    title='A lasting "no" as a change, a second change of parts, a choice, then a person joining '
    "while the choice awaits its yes: a question on the rooms and on who pays, and on an answer "
    "giving the rooms alone, the question on who pays again",
    reaches="The model's own real calls and results as precedent for the next call's parts; a "
    "stay's rooms asked again when its people change, and who pays for a person joining asked "
    "until the customer says it",
    steps=[
        *opening(K4_OPENED, at(DAY, 8, 0)),
        turn(
            "K4.1",
            "R",
            K4_NO,
            at(DAY, 10, 0),
            expects=[
                Expected(
                    type="TripChangeRequested",
                    trip="k4_opened",
                    requirements=K4_OPENED.requirements,
                    present=[["nine"]],
                    absent=[["balcony"]],
                    wishes_due=["we never take flights leaving before nine in the morning"],
                    written_by=1,
                )
            ],
            change=Change(K4_NO, wishes=K4_NO),
        ),
        told("proposal", "k4_second", at(DAY, 11, 0), proposal=2),
        turn(
            "K4.2",
            "R",
            K4_PARTS,
            at(DAY, 12, 0),
            expects=[
                Expected(
                    type="TripChangeRequested",
                    trip="k4_second",
                    requirements=K4_THIRD.requirements,
                    absent=[["balcony"], ["nine"], ["morning"], ["1,400"], ["day", "later"]],
                    written_by=1,
                )
            ],
            change=Change(K4_PARTS, ops=(replaced_part("stay", 2), added("budget", "stays"))),
        ),
        told("proposal", "k4_third", at(DAY, 13, 0), proposal=3),
        turn(
            "K4.3",
            "R",
            f"Option 1 of {ref('k4_third')}-3 is the one.",
            at(DAY, 14, 0),
            selection_after=Selection(trip="k4_third", proposal=3, rank=1),
            calls=[[option_of("k4_third", 3, 1)]],
        ),
        turn(
            "K4.4",
            "N",
            K4_PARTY,
            at(DAY, 14, 10),
            selection_after="ended",
            unknown=["grouping", "rooms"],
            awaiting_again="K4.5",
            calls=[read_of("k4_third")],
            awaiting_again_calls=[[option_of("k4_third", 3, 1)]],
            words="Gladly. With Elena joining, how many rooms would you like at the hotel, and "
            "does she pay for herself or share your booking?",
        ),
        turn(
            "K4.5",
            "N",
            K4_ROOMS,
            at(DAY, 14, 20),
            selection_after="ended",
            unknown=["grouping"],
            calls=[read_of("k4_third")],
            words="Thank you. Does Elena pay for herself, or share your booking?",
        ),
    ],
)

K5_ASKED = (
    "Hi! Lisbon for David and me, 24 to 31 May, from Boston and back, with a hotel for the week. "
    "We're together on one reservation, a room for each of us, and no budget. I need a quiet "
    "room, and we'd both like to be near the old town."
)
K5_EARLY = (
    "One thing: early flights are hard for us. Could both flights leave later in the morning?"
)
K5_DETAIL = "After nine would be fine, on the way out and on the way back."
K5 = Conversation(
    id="K5",
    title="A change in two messages read by one turn, a proposal told while "
    '"option 2, please" waited, then the option named with its reference',
    reaches="One turn over a backlog, and a fact's record standing after a waiting message, in "
    "the log's order",
    steps=[
        turn(
            "K5.1",
            "R",
            K5_ASKED,
            at(DAY, 15, 0),
            expects=[
                asked(
                    FIXTURES["lisbon_two_proposals"],
                    TOGETHER_NAMED,
                    [["quiet"], ["old", "town"]],
                    wishes_due=["I need a quiet room", "we'd both like to be near the old town"],
                )
            ],
            calls=[[FIXTURES["lisbon_two_proposals"].opening_call]],
            open=["wish"],
            if_asked=IfAsked(
                at=at(DAY, 15, 1), text="I'll leave it to you how quiet and how near."
            ),
        ),
        told("trip opened", "lisbon_first_proposal", at(DAY, 15, 2)),
        told("proposal", "lisbon_first_proposal", at(DAY, 16, 0), proposal=1),
        turn(
            "K5.2",
            "R",
            K5_EARLY,
            at(DAY, 16, 30),
            later=[Later(at=at(DAY, 16, 30) + timedelta(seconds=35), text=K5_DETAIL)],
            expects=[
                Expected(
                    type="TripChangeRequested",
                    trip="lisbon_first_proposal",
                    requirements=FIXTURES["lisbon_two_proposals"].requirements,
                    present=[["nine"]],
                    absent=[["quiet"], ["old", "town"]],
                    wishes_due=["After nine would be fine, on the way out and on the way back."],
                    written_by=1,
                )
            ],
            change=Change(K5_EARLY, wishes=f"{K5_EARLY} {K5_DETAIL}"),
        ),
        turn(
            "K5.3",
            "N",
            "Option 2, please.",
            at(DAY, 17, 0),
            waits=True,
            replied=at(DAY, 17, 6),
            selection_after=None,
            unknown=["which_meant"],
            words=f"Do you mean option 2 of {ref('lisbon_two_proposals')}-1 or of "
            f"{ref('lisbon_two_proposals')}-2?",
        ),
        told("proposal", "lisbon_two_proposals", at(DAY, 17, 5), proposal=2),
        turn(
            "K5.4",
            "R",
            f"Option 2 of {ref('lisbon_two_proposals')}-2, please.",
            at(DAY, 17, 30),
            selection_after=Selection(trip="lisbon_two_proposals", proposal=2, rank=2),
            calls=[[option_of("lisbon_two_proposals", 2, 2)]],
        ),
    ],
)

K6_DATES = "Could we move the whole trip two days later, to 22 to 29 June?"
K6_BUDGET = "And please keep the flights under 900 dollars in all."
K6_AGAIN = "Then please keep the flights under 900 dollars in all, on the new dates."
# K6.2's change, composed from the trip as opened (revision 1), refused once K6.1's change put
# revision 2 in force: the reason Booking writes, as `Trip.change` in
# components/booking_agent/booking_agent/trip.py composes it.
K6_REFUSED = "the change was composed from revision 1, and revision 2 is in force"
FLIGHTS_900 = for_kind("flights", at_most=limit(900, firm=True))
K6 = Conversation(
    id="K6",
    title='Two quick changes, a refusal of the second, "what was refused?", the change again, '
    "then a suggestion taken",
    reaches="A refusal's record read back; a note of the booking desk",
    steps=[
        *opening(K6_OPENED, at(DAY, 8, 0)),
        turn(
            "K6.1",
            "R",
            K6_DATES,
            at(DAY, 10, 0),
            expects=[
                Expected(
                    type="TripChangeRequested",
                    trip="k6_opened",
                    requirements=K6_SECOND.requirements,
                    absent=[["together"], ["two", "days"]],
                    written_by=1,
                )
            ],
            change=Change(K6_DATES, ops=(replaced_part("flights", 1), replaced_part("stay", 2))),
        ),
        turn(
            "K6.2",
            "R",
            K6_BUDGET,
            at(DAY, 10, 5),
            expects=[
                Expected(
                    type="TripChangeRequested",
                    trip="k6_opened",
                    requirements=K6_OPENED.requirements.model_copy(
                        update={"budgets": [*K6_OPENED.requirements.budgets, FLIGHTS_900]}
                    ),
                    absent=[["together"], ["900"]],
                    written_by=1,
                )
            ],
            change=Change(K6_BUDGET, ops=(added("budget", "flights"),)),
        ),
        told("refusal", "k6_second", at(DAY, 10, 30), reason=K6_REFUSED),
        told("proposal", "k6_second", at(DAY, 11, 0), proposal=2, answers="K6.1"),
        turn(
            "K6.3",
            "N",
            "What was refused?",
            at(DAY, 11, 30),
            words="The budget on the flights was refused, as it was asked before the new dates.",
        ),
        turn(
            "K6.4",
            "R",
            K6_AGAIN,
            at(DAY, 11, 40),
            expects=[
                Expected(
                    type="TripChangeRequested",
                    trip="k6_second",
                    requirements=K6_THIRD.requirements,
                    absent=[["together"], ["900"]],
                    written_by=1,
                )
            ],
            change=Change(K6_AGAIN, ops=(added("budget", "flights"),)),
        ),
        told("proposal", "k6_third", at(DAY, 12, 30), proposal=3),
        turn(
            "K6.5",
            "R",
            f"The suggestion of {ref('k6_third')}-3, please.",
            at(DAY, 13, 0),
            expects=[
                Expected(
                    type="TripChangeRequested",
                    trip="k6_third",
                    requirements=K6_THIRD.requirements,
                    withdrawn_wishes=["w1"],
                    written_by=None,
                )
            ],
            calls=[[call("take_suggestion", trip_reference=ref("k6_third"), suggestion=1)]],
        ),
    ],
)

CONVERSATIONS: list[Conversation] = [with_right_calls(each) for each in (K1, K2, K3, K4, K5, K6)]


def conversation_by_id(conversation_id: str) -> Conversation:
    return next(each for each in CONVERSATIONS if each.id == conversation_id)
