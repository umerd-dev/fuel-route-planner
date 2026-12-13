import json
from dataclasses import replace

import httpx
import pytest
import respx

from routing import clients
from routing.clients import (
    FallbackRoutingClient,
    NoRouteFound,
    ProviderError,
    ProviderTimeout,
    Route,
)
from routing.clients.http import TIMEOUT, build_http_client
from routing.clients.ors import OrsGeocodingClient, OrsRoutingClient
from routing.clients.osrm import OsrmRoutingClient
from stations.geocoding import Point
from tests.routing.fixtures import (
    CHICAGO,
    LOS_ANGELES,
    ORS,
    ORS_GEOCODE,
    ORS_ROUTE_URL,
    ORS_SEARCH_URL,
    OSRM,
    OSRM_CHICAGO_LA_URL,
    recorded,
)

KEY = "secret-key"


@pytest.fixture
def http():
    with build_http_client() as client:
        yield client


@pytest.fixture
def ors(http):
    return OrsRoutingClient(KEY, ORS, http)


@pytest.fixture
def osrm(http):
    return OsrmRoutingClient(OSRM, http)


@pytest.fixture
def geocoder(http):
    return OrsGeocodingClient(KEY, ORS_GEOCODE, http)


def near(point: Point, other: Point, degrees: float = 0.05) -> bool:
    return abs(point.lat - other.lat) < degrees and abs(point.lng - other.lng) < degrees


# --- OpenRouteService routing ------------------------------------------------


@respx.mock
def test_ors_route_from_a_recorded_truck_route(ors):
    body = recorded("routes", "ors", "chicago_los_angeles")
    request = respx.post(ORS_ROUTE_URL).mock(return_value=httpx.Response(200, json=body))

    route = ors.route(CHICAGO, LOS_ANGELES)

    sent = request.calls.last.request
    assert sent.headers["Authorization"] == KEY
    assert json.loads(sent.content) == {
        "coordinates": [[-87.6298, 41.8781], [-118.2437, 34.0522]],
        "instructions": False,
    }
    # The request is the one the fixture answered.
    assert json.loads(sent.content)["coordinates"] == body["metadata"]["query"]["coordinates"]
    assert route.provider == "OpenRouteService"
    assert route.profile == "driving-hgv"
    assert route.distance_miles == pytest.approx(2015.7, abs=0.1)
    assert route.duration_seconds > 0
    assert len(route.coordinates) == len(body["features"][0]["geometry"]["coordinates"])
    assert near(route.coordinates[0], CHICAGO)
    assert near(route.coordinates[-1], LOS_ANGELES)


@pytest.mark.parametrize("code", [2009, 2010])
@respx.mock
def test_ors_no_route_codes_mean_no_route(ors, code):
    error = {"error": {"code": code, "message": "Route could not be found"}}
    respx.post(ORS_ROUTE_URL).mock(return_value=httpx.Response(404, json=error))

    with pytest.raises(NoRouteFound):
        ors.route(CHICAGO, LOS_ANGELES)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(403, json={"error": "Access to this API has been disallowed"}),
        httpx.Response(429, json={"error": "Rate limit exceeded"}),
        httpx.Response(404, json={"error": {"code": 2004, "message": "too long"}}),
        httpx.Response(502, text="<html>Bad gateway</html>"),
        httpx.Response(200, json={"features": []}),
        httpx.Response(200, json={"features": [{"geometry": {"coordinates": [[1, 2]]}}]}),
        httpx.Response(200, text="not json"),
    ],
    ids=["bad-key", "quota", "other-404", "html-502", "no-features", "malformed", "not-json"],
)
@respx.mock
def test_ors_failures_are_provider_errors_without_the_key(ors, response):
    respx.post(ORS_ROUTE_URL).mock(return_value=response)

    with pytest.raises(ProviderError) as raised:
        ors.route(CHICAGO, LOS_ANGELES)
    assert not isinstance(raised.value, ProviderTimeout)
    assert KEY not in str(raised.value)


@respx.mock
def test_ors_timeout_is_a_provider_timeout(ors):
    respx.post(ORS_ROUTE_URL).mock(side_effect=httpx.ReadTimeout("slow"))

    with pytest.raises(ProviderTimeout):
        ors.route(CHICAGO, LOS_ANGELES)


