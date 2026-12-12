"""The route plan API, end to end: real PostGIS with all 6,626 stations,
recorded provider answers (respx).
"""

from decimal import Decimal
from itertools import pairwise

import httpx
import pytest
import respx

from tests.api.helpers import MPG, TANK_GALLONS, plan
from tests.routing.fixtures import ORS_ROUTE_URL, recorded

pytestmark = pytest.mark.usefixtures("station_dataset", "db")


# --- A plan ----------------------------------------------------------------------


@respx.mock
def test_chicago_to_los_angeles(api, ors_route):
    ors_route()

    response = plan(api)

    assert response.status_code == 200
    body = response.json()
    assert body["start"] == {
        "query": "Chicago, IL",
        "label": "Chicago, IL",
        "lat": pytest.approx(41.84, abs=0.01),
        "lng": pytest.approx(-87.68, abs=0.01),
        "source": "gazetteer",
    }
    assert body["finish"]["label"] == "Los Angeles, CA"
    assert body["distance_miles"] == pytest.approx(2015.7, abs=0.1)
    assert body["routing_provider"] == "OpenRouteService"
    assert body["routing_profile"] == "driving-hgv"
    assert body["vehicle"] == {"range_miles": 500, "mpg": 10, "tank_gallons": "50.0"}
    assert len(body["fuel_stops"]) >= 4
    assert body["total_fuel_cost"] == "613.57"


@respx.mock
def test_the_plan_adds_up(api, ors_route):
    ors_route()

    body = plan(api).json()

    stops = body["fuel_stops"]
    gallons = [Decimal(stop["gallons"]) for stop in stops]
    costs = [Decimal(stop["cost"]) for stop in stops]
    assert Decimal(body["total_gallons"]) == pytest.approx(sum(gallons), abs=Decimal("0.002"))
    # Costs are rounded per stop; the total is rounded once.
    assert Decimal(body["total_fuel_cost"]) == pytest.approx(
        sum(costs), abs=Decimal("0.005") * len(costs)
    )
    for stop in stops:
        assert Decimal(stop["cost"]) == pytest.approx(
            Decimal(stop["gallons"]) * Decimal(stop["price_per_gallon"]), abs=Decimal("0.01")
        )
    # Money and gallons are decimal strings, to the cent and the thousandth.
    assert all(len(stop["cost"].split(".")[1]) == 2 for stop in stops)
    assert all(len(stop["gallons"].split(".")[1]) == 3 for stop in stops)


@respx.mock
def test_the_truck_never_runs_dry(api, ors_route):
    ors_route()

    body = plan(api).json()

    stops = body["fuel_stops"]
    miles = [stop["mile_marker"] for stop in stops]
    assert miles == sorted(miles)
    assert stops[0]["fuel_on_arrival_gallons"] == "0.000"  # the tank starts empty
    assert stops[0]["mile_marker"] <= 25  # at a station near the start
    for here, there in pairwise(stops):
        tank = Decimal(here["fuel_on_arrival_gallons"]) + Decimal(here["gallons"])
        assert tank <= TANK_GALLONS
        used = Decimal(str(there["mile_marker"] - here["mile_marker"])) / MPG
        assert Decimal(there["fuel_on_arrival_gallons"]) == pytest.approx(
            tank - used, abs=Decimal("0.002")
        )
    last = stops[-1]
    tank = Decimal(last["fuel_on_arrival_gallons"]) + Decimal(last["gallons"])
    left = Decimal(str(body["distance_miles"] - last["mile_marker"])) / MPG
    assert tank == pytest.approx(left, abs=Decimal("0.01"))  # arrives empty


@respx.mock
def test_every_stop_is_a_real_station_near_the_route(api, ors_route):
    ors_route()

    stops = plan(api).json()["fuel_stops"]

    assert all(0 <= stop["off_route_miles"] <= 5 for stop in stops)
    assert all(stop["name"] and stop["state"] for stop in stops)
    assert len({stop["opis_id"] for stop in stops}) == len(stops)


