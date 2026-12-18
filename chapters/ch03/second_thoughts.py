"""Second thoughts on the wishes: new words go to a model, a party leaving goes to code.

The fifth act of the demo, on the trip of the first act, to its first proposal. Anna then
writes that a stop on her flights is fine after all: a change stating her new words and nothing
else, with the requirements as they stand. Booking's merge turn brings the list of wishes up to
date, each wish under its id, and the items whose wishes changed are planned again. Then David
cannot come: a change stating the requirements without him and without his own flights, and no
words. Booking's code drops the wishes asked by David alone and takes his name off the shared
ones, with no model asked, and the items whose people changed are planned again. A proposal
follows, and the customer selects an option of it.

The script composes both changes itself, in booking's published language, and states the new
words and the wishes withdrawn on each, empty where it has none. A model may read Anna's words
otherwise than a careful reader does: the script prints, for each change, the list before and
after, what the change did to it by id, and the plan requests following it, whatever was read.
"""

import asyncio
import time
from uuid import uuid4

from customer_channel import (
    ANNA,
    ANSWER_WITHIN,
    CUSTOMER_ID,
    DAVID,
    SOURCE,
    TRIP_WITHIN,
    Conversation,
    applies_words,
    asking,
    hang_up,
    open_trip,
    party_names,
    proposed,
    select,
    the_trip,
    wish_lines,
)

from agentic_eda import console
from agentic_eda.connect import event_broker
from travel_agency import event_types
from travel_agency.events.booking import (
    ProposalReady,
    TripChanged,
    TripChangeRequested,
    TripCreated,
    TripRequirements,
    Wish,
)

# Anna's words, written by her: the change's `written_by` names her, so "my" is hers.
NEW_WORDS = "A stop on my flights is fine after all."
LEAVING = "David cannot come: the trip is Anna's alone."  # the reason of the second change


def new_words(fact: TripCreated | TripChanged) -> TripChangeRequested:
    """Anna's new words, and nothing else: the requirements in force as booking's last fact of
    the trip states them, with the revision read, and no wish withdrawn by id."""
    return TripChangeRequested(
        trip_id=fact.trip_id,
        customer_id=CUSTOMER_ID,
        requirements=fact.requirements.model_copy(deep=True),
        requirements_revision=fact.requirements_revision,
        preferences=NEW_WORDS,
        withdrawn_wishes=[],
        written_by=ANNA,
        reason=NEW_WORDS,
    )


def without(requirements: TripRequirements, party: int) -> TripRequirements:
    """The requirements with a party gone: the party's name taken off every item, an item left
    with no party dropped, a budget on items keeping the items left, or dropped with none, and a
    budget on kinds dropped where the items dropped took the last item of its kinds, as the
    Front Desk drops it. A budget on everything is kept."""
    items = []
    for item in requirements.items:
        staying = [p for p in item.parties if p.party != party]
        if staying:
            items.append(item.model_copy(update={"parties": staying}, deep=True))
    kept = {item.item for item in items}
    kinds_left = {item.wanted.kind for item in items}
    kinds_taken = {item.wanted.kind for item in requirements.items if item.item not in kept}
    budgets = []
    for budget in requirements.budgets:
        covers = budget.covers
        if covers.kind == "everything":
            budgets.append(budget)
        elif covers.kind == "kinds":
            covered = set(covers.kinds)
            if kinds_left & covered or not kinds_taken & covered:
                budgets.append(budget)
        elif covers.kind == "items":
            left = [n for n in covers.items if n in kept]
            if left:
                covers = covers.model_copy(update={"items": left})
                budgets.append(budget.model_copy(update={"covers": covers}, deep=True))
        else:
            raise ValueError(f"a budget covering what no coverage names: {covers.kind}")
    return TripRequirements(
        parties=[p for p in requirements.parties if p.party != party], items=items, budgets=budgets
    )


def david_leaves(fact: TripChanged) -> TripChangeRequested:
    """The requirements in force without David, from booking's last fact of the trip, with the
    revision read: no new words and no wish withdrawn, so the change is all structure. No party
    writes it."""
    return TripChangeRequested(
        trip_id=fact.trip_id,
        customer_id=CUSTOMER_ID,
        requirements=without(fact.requirements, DAVID),
        requirements_revision=fact.requirements_revision,
        preferences="",
        withdrawn_wishes=[],
        reason=LEAVING,
    )


