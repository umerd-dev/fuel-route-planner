from django.db import connection
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.exceptions import error_response
from routing.serializers import (
    ErrorSerializer,
    HealthSerializer,
    RoutePlanRequestSerializer,
    RoutePlanResponseSerializer,
    trip_response,
)
from routing.services import plan_trip
from stations.models import Station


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
        params = query.validated_data
        trip = plan_trip(
            params["start"],
            params["finish"],
            start_fuel_gallons=params["start_fuel_gallons"],
            max_detour_miles=params["max_detour_miles"],
        )
        data = trip_response(trip, params["start"], params["finish"])
        return Response(RoutePlanResponseSerializer(data).data)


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
