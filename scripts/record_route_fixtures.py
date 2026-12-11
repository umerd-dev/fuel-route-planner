"""Record real routing and geocoding responses as test fixtures.

Tests never call the providers: they replay these files with respx. Run
this inside the dev container to (re)record them:

    docker compose run --rm web python -m scripts.record_route_fixtures

The requests are made by the app's own clients (``routing.clients``), so a
fixture is always the answer to exactly what the app sends. Providers:

- ``ors``: OpenRouteService truck routes (``driving-hgv``); needs
  ``ORS_API_KEY`` in ``.env``.
- ``osrm``: the public OSRM server (the fallback); no key.
- ``ors-geocode``: OpenRouteService geocoding; needs the key.

Endpoints and the key come from the Django settings. Raw response bodies
are written under ``tests/fixtures/routes/<provider>/`` and
``tests/fixtures/geocoding/ors/``. A provider that needs a key is skipped
without one, and the run then exits 1. The key is sent in a header only;
it never appears in a fixture (the script checks).
"""

import argparse
import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from django.conf import settings

from routing.clients.http import build_http_client
from routing.clients.ors import OrsGeocodingClient, OrsRoutingClient
from routing.clients.osrm import OsrmRoutingClient
from stations.geocoding import Point

# Settings load lazily, on first use, so this only has to precede that.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = ROOT / "tests" / "fixtures"
TIMEOUT = httpx.Timeout(60.0)  # recording is not latency-sensitive

# City centres; the scenarios the test plan names.
ROUTES: dict[str, tuple[Point, Point]] = {
    "chicago_los_angeles": (Point(41.8781, -87.6298), Point(34.0522, -118.2437)),
    "new_york_miami": (Point(40.7128, -74.0060), Point(25.7617, -80.1918)),
    "dallas_houston": (Point(32.7767, -96.7970), Point(29.7604, -95.3698)),
    "seattle_boston": (Point(47.6062, -122.3321), Point(42.3601, -71.0589)),
}
# One query per kind of answer the resolver handles.
GEOCODES: dict[str, str] = {
    "address": "1600 Pennsylvania Ave, Washington DC",
    "no_match": "qwxzv plorkt",
    "region": "Texas",
    "outside": "Honolulu",
}


def ors_route(http: httpx.Client, scenario: tuple[Point, Point]) -> object:
    return OrsRoutingClient(settings.ORS_API_KEY, settings.ORS_BASE_URL, http).route(*scenario)


def osrm_route(http: httpx.Client, scenario: tuple[Point, Point]) -> object:
    return OsrmRoutingClient(settings.OSRM_BASE_URL, http).route(*scenario)


def ors_geocode(http: httpx.Client, text: str) -> object:
    return OrsGeocodingClient(settings.ORS_API_KEY, settings.ORS_GEOCODE_URL, http).geocode(text)


@dataclass(frozen=True)
class Provider:
    folder: str
    scenarios: dict[str, Any]
    call: Callable[[httpx.Client, Any], object]
    needs_key: bool


PROVIDERS = {
    "ors": Provider("routes/ors", ROUTES, ors_route, needs_key=True),
    "osrm": Provider("routes/osrm", ROUTES, osrm_route, needs_key=False),
    "ors-geocode": Provider("geocoding/ors", GEOCODES, ors_geocode, needs_key=True),
}


class Capture:
    """Response hook keeping the body of the last response."""

    content = b""

    def __call__(self, response: httpx.Response) -> None:
        self.content = response.read()


def record(name: str, scenarios: list[str], output: Path) -> bool:
    """Write one fixture per scenario; False if the provider was skipped."""
    provider = PROVIDERS[name]
    key = settings.ORS_API_KEY
    if provider.needs_key and not key:
        print(f"{name}: skipped (no ORS_API_KEY)", file=sys.stderr)
        return False
    folder = output / provider.folder
    folder.mkdir(parents=True, exist_ok=True)
    capture = Capture()
    with build_http_client() as http:
        http.timeout = TIMEOUT
        http.event_hooks["response"] = [capture]
        for scenario in scenarios:
            provider.call(http, provider.scenarios[scenario])
            text = json.dumps(json.loads(capture.content), separators=(",", ":")) + "\n"
            if key and key in text:
                raise RuntimeError(f"{name} {scenario}: the API key appears in the response")
            (folder / f"{scenario}.json").write_text(text, encoding="utf-8", newline="\n")
            print(f"{name}: {scenario} ({len(text) / 1024:.0f} KiB)")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record provider responses as test fixtures.")
    parser.add_argument("--provider", choices=[*PROVIDERS, "all"], default="all")
    parser.add_argument(
        "--scenario", choices=[*ROUTES, *GEOCODES], action="append", dest="scenarios"
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)

    names = list(PROVIDERS) if args.provider == "all" else [args.provider]
    written = []
    for name in names:
        chosen = [s for s in PROVIDERS[name].scenarios if not args.scenarios or s in args.scenarios]
        if chosen:
            written.append(record(name, chosen, args.output))
        elif args.provider != "all":
            known = ", ".join(PROVIDERS[name].scenarios)
            print(f"{name}: no scenario given is one of its own ({known})", file=sys.stderr)
    # Fail when nothing matched or a requested provider was skipped, so a run
    # without a key cannot quietly refresh one provider and leave another stale.
    return 0 if written and all(written) else 1


if __name__ == "__main__":
    raise SystemExit(main())
