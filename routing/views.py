from decimal import Decimal

from django.conf import settings
from django.db import connection
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils.csp import CSP
from django.utils.decorators import method_decorator
from django.utils.http import urlencode
from django.views import View
from django.views.decorators.csp import csp_override
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import Throttled
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from config.middleware import log_fields
from routing.exceptions import TripError, error_response, trip_error
from routing.locations import MAX_LENGTH
from routing.serializers import (
    LOCATION_HELP,
    ErrorSerializer,
    HealthSerializer,
    RoutePlanRequestSerializer,
    RoutePlanResponseSerializer,
    plain_decimal,
    tank_gallons,
    trip_response,
)
from routing.services import plan_trip
from routing.throttling import plan_throttle_wait
from stations.models import Station

LEAFLET = {
    "css": "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css",
    "css_integrity": "sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=",
    "js": "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js",
    "js_integrity": "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=",
}
# The map page runs no inline script: the plan is JSON (json_script) and the
# code is a static file. Leaflet comes from unpkg, pinned by hash, and only
# its two files are allowed: unpkg serves any npm package.
MAP_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF, LEAFLET["js"]],
    "style-src": [CSP.SELF, LEAFLET["css"]],
    "img-src": [CSP.SELF, "data:", "https://tile.openstreetmap.org"],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.NONE],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}
# The request's fields, with their labels on the map page's form.
FORM_FIELDS = {
    "start": "Start",
    "finish": "Finish",
    "start_fuel_gallons": "Fuel at start",
    "max_detour_miles": "Max detour",
}
# One click to a plan, for a first visit: all are Census places, so they
# need no geocoding call.
EXAMPLE_TRIPS = tuple(
    (start, finish, urlencode({"start": start, "finish": finish}))
    for start, finish in (
        ("Chicago, IL", "Los Angeles, CA"),
        ("New York, NY", "Miami, FL"),
        ("Seattle, WA", "Boston, MA"),
        ("Dallas, TX", "Houston, TX"),
    )
)
PLACE_SOURCES = {
    "coordinates": "coordinates",
    "gazetteer": "Census place",
    "geocoder": "geocoded address",
}


def form_limits() -> dict:
    """The form's bounds, from the request serializer, so the two agree."""
    fields = RoutePlanRequestSerializer().fields
    planner = settings.FUEL_PLANNER
    fuel, detour = fields["start_fuel_gallons"], fields["max_detour_miles"]
    fuel_min = plain_decimal(fuel.min_value)
    fuel_max = plain_decimal(tank_gallons())
    detour_min = plain_decimal(detour.min_value)
    detour_max = planner["MAX_DETOUR_MILES_LIMIT"]
    return {
        "place_length": MAX_LENGTH,
        "place_help": LOCATION_HELP,
        "fuel_min": fuel_min,
        "fuel_max": fuel_max,
        "fuel_step": step(fuel),
        "fuel_hint": f"{fuel_min} (empty, the default) to {fuel_max}.",
        "detour_min": detour_min,
        "detour_max": detour_max,
        "detour_step": step(detour),
        "detour_default": planner["DEFAULT_MAX_DETOUR_MILES"],
        "detour_hint": f"Off the route: {detour_min} to {detour_max}.",
    }


def step(field: serializers.DecimalField) -> str:
    """The smallest change a decimal field takes: 0.01 for two places."""
    return plain_decimal(Decimal(1).scaleb(-field.decimal_places))


def planned(request: HttpRequest, params: dict) -> dict:
    """The response for a valid request: the trip planned, with its map link.

    Both views use it; plan_trip's failures are raised for each to report.
    The inputs are logged first, so a failed plan's log line has them too.
    """
    log_fields(request, trip=dict(params))
    trip = plan_trip(
        params["start"],
        params["finish"],
        start_fuel_gallons=params["start_fuel_gallons"],
        max_detour_miles=params["max_detour_miles"],
    )
    meta = trip.meta
    log_fields(
        request,
        provider=trip.route.provider,
        routing_api_calls=meta.routing_api_calls,
        geocoding_api_calls=meta.geocoding_api_calls,
        route_cache_hit=meta.route_cache_hit,
        stops=len(trip.stops),
        plan_ms=meta.timings_ms["total"],
    )
    data = trip_response(trip, params["start"], params["finish"])
    data["map_url"] = map_url(request, params)
    return RoutePlanResponseSerializer(data).data


def map_url(request: HttpRequest, params: dict) -> str:
    """The map page for the same request, as an absolute URL."""
    query = urlencode(
        {
            name: plain_decimal(value) if isinstance(value, Decimal) else value
            for name, value in ((name, params[name]) for name in FORM_FIELDS)
        }
    )
    return request.build_absolute_uri(f"{reverse('route-map')}?{query}")


def error(description: str) -> OpenApiResponse:
    return OpenApiResponse(ErrorSerializer, description=description)


