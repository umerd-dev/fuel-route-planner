import httpx
import pytest
import respx
from django.core.cache import cache

from routing.clients import GeocodeResult
from routing.clients.http import build_http_client
from routing.clients.ors import OrsGeocodingClient
from routing.locations import (
    InvalidLocation,
    LocationNotFound,
    LocationOutsideUSA,
    resolve,
)
from stations.geocoding import Point
from tests.routing.fixtures import ORS_GEOCODE, ORS_SEARCH_URL, recorded


@pytest.fixture(autouse=True)
def memory_cache(settings):
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    yield
    cache.clear()


class FakeGeocoder:
    """Answers every query with ``result`` and counts the calls."""

    def __init__(self, result=None):
        self.result = result
        self.queries = []
        self.us_only = []

    def geocode(self, text, *, us_only=True):
        self.queries.append(text)
        self.us_only.append(us_only)
        return self.result


def found(state="IL", precise=True, country="USA"):
    return GeocodeResult(Point(41.5, -88.1), f"Somewhere, {state}, USA", state, country, precise)


# --- Coordinates ----------------------------------------------------------------


@pytest.mark.parametrize("text", ["41.8781,-87.6298", " 41.8781 , -87.6298 ", "+41.8781,-87.6298"])
def test_coordinates_are_used_as_given(text):
    location = resolve(text, geocoder=None)

    assert location.point == Point(41.8781, -87.6298)
    assert (location.source, location.api_call) == ("coordinates", False)
    assert location.label == "41.87810,-87.62980"


@pytest.mark.parametrize("text", ["91,-87", "41,-181", "-90.5,0"])
def test_impossible_coordinates_are_invalid(text):
    with pytest.raises(InvalidLocation):
        resolve(text, geocoder=None)


# --- City, ST from the shipped Census places -------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Chicago, IL",
        "chicago, il",
        "Chicago,IL",
        "Chicago IL",
        "Chicago, Illinois",
        "Chicago, IL.",
    ],
)
def test_city_and_state_resolve_without_a_call(text):
    geocoder = FakeGeocoder()

    location = resolve(text, geocoder)

    assert location.source == "gazetteer"
    assert location.point == Point(41.837045, -87.684939)  # Census internal point
    assert geocoder.queries == []


@pytest.mark.parametrize(
    ("text", "point"),
    [
        ("St. Louis, MO", Point(38.635699, -90.244582)),
        ("Boise, ID", Point(43.59805, -116.231596)),  # "Boise City city" in the Census
        ("Washington, DC", Point(38.904243, -77.016524)),
        ("New York, NY", Point(40.662712, -73.938677)),
    ],
)
def test_census_spellings_and_aliases(text, point):
    assert resolve(text, geocoder=None).point == point


def test_a_name_ambiguous_in_its_state_goes_to_the_geocoder():
    geocoder = FakeGeocoder(found("IL"))  # Illinois has two Wilmingtons

    location = resolve("Wilmington, IL", geocoder)

    assert geocoder.queries == ["Wilmington, IL"]
    assert (location.source, location.api_call) == ("geocoder", True)


def test_a_geocoder_answer_in_another_state_is_not_accepted():
    with pytest.raises(LocationNotFound):
        resolve("Wilmington, IL", FakeGeocoder(found("DE")))


@pytest.mark.parametrize(
    ("text", "point"),
    [
        ("Washington, D.C.", Point(38.904243, -77.016524)),
        ("Albany N.Y.", Point(42.665745, -73.798353)),
    ],
)
def test_dotted_state_abbreviations(text, point):
    assert resolve(text, geocoder=None).point == point


@pytest.mark.parametrize("text", ["400 Peachtree St NE", "12 Oak Ct"])
def test_a_street_suffix_without_a_comma_is_not_taken_for_a_state(text):
    geocoder = FakeGeocoder(found("GA"))  # NE is Nebraska, CT Connecticut

    location = resolve(text, geocoder)

    assert geocoder.queries == [text]
    assert location.source == "geocoder"


def test_without_a_geocoder_unknown_places_explain_the_accepted_forms():
    with pytest.raises(LocationNotFound, match=r'"City, ST" or "lat,lng".*ORS_API_KEY'):
        resolve("Nowhereville, IL", geocoder=None)


# --- Free text through the geocoder ------------------------------------------------


