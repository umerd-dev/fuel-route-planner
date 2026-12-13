"""What the planner needs from a routing or geocoding provider.

Clients turn each provider's response into these plain types and its
failures into these exceptions, so the rest of the app never sees a
provider's format. Coordinates are ``Point(lat, lng)``.
"""

import math
from dataclasses import dataclass
from typing import Any, Protocol

from stations.geocoding import Point

METERS_PER_MILE = 1609.344


@dataclass(frozen=True)
class Route:
    """A driving route: its line from start to finish, length and time."""

    coordinates: tuple[Point, ...]
    distance_miles: float
    duration_seconds: float
    provider: str
    profile: str
    fallback: bool = False  # the primary provider failed, so a second one answered


@dataclass(frozen=True)
class GeocodeResult:
    """A provider's best match for a free-text place."""

    point: Point
    label: str
    state: str  # two-letter region code, "" when the provider gives none
    country: str  # ISO 3166 alpha-3 ("USA")
    precise: bool  # False when the match is a whole region or country


def parse_line(coordinates: Any) -> tuple[Point, ...]:
    """A GeoJSON LineString's [lng, lat] pairs as Points.

    ValueError (or TypeError) if it is malformed or has fewer than two
    finite points.
    """
    points = tuple(Point(float(lat), float(lng)) for lng, lat, *_ in coordinates)
    if len(points) < 2 or not all(math.isfinite(v) for p in points for v in p):
        raise ValueError("a route needs at least two finite points")
    return points


class RoutingError(Exception):
    """A route could not be produced."""


class ProviderError(RoutingError):
    """The provider failed: unreachable, refused the request or answered
    something unexpected. Another provider may still succeed."""


class ProviderTimeout(ProviderError):
    """The provider did not answer in time."""


class NoRouteFound(RoutingError):
    """The provider worked, but no road route joins the two points (an
    island, or a point too far from any road)."""


class RoutingClient(Protocol):
    profile: str  # the profile asked for; routes are cached per profile

    def route(self, start: Point, end: Point) -> Route: ...


class GeocodingClient(Protocol):
    def geocode(self, text: str, *, us_only: bool = True) -> GeocodeResult | None:
        """The best match for ``text`` (in the USA unless ``us_only`` is
        False), or None if the provider has none."""
        ...
