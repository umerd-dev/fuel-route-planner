"""Cheapest fuel stops along a fixed route.

Pure Python (no Django), so it is tested without a database. The route is
reduced to a line: each candidate station has a mile marker along it, and
the truck drives from mile 0 to ``distance_miles``.

The rule is the classic greedy for the fixed-route gas station problem:
at each station, if a cheaper one is within reach, buy just enough to get
there; otherwise fill the tank and go to the cheapest station within
reach. Fuel cost is linear in gallons, so this is optimal (see
docs/adr/0003-fuel-optimizer.md for the proof sketch and complexity).
Tests check it against a brute-force search.

Arithmetic is exact: miles and prices are ``Decimal``, fuel is tracked in
miles of range, and only the reported gallons and costs are derived (costs
rounded to cents).
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def _decimal(value: Decimal | float | int) -> Decimal:
    # str() first: Decimal(0.1) would carry the float's binary error.
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _money(amount: Decimal) -> Decimal:
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Candidate:
    """A station near the route, at ``mile`` along it, selling at ``price``.

    ``mile`` may be given as a float (route geometry produces floats); it is
    stored as the Decimal of its shortest repr, so later arithmetic is exact.
    """

    opis_id: int
    mile: Decimal
    price: Decimal  # USD per gallon

    def __post_init__(self) -> None:
        mile, price = _decimal(self.mile), _decimal(self.price)
        if not (mile.is_finite() and price.is_finite() and price > 0):
            raise ValueError(f"station {self.opis_id}: need a finite mile and a positive price")
        object.__setattr__(self, "mile", mile)
        object.__setattr__(self, "price", price)


@dataclass(frozen=True)
class Purchase:
    candidate: Candidate
    fuel_on_arrival: Decimal  # gallons in the tank when the truck pulls in
    gallons: Decimal
    cost: Decimal  # USD, rounded to cents


@dataclass(frozen=True)
class FuelPlan:
    purchases: tuple[Purchase, ...]

    @property
    def total_gallons(self) -> Decimal:
        return sum((p.gallons for p in self.purchases), Decimal(0))

    @property
    def total_cost(self) -> Decimal:
        """The unrounded stop costs summed, then rounded once.

        It can differ from the sum of the rounded stop costs by a cent.
        """
        return _money(sum((p.gallons * p.candidate.price for p in self.purchases), Decimal(0)))
