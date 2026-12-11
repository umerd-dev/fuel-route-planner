"""Geocode stations by city and state, offline sources first.

The price file has no coordinates and its addresses are mostly highway
exits, so stations are placed at their city. Sources are tried in order
(US Census Gazetteer, GeoNames, Nominatim). A name is only accepted when it
points to one location in its state: Pennsylvania alone has many
"Washington" townships, and a wrong guess would put a station hundreds of
miles from its real exit. Cities no source can place are listed with their
candidates for a person to review; the place they pick goes into a reviewed
overrides file, which is checked before every source.

No Django, used by ``scripts/build_stations.py``.
"""

import csv
import json
import math
import re
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import IO, NamedTuple, Protocol

import httpx

from stations.cleaning import CONTIGUOUS_US_STATES, StationRecord
from stations.dataset import GeocodedStation

GAZETTEER = "gazetteer"
GEONAMES = "geonames"
NOMINATIM = "nominatim"
SOURCES = frozenset({GAZETTEER, GEONAMES, NOMINATIM})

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


class Override(NamedTuple):
    """A reviewed decision: where a city is, and why.

    ``match.source`` names where the coordinates were copied from (the
    chosen candidate's Census or GeoNames entry).
    """

    city: str
    state: str
    match: Match
    reason: str


class Candidate(NamedTuple):
    """A place a name could mean, labelled for a reviewer."""

    point: Point
    label: str


class PlaceSource(Protocol):
    def lookup(self, city: str, state: str) -> Point | None: ...

    def candidates(self, city: str, state: str) -> list[Candidate]: ...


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
        self._candidates: dict[tuple[str, str], list[Candidate]] = {}

    def add(self, key: str, state: str, point: Point, label: str = "") -> None:
        self._candidates.setdefault((key, state), []).append(Candidate(point, label))

    def candidates(self, city: str, state: str) -> list[Candidate]:
        return self._candidates.get((normalize_place(city), state), [])

    def lookup(self, city: str, state: str) -> Point | None:
        """The place's location, None if unknown; AmbiguousPlace if unclear."""
        points = [candidate.point for candidate in self.candidates(city, state)]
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
        exact.add(key, row[usps], point, row[name])
        for alias in alias_keys:
            index.aliases.add(alias, row[usps], point, row[name])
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
        # columns: 0 id, 2 ascii name, 4 lat, 5 lng, 6 feature class, 7 code,
        # 10 state, 11 county FIPS code
        if row[6] == "P" and row[7] in GEONAMES_PLACE_CODES:
            label = f"{row[2]} ({row[7]}, county {row[11]}, geonameid {row[0]})"
            index.add(normalize_place(row[2]), row[10], Point(float(row[4]), float(row[5])), label)
    return index


