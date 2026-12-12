"""Trip plans per client address: the API and the map page share a budget.

Requests here are valid but their start is found nowhere (plan_trip is
replaced), so they reach no provider and answer 422. Invalid requests are
not counted.
"""

from unittest import mock

import pytest
from django.db import OperationalError

from routing.locations import LocationNotFound
from routing.services import TripLocationError
from routing.throttling import PlanThrottle
from tests.api.helpers import HEALTH_URL, MAP_URL, ROUTE_URL, error_of

TRIP = {"start": "Nowhere, ZZ", "finish": "Chicago, IL"}
NOT_VALID = {"start": "Chicago, IL"}


@pytest.fixture(autouse=True)
def plan_trip():
    nowhere = TripLocationError("start", LocationNotFound("Nowhere, ZZ"))
    with mock.patch("routing.views.plan_trip", side_effect=nowhere) as plan_trip:
        yield plan_trip


@pytest.fixture
def two_a_minute(settings):
    settings.PLAN_THROTTLE_RATES = {"plan_burst": "2/min", "plan_daily": None}


def post(api, data=TRIP, **meta):
    return api.post(ROUTE_URL, data, format="json", **meta)


@pytest.mark.usefixtures("two_a_minute")
def test_the_third_plan_in_a_minute_is_refused(api):
    assert [post(api).status_code for _ in range(2)] == [422, 422]

    response = post(api)

    assert response.status_code == 429
    error = error_of(response)
    assert error["code"] == "throttled"
    wait = error["details"]["retry_after_seconds"]
    assert 0 < wait <= 60
    assert response["Retry-After"] == str(wait)


def test_the_daily_limit_applies_on_its_own(api, settings):
    settings.PLAN_THROTTLE_RATES = {"plan_burst": None, "plan_daily": "1/day"}
    post(api)

    response = post(api)

    assert response.status_code == 429
    assert error_of(response)["details"]["retry_after_seconds"] > 3600


@pytest.mark.usefixtures("two_a_minute")
def test_the_api_and_the_map_page_share_the_budget(api):
    post(api)
    api.get(MAP_URL, TRIP)

    response = api.get(MAP_URL, TRIP)

    assert response.status_code == 429
    assert response["Retry-After"].isdigit()
    page = response.content.decode()
    assert "<code>throttled</code>" in page
    assert 'aria-invalid="true"' not in page  # not any one field's fault


@pytest.mark.usefixtures("two_a_minute")
def test_a_refused_request_plans_nothing(api, plan_trip):
    post(api)
    post(api)

    assert post(api).status_code == 429
    assert api.get(MAP_URL, TRIP).status_code == 429
    assert plan_trip.call_count == 2


@pytest.mark.usefixtures("two_a_minute")
def test_invalid_requests_are_not_counted(api):
    for _ in range(3):
        assert post(api, NOT_VALID).status_code == 400
        assert api.get(MAP_URL, NOT_VALID).status_code == 400
        assert api.get(ROUTE_URL).status_code == 405

    assert post(api).status_code == 422


@pytest.mark.usefixtures("two_a_minute")
def test_a_lowered_limit_still_refuses(api, settings):
    post(api)
    post(api)
    settings.PLAN_THROTTLE_RATES = {"plan_burst": "1/min", "plan_daily": None}

    response = post(api)  # two counted already, one allowed now

    assert response.status_code == 429
    assert error_of(response)["details"]["retry_after_seconds"] == 60
    assert api.get(MAP_URL, TRIP)["Retry-After"] == "60"


def test_without_its_database_the_map_page_says_so(api):
    failing = mock.Mock(get=mock.Mock(side_effect=OperationalError("down")))
    with mock.patch.object(PlanThrottle, "cache", failing):
        page = api.get(MAP_URL, TRIP)
        response = post(api)

    assert page.status_code == 503
    assert "<code>database_unavailable</code>" in page.content.decode()
    assert (response.status_code, error_of(response)["code"]) == (503, "database_unavailable")


@pytest.mark.usefixtures("two_a_minute")
def test_each_address_has_its_own_budget(api):
    post(api, REMOTE_ADDR="203.0.113.1")
    post(api, REMOTE_ADDR="203.0.113.1")

    assert post(api, REMOTE_ADDR="203.0.113.1").status_code == 429
    assert post(api, REMOTE_ADDR="203.0.113.2").status_code == 422


@pytest.mark.usefixtures("two_a_minute")
def test_a_forged_forwarded_for_header_does_not_reset_the_budget(api):
    for n in range(2):
        post(api, HTTP_X_FORWARDED_FOR=f"198.51.100.{n}")

    response = post(api, HTTP_X_FORWARDED_FOR="198.51.100.99")

    assert response.status_code == 429


@pytest.mark.usefixtures("two_a_minute")
def test_behind_a_proxy_the_forwarded_client_is_counted(api, settings):
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "NUM_PROXIES": 1}
    proxy = {"REMOTE_ADDR": "10.0.0.2"}
    post(api, HTTP_X_FORWARDED_FOR="203.0.113.1", **proxy)
    post(api, HTTP_X_FORWARDED_FOR="203.0.113.1", **proxy)

    assert post(api, HTTP_X_FORWARDED_FOR="203.0.113.1", **proxy).status_code == 429
    assert post(api, HTTP_X_FORWARDED_FOR="203.0.113.2", **proxy).status_code == 422


@pytest.mark.usefixtures("two_a_minute")
def test_the_empty_form_and_health_are_not_counted(api):
    for _ in range(3):
        assert api.get(MAP_URL).status_code == 200
        api.get(HEALTH_URL)

    assert post(api).status_code == 422
