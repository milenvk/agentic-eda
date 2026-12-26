"""The proofs of the evaluation's channels: each message of a script published as its channel
publishes it, the messages naming none on the channel of the one before them, a run set on one
channel throughout, what a record says of each reply (its channel, its length, the limit of that
channel's form), a records file of another channel refused, the freeze over both files of the
prompt, and the cases of group S on their right calls.
"""

import json
from datetime import timedelta

import checks
import front_desk_eval
import pytest
import scripted
from change_calls import Change
from checks import Outcome
from front_desk import prompts, turns
from front_desk_cases import (
    ASKED,
    CASES,
    MARCH_8,
    Case,
    IfAsked,
    Later,
    Says,
    at,
    by_id,
    customer,
)
from front_desk_conversations import CONVERSATIONS, conversation_by_id
from scripted import says
from travel_agency.events.customer import FORMS

GROUP_S = [case for case in CASES if case.group == "S"]
SMS_LIMIT = FORMS["sms"].reply_characters


def on_channels(record: dict) -> list[tuple[str, str]]:
    """The author and the channel of each stored row of a run, in order, its calls left out."""
    return [(row["kind"], row["channel"]) for row in record["rows"] if row["kind"] != "run"]


def the_customers(record: dict) -> list[str]:
    """The channel of each message of the customer, in order."""
    return [channel for kind, channel in on_channels(record) if kind == "customer"]


def a_case(*steps: Says, **fields) -> Case:
    return Case(id="X1", group="X", title="A case of a test.", steps=list(steps), **fields)


# --- the channel of each message


def test_every_table_of_the_channels_names_the_same_channels_and_the_same_events():
    """The runner's senders, the events read by the invariants, the Front Desk's announcements
    and its stores: a channel added to one and left out of another fails here."""
    assert set(front_desk_eval.SENDERS) == set(checks.CHANNELS) == set(turns.ANNOUNCED)
    assert set(checks.CHANNELS) == set(turns.STORED_ON.values()) == set(FORMS)
    for channel, (_, event) in front_desk_eval.SENDERS.items():
        made = event("m1", "Hello.")
        assert made.event_type == checks.CHANNELS[channel].sent
        assert turns.STORED_ON[type(made)] == channel


async def test_a_message_is_published_as_its_channel_publishes_it(scripted_model):
    scripted.script(says("Hello."))
    case = a_case(
        customer("Good morning.", at(MARCH_8, 9)),
        customer("Are you there?", at(MARCH_8, 10), channel="sms"),
    )

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    assert on_channels(record) == [
        ("customer", "chat"), ("agent", "chat"), ("customer", "sms"), ("agent", "sms"),
    ]  # fmt: skip
    (typed,) = [e for e in record["events"] if e["type"] == "customer.ChatCustomerSent"]
    (texted,) = [e for e in record["events"] if e["type"] == "customer.SmsCustomerSent"]
    assert typed["data"]["client_msg_id"] == typed["id"] == typed["correlationid"]
    assert texted["data"]["message_id"] == texted["id"] == texted["correlationid"]
    assert texted["data"]["from_phone"] == front_desk_eval.ANNA.phone
    assert record["channel"] is None and record["invariants"] == []


async def test_a_later_message_naming_no_channel_is_on_the_channel_of_the_one_before_it(
    scripted_model,
):
    scripted.script(says("Hello."))

    def later(second: int, **named) -> Later:
        return Later(at=at(MARCH_8, 9) + timedelta(seconds=second), text="And another.", **named)

    case = a_case(
        customer("Hello.", at(MARCH_8, 9), later=[later(5), later(10, channel="sms"), later(15)])
    )

    record = await front_desk_eval.run_case(case, run=1, label="proof")

    assert the_customers(record) == ["chat", "chat", "sms", "sms"]
    assert record["reply_channel"] == "sms" and record["invariants"] == []