class RoutePlanView(APIView):
    """The cheapest fuel stops for a drive between two US places."""

    @extend_schema(
        summary="Plan the cheapest fuel stops for a route",
        description=(
            "Routes a truck from start to finish (one routing call, none when cached), "
            "finds the stations near the route and returns where to buy fuel, how much "
            "and what it costs: 500-mile range, 10 mpg, prices from the price file."
        ),
        request=RoutePlanRequestSerializer,
        responses={
            200: RoutePlanResponseSerializer,
            400: error("validation_error: the request or a location is not valid."),
            422: error(
                "location_not_found, location_outside_usa, no_route_found or no_feasible_fuel_plan."
            ),
            502: error("routing_provider_error or geocoding_provider_error."),
            429: error(
                "throttled: too many plans from this address, per minute or per day "
                "(set per deployment, shared with the map page). Retry-After gives the "
                "seconds to wait."
            ),
            503: error("database_unavailable."),
            504: error("routing_provider_timeout or geocoding_provider_timeout."),
        },
        examples=[
            OpenApiExample(
                "Chicago to Los Angeles",
                value={"start": "Chicago, IL", "finish": "Los Angeles, CA"},
                request_only=True,
            ),
            OpenApiExample(
                "Coordinates, with fuel in the tank",
                value={
                    "start": "40.7128,-74.0060",
                    "finish": "Miami, FL",
                    "start_fuel_gallons": "20",
                    "max_detour_miles": "3",
                },
                request_only=True,
            ),
        ],
    )
    def post(self, request: Request) -> Response:
        query = RoutePlanRequestSerializer(data=request.data)
        query.is_valid(raise_exception=True)
        if (wait := plan_throttle_wait(request, self)) is not None:
            raise Throttled(wait)
        return Response(planned(request, query.validated_data))


class HealthView(APIView):
    """Whether the app can serve plans: the database, PostGIS and stations.
    Versions are not shown: they would only help an attacker.

    503 database_unavailable when the database fails, and 503 no_stations
    when none are loaded.
    """

    @extend_schema(
        summary="Health check",
        responses={200: HealthSerializer, 503: error("database_unavailable or no_stations.")},
    )
    def get(self, request: Request) -> Response:
        with connection.cursor() as cursor:
            cursor.execute("SELECT postgis_lib_version()")  # PostGIS works
        stations = Station.objects.filter(is_active=True).count()
        if not stations:
            return error_response(
                503, "no_stations", "No stations are loaded; run manage.py load_stations."
            )
        return Response({"status": "ok", "stations": stations})


@method_decorator(csp_override(MAP_CSP), name="dispatch")
class RouteMapView(View):
    """GET /api/v1/route/map/?start=...&finish=...: the plan on a Leaflet map.

    Takes the same fields as the API, as query parameters, and runs the same
    planner, so a trip already planned through the API is not routed again.
    Failures are shown on the page with the API's status and code. Without
    a query it shows the empty form. Only GET is served: a HEAD (a link
    checker, say) would plan the trip just to drop the page.
    """

    http_method_names = ("get",)

    def get(self, request: HttpRequest) -> HttpResponse:
        # The form keeps what was asked, so it can be corrected.
        page = {
            "form": {name: request.GET.get(name, "") for name in FORM_FIELDS},
            "labels": FORM_FIELDS,
            "limits": form_limits(),
            "examples": EXAMPLE_TRIPS,
        }
        if not any(name in request.GET for name in FORM_FIELDS):
            return render(request, "routing/base.html", page)
        query = RoutePlanRequestSerializer(data=request.GET)
        if not query.is_valid():
            return failed(request, page, TripError.invalid(query.errors))
        try:  # the limits' counts live in the cache, so in the database
            if (wait := plan_throttle_wait(request, self)) is not None:
                failure = TripError.throttled(wait)
                response = failed(request, page, failure)
                response["Retry-After"] = str(failure.details["retry_after_seconds"])
                return response
            plan = planned(request, query.validated_data)
        except Exception as exc:
            if (failure := trip_error(exc)) is None:
                raise
            return failed(request, page, failure)
        sources = {end: PLACE_SOURCES[plan[end]["source"]] for end in ("start", "finish")}
        page |= {"plan": plan, "sources": sources, "leaflet": LEAFLET}
        return render(request, "routing/map.html", page)


def failed(request: HttpRequest, page: dict, failure: TripError) -> HttpResponse:
    """The error page, with each message also next to the field it is about."""
    page = page | {
        "error": failure,
        "field_errors": failure.field_errors,
        # Bad input is listed by the form's labels, not the API's field names.
        "invalid_fields": [
            (FORM_FIELDS.get(name, name), messages)
            for name, messages in failure.field_errors.items()
        ]
        if failure.code == "validation_error"
        else [],
    }
    response = render(request, "routing/map_error.html", page, status=failure.status)
    response.error_code = failure.code  # for the request log
    return response
