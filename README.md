# fuel-route-planner

[![CI](https://github.com/umerd-dev/fuel-route-planner/actions/workflows/ci.yml/badge.svg)](https://github.com/umerd-dev/fuel-route-planner/actions/workflows/ci.yml)

A Django API that finds the cheapest places to refuel on a US road trip. Give it a start and a finish, and it maps the route, picks the fuel stops for a truck with a 500-mile range, and tells you what the fuel will cost at 10 miles per gallon.

![The Chicago to Los Angeles plan on the map page: the route, 13 numbered fuel stops and the total fuel cost of $613.57](docs/images/map-chicago-los-angeles.png)

Built with Django 6, GeoDjango and PostGIS, and Django REST Framework, all running in Docker.

## Quick start

You need only [Docker](https://docs.docker.com/get-docker/) with Compose. Python, PostgreSQL and GDAL all run inside the containers.

```sh
git clone https://github.com/umerd-dev/fuel-route-planner.git
cd fuel-route-planner
cp .env.example .env          # optional: add a free ORS_API_KEY (see below)
docker compose up --build
```

The first start builds the image, which takes a few minutes, then applies the migrations and loads the stations (about 6,600) into PostGIS. Later starts skip the load while the station file is unchanged. Then open:

| | |
|---|---|
| http://localhost:8000/api/docs/ | Swagger UI: try the API in the browser |
| http://localhost:8000/api/v1/route/map/ | The map page: plan a trip and see it on a map |
| http://localhost:8000/api/v1/health/ | Health check |

Or plan a trip from the command line:

```sh
curl -X POST http://localhost:8000/api/v1/route/ \
  -H "Content-Type: application/json" \
  -d '{"start": "Chicago, IL", "finish": "Los Angeles, CA"}'
```

### Routing key (optional)

Routes come from [OpenRouteService](https://openrouteservice.org/) (ORS) with its truck profile. A key is free: [sign up](https://openrouteservice.org/dev/#/signup), then put it in `.env` as `ORS_API_KEY` and run `docker compose up` again, which recreates the container with the key. Its free plan has daily and per-minute quotas that are ample for trying the API ([plans](https://openrouteservice.org/plans/)).

Without a key the app still works:
- Routes come from the public [OSRM](https://project-osrm.org/) server, which has only a car profile. The response's `routing_profile` says which one was used.
- Places must be `"City, ST"` or `"lat,lng"`, which the app resolves itself. Street addresses need the ORS geocoder.

## Using the API

### Plan a trip: `POST /api/v1/route/`

| Field | Required | Description |
|---|---|---|
| `start`, `finish` | yes | A US place: `"City, ST"` (such as `"Chicago, IL"`), `"lat,lng"` (such as `"41.88,-87.63"`) or an address. It must be in the 48 contiguous states or DC. |
| `start_fuel_gallons` | no | Fuel in the tank at the start, from 0 to 50 (a full tank). Default 0: the truck fills up at the cheapest station near the start. |
| `max_detour_miles` | no | How far off the route a station may be, from 0.1 to 25 miles. Default 5. |

The response for Chicago to Los Angeles, with the committed price file (shortened; asked a second time, so the route came from the cache):

```json
{
  "start": {"query": "Chicago, IL", "label": "Chicago, IL", "lat": 41.837045, "lng": -87.684939, "source": "gazetteer"},
  "finish": {"query": "Los Angeles, CA", "label": "Los Angeles, CA", "lat": 34.019394, "lng": -118.410825, "source": "gazetteer"},
  "distance_miles": 2015.7,
  "duration_hours": 38.38,
  "routing_provider": "OpenRouteService",
  "routing_profile": "driving-hgv",
  "vehicle": {"range_miles": 500, "mpg": 10, "tank_gallons": "50.0"},
  "fuel_stops": [
    {
      "sequence": 1,
      "opis_id": 72438,
      "name": "QUIKTRIP #7208",
      "address": "I-290 EXIT 18A",
      "city": "Bellwood",
      "state": "IL",
      "lat": 41.882901,
      "lng": -87.87617,
      "mile_marker": 13.0,
      "off_route_miles": 0.88,
      "price_per_gallon": "3.079",
      "fuel_on_arrival_gallons": "0.000",
      "gallons": "30.850",
      "cost": "94.99"
    }
  ],
  "total_gallons": "200.274",
  "total_fuel_cost": "613.57",
  "geojson": {"type": "FeatureCollection", "features": ["..."]},
  "map_url": "http://localhost:8000/api/v1/route/map/?start=Chicago%2C+IL&finish=Los+Angeles%2C+CA&start_fuel_gallons=0&max_detour_miles=5",
  "meta": {
    "routing_api_calls": 0,
    "geocoding_api_calls": 0,
    "route_cache_hit": true,
    "stations_considered": 193,
    "timings_ms": {"locations": 0.1, "routing": 1.3, "stations": 21.8, "optimizer": 5.4, "total": 28.6},
    "assumptions": ["500-mile range at 10 mpg (50-gallon tank).", "..."]
  }
}
```

- **The plan:** `fuel_stops` lists where to stop, in order: how much fuel is in the tank on arrival, how many gallons to buy and what they cost. `total_fuel_cost` is the answer to "how much will the fuel cost".
- **The map:** `geojson` holds the route, the start, the finish and the stops, ready for any map library. `map_url` opens the same plan on the map page.
- **What it cost:** `meta` shows the provider calls made (0 when the route is cached) and the time each step took. It also states the assumptions behind the plan.
- **Money and gallons** are decimal strings, so no precision is lost to floating point.

The full schema, with every field described, is in Swagger UI at `/api/docs/`, and as OpenAPI at `/api/schema/`.

### The map page: `GET /api/v1/route/map/`

The same fields as query parameters, such as `/api/v1/route/map/?start=Chicago, IL&finish=Los Angeles, CA`. It shows the route and the numbered stops on a Leaflet map, with the plan beside it. Without parameters it shows a form. It runs the same planner as the API, so a trip planned in one is cached for the other.

### Postman

[`postman/`](postman/) has a collection and a `local` environment. Import both into Postman, select **local** and run the collection: every request has tests, and the collection's description says what they check. A trip plan's **Visualize** tab draws it on a map. The same run works from the command line with [newman](https://github.com/postmanlabs/newman):

```sh
npx newman run postman/fuel-route-planner.postman_collection.json -e postman/local.postman_environment.json
```

On a fresh cache a run makes three routing calls. It plans about ten trips, and the app allows 20 a minute from one address, so wait a minute before running it again. The collection file is the source: edit it in Postman and export it over the file.

### Errors

Every error has the same shape, with a stable `code` to match on:

```json
{"error": {"code": "validation_error", "message": "The request is not valid.",
           "details": {"finish": ["This field is required."], "max_detour_miles": ["Ensure this value is at most 25."]}}}
```

| Status | Code | When |
|---|---|---|
| 400 | `validation_error` | A field is missing or out of range, or the start and finish are the same place. `details` names each field. |
| 422 | `location_not_found` | No source knows the place. |
| 422 | `location_outside_usa` | The place is outside the contiguous United States, such as `"Toronto, ON"` or `"Honolulu, HI"`. |
| 422 | `no_route_found` | There is no driving route between the two places. |
| 422 | `no_feasible_fuel_plan` | No plan reaches the finish. `details.reason` says why: `no_station_near_origin` (with an empty tank, no station within 25 miles of the start) or `gap_exceeds_range` (a stretch of the route with no station within the truck's range). `details` also gives the gap's start and end miles. |
| 429 | `throttled` | Too many plans from one address. `Retry-After` gives the seconds to wait. |
| 502 | `routing_provider_error`, `geocoding_provider_error` | A provider failed. |
| 503 | `database_unavailable` | The database is down. |
| 504 | `routing_provider_timeout`, `geocoding_provider_timeout` | A provider didn't answer in time. |
| 500 | `internal_error` | An unexpected error; it is logged with its traceback. |

## How it works

[Architecture](docs/architecture.md) has diagrams of the components, a request from start to finish, and the station data pipeline.

1. **Resolve the start and finish.** `"lat,lng"` is used as given, and `"City, ST"` is looked up in the US Census places shipped with the app. Only other text, such as a street address, goes to the ORS geocoder, and its answer is cached. Places outside the contiguous United States are refused before any call ([ADR 0004](docs/adr/0004-routing-and-locations.md)).
2. **Route.** One call to ORS (truck profile), or to OSRM without a key or when ORS fails. The route is cached, so asking again costs no call ([ADR 0004](docs/adr/0004-routing-and-locations.md)).
3. **Find the stations near the route.** One PostGIS query: the route is simplified, cut into 50-mile pieces, and each piece is matched to the stations within the detour distance using the GiST index ([ADR 0005](docs/adr/0005-corridor-query.md)).
4. **Place each station along the route** (its mile marker), measured in miles on the route itself.
5. **Choose the stops.** At each station, if a cheaper station is within reach, buy just enough fuel to get there. Otherwise fill the tank and go to the cheapest station within reach. This greedy rule gives the cheapest plan for a fixed route ([ADR 0003](docs/adr/0003-fuel-optimizer.md)).

**External calls per request:**
- **Routing:** 1 normally, 2 when ORS fails and OSRM answers, 0 when the route is cached.
- **Geocoding:** 0 for `"City, ST"` and `"lat,lng"`, or 1 for each address that isn't cached.

**Speed**, measured on 2026-12-13 on the production-like stack (gunicorn, Docker Desktop on a Windows laptop), with the route cached:

| Trip | Stations considered | Finding the stations | Time in our code | Whole request |
|---|---:|---:|---:|---:|
| Chicago → Los Angeles (2,016 mi) | 193 | 22 ms | 29 ms | about 55 ms |
| Seattle → Boston (coast to coast) | 373 | 41 ms | 68 ms | about 100 ms |

"Finding the stations" is the whole step: simplifying and cutting the route, then the query. The SQL alone is faster; its plan and timings are in [`docs/perf/corridor_explain.txt`](docs/perf/corridor_explain.txt). An uncached request adds the routing call, about 300 to 1,000 ms with ORS.

## Design decisions

The main decisions are recorded as ADRs in [`docs/adr/`](docs/adr/):

- [0001](docs/adr/0001-postgis-for-spatial-queries.md): PostGIS through GeoDjango for the stations and the spatial query
- [0002](docs/adr/0002-station-geocoding.md): Geocoding the stations offline, once, into a committed file
- [0003](docs/adr/0003-fuel-optimizer.md): The fuel optimizer: a next-cheaper greedy, with a proof sketch
- [0004](docs/adr/0004-routing-and-locations.md): Routing providers and resolving locations
- [0005](docs/adr/0005-corridor-query.md): Finding the stations near a route
- [0006](docs/adr/0006-docker-only-setup.md): Everything in Docker

## Assumptions

The brief leaves some things open. These are the decisions made, and the API returns them in `meta.assumptions`.

- **USA** means the 48 contiguous states and DC, where the stations are. Alaska, Hawaii, Canada and Mexico are refused with a clear error.
- **The tank starts empty**, unless `start_fuel_gallons` says otherwise. Otherwise a short trip would cost nothing. The first stop is the cheapest station within 25 miles of the start, and the plan is measured from that station. So for Chicago to Los Angeles, `total_gallons` (200.274) covers the 2,002.7 miles from the first stop at mile 13 onwards.
- **The truck arrives empty**: no more fuel is bought than the trip needs, and there is no reserve.
- **Stations within 5 miles of the route** are considered by default (up to 25 with `max_detour_miles`). The extra miles to reach a station and come back aren't costed.
- **Prices** are the retail prices in the provided price file. When a station appears more than once, its lowest price is kept.
- **Optimal** means the lowest total fuel cost. When two stations tie, the plan goes to the one further along, which tends to save a stop.
- **Station locations** are city centres, because the price file has no coordinates ([ADR 0002](docs/adr/0002-station-geocoding.md)).

## Limitations and next steps

- **Snap stations to their highway exits.** Each station sits at its city's centre. Placing it at its real exit, from OpenStreetMap, would make the mile markers and off-route distances exact.
- **Cost the detours.** A station 5 miles off the route costs about 10 extra miles of fuel, which the plan ignores.
- **Possible features:**
  - a configurable fuel reserve;
  - waypoints between the start and the finish;
  - live price feeds (the database is already the single source of truth);
  - state fuel taxes;
  - self-hosted routing with pgRouting, to remove the provider quota.

## Configuration

Everything is set by environment variables, documented in [`.env.example`](.env.example). The main ones:

| Variable | Default | What it does |
|---|---|---|
| `ORS_API_KEY` | empty | The OpenRouteService key. Empty: OSRM routes and no geocoding. |
| `DJANGO_SECRET_KEY` | a dev-only key while `DEBUG` is on | Required for the production-like stack. |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | The host names the app answers to. |
| `PLAN_THROTTLE_BURST`, `PLAN_THROTTLE_DAILY` | `20/min`, `500/day` | Trip plans per client address, the API and the map page together. |
| `DJANGO_BEHIND_TLS_PROXY`, `DJANGO_HTTPS_ONLY` | off | For an HTTPS deployment behind a proxy. |
| `DJANGO_NUM_PROXIES` | `0` | Proxies in front of the app. Set it behind a proxy, or every client shares the proxy's plan budget. |
| `LOG_FORMAT` | `json` | `json` lines for log collectors, or `plain`. |

## Development

`docker compose up` runs the development stack: Django's dev server with the source mounted, so code changes reload. Everyday commands:

```sh
docker compose run --rm web pytest                    # the tests
docker compose run --rm web pytest --cov              # with coverage (fails below 95%)
docker compose run --rm web ruff check .              # lint
docker compose run --rm web ruff format .             # format
docker compose run --rm web python manage.py shell    # a Django shell
docker compose exec db psql -U fuel -d fuel           # a SQL console
docker compose logs -f web                            # follow the logs
docker compose down                                   # stop (add -v to delete the database)
```

- **Tests:** over 400 of them, at about 99% coverage. They run against a real PostGIS and never reach the internet: provider answers are recorded in `tests/fixtures/`, so the tests use no ORS quota.
- **Pre-commit hooks:** they check whitespace, YAML and TOML, large files and secrets, and run ruff. To use them, install the dev requirements on the host (`pip install -r requirements-dev.txt`), then run `pre-commit install`.
- **CI:** GitHub Actions runs ruff, a missing-migrations check, the OpenAPI schema check, the tests with coverage and the pre-commit hooks on every pull request and every push to `main`. It also builds the production image.

### Station data

The stations come from `stations/data/stations_geocoded.csv`, which `scripts/build_stations.py` builds once from the price file. It cleans the file, places each station at its city, and lists any city it can't place without guessing for a person to review. Every container start loads the file into PostGIS, and skips the load when the file is unchanged. [`data_quality_report.md`](stations/data/data_quality_report.md) shows how each step went.

To load a new price file:

```sh
docker compose run --rm web python -m scripts.build_stations --input data/new-prices.csv
docker compose run --rm web python manage.py load_stations
```

[Station data](docs/station-data.md) explains each step, how to review ambiguous cities, and the options.

### Production-like stack

It needs a secret key. Generate one in the container and put it in `.env` as `DJANGO_SECRET_KEY` (compose reads it from there):

```sh
docker compose run --rm --no-deps web python -c "import secrets; print(secrets.token_urlsafe(50))"
docker compose -f compose.yaml up --build
```

This runs gunicorn with `DEBUG` off and a 90 s worker timeout, which covers the slowest provider calls. The container reports healthy once the app answers `/api/v1/health/`. For HTTPS, throttling and logs, see [Configuration](#configuration).

## Project layout

```
config/      settings, URLs, request logging
routing/     the planner: locations, routing clients, optimizer, API views, map page
stations/    the Station model, the PostGIS corridor query, the dataset loader
scripts/     building the station file and reference data, recording fixtures, healthcheck
tests/       pytest suite, with recorded provider answers in tests/fixtures/
docs/        architecture and station data guides, ADRs, query plan evidence, images
postman/     Postman collection and environment
```

## License

[MIT](LICENSE)
