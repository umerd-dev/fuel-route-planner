from decimal import Decimal

import pytest

from routing.optimizer import (
    GAP_EXCEEDS_RANGE,
    NO_STATION_NEAR_ORIGIN,
    Candidate,
    NoFeasiblePlan,
    plan_fuel,
)
from tests.routing.plans import check_invariants


def station(opis_id, mile, price):
    return Candidate(opis_id, mile, Decimal(price))


def stops(plan):
    """(opis_id, gallons, cost) per purchase, as plain strings for readable asserts."""
    return [(p.candidate.opis_id, str(p.gallons), str(p.cost)) for p in plan.purchases]


def ids(plan):
    return [p.candidate.opis_id for p in plan.purchases]


def test_buys_just_enough_to_reach_a_cheaper_station():
    stations = [station(1, 0, "3.00"), station(2, 200, "2.50")]

    plan = plan_fuel(stations, 400)

    assert stops(plan) == [(1, "20", "60.00"), (2, "20", "50.00")]
    assert plan.total_cost == Decimal("110.00")
    check_invariants(plan, 400)


def test_fills_up_when_nothing_cheaper_is_within_range():
    stations = [station(1, 0, "2.00"), station(2, 300, "3.00")]

    plan = plan_fuel(stations, 700)

    # Full tank at the cheap station, then only what the last 400 miles need.
    assert stops(plan) == [(1, "50", "100.00"), (2, "20", "60.00")]
    assert plan.purchases[1].fuel_on_arrival == 20
    check_invariants(plan, 700)


def test_exactly_one_range_away_is_reachable():
    plan = plan_fuel([station(1, 0, "3.00")], 500)

    assert stops(plan) == [(1, "50", "150.00")]


def test_skips_a_station_it_does_not_need():
    stations = [station(1, 0, "3.00"), station(2, 100, "3.50"), station(3, 200, "2.00")]

    plan = plan_fuel(stations, 400)

    assert ids(plan) == [1, 3]


def test_equal_prices_prefer_the_station_further_along():
    stations = [station(1, 0, "3.00"), station(2, 100, "3.00"), station(3, 400, "3.00")]

    plan = plan_fuel(stations, 800)

    assert stops(plan) == [(1, "50", "150.00"), (3, "30", "90.00")]


def test_same_mile_keeps_the_cheaper_station():
    stations = [station(1, 0, "3.00"), station(2, 0, "2.80")]

    plan = plan_fuel(stations, 100)

    assert stops(plan) == [(2, "10", "28.00")]


def test_stations_at_or_past_the_destination_are_ignored():
    stations = [station(1, 0, "3.00"), station(2, 100, "1.00"), station(3, 150, "1.00")]

    plan = plan_fuel(stations, 100)

    assert stops(plan) == [(1, "10", "30.00")]


def test_float_miles_are_exact():
    # Route geometry gives float miles; 100.1 is not exact in binary.
    cheaper = Candidate(2, 100.1, Decimal("2.00"))

    plan = plan_fuel([Candidate(1, 0.0, Decimal("3.00")), cheaper], 200.2)

    assert cheaper.mile == Decimal("100.1")  # not 100.09999999999999431...
    assert stops(plan) == [(1, "10.01", "30.03"), (2, "10.01", "20.02")]


def test_stop_costs_round_half_up_and_the_total_is_rounded_once():
    stations = [station(1, 0, "2.005"), station(2, 10, "1.005")]

    plan = plan_fuel(stations, 20, origin_snap_miles=0)

    assert stops(plan) == [(1, "1", "2.01"), (2, "1", "1.01")]
    assert plan.total_cost == Decimal("3.01")  # 3.010, not 2.01 + 1.01


def test_zero_distance_costs_nothing():
    plan = plan_fuel([], 0)

    assert (plan.purchases, plan.total_gallons, plan.total_cost) == ((), 0, 0)


class TestEmptyTankStart:
    def test_starts_at_the_cheapest_station_near_the_origin(self):
        stations = [station(1, 10, "3.50"), station(2, 20, "3.00"), station(3, 26, "1.00")]

        plan = plan_fuel(stations, 100)

        # Stations within 25 miles can start the trip; mile 26 cannot. The
        # trip starts at mile 20 itself: no fuel is bought for miles behind it.
        assert stops(plan) == [(2, "0.6", "1.80"), (3, "7.4", "7.40")]
        check_invariants(plan, 100)

    def test_ranges_are_measured_from_where_the_start_station_is(self):
        stations = [station(1, 25, "3.00"), station(2, 510, "3.00")]

        plan = plan_fuel(stations, 900)  # 485 miles between the stations

        assert stops(plan) == [(1, "50", "150.00"), (2, "37.5", "112.50")]

    def test_a_station_near_the_origin_but_past_a_short_trip_is_not_used(self):
        with pytest.raises(NoFeasiblePlan) as error:
            plan_fuel([station(1, 20, "3.00")], 10)

        assert error.value.reason == NO_STATION_NEAR_ORIGIN

    def test_no_station_near_the_origin_is_an_error(self):
        with pytest.raises(NoFeasiblePlan) as error:
            plan_fuel([station(1, 30, "3.00")], 100)

        assert error.value.reason == NO_STATION_NEAR_ORIGIN
        assert (error.value.gap_start_mile, error.value.gap_end_mile) == (0, 30)

    def test_snap_distance_is_configurable(self):
        plan = plan_fuel([station(1, 30, "3.00")], 100, origin_snap_miles=30)

        assert stops(plan) == [(1, "7", "21.00")]  # the 70 miles from mile 30


