"""One error format for the whole API:

    {"error": {"code": "...", "message": "...", "details": {...}}}

``code`` is stable and meant for programs; ``message`` is for people.
Installed as DRF's EXCEPTION_HANDLER. ``trip_error`` maps the planner's
failures for any view, so the HTML map page reports them the same way.
"""

import logging
import math
from dataclasses import dataclass, field

from django.core.exceptions import PermissionDenied
from django.db import DatabaseError
from django.http import Http404
from rest_framework import exceptions
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler

from routing.clients.base import NoRouteFound, ProviderError, ProviderTimeout
from routing.locations import InvalidLocation, LocationNotFound, LocationOutsideUSA
from routing.optimizer import NoFeasiblePlan
from routing.services import GeocodingFailed, GeocodingTimeout, TripLocationError

logger = logging.getLogger(__name__)
LOCATION_CODES = {
    LocationNotFound: "location_not_found",
    LocationOutsideUSA: "location_outside_usa",
}
# Provider and database messages may describe internals: they are logged
# where they happen, and the client gets a fixed message. Checked in order,
# so each timeout comes before its base class.
NO_GEOCODER = 'a "City, ST" or "lat,lng" place needs no geocoder.'
FIXED_ERRORS: tuple[tuple[type[Exception], int, str, str], ...] = (
    (
        GeocodingTimeout,
        504,
        "geocoding_provider_timeout",
        f"The geocoding provider did not answer in time; {NO_GEOCODER}",
    ),
    (
        GeocodingFailed,
        502,
        "geocoding_provider_error",
        f"The geocoding provider failed; try again shortly, or note that {NO_GEOCODER}",
    ),
    (
        ProviderTimeout,
        504,
        "routing_provider_timeout",
        "The routing provider did not answer in time.",
    ),
    (
        ProviderError,
        502,
        "routing_provider_error",
        "The routing provider failed; try again shortly.",
    ),
    (
        DatabaseError,
        503,
        "database_unavailable",
        "The station database is unavailable; try again shortly.",
    ),
)


@dataclass(frozen=True)
class TripError:
    """How to report a failure: HTTP status, stable code, message, details."""

    status: int
    code: str
    message: str
    details: dict = field(default_factory=dict)

    @classmethod
    def invalid(cls, details: dict) -> TripError:
        """A request that is not valid; ``details`` has messages per field."""
        return cls(400, "validation_error", "The request is not valid.", details)

    @classmethod
    def throttled(cls, wait: float | None) -> TripError:
        """Too many plans from one address; ``wait`` seconds until the next."""
        seconds = math.ceil(wait) if wait is not None else None
        message = str(exceptions.Throttled(seconds).detail)
        return cls(429, "throttled", message, {"retry_after_seconds": seconds})

    @property
    def field_errors(self) -> dict[str, list[str]]:
        """Messages per request field, for a form to show next to each field."""
        if self.code == "validation_error":
            return {name: [str(m) for m in messages] for name, messages in self.details.items()}
        if "field" in self.details:  # a place that cannot be used
            return {self.details["field"]: [self.message]}
        return {}


def error_response(
    status_code: int, code: str, message: str, details: dict | None = None
) -> Response:
    body = {"error": {"code": code, "message": message, "details": details or {}}}
    response = Response(body, status=status_code)
    response.error_code = code  # for the request log
    return response


def trip_error(exc: Exception) -> TripError | None:
    """How to report a failure of plan_trip, or None if it is not one."""
    if isinstance(exc, TripLocationError):
        return _location_error(exc)
    if isinstance(exc, NoFeasiblePlan):
        return TripError(
            422,
            "no_feasible_fuel_plan",
            "No sequence of fuel stops reaches the finish: a stretch of the route has "
            "no station within the truck's range.",
            {
                "reason": exc.reason,
                "gap_start_mile": float(exc.gap_start_mile),
                "gap_end_mile": float(exc.gap_end_mile),
            },
        )
    if isinstance(exc, NoRouteFound):
        return TripError(422, "no_route_found", f"No driving route was found: {exc}.")
    for kind, status_code, code, message in FIXED_ERRORS:
        if isinstance(exc, kind):
            if isinstance(exc, DatabaseError):
                logger.exception("database error while handling a request", exc_info=exc)
            return TripError(status_code, code, message)
    return None


def api_exception_handler(exc: Exception, context: dict) -> Response:
    if (error := trip_error(exc)) is not None:
        return error_response(error.status, error.code, error.message, error.details)

    # Django's own, as DRF's handler would convert them, so they get a code.
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, PermissionDenied):
        exc = exceptions.PermissionDenied()
    response = exception_handler(exc, context)  # DRF's own: validation, 404, 405, 429...
    if response is None:
        logger.exception("unhandled error while handling a request", exc_info=exc)
        return error_response(500, "internal_error", "Something went wrong on our side.")
    # Rewrite DRF's body in place: its status and headers (Allow on 405,
    # Retry-After on 429...) stay as they are.
    if isinstance(exc, ValidationError):
        data = response.data
        error = TripError.invalid(data if isinstance(data, dict) else {"errors": data})
    elif isinstance(exc, exceptions.Throttled):
        error = TripError.throttled(exc.wait)
    else:
        codes = exc.get_codes() if isinstance(exc, APIException) else None
        detail = response.data.get("detail", "") if isinstance(response.data, dict) else ""
        code = codes if isinstance(codes, str) else "error"
        error = TripError(response.status_code, code, str(detail))
    response.data = {
        "error": {"code": error.code, "message": error.message, "details": error.details}
    }
    response.error_code = error.code  # for the request log
    return response


def _location_error(exc: TripLocationError) -> TripError:
    message = str(exc.error)
    if isinstance(exc.error, InvalidLocation):
        return TripError.invalid({exc.field: [message]})
    code = LOCATION_CODES.get(type(exc.error), "location_not_usable")
    return TripError(422, code, message, {"field": exc.field})
