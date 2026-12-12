"""Measure a route in miles and place stations along it.

A route from the provider is a dense line of (lat, lng) points. The fuel
plan needs every candidate station's *mile marker*: how far along the route
it is. PostGIS's ``ST_LineLocatePoint`` measures along the line in degrees,
which skews by tens of miles over a coast-to-coast route, more than the
margin a 500-mile range leaves. So miles are measured here, in true
(haversine) miles:

- ``RouteLine`` holds the route with the cumulative mileage of each point;
  ``resample`` spaces its points evenly (every 0.5 mile by default).
- ``segments`` cuts it into pieces (at most 50 miles in the app's
  settings): one index-friendly ``ST_DWithin`` per piece finds the stations
  near the route.
- ``simplify`` drops points that do not change the shape, so those pieces
  stay small.
- ``mile_markers`` gives each station the mileage of its nearest point on
  the resampled route: within about a quarter mile at the default spacing.

Pure numpy and GEOS; no database.
"""

import struct
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise

import numpy as np
from django.contrib.gis.geos import GEOSGeometry, LineString

from stations.geocoding import EARTH_RADIUS_MILES, Point

RESAMPLE_MILES = 0.5
# About 100 m: well inside the corridor, and it shrinks a long route's line
# from tens of thousands of points to a few thousand.
SIMPLIFY_DEGREES = 0.001
# PostGIS geography joins points by great-circle arcs, which bow away from a
# straight lat/lng edge by about L^2 tan(lat) / 8R: 0.08 mile for a 50-mile
# east-west edge at 47 N, but under 0.005 mile for 10 miles.
MAX_EDGE_MILES = 10.0
# Stations compared with the route at once in mile_markers. Each chunk makes
# a few temporary arrays of chunk x route points; at 64 x 12,000 floats the
# peak is about 25 MB.
STATION_CHUNK = 64


