"""Turn the start and finish the user typed into points in the USA.

In order of cost:

1. ``lat,lng``: used as given (no call).
2. ``City, ST`` (or ``City, State``): looked up in the Census places the
   app ships with (no call). A name that is ambiguous within its state, or
   not a Census place, goes to step 3, which must agree on the state.
3. Anything else: the geocoding provider (one call, cached for 30 days).
   It searches the USA only, except when the text ends in a qualifier that
   is not a US state ("Paris, France"): then it searches the world, so a
   foreign place is recognised as one instead of becoming Paris, Texas.

Every answer must lie in the 48 contiguous states or DC: the trip is a
road trip within the USA, and the station data covers only those states.
"""

import hashlib
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from django.contrib.gis.geos import GEOSGeometry
from django.contrib.gis.geos import Point as GeosPoint
from django.core.cache import cache as django_cache

from routing.clients import GeocodingClient
from stations.cleaning import CONTIGUOUS_US_STATES, OUT_OF_AREA_REGIONS
from stations.dataset import GAZETTEER
from stations.geocoding import Geocoder, Point, read_census_gazetteer

DATA_DIR = Path(__file__).resolve().parent / "data"
PLACES_PATH = DATA_DIR / "places.txt"
OUTLINE_PATH = DATA_DIR / "contiguous_us.geojson"

MAX_LENGTH = 200
GEOCODE_TTL = 30 * 24 * 3600
GEOCODE_MISS_TTL = 24 * 3600
_MISS = "miss"  # cached when the provider found nothing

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
# Regions outside the service area: the ones the station cleaner knows
# (Alaska, Hawaii, Canadian provinces), US territories, and Canadian and
# Mexican names. A geocoder limited to the USA would silently misread them:
# "Toronto, ON" comes back as Toronto, Ohio. ("CA" stays California.)
OUTSIDE_REGIONS = OUT_OF_AREA_REGIONS | frozenset(
    {"PR", "GU", "AS", "VI", "MP", "CANADA", "MEXICO", "MX", "ALBERTA", "BRITISH COLUMBIA"}
    | {"MANITOBA", "NEW BRUNSWICK", "NEWFOUNDLAND", "NEWFOUNDLAND AND LABRADOR"}
    | {"NOVA SCOTIA", "ONTARIO", "QUEBEC", "SASKATCHEWAN", "YUKON"}
)


class LocationError(ValueError):
    """The input names no usable location."""


class InvalidLocation(LocationError):
    """Empty, too long, or coordinates out of range."""


class LocationNotFound(LocationError):
    """No source knows the place."""


class LocationOutsideUSA(LocationError):
    """The place is outside the contiguous United States."""


@dataclass(frozen=True)
class Location:
    point: Point
    label: str
    source: str  # "coordinates", "gazetteer" or "geocoder"
    api_call: bool = False  # True when the geocoder was called (not cached)


@cache
def places() -> Geocoder:
    """Census places, incorporated before CDPs, then aliases ("Boise")."""
    with PLACES_PATH.open(encoding="utf-8", newline="") as handle:
        index = read_census_gazetteer(handle)
    return Geocoder([(GAZETTEER, index.names), (GAZETTEER, index.cdps), (GAZETTEER, index.aliases)])


@cache
def contiguous_us():
    return GEOSGeometry(OUTLINE_PATH.read_text(encoding="utf-8")).prepared


def in_contiguous_us(point: Point) -> bool:
    return contiguous_us().contains(GeosPoint(point.lng, point.lat))


def preload() -> None:
    """Load the reference data now (about 1 s), not in the first request."""
    places()
    contiguous_us()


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


def resolve(text: str, geocoder: GeocodingClient | None) -> Location:
    """The point ``text`` names; a LocationError if there is none in the
    contiguous USA. ``geocoder`` may be None (no provider configured).

    When the geocoder is called, its failures (ProviderError,
    ProviderTimeout) are raised as they are.
    """
    text = " ".join(text.split())
    if not text:
        raise InvalidLocation("location is empty")
    if len(text) > MAX_LENGTH:
        raise InvalidLocation(f"location is longer than {MAX_LENGTH} characters")
    if match := COORDINATES.fullmatch(text):
        return from_coordinates(float(match[1]), float(match[2]))

    place = split_place(text)
    state, us_only = "", True
    if place:
        city, region, comma = place
        if region in OUTSIDE_REGIONS:
            raise LocationOutsideUSA(f"{text} is outside the contiguous United States")
        if region in CONTIGUOUS_US_STATES:
            if city and (found := places().geocode(city, region)):
                return Location(found.point, f"{city}, {region}", "gazetteer")
            # "City, ST": the geocoder must agree on the state. Without a
            # comma the last word may be a street suffix ("12 Oak Ct").
            state = region if comma else ""
        elif comma:
            us_only = False  # an unknown qualifier may be a country
    return from_geocoder(text, state, geocoder, us_only)


def from_coordinates(lat: float, lng: float) -> Location:
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise InvalidLocation("latitude must be within ±90 and longitude within ±180")
    point = Point(lat, lng)
    if not in_contiguous_us(point):
        raise LocationOutsideUSA(f"{lat},{lng} is outside the contiguous United States")
    return Location(point, f"{lat:.5f},{lng:.5f}", "coordinates")


def from_geocoder(
    text: str, state: str, geocoder: GeocodingClient | None, us_only: bool = True
) -> Location:
    if geocoder is None:
        raise LocationNotFound(
            f'"{text}" is not a known city; use "City, ST" or "lat,lng" '
            "(free-text search needs ORS_API_KEY)"
        )
    key = "geocode:v1:" + hashlib.sha256(text.casefold().encode()).hexdigest()
    cached = django_cache.get(key)
    api_call = cached is None
    if api_call:
        result = geocoder.geocode(text, us_only=us_only)
        django_cache.set(key, result or _MISS, GEOCODE_TTL if result else GEOCODE_MISS_TTL)
    else:
        result = None if cached == _MISS else cached

    if result is None or not result.precise:
        raise LocationNotFound(f'no place found for "{text}"')
    if result.country != "USA" or result.state not in CONTIGUOUS_US_STATES:
        raise LocationOutsideUSA(f"{result.label} is outside the contiguous United States")
    if state and result.state != state:
        raise LocationNotFound(f'no place found for "{text}"')
    return Location(result.point, result.label, "geocoder", api_call)