async def test_the_customers_next_message_is_on_the_channel_of_the_message_it_follows(
    scripted_model,
):
    """W2, its last message by SMS, asking first: the next message is by SMS, and on the chat
    where it names the chat."""
    case = by_id("W2")
    last = case.last.model_copy(update={"channel": "sms"})
    texting = case.model_copy(update={"steps": [*case.steps[:-1], last]})
    typing = texting.model_copy(
        update={"if_asked": case.if_asked.model_copy(update={"channel": "chat"})}
    )

    for each, expected in ((texting, "sms"), (typing, "chat")):
        scripted.script(*front_desk_eval.rules_of(each, asked=True))
        record = await front_desk_eval.run_case(each, run=1, label="proof")
        assert record["asked_first"] and the_customers(record)[-2:] == ["sms", expected]
        assert record["first"]["reply_channel"] == "sms"
        assert record["reply_channel"] == expected
        assert record["invariants"] == []


async def test_a_conversations_turn_is_on_the_channel_of_the_message_before_it(scripted_model):
    """K1, its first turn by SMS: every later message follows it there."""
    k1 = conversation_by_id("K1")
    (first, *_) = k1.turns
    steps = [
        step.model_copy(update={"channel": "sms"}) if step is first else step for step in k1.steps
    ]
    moved = k1.model_copy(update={"steps": steps})

    record = await front_desk_eval.run_conversation(moved, run=1, label="dry", dry=True)

    assert record["right"] is Outcome.RIGHT and record["invariants"] == []
    assert set(the_customers(record)) == {"sms"}
    assert {turn["reply_channel"] for turn in record["turns"]} == {"sms"}
    assert all(turn.channel is None for each in CONVERSATIONS for turn in each.turns)


async def test_a_message_on_a_channel_with_no_sender_refuses_the_script(scripted_model):
    said = customer("Hello.", at(MARCH_8, 9), channel="email")
    later = Later(at=at(MARCH_8, 10), text="And this.", channel="email")
    after = IfAsked(at=at(MARCH_8, 11), text="Yes.", channel="email")
    asking = by_id("W2")
    k1 = conversation_by_id("K1")
    turned = [
        step.model_copy(update={"channel": "email"}) if step is k1.turns[1] else step
        for step in k1.steps
    ]

    for script in (
        a_case(said),
        a_case(customer("Hello.", at(MARCH_8, 9), later=[later])),
        asking.model_copy(update={"if_asked": after}),
        k1.model_copy(update={"steps": turned}),
    ):
        assert "names a channel with no sender: email" in front_desk_eval.refused(script)
    with pytest.raises(front_desk_eval.Refused, match="no sender"):
        await front_desk_eval.run_case(a_case(said), run=1, label="proof")


# --- a run set on one channel


@pytest.mark.parametrize("script", [*GROUP_S, *CONVERSATIONS], ids=lambda script: script.id)
async def test_a_run_set_on_sms_has_every_message_and_every_reply_by_sms(scripted_model, script):
    for branched, asked in front_desk_eval.paths(script, scripted=True):
        play = {"run": 1, "label": "dry", "dry": True, "asked": asked, "channel": "sms"}
        if script in CONVERSATIONS:
            record = await front_desk_eval.run_conversation(script, branched=branched, **play)
            replies = record["turns"]
            assert record["right"] is Outcome.RIGHT
        else:
            record = await front_desk_eval.run_case(script, **play)
            replies = [record]
            assert checks.is_right(checks.right_run(record))

        assert record["channel"] == "sms" and record["invariants"] == []
        assert {channel for _, channel in on_channels(record)} == {"sms"}
        assert {reply["reply_channel"] for reply in replies} == {"sms"}
        assert "customer.ChatCustomerSent" not in {event["type"] for event in record["events"]}


async def test_the_command_sets_the_channel_of_every_message_and_refuses_one_with_no_sender(
    tmp_path, capsys
):
    out = tmp_path / "sms.jsonl"
    chosen = ["--scripted", "--cases", "S3", "--runs", "1", "--out", str(out)]

    assert await front_desk_eval.main([*chosen, "--channel", "sms"]) == 0

    (record,) = front_desk_eval.records_in(out)
    assert record["channel"] == "sms" and the_customers(record) == ["sms", "sms"]
    with pytest.raises(SystemExit):
        await front_desk_eval.main([*chosen, "--channel", "email"])
    assert "invalid choice" in capsys.readouterr().err


