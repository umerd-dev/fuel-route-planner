"""Turn the start and finish the user typed into points in the USA.

Two forms, neither needing a network call:

1. ``lat,lng``: used as given.
2. ``City, ST`` (or ``City, State``): looked up in the Census places the
   app ships with. A name must point to one place in its state.
"""

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from stations.cleaning import CONTIGUOUS_US_STATES
from stations.dataset import GAZETTEER
from stations.geocoding import Geocoder, Point, read_census_gazetteer

DATA_DIR = Path(__file__).resolve().parent / "data"
PLACES_PATH = DATA_DIR / "places.txt"

MAX_LENGTH = 200

COORDINATES = re.compile(r"\s*([+-]?\d{1,3}(?:\.\d+)?)\s*,\s*([+-]?\d{1,3}(?:\.\d+)?)\s*")

# fmt: off
STATE_NAMES = {
    "ALABAMA": "AL", "ALASKA": "AK", "ARIZONA": "AZ", "ARKANSAS": "AR",
    "CALIFORNIA": "CA", "COLORADO": "CO", "CONNECTICUT": "CT", "DELAWARE": "DE",
    "DISTRICT OF COLUMBIA": "DC", "WASHINGTON DC": "DC", "FLORIDA": "FL",
    "GEORGIA": "GA", "HAWAII": "HI", "IDAHO": "ID", "ILLINOIS": "IL", "INDIANA": "IN",
    "IOWA": "IA", "KANSAS": "KS", "KENTUCKY": "KY", "LOUISIANA": "LA", "MAINE": "ME",
    "MARYLAND": "MD", "MASSACHUSETTS": "MA", "MICHIGAN": "MI", "MINNESOTA": "MN",
    "MISSISSIPPI": "MS", "MISSOURI": "MO", "MONTANA": "MT", "NEBRASKA": "NE",
    "NEVADA": "NV", "NEW HAMPSHIRE": "NH", "NEW JERSEY": "NJ", "NEW MEXICO": "NM",
    "NEW YORK": "NY", "NORTH CAROLINA": "NC", "NORTH DAKOTA": "ND", "OHIO": "OH",
    "OKLAHOMA": "OK", "OREGON": "OR", "PENNSYLVANIA": "PA", "RHODE ISLAND": "RI",
    "SOUTH CAROLINA": "SC", "SOUTH DAKOTA": "SD", "TENNESSEE": "TN", "TEXAS": "TX",
    "UTAH": "UT", "VERMONT": "VT", "VIRGINIA": "VA", "WASHINGTON": "WA",
    "WEST VIRGINIA": "WV", "WISCONSIN": "WI", "WYOMING": "WY",
    "PUERTO RICO": "PR", "GUAM": "GU", "AMERICAN SAMOA": "AS",
    "US VIRGIN ISLANDS": "VI", "NORTHERN MARIANA ISLANDS": "MP",
}
# fmt: on


class LocationError(ValueError):
    """The input names no usable location."""


class InvalidLocation(LocationError):
    """Empty, too long, or coordinates out of range."""


class LocationNotFound(LocationError):
    """No source knows the place."""


@dataclass(frozen=True)
class Location:
    point: Point
    label: str
    source: str  # "coordinates" or "gazetteer"


@cache
def places() -> Geocoder:
    """Census places, incorporated before CDPs, then aliases ("Boise")."""
    with PLACES_PATH.open(encoding="utf-8", newline="") as handle:
        index = read_census_gazetteer(handle)
    return Geocoder([(GAZETTEER, index.names), (GAZETTEER, index.cdps), (GAZETTEER, index.aliases)])


def region_code(text: str) -> str:
    """Map "Illinois", "il", "IL." or "D.C." to its code; anything else is
    upper-cased."""
    region = " ".join(text.upper().replace(".", "").split())
    return STATE_NAMES.get(region, region)


def split_place(text: str) -> tuple[str, str, bool] | None:
    """(city, region, whether a comma separated them) from "City, ST",
    "City, State" or "City ST"."""
    if "," in text:
        city, _, region = text.rpartition(",")
        return city.strip(), region_code(region), True
    words = text.rsplit(maxsplit=1)
    if len(words) == 2 and len(words[1].replace(".", "")) == 2:
        return words[0], region_code(words[1]), False
    return None


def resolve(text: str) -> Location:
    """The point ``text`` names, or a LocationError."""
    text = " ".join(text.split())
    if not text:
        raise InvalidLocation("location is empty")
    if len(text) > MAX_LENGTH:
        raise InvalidLocation(f"location is longer than {MAX_LENGTH} characters")
    if match := COORDINATES.fullmatch(text):
        return from_coordinates(float(match[1]), float(match[2]))

    place = split_place(text)
    if place:
        city, region, _ = place
        if region in CONTIGUOUS_US_STATES and city and (found := places().geocode(city, region)):
            return Location(found.point, f"{city}, {region}", "gazetteer")
    raise LocationNotFound(f'"{text}" is not a known city; use "City, ST" or "lat,lng"')


def from_coordinates(lat: float, lng: float) -> Location:
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise InvalidLocation("latitude must be within ±90 and longitude within ±180")
    return Location(Point(lat, lng), f"{lat:.5f},{lng:.5f}", "coordinates")
