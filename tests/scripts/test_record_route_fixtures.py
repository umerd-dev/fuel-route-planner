import json

import httpx
import pytest
import respx

from scripts import record_route_fixtures as recorder

ORS = "https://ors.test/openrouteservice"
OSRM = "https://osrm.test"


@pytest.fixture(autouse=True)
def endpoints(settings):
    settings.ORS_BASE_URL, settings.OSRM_BASE_URL, settings.ORS_API_KEY = ORS, OSRM, ""
    return settings


def run(tmp_path, provider):
    return recorder.main(
        ["--provider", provider, "--scenario", "dallas_houston", "--output", str(tmp_path)]
    )


@respx.mock
def test_records_osrm_as_the_client_requests_it(tmp_path):
    route = respx.get(f"{OSRM}/route/v1/driving/-96.797,32.7767;-95.3698,29.7604").mock(
        return_value=httpx.Response(200, json={"code": "Ok"})
    )

    assert run(tmp_path, "osrm") == 0

    params = route.calls.last.request.url.params
    assert dict(params) == {"overview": "full", "geometries": "geojson", "steps": "false"}
    saved = tmp_path / "osrm" / "dallas_houston.json"
    assert json.loads(saved.read_text()) == {"code": "Ok"}


@respx.mock
def test_records_ors_truck_routes_with_the_key_in_a_header(tmp_path, endpoints):
    endpoints.ORS_API_KEY = "secret-key"
    route = respx.post(f"{ORS}/v2/directions/driving-hgv/geojson").mock(
        return_value=httpx.Response(200, json={"type": "FeatureCollection"})
    )

    assert run(tmp_path, "ors") == 0

    request = route.calls.last.request
    assert request.headers["Authorization"] == "secret-key"
    assert json.loads(request.content) == {
        "coordinates": [[-96.797, 32.7767], [-95.3698, 29.7604]],
        "instructions": False,
    }
    assert (tmp_path / "ors" / "dallas_houston.json").exists()


def test_ors_is_skipped_without_a_key(tmp_path, capsys):
    assert run(tmp_path, "ors") == 1

    assert "ors: skipped (no ORS_API_KEY)" in capsys.readouterr().err
    assert not (tmp_path / "ors").exists()


@respx.mock
def test_recording_all_fails_when_ors_is_skipped(tmp_path):
    respx.get(f"{OSRM}/route/v1/driving/-96.797,32.7767;-95.3698,29.7604").mock(
        return_value=httpx.Response(200, json={"code": "Ok"})
    )

    assert run(tmp_path, "all") == 1
    assert (tmp_path / "osrm" / "dallas_houston.json").exists()
    assert not (tmp_path / "ors").exists()


@respx.mock
def test_refuses_to_save_a_response_containing_the_key(tmp_path, endpoints):
    endpoints.ORS_API_KEY = "secret-key"
    respx.get(f"{OSRM}/route/v1/driving/-96.797,32.7767;-95.3698,29.7604").mock(
        return_value=httpx.Response(200, json={"echo": "secret-key"})
    )

    with pytest.raises(RuntimeError, match="API key appears in the response"):
        run(tmp_path, "osrm")
    assert not (tmp_path / "osrm" / "dallas_houston.json").exists()
