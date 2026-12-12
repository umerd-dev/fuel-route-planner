"""Request and response shapes of the route plan API."""

from decimal import ROUND_HALF_UP, Decimal

import numpy as np
from django.conf import settings
from rest_framework import serializers

from routing.geometry import simplify
from routing.locations import MAX_LENGTH, Location
from routing.services import Trip
from stations.geocoding import Point

LOCATION_HELP = (
    'A US place: "City, ST" (e.g. "Chicago, IL"), "lat,lng", or an address. '
    "Must be in the 48 contiguous states or DC."
)


def tank_gallons() -> Decimal:
    config = settings.FUEL_PLANNER
    return Decimal(config["RANGE_MILES"]) / Decimal(config["MPG"])


class RoutePlanRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=MAX_LENGTH, help_text=LOCATION_HELP)
    finish = serializers.CharField(max_length=MAX_LENGTH, help_text=LOCATION_HELP)
    start_fuel_gallons = serializers.DecimalField(
        max_digits=6,
        decimal_places=3,
        min_value=Decimal(0),
        default=Decimal(0),
        help_text=f"Fuel in the tank at the start, up to a full tank ({tank_gallons():g} "
        "gallons). With 0, the default, the truck fills up at the cheapest station "
        "near the start.",
    )
    max_detour_miles = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal("0.1"),
        default=lambda: Decimal(settings.FUEL_PLANNER["DEFAULT_MAX_DETOUR_MILES"]),
        help_text="How far off the route a station may be, in miles (default "
        f"{settings.FUEL_PLANNER['DEFAULT_MAX_DETOUR_MILES']}, at most "
        f"{settings.FUEL_PLANNER['MAX_DETOUR_MILES_LIMIT']}).",
    )

    def validate_start_fuel_gallons(self, value: Decimal) -> Decimal:
        if value > (tank := tank_gallons()):
            raise serializers.ValidationError(
                f"Ensure this value is at most {tank} (a full tank).", code="max_value"
            )
        return value

    def validate_max_detour_miles(self, value: Decimal) -> Decimal:
        limit = settings.FUEL_PLANNER["MAX_DETOUR_MILES_LIMIT"]
        if value > limit:
            raise serializers.ValidationError(
                f"Ensure this value is at most {limit}.", code="max_value"
            )
        return value


# --- Response -------------------------------------------------------------------
# The view builds the response as plain data (trip_response) and these
# serializers format and document it: money and gallons as decimal strings.


def money_field(**kwargs) -> serializers.DecimalField:
    return serializers.DecimalField(
        max_digits=12, decimal_places=2, rounding=ROUND_HALF_UP, **kwargs
    )


def gallons_field(**kwargs) -> serializers.DecimalField:
    return serializers.DecimalField(
        max_digits=12, decimal_places=3, rounding=ROUND_HALF_UP, **kwargs
    )


class PlaceSerializer(serializers.Serializer):
    query = serializers.CharField(help_text="The location as given.")
    label = serializers.CharField(help_text="The place it was resolved to.")
    lat = serializers.FloatField()
    lng = serializers.FloatField()
    source = serializers.ChoiceField(
        choices=["coordinates", "gazetteer", "geocoder"],
        help_text="How it was resolved: given as lat,lng; the US Census gazetteer "
        "(no API call); or the geocoding provider.",
    )


class VehicleSerializer(serializers.Serializer):
    range_miles = serializers.IntegerField()
    mpg = serializers.IntegerField()
    tank_gallons = serializers.DecimalField(max_digits=6, decimal_places=1)


class FuelStopSerializer(serializers.Serializer):
    sequence = serializers.IntegerField()
    opis_id = serializers.IntegerField(help_text="The station's OPIS truck stop ID.")
    name = serializers.CharField()
    address = serializers.CharField()
    city = serializers.CharField()
    state = serializers.CharField()
    lat = serializers.FloatField()
    lng = serializers.FloatField()
    mile_marker = serializers.FloatField(
        help_text="Miles along the route (to the nearest half mile)."
    )
    off_route_miles = serializers.FloatField(help_text="How far the station is from the route.")
    price_per_gallon = serializers.CharField(
        help_text="USD, as in the price file (a decimal string)."
    )
    fuel_on_arrival_gallons = gallons_field()
    gallons = gallons_field(help_text="Gallons bought here.")
    cost = money_field(help_text="USD.")


class TimingsSerializer(serializers.Serializer):
    locations = serializers.FloatField(help_text="Resolving the start and finish.")
    routing = serializers.FloatField(help_text="Getting the route (0 calls when cached).")
    stations = serializers.FloatField(help_text="Finding the stations near the route (SQL).")
    optimizer = serializers.FloatField(help_text="Mile markers and the fuel plan.")
    total = serializers.FloatField()


class MetaSerializer(serializers.Serializer):
    routing_api_calls = serializers.IntegerField(
        help_text="0 when the route was cached, 1 normally, 2 when the fallback answered."
    )
    geocoding_api_calls = serializers.IntegerField(
        help_text="0 for lat,lng, gazetteer places and cached geocodes."
    )
    route_cache_hit = serializers.BooleanField()
    stations_considered = serializers.IntegerField(
        help_text="Stations within max_detour_miles of the route."
    )
    timings_ms = TimingsSerializer()
    assumptions = serializers.ListField(child=serializers.CharField())


