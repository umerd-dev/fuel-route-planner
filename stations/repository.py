"""Stations near a route. This module is the only application code that runs
spatial SQL.

The route is simplified and cut into pieces of about 50 miles (see
``routing.geometry``), so each piece's bounding box is small and the GiST
index on ``Station.location`` finds the stations near it quickly. A single
buffer around a 3,000-mile line would have a bounding box covering half the
country, and the index would barely help.

``location`` is a geography column, so distances are metres on the WGS 84
spheroid: no projection has to be chosen.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from routing.geometry import RouteLine
from stations.geocoding import Point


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
