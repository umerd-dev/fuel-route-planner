from django.db import connection
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.exceptions import error_response
from routing.serializers import (
    RoutePlanRequestSerializer,
    RoutePlanResponseSerializer,
    trip_response,
)
from routing.services import plan_trip
from stations.models import Station


class RoutePlanView(APIView):
    """The cheapest fuel stops for a drive between two US places."""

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

    def get(self, request: Request) -> Response:
        with connection.cursor() as cursor:
            cursor.execute("SELECT postgis_lib_version()")  # PostGIS works
        stations = Station.objects.filter(is_active=True).count()
        if not stations:
            return error_response(
                503, "no_stations", "No stations are loaded; run manage.py load_stations."
            )
        return Response({"status": "ok", "stations": stations})
