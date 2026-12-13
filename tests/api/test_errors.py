"""The route plan API's errors, the health check and the docs. The station
table is empty here (test_route_plan loads it).
"""

from unittest import mock

import httpx
import pytest
import respx
from django.core.exceptions import PermissionDenied
from django.db import OperationalError
from django.http import Http404

from routing.locations import LocationError
from routing.services import TripLocationError
from tests.api.helpers import CHICAGO_LA, ROUTE_URL, error_of, plan
from tests.routing.fixtures import ORS_ROUTE_URL, ORS_SEARCH_URL, OSRM

# --- Errors --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"finish": "Los Angeles, CA"}, "start"),
        ({"start": "", "finish": "Los Angeles, CA"}, "start"),
        ({**CHICAGO_LA, "finish": "x" * 201}, "finish"),
        ({**CHICAGO_LA, "start_fuel_gallons": "50.1"}, "start_fuel_gallons"),
        ({**CHICAGO_LA, "start_fuel_gallons": "-1"}, "start_fuel_gallons"),
        ({**CHICAGO_LA, "max_detour_miles": "25.5"}, "max_detour_miles"),
        ({**CHICAGO_LA, "max_detour_miles": "0"}, "max_detour_miles"),
        ({**CHICAGO_LA, "max_detour_miles": "five"}, "max_detour_miles"),
    ],
)
def test_bad_input_is_a_validation_error(api, body, field):
    response = api.post(ROUTE_URL, body, format="json")

    assert response.status_code == 400
    error = error_of(response)
    assert error["code"] == "validation_error"
    assert list(error["details"]) == [field]


def test_bad_coordinates_are_a_validation_error(api):
    response = plan(api, start="91,0")

    assert response.status_code == 400
    assert error_of(response)["details"] == {
        "start": ["latitude must be within ±90 and longitude within ±180"]
    }


def test_the_same_start_and_finish_is_a_validation_error(api):
    response = plan(api, finish="Chicago, IL")

    assert response.status_code == 400
    assert list(error_of(response)["details"]) == ["finish"]


@pytest.mark.parametrize(
    ("start", "code"),
    [
        ("Toronto, ON", "location_outside_usa"),
        ("21.3069,-157.8583", "location_outside_usa"),  # Honolulu
        ("Springfield, ZZ", "location_not_found"),
    ],
)
@pytest.mark.usefixtures("no_geocoder_match")
@respx.mock
def test_a_place_outside_the_usa_or_unknown_is_unprocessable(api, start, code):
    response = plan(api, start=start)

    assert response.status_code == 422
    error = error_of(response)
    assert error["code"] == code
    assert error["details"] == {"field": "start"}


@pytest.mark.parametrize("ors_code", [2009, 2010])
@respx.mock
def test_no_road_route_is_unprocessable(api, ors_code):
    error = {"error": {"code": ors_code, "message": "Route could not be found"}}
    respx.post(ORS_ROUTE_URL).mock(return_value=httpx.Response(404, json=error))

    response = plan(api)

    assert response.status_code == 422
    assert error_of(response)["code"] == "no_route_found"


@respx.mock
def test_no_station_near_the_start_is_unprocessable(api, make_station, ors_route):
    ors_route("dallas_houston")
    make_station(1, -95.9, 31.0)  # on the way, but 120 miles out of Dallas

    response = plan(api, start="Dallas, TX", finish="Houston, TX")

    assert response.status_code == 422
    error = error_of(response)
    assert error["code"] == "no_feasible_fuel_plan"
    assert error["details"]["reason"] == "no_station_near_origin"
    assert error["details"]["gap_start_mile"] == 0
    assert error["details"]["gap_end_mile"] > 100


@respx.mock
def test_providers_failing_is_a_bad_gateway(api):
    respx.post(ORS_ROUTE_URL).mock(return_value=httpx.Response(500))
    respx.get(url__startswith=OSRM).mock(return_value=httpx.Response(500))

    response = plan(api)

    assert response.status_code == 502
    error = error_of(response)
    assert error["code"] == "routing_provider_error"
    assert "500" not in error["message"]  # no provider internals


