import io
import json
from decimal import Decimal

import httpx
import pytest
import respx

from stations import geocoding
from stations.cleaning import StationRecord
from stations.dataset import GeocodedStation
from stations.geocoding import (
    AmbiguousPlace,
    Geocoder,
    Match,
    NominatimLookup,
    PlaceIndex,
    Point,
    census_name_keys,
    geocode_stations,
    normalize_place,
    read_census_gazetteer,
    read_geonames,
    unambiguous,
)
from stations.models import Station

CENSUS_HEADER = "USPS|GEOID|NAME|INTPTLAT|INTPTLONG                                      \n"


@pytest.mark.parametrize(
    ("variant", "canonical"),
    [
        ("Mc Calla", "McCalla"),
        ("De Forest", "DeForest"),
        ("St. Johns", "Saint Johns"),
        ("Ft Worth", "Fort Worth"),
        ("Mt Pleasant", "Mount Pleasant"),
        ("N Little Rock", "North Little Rock"),
        ("O'Fallon", "OFallon"),
        ("  big   cabin ", "Big Cabin"),
    ],
)
def test_normalize_place_matches_spelling_variants(variant, canonical):
    assert normalize_place(variant) == normalize_place(canonical)


def test_normalize_place_keeps_a_lone_direction_letter():
    assert normalize_place("N") == "N"


@pytest.mark.parametrize(
    ("census_name", "key", "aliases"),
    [
        ("Abbeville city", "ABBEVILLE", []),
        ("Lake in the Hills village", "LAKEINTHEHILLS", []),
        ("Indianapolis city (balance)", "INDIANAPOLIS", []),
        ("Boise City city", "BOISECITY", ["BOISE"]),
        (
            "Louisville/Jefferson County metro government (balance)",
            "LOUISVILLEJEFFERSONCOUNTY",
            ["LOUISVILLE"],
        ),
        ("Lynchburg, Moore County metropolitan government", "LYNCHBURGMOORECOUNTY", ["LYNCHBURG"]),
        (
            "Augusta-Richmond County consolidated government (balance)",
            "AUGUSTARICHMONDCOUNTY",
            ["AUGUSTA"],
        ),
    ],
)
def test_census_name_keys(census_name, key, aliases):
    assert census_name_keys(census_name) == (key, aliases)


def test_place_index_answers_for_unique_and_nearby_duplicates():
    index = PlaceIndex()
    index.add("SPRINGFIELD", "IL", Point(39.80, -89.64))
    index.add("SPRINGFIELD", "IL", Point(39.90, -89.60))  # ~7 miles away: same place

    assert index.lookup("Springfield", "IL") == Point(39.80, -89.64)
    assert index.lookup("Springfield", "MO") is None


def test_place_index_refuses_ambiguous_names():
    index = PlaceIndex()
    index.add("WASHINGTON", "PA", Point(40.17, -80.25))
    index.add("WASHINGTON", "PA", Point(41.90, -76.40))  # ~200 miles away

    with pytest.raises(AmbiguousPlace):
        index.lookup("Washington", "PA")


def test_unambiguous_compares_every_pair():
    west, middle, east = Point(40.0, -80.40), Point(40.0, -80.0), Point(40.0, -79.60)

    assert unambiguous([middle, west]) == middle  # ~21 miles apart
    assert unambiguous([middle, west, east]) is None  # west to east is ~42 miles
    assert unambiguous([]) is None


def test_read_census_gazetteer_prefers_incorporated_places():
    text = CENSUS_HEADER + (
        "IN|1|Marion city|40.549986|-85.66042      \n"
        "IN|2|Marion CDP|39.589618|-85.755854      \n"
        "GA|3|Augusta-Richmond County consolidated government (balance)|33.36|-82.07\n"
    )
    index = read_census_gazetteer(io.StringIO(text))
    geocoder = Geocoder(("census", source) for source in (index.names, index.cdps, index.aliases))

    assert geocoder.geocode("Marion", "IN") == Match(Point(40.549986, -85.66042), "census")
    assert geocoder.geocode("Augusta", "GA") == Match(Point(33.36, -82.07), "census")


