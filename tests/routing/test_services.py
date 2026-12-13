"""plan_trip and its helpers with fake providers and a fake repository:
no database, no network.
"""

from decimal import Decimal
from unittest import mock

import pytest

from routing.clients import ors, osrm
from routing.clients.base import NoRouteFound, Route
from routing.locations import InvalidLocation, LocationNotFound
from routing.services import (
    FALLBACK_ROUTE_TTL,
    ROUTE_TTL,
    TripLocationError,
    cached_route,
    plan_trip,
)
from stations.geocoding import Point
from stations.repository import NearbyStation

# Due north along a meridian from 35 N, -100: 69 miles a degree.
START, END = Point(35.0, -100.0), Point(40.0, -100.0)


@pytest.fixture(autouse=True)
def no_geocoder(settings, memory_cache):
    settings.ORS_API_KEY = ""  # the configured geocoder: none


class FakeRouting:
    def __init__(self, *points: Point, fallback: bool = False, profile: str = ors.PROFILE) -> None:
        self.points = points or (START, END)
        self.fallback = fallback
        self.profile = profile
        self.calls = 0

    def route(self, start: Point, end: Point) -> Route:
        self.calls += 1
        return Route(self.points, 345.0, 18_000.0, ors.PROVIDER, self.profile, self.fallback)


class FakeRepository:
    def __init__(self, *stations: NearbyStation) -> None:
        self.stations = list(stations)
        self.radius = None

    def find_near_route(self, line, radius_miles):
        self.radius = radius_miles
        return self.stations


def station(opis_id: int, lat: float, price: str) -> NearbyStation:
    return NearbyStation(
        opis_id, f"STOP #{opis_id}", "I-1", "Town", "KS", Decimal(price), Point(lat, -100.0), 0.5
    )


def trip(repository=None, routing=None, **kwargs):
    return plan_trip(
        "35,-100",
        "40,-100",
        routing=routing or FakeRouting(),
        repository=repository or FakeRepository(station(1, 35.0, "3.00"), station(2, 37.0, "2.50")),
        **kwargs,
    )


def test_a_trip_buys_at_the_stations_the_optimizer_picks():
    planned = trip()

    assert [stop.station.opis_id for stop in planned.stops] == [1, 2]
    assert planned.line.length_miles == pytest.approx(345.5, abs=0.5)
    first, second = planned.stops
    assert first.purchase.candidate.mile == 0
    assert first.purchase.gallons == pytest.approx(Decimal("13.82"), abs=Decimal("0.05"))
    assert second.purchase.candidate.mile == pytest.approx(Decimal("138"), abs=Decimal("0.5"))
    assert planned.meta.stations_considered == 2


def test_the_detour_radius_defaults_to_the_setting(settings):
    settings.FUEL_PLANNER = {**settings.FUEL_PLANNER, "DEFAULT_MAX_DETOUR_MILES": 7}
    repository = FakeRepository(station(1, 35.0, "3.00"))

    trip(repository)

    assert repository.radius == 7


def test_the_detour_radius_can_be_given():
    repository = FakeRepository(station(1, 35.0, "3.00"))

    trip(repository, max_detour_miles=Decimal("2.5"))

    assert repository.radius == Decimal("2.5")


def test_a_location_error_names_its_field():
    with pytest.raises(TripLocationError) as raised:
        plan_trip("35,-100", "Nowhere, ZZ", routing=FakeRouting())

    assert raised.value.field == "finish"
    assert isinstance(raised.value.error, LocationNotFound)


def test_the_same_start_and_finish_is_invalid():
    with pytest.raises(TripLocationError) as raised:
        plan_trip("35,-100", "35.0,-100.0", routing=FakeRouting())

    assert isinstance(raised.value.error, InvalidLocation)


def test_a_route_with_no_length_is_no_route():
    with pytest.raises(NoRouteFound):
        trip(routing=FakeRouting(START, START))


def test_meta_counts_calls_and_times_each_step():
    routing = FakeRouting()

    first = trip(routing=routing).meta
    again = trip(routing=routing).meta

    assert (first.routing_api_calls, first.route_cache_hit) == (1, False)
    assert (again.routing_api_calls, again.route_cache_hit) == (0, True)
    assert routing.calls == 1
    assert first.geocoding_api_calls == 0
    assert list(first.timings_ms) == ["locations", "routing", "stations", "optimizer", "total"]
    assert (
        first.timings_ms["total"]
        >= sum(ms for step, ms in first.timings_ms.items() if step != "total") - 0.5
    )  # each lap is rounded


def test_a_fallback_route_counts_the_failed_call_too():
    meta = trip(routing=FakeRouting(fallback=True)).meta

    assert meta.routing_api_calls == 2


@pytest.mark.parametrize(("fallback", "ttl"), [(False, ROUTE_TTL), (True, FALLBACK_ROUTE_TTL)])
def test_routes_are_cached_for_a_day_and_fallback_routes_for_an_hour(fallback, ttl):
    with mock.patch("routing.services.cache.set") as cache_set:
        cached_route(FakeRouting(fallback=fallback), START, END)

    assert cache_set.call_args.args[2] == ttl


def test_the_cached_route_keeps_its_line_not_its_points():
    route, line, _ = cached_route(FakeRouting(), START, END)
    again, cached_line, called = cached_route(FakeRouting(), START, END)

    assert not called
    assert route.coordinates == again.coordinates == ()
    assert cached_line.length_miles == line.length_miles


def test_a_route_for_another_profile_is_not_reused():
    # A car route cached while no ORS key was set must not answer for the truck.
    cached_route(FakeRouting(profile=osrm.PROFILE), START, END)
    truck = FakeRouting(profile=ors.PROFILE)

    route, _, called = cached_route(truck, START, END)

    assert called
    assert route.profile == ors.PROFILE


def test_the_route_cache_key_ignores_differences_under_a_metre():
    routing = FakeRouting()

    cached_route(routing, START, END)
    *_, called = cached_route(routing, Point(35.000001, -100.0), Point(40.0, -99.999999))

    assert not called
    assert routing.calls == 1