@respx.mock
def test_ors_connection_failure_is_a_provider_error(ors):
    respx.post(ORS_ROUTE_URL).mock(side_effect=httpx.ConnectError("refused"))

    with pytest.raises(ProviderError, match="unreachable"):
        ors.route(CHICAGO, LOS_ANGELES)


def test_ors_rejects_a_route_with_non_finite_points(ors):
    with respx.mock:
        line = {"coordinates": [[-87.6, 41.8], [float("nan"), 34.0]]}
        body = {
            "features": [
                {"geometry": line, "properties": {"summary": {"distance": 1, "duration": 1}}}
            ]
        }
        respx.post(ORS_ROUTE_URL).mock(
            return_value=httpx.Response(200, content=json.dumps(body).encode())
        )
        with pytest.raises(ProviderError):
            ors.route(CHICAGO, LOS_ANGELES)


# --- OSRM ----------------------------------------------------------------------


@respx.mock
def test_osrm_route_from_a_recorded_route(osrm):
    body = recorded("routes", "osrm", "chicago_los_angeles")
    request = respx.get(OSRM_CHICAGO_LA_URL).mock(return_value=httpx.Response(200, json=body))

    route = osrm.route(CHICAGO, LOS_ANGELES)

    params = dict(request.calls.last.request.url.params)
    assert params == {"overview": "full", "geometries": "geojson", "steps": "false"}
    assert route.provider == "OSRM"
    assert route.profile == "driving"
    assert route.distance_miles == pytest.approx(2018.0, abs=0.1)
    assert near(route.coordinates[0], CHICAGO)
    assert near(route.coordinates[-1], LOS_ANGELES)


@pytest.mark.parametrize("code", ["NoRoute", "NoSegment"])
@respx.mock
def test_osrm_no_route(osrm, code):
    body = {"code": code, "message": "Impossible route between points"}
    respx.get(OSRM_CHICAGO_LA_URL).mock(return_value=httpx.Response(400, json=body))

    with pytest.raises(NoRouteFound):
        osrm.route(CHICAGO, LOS_ANGELES)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(400, json={"code": "InvalidQuery"}),
        httpx.Response(429, text="Too Many Requests"),
        httpx.Response(200, json={"code": "Ok", "routes": []}),
    ],
    ids=["invalid-query", "rate-limited", "no-routes"],
)
@respx.mock
def test_osrm_failures_are_provider_errors(osrm, response):
    respx.get(OSRM_CHICAGO_LA_URL).mock(return_value=response)

    with pytest.raises(ProviderError):
        osrm.route(CHICAGO, LOS_ANGELES)


# --- Fallback and selection ------------------------------------------------------


class Stub:
    def __init__(self, result, profile="stub"):
        self.result = result
        self.profile = profile
        self.calls = 0

    def route(self, start, end):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


ROUTE = Route((CHICAGO, LOS_ANGELES), 2000.0, 1.0, "stub", "stub")


@pytest.mark.parametrize("failure", [ProviderError("down"), ProviderTimeout("slow")])
def test_fallback_is_used_when_the_primary_provider_fails(failure):
    primary, fallback = Stub(failure), Stub(ROUTE)

    route = FallbackRoutingClient(primary, fallback).route(CHICAGO, LOS_ANGELES)

    assert route == replace(ROUTE, fallback=True)
    assert (primary.calls, fallback.calls) == (1, 1)


def test_the_fallback_client_asks_for_the_primary_profile():
    client = FallbackRoutingClient(Stub(ROUTE, "driving-hgv"), Stub(ROUTE, "driving"))

    assert client.profile == "driving-hgv"


def test_a_route_from_the_primary_is_not_a_fallback_one():
    route = FallbackRoutingClient(Stub(ROUTE), Stub(ROUTE)).route(CHICAGO, LOS_ANGELES)

    assert route is ROUTE
    assert not route.fallback


def test_no_route_from_the_primary_is_final():
    primary, fallback = Stub(NoRouteFound("island")), Stub(ROUTE)

    with pytest.raises(NoRouteFound):
        FallbackRoutingClient(primary, fallback).route(CHICAGO, LOS_ANGELES)
    assert fallback.calls == 0


