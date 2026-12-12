"""Stations near a route. This module is the only application code that runs
spatial SQL.

The route is simplified and cut into pieces of about 50 miles (see
``routing.geometry``), so each piece's bounding box is small and the GiST
index on ``Station.location`` finds the stations near it quickly. A single
buffer around a 3,000-mile line would have a bounding box covering half the
country, and the index would barely help.

The query joins the pieces to the stations: one index scan per piece, and
each station found is checked only against the piece that found it. The
ORM can only OR one ``dwithin`` per piece into a WHERE clause, and then
Postgres re-checks every station the index returns against the pieces in
turn until one matches: about 170 ms for Seattle to Boston, against 15 ms
for the join (docs/perf/corridor_explain.txt; docs/adr/0005). So this is
one parameterized SQL statement; no input is ever formatted into it.

``location`` is a geography column, so distances are metres on the WGS 84
spheroid: no projection has to be chosen.
"""

import math
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from django.conf import settings
from django.contrib.gis.measure import D
from django.db import connection

from routing.geometry import RouteLine, segments, simplify
from stations.geocoding import Point
from stations.models import Station


@dataclass(frozen=True)
class NearbyStation:
    """An active station within the corridor, and how far it is from the route."""

    opis_id: int
    name: str
    address: str
    city: str
    state: str
    price: Decimal  # USD per gallon
    point: Point
    off_route_miles: float


class StationRepository(Protocol):
    def find_near_route(self, line: RouteLine, radius_miles: float) -> list[NearbyStation]:
        """Active stations within ``radius_miles`` of the route: each station
        once, ordered by OPIS ID.
        """
        ...


# Grouped by primary key, so the other columns can be selected as they are.
CORRIDOR_SQL = f"""
SELECT s.opis_id, s.name, s.address, s.city, s.state, s.price,
       ST_Y(s.location::geometry), ST_X(s.location::geometry),
       MIN(ST_Distance(s.location, piece))
FROM unnest(%s::geography[]) AS pieces (piece)
JOIN {Station._meta.db_table} AS s ON ST_DWithin(s.location, piece, %s)
WHERE s.is_active
GROUP BY s.id
ORDER BY s.opis_id
"""


class PostgisStationRepository:
    """The station repository backed by PostGIS: one query per route.

    Distances are measured to the simplified route, which stays within about
    100 m (0.06 mile) of the provider's line; its edges are kept short, so
    the great-circle arcs PostGIS draws between its points stay on it.
    """

    def __init__(self, segment_miles: float | None = None):
        self.segment_miles = segment_miles

    def find_near_route(self, line: RouteLine, radius_miles: float) -> list[NearbyStation]:
        sql, params = corridor_query(line, radius_miles, self.segment_miles)
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            rows = cursor.fetchall()
        return [
            NearbyStation(
                opis_id=opis_id,
                name=name,
                address=address,
                city=city,
                state=state,
                price=price,
                point=Point(lat, lng),
                # The nearest point of the route to a station within the
                # radius lies on a piece that matched, so the smallest
                # distance to those pieces is the distance to the route.
                off_route_miles=D(m=metres).mi,
            )
            for opis_id, name, address, city, state, price, lat, lng, metres in rows
        ]


def corridor_query(
    line: RouteLine, radius_miles: float, segment_miles: float | None = None
) -> tuple[str, list]:
    """The corridor SQL and its parameters: the route's pieces as EWKB, and
    the radius in metres. Pieces are ``segment_miles`` long (by default
    ``FUEL_PLANNER["SEGMENT_MILES"]``).
    """
    if isinstance(radius_miles, bool):
        raise TypeError("radius_miles must be a number of miles")
    radius_miles = float(radius_miles)  # a Decimal from a request, say
    if not (math.isfinite(radius_miles) and radius_miles > 0):
        raise ValueError("radius_miles must be positive")
    if segment_miles is None:
        segment_miles = settings.FUEL_PLANNER["SEGMENT_MILES"]
    pieces = segments(simplify(line), segment_miles)
    return CORRIDOR_SQL, [[bytes(piece.ewkb) for piece in pieces], D(mi=radius_miles).m]
