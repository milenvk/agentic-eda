"""The in-memory relay: a signal reaches every stream of its channel, and no other."""

from chat_channel.memory_live_relay import InMemoryLiveRelay


async def test_a_signal_reaches_everyone_streaming_its_channel_and_nobody_else():
    relay = InMemoryLiveRelay()

    async with relay.stream("chat:1") as anna, relay.stream("chat:1") as anna_too, relay.stream("chat:2") as david:  # fmt: skip
        # Each stream holds the signals published once it is entered, read or not.
        await relay.publish("chat:1", {"seq": 12})
        await relay.publish("chat:9", {"seq": 1})  # nobody is listening, and that is no error
        await relay.publish("chat:2", {"seq": 4})

        assert await anext(anna) == {"seq": 12}
        assert await anext(anna_too) == {"seq": 12}
        assert await anext(david) == {"seq": 4}  # the first of David's, so Anna's never reached him
