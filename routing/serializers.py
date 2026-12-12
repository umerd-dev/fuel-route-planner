"""Request and response shapes of the route plan API."""

from decimal import Decimal

from django.conf import settings
from rest_framework import serializers

from routing.locations import MAX_LENGTH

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
