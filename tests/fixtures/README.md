# Recorded provider responses

Real responses from the routing and geocoding providers, replayed in tests
with respx so no test calls the internet (pytest-socket blocks it). Each
file is the raw response body for one scenario. The recorder makes the
requests with the app's own clients (`routing.clients`), so a fixture is
always the answer to exactly what the app sends.

## Routes (`routes/`)

| Scenario | Route | Why |
|---|---|---|
| `chicago_los_angeles` | Chicago, IL → Los Angeles, CA | a long route ending in California, which has few stations |
| `new_york_miami` | New York, NY → Miami, FL | East Coast, dense stations |
| `dallas_houston` | Dallas, TX → Houston, TX | short: one stop near the origin |
| `seattle_boston` | Seattle, WA → Boston, MA | the longest route, for performance tests |

| Folder | Provider | Request |
|---|---|---|
| `routes/ors/` | OpenRouteService at `api.heigit.org/openrouteservice`, `driving-hgv` (truck) | `POST /v2/directions/driving-hgv/geojson`, `instructions: false` |
| `routes/osrm/` | public OSRM server, car profile (fallback) | `GET /route/v1/driving/…?overview=full&geometries=geojson&steps=false` |

## Geocoding (`geocoding/ors/`)

OpenRouteService geocoding at `api.heigit.org/pelias/v1`:
`GET /search?text=…&boundary.country=US&size=1`.

| Scenario | Query | Answer |
|---|---|---|
| `address` | 1600 Pennsylvania Ave, Washington DC | an address in DC |
| `no_match` | qwxzv plorkt | no features |
| `region` | Texas | the whole state: too vague for a trip |
| `outside` | Honolulu | a place in Hawaii: outside the contiguous USA |

## Re-recording

ORS needs `ORS_API_KEY` in `.env`; the key never appears in a file:

    docker compose run --rm web python -m scripts.record_route_fixtures

Every ORS route file's `metadata.system_message` says that
api.openrouteservice.org is deprecated. The new host sends that notice too
(the old host now answers 410 Gone), so it does not mean the file came from
the old host.

Routes recorded on 2026-12-11; geocoding answers on 2026-12-11. Road
networks and map data change, so a re-recorded answer can differ slightly;
tests should not depend on exact mileages.
