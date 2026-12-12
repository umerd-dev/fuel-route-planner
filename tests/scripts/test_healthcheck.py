"""The container healthcheck (scripts/healthcheck.py)."""

import http.client
from unittest import mock
from urllib.error import HTTPError

import pytest
from django.urls import reverse

from scripts.healthcheck import URL, host_header, main


@pytest.mark.parametrize(
    ("allowed", "host"),
    [
        ("localhost,127.0.0.1", "localhost"),
        ("fuel.example.com", "fuel.example.com"),
        (".example.com,localhost", "example.com"),
        ("*", "localhost"),
        ("", "localhost"),
    ],
)
def test_the_host_sent_is_one_the_app_allows(allowed, host):
    assert host_header(allowed) == host


@pytest.mark.filterwarnings("ignore:No directory at:UserWarning")  # no collectstatic
@pytest.mark.django_db(transaction=True)
def test_healthy_when_the_app_answers(live_server, make_station, monkeypatch):
    monkeypatch.setenv("DJANGO_ALLOWED_HOSTS", "localhost")
    make_station(1, -93.6, 41.6)

    assert main(live_server.url + reverse("health")) == 0


def test_unhealthy_when_the_app_answers_an_error():
    error = HTTPError(URL, 503, "Service Unavailable", {}, None)
    with mock.patch("urllib.request.urlopen", side_effect=error):
        assert main() == 1


@pytest.mark.parametrize(
    "failure",
    [
        http.client.RemoteDisconnected("closed"),
        http.client.BadStatusLine("x"),
        ConnectionResetError(),
    ],
)
def test_unhealthy_when_the_connection_drops(failure, capsys):
    with mock.patch("urllib.request.urlopen", side_effect=failure):
        assert main() == 1
    assert capsys.readouterr().err.startswith("unhealthy:")  # one line, no traceback


def test_unhealthy_when_nothing_answers():
    assert main("http://127.0.0.1:9/api/v1/health/") == 1
