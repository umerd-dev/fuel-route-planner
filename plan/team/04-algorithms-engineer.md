# Algorithms / Optimisation Engineer: Fuel Stop Optimiser

**Owner role:** Algorithms Engineer
**Depends on:** Geospatial (stations with mile markers), Product Owner (A3–A7)
**Revision 2:** no change to the algorithm. The optimiser only receives `Candidate` objects and doesn't care whether they came from PostGIS or memory, so the move to PostGIS doesn't affect it. Its tests stay pure Python and don't need a database.

## 1. Problem

The inputs are:
- route length `D` miles;
- stations `s_1..s_n` with positions `x_i` (mile markers, sorted) and prices `p_i`;
- tank capacity `C = 500 / 10 = 50 gallons`, `mpg = 10`, so the range is `R = 500 mi`;
- starting fuel `f0` (0 by default).

We want to choose how many gallons `g_i ≥ 0` to buy at each station to **minimise Σ p_i·g_i**, such that:
- the fuel level never goes below 0;
- the fuel level never goes above C;
- the truck reaches mile D.

This is the classic fixed-route **gas station problem**. Because cost grows linearly with gallons and the route is fixed, a greedy algorithm gives the true optimum.

## 2. Algorithm: "go to the next cheaper station"

Add a virtual **destination node** at `x = D` with price `0`, so it always counts as cheaper. Then, at the current station `i` with fuel `f`:

```
reach = x_i + R
j = the first station after i with x_j ≤ reach and p_j < p_i      # destination counts
if j exists:
    buy max(0, (x_j - x_i)/mpg - f)    # just enough to reach the cheaper station
    drive to j
else:
    k = the cheapest station in (x_i, reach]
    if no k: raise NoFeasiblePlan(gap_start=x_i, gap_end=next station or D)
    buy C - f                          # fill up: this is the cheapest fuel within reach
    drive to k
```

**Why it's optimal (exchange argument):** if there's a cheaper station within reach, any gallon bought here beyond what you need to get there could have been bought more cheaply there. If there isn't one, every gallon you'll need over the next R miles costs at least `p_i`, so filling up here is never worse.

**Start conditions (decision A3):**
- If `f0 = 0`, stations with `x ≤ 25 mi` are snapped to mile 0, and the trip starts at the **cheapest** of them. If there are none, return `NoFeasiblePlan(reason="no_station_near_origin")`.
- If `f0 > 0`, start at a virtual origin node with price `+∞` (so it never buys) and fuel `f0`. The same rule then applies, with reach limited by `f0`.

Stops where the truck buys **0 gallons** are left out of the output.

**Complexity:** O(n) using a monotonic stack to precompute "next cheaper station", and O(n log n) for the cheapest-in-window step using a sparse table. With n ≈ 50–400 stations near a route, a simple O(n²) scan takes under 1 ms, so **we ship the simple version** and leave a comment on how it scales.

## 3. Numbers

- Positions and fuel are floats, with `EPS = 1e-6` for comparisons at the boundary. Exactly 500.0 miles counts as reachable.
- Prices, gallons and cost are `Decimal`. Cost per stop is `price × gallons`, and **only the final values** are rounded to cents (ROUND_HALF_UP). The total is the sum of the unrounded stop costs, rounded once at the end.
- Ties: when stations are equally cheap, prefer the one further along the route (fewer stops). When positions are equal, prefer the lower price.

## 4. Interface (pure Python, no Django)

```python
@dataclass(frozen=True)
class Candidate:  opis_id: int; mile: float; price: Decimal; ...
@dataclass(frozen=True)
class Purchase:   candidate: Candidate; gallons: Decimal; cost: Decimal; fuel_on_arrival: Decimal
@dataclass(frozen=True)
class FuelPlan:   purchases: list[Purchase]; total_gallons: Decimal; total_cost: Decimal

def plan_fuel(candidates, distance_miles, *, range_miles=500, mpg=10,
              start_fuel_gallons=0, origin_snap_miles=25) -> FuelPlan
```

## 5. Edge cases

- Start and finish are the same place (distance about 0): with `f0 = 0`, buy 0 gallons and return no stops and a $0 cost.
- `D < R` with `f0` large enough to finish: no stops, $0.
- A gap longer than R between stations: the error says exactly where (`gap_start_mile`, `gap_end_mile`).
- Several stations at the same mile: deduplicate by keeping the lowest price.
- The last station is within R of the destination: buy only enough to arrive with an empty tank.

## 6. Checking it's correct

- A **brute-force DP** used only in tests: integer positions, whole gallons, at most 8 stations. Hypothesis generates random instances and asserts `greedy_cost == dp_cost`.
- Invariant checks on every plan:
  - fuel stays between 0 and C at all times;
  - total gallons equals `(D − f0·mpg)/mpg`, floored at 0;
  - no two consecutive stops are more than R apart.

## 7. My tasks

1. `optimizer.py` and its dataclasses.
2. Unit tests, the property test against the DP, and the invariant checker.
3. A short ADR, `docs/adr/0003-fuel-optimizer.md`, with the proof sketch.
