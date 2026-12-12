import numpy as np
import pytest
from django.contrib.gis.geos import Point as GeosPoint
from hypothesis import given, settings
from hypothesis import strategies as st

from routing.geometry import (
    STATION_CHUNK,
    RouteLine,
    great_circle_miles,
    mile_markers,
    resample,
    segments,
    simplify,
    step_miles,
)
from stations.geocoding import Point
from tests.routing.fixtures import ors_line

MILES_PER_DEGREE_LAT = 69.09  # on the 3,958.8-mile sphere
# A cut that falls inside a stretch is interpolated in lat/lng, which is not
# exactly proportional to great-circle miles: a piece of a long diagonal
# stretch can be a fraction of a percent off.
LENGTH_SLACK = 1.01


def meridian(lat_from=30.0, lat_to=40.0, lng=-100.0, points=101):
    return RouteLine.from_points([Point(lat, lng) for lat in np.linspace(lat_from, lat_to, points)])


def segment_miles(piece):
    lng, lat = np.asarray(piece.coords).T
    return float(step_miles(lat, lng).sum())


# --- Distances and mileage -----------------------------------------------------


def test_haversine_known_distances():
    assert great_circle_miles(30, -100, 31, -100) == pytest.approx(MILES_PER_DEGREE_LAT, abs=0.01)
    # Chicago to Los Angeles, as the crow flies.
    assert great_circle_miles(41.8781, -87.6298, 34.0522, -118.2437) == pytest.approx(1745, abs=5)


def test_route_line_accumulates_miles_and_drops_repeated_points():
    line = RouteLine.from_points(
        [Point(30, -100), Point(30, -100), Point(31, -100), Point(32, -100)]
    )

    assert len(line.miles) == 3
    assert line.miles == pytest.approx(
        [0, MILES_PER_DEGREE_LAT, 2 * MILES_PER_DEGREE_LAT], abs=0.02
    )
    assert line.length_miles == pytest.approx(2 * MILES_PER_DEGREE_LAT, abs=0.02)


@pytest.mark.parametrize(
    "points",
    [
        [],
        [Point(30, -100)],
        [Point(30, -100), Point(30, -100)],
        [Point(30, -100), Point(float("nan"), -100)],
    ],
    ids=["empty", "one-point", "one-place", "nan"],
)
def test_route_line_needs_two_distinct_finite_points(points):
    with pytest.raises(ValueError):
        RouteLine.from_points(points)


@pytest.mark.parametrize(
    "name", ["chicago_los_angeles", "new_york_miami", "dallas_houston", "seattle_boston"]
)
def test_measured_length_matches_the_provider(name):
    line, provider_miles = ors_line(name)

    assert line.length_miles == pytest.approx(provider_miles, rel=0.001)


def test_linestring_carries_every_point_in_lng_lat_order():
    line, _ = ors_line("dallas_houston")

    geometry = line.linestring()

    assert geometry.srid == 4326
    assert geometry.num_points == len(line.lat)
    assert geometry.coords[0] == (line.lng[0], line.lat[0])
    assert geometry.coords[-1] == (line.lng[-1], line.lat[-1])


# --- Resampling ------------------------------------------------------------------


def test_resample_spaces_points_evenly_and_keeps_both_ends():
    line, _ = ors_line("chicago_los_angeles")

    even = resample(line, every_miles=0.5)

    assert np.diff(even.miles)[:-1] == pytest.approx(0.5)
    assert 0 < np.diff(even.miles)[-1] <= 0.5
    assert even.miles[-1] == line.length_miles
    assert (even.lat[0], even.lng[0]) == (line.lat[0], line.lng[0])
    assert (even.lat[-1], even.lng[-1]) == (line.lat[-1], line.lng[-1])


def test_resampled_points_lie_on_the_route():
    line, _ = ors_line("dallas_houston")
    even = resample(line, 0.5)

    route = line.linestring()
    farthest = max(
        route.distance(GeosPoint(lng, lat)) for lat, lng in zip(even.lat, even.lng, strict=True)
    )
    assert farthest < 1e-9