class NominatimLookup:
    """Last resort: OpenStreetMap Nominatim, for the few towns left.

    Follows the Nominatim usage policy: at most one request per second, an
    application User-Agent, and every answer (including "not found") cached
    on disk, so a rerun only asks about cities it has not seen.
    """

    URL = "https://nominatim.openstreetmap.org/search"
    USER_AGENT = "fuel-route-planner/1.0 (offline station geocoding)"
    ATTEMPTS = 3

    def __init__(
        self,
        cache_path: Path,
        client: httpx.Client | None = None,
        min_interval: float = 1.0,
    ) -> None:
        self.cache_path = cache_path
        self.cache: dict[str, list[float] | None] = (
            json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
        )
        self.client = client or httpx.Client(timeout=15)
        self.min_interval = min_interval
        self._last_request = -math.inf

    def lookup(self, city: str, state: str) -> Point | None:
        key = f"{city}, {state}"
        if key not in self.cache:
            self.cache[key] = self._search(city, state)
            # Write a temporary file, then rename it: an interrupted run
            # never leaves a truncated cache behind.
            partial = self.cache_path.with_suffix(".part")
            partial.write_text(json.dumps(self.cache, indent=1, sort_keys=True), encoding="utf-8")
            partial.replace(self.cache_path)
        hit = self.cache[key]
        return Point(*hit) if hit else None

    def candidates(self, city: str, state: str) -> list[Candidate]:
        return []  # only agreed answers are kept, so nothing to offer a reviewer

    def _search(self, city: str, state: str) -> list[float] | None:
        params = {
            "q": f"{city}, {state}, USA",
            "countrycodes": "us",
            "featureType": "settlement",
            "addressdetails": 1,
            "format": "jsonv2",
            "limit": 20,  # enough to see whether the name is ambiguous
        }
        for attempt in range(1, self.ATTEMPTS + 1):
            try:
                response = self._get(params)
                if response.status_code != 429 and response.status_code < 500:
                    break
            except httpx.TransportError:
                if attempt == self.ATTEMPTS:
                    raise
            if attempt < self.ATTEMPTS:
                time.sleep(self.min_interval * 2**attempt)  # back off before retrying
        response.raise_for_status()
        # Only trust results in the station's own state, and only when they
        # agree: two "Mount Nebo, WV" 100 miles apart is no answer.
        points = [
            Point(round(float(result["lat"]), 6), round(float(result["lon"]), 6))
            for result in response.json()
            if result.get("address", {}).get("ISO3166-2-lvl4") == f"US-{state}"
        ]
        point = unambiguous(points)
        return list(point) if point else None

    def _get(self, params: dict[str, str | int]) -> httpx.Response:
        wait = self._last_request + self.min_interval - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            return self.client.get(self.URL, params=params, headers={"User-Agent": self.USER_AGENT})
        finally:
            self._last_request = time.monotonic()


OVERRIDE_COLUMNS = ("city", "state", "lat", "lng", "source", "reason")
# Contiguous USA bounding box: catches swapped or mistyped coordinates.
_LAT_RANGE, _LNG_RANGE = (24.0, 50.0), (-125.0, -66.0)


def _override_problem(
    city: str, state: str, point: Point | None, source: str, reason: str
) -> str | None:
    if not city:
        return "missing city"
    if state not in CONTIGUOUS_US_STATES:
        return "state is not in the contiguous USA"
    if source not in SOURCES:
        return f"source must be one of {sorted(SOURCES)}"
    if not reason:
        return "missing reason"
    if point is None:
        return "lat and lng must be numbers"
    if (
        not _LAT_RANGE[0] <= point.lat <= _LAT_RANGE[1]
        or not _LNG_RANGE[0] <= point.lng <= _LNG_RANGE[1]
    ):
        return "coordinates are outside the contiguous USA"
    return None


def read_overrides(handle: IO[str]) -> dict[tuple[str, str], Override]:
    """Read the reviewed overrides file, keyed like a lookup.

    Each row says where a city is and why (usually the highway in its
    stations' addresses). Rows are validated strictly: a typo here would put
    stations in the wrong place with no other check to catch it.
    """
    reader = csv.DictReader(handle, restval="")  # short rows get empty fields
    missing = set(OVERRIDE_COLUMNS) - set(reader.fieldnames or ())
    if missing:
        raise ValueError(f"geocode overrides are missing columns: {sorted(missing)}")
    overrides: dict[tuple[str, str], Override] = {}
    for line, row in enumerate(reader, start=2):
        city, state = row["city"].strip(), row["state"].strip()
        source, reason = row["source"].strip(), row["reason"].strip()
        try:
            point = Point(float(row["lat"]), float(row["lng"]))
        except TypeError, ValueError:
            point = None
        key = (normalize_place(city), state)
        problem = _override_problem(city, state, point, source, reason)
        if problem is None and key in overrides:
            problem = f"duplicate of {overrides[key].city}, {state}"
        if problem:
            raise ValueError(f"geocode overrides line {line}: {problem}")
        overrides[key] = Override(city, state, Match(point, source), reason)
    return overrides


