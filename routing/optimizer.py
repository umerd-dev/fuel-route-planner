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

from bisect import bisect_right
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

RANGE_MILES = 500
MPG = 10
ORIGIN_SNAP_MILES = 25
CENT = Decimal("0.01")
NO_STATION_NEAR_ORIGIN = "no_station_near_origin"
GAP_EXCEEDS_RANGE = "gap_exceeds_range"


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


class NoFeasiblePlan(Exception):
    """No sequence of purchases reaches the destination.

    ``gap_start_mile``-``gap_end_mile`` is the stretch the truck cannot
    cover: no station near the origin, or two stations (or a station and
    the destination) further apart than the range.
    """

    def __init__(self, reason: str, gap_start_mile: Decimal, gap_end_mile: Decimal) -> None:
        self.reason = reason
        self.gap_start_mile = gap_start_mile
        self.gap_end_mile = gap_end_mile
        super().__init__(f"{reason}: no fuel between mile {gap_start_mile} and {gap_end_mile}")


@dataclass(frozen=True)
class _Node:
    mile: Decimal
    price: Decimal
    candidate: Candidate | None = None  # None: the virtual origin or the destination


def _station_nodes(candidates: list[Candidate], distance: Decimal) -> list[_Node]:
    """One node per mile before the destination, keeping the cheapest station there.

    Equal prices at one mile keep either; they are interchangeable.
    """
    cheapest: dict[Decimal, Candidate] = {}
    for candidate in candidates:
        mile = max(candidate.mile, Decimal(0))  # a hair before the start
        best = cheapest.get(mile)
        if mile < distance and (best is None or candidate.price < best.price):
            cheapest[mile] = candidate
    return [_Node(mile, c.price, c) for mile, c in sorted(cheapest.items())]


def plan_fuel(
    candidates: list[Candidate],
    distance_miles: Decimal | float,
    *,
    range_miles: Decimal | int = RANGE_MILES,
    mpg: Decimal | int = MPG,
    start_fuel_gallons: Decimal | int = 0,
    origin_snap_miles: Decimal | int = ORIGIN_SNAP_MILES,
) -> FuelPlan:
    """The cheapest purchases that get the truck to ``distance_miles``.

    With an empty tank (the default), the trip starts at the cheapest
    station within ``origin_snap_miles`` of the origin, where it really is:
    a driver fills up near where they set off. With ``start_fuel_gallons``,
    the truck starts at mile 0 with that fuel.

    Raises NoFeasiblePlan when some stretch is longer than the range.
    """
    distance, snap = _decimal(distance_miles), _decimal(origin_snap_miles)
    range_miles, mpg = _decimal(range_miles), _decimal(mpg)
    start_fuel = _decimal(start_fuel_gallons)
    if not all(v.is_finite() for v in (distance, snap, range_miles, mpg, start_fuel)):
        raise ValueError("arguments must be finite numbers")
    if distance < 0 or snap < 0 or range_miles <= 0 or mpg <= 0:
        raise ValueError("distance and snap must be >= 0, range and mpg > 0")
    # Fuel is tracked in miles of range, so tank levels stay exact for any
    # mpg; gallons are worked out only for what is reported.
    start_range = start_fuel * mpg
    if not 0 <= start_range <= range_miles:
        raise ValueError(f"start fuel must be between 0 and {range_miles / mpg} gallons")

    stations = _station_nodes(candidates, distance)
    # The origin sells nothing (infinitely dear); the destination's fuel is
    # free, so it is always "cheaper" and the truck arrives empty.
    origin = _Node(Decimal(0), Decimal("Infinity"))
    destination = _Node(distance, Decimal(0))
    if start_fuel == 0:
        if distance == 0:
            return FuelPlan(())
        near = [node for node in stations if node.mile <= snap]
        if not near:
            gap_end = stations[0].mile if stations else distance
            raise NoFeasiblePlan(NO_STATION_NEAR_ORIGIN, Decimal(0), gap_end)
        # Ties go to the station further along: same price, less to buy.
        start = min(near, key=lambda node: (node.price, -node.mile))
        nodes = [node for node in stations if node.mile >= start.mile]
    else:
        nodes = [origin, *stations]
    nodes.append(destination)
    miles = [node.mile for node in nodes]

    purchases: list[Purchase] = []
    i, fuel = 0, start_range  # fuel: miles the tank can still cover
    while nodes[i] is not destination:
        here = nodes[i]
        # At the origin the reach is what is in the tank; elsewhere, a full tank.
        reach = here.mile + (fuel if here is origin else range_miles)
        window = range(i + 1, bisect_right(miles, reach))  # nodes are sorted by mile
        if not window:
            raise NoFeasiblePlan(GAP_EXCEEDS_RANGE, here.mile, nodes[i + 1].mile)
        # Everything is cheaper than the origin, and its window lies within
        # the tank, so it never buys.
        cheaper = next((j for j in window if nodes[j].price < here.price), None)
        if cheaper is not None:
            target = cheaper
            buy = max(Decimal(0), nodes[target].mile - here.mile - fuel)
        else:
            # Nothing cheaper within reach: every gallon needed for the next
            # range costs at least this much, so fill up. Ties go to the
            # station further along (same price, fewer stops).
            target = min(window, key=lambda j: (nodes[j].price, -nodes[j].mile))
            buy = range_miles - fuel
        if buy > 0:
            gallons = buy / mpg
            purchases.append(
                Purchase(here.candidate, fuel / mpg, gallons, _money(gallons * here.price))
            )
        fuel += buy - (nodes[target].mile - here.mile)
        i = target

    return FuelPlan(tuple(purchases))
