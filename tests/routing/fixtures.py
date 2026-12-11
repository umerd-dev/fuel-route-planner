"""Recorded provider responses (tests/fixtures) and the points they answer."""

import json
from pathlib import Path

from scripts.record_route_fixtures import ROUTES

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"

CHICAGO, LOS_ANGELES = ROUTES["chicago_los_angeles"]
ORS = "https://ors.test/openrouteservice"
ORS_GEOCODE = "https://ors.test/pelias/v1"
OSRM = "https://osrm.test"
ORS_ROUTE_URL = f"{ORS}/v2/directions/driving-hgv/geojson"
ORS_SEARCH_URL = f"{ORS_GEOCODE}/search"
OSRM_CHICAGO_LA_URL = f"{OSRM}/route/v1/driving/-87.6298,41.8781;-118.2437,34.0522"


def recorded(*parts: str) -> dict:
    """A recorded response body, e.g. recorded("routes", "ors", "dallas_houston")."""
    path = FIXTURES.joinpath(*parts[:-1], f"{parts[-1]}.json")
    return json.loads(path.read_text(encoding="utf-8"))
