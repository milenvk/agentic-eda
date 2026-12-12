"""The world every simulator draws from: cities, their airports and hotels, the airlines,
and the routes.

The facts are in `world.json`. Every simulator prices in US dollars and keeps time in UTC,
so nothing in the application converts a currency or a time zone.
"""

import json
import math
import random
from importlib import resources
from typing import Literal

from pydantic import BaseModel

CURRENCY = "USD"
LONGEST_NONSTOP_KM = 14_000
EARTH_RADIUS_KM = 6_371


# A hotel's possible amenities, each listed by a hotel in this order
AMENITIES = (
    "pool",
    "gym",
    "spa",
    "breakfast included",
    "laundry",
    "airport shuttle",
    "parking",
    "restaurant",
)
Amenity = Literal[AMENITIES]


class Hotel(BaseModel):
    name: str
    area: str  # in words: the district, its character, and a landmark near it
    stars: int
    nightly: float  # a room's usual rate for one night
    amenities: list[Amenity]


class City(BaseModel):
    name: str
    country: str
    continent: str
    code: str  # the IATA city code, covering every airport of the city
    airports: list[str]
    hub: bool = False
    latitude: float
    longitude: float
    hotels: list[Hotel]


class Airline(BaseModel):
    """An invented airline. A full-service one connects its passengers through its hub."""

    code: str  # two letters, the prefix of its flight numbers
    name: str
    kind: Literal["full-service", "low-cost"]
    continent: str  # where it flies its short routes
    hub: str | None  # the city code of its hub; a low-cost airline has none and flies nonstop


def _load() -> dict:
    text = resources.files(__package__).joinpath("world.json").read_text(encoding="utf-8")
    return json.loads(text)


_FACTS = _load()
CITIES = {entry["code"]: City(**entry) for entry in _FACTS["cities"]}
AIRLINES = {entry["code"]: Airline(**entry) for entry in _FACTS["airlines"]}


def find_cities(keyword: str) -> list[City]:
    """The city with this code, or else the cities matching a name or an airport code."""
    wanted = keyword.strip().casefold()
    coded = CITIES.get(wanted.upper())
    if coded is not None:
        return [coded]  # LON is London, although Barcelona's name contains it
    return [
        city
        for city in CITIES.values()
        if wanted in city.name.casefold()
        or wanted in (airport.casefold() for airport in city.airports)
    ]


def distance_km(a: City, b: City) -> float:
    """The great-circle distance between two cities, by the haversine formula."""
    lat_a, lat_b = math.radians(a.latitude), math.radians(b.latitude)
    half_lat = (lat_b - lat_a) / 2
    half_lon = math.radians(b.longitude - a.longitude) / 2
    h = math.sin(half_lat) ** 2 + math.cos(lat_a) * math.cos(lat_b) * math.sin(half_lon) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def nonstop(a: City, b: City) -> bool:
    """Airlines fly nonstop within a continent, and between a hub and any city in range."""
    if a.code == b.code or distance_km(a, b) > LONGEST_NONSTOP_KM:
        return False
    return a.continent == b.continent or a.hub or b.hub


def hub_airline(city: City) -> Airline | None:
    """The airline with its hub in the city, or None."""
    return next((airline for airline in AIRLINES.values() if airline.hub == city.code), None)


def connections(a: City, b: City) -> list[City]:
    """The hubs a one-stop journey can connect through, the shortest detour first."""
    hubs = [hub for hub in CITIES.values() if hub.hub and nonstop(a, hub) and nonstop(hub, b)]
    return sorted(hubs, key=lambda hub: distance_km(a, hub) + distance_km(hub, b))


def dice(*question) -> random.Random:
    """A generator seeded by the question asked, so the same question gets the same answer."""
    return random.Random("|".join(str(part) for part in question))