def geonames_row(name, code, state, feature_class="P", lat="40.0", lng="-78.0"):
    columns = ["1", name, name, "", lat, lng, feature_class, code, "US", "", state]
    return "\t".join([*columns, "", "", "", "0", "", "300", "America/New_York", "2024-01-01"])


def test_read_geonames_keeps_only_populated_places():
    text = "\n".join(
        [
            geonames_row("Breezewood", "PPL", "PA"),
            geonames_row("Old Town", "PPLQ", "PA"),  # abandoned
            geonames_row("Breezewood Reservoir", "RSV", "PA", feature_class="H"),
        ]
    )
    index = read_geonames(io.StringIO(text))

    assert index.lookup("Breezewood", "PA") == Point(40.0, -78.0)
    assert index.lookup("Old Town", "PA") is None
    assert index.lookup("Breezewood Reservoir", "PA") is None


def test_geocoder_tries_sources_in_order():
    first, second = PlaceIndex(), PlaceIndex()
    second.add("BREEZEWOOD", "PA", Point(40.0, -78.0))
    geocoder = Geocoder([("gazetteer", first), ("geonames", second)])

    assert geocoder.geocode("Breezewood", "PA") == Match(Point(40.0, -78.0), "geonames")
    assert geocoder.geocode("Nowhere", "PA") is None


def test_geocoder_stops_at_an_ambiguous_name():
    strong, weak = PlaceIndex(), PlaceIndex()
    strong.add("MARION", "OH", Point(40.59, -83.13))
    strong.add("MARION", "OH", Point(39.20, -81.50))  # ~130 miles away
    weak.add("MARION", "OH", Point(39.20, -81.50))
    geocoder = Geocoder([("gazetteer", strong), ("geonames", weak)])

    assert geocoder.geocode("Marion", "OH") is None


def nominatim_result(lat, lon, state):
    return {"lat": str(lat), "lon": str(lon), "address": {"ISO3166-2-lvl4": f"US-{state}"}}


@pytest.fixture
def no_sleep(monkeypatch):
    sleeps = []
    monkeypatch.setattr(geocoding.time, "sleep", sleeps.append)
    return sleeps


@respx.mock
def test_nominatim_returns_in_state_result_and_caches_it(tmp_path, no_sleep):
    cache = tmp_path / "cache.json"
    route = respx.get(NominatimLookup.URL).respond(
        json=[nominatim_result(39.0, -77.0, "VA"), nominatim_result(36.2, -86.8, "TN")]
    )
    nominatim = NominatimLookup(cache, min_interval=0)

    assert nominatim.lookup("Joelton", "TN") == Point(36.2, -86.8)
    assert nominatim.lookup("Joelton", "TN") == Point(36.2, -86.8)
    assert NominatimLookup(cache).lookup("Joelton", "TN") == Point(36.2, -86.8)

    assert route.call_count == 1
    request = route.calls.last.request
    assert request.headers["User-Agent"] == NominatimLookup.USER_AGENT
    assert request.url.params["q"] == "Joelton, TN, USA"
    assert request.url.params["countrycodes"] == "us"
    assert json.loads(cache.read_text()) == {"Joelton, TN": [36.2, -86.8]}


@respx.mock
@pytest.mark.parametrize(
    "results",
    [
        [],
        [{"lat": "36.0", "lon": "-86.0", "address": {}}],
        [nominatim_result(39.60, -79.70, "WV"), nominatim_result(38.20, -80.80, "WV")],
    ],
    ids=["not-found", "no-state", "ambiguous"],
)
def test_nominatim_caches_no_answer(tmp_path, no_sleep, results):
    cache = tmp_path / "cache.json"
    route = respx.get(NominatimLookup.URL).respond(json=results)
    nominatim = NominatimLookup(cache, min_interval=0)

    assert nominatim.lookup("Mount Nebo", "WV") is None
    assert nominatim.lookup("Mount Nebo", "WV") is None
    assert route.call_count == 1
    assert json.loads(cache.read_text()) == {"Mount Nebo, WV": None}