def differences(before: list[Wish], after: list[Wish], names: dict[int, str]) -> list[str]:
    """What a change did to the list, wish by wish by id: a wish no longer in force, a wish
    changed with what now differs, and a wish new."""
    now = {wish.id: wish for wish in after}
    lines = []
    for wish in before:
        if wish.id not in now:
            lines.append(f"    {wish.id} is no longer in force")
        elif now[wish.id] != wish:
            lines.append(f"    {wish.id} is now {changed_words(wish, now[wish.id], names)}")
    known = {wish.id for wish in before}
    lines += [f"    {wish.id} is new" for wish in after if wish.id not in known]
    return lines or ["    The list is unchanged."]


def changed_words(was: Wish, wish: Wish, names: dict[int, str]) -> str:
    """What differs in a wish kept under its id: its strength, who asks it, where it applies,
    and its words."""
    said = []
    if wish.strength != was.strength:
        said.append(wish.strength)
    if wish.asked_by != was.asked_by:
        said.append(f"asked by {asking(wish, names)}")
    if wish.applies_to != was.applies_to:
        said.append(f"for {applies_words(wish)}")
    if wish.words != was.words:
        said.append(f'worded "{wish.words}"')
    return ", ".join(said)


async def tell(
    conversation: Conversation, change: TripChangeRequested, within: float
) -> tuple[TripChanged, float] | None:
    """Send a change, and wait for `booking.TripChanged`: the fact and the seconds it took, or
    None when booking refused the change."""
    # The change's plan requests are on planning's topic and may arrive before
    # `booking.TripChanged`, so the count starts before the change is published.
    conversation.passed.clear()
    started = time.monotonic()
    await conversation.say(change)
    answer = await conversation.hear(
        event_types.TRIP_CHANGED, event_types.TRIP_ACTION_REFUSED, within=within
    )
    if answer.type == event_types.TRIP_ACTION_REFUSED:
        console.success(f"booking refused the change: {answer.data['reason']}.")
        return None
    return TripChanged.model_validate(answer.data), time.monotonic() - started


def show_before(fact: TripCreated | TripChanged) -> None:
    print("\n".join(["The wishes in force before the change:", *wish_lines(fact)]), flush=True)


def show_differences(before: TripCreated | TripChanged, after: TripChanged) -> None:
    names = party_names(before.requirements.parties)
    lines = differences(before.wishes, after.wishes, names)
    print("\n".join(["  What the change did to the list:", *lines]), flush=True)


async def replanned(conversation: Conversation) -> ProposalReady | None:
    """Follow the change to its proposal, then count the plan requests on the way, naming their
    lanes in order: each request is in the lane of its item, so they may arrive in any order."""
    again = await proposed(conversation)
    # Each lane whole, as its event holds it, sorted as text: the items' order for a trip of
    # fewer than ten items; from ten, `[1,10]` sorts before `[1,3]`.
    asked = sorted(
        e.partitionkey for e in conversation.passed if e.type == event_types.PLAN_REQUESTED
    )
    lanes = ", ".join(asked) or "none"
    console.success(f"{len(asked)} plan request(s) after the change, in lane(s) {lanes}.")
    return again


async def second_thoughts(conversation: Conversation, created: TripCreated) -> None:
    """Anna's new words, then David leaving, each followed to its proposal; then a selection."""
    print(f'\nAnna writes: "{NEW_WORDS}"\n', flush=True)
    show_before(created)
    told = await tell(conversation, new_words(created), within=TRIP_WITHIN)
    if told is None:
        return
    changed, with_words = told
    show_differences(created, changed)
    print(
        f"  booking.TripChanged came {with_words:.1f} seconds after the change: the change "
        "states new words, so the merge turn ran first.",
        flush=True,
    )
    if await replanned(conversation) is None:
        return

    print(
        "\nDavid cannot come. The customer sends the requirements without him and without his "
        "own flights, and no words.\n",
        flush=True,
    )
    show_before(changed)
    told = await tell(conversation, david_leaves(changed), within=ANSWER_WITHIN)
    if told is None:
        return
    left, alone = told
    show_differences(changed, left)
    print(
        "  No model was asked: the change states no new words, and an item losing only a party "
        "who left needs no wish placed again, so no merge turn was due. Booking's code brought "
        f"the list up to date, and booking.TripChanged came {alone:.1f} seconds after the "
        f"change, against {with_words:.1f} seconds for Anna's words.",
        flush=True,
    )
    final = await replanned(conversation)
    if final is not None:
        await select(conversation, final)


async def main() -> None:
    async with event_broker(SOURCE, start="beginning") as broker:
        conversation = Conversation(broker)
        await conversation.listen()
        listening = asyncio.create_task(broker.run())

        opened = await open_trip(conversation, the_trip(conversation_id=str(uuid4())))
        ready = None if opened is None else await proposed(conversation)
        if ready is not None:
            await second_thoughts(conversation, TripCreated.model_validate(opened.data))
        await hang_up(listening)


if __name__ == "__main__":
    asyncio.run(main())
