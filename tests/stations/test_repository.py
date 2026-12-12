import math
from decimal import Decimal

import pytest

from routing.clients.base import METERS_PER_MILE
from routing.geometry import RouteLine, segments
from stations.geocoding import Point
from stations.repository import PostgisStationRepository, corridor_query

# WGS 84, as PostGIS measures geography.
WGS84_A_MILES = 6_378_137 / METERS_PER_MILE
WGS84_E2 = 0.00669437999014
ROUTE_LNG = -100.0


def east_of_route(lat: float, miles: float) -> float:
    """The longitude ``miles`` east of the route (the meridian at ROUTE_LNG),
    at latitude ``lat``, on the WGS 84 spheroid.

    The meridian is a geodesic, and over a few miles the parallel through a
    point meets it at right angles, so the distance along the parallel is
    the distance to the route to well within a hundredth of a mile.
    """
    phi = math.radians(lat)
    parallel_radius = WGS84_A_MILES * math.cos(phi) / math.sqrt(1 - WGS84_E2 * math.sin(phi) ** 2)
    return ROUTE_LNG + math.degrees(miles / parallel_radius)


def meridian_route() -> RouteLine:
    """About 690 miles north along the meridian at ROUTE_LNG."""
    return RouteLine.from_points([Point(30, ROUTE_LNG), Point(40, ROUTE_LNG)])


def found(line=None, radius_miles=5.0, segment_miles=None):
    repository = PostgisStationRepository(segment_miles)
    return repository.find_near_route(line or meridian_route(), radius_miles)


@pytest.mark.parametrize(("miles", "included"), [(4.9, True), (5.1, False)])
def test_a_station_is_found_only_within_the_radius(make_station, miles, included):
    make_station(1, east_of_route(35, miles), 35)

    assert [s.opis_id for s in found()] == ([1] if included else [])


def test_off_route_distance_is_measured_to_the_route(make_station):
    make_station(1, east_of_route(35, 1.0), 35)
    make_station(2, east_of_route(31, 3.0), 31)
    make_station(3, ROUTE_LNG, 33)  # on the route

    distances = {s.opis_id: s.off_route_miles for s in found()}

    assert distances == {
        1: pytest.approx(1.0, abs=0.01),
        2: pytest.approx(3.0, abs=0.01),
        3: pytest.approx(0.0, abs=0.01),
    }


def test_a_larger_radius_finds_more(make_station):
    make_station(1, east_of_route(35, 2), 35)
    make_station(2, east_of_route(35, 8), 35)

    assert [s.opis_id for s in found(radius_miles=5)] == [1]
    assert [s.opis_id for s in found(radius_miles=10)] == [1, 2]


def test_inactive_stations_are_not_offered(make_station):
    make_station(1, east_of_route(35, 1), 35)
    closed = make_station(2, east_of_route(35, 1), 35.1)
    closed.is_active = False
    closed.save()

    assert [s.opis_id for s in found()] == [1]


def test_a_station_near_two_pieces_is_returned_once(make_station):
    pieces = segments(meridian_route(), 50)  # as the repository cuts it
    _, joint_lat = pieces[0].coords[-1]  # shared with pieces[1]
    make_station(1, east_of_route(joint_lat, 0.6), joint_lat)

    stations = found(segment_miles=50)

    assert len(pieces) > 2
    assert [s.opis_id for s in stations] == [1]
    assert stations[0].off_route_miles == pytest.approx(0.6, abs=0.01)


def test_a_station_near_every_piece_of_a_winding_route_is_returned_once(make_station):
    # Back and forth past the same station: every piece is near it.
    line = RouteLine.from_points(
        [Point(35, -100), Point(35, -99.9), Point(35.02, -100), Point(35.02, -99.9)]
    )
    make_station(1, -99.95, 35.01)  # under a mile from each leg

    assert len(segments(line, 3)) >= 3
    assert [s.opis_id for s in found(line, segment_miles=3)] == [1]


def test_a_station_past_either_end_is_measured_to_that_end(make_station):
    make_station(1, ROUTE_LNG, 40.03)  # about 2 miles beyond the finish

    (station,) = found()

    assert station.off_route_miles == pytest.approx(2.07, abs=0.01)


def test_stations_carry_their_details_ordered_by_opis_id(make_station):
    make_station(30, east_of_route(36, 1), 36, price="3.459")
    make_station(4, east_of_route(32, 2), 32, price="3.10933333")

    stations = found()

    assert [s.opis_id for s in stations] == [4, 30]
    first = stations[0]
    assert (first.name, first.address, first.city, first.state) == (
        "STOP #4",
        "I-80, EXIT 1",
        "Testville",
        "IA",
    )
    assert first.price == Decimal("3.10933333")
    assert first.point == Point(32, pytest.approx(east_of_route(32, 2)))


def test_a_station_on_a_long_east_west_route_is_on_it(make_station):
    # Along the 47th parallel for 340 miles: a straight line in lat/lng,
    # which PostGIS would draw as great-circle arcs bowing north between
    # far-apart points (0.08 mile for a 50-mile edge).
    line = RouteLine.from_points([Point(47, -104), Point(47, -96)])
    make_station(1, -99.9, 47)  # on the parallel, between the ends

    (station,) = found(line)

    assert station.off_route_miles < 0.01


def test_the_radius_may_be_a_decimal(make_station):
    make_station(1, east_of_route(35, 4.9), 35)

    assert [s.opis_id for s in found(radius_miles=Decimal("5"))] == [1]


@pytest.mark.parametrize("radius", [0, -1, math.nan, math.inf])
def test_the_radius_must_be_positive(radius):
    with pytest.raises(ValueError, match="radius_miles"):
        found(radius_miles=radius)


def test_the_radius_must_be_a_number():
    with pytest.raises(TypeError, match="radius_miles"):
        found(radius_miles=True)


def test_pieces_are_as_long_as_the_setting_says(settings):
    settings.FUEL_PLANNER = {**settings.FUEL_PLANNER, "SEGMENT_MILES": 100}

    _, (pieces, _) = corridor_query(meridian_route(), 5)

    assert len(pieces) == 7  # 690 miles in 100-mile pieces
