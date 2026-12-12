"""One log line per request: what was asked, and what the plan cost."""

import json
import logging
from unittest import mock

import pytest
import respx

from config.logging import JsonFormatter, PlainFormatter
from tests.api.helpers import HEALTH_URL, MAP_URL, ROUTE_URL, plan

ADDRESS = "1600 Main Street, Springfield"


@pytest.fixture
def request_log(caplog):
    caplog.set_level(logging.DEBUG, logger="fuel.requests")

    def lines() -> list[dict]:
        return [
            json.loads(JsonFormatter().format(record))
            for record in caplog.records
            if record.name == "fuel.requests"
        ]

    return lines


@pytest.mark.usefixtures("station_dataset", "db")
@respx.mock
def test_a_plan_logs_what_it_cost(api, ors_route, request_log):
    ors_route()

    plan(api)

    (line,) = request_log()
    assert line["level"] == "INFO"
    assert line["message"] == "POST /api/v1/route/ 200"
    expected = {
        "method": "POST",
        "path": ROUTE_URL,
        "status": 200,
        "provider": "OpenRouteService",
        "routing_api_calls": 1,
        "geocoding_api_calls": 0,
        "route_cache_hit": False,
        "stops": 13,
    }
    assert {key: line[key] for key in expected} == expected
    assert line["duration_ms"] >= line["plan_ms"] > 0


def test_a_failure_logs_its_code(api, request_log):
    api.post(ROUTE_URL, {"start": "Chicago, IL"}, format="json")
    api.get(MAP_URL, {"start": "Chicago, IL"})

    assert [(line["status"], line["error"]) for line in request_log()] == [
        (400, "validation_error"),
        (400, "validation_error"),
    ]


@pytest.mark.usefixtures("no_geocoder_match")
@respx.mock
def test_what_was_asked_is_logged_to_replay_it(api, request_log):
    asked = {"start": ADDRESS, "finish": "Chicago, IL"}

    api.get(MAP_URL, asked)
    api.post(ROUTE_URL, asked, format="json")

    map_line, api_line = request_log()
    assert map_line["path"] == MAP_URL and map_line["query"] == asked
    assert "query" not in api_line  # the API takes its trip in the body
    for line in (map_line, api_line):
        assert line["error"] == "location_not_found"  # failed, and logged
        trip = line["trip"]
        assert (trip["start"], trip["finish"]) == (ADDRESS, "Chicago, IL")
        assert {"start_fuel_gallons", "max_detour_miles"} <= trip.keys()


@pytest.mark.usefixtures("station_dataset", "db")
def test_a_passing_healthcheck_is_quiet(api, request_log):
    assert api.get(HEALTH_URL).status_code == 200
    with mock.patch("routing.views.Station.objects.filter") as stations:
        stations.return_value.count.return_value = 0
        assert api.get(HEALTH_URL).status_code == 503

    lines = request_log()
    assert [(line["status"], line["level"]) for line in lines] == [(200, "DEBUG"), (503, "INFO")]
    assert lines[1]["error"] == "no_stations"


def test_formatters_write_only_the_fields():
    record = logging.LogRecord("fuel.requests", logging.INFO, __file__, 1, "GET /x 200", (), None)
    record.fields = {"status": 200, "route_cache_hit": True}
    record.request = "<WSGIRequest: GET '/x?start=Springfield'>"  # as Django attaches it

    line = JsonFormatter().format(record)
    plain = PlainFormatter("%(message)s").format(record)

    assert json.loads(line)["route_cache_hit"] is True
    assert "WSGIRequest" not in line
    assert plain == "GET /x 200 status=200 route_cache_hit=True"