class RoutePlanResponseSerializer(serializers.Serializer):
    start = PlaceSerializer()
    finish = PlaceSerializer()
    distance_miles = serializers.FloatField(help_text="Measured along the route.")
    duration_hours = serializers.FloatField(help_text="The routing provider's estimate.")
    routing_provider = serializers.CharField()
    routing_profile = serializers.CharField(
        help_text='"driving-hgv" (truck) or "driving" (car, the fallback).'
    )
    vehicle = VehicleSerializer()
    fuel_stops = FuelStopSerializer(many=True)
    total_gallons = gallons_field()
    total_fuel_cost = money_field(help_text="USD.")
    geojson = serializers.JSONField(
        help_text="A GeoJSON FeatureCollection: the route (simplified to about 100 m), "
        "the start, the finish and the fuel stops."
    )
    map_url = serializers.URLField(
        help_text="This plan on a Leaflet map: the same request as a GET of /api/v1/route/map/."
    )
    meta = MetaSerializer()


def trip_response(trip: Trip, start: str, finish: str) -> dict:
    """The response data for a planned trip (``start`` and ``finish`` as given)."""
    config = settings.FUEL_PLANNER
    stops = [
        {
            "sequence": sequence,
            "opis_id": stop.station.opis_id,
            "name": stop.station.name,
            "address": stop.station.address,
            "city": stop.station.city,
            "state": stop.station.state,
            "lat": stop.station.point.lat,
            "lng": stop.station.point.lng,
            "mile_marker": float(stop.purchase.candidate.mile),
            "off_route_miles": round(stop.station.off_route_miles, 2),
            "price_per_gallon": plain_decimal(stop.station.price),
            "fuel_on_arrival_gallons": stop.purchase.fuel_on_arrival,
            "gallons": stop.purchase.gallons,
            "cost": stop.purchase.cost,
        }
        for sequence, stop in enumerate(trip.stops, start=1)
    ]
    return {
        "start": _place(start, trip.start),
        "finish": _place(finish, trip.finish),
        "distance_miles": round(trip.line.length_miles, 1),
        "duration_hours": round(trip.route.duration_seconds / 3600, 2),
        "routing_provider": trip.route.provider,
        "routing_profile": trip.route.profile,
        "vehicle": {
            "range_miles": config["RANGE_MILES"],
            "mpg": config["MPG"],
            "tank_gallons": tank_gallons(),
        },
        "fuel_stops": stops,
        "total_gallons": trip.fuel.total_gallons,
        "total_fuel_cost": trip.fuel.total_cost,
        "geojson": _geojson(trip),
        "meta": {
            "routing_api_calls": trip.meta.routing_api_calls,
            "geocoding_api_calls": trip.meta.geocoding_api_calls,
            "route_cache_hit": trip.meta.route_cache_hit,
            "stations_considered": trip.meta.stations_considered,
            "timings_ms": trip.meta.timings_ms,
            "assumptions": _assumptions(trip),
        },
    }


def _assumptions(trip: Trip) -> list[str]:
    config = settings.FUEL_PLANNER
    start_fuel = trip.meta.start_fuel_gallons
    tank = (
        f"The tank starts empty: the first stop is the cheapest station within "
        f"{config['ORIGIN_SNAP_MILES']} miles of the start."
        if start_fuel == 0
        else f"The tank starts with {plain_decimal(start_fuel)} gallons."
    )
    return [
        f"{config['RANGE_MILES']}-mile range at {config['MPG']} mpg "
        f"({tank_gallons():g}-gallon tank).",
        tank,
        f"Stations within {trip.meta.max_detour_miles:g} miles of the route are considered; "
        "the detour to reach them is not counted.",
        "Prices are the retail diesel prices in the provided price file.",
        "No more fuel is bought than the trip needs: with any stop, the truck "
        "arrives at the finish with an empty tank.",
    ]


def _place(query: str, location: Location) -> dict:
    return {
        "query": query,
        "label": location.label,
        "lat": location.point.lat,
        "lng": location.point.lng,
        "source": location.source,
    }


def _fixed(value: Decimal, places: int) -> str:
    """``value`` to ``places`` decimals, rounded as the fields above are."""
    return str(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def plain_decimal(value: Decimal) -> str:
    """A decimal without trailing zeros, never in exponent form."""
    return f"{value.normalize():f}"


def _point(point: Point, properties: dict) -> dict:
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [point.lng, point.lat]},
        "properties": properties,
    }


def _geojson(trip: Trip) -> dict:
    line = simplify(trip.line)
    route = {
        "type": "Feature",
        "geometry": {
            "type": "LineString",
            "coordinates": np.round(np.column_stack((line.lng, line.lat)), 5).tolist(),
        },
        "properties": {"kind": "route", "distance_miles": round(trip.line.length_miles, 1)},
    }
    ends = [
        _point(trip.start.point, {"kind": "start", "label": trip.start.label}),
        _point(trip.finish.point, {"kind": "finish", "label": trip.finish.label}),
    ]
    fuel = [
        _point(
            stop.station.point,
            {
                "kind": "fuel_stop",
                "sequence": sequence,
                "name": stop.station.name,
                "mile_marker": float(stop.purchase.candidate.mile),
                "price_per_gallon": plain_decimal(stop.station.price),
                "gallons": _fixed(stop.purchase.gallons, 3),
                "cost": _fixed(stop.purchase.cost, 2),
            },
        )
        for sequence, stop in enumerate(trip.stops, start=1)
    ]
    return {"type": "FeatureCollection", "features": [route, *ends, *fuel]}


class ErrorBodySerializer(serializers.Serializer):
    code = serializers.CharField(help_text="Stable, for programs: e.g. location_not_found.")
    message = serializers.CharField(help_text="For people.")
    details = serializers.DictField(help_text="Per code: the field, or the gap's miles...")


class ErrorSerializer(serializers.Serializer):
    error = ErrorBodySerializer()


class HealthSerializer(serializers.Serializer):
    status = serializers.CharField()
    stations = serializers.IntegerField(help_text="Active stations.")
