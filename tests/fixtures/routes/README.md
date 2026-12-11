# Recorded routing responses

Real responses from the routing providers, replayed in tests with respx so
no test calls the internet (pytest-socket blocks it). Each file is the raw
response body for one scenario, requested exactly as the routing clients
request it.

| Scenario | Route | Why |
|---|---|---|
| `chicago_los_angeles` | Chicago, IL → Los Angeles, CA | a long route ending in California, which has few stations |
| `new_york_miami` | New York, NY → Miami, FL | East Coast, dense stations |
| `dallas_houston` | Dallas, TX → Houston, TX | short: one stop near the origin |
| `seattle_boston` | Seattle, WA → Boston, MA | the longest route, for performance tests |

| Folder | Provider | Request |
|---|---|---|
| `ors/` | OpenRouteService at `api.heigit.org/openrouteservice`, `driving-hgv` (truck) | `POST /v2/directions/driving-hgv/geojson`, `instructions: false` |
| `osrm/` | public OSRM server, car profile (fallback) | `GET /route/v1/driving/…?overview=full&geometries=geojson&steps=false` |

To re-record (ORS needs `ORS_API_KEY` in `.env`; the key never appears in
a file):

    docker compose run --rm web python -m scripts.record_route_fixtures

Every ORS file's `metadata.system_message` says that api.openrouteservice.org
is deprecated. The new host sends that notice too (the old host now answers
410 Gone), so it does not mean the file came from the old host.

Recorded on 2026-12-11. Road networks change, so a re-recorded route can
differ slightly; tests should not depend on exact mileages.
