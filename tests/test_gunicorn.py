"""The gunicorn settings the production-like stack runs with."""

import runpy
from pathlib import Path

from routing.clients.http import TIMEOUT

CONFIG = runpy.run_path(str(Path(__file__).resolve().parent.parent / "gunicorn.conf.py"))
# Provider calls one trip can wait on: geocoding the start and the finish,
# ORS, then the OSRM fallback.
PROVIDER_CALLS = 4
CONNECT_ATTEMPTS = 2  # the HTTP transport retries a failed connection once


def test_a_worker_outlasts_the_slowest_planning_request():
    slowest_call = CONNECT_ATTEMPTS * TIMEOUT.connect + TIMEOUT.read

    assert CONFIG["timeout"] > PROVIDER_CALLS * slowest_call


def test_requests_are_logged_by_the_app_not_by_gunicorn():
    # gunicorn's access log would repeat each request the app logs.
    assert CONFIG["accesslog"] is None
