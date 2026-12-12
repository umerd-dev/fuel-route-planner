from decimal import Decimal

from django.conf import settings

ROUTE_URL = "/api/v1/route/"
MAP_URL = "/api/v1/route/map/"
HEALTH_URL = "/api/v1/health/"
CHICAGO_LA = {"start": "Chicago, IL", "finish": "Los Angeles, CA"}
MPG = settings.FUEL_PLANNER["MPG"]
TANK_GALLONS = Decimal(settings.FUEL_PLANNER["RANGE_MILES"]) / MPG


def plan(api, **body):
    """POST a route plan request: Chicago to Los Angeles unless overridden."""
    return api.post(ROUTE_URL, {**CHICAGO_LA, **body}, format="json")


def error_of(response) -> dict:
    """The error of an error response, after checking its shape."""
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "details"}
    return body["error"]
