"""Recorded provider responses (tests/fixtures) and the points they answer."""

import json
from pathlib import Path

from routing.clients.base import METERS_PER_MILE, parse_line
from routing.geometry import RouteLine
from scripts.record_route_fixtures import ROUTES

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"

CHICAGO, LOS_ANGELES = ROUTES["chicago_los_angeles"]
ORS = "https://ors.test/openrouteservice"
ORS_GEOCODE = "https://ors.test/pelias/v1"
OSRM = "https://osrm.test"
ORS_ROUTE_URL = f"{ORS}/v2/directions/driving-hgv/geojson"
ORS_SEARCH_URL = f"{ORS_GEOCODE}/search"
OSRM_ROUTE_URL = f"{OSRM}/route/v1/driving/"  # then the coordinates
OSRM_CHICAGO_LA_URL = f"{OSRM}/route/v1/driving/-87.6298,41.8781;-118.2437,34.0522"


def recorded(*parts: str) -> dict:
    """A recorded response body, e.g. recorded("routes", "ors", "dallas_houston")."""
    path = FIXTURES.joinpath(*parts[:-1], f"{parts[-1]}.json")
    return json.loads(path.read_text(encoding="utf-8"))


def ors_line(name: str) -> tuple[RouteLine, float]:
    """A recorded ORS route as a RouteLine, with the provider's length in miles."""
    feature = recorded("routes", "ors", name)["features"][0]
    distance = feature["properties"]["summary"]["distance"] / METERS_PER_MILE
    return RouteLine.from_points(parse_line(feature["geometry"]["coordinates"])), distance
