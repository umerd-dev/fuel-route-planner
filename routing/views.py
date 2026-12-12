from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.serializers import (
    RoutePlanRequestSerializer,
    RoutePlanResponseSerializer,
    trip_response,
)
from routing.services import plan_trip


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
