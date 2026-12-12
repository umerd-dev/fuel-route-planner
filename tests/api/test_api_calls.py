"""The external call budget: one routing call per request, none when the
same trip is asked again. Calls are counted at the HTTP layer (respx), and
any request nothing answers fails the test.
"""

import httpx
import pytest
import respx

from tests.api.helpers import plan
from tests.routing.fixtures import ORS_ROUTE_URL, recorded

ADDRESS = "1600 Pennsylvania Ave, Washington DC"

pytestmark = pytest.mark.usefixtures("station_dataset", "db")


@pytest.fixture
def ors(ors_route):
    return ors_route()


@respx.mock
def test_a_plan_makes_one_routing_call(api, ors):
    meta = plan(api).json()["meta"]

    assert ors.call_count == 1
    assert meta["routing_api_calls"] == 1
    assert meta["geocoding_api_calls"] == 0


@respx.mock
def test_the_same_trip_again_makes_no_call(api, ors):
    first = plan(api).json()
    again = plan(api).json()

    assert ors.call_count == 1
    assert (again["meta"]["routing_api_calls"], again["meta"]["route_cache_hit"]) == (0, True)
    assert again["fuel_stops"] == first["fuel_stops"]
    assert again["total_fuel_cost"] == first["total_fuel_cost"]


@respx.mock
def test_the_same_places_by_other_names_make_no_call(api, ors):
    first = plan(api).json()
    start = f"{first['start']['lat']},{first['start']['lng']}"
    finish = f"{first['finish']['lat']},{first['finish']['lng']}"

    again = plan(api, start=start, finish=finish).json()

    assert ors.call_count == 1
    assert again["meta"]["routing_api_calls"] == 0
    assert again["start"]["source"] == "coordinates"


@respx.mock
def test_an_address_costs_one_geocoding_call_once(api, geocoder):
    respx.post(ORS_ROUTE_URL).mock(
        return_value=httpx.Response(200, json=recorded("routes", "ors", "new_york_miami"))
    )

    first = plan(api, start=ADDRESS, finish="Miami, FL").json()["meta"]
    again = plan(api, start=ADDRESS, finish="Miami, FL").json()["meta"]

    assert geocoder.call_count == 1
    assert (first["geocoding_api_calls"], again["geocoding_api_calls"]) == (1, 0)


@respx.mock
def test_when_ors_fails_osrm_is_called_once(api, ors_down):
    ors, osrm = ors_down

    meta = plan(api).json()["meta"]

    assert (ors.call_count, osrm.call_count) == (1, 1)
    assert meta["routing_api_calls"] == 2