async def test_the_earlier_turns_are_rehearsed_on_the_channel_set(scripted_model, monkeypatch):
    seen = []
    player = front_desk_eval.Player

    class Seen(player):
        def __init__(self, *arguments, **named):
            super().__init__(*arguments, **named)
            seen.append(self)

    monkeypatch.setattr(front_desk_eval, "Player", Seen)

    await front_desk_eval.rehearse(by_id("S3"), "sms")
    await front_desk_eval.rehearse(by_id("S3"))

    assert [each.rows()[0]["channel"] for each in seen] == ["sms", "chat"]


# --- the reply's channel, its length and its limit


async def test_a_record_holds_the_channel_and_the_length_of_the_reply_and_the_forms_limit(
    scripted_model,
):
    scripted.script(says("Two rooms, or one?"))
    texted = await front_desk_eval.run_case(by_id("S2"), run=1, label="proof")
    scripted.script(says("Two rooms, or one?"))
    typed = await front_desk_eval.run_case(by_id("A7"), run=1, label="proof")

    held = ("reply", "reply_channel", "reply_length", "reply_limit", "unknown")
    assert [texted[key] for key in held] == ["Two rooms, or one?", "sms", 18, SMS_LIMIT, ["rooms"]]
    assert [typed[key] for key in held] == ["Two rooms, or one?", "chat", 18, None, ["grouping"]]


async def test_a_turn_storing_no_words_of_the_model_has_no_channel_and_no_length(
    scripted_model, monkeypatch
):
    monkeypatch.setenv("OPENAI_API_BASE", "http://127.0.0.1:9/v1")  # nothing listens there

    record = await front_desk_eval.run_case(by_id("S2"), run=1, label="proof")

    assert record["ended"] == "failed" and record["reply"] == ""
    assert [record[key] for key in ("reply_channel", "reply_length", "reply_limit")] == [None] * 3


async def test_a_run_asking_first_and_a_conversation_hold_each_replys_channel_and_length(
    scripted_model,
):
    case = by_id("W2")
    scripted.script(*front_desk_eval.rules_of(case, asked=True))
    record = await front_desk_eval.run_case(case, run=1, label="proof", channel="sms")

    first = record["first"]
    assert (first["reply_channel"], first["reply_length"]) == ("sms", len(ASKED))
    assert first["reply_limit"] == record["reply_limit"] == SMS_LIMIT
    assert record["reply_length"] == len(record["reply"]) > 0

    k5 = await front_desk_eval.run_conversation(
        conversation_by_id("K5"), run=1, label="dry", dry=True
    )
    assert [turn["reply_length"] for turn in k5["turns"]] == [
        len(turn["reply"]) for turn in k5["turns"]
    ]
    assert {turn["reply_channel"] for turn in k5["turns"]} == {"chat"}


# --- a records file holds the runs of one channel


async def test_a_records_file_of_another_channel_is_refused_before_any_request(
    scripted_model, tmp_path
):
    out = tmp_path / "runs.jsonl"
    named = {"runs": 1, "label": "proof", "development": True}
    scripted.script(says("Hello."))
    await front_desk_eval.evaluate([by_id("F4")], out, **named)
    asked = len(scripted.requests())

    with pytest.raises(front_desk_eval.Refused, match="a record of another channel"):
        await front_desk_eval.evaluate([by_id("F4")], out, channel="sms", **named)
    with pytest.raises(front_desk_eval.Refused, match="a record of another channel"):
        await front_desk_eval.evaluate(
            [by_id("F4")], out, runs=1, label="dry", scripted=True, channel="sms"
        )

    assert len(scripted.requests()) == asked
    (record,) = front_desk_eval.records_in(out)
    assert record["channel"] is None
    texted = tmp_path / "sms.jsonl"
    await front_desk_eval.evaluate([by_id("F4")], texted, channel="sms", **named)
    with pytest.raises(front_desk_eval.Refused, match="every message on the channel sms"):
        await front_desk_eval.evaluate([by_id("F4")], texted, **named)


