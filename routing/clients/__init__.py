"""Routing and geocoding providers, chosen from the settings.

With ``ORS_API_KEY`` set, routes come from OpenRouteService's truck
profile, falling back to the public OSRM server when ORS fails, and free
text is geocoded by ORS. Without a key, routes come from OSRM (car
profile) and there is no geocoder.
"""

import logging
from dataclasses import replace

from django.conf import settings

from routing.clients.base import (
    GeocodeResult,
    GeocodingClient,
    NoRouteFound,
    ProviderError,
    ProviderTimeout,
    Route,
    RoutingClient,
    RoutingError,
)
from routing.clients.http import shared_http_client
from routing.clients.ors import OrsGeocodingClient, OrsRoutingClient
from routing.clients.osrm import OsrmRoutingClient
from stations.geocoding import Point

__all__ = [
    "FallbackRoutingClient",
    "GeocodeResult",
    "GeocodingClient",
    "NoRouteFound",
    "ProviderError",
    "ProviderTimeout",
    "Route",
    "RoutingClient",
    "RoutingError",
    "geocoding_client",
    "routing_client",
]

logger = logging.getLogger(__name__)


class FallbackRoutingClient:
    """Ask ``primary``; if the provider fails, ask ``fallback``, and mark
    its route as a fallback one (two calls were made).

    NoRouteFound is an answer, not a failure: it is passed on as is. Its
    profile is the primary's: the one asked for.
    """

    def __init__(self, primary: RoutingClient, fallback: RoutingClient) -> None:
        self.primary = primary
        self.fallback = fallback
        self.profile = primary.profile

    def route(self, start: Point, end: Point) -> Route:
        try:
            return self.primary.route(start, end)
        except ProviderError as exc:
            logger.warning("primary routing provider failed (%s); using the fallback", exc)
            return replace(self.fallback.route(start, end), fallback=True)


def routing_client() -> RoutingClient:
    osrm = OsrmRoutingClient(settings.OSRM_BASE_URL, shared_http_client())
    if not settings.ORS_API_KEY:
        return osrm
    ors = OrsRoutingClient(settings.ORS_API_KEY, settings.ORS_BASE_URL, shared_http_client())
    return FallbackRoutingClient(ors, osrm)


def geocoding_client() -> GeocodingClient | None:
    if not settings.ORS_API_KEY:
        return None
    return OrsGeocodingClient(settings.ORS_API_KEY, settings.ORS_GEOCODE_URL, shared_http_client())
