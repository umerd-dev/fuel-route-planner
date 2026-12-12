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
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.exceptions import TripError, error_response, trip_error
from routing.serializers import (
    ErrorSerializer,
    HealthSerializer,
    RoutePlanRequestSerializer,
    RoutePlanResponseSerializer,
    plain_decimal,
    trip_response,
)
from routing.services import plan_trip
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
FORM_FIELDS = ("start", "finish", "start_fuel_gallons", "max_detour_miles")


def planned(request: HttpRequest, params: dict) -> dict:
    """The response for a valid request: the trip planned, with its map link.

    Both views use it; plan_trip's failures are raised for each to report.
    """
    trip = plan_trip(
        params["start"],
        params["finish"],
        start_fuel_gallons=params["start_fuel_gallons"],
        max_detour_miles=params["max_detour_miles"],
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
            "default_detour": settings.FUEL_PLANNER["DEFAULT_MAX_DETOUR_MILES"],
        }
        if not any(name in request.GET for name in FORM_FIELDS):
            return render(request, "routing/base.html", page)
        query = RoutePlanRequestSerializer(data=request.GET)
        if not query.is_valid():
            return failed(request, page, TripError.invalid(query.errors))
        try:
            plan = planned(request, query.validated_data)
        except Exception as exc:
            if (failure := trip_error(exc)) is None:
                raise
            return failed(request, page, failure)
        return render(request, "routing/map.html", page | {"plan": plan, "leaflet": LEAFLET})


def failed(request: HttpRequest, page: dict, failure: TripError) -> HttpResponse:
    page = page | {"error": failure}
    return render(request, "routing/map_error.html", page, status=failure.status)