async def test_a_summary_reads_the_runs_of_one_channel_alone(scripted_model):
    scripted.script(says("Hello."))
    typed = await front_desk_eval.run_case(by_id("F4"), run=1, label="proof")
    texted = await front_desk_eval.run_case(by_id("F4"), run=2, label="proof", channel="sms")

    assert front_desk_eval.summary([typed]) and front_desk_eval.summary([texted])
    with pytest.raises(ValueError, match="more than one channel"):
        front_desk_eval.summary([typed, texted])


def test_a_record_naming_no_channel_was_run_with_each_message_on_its_scripts():
    assert checks.loaded({"case": "F4", "counts_shape": checks.SHAPE})["channel"] is None
    assert checks.loaded({"case": "F4", "channel": "sms"})["channel"] == "sms"


# --- the freeze over both files of the prompt


def test_the_freeze_and_the_search_for_shared_words_read_both_files_of_the_prompt():
    texts = front_desk_eval.prompt_texts()

    assert set(texts) == {"front_desk", "front_desk_form"}
    frozen = front_desk_eval.frozen_text()
    for name in texts:
        assert prompts.text(name) == texts[name] and texts[name] in frozen
    form = " ".join(prompts.text("front_desk_form").split()[:6])
    sharing = a_case(customer(f"Hello. {form}", at(MARCH_8, 9)))
    assert front_desk_eval.shared_with_frozen([sharing])["X1"]


def test_a_form_changed_with_the_checksum_kept_stops_the_runner(monkeypatch):
    shipped = front_desk_eval.prompt_texts()
    form = {**shipped, "front_desk_form": shipped["front_desk_form"] + "Be brief."}
    monkeypatch.setattr(front_desk_eval, "prompt_texts", lambda: form)

    with pytest.raises(front_desk_eval.Refused, match="the prompt's sha256"):
        front_desk_eval.assert_frozen()


def test_a_file_of_the_prompt_left_out_of_the_freeze_is_refused(monkeypatch):
    monkeypatch.setattr(front_desk_eval, "PROMPTS", ("front_desk",))

    with pytest.raises(front_desk_eval.Refused, match="front_desk_form"):
        front_desk_eval.prompt_texts()


# --- the cases of group S


def test_group_s_moves_between_the_channels_as_each_case_says():
    """The channels of each case's messages, in order; every other case is on the chat."""
    said = {
        case.id: [message.channel for step in case.messages for message in (step, *step.later)]
        for case in GROUP_S
    }

    assert said == {
        "S1": ["sms", "sms"],
        "S2": ["sms"],
        "S3": ["chat", "sms"],
        "S4": ["chat", "chat", "sms"],
        "S5": ["sms", "chat"],
        "S6": ["chat", "sms"],
        "S7": ["chat", "sms"],
    }
    others = [case for case in CASES if case.group != "S"]
    assert all(step.channel == "chat" for case in others for step in case.messages)
    assert [case.id for case in GROUP_S if case.last.later] == ["S6"]
    assert [case.id for case in GROUP_S if case.last.waits] == ["S7"]
    assert all(isinstance(case.change, Change) == (case.id == "S7") for case in GROUP_S)


async def test_a_text_waiting_while_a_fact_is_told_on_the_chat_is_answered_by_sms(scripted_model):
    """S7: the record of the proposal stands after the text, on the chat, so the view shown to
    the model ends there, with the update of the move back to the chat, and the reply goes by
    SMS, the request sent once."""
    case = by_id("S7")
    scripted.script(*front_desk_eval.rules_of(case))
    record = await front_desk_eval.run_case(case, run=1, label="proof")

    assert on_channels(record)[-5:] == [
        ("record", "chat"), ("customer", "sms"), ("record", "chat"), ("agent", "sms"),
        ("record", "sms"),
    ]  # fmt: skip
    (request, *_) = [r for r in scripted.requests() if r["model"] == scripted.MODEL]
    told = [
        json.loads(message["content"])
        for message in request["messages"]
        if message["role"] == "tool" and "moved_to" in (message["content"] or "")
    ]
    assert told == [
        {"moved_from": "chat", "moved_to": "sms"},
        {"moved_from": "sms", "moved_to": "chat"},
    ]
    assert request["messages"][-1]["role"] == "tool"
    assert [each["type"] for each in record["staged"]] == ["booking.TripChangeRequested"]
    assert record["invariants"] == []