@respx.mock
def test_nominatim_retries_rate_limits_and_timeouts(tmp_path, no_sleep):
    route = respx.get(NominatimLookup.URL).mock(
        side_effect=[
            httpx.ReadTimeout("slow"),
            httpx.Response(429),
            httpx.Response(200, json=[nominatim_result(40.0, -78.0, "PA")]),
        ]
    )
    nominatim = NominatimLookup(tmp_path / "cache.json", min_interval=1)

    assert nominatim.lookup("Breezewood", "PA") == Point(40.0, -78.0)
    assert route.call_count == 3
    assert [s for s in no_sleep if s >= 2] == [2, 4]  # backoff between attempts


@respx.mock
def test_nominatim_gives_up_without_caching(tmp_path, no_sleep):
    cache = tmp_path / "cache.json"
    respx.get(NominatimLookup.URL).respond(503)
    nominatim = NominatimLookup(cache, min_interval=0)

    with pytest.raises(httpx.HTTPStatusError):
        nominatim.lookup("Breezewood", "PA")
    assert not cache.exists()


def test_nominatim_waits_between_requests(tmp_path, no_sleep, monkeypatch):
    clock = iter([100.0, 100.2, 100.3, 101.5])  # before/after each request
    monkeypatch.setattr(geocoding.time, "monotonic", lambda: next(clock))
    with respx.mock:
        respx.get(NominatimLookup.URL).respond(json=[])
        nominatim = NominatimLookup(tmp_path / "cache.json", min_interval=1)
        nominatim.lookup("A", "PA")
        nominatim.lookup("B", "PA")

    assert no_sleep == [pytest.approx(0.9)]  # last request ended at 100.2


def test_geocode_sources_match_model_choices():
    assert {geocoding.GAZETTEER, geocoding.GEONAMES, geocoding.NOMINATIM} == set(
        Station.GeocodeSource.values
    )


def test_geocode_stations_looks_up_each_city_once():
    calls = []

    class CountingIndex(PlaceIndex):
        def lookup(self, city, state):
            calls.append((city, state))
            return super().lookup(city, state)

    index = CountingIndex()
    index.add("TOMAH", "WI", Point(43.98, -90.50))

    stations = [
        StationRecord(1, "A", "I-94", "Tomah", "WI", None, Decimal("3.1")),
        StationRecord(2, "B", "I-94", "Tomah", "WI", 5, Decimal("3.2"), duplicate_count=2),
        StationRecord(3, "C", "I-1", "Nowhere", "WI", None, Decimal("3.3")),
        StationRecord(4, "D", "I-94", "TOMAH", "WI", None, Decimal("3.4")),
        StationRecord(5, "E", "I-1", "NOWHERE", "WI", None, Decimal("3.5")),
    ]

    geocoded, report = geocode_stations(stations, Geocoder([("gazetteer", index)]))

    assert calls == [("Tomah", "WI"), ("Nowhere", "WI")]
    assert geocoded[1] == GeocodedStation(
        **vars(stations[1]), lat=43.98, lng=-90.50, geocode_source="gazetteer"
    )
    assert [s.opis_id for s in geocoded] == [1, 2, 4]
    assert report.by_source == {"gazetteer": 3}
    assert report.unmatched == {("Nowhere", "WI"): [stations[2], stations[4]]}


OVERRIDES_HEADER = "city,state,lat,lng,source,reason\n"
WILMINGTON = "Wilmington,IL,41.319383,-88.160248,gazetteer,On I-55 exit 240\n"


def test_candidates_carry_source_labels():
    places = read_census_gazetteer(
        io.StringIO(
            CENSUS_HEADER
            + "IL|1|Wilmington village|39.48|-90.48\nIL|2|Wilmington city|41.32|-88.16\n"
        )
    )
    geonames = read_geonames(io.StringIO(geonames_row("Wilmington", "PPL", "IL", lat="41.3")))
    geocoder = Geocoder([("gazetteer", places.names), ("geonames", geonames)])

    assert geocoder.candidates("Wilmington", "IL") == [
        ("gazetteer", geocoding.Candidate(Point(39.48, -90.48), "Wilmington village")),
        ("gazetteer", geocoding.Candidate(Point(41.32, -88.16), "Wilmington city")),
        (
            "geonames",
            geocoding.Candidate(Point(41.3, -78.0), "Wilmington (PPL, county , geonameid 1)"),
        ),
    ]


