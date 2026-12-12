"""The map page: GET /api/v1/route/map/ renders the plan, its errors, and a
strict Content-Security-Policy. Real PostGIS with all stations, recorded
provider answers (respx).
"""

import json
import re
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx
from django.contrib.staticfiles import finders
from django.utils.html import escape

from routing.exceptions import trip_error
from routing.serializers import LOCATION_HELP
from routing.views import LEAFLET
from tests.api.helpers import CHICAGO_LA, plan
from tests.routing.fixtures import ORS_ROUTE_URL, ORS_SEARCH_URL, OSRM_ROUTE_URL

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

    assert 'value="Chicago, IL"' in field(page, "start")
    assert 'value="3"' in field(page, "max_detour_miles")


def field(page: str, name: str) -> str:
    """The markup of one form field: from its wrapper to the next field or the form's end."""
    form = page[: page.index("</form>")]
    start = form.rindex("<div", 0, form.index(f'id="field-{name}"'))
    end = form.find('<div class="field', start + 1)
    return form[start : end if end != -1 else None]


def test_the_form_says_what_it_takes(api):
    page = api.get(MAP_URL).content.decode()

    assert escape(LOCATION_HELP) in page  # the API's own help for start and finish
    fuel = field(page, "start_fuel_gallons")
    assert 'type="number"' in fuel and 'min="0"' in fuel and 'max="50"' in fuel
    assert 'step="0.001"' in fuel  # as many decimal places as the API takes
    detour = field(page, "max_detour_miles")
    assert 'min="0.1"' in detour and 'max="25"' in detour and 'step="0.01"' in detour
    # Example trips are one click from a plan.
    assert f'href="{MAP_URL}?start=Chicago%2C+IL&amp;finish=Los+Angeles%2C+CA"' in page


@respx.mock
@pytest.mark.parametrize(
    ("start", "source"),
    [
        ("Chicago, IL", "Census place"),
        ("41.8781,-87.6298", "coordinates"),
        ("1600 Pennsylvania Ave, Washington DC", "geocoded address"),
    ],
)
def test_the_page_says_how_each_place_was_found(api, ors_route, geocoder, start, source):
    ors_route()

    response = api.get(MAP_URL, {"start": start, "finish": "Los Angeles, CA"})

    assert response.status_code == 200
    page = response.content.decode()
    assert f'<span class="source">({source})</span>' in page
    assert '<span class="source">(Census place)</span>' in page  # the finish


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
    # Each message is also next to its field, which is marked invalid.
    for name in ("finish", "max_detour_miles"):
        markup = field(page, name)
        assert 'class="field invalid"' in markup and 'aria-invalid="true"' in markup
        assert '<p class="field-error">' in markup
    assert 'aria-invalid="true"' not in field(page, "start")


@pytest.mark.parametrize(
    ("start", "finish", "name", "message"),
    [
        ("91,0", "Chicago, IL", "start", "latitude must be within ±90"),
        ("Chicago, IL", "chicago, il", "finish", "start and finish are the same place"),
        ("21.3069,-157.8583", "Chicago, IL", "start", "outside the contiguous United States"),
    ],
)
def test_a_place_that_cannot_be_used_is_marked_on_its_field(api, start, finish, name, message):
    response = api.get(MAP_URL, {"start": start, "finish": finish})

    assert response.status_code in (400, 422)
    markup = field(response.content.decode(), name)
    assert 'aria-invalid="true"' in markup
    assert message in markup


@respx.mock
@pytest.mark.parametrize(
    ("ors", "fallback", "status", "code"),
    [
        (
            {"return_value": httpx.Response(404, json={"error": {"code": 2010}})},
            None,
            422,
            "no_route_found",
        ),
        (
            {"return_value": httpx.Response(500)},
            {"return_value": httpx.Response(500)},
            502,
            "routing_provider_error",
        ),
        (
            {"side_effect": httpx.ReadTimeout("slow")},
            {"side_effect": httpx.ReadTimeout("slow")},
            504,
            "routing_provider_timeout",
        ),
    ],
)
def test_a_routing_failure_is_shown(api, ors, fallback, status, code):
    respx.post(ORS_ROUTE_URL).mock(**ors)
    if fallback:
        respx.get(url__startswith=OSRM_ROUTE_URL).mock(**fallback)

    response = api.get(MAP_URL, CHICAGO_LA)

    assert response.status_code == status
    page = response.content.decode()
    assert f"<code>{code}</code>" in page
    assert 'aria-invalid="true"' not in page  # not any one field's fault


@respx.mock
def test_a_geocoder_failure_is_shown(api):
    respx.get(ORS_SEARCH_URL).mock(return_value=httpx.Response(500))

    response = api.get(MAP_URL, {"start": "350 Fifth Avenue, New York", "finish": "Boston, MA"})

    assert response.status_code == 502
    assert "<code>geocoding_provider_error</code>" in response.content.decode()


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
