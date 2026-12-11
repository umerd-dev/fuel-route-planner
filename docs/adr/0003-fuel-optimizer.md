# ADR 0003: Fuel optimizer: next-cheaper greedy

- **Status:** accepted
- **Date:** 2026-12-11
- **Code:** `routing/optimizer.py`, tests in `tests/routing/`

## Context

Given a route of `D` miles and the stations near it, we must choose where
to stop and how much to buy so that the truck (500-mile range, 10 mpg, so a
50-gallon tank) reaches the destination for the least money.

Once each station has a mile marker along the route, this is the
fixed-route *gas station problem*. The inputs are:

- positions `x_1 < … < x_n` with prices `p_i`;
- a tank capacity `C` and consumption `1/mpg` gallons per mile;
- starting fuel `f0`.

The task is to choose `g_i ≥ 0` gallons at each station to minimise
`Σ p_i·g_i`. The fuel level must stay between 0 and `C`, and the truck
must reach mile `D`.

Detours off the route are ignored: the corridor query only returns stations
within a few miles of the road.

## Decision

We use the greedy rule. A virtual destination node with price 0 is added,
so it always counts as cheaper. At the current station `i`:

1. If a station `j` with `p_j < p_i` is within reach (`x_j ≤ x_i + R`),
   take the **first** one. Buy just enough to arrive there empty, or
   nothing if the tank already holds enough, then drive to `j`.
2. Otherwise **fill the tank**, then drive to the cheapest station within
   reach. Ties go to the one further along, for fewer stops.
3. If nothing is within reach, raise `NoFeasiblePlan`, with the gap's
   start and end miles.

### Why it is optimal (sketch)

- **Rule 1:** any gallon bought at `i` beyond what's needed to reach `j`
  could instead be bought at `j`, which is cheaper and reached before the
  tank runs dry. So the optimal plan buys only that much at `i`.
- **Rule 2:** every station within reach costs at least `p_i`. Fuel bought
  later could have been bought at `i` instead, up to the tank's capacity,
  at no greater cost. So filling up is never worse. Going to the cheapest
  station in the window keeps that true for the next decision.
- **Induction** over the stops shows the plan is never worse than the
  optimum, so it is optimal.

The cost is linear in gallons and there are no fixed per-stop costs. That
is what makes this greedy exact.

### Start conditions

These follow decision A3, the empty-tank assumption.

- **`f0 = 0` (default):** the trip starts at the cheapest station within
  25 miles of the origin, since a driver fills up near where they set off.
  Ties go to the station further along. The station keeps its real mile:
  ranges are measured from it, and no fuel is bought for the miles behind
  it, which the truck has already driven. Stations behind it are ignored.
  If there is none, the error is `no_station_near_origin`.
- **`f0 > 0`:** the truck starts at mile 0 at a virtual node that sells
  nothing, and its reach is what's in the tank.

### Numbers

- Miles and prices are `Decimal`, so comparisons are exact. Floats from
  the route geometry are converted through `str()` when a `Candidate` is
  created, and exactly 500.0 miles counts as reachable.
- The tank level is tracked in miles of range rather than gallons, so it
  stays exact for any mpg. Gallons (miles ÷ mpg) are worked out only for
  what is reported.
- Non-finite numbers, negative distances and non-positive prices are
  refused with `ValueError`. The API validates its own inputs first.
- Each stop's cost is rounded to cents (half-up). The total is the
  unrounded sum, rounded once, so it can differ from the sum of the rounded
  stop costs by one cent.

### Complexity

Each step scans only the stations within reach of the current one, so a
trip costs O(n·k), where k is the number of stations in one range: at
worst O(n²). A route has at most a few hundred candidate stations, so a
plan takes a couple of milliseconds. A monotonic stack ("next cheaper
station") and a sparse table ("cheapest in window") would make it
O(n log n) if that ever mattered.

## Verification

- **Unit tests** cover each rule, ties, rounding, both start modes, gaps,
  and invalid arguments.
- **A Hypothesis property test** compares the greedy cost with an
  exhaustive search over whole-gallon purchases on random small trips, 1,000
  per run. With whole-mile positions and 1 mpg, every leg costs whole
  gallons, so the whole-gallon optimum is the true optimum and the two
  costs must be equal.
- **Invariants** are checked on every plan, including truck-scale random
  trips:
  - total gallons equal what the trip needs beyond the starting fuel:
    `max(0, (D − start)/mpg − f0)`, where `start` is the first stop's mile
    on an empty-tank trip and 0 otherwise;
  - the tank never goes below 0 or above `C`;
  - stops are in order and never more than the range apart.
- **Mutation check:** two broken variants were each caught by the property
  test. One never fills up; the other ignores price when choosing where to
  go. A third variant, which treats equal prices as cheaper, costs the
  same and only adds stops, so the unit test that checks stops catches it.

## Alternatives considered

- **Linear programming or DP over fuel levels:** also exact, but they need
  a solver or a discretised fuel axis. Both are slower and harder to
  explain than the greedy. The DP is kept as the test oracle.
- **"Cheapest station in the next 500 miles, fill up there":** simple, but
  wrong. It overbuys before cheap stretches and can't use a cheaper
  station just past a dear one.
