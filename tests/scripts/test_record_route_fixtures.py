import json

import httpx
import pytest
import respx

from scripts import record_route_fixtures as recorder
from tests.routing.fixtures import ORS, ORS_GEOCODE, ORS_ROUTE_URL, ORS_SEARCH_URL, OSRM

OSRM_DALLAS_HOUSTON = f"{OSRM}/route/v1/driving/-96.797,32.7767;-95.3698,29.7604"
OSRM_OK = {
    "code": "Ok",
    "routes": [
        {"geometry": {"coordinates": [[-96.8, 32.8], [-95.4, 29.8]]}, "distance": 1, "duration": 1}
    ],
}
ORS_OK = {
    "features": [
        {
            "geometry": {"coordinates": [[-96.8, 32.8], [-95.4, 29.8]]},
            "properties": {"summary": {"distance": 1, "duration": 1}},
        }
    ]
}


@pytest.fixture(autouse=True)
def endpoints(settings):
    settings.ORS_BASE_URL, settings.ORS_GEOCODE_URL = ORS, ORS_GEOCODE
    settings.OSRM_BASE_URL, settings.ORS_API_KEY = OSRM, ""
    return settings


def run(tmp_path, provider, scenario="dallas_houston"):
    return recorder.main(
        ["--provider", provider, "--scenario", scenario, "--output", str(tmp_path)]
    )


@respx.mock
def test_records_what_the_osrm_client_requests(tmp_path):
    route = respx.get(OSRM_DALLAS_HOUSTON).mock(return_value=httpx.Response(200, json=OSRM_OK))

    assert run(tmp_path, "osrm") == 0

    params = route.calls.last.request.url.params
    assert dict(params) == {"overview": "full", "geometries": "geojson", "steps": "false"}
    saved = tmp_path / "routes" / "osrm" / "dallas_houston.json"
    assert json.loads(saved.read_text()) == OSRM_OK


@respx.mock
def test_records_ors_truck_routes_with_the_key_in_a_header(tmp_path, endpoints):
    endpoints.ORS_API_KEY = "secret-key"
    route = respx.post(ORS_ROUTE_URL).mock(return_value=httpx.Response(200, json=ORS_OK))

    assert run(tmp_path, "ors") == 0

    request = route.calls.last.request
    assert request.headers["Authorization"] == "secret-key"
    assert json.loads(request.content) == {
        "coordinates": [[-96.797, 32.7767], [-95.3698, 29.7604]],
        "instructions": False,
    }
    assert (tmp_path / "routes" / "ors" / "dallas_houston.json").exists()


@respx.mock
def test_records_geocoding_answers(tmp_path, endpoints):
    endpoints.ORS_API_KEY = "secret-key"
    search = respx.get(ORS_SEARCH_URL).mock(return_value=httpx.Response(200, json={"features": []}))

    assert run(tmp_path, "ors-geocode", "no_match") == 0

    assert search.calls.last.request.url.params["text"] == "qwxzv plorkt"
    saved = tmp_path / "geocoding" / "ors" / "no_match.json"
    assert json.loads(saved.read_text()) == {"features": []}


def test_ors_is_skipped_without_a_key(tmp_path, capsys):
    assert run(tmp_path, "ors") == 1

    assert "ors: skipped (no ORS_API_KEY)" in capsys.readouterr().err
    assert not (tmp_path / "routes" / "ors").exists()


@respx.mock
def test_recording_all_fails_when_ors_is_skipped(tmp_path):
    respx.get(OSRM_DALLAS_HOUSTON).mock(return_value=httpx.Response(200, json=OSRM_OK))

    assert run(tmp_path, "all") == 1
    assert (tmp_path / "routes" / "osrm" / "dallas_houston.json").exists()
    assert not (tmp_path / "routes" / "ors").exists()


def test_a_scenario_the_provider_does_not_have_is_explained(tmp_path, capsys):
    # "no_match" is a geocoding scenario: the OSRM recorder has nothing to do.
    assert run(tmp_path, "osrm", "no_match") == 1

    assert (
        "osrm: no scenario given is one of its own (chicago_los_angeles" in capsys.readouterr().err
    )


@respx.mock
def test_refuses_to_save_a_response_containing_the_key(tmp_path, endpoints):
    endpoints.ORS_API_KEY = "secret-key"
    respx.get(OSRM_DALLAS_HOUSTON).mock(
        return_value=httpx.Response(200, json={**OSRM_OK, "echo": "secret-key"})
    )

    with pytest.raises(RuntimeError, match="API key appears in the response"):
        run(tmp_path, "osrm")
    assert not (tmp_path / "routes" / "osrm" / "dallas_houston.json").exists()
