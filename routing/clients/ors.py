"""OpenRouteService: truck routing (driving-hgv) and geocoding."""

import logging
import math
from typing import Any

import httpx

from routing.clients.base import (
    METERS_PER_MILE,
    GeocodeResult,
    NoRouteFound,
    ProviderError,
    Route,
    parse_line,
)
from routing.clients.http import parsing, send
from stations.geocoding import Point

logger = logging.getLogger(__name__)

PROVIDER = "OpenRouteService"
PROFILE = "driving-hgv"
# 2009: no route between the points; 2010: no road near a point.
NO_ROUTE_CODES = frozenset({2009, 2010})
AUTH_FAILURES = frozenset({401, 403})
# Geocoding layers too coarse to start or end a trip at.
VAGUE_LAYERS = frozenset(
    {"region", "macroregion", "country", "dependency", "continent", "ocean", "marinearea"}
)


def lng_lat(point: Point) -> list[float]:
    return [point.lng, point.lat]


def rejected(response: httpx.Response) -> ProviderError:
    """The error for a non-200 answer. A rejected key is logged as an error:
    the fallback keeps requests working, but on the car profile."""
    if response.status_code in AUTH_FAILURES:
        logger.error("%s rejected the API key (%s)", PROVIDER, response.status_code)
        return ProviderError(f"{PROVIDER} rejected the API key")
    return ProviderError(f"{PROVIDER} answered {response.status_code}")


def error_code(body: Any) -> Any:
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        return body["error"].get("code")
    return None


class OrsRoutingClient:
    """``POST /v2/directions/driving-hgv/geojson``: one call per route."""

    profile = PROFILE

    def __init__(self, api_key: str, base_url: str, http: httpx.Client) -> None:
        self.api_key = api_key
        self.url = f"{base_url.rstrip('/')}/v2/directions/{PROFILE}/geojson"
        self.http = http

    def route(self, start: Point, end: Point) -> Route:
        response, body = send(
            self.http,
            PROVIDER,
            "POST",
            self.url,
            headers={"Authorization": self.api_key},
            json={"coordinates": [lng_lat(start), lng_lat(end)], "instructions": False},
        )
        if response.status_code == 404 and error_code(body) in NO_ROUTE_CODES:
            raise NoRouteFound("no road route joins these points")
        if response.status_code != 200:
            raise rejected(response)
        with parsing(PROVIDER, response):
            feature = body["features"][0]
            summary = feature["properties"]["summary"]
            return Route(
                coordinates=parse_line(feature["geometry"]["coordinates"]),
                distance_miles=float(summary["distance"]) / METERS_PER_MILE,
                duration_seconds=float(summary["duration"]),
                provider=PROVIDER,
                profile=PROFILE,
            )


class OrsGeocodingClient:
    """``GET /search`` (Pelias), limited to the United States."""

    def __init__(self, api_key: str, base_url: str, http: httpx.Client) -> None:
        self.api_key = api_key
        self.url = f"{base_url.rstrip('/')}/search"
        self.http = http

    def geocode(self, text: str, *, us_only: bool = True) -> GeocodeResult | None:
        params = {"text": text, "size": 1}
        if us_only:
            params["boundary.country"] = "US"
        response, body = send(
            self.http,
            PROVIDER,
            "GET",
            self.url,
            headers={"Authorization": self.api_key},
            params=params,
        )
        if response.status_code != 200:
            raise rejected(response)
        with parsing(PROVIDER, response):
            features = body["features"]
            if not features:
                return None
            lng, lat = (float(v) for v in features[0]["geometry"]["coordinates"][:2])
            properties = features[0]["properties"]
            if not (math.isfinite(lat) and math.isfinite(lng)):
                raise ValueError("non-finite coordinates")
            return GeocodeResult(
                point=Point(lat, lng),
                label=str(properties.get("label", text)),
                state=str(properties.get("region_a") or ""),
                country=str(properties.get("country_a") or ""),
                precise=properties.get("layer") not in VAGUE_LAYERS,
            )