def test_fallback_failure_is_reported():
    with pytest.raises(ProviderError, match="also down"):
        FallbackRoutingClient(Stub(ProviderError("down")), Stub(ProviderError("also down"))).route(
            CHICAGO, LOS_ANGELES
        )


def test_without_a_key_routes_come_from_osrm_and_nothing_geocodes(settings):
    settings.ORS_API_KEY = ""

    assert isinstance(clients.routing_client(), OsrmRoutingClient)
    assert clients.geocoding_client() is None


def test_with_a_key_ors_routes_and_osrm_is_the_fallback(settings):
    settings.ORS_API_KEY = KEY

    client = clients.routing_client()

    assert isinstance(client, FallbackRoutingClient)
    assert isinstance(client.primary, OrsRoutingClient)
    assert isinstance(client.fallback, OsrmRoutingClient)
    assert isinstance(clients.geocoding_client(), OrsGeocodingClient)


def test_http_client_fails_fast():
    with build_http_client() as client:
        assert client.timeout == TIMEOUT
    assert (TIMEOUT.connect, TIMEOUT.read) == (3.0, 10.0)


# --- OpenRouteService geocoding -----------------------------------------------------


@respx.mock
def test_geocode_an_address(geocoder):
    body = recorded("geocoding", "ors", "address")
    request = respx.get(ORS_SEARCH_URL).mock(return_value=httpx.Response(200, json=body))

    result = geocoder.geocode("1600 Pennsylvania Ave, Washington DC")

    sent = request.calls.last.request
    assert sent.headers["Authorization"] == KEY
    assert dict(sent.url.params) == {
        "text": "1600 Pennsylvania Ave, Washington DC",
        "boundary.country": "US",
        "size": "1",
    }
    assert (result.state, result.country, result.precise) == ("DC", "USA", True)
    assert near(result.point, Point(38.8977, -77.0365), 0.01)
    assert "Pennsylvania" in result.label


@respx.mock
def test_geocode_worldwide_drops_the_country_boundary(geocoder):
    request = respx.get(ORS_SEARCH_URL).mock(
        return_value=httpx.Response(200, json=recorded("geocoding", "ors", "no_match"))
    )

    geocoder.geocode("Paris, France", us_only=False)

    assert dict(request.calls.last.request.url.params) == {"text": "Paris, France", "size": "1"}


@pytest.mark.parametrize("status", [401, 403])
@respx.mock
def test_a_rejected_key_is_logged_as_an_error(ors, caplog, status):
    respx.post(ORS_ROUTE_URL).mock(return_value=httpx.Response(status, json={"error": "denied"}))

    with pytest.raises(ProviderError, match="rejected the API key"):
        ors.route(CHICAGO, LOS_ANGELES)
    assert any(
        r.levelname == "ERROR" and "rejected the API key" in r.message for r in caplog.records
    )
    assert KEY not in caplog.text


@respx.mock
def test_geocode_without_a_match_is_none(geocoder):
    body = recorded("geocoding", "ors", "no_match")
    respx.get(ORS_SEARCH_URL).mock(return_value=httpx.Response(200, json=body))

    assert geocoder.geocode("qwxzv plorkt") is None


@pytest.mark.parametrize(
    ("scenario", "state", "precise"), [("region", "TX", False), ("outside", "HI", True)]
)
@respx.mock
def test_geocode_reports_state_and_precision(geocoder, scenario, state, precise):
    respx.get(ORS_SEARCH_URL).mock(
        return_value=httpx.Response(200, json=recorded("geocoding", "ors", scenario))
    )

    result = geocoder.geocode("anything")

    assert (result.state, result.precise) == (state, precise)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"error": "Unauthorized"}),
        httpx.Response(200, json={"features": [{"geometry": {}}]}),
        httpx.Response(200, text="<html></html>"),
    ],
    ids=["unauthorized", "malformed", "not-json"],
)
@respx.mock
def test_geocode_failures_are_provider_errors(geocoder, response):
    respx.get(ORS_SEARCH_URL).mock(return_value=response)

    with pytest.raises(ProviderError):
        geocoder.geocode("Chicago")
