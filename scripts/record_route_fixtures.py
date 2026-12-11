"""Record real routing responses as test fixtures.

Tests never call the routing providers: they replay these files with respx.
Run this inside the dev container to (re)record them:

    docker compose run --rm web python -m scripts.record_route_fixtures

Each scenario is requested from OpenRouteService (``driving-hgv``, the
truck profile; needs ``ORS_API_KEY`` in ``.env``) and from the public OSRM
server (the fallback; no key), exactly as the routing clients request it.
Endpoints and the key come from the Django settings (``ORS_BASE_URL``,
``OSRM_BASE_URL``, ``ORS_API_KEY``). The raw response bodies are written to
``tests/fixtures/routes/<provider>/``. ORS is skipped without a key. The key
is sent in a header only; it never appears in a fixture (the script checks).
"""

import argparse
import json
import os
import sys
from pathlib import Path
from typing import NamedTuple

import httpx
from django.conf import settings

# Settings load lazily, on first use, so this only has to precede that.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = ROOT / "tests" / "fixtures" / "routes"
USER_AGENT = "fuel-route-planner/1.0 (test fixture recorder)"
TIMEOUT = httpx.Timeout(60.0)


class LatLng(NamedTuple):
    lat: float
    lng: float


# City centres; the scenarios the test plan names.
SCENARIOS: dict[str, tuple[LatLng, LatLng]] = {
    "chicago_los_angeles": (LatLng(41.8781, -87.6298), LatLng(34.0522, -118.2437)),
    "new_york_miami": (LatLng(40.7128, -74.0060), LatLng(25.7617, -80.1918)),
    "dallas_houston": (LatLng(32.7767, -96.7970), LatLng(29.7604, -95.3698)),
    "seattle_boston": (LatLng(47.6062, -122.3321), LatLng(42.3601, -71.0589)),
}


def ors_request(client: httpx.Client, start: LatLng, end: LatLng) -> httpx.Response:
    return client.post(
        f"{settings.ORS_BASE_URL}/v2/directions/driving-hgv/geojson",
        headers={"Authorization": settings.ORS_API_KEY},
        # ORS takes [lng, lat] pairs.
        json={"coordinates": [[start.lng, start.lat], [end.lng, end.lat]], "instructions": False},
    )


def osrm_request(client: httpx.Client, start: LatLng, end: LatLng) -> httpx.Response:
    return client.get(
        f"{settings.OSRM_BASE_URL}/route/v1/driving/{start.lng},{start.lat};{end.lng},{end.lat}",
        params={"overview": "full", "geometries": "geojson", "steps": "false"},
    )


PROVIDERS = {"ors": ors_request, "osrm": osrm_request}


def record(provider: str, names: list[str], output: Path) -> int:
    """Write one fixture per scenario; return how many were written."""
    key = settings.ORS_API_KEY
    if provider == "ors" and not key:
        print("ors: skipped (no ORS_API_KEY)", file=sys.stderr)
        return 0
    folder = output / provider
    folder.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT}) as client:
        for name in names:
            response = PROVIDERS[provider](client, *SCENARIOS[name])
            response.raise_for_status()
            body = response.json()
            text = json.dumps(body, separators=(",", ":")) + "\n"
            if key and key in text:
                raise RuntimeError(f"{provider} {name}: the API key appears in the response")
            (folder / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")
            print(f"{provider}: {name} ({len(text) / 1024:.0f} KiB)")
    return len(names)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record routing responses as test fixtures.")
    parser.add_argument("--provider", choices=[*PROVIDERS, "all"], default="all")
    parser.add_argument("--scenario", choices=SCENARIOS, action="append", dest="scenarios")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)

    providers = list(PROVIDERS) if args.provider == "all" else [args.provider]
    names = args.scenarios or list(SCENARIOS)
    # Fail when any requested provider was skipped, so a run without a key
    # cannot quietly refresh one provider and leave the other stale.
    written = [record(provider, names, args.output) for provider in providers]
    return 0 if all(written) else 1


if __name__ == "__main__":
    raise SystemExit(main())
