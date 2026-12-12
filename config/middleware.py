"""One log line per request, for operations: what was asked and what it cost."""

import logging
import time

from django.http import HttpRequest, HttpResponse

logger = logging.getLogger("fuel.requests")


def log_fields(request, **fields) -> None:
    """Add fields to this request's log line (a Django or a DRF request)."""
    request = getattr(request, "_request", request)
    request.log_fields = {**getattr(request, "log_fields", {}), **fields}


class RequestLogMiddleware:
    """Logs method, path, status and duration, plus what views added and
    the error code of an error response (set where it is built).

    The query string is logged with the path, so a failing request can be
    replayed; the planning views add the trip asked for, which the API
    takes in its body. A passing healthcheck, every 30 s, is logged at
    DEBUG only.
    """

    def __init__(self, get_response) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        started = time.perf_counter()
        response = self.get_response(request)
        fields = {
            "method": request.method,
            "path": request.path,
            **({"query": request.GET.dict()} if request.GET else {}),
            "status": response.status_code,
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            **getattr(request, "log_fields", {}),
        }
        if error := getattr(response, "error_code", None):
            fields["error"] = error
        match = request.resolver_match
        healthy = match is not None and match.url_name == "health" and response.status_code == 200
        logger.log(
            logging.DEBUG if healthy else logging.INFO,
            "%s %s %s",
            request.method,
            request.path,
            response.status_code,
            extra={"fields": fields},
        )
        return response