def test_read_overrides_keys_rows_like_a_lookup():
    overrides = geocoding.read_overrides(io.StringIO(OVERRIDES_HEADER + WILMINGTON))

    assert overrides == {
        ("WILMINGTON", "IL"): geocoding.Override(
            "Wilmington",
            "IL",
            Match(Point(41.319383, -88.160248), "gazetteer"),
            "On I-55 exit 240",
        )
    }


@pytest.mark.parametrize(
    ("row", "problem"),
    [
        (",IL,41.3,-88.1,gazetteer,why", "missing city"),
        ("Toronto,ON,43.6,-79.3,gazetteer,why", "state is not in the contiguous USA"),
        ("Wilmington,IL,41.3,-88.1,guess,why", "source must be one of"),
        ("Wilmington,IL,41.3,-88.1,gazetteer, ", "missing reason"),
        ("Wilmington,IL,-88.1,41.3,gazetteer,why", "outside the contiguous USA"),
        ("Wilmington,IL,abc,-88.1,gazetteer,why", "lat and lng must be numbers"),
        ("WILMINGTON,IL,41.3,-88.1,gazetteer,why", "line 3: duplicate of Wilmington, IL"),
        ("Tomah,WI", "line 3: source must be one of"),  # short row
        ("Tomah,WI,,,gazetteer,why", "line 3: lat and lng must be numbers"),
    ],
)
def test_read_overrides_rejects_bad_rows(row, problem):
    with pytest.raises(ValueError, match=problem):
        geocoding.read_overrides(io.StringIO(OVERRIDES_HEADER + WILMINGTON + row + "\n"))


def test_read_overrides_requires_every_column():
    with pytest.raises(ValueError, match="missing columns"):
        geocoding.read_overrides(io.StringIO("city,state,lat,lng\n"))


def test_overrides_win_over_ambiguous_sources():
    index = PlaceIndex()
    index.add("WILMINGTON", "IL", Point(39.48, -90.48))
    index.add("WILMINGTON", "IL", Point(41.32, -88.16))
    overrides = geocoding.read_overrides(
        io.StringIO(OVERRIDES_HEADER + WILMINGTON + "Lewis,NY,44.3,-73.5,gazetteer,On I-87\n")
    )
    geocoder = Geocoder([("gazetteer", index)], overrides)
    station = StationRecord(1, "PETRO", "I-55, EXIT 240", "WILMINGTON", "IL", None, Decimal("3"))

    geocoded, report = geocode_stations([station], geocoder)

    assert (geocoded[0].lat, geocoded[0].lng) == (41.319383, -88.160248)
    assert {o.city: n for o, n in report.overridden.items()} == {"Wilmington": 1}


def test_override_sources_match_model_choices():
    assert set(Station.GeocodeSource.values) == geocoding.SOURCES


def test_check_overrides_in_state_rejects_coordinates_from_another_state():
    illinois = PlaceIndex()
    illinois.add("CHICAGO", "IL", Point(41.88, -87.63))
    illinois.add("CAIRO", "IL", Point(37.00, -89.18))
    illinois.add("QUINCY", "IL", Point(39.93, -91.41))
    extents = geocoding.state_extents(illinois)
    good = geocoding.read_overrides(io.StringIO(OVERRIDES_HEADER + WILMINGTON))
    pasted = geocoding.read_overrides(
        io.StringIO(OVERRIDES_HEADER + "Wilmington,IL,39.77,-86.15,gazetteer,why\n")
    )

    geocoding.check_overrides_in_state(good, extents)
    with pytest.raises(
        ValueError, match=r"Wilmington, IL: coordinates 39\.77, -86\.15 are outside IL"
    ):
        geocoding.check_overrides_in_state(pasted, extents)