@respx.mock
def test_fuel_in_the_tank_at_the_start(api, ors_route):
    ors_route()

    body = plan(api, start_fuel_gallons="50").json()

    first = body["fuel_stops"][0]
    expected = TANK_GALLONS - Decimal(str(first["mile_marker"])) / MPG
    on_arrival = Decimal(first["fuel_on_arrival_gallons"])
    assert on_arrival == pytest.approx(expected, abs=Decimal("0.002"))
    assert on_arrival > 0
    assert "starts with 50 gallons" in " ".join(body["meta"]["assumptions"])


@respx.mock
def test_a_wider_detour_considers_more_stations(api, ors_route):
    ors_route()

    narrow = plan(api, max_detour_miles="2").json()["meta"]["stations_considered"]
    wide = plan(api, max_detour_miles="10").json()["meta"]["stations_considered"]

    assert 0 < narrow < wide


@respx.mock
def test_the_geojson_has_the_route_the_ends_and_the_stops(api, ors_route):
    ors_route()

    body = plan(api).json()

    features = body["geojson"]["features"]
    assert body["geojson"]["type"] == "FeatureCollection"
    route, start, finish, *stops = features
    assert route["geometry"]["type"] == "LineString"
    assert 1000 < len(route["geometry"]["coordinates"]) < 5000  # simplified
    assert route["geometry"]["coordinates"][0] == pytest.approx([-87.62977, 41.8781], abs=1e-5)
    assert (start["properties"]["kind"], finish["properties"]["kind"]) == ("start", "finish")
    assert [stop["properties"]["sequence"] for stop in stops] == list(
        range(1, len(body["fuel_stops"]) + 1)
    )
    assert stops[0]["geometry"]["coordinates"] == [
        body["fuel_stops"][0]["lng"],
        body["fuel_stops"][0]["lat"],
    ]


@respx.mock
def test_meta_reports_calls_timings_and_assumptions(api, ors_route):
    ors_route()

    meta = plan(api).json()["meta"]

    assert meta["routing_api_calls"] == 1
    assert meta["geocoding_api_calls"] == 0  # both places are in the gazetteer
    assert meta["route_cache_hit"] is False
    assert meta["stations_considered"] > 100
    assert set(meta["timings_ms"]) == {"locations", "routing", "stations", "optimizer", "total"}
    assert all(ms >= 0 for ms in meta["timings_ms"].values())
    assert "tank starts empty" in " ".join(meta["assumptions"])


@pytest.mark.usefixtures("ors_down")
@respx.mock
def test_osrm_answers_when_ors_fails(api):
    response = plan(api)

    assert response.status_code == 200
    body = response.json()
    assert (body["routing_provider"], body["routing_profile"]) == ("OSRM", "driving")
    assert body["meta"]["routing_api_calls"] == 2


@respx.mock
def test_a_full_tank_for_a_short_trip_buys_nothing(api, ors_route):
    ors_route("dallas_houston")

    body = plan(api, start="Dallas, TX", finish="Houston, TX", start_fuel_gallons="50").json()

    assert body["fuel_stops"] == []
    assert body["total_fuel_cost"] == "0.00"
    assert "with any stop, the truck arrives" in " ".join(body["meta"]["assumptions"])


@pytest.mark.usefixtures("geocoder")
@respx.mock
def test_an_address_is_geocoded(api):
    respx.post(ORS_ROUTE_URL).mock(
        return_value=httpx.Response(200, json=recorded("routes", "ors", "new_york_miami"))
    )

    response = plan(api, start="1600 Pennsylvania Ave, Washington DC", finish="Miami, FL")

    assert response.status_code == 200
    body = response.json()
    assert body["start"]["source"] == "geocoder"
    assert body["meta"]["geocoding_api_calls"] == 1


def test_health_reports_the_stations_and_no_versions(api):
    response = api.get("/api/v1/health/")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "stations": 6626}
