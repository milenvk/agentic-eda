"""Unit tests for the hotel simulator, called through an MCP client as the Planner calls it."""

from mcp import Client

from hotel_reservation_system_sim.server import mcp
from supplier_world import world

THREE_NIGHTS = {
    "city": "LIS",
    "check_in": "2026-10-01",
    "check_out": "2026-10-04",
    "rooms": 1,
    "adults": 2,
    "child_ages": [],
}


async def search(**changes):
    async with Client(mcp) as client:
        return await client.call_tool("search_availability", {**THREE_NIGHTS, **changes})


async def offers(**changes) -> list[dict]:
    result = await search(**changes)
    assert not result.is_error, result.content
    return result.structured_content["offers"]


async def test_the_tool_describes_itself_to_a_client():
    async with Client(mcp) as client:
        (tool,) = (await client.list_tools()).tools
    assert tool.name == "search_availability"
    asked = {"city", "check_in", "check_out", "rooms", "adults", "child_ages"}
    assert set(tool.input_schema["required"]) == asked


async def test_the_same_question_finds_the_same_rooms_at_the_same_rates():
    def facts(found):
        return [(o["offer_id"], o["rooms_left"], o["total"]) for o in found]

    assert facts(await offers()) == facts(await offers())
    assert facts(await offers()) != facts(await offers(check_in="2026-10-02"))


async def test_each_hotel_is_offered_under_each_rate_plan_with_its_cancellation_policy():
    found = await offers()
    by_plan = {
        plan: {o["hotel"]: o for o in found if o["rate_plan"] == plan}
        for plan in ("FLEXIBLE", "SEMI_FLEX", "ADVANCE")
    }
    flexible, semi_flex, advance = by_plan.values()

    assert {o["rate_plan"] for o in found} == set(by_plan)
    assert flexible and flexible.keys() == semi_flex.keys() == advance.keys()
    for hotel, offer in flexible.items():
        assert offer["cancellation"] == "free cancellation until 48 hours before arrival"
        assert semi_flex[hotel]["cancellation"] == "free cancellation until 14 days before arrival"
        assert advance[hotel]["cancellation"] == "no refund once booked"
        # the last hour of a free cancellation, as a number beside the words
        assert offer["free_cancellation_until"] == 48
        assert semi_flex[hotel]["free_cancellation_until"] == 14 * 24
        assert advance[hotel]["free_cancellation_until"] is None
        # the price of flexibility
        assert advance[hotel]["total"] < semi_flex[hotel]["total"] < offer["total"]
        assert offer["currency"] == "USD"
        assert offer["area"]  # what a preference is judged against


async def test_no_rate_plan_is_beaten_by_another_on_the_total_and_the_flexibility_together():
    """A rate plan is as flexible as another where its free cancellation ends as late or later
    (fewer hours before arrival); one with no free cancellation is the least flexible."""

    def notice(offer) -> float:
        hours = offer["free_cancellation_until"]
        return float("inf") if hours is None else hours

    def beats(one, other) -> bool:
        as_good = one["total"] <= other["total"] and notice(one) <= notice(other)
        return as_good and (one["total"], notice(one)) != (other["total"], notice(other))

    for asked in ({}, {"child_ages": [7, 9]}, {"city": "TYO", "rooms": 2, "adults": 3}):
        by_hotel: dict[str, list[dict]] = {}
        for offer in await offers(**asked):
            by_hotel.setdefault(offer["hotel"], []).append(offer)
        for same in by_hotel.values():
            assert len(same) == 3
            assert not [(a["rate_plan"], b["rate_plan"]) for a in same for b in same if beats(a, b)]


async def test_each_offer_states_its_hotels_amenities():
    found = await offers()
    andorinhas = next(o for o in found if o["hotel"] == "Pátio das Andorinhas")

    assert all(set(o["amenities"]) <= set(world.AMENITIES) for o in found)
    assert andorinhas["amenities"] == world.CITIES["LIS"].hotels[0].amenities
    assert any(o["amenities"] for o in found) and any("pool" in o["amenities"] for o in found)


async def test_a_hotel_without_rooms_enough_for_the_party_is_left_out():
    couple = await offers(rooms=1)
    big_party = await offers(rooms=6, adults=12)  # the most rooms any hotel ever has left

    assert all(o["rooms_left"] >= 1 for o in couple)
    assert all(o["rooms_left"] == 6 for o in big_party)
    assert len(big_party) < len(couple)


async def test_more_than_two_guests_to_a_room_take_a_family_room_at_a_higher_rate():
    def cheapest(found) -> dict:
        return min(found, key=lambda o: o["total"])

    couple = cheapest(await offers())
    family = cheapest(await offers(child_ages=[7, 9]))
    with_a_baby = cheapest(await offers(child_ages=[1]))  # in a cot, and not counted

    assert (couple["room"], family["room"], with_a_baby["room"]) == ("double", "family", "double")
    assert (family["rooms"], (await offers(rooms=2, adults=4))[0]["rooms"]) == (1, 2)
    assert family["total"] > couple["total"] == with_a_baby["total"]
    assert family["offer_id"].endswith("1R4G")


async def test_a_party_too_large_for_its_rooms_is_answered_too_few_rooms_by_a_field():
    """Too few rooms for the party is a field of the answer, beside no offer: a caller reads the
    field, and no words."""
    crowded = await search(adults=3, child_ages=[5, 8])

    assert not crowded.is_error, crowded.content
    assert crowded.structured_content == {"offers": [], "too_few_rooms": True}


async def test_an_answer_with_rooms_enough_is_not_too_few_rooms():
    found = await search()

    assert found.structured_content["too_few_rooms"] is False
    assert found.structured_content["offers"]


async def test_the_tool_states_the_field_of_too_few_rooms_in_its_output_schema():
    async with Client(mcp) as client:
        (tool,) = (await client.list_tools()).tools
    assert tool.output_schema["properties"]["too_few_rooms"]["type"] == "boolean"
    assert "too_few_rooms" in tool.output_schema["required"]


async def test_a_longer_stay_costs_more():
    def cheapest(found):
        return min(o["total"] for o in found)

    assert cheapest(await offers(check_out="2026-10-08")) > cheapest(await offers())


async def test_every_city_in_the_world_has_hotels_to_offer():
    assert await offers(city="NBO")
    assert await offers(city="Auckland")  # a supplier also finds a city by its name


async def test_a_question_that_cannot_be_answered_is_an_error_saying_why():
    unknown = await search(city="Atlantis")
    backwards = await search(check_out="2026-09-30")

    assert unknown.is_error and "Atlantis" in unknown.content[0].text
    assert backwards.is_error and "check_out" in backwards.content[0].text