def test_free_text_is_geocoded_in_the_usa():
    geocoder = FakeGeocoder(found("DC"))

    location = resolve("1600 Pennsylvania Ave, Washington DC", geocoder)

    assert geocoder.queries == ["1600 Pennsylvania Ave, Washington DC"]
    assert geocoder.us_only == [True]
    assert location.label == "Somewhere, DC, USA"


@pytest.mark.parametrize("result", [None, found(precise=False)])
def test_no_match_or_a_vague_match_is_not_found(result):
    with pytest.raises(LocationNotFound):
        resolve("Texas", FakeGeocoder(result))


def test_geocodes_are_cached_case_insensitively():
    geocoder = FakeGeocoder(found())

    first = resolve("Some Place", geocoder)
    second = resolve("some  place", geocoder)

    assert geocoder.queries == ["Some Place"]
    assert (first.api_call, second.api_call) == (True, False)
    assert first.point == second.point


def test_a_miss_is_cached_too():
    geocoder = FakeGeocoder(None)

    for _ in range(2):
        with pytest.raises(LocationNotFound):
            resolve("qwxzv plorkt", geocoder)
    assert len(geocoder.queries) == 1


@respx.mock
def test_free_text_end_to_end_with_a_recorded_answer():
    respx.get(ORS_SEARCH_URL).mock(
        return_value=httpx.Response(200, json=recorded("geocoding", "ors", "address"))
    )
    with build_http_client() as http:
        location = resolve(
            "1600 Pennsylvania Ave, Washington DC", OrsGeocodingClient("k", ORS_GEOCODE, http)
        )

    assert location.source == "geocoder"
    assert abs(location.point.lat - 38.8977) < 0.01


# --- Outside the contiguous United States -------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "43.6532,-79.3832",  # Toronto
        "42.3149,-83.0364",  # Windsor, across the river from Detroit
        "32.5149,-117.0382",  # Tijuana
        "21.3069,-157.8583",  # Honolulu
        "61.2181,-149.9003",  # Anchorage
        "48.8566,2.3522",  # Paris
    ],
)
def test_coordinates_outside_the_contiguous_us_are_rejected(text):
    with pytest.raises(LocationOutsideUSA):
        resolve(text, geocoder=None)


@pytest.mark.parametrize(
    "text",
    [
        "42.3314,-83.0458",  # Detroit
        "32.5520,-117.0430",  # San Ysidro, next to Tijuana
        "24.5551,-81.7800",  # Key West
        "37.7652,-122.2416",  # Alameda, an island the outline's shoreline cuts off
    ],
)
def test_border_and_coastal_coordinates_inside_are_accepted(text):
    assert resolve(text, geocoder=None).source == "coordinates"


@pytest.mark.parametrize(
    "text",
    [
        "Anchorage, AK",
        "Honolulu, Hawaii",
        "San Juan, PR",
        "Toronto, ON",
        "Toronto ON",
        "Vancouver, British Columbia",
        "Tijuana, Mexico",
    ],
)
def test_regions_outside_are_rejected_before_any_call(text):
    geocoder = FakeGeocoder(found("OH"))  # a US-only search turns Toronto, ON into Ohio

    with pytest.raises(LocationOutsideUSA):
        resolve(text, geocoder)
    assert geocoder.queries == []


@pytest.mark.parametrize("text", ["Paris, France", "London, UK"])
def test_an_unknown_qualifier_is_searched_worldwide(text):
    # A US-only search would answer Paris, Texas.
    geocoder = FakeGeocoder(found("", country="FRA"))

    with pytest.raises(LocationOutsideUSA):
        resolve(text, geocoder)
    assert geocoder.us_only == [False]


def test_a_worldwide_search_can_still_find_a_us_place():
    geocoder = FakeGeocoder(found("MA"))

    assert resolve("Main St, Springfield", geocoder).source == "geocoder"
    assert geocoder.us_only == [False]


@pytest.mark.parametrize("result", [found("HI"), found("AK"), found("", country="CAN")])
def test_geocoder_answers_outside_are_rejected(result):
    with pytest.raises(LocationOutsideUSA):
        resolve("Honolulu", FakeGeocoder(result))


# --- Input limits -------------------------------------------------------------------


@pytest.mark.parametrize("text", ["", "   ", "x" * 201])
def test_empty_or_overlong_input_is_invalid(text):
    with pytest.raises(InvalidLocation):
        resolve(text, FakeGeocoder(found()))
