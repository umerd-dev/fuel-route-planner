# fuel-route-planner

[![CI](https://github.com/umerd-dev/fuel-route-planner/actions/workflows/ci.yml/badge.svg)](https://github.com/umerd-dev/fuel-route-planner/actions/workflows/ci.yml)

A Django API that finds the cheapest places to refuel on a US road trip. Give it a start and a finish, and it maps the route, picks the fuel stops for a truck with a 500-mile range, and tells you what the fuel will cost at 10 miles per gallon.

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

## Design decisions

The main decisions are recorded as ADRs in [`docs/adr/`](docs/adr/):

- [0001](docs/adr/0001-postgis-for-spatial-queries.md): PostGIS through GeoDjango for the stations and the spatial query
- [0002](docs/adr/0002-station-geocoding.md): Geocoding the stations offline, once, into a committed file
- [0003](docs/adr/0003-fuel-optimizer.md): The fuel optimizer: a next-cheaper greedy, with a proof sketch
- [0004](docs/adr/0004-routing-and-locations.md): Routing providers and resolving locations
- [0005](docs/adr/0005-corridor-query.md): Finding the stations near a route
- [0006](docs/adr/0006-docker-only-setup.md): Everything in Docker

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

The stations come from `stations/data/stations_geocoded.csv`, which `scripts/build_stations.py` builds once from the price file: it cleans the file and places each station at its city ([ADR 0002](docs/adr/0002-station-geocoding.md)). [`data_quality_report.md`](stations/data/data_quality_report.md) shows how each step went. To rebuild the file from a new price file:

```sh
docker compose run --rm web python -m scripts.build_stations --input path/to/prices.csv
```

The next start loads the new file.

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
docs/        architecture decision records, query plan evidence, images
```

## License

[MIT](LICENSE)