@settings(max_examples=100, deadline=None)
@given(line=st.deferred(lambda: routes()), every=st.floats(0.01, 5))
def test_resampled_mileage_always_strictly_increases(line, every):
    even = resample(line, every)

    assert (np.diff(even.miles) > 0).all()
    assert even.miles[-1] == line.length_miles


def test_resample_needs_a_positive_spacing():
    with pytest.raises(ValueError):
        resample(meridian(), every_miles=0)


# --- Segments --------------------------------------------------------------------


@pytest.mark.parametrize("name", ["seattle_boston", "dallas_houston"])
def test_segments_cover_the_route_in_pieces_of_at_most_50_miles(name):
    line, _ = ors_line(name)

    pieces = segments(line, max_miles=50)

    assert all(piece.srid == 4326 for piece in pieces)
    assert all(segment_miles(piece) <= 50 * LENGTH_SLACK for piece in pieces)
    assert all(pieces[i].coords[-1] == pieces[i + 1].coords[0] for i in range(len(pieces) - 1))
    assert pieces[0].coords[0] == (line.lng[0], line.lat[0])
    assert pieces[-1].coords[-1] == (line.lng[-1], line.lat[-1])
    assert sum(segment_miles(piece) for piece in pieces) == pytest.approx(
        line.length_miles, rel=LENGTH_SLACK - 1
    )
    assert len(pieces) == pytest.approx(line.length_miles / 50, abs=2)


def test_a_long_straight_stretch_is_cut_at_the_limit():
    line = RouteLine.from_points(
        [Point(30, -100), Point(32, -100), Point(32.1, -100)]
    )  # 138 + 7 mi

    pieces = segments(line, max_miles=50)

    assert [piece.num_points for piece in pieces] == [2, 2, 3]
    assert [round(segment_miles(piece), 1) for piece in pieces] == [50.0, 50.0, 45.1]