def state_extents(*indexes: PlaceIndex) -> dict[str, tuple[float, float, float, float]]:
    """(min lat, max lat, min lng, max lng) of every place each state has."""
    extents: dict[str, tuple[float, float, float, float]] = {}
    for index in indexes:
        for (_key, state), candidates in index._candidates.items():
            for lat, lng in (candidate.point for candidate in candidates):
                lo_lat, hi_lat, lo_lng, hi_lng = extents.get(state, (lat, lat, lng, lng))
                extents[state] = (
                    min(lo_lat, lat),
                    max(hi_lat, lat),
                    min(lo_lng, lng),
                    max(hi_lng, lng),
                )
    return extents


def check_overrides_in_state(
    overrides: dict[tuple[str, str], Override],
    extents: dict[str, tuple[float, float, float, float]],
    margin: float = 0.1,
) -> None:
    """Reject an override whose coordinates lie outside its own state.

    Catches a row with another city's coordinates pasted in, e.g.
    Indianapolis on an Illinois row, which no other check would notice.
    """
    for override in overrides.values():
        lat, lng = override.match.point
        lo_lat, hi_lat, lo_lng, hi_lng = extents.get(override.state, (0.0, -1.0, 0.0, -1.0))
        if not (
            lo_lat - margin <= lat <= hi_lat + margin and lo_lng - margin <= lng <= hi_lng + margin
        ):
            raise ValueError(
                f"geocode override {override.city}, {override.state}: "
                f"coordinates {lat}, {lng} are outside {override.state}"
            )


class Geocoder:
    """Try each (source name, source) in order; the first answer wins.

    Reviewed overrides come first. A source that finds the name ambiguous
    ends the search: a weaker source with a single match would only be
    guessing which place is meant.
    """

    def __init__(
        self,
        sources: Iterable[tuple[str, PlaceSource]],
        overrides: dict[tuple[str, str], Override] | None = None,
    ) -> None:
        self.sources = list(sources)
        self.overrides = overrides or {}

    def geocode(self, city: str, state: str) -> Match | None:
        override = self.overrides.get((normalize_place(city), state))
        if override:
            return override.match
        for name, source in self.sources:
            try:
                point = source.lookup(city, state)
            except AmbiguousPlace:
                return None
            if point is not None:
                return Match(point, name)
        return None

    def candidates(self, city: str, state: str) -> list[tuple[str, Candidate]]:
        """Every place each source has under this name, for a reviewer."""
        found: dict[tuple[str, Candidate], None] = {}  # ordered and unique
        for name, source in self.sources:
            for candidate in source.candidates(city, state):
                found[(name, candidate)] = None
        return list(found)


@dataclass
class GeocodeReport:
    """Stations per source, and the stations of cities no source could place."""

    by_source: Counter[str] = field(default_factory=Counter)
    overridden: Counter[Override] = field(default_factory=Counter)  # -> stations placed
    unmatched: dict[tuple[str, str], list[StationRecord]] = field(default_factory=dict)


def geocode_stations(
    stations: Iterable[StationRecord], geocoder: Geocoder
) -> tuple[list[GeocodedStation], GeocodeReport]:
    """Place each station at its city; unmatched stations are left out.

    Each city is looked up once, and spellings that normalize alike
    ("TOMAH" / "Tomah") share the lookup and the report row.
    """
    report = GeocodeReport()
    # normalized (city, state) -> (first spelling seen, match)
    matches: dict[tuple[str, str], tuple[tuple[str, str], Match | None]] = {}
    geocoded = []
    for station in stations:
        key = (normalize_place(station.city), station.state)
        if key not in matches:
            place = (station.city, station.state)
            matches[key] = (place, geocoder.geocode(*place))
        place, match = matches[key]
        if match is None:
            report.unmatched.setdefault(place, []).append(station)
            continue
        report.by_source[match.source] += 1
        if key in geocoder.overrides:
            report.overridden[geocoder.overrides[key]] += 1
        geocoded.append(
            GeocodedStation(
                **vars(station),
                lat=match.point.lat,
                lng=match.point.lng,
                geocode_source=match.source,
            )
        )
    return geocoded, report