def great_circle_miles(lat1, lng1, lat2, lng2) -> np.ndarray:
    """Great-circle distance between point pairs, in miles: the array form
    of ``stations.geocoding.haversine_miles`` (arguments broadcast)."""
    lat1, lng1, lat2, lng2 = (
        np.radians(np.asarray(v, dtype=float)) for v in (lat1, lng1, lat2, lng2)
    )
    h = (
        np.sin((lat2 - lat1) / 2) ** 2
        + np.cos(lat1) * np.cos(lat2) * np.sin((lng2 - lng1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(h, 0.0, 1.0)))


def linestring(lat: np.ndarray, lng: np.ndarray, z: np.ndarray | None = None) -> LineString:
    """A GEOS LineString (SRID 4326) from coordinate arrays, with an
    optional Z value per point.

    Built from WKB in one step: passing the coordinates to ``LineString()``
    copies them point by point in Python, about 5 ms per thousand points.
    """
    columns = (lng, lat) if z is None else (lng, lat, z)
    # LineString (2), with the EWKB Z flag when there is a Z: every GEOS
    # version reads that form.
    kind = 2 if z is None else 0x80000000 | 2
    header = struct.pack("<BII", 1, kind, len(lat))  # little-endian
    coordinates = np.column_stack(columns).astype("<f8").tobytes()
    return GEOSGeometry(memoryview(header + coordinates), srid=4326)


def step_miles(lat: np.ndarray, lng: np.ndarray) -> np.ndarray:
    """Distance between consecutive points, in miles."""
    return great_circle_miles(lat[:-1], lng[:-1], lat[1:], lng[1:])


@dataclass(frozen=True, eq=False)
class RouteLine:
    """A route's points with the mileage from the start to each.

    Consecutive duplicate points are dropped, so ``miles`` strictly
    increases.
    """

    lat: np.ndarray
    lng: np.ndarray
    miles: np.ndarray

    @classmethod
    def from_points(cls, points: Sequence[Point]) -> RouteLine:
        coordinates = np.asarray(points, dtype=float).reshape(-1, 2)
        if len(coordinates) < 2 or not np.isfinite(coordinates).all():
            raise ValueError("a route needs at least two finite points")
        lat, lng = coordinates[:, 0], coordinates[:, 1]
        steps = step_miles(lat, lng)
        keep = np.concatenate(([True], steps > 0))
        if keep.sum() < 2:
            raise ValueError("a route needs two distinct points")
        miles = np.concatenate(([0.0], np.cumsum(steps[keep[1:]])))
        return cls(lat[keep], lng[keep], miles)

    @property
    def length_miles(self) -> float:
        return float(self.miles[-1])

    def linestring(self) -> LineString:
        return linestring(self.lat, self.lng)


def resample(line: RouteLine, every_miles: float = RESAMPLE_MILES) -> RouteLine:
    """The same route with a point every ``every_miles`` (and at the end).

    Points between two of the route's own are interpolated along that
    stretch, which is a few hundred metres at most for provider geometry.
    """
    if not every_miles > 0:
        raise ValueError("every_miles must be positive")
    marks = np.arange(0.0, line.length_miles, every_miles)
    # Rounding can put arange's last mark on the end itself; keep it once.
    marks = np.append(marks[marks < line.length_miles], line.length_miles)
    lat = np.interp(marks, line.miles, line.lat)
    lng = np.interp(marks, line.miles, line.lng)
    # The mileage of the resampled points is the original route's, so it
    # stays exact even where interpolation cuts a corner.
    return RouteLine(lat, lng, marks)


def segments(line: RouteLine, max_miles: float) -> list[LineString]:
    """The route cut at every ``max_miles`` of route mileage.

    A point is added at each cut (interpolated where the cut falls between
    two points, as it does on a long straight stretch of a simplified
    route), so every piece is ``max_miles`` long or less. The interpolation
    is linear in lat/lng, so a piece cut from a long diagonal stretch can be
    a fraction of a percent longer. A piece's last
    point is the next piece's first: together they cover the route without
    gaps.
    """
    if not max_miles > 0:
        raise ValueError("max_miles must be positive")
    cuts = np.arange(max_miles, line.length_miles, max_miles)
    cuts = cuts[cuts < line.length_miles]  # as in resample: never the end itself
    miles = np.union1d(line.miles, cuts)
    lat = np.interp(miles, line.miles, line.lat)
    lng = np.interp(miles, line.miles, line.lng)
    edges = [0, *np.searchsorted(miles, cuts).tolist(), len(miles) - 1]
    return [
        linestring(lat[start : end + 1], lng[start : end + 1]) for start, end in pairwise(edges)
    ]


def simplify(
    line: RouteLine,
    tolerance_degrees: float = SIMPLIFY_DEGREES,
    max_edge_miles: float = MAX_EDGE_MILES,
) -> RouteLine:
    """Drop points within ``tolerance_degrees`` of the line through the rest
    (Douglas-Peucker). Each kept point keeps its original mileage, so the
    result can be cut into segments by true route miles.

    Points are then added along any edge longer than ``max_edge_miles``, so
    the line PostGIS sees (great-circle arcs) stays on the simplified one.
    """
    if not max_edge_miles > 0:
        raise ValueError("max_edge_miles must be positive")
    # Each point's mileage rides along as its Z value: Douglas-Peucker works
    # in 2D and keeps the Z of every point it keeps.
    shape = linestring(line.lat, line.lng, line.miles)
    kept = np.asarray(shape.simplify(tolerance_degrees, preserve_topology=False).coords)
    lat, lng, miles = kept[:, 1], kept[:, 0], kept[:, 2]
    if np.diff(miles).max() <= max_edge_miles:
        return RouteLine(lat, lng, miles)
    marks = np.arange(max_edge_miles, line.length_miles, max_edge_miles)
    dense = np.union1d(miles, marks[marks < line.length_miles])
    return RouteLine(np.interp(dense, miles, lat), np.interp(dense, miles, lng), dense)


def mile_markers(line: RouteLine, stations: Iterable[Point]) -> np.ndarray:
    """Each station's mile marker: the mileage of the nearest point of
    ``line``. Resample the route first: the error is then about half the
    spacing.

    Where the route passes the same place twice (a hairpin, or out and back
    along one road), a station there is beside the route at both passes,
    and the marker is the mile of whichever pass is nearer. Either is a
    real place to stop for fuel, so the plan stays valid.

    The nearest point is found on a local flat projection (longitude scaled
    by the cosine of the latitude), which ranks distances correctly at the
    few-mile scale that matters. (How far each station is from the road
    comes from the corridor query, exactly.)
    """
    coordinates = np.asarray(list(stations), dtype=float).reshape(-1, 2)
    if not len(coordinates):
        return np.empty(0)
    nearest = np.empty(len(coordinates), dtype=int)
    for start in range(0, len(coordinates), STATION_CHUNK):
        chunk = coordinates[start : start + STATION_CHUNK]
        lat, lng = chunk[:, :1], chunk[:, 1:]
        scale = np.cos(np.radians(lat))
        squared = (line.lat - lat) ** 2 + ((line.lng - lng) * scale) ** 2
        nearest[start : start + len(chunk)] = squared.argmin(axis=1)
    return line.miles[nearest]
