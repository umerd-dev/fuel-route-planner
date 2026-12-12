import httpx
import pytest
import respx
from rest_framework.test import APIClient

from tests.routing.fixtures import (
    ORS,
    ORS_GEOCODE,
    ORS_ROUTE_URL,
    ORS_SEARCH_URL,
    OSRM,
    OSRM_ROUTE_URL,
    recorded,
)


@pytest.fixture(autouse=True)
def providers(settings, memory_cache):
    """Test endpoints for every provider and a key for ORS (and an empty cache).

    No request leaves the machine: tests answer them with respx. Routes a
    fixture adds outlive @respx.mock, so they are cleared after each test.
    """
    settings.ORS_API_KEY = "test-key"
    settings.ORS_BASE_URL = ORS
    settings.ORS_GEOCODE_URL = ORS_GEOCODE
    settings.OSRM_BASE_URL = OSRM
    yield
    respx.mock.clear()
    respx.mock.reset()


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def ors_route():
    """Make ORS answer every route request with a recorded route."""

    def answer(name="chicago_los_angeles"):
        return respx.post(ORS_ROUTE_URL).mock(
            return_value=httpx.Response(200, json=recorded("routes", "ors", name))
        )

    return answer


@pytest.fixture
def geocoder():
    """Make the ORS geocoder answer every search with a recorded address."""
    return respx.get(ORS_SEARCH_URL).mock(
        return_value=httpx.Response(200, json=recorded("geocoding", "ors", "address"))
    )


@pytest.fixture
def no_geocoder_match():
    """Make the ORS geocoder find nothing for any search."""
    return respx.get(ORS_SEARCH_URL).mock(
        return_value=httpx.Response(200, json=recorded("geocoding", "ors", "no_match"))
    )


@pytest.fixture
def ors_down():
    """ORS fails and OSRM answers with its recorded Chicago-LA route.

    Returns the two respx routes, to count their calls.
    """
    ors = respx.post(ORS_ROUTE_URL).mock(return_value=httpx.Response(503))
    osrm = respx.get(url__startswith=OSRM_ROUTE_URL).mock(
        return_value=httpx.Response(200, json=recorded("routes", "osrm", "chicago_los_angeles"))
    )
    return ors, osrm