@respx.mock
def test_providers_timing_out_is_a_gateway_timeout(api):
    respx.post(ORS_ROUTE_URL).mock(side_effect=httpx.ReadTimeout("slow"))
    respx.get(url__startswith=OSRM).mock(side_effect=httpx.ReadTimeout("slow"))

    response = plan(api)

    assert response.status_code == 504
    assert error_of(response)["code"] == "routing_provider_timeout"


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        (httpx.Response(500), 502, "geocoding_provider_error"),
        (httpx.ReadTimeout("slow"), 504, "geocoding_provider_timeout"),
    ],
)
@respx.mock
def test_the_geocoder_failing_is_not_a_routing_failure(api, failure, status, code):
    search = respx.get(ORS_SEARCH_URL)
    if isinstance(failure, Exception):
        search.mock(side_effect=failure)
    else:
        search.mock(return_value=failure)
    routing = respx.post(ORS_ROUTE_URL)

    response = plan(api, start="1600 Pennsylvania Ave, Washington DC")

    assert response.status_code == status
    assert error_of(response)["code"] == code
    assert not routing.called


def test_a_new_kind_of_location_error_is_still_a_json_422(api):
    class LocationAmbiguous(LocationError):
        pass

    error = TripLocationError("start", LocationAmbiguous("which Springfield?"))
    with mock.patch("routing.views.plan_trip", side_effect=error):
        response = plan(api)

    assert response.status_code == 422
    assert error_of(response) == {
        "code": "location_not_usable",
        "message": "which Springfield?",
        "details": {"field": "start"},
    }


@pytest.mark.parametrize(
    ("raised", "status", "code"),
    [(Http404("no such thing"), 404, "not_found"), (PermissionDenied(), 403, "permission_denied")],
)
def test_djangos_own_errors_get_a_code(api, raised, status, code):
    with mock.patch("routing.views.plan_trip", side_effect=raised):
        response = plan(api)

    assert response.status_code == status
    assert error_of(response)["code"] == code


def test_an_unexpected_failure_is_a_json_500(api):
    with mock.patch("routing.views.plan_trip", side_effect=RuntimeError("boom")):
        response = plan(api)

    assert response.status_code == 500
    assert error_of(response) == {
        "code": "internal_error",
        "message": "Something went wrong on our side.",
        "details": {},
    }


def test_the_database_being_down_is_service_unavailable(api):
    with mock.patch("routing.views.plan_trip", side_effect=OperationalError("down")):
        response = plan(api)

    assert response.status_code == 503
    assert error_of(response)["code"] == "database_unavailable"


def test_only_post_is_allowed(api):
    response = api.get(ROUTE_URL)

    assert response.status_code == 405
    assert error_of(response)["code"] == "method_not_allowed"
    assert response["Allow"] == "POST, OPTIONS"


def test_malformed_json_is_a_parse_error(api):
    response = api.post(ROUTE_URL, "{bad", content_type="application/json")

    assert response.status_code == 400
    assert error_of(response)["code"] == "parse_error"


# --- Health and docs -------------------------------------------------------------


def test_health_without_stations_is_unavailable(api, db):
    response = api.get("/api/v1/health/")

    assert response.status_code == 503
    assert error_of(response)["code"] == "no_stations"


def test_the_openapi_schema_and_docs_are_served(api):
    schema = api.get("/api/schema/")
    docs = api.get("/api/docs/")

    assert schema.status_code == 200
    assert b"/api/v1/route/" in schema.content
    assert docs.status_code == 200
    assert b"swagger-ui" in docs.content


def test_the_schema_asks_for_no_authentication(api):
    # A public API: Swagger UI shows no Authorize button and no locks.
    schema = api.get("/api/schema/", {"format": "json"}).json()

    assert "securitySchemes" not in schema.get("components", {})
    methods = {"get", "put", "post", "delete", "patch", "options", "head", "trace"}
    operations = [op for path in schema["paths"].values() for m, op in path.items() if m in methods]
    assert operations
    assert all(op.get("security", [{}]) == [{}] for op in operations)  # [{}]: none needed