def test_segments_of_a_simplified_route_stay_within_the_limit():
    # Simplifying leaves long straight stretches between kept points.
    line, _ = ors_line("seattle_boston")
    simple = simplify(line)

    pieces = segments(simple, max_miles=50)

    assert max(segment_miles(piece) for piece in pieces) <= 50 * LENGTH_SLACK
    assert len(pieces) == int(simple.length_miles // 50) + 1


def test_segments_need_a_positive_length():
    with pytest.raises(ValueError):
        segments(meridian(), max_miles=-1)


# --- Simplification --------------------------------------------------------------


def test_simplify_keeps_the_shape_with_far_fewer_points():
    line, _ = ors_line("seattle_boston")

    simple = simplify(line, tolerance_degrees=0.001, max_edge_miles=np.inf)

    assert len(simple.miles) < len(line.miles) / 5
    assert (simple.lat[0], simple.lng[0], simple.miles[0]) == (line.lat[0], line.lng[0], 0.0)
    assert simple.miles[-1] == line.length_miles  # true route miles, not the shortcut's
    # Every kept point is an original point with its original mileage.
    index = np.searchsorted(line.miles, simple.miles)
    assert (line.miles[index] == simple.miles).all()
    assert (line.lat[index] == simple.lat).all()
    assert (line.lng[index] == simple.lng).all()
    # No original point is more than the tolerance away from the simplified line.
    shape = simple.linestring()
    worst = max(
        shape.distance(GeosPoint(lng, lat))
        for lat, lng in zip(line.lat[::25], line.lng[::25], strict=True)
    )
    assert worst <= 0.001 + 1e-12


def test_a_straight_line_simplifies_to_its_ends():
    simple = simplify(meridian(points=50), max_edge_miles=np.inf)

    assert len(simple.miles) == 2
    assert simple.miles[-1] == pytest.approx(10 * MILES_PER_DEGREE_LAT, abs=0.1)


def test_long_simplified_edges_get_points_every_max_edge_miles():
    line = meridian(points=50)  # 691 miles, straight

    simple = simplify(line)  # 10-mile edges by default

    assert len(simple.miles) == 71  # both ends, and every 10 miles from 10 to 690
    assert np.diff(simple.miles).max() <= 10
    assert (simple.lng == -100).all()
    assert simple.lat[[0, -1]].tolist() == [30, 40]
    assert simple.miles[-1] == line.length_miles


def test_simplify_needs_a_positive_edge_length():
    with pytest.raises(ValueError, match="max_edge_miles"):
        simplify(meridian(), max_edge_miles=0)


# --- Mile markers ----------------------------------------------------------------


def test_a_station_beside_the_route_gets_the_mile_of_its_nearest_point():
    line = resample(meridian(30, 40, -100), 0.5)

    miles = mile_markers(line, [Point(35, -100.1), Point(30, -100), Point(40, -100)])

    assert miles[0] == pytest.approx(5 * MILES_PER_DEGREE_LAT, abs=0.25)
    assert miles[1] == 0
    assert miles[2] == pytest.approx(line.length_miles, rel=LENGTH_SLACK - 1)


def test_no_stations_no_markers():
    assert len(mile_markers(resample(meridian()), [])) == 0
    assert len(mile_markers(resample(meridian()), iter([]))) == 0


def test_stations_may_come_as_an_array_or_a_generator():
    line = resample(meridian(30, 40, -100), 0.5)
    stations = [Point(35, -100.1), Point(31, -99.9)]

    expected = mile_markers(line, stations).tolist()

    assert mile_markers(line, np.array(stations)).tolist() == expected
    assert mile_markers(line, (s for s in stations)).tolist() == expected


def test_markers_on_a_real_route_are_within_about_a_quarter_mile():
    line, _ = ors_line("chicago_los_angeles")
    even = resample(line, 0.5)
    sample = np.linspace(0, len(line.miles) - 1, 300).astype(int)
    stations = [Point(line.lat[i], line.lng[i]) for i in sample]

    miles = mile_markers(even, stations)

    assert np.abs(miles - line.miles[sample]).max() <= 0.3


def test_markers_do_not_depend_on_chunking():
    line = resample(meridian(30, 40, -100), 0.5)
    stations = [Point(30 + i * 0.01, -100 + (i % 7) * 0.01) for i in range(STATION_CHUNK * 2 + 5)]

    together = mile_markers(line, stations)
    one_by_one = [mile_markers(line, [station])[0] for station in stations]

    assert together.tolist() == one_by_one


# --- Properties on random routes ---------------------------------------------------


@st.composite
def routes(draw):
    """A wandering route in the contiguous USA, with points 0.01-0.5° apart."""
    count = draw(st.integers(2, 60))
    lat = draw(st.floats(30, 45))
    lng = draw(st.floats(-120, -75))
    points = [Point(lat, lng)]
    for _ in range(count - 1):
        lat += draw(st.floats(0.01, 0.5)) * draw(st.sampled_from([-1, 1]))
        lng += draw(st.floats(0.01, 0.5)) * draw(st.sampled_from([-1, 1]))
        points.append(Point(lat, lng))
    return RouteLine.from_points(points)


@settings(max_examples=100, deadline=None)
@given(line=routes(), max_miles=st.floats(5, 100))
def test_segments_always_cover_the_route_within_the_limit(line, max_miles):
    pieces = segments(line, max_miles)

    assert sum(segment_miles(piece) for piece in pieces) == pytest.approx(
        line.length_miles, rel=LENGTH_SLACK - 1
    )
    for piece in pieces:
        # Over the limit only when the piece is a single stretch.
        assert segment_miles(piece) <= max_miles * LENGTH_SLACK


@settings(max_examples=100, deadline=None)
@given(line=routes(), at=st.floats(0, 1))
def test_a_station_on_the_route_is_marked_at_a_point_beside_it(line, at):
    mile = at * line.length_miles
    station = Point(
        float(np.interp(mile, line.miles, line.lat)), float(np.interp(mile, line.miles, line.lng))
    )

    even = resample(line, 0.5)
    marker = mile_markers(even, [station])[0]

    # Some resampled point is within a quarter mile of the station (along
    # the route, so at least as close in a straight line). The marker names
    # a point at least about as close; at a hairpin it may be across the
    # bend, which is why the mile itself is checked on real routes instead.
    named = int(np.searchsorted(even.miles, marker))
    assert even.miles[named] == marker
    distance = great_circle_miles(station.lat, station.lng, even.lat[named], even.lng[named])
    assert distance <= 0.25 * 1.01 + 1e-6
