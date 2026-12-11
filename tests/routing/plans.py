"""Invariants every fuel plan must satisfy, shared by the optimizer tests."""

from decimal import Decimal
from itertools import pairwise

from routing.optimizer import MPG, RANGE_MILES, FuelPlan


def check_invariants(
    plan: FuelPlan, distance, *, range_miles=RANGE_MILES, mpg=MPG, start_fuel_gallons=0, **_
):
    """Takes plan_fuel's keyword arguments, so a test can pass the same ones."""
    distance, mpg = Decimal(str(distance)), Decimal(mpg)
    capacity = Decimal(range_miles) / mpg

    # Buys exactly what the trip needs beyond the starting fuel, no more. An
    # empty-tank trip starts at its first stop, wherever that really is.
    start_mile = (
        plan.purchases[0].candidate.mile if plan.purchases and not start_fuel_gallons else 0
    )
    needed = (distance - start_mile) / mpg - Decimal(start_fuel_gallons)
    assert plan.total_gallons == max(Decimal(0), needed)
    for purchase in plan.purchases:
        assert purchase.gallons > 0
        assert purchase.fuel_on_arrival >= 0
        assert purchase.fuel_on_arrival + purchase.gallons <= capacity
    miles = [p.candidate.mile for p in plan.purchases]
    assert miles == sorted(miles)
    assert all(b - a <= range_miles for a, b in pairwise(miles))
