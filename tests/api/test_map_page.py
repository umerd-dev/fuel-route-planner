"""The map page: GET /api/v1/route/map/ renders the plan, its errors, and a
strict Content-Security-Policy. Real PostGIS with all stations, recorded
provider answers (respx).
"""

import json
import re
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import pytest
import respx
from django.contrib.staticfiles import finders

from routing.exceptions import trip_error
from routing.views import LEAFLET
from tests.api.helpers import CHICAGO_LA, plan

MAP_URL = "/api/v1/route/map/"
XSS = "</script><script>alert(1)</script>"

pytestmark = pytest.mark.usefixtures("station_dataset", "db")


def plan_data(response) -> dict:
    """The JSON the page hands to map.js."""
    found = re.search(
        r'<script id="plan-data" type="application/json">(.*?)</script>',
        response.content.decode(),
        re.DOTALL,
    )
    assert found, "no plan data on the page"
    return json.loads(found.group(1))


def csp(response) -> dict[str, list[str]]:
    header = response["Content-Security-Policy"]
    return {
        name: values for name, *values in (directive.split() for directive in header.split(";"))
    }


# --- The plan ---------------------------------------------------------------------


@respx.mock
def test_the_page_shows_the_plan(api, ors_route):
    ors_route()

    response = api.get(MAP_URL, CHICAGO_LA)

    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/html")
    page = response.content.decode()
    assert "<title>Chicago, IL to Los Angeles, CA: fuel plan</title>" in page
    assert "$613.57" in page
    assert page.count("<li>\n          <strong>") == 13  # one list item per stop
    assert '<meta name="robots" content="noindex, nofollow">' in page


@respx.mock
def test_the_map_gets_the_same_geojson_as_the_api(api, ors_route):
    ors_route()

    from_api = plan(api).json()["geojson"]
    on_page = plan_data(api.get(MAP_URL, CHICAGO_LA))

    assert on_page == from_api
    kinds = [feature["properties"]["kind"] for feature in on_page["features"]]
    assert kinds[:3] == ["route", "start", "finish"]
    assert kinds.count("fuel_stop") == 13


@respx.mock
def test_the_form_keeps_what_was_asked(api, ors_route):
    ors_route()

    page = api.get(MAP_URL, {**CHICAGO_LA, "max_detour_miles": "3"}).content.decode()

    assert 'name="start" value="Chicago, IL"' in page
    assert 'name="max_detour_miles" value="3"' in page


@respx.mock
def test_a_trip_with_no_stop_says_so(api, ors_route):
    ors_route("dallas_houston")

    response = api.get(
        MAP_URL, {"start": "Dallas, TX", "finish": "Houston, TX", "start_fuel_gallons": "50"}
    )

    assert response.status_code == 200
    assert "no stop is needed" in response.content.decode()


@respx.mock
def test_the_api_links_to_the_map_and_the_map_routes_nothing_new(api, ors_route):
    route = ors_route()

    link = plan(api, start_fuel_gallons="12.5").json()["map_url"]
    url = urlsplit(link)
    page = api.get(url.path, {k: v[0] for k, v in parse_qs(url.query).items()})

    assert (url.scheme, url.netloc, url.path) == ("http", "testserver", MAP_URL)
    assert parse_qs(url.query) == {
        "start": ["Chicago, IL"],
        "finish": ["Los Angeles, CA"],
        "start_fuel_gallons": ["12.5"],
        "max_detour_miles": ["5"],
    }
    assert page.status_code == 200
    assert route.call_count == 1  # the map used the cached route


# --- Errors -----------------------------------------------------------------------


def test_bad_input_is_shown_with_its_field(api):
    response = api.get(MAP_URL, {"start": "Chicago, IL", "max_detour_miles": "99"})

    assert response.status_code == 400
    page = response.content.decode()
    # Listed by the form's labels, not the API's field names.
    assert "<strong>Finish</strong>" in page
    assert "<strong>Max detour</strong>" in page
    assert "<code>validation_error</code>" in page


@pytest.mark.usefixtures("no_geocoder_match")
@respx.mock
def test_a_failure_is_shown_with_the_apis_status_and_code(api):
    response = api.get(MAP_URL, {"start": "Toronto, ON", "finish": "Chicago, IL"})

    assert response.status_code == 422
    assert "<code>location_outside_usa</code>" in response.content.decode()


@pytest.mark.usefixtures("no_geocoder_match")
@respx.mock
def test_what_was_asked_is_escaped(api):
    response = api.get(MAP_URL, {"start": XSS, "finish": "Chicago, IL"})

    assert response.status_code == 422
    page = response.content.decode()
    assert XSS not in page
    assert "&lt;/script&gt;&lt;script&gt;alert(1)&lt;/script&gt;" in page


def test_only_planning_failures_are_shown_on_the_page():
    assert trip_error(RuntimeError("boom")) is None


# --- Security headers and assets ------------------------------------------------


@respx.mock
def test_the_page_allows_no_inline_script(api, ors_route):
    ors_route()

    policy = csp(api.get(MAP_URL, CHICAGO_LA))

    # Leaflet's two files only, not all of unpkg (which serves any package).
    assert policy["script-src"] == ["'self'", LEAFLET["js"]]
    assert policy["style-src"] == ["'self'", LEAFLET["css"]]
    assert policy["default-src"] == ["'self'"]
    assert policy["object-src"] == policy["base-uri"] == policy["frame-ancestors"] == ["'none'"]
    assert not any("unsafe" in value for values in policy.values() for value in values)


def test_error_pages_have_the_policy_too(api):
    assert "script-src" in csp(api.get(MAP_URL, {"start": "Chicago, IL"}))


def test_without_a_query_the_page_is_an_empty_form(api):
    response = api.get(MAP_URL)

    assert response.status_code == 200
    page = response.content.decode()
    assert 'name="start" value=""' in page
    assert "No fuel plan" not in page
    assert "script-src" in csp(response)


@pytest.mark.parametrize("method", ["head", "post", "put", "delete"])
def test_only_get_is_served(api, method):
    with mock.patch("routing.views.plan_trip") as plan_trip:
        response = getattr(api, method)(f"{MAP_URL}?start=Chicago%2C+IL&finish=Dallas%2C+TX")

    assert response.status_code == 405
    assert response["Allow"] == "GET"
    plan_trip.assert_not_called()


def test_the_api_sends_no_policy(api):
    assert "Content-Security-Policy" not in api.get("/api/v1/health/")


@respx.mock
def test_leaflet_is_pinned_and_the_map_code_is_served(api, ors_route):
    ors_route()

    page = api.get(MAP_URL, CHICAGO_LA).content.decode()

    assert f'href="{LEAFLET["css"]}" integrity="{LEAFLET["css_integrity"]}"' in page
    assert f'src="{LEAFLET["js"]}" integrity="{LEAFLET["js_integrity"]}"' in page
    assert "@1.9.4/" in LEAFLET["js"]
    for asset in ("routing/map.js", "routing/map.css"):
        assert f"/static/{asset}" in page
        assert finders.find(asset)
