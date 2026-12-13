"""Plan a trip: from two place names to the cheapest fuel stops.

    resolve start and finish   0-2 geocoding calls (gazetteer and cache first)
    route                      1 routing call (0 when cached)
    stations near the route    1 SQL query (stations.repository)
    mile markers               numpy (routing.geometry)
    fuel plan                  pure Python (routing.optimizer)

The views only translate HTTP; everything a trip needs happens here, so it
can be used and tested without a request.
"""

import time
from dataclasses import dataclass, field, replace
from decimal import Decimal

from django.conf import settings
from django.core.cache import cache

from routing.clients import geocoding_client, routing_client
from routing.clients.base import (
    GeocodingClient,
    NoRouteFound,
    ProviderError,
    ProviderTimeout,
    Route,
    RoutingClient,
)
from routing.geometry import RouteLine, mile_markers, resample
from routing.locations import InvalidLocation, Location, LocationError, resolve
from routing.optimizer import Candidate, FuelPlan, Purchase, plan_fuel
from stations.geocoding import Point
from stations.repository import NearbyStation, PostgisStationRepository, StationRepository

# A route is kept a day. A fallback route (OSRM's car route, after ORS
# failed) is kept an hour, so the truck route replaces it soon after ORS is
# back.
ROUTE_TTL = 24 * 3600
FALLBACK_ROUTE_TTL = 3600


class TripLocationError(Exception):
    """A location the trip cannot use; ``field`` says which ("start" or "finish")."""

    def __init__(self, field: str, error: LocationError) -> None:
        self.field = field
        self.error = error
        super().__init__(f"{field}: {error}")


class GeocodingFailed(Exception):
    """The geocoder failed, so a free-text place could not be resolved.

    Kept apart from ProviderError so a geocoding failure is not reported as
    a routing one.
    """


class GeocodingTimeout(GeocodingFailed):
    """The geocoder did not answer in time."""


@dataclass(frozen=True)
class Stop:
    """A fuel purchase and the station it is made at."""

    station: NearbyStation
    purchase: Purchase


@dataclass(frozen=True)
class TripMeta:
    """What planning the trip cost: provider calls, and time per step."""

    routing_api_calls: int
    geocoding_api_calls: int
    route_cache_hit: bool
    stations_considered: int
    start_fuel_gallons: Decimal
    max_detour_miles: float
    timings_ms: dict[str, float]


@dataclass(frozen=True)
class Trip:
    start: Location
    finish: Location
    route: Route  # the provider's answer, without its points: ``line`` has them
    line: RouteLine  # the route as measured here: its length is the trip's
    stops: tuple[Stop, ...]
    fuel: FuelPlan
    meta: TripMeta


@dataclass
class Stopwatch:
    """Milliseconds per step, and in total."""

    laps: dict[str, float] = field(default_factory=dict)
    started: float = field(default_factory=time.perf_counter)
    last: float = field(init=False)

    def __post_init__(self) -> None:
        self.last = self.started

    def lap(self, name: str) -> None:
        now = time.perf_counter()
        self.laps[name] = round((now - self.last) * 1000, 1)
        self.last = now

    def timings(self) -> dict[str, float]:
        return {**self.laps, "total": round((time.perf_counter() - self.started) * 1000, 1)}


def plan_trip(
    start: str,
    finish: str,
    *,
    start_fuel_gallons: Decimal | int = 0,
    max_detour_miles: float | None = None,
    routing: RoutingClient | None = None,
    geocoder: GeocodingClient | None = None,
    repository: StationRepository | None = None,
) -> Trip:
    """The cheapest fuel stops for a drive from ``start`` to ``finish``.

    The providers and the repository default to the configured ones (no
    geocoder without ORS_API_KEY: only "City, ST" and "lat,lng" resolve).
    Raises TripLocationError, GeocodingFailed (GeocodingTimeout),
    NoRouteFound, ProviderError (ProviderTimeout) or optimizer.NoFeasiblePlan.
    """
    config = settings.FUEL_PLANNER
    clock = Stopwatch()
    if max_detour_miles is None:
        max_detour_miles = config["DEFAULT_MAX_DETOUR_MILES"]
    if geocoder is None:
        geocoder = geocoding_client()
    origin = _resolve("start", start, geocoder)
    destination = _resolve("finish", finish, geocoder)
    if origin.point == destination.point:
        raise TripLocationError("finish", InvalidLocation("start and finish are the same place"))
    clock.lap("locations")

    route, line, routed = cached_route(routing or routing_client(), origin.point, destination.point)
    clock.lap("routing")

    stations = (repository or PostgisStationRepository()).find_near_route(line, max_detour_miles)
    clock.lap("stations")
    miles = mile_markers(resample(line), [station.point for station in stations])
    candidates = [
        Candidate(station.opis_id, float(mile), station.price)
        for station, mile in zip(stations, miles, strict=True)
    ]
    fuel = plan_fuel(
        candidates,
        line.length_miles,
        range_miles=config["RANGE_MILES"],
        mpg=config["MPG"],
        start_fuel_gallons=start_fuel_gallons,
        origin_snap_miles=config["ORIGIN_SNAP_MILES"],
    )

    by_id = {station.opis_id: station for station in stations}
    stops = tuple(Stop(by_id[purchase.candidate.opis_id], purchase) for purchase in fuel.purchases)
    clock.lap("optimizer")  # mile markers included

    meta = TripMeta(
        routing_api_calls=(2 if route.fallback else 1) if routed else 0,
        geocoding_api_calls=origin.api_call + destination.api_call,
        route_cache_hit=not routed,
        stations_considered=len(stations),
        start_fuel_gallons=Decimal(start_fuel_gallons),
        max_detour_miles=float(max_detour_miles),
        timings_ms=clock.timings(),
    )
    return Trip(origin, destination, route, line, stops, fuel, meta)


def _resolve(field: str, text: str, geocoder: GeocodingClient | None) -> Location:
    try:
        return resolve(text, geocoder)
    except LocationError as exc:
        raise TripLocationError(field, exc) from exc
    except ProviderTimeout as exc:
        raise GeocodingTimeout(str(exc)) from exc
    except ProviderError as exc:
        raise GeocodingFailed(str(exc)) from exc


def cached_route(client: RoutingClient, start: Point, end: Point) -> tuple[Route, RouteLine, bool]:
    """The route from ``start`` to ``end`` (without its points), its line,
    and whether the provider was called.

    Keyed on the client's profile and the points to 5 decimal places
    (about a metre), so the same trip asked again, by any name for the same
    places, is not routed twice. The profile keeps a car route, cached while
    no ORS key was set, from answering for the truck once one is. A
    fallback route (ORS failed, OSRM answered) is cached under the profile
    asked for, but only for FALLBACK_ROUTE_TTL: while ORS is down, the trip
    asked again costs no calls, and ORS is asked again within the hour.
    The line is cached as numpy arrays, which load far faster than the
    provider's points. Raises NoRouteFound for a route with no length.
    """
    key = f"route:v2:{client.profile}:{start.lat:.5f},{start.lng:.5f};{end.lat:.5f},{end.lng:.5f}"
    if (cached := cache.get(key)) is not None:
        return *cached, False
    route = client.route(start, end)
    try:
        line = RouteLine.from_points(route.coordinates)
    except ValueError as exc:  # every point the same: nothing to drive
        raise NoRouteFound("the route has no length") from exc
    route = replace(route, coordinates=())
    cache.set(key, (route, line), FALLBACK_ROUTE_TTL if route.fallback else ROUTE_TTL)
    return route, line, True
