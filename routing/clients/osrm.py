"""The public OSRM server: car routing, no key. The fallback provider."""

import httpx

from routing.clients.base import METERS_PER_MILE, NoRouteFound, ProviderError, Route, parse_line
from routing.clients.http import parsing, send
from stations.geocoding import Point

PROVIDER = "OSRM"
PROFILE = "driving"
NO_ROUTE_CODES = frozenset({"NoRoute", "NoSegment"})


class OsrmRoutingClient:
    """``GET /route/v1/driving/{lng,lat;lng,lat}`` with the full geometry."""

    profile = PROFILE

    def __init__(self, base_url: str, http: httpx.Client) -> None:
        self.base_url = base_url.rstrip("/")
        self.http = http

    def route(self, start: Point, end: Point) -> Route:
        response, body = send(
            self.http,
            PROVIDER,
            "GET",
            f"{self.base_url}/route/v1/{PROFILE}/{start.lng},{start.lat};{end.lng},{end.lat}",
            params={"overview": "full", "geometries": "geojson", "steps": "false"},
        )
        code = body.get("code") if isinstance(body, dict) else None
        if code in NO_ROUTE_CODES:
            raise NoRouteFound("no road route joins these points")
        if response.status_code != 200 or code != "Ok":
            raise ProviderError(f"{PROVIDER} answered {response.status_code} ({code})")
        with parsing(PROVIDER, response):
            route = body["routes"][0]
            return Route(
                coordinates=parse_line(route["geometry"]["coordinates"]),
                distance_miles=float(route["distance"]) / METERS_PER_MILE,
                duration_seconds=float(route["duration"]),
                provider=PROVIDER,
                profile=PROFILE,
            )
