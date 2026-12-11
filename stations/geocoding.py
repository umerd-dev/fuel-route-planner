"""Geocode stations by city and state, offline sources first.

The price file has no coordinates and its addresses are mostly highway
exits, so stations are placed at their city. Sources are tried in order
(US Census Gazetteer, GeoNames, Nominatim). A name is only accepted when it
points to one location in its state: Pennsylvania alone has many
"Washington" townships, and a wrong guess would put a station hundreds of
miles from its real exit.

Pure Python (no Django), used by ``scripts/build_stations.py``.
"""

import csv
import math
import re
from collections.abc import Callable, Iterable
from itertools import combinations
from typing import IO, NamedTuple

GAZETTEER = "gazetteer"
GEONAMES = "geonames"
NOMINATIM = "nominatim"

# Two entries with the same name closer than this are the same place.
AMBIGUITY_MILES = 25
EARTH_RADIUS_MILES = 3958.8

_ABBREVIATIONS = {
    "ST": "SAINT",
    "STE": "SAINTE",
    "FT": "FORT",
    "MT": "MOUNT",
    "PT": "POINT",
    "HTS": "HEIGHTS",
    "SPGS": "SPRINGS",
    "JCT": "JUNCTION",
}
_DIRECTIONS = {"N": "NORTH", "S": "SOUTH", "E": "EAST", "W": "WEST"}
_PARENTHESES = re.compile(r"\(.*?\)")
# Census names end with their legal type in lower case ("Abbeville city",
# "Nashville-Davidson metropolitan government"), or CDP/CCD/UT.
_LEGAL_TYPE = re.compile(r"(?:\s+(?:[a-z]+|CDP|CCD|UT))+$")


class Point(NamedTuple):
    lat: float
    lng: float


class Match(NamedTuple):
    point: Point
    source: str


Lookup = Callable[[str, str], Point | None]


def normalize_place(name: str) -> str:
    """Matching key for a place name.

    Upper case, punctuation and spaces removed, common abbreviations
    expanded, so "Mc Calla", "McCalla", "St. Johns" and "Saint Johns" all
    meet their gazetteer spelling.
    """
    text = _PARENTHESES.sub(" ", name.upper()).replace("&", " AND ")
    text = re.sub(r"['.]", "", text)  # O'Fallon, St. Louis
    words = [_ABBREVIATIONS.get(word, word) for word in re.findall(r"[A-Z0-9]+", text)]
    if len(words) > 1 and words[0] in _DIRECTIONS:
        words[0] = _DIRECTIONS[words[0]]
    return "".join(words)


def census_name_keys(name: str) -> tuple[str, list[str]]:
    """The matching key of a Census place name, plus weaker aliases.

    "Augusta-Richmond County consolidated government (balance)" is known
    as Augusta, "Louisville/Jefferson County metro government" as
    Louisville and "Boise City city" as Boise, so the part before a hyphen,
    slash or comma and the name without a trailing "City" are aliases.
    They are tried only after every exact-name source.
    """
    base = _LEGAL_TYPE.sub("", _PARENTHESES.sub("", name).strip())
    aliases = []
    head = re.split(r"[-/,]", base, maxsplit=1)[0]
    if head != base:
        aliases.append(head)
    if base.endswith(" City"):
        aliases.append(base.removesuffix(" City"))
    return normalize_place(base), [normalize_place(alias) for alias in aliases]


def haversine_miles(a: Point, b: Point) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(h))


class AmbiguousPlace(LookupError):
    """The name points to more than one place in the state."""


def unambiguous(points: list[Point]) -> Point | None:
    """The first point, if every candidate is the same place; else None.

    "The same place" means every pair is within AMBIGUITY_MILES. Every
    source follows this rule, so a city name is never guessed.
    """
    if all(haversine_miles(a, b) <= AMBIGUITY_MILES for a, b in combinations(points, 2)):
        return points[0] if points else None
    return None


class PlaceIndex:
    """(name key, state) -> location, answering only for unambiguous names."""

    def __init__(self) -> None:
        self._points: dict[tuple[str, str], list[Point]] = {}

    def add(self, key: str, state: str, point: Point) -> None:
        self._points.setdefault((key, state), []).append(point)

    def lookup(self, city: str, state: str) -> Point | None:
        """The place's location, None if unknown; AmbiguousPlace if unclear."""
        points = self._points.get((normalize_place(city), state))
        if not points:
            return None
        point = unambiguous(points)
        if point is None:
            raise AmbiguousPlace(f"{city}, {state}")
        return point


class CensusIndex(NamedTuple):
    """One Census Gazetteer file, split by how much a name match is worth."""

    names: PlaceIndex  # incorporated places, towns and townships
    cdps: PlaceIndex  # Census-designated places: unincorporated, often tiny
    aliases: PlaceIndex


def read_census_gazetteer(handle: IO[str]) -> CensusIndex:
    """Index a Census Gazetteer file (places or county subdivisions)."""
    index = CensusIndex(PlaceIndex(), PlaceIndex(), PlaceIndex())
    reader = csv.reader(handle, delimiter="|")
    header = [column.strip() for column in next(reader)]
    usps, name = header.index("USPS"), header.index("NAME")
    lat, lng = header.index("INTPTLAT"), header.index("INTPTLONG")
    for row in reader:
        point = Point(float(row[lat]), float(row[lng]))
        key, alias_keys = census_name_keys(row[name])
        exact = index.cdps if row[name].endswith(" CDP") else index.names
        exact.add(key, row[usps], point)
        for alias in alias_keys:
            index.aliases.add(alias, row[usps], point)
    return index


# GeoNames populated-place codes worth matching. Left out: PPLX (sections of
# a place), PPLQ (abandoned), PPLH (historical), PPLW (destroyed).
GEONAMES_PLACE_CODES = frozenset({"PPL", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLC", "PPLL", "PPLS"})


def read_geonames(handle: IO[str]) -> PlaceIndex:
    """Index the populated places of a GeoNames country dump (``US.txt``).

    GeoNames lists unincorporated communities the Census leaves out, such as
    "Breezewood, PA", a truck stop town on I-70.
    """
    index = PlaceIndex()
    for row in csv.reader(handle, delimiter="\t", quoting=csv.QUOTE_NONE):
        # columns: 2 ascii name, 4 lat, 5 lng, 6 feature class, 7 code, 10 state
        if row[6] == "P" and row[7] in GEONAMES_PLACE_CODES:
            index.add(normalize_place(row[2]), row[10], Point(float(row[4]), float(row[5])))
    return index


class Geocoder:
    """Try each (source, lookup) in order; the first answer wins.

    A source that finds the name ambiguous ends the search: a weaker source
    with a single match would only be guessing which place is meant.
    """

    def __init__(self, sources: Iterable[tuple[str, Lookup]]) -> None:
        self.sources = list(sources)

    def geocode(self, city: str, state: str) -> Match | None:
        for source, lookup in self.sources:
            try:
                point = lookup(city, state)
            except AmbiguousPlace:
                return None
            if point is not None:
                return Match(point, source)
        return None