class TestStartingFuel:
    def test_uses_the_fuel_in_the_tank_first(self):
        stations = [station(1, 100, "3.00"), station(2, 150, "2.00")]

        plan = plan_fuel(stations, 300, start_fuel_gallons=20)

        # Drives past the dearer station on what is in the tank.
        assert stops(plan) == [(2, "10", "20.00")]
        assert plan.purchases[0].fuel_on_arrival == 5
        check_invariants(plan, 300, start_fuel_gallons=20)

    def test_enough_fuel_needs_no_stops(self):
        plan = plan_fuel([station(1, 100, "3.00")], 300, start_fuel_gallons=50)

        assert (plan.purchases, plan.total_cost) == ((), 0)

    def test_stations_near_the_origin_are_not_snapped(self):
        stations = [station(1, 10, "3.00"), station(2, 20, "2.00")]

        plan = plan_fuel(stations, 100, start_fuel_gallons=2)

        # The dearer station at mile 10 is passed on what is in the tank.
        assert stops(plan) == [(2, "8", "16.00")]

    def test_too_little_fuel_to_reach_a_station_is_an_error(self):
        with pytest.raises(NoFeasiblePlan) as error:
            plan_fuel([station(1, 100, "3.00")], 300, start_fuel_gallons=5)

        assert error.value.reason == GAP_EXCEEDS_RANGE
        assert (error.value.gap_start_mile, error.value.gap_end_mile) == (0, 100)


class TestGaps:
    def test_stations_further_apart_than_the_range(self):
        stations = [station(1, 0, "3.00"), station(2, 600, "3.00")]

        with pytest.raises(NoFeasiblePlan) as error:
            plan_fuel(stations, 900)

        assert error.value.reason == GAP_EXCEEDS_RANGE
        assert (error.value.gap_start_mile, error.value.gap_end_mile) == (0, 600)
        assert "between mile 0 and 600" in str(error.value)

    def test_last_station_too_far_from_the_destination(self):
        stations = [station(1, 0, "3.00"), station(2, 300, "3.00")]

        with pytest.raises(NoFeasiblePlan) as error:
            plan_fuel(stations, 801)

        assert (error.value.gap_start_mile, error.value.gap_end_mile) == (300, 801)


@pytest.mark.parametrize(
    ("kwargs", "problem"),
    [
        ({"distance_miles": -1}, "distance and snap must be >= 0"),
        ({"distance_miles": 10, "mpg": 0}, "range and mpg > 0"),
        ({"distance_miles": 10, "start_fuel_gallons": 51}, "between 0 and 50"),
        ({"distance_miles": 10, "start_fuel_gallons": -1}, "between 0 and 50"),
        ({"distance_miles": float("nan")}, "finite"),
        ({"distance_miles": float("inf")}, "finite"),
        ({"distance_miles": 10, "origin_snap_miles": -1}, "snap must be >= 0"),
    ],
)
def test_rejects_invalid_arguments(kwargs, problem):
    with pytest.raises(ValueError, match=problem):
        plan_fuel([station(1, 0, "3.00")], **kwargs)


@pytest.mark.parametrize(("mile", "price"), [(0, "0"), (0, "-1"), (float("nan"), "3"), (0, "NaN")])
def test_candidates_need_a_finite_mile_and_a_positive_price(mile, price):
    with pytest.raises(ValueError, match="station 1: need a finite mile and a positive price"):
        Candidate(1, mile, Decimal(price))


def test_tank_levels_stay_exact_when_mpg_does_not_divide_the_miles():
    stations = [station(1, 0, "3.00"), station(2, 100, "2.00"), station(3, 350, "4.00")]

    plan = plan_fuel(stations, 700, mpg=3)

    # Arrivals are exactly empty (not 1E-26 either side) and 250 miles' worth.
    assert [p.fuel_on_arrival for p in plan.purchases] == [0, 0, Decimal(250) / 3]
    check_invariants(plan, 700, mpg=3)
