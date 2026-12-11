"""The greedy optimizer against an exhaustive search, on random small trips.

The brute force tries every whole number of gallons at every station. With
whole-mile positions and 1 mpg, every leg costs whole gallons, so the best
whole-gallon plan is the true optimum and the two costs must be equal.
"""

from decimal import Decimal
from itertools import pairwise

from hypothesis import given, settings
from hypothesis import strategies as st

from routing.optimizer import Candidate, NoFeasiblePlan, plan_fuel
from tests.routing.plans import check_invariants


def brute_force_cost(stations, distance, capacity, start_fuel, snap):
    """Cheapest cost by trying every purchase at every station, or None."""
    if start_fuel == 0 and distance == 0:
        return Decimal(0)
    # (mile, price); price None: fuel cannot be bought there.
    stations = sorted((m, p) for m, p in stations if m < distance)
    if start_fuel == 0:
        # Start at the cheapest station near the origin (ties: further along).
        near = [(p, -m) for m, p in stations if m <= snap]
        if not near:
            return None
        start = -min(near)[1]
        nodes = [(m, p) for m, p in stations if m >= start]
    else:
        nodes = [(0, None), *stations]
    nodes.append((distance, None))

    costs = {start_fuel: Decimal(0)}  # fuel on arrival -> cheapest cost so far
    for (mile, price), (next_mile, _) in pairwise(nodes):
        leg = next_mile - mile
        options = range(capacity - min(costs) + 1) if price is not None else [0]
        reached = {}
        for fuel, cost in costs.items():
            for buy in options:
                left = fuel + buy - leg
                if fuel + buy <= capacity and left >= 0:
                    total = cost + buy * price if buy else cost
                    reached[left] = min(reached.get(left, total), total)
        if not reached:
            return None
        costs = reached
    return min(costs.values())


prices = st.integers(100, 500).map(lambda cents: Decimal(cents) / 100)


@st.composite
def trips(draw):
    """Short trips with stations along them, often empty-tank, often feasible."""
    distance = draw(st.integers(0, 30))
    capacity = draw(st.integers(1, 12))
    stations = draw(st.lists(st.tuples(st.integers(0, distance), prices), max_size=8))
    return {
        "stations": stations,
        "distance": distance,
        "capacity": capacity,
        "snap": draw(st.integers(0, 5)),
        "start_fuel": draw(st.one_of(st.just(0), st.integers(0, capacity))),
    }


@settings(max_examples=1000, deadline=None)
@given(trips())
def test_greedy_cost_equals_brute_force(trip):
    candidates = [Candidate(i, m, p) for i, (m, p) in enumerate(trip["stations"])]
    best = brute_force_cost(
        trip["stations"], trip["distance"], trip["capacity"], trip["start_fuel"], trip["snap"]
    )
    kwargs = {
        "range_miles": trip["capacity"],
        "mpg": 1,
        "start_fuel_gallons": trip["start_fuel"],
        "origin_snap_miles": trip["snap"],
    }

    try:
        plan = plan_fuel(candidates, trip["distance"], **kwargs)
    except NoFeasiblePlan:
        assert best is None
        return

    assert best is not None
    assert sum(p.gallons * p.candidate.price for p in plan.purchases) == best
    check_invariants(plan, trip["distance"], **kwargs)


@settings(max_examples=200, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.floats(0, 3000, allow_nan=False),
            st.decimals("2.50", "6.00", places=3),
        ),
        min_size=1,
        max_size=60,
    ),
    st.floats(0, 3000, allow_nan=False),
)
def test_realistic_plans_keep_fuel_within_the_tank(stations, distance):
    """Truck-scale trips (500-mile range, 10 mpg, float miles from geometry)."""
    candidates = [Candidate(i, mile, price) for i, (mile, price) in enumerate(stations)]
    try:
        plan = plan_fuel(candidates, distance)
    except NoFeasiblePlan as error:
        assert error.gap_end_mile > error.gap_start_mile
        return
    check_invariants(plan, distance)
