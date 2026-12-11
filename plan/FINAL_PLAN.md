# Fuel Route Planner: Final Implementation Plan (Revision 2)

**Revision 2 (2026-12-11):** switched to **PostGIS (GeoDjango) first**, with **everything in Docker**, including PostgreSQL. The in-memory KD-tree is now only a contingency.

This plan combines the specialist plans in [`plan/team/`](team/):

| # | Role | File | Rev 2 impact |
|---|---|---|---|
| 1 | Product Owner / BA | [01-product-owner.md](team/01-product-owner.md) | A10–A11 added, reviewer rationale |
| 2 | Backend Engineer (Django) | [02-backend-engineer.md](team/02-backend-engineer.md) | GeoDjango stack, repository layer |
| 3 | Geospatial / GIS Engineer | [03-geospatial-engineer.md](team/03-geospatial-engineer.md) | PostGIS corridor query (**major**) |
| 4 | Algorithms / Optimisation | [04-algorithms-engineer.md](team/04-algorithms-engineer.md) | None (doesn't depend on storage) |
| 5 | Data Engineer | [05-data-engineer.md](team/05-data-engineer.md) | Geography PointField, upsert loader |
| 6 | QA / Test Engineer | [06-qa-test-engineer.md](team/06-qa-test-engineer.md) | Tests against real PostGIS |
| 7 | DevOps Engineer | [07-devops-engineer.md](team/07-devops-engineer.md) | Containers only (**major**) |
| 8 | Frontend / Visualisation | [08-frontend-visualisation.md](team/08-frontend-visualisation.md) | Map in the admin |
| 9 | Technical Writer | [09-technical-writer.md](team/09-technical-writer.md) | Docker-only README, ADR-0004/0005 |

---

## 1. Summary

A Django 6 + GeoDjango + DRF API, `POST /api/v1/route/`, backed by **PostgreSQL/PostGIS**. It takes a start and a finish in the contiguous US and returns:
- the route as GeoJSON, plus a link to a Leaflet map;
- the fuel stops that cost the least, with a 500-mile range;
- the gallons and cost at each stop;
- the **total fuel cost at 10 mpg**.

Station coordinates are worked out **in advance** and stored as a geography point with a GiST spatial index. Each request makes **one routing call** (OpenRouteService `driving-hgv`, none when cached) and **one spatial SQL query**, then runs the optimiser in Python.

**The whole system starts with `docker compose up --build`.** The host needs only Docker: no PostgreSQL, GDAL or Python.

## 2. Key decisions

| Area | Decision | Owner |
|---|---|---|
| Scope | Contiguous 48 states + DC. Input as `City, ST`, an address, or `lat,lng`. | PO |
| Start fuel | Empty tank by default; stations within the first 25 mi count as at the origin. Optional `start_fuel_gallons`. | PO + Algo |
| Duplicate stations | Deduplicate by OPIS ID and keep the lowest price. Drop the ~620 Canadian rows. | PO + Data |
| Station coordinates | Offline Gazetteer → GeoNames → Nominatim, by city and state. Result committed as a CSV. | Geo + Data |
| **Database** | **PostgreSQL + PostGIS** (`postgis/postgis`, pinned tag) through **GeoDjango**. `Station.location = PointField(geography=True)` with a GiST index. | BE + Data |
| **Stations near the route** | Route simplified and **split into ~50-mile pieces**. One ORM query OR-ing `location__dwithin` across the pieces (index-driven BitmapOr), plus a `Distance` annotation. | Geo |
| Mile markers | Calculated in **Python/numpy** from the route's cumulative haversine mileage, not with `ST_LineLocatePoint`, which measures in degrees and is skewed over long routes. | Geo |
| Routing | OpenRouteService `driving-hgv`, one call; OSRM fallback when there's no key. | Geo |
| Start/finish geocoding | `lat,lng` or a local gazetteer first (0 calls), then ORS geocode (cached). | Geo |
| Optimiser | Greedy "next cheaper station, otherwise fill up", checked against a brute-force DP. Pure Python. | Algo |
| Money | `Decimal`, rounded only in the output, returned as strings. | Algo + BE |
| Cache | Django cache: routes 24 h, geocodes 30 d. LocMem by default; Redis is an optional compose profile. | BE |
| Map | GeoJSON + `map_url` (Leaflet) + Postman visualizer + a map in the admin. | FE |
| **Runtime** | **Containers only.** `python:3.14-slim` with GDAL/GEOS/PROJ from apt. Host Python 3.14.11 is optional (editor and ruff). | DevOps |
| **Dev workflow** | `compose.yaml` (production-like, gunicorn) + `compose.override.yaml` (runserver, repo mounted into the container). Tests run with `docker compose run --rm web pytest` against real PostGIS. | DevOps + QA |
| Contingency | If PostGIS blocks progress by midday Day 2, swap in an in-memory `StationRepository` behind the same interface. | Geo + BE |

### Disagreements resolved
- **PostGIS vs KD-tree (rev 2):** looking at it as a reviewer changed the decision. The brief hires a **Django** engineer, and GeoDjango shows that skill directly. Latency is dominated by the routing call (about 300–1,000 ms), so a 10–40 ms query doesn't matter. The two risks are handled: setup (Docker only) and query speed (route split into pieces, `EXPLAIN` committed, timings in `meta`).
- **Database on the host vs in Docker:** **Docker.** The user has no PostgreSQL installed, and GeoDjango on Windows needs GDAL/OSGeo4W. Containers give the same environment for the developer, CI and reviewers.
- **SpatiaLite for tests vs real PostGIS:** QA's call. **Real PostGIS** in compose and in a CI service container, because spatial behaviour must match production.
- **`ST_LineLocatePoint` vs Python mile markers:** the Geospatial engineer showed that measuring in degrees skews results by tens of miles over 2,000 miles. **Python with haversine**: more accurate, and under 2 ms.
- **Start with a full tank vs empty:** empty, configurable, and stated in the README.

## 3. Architecture

```
 Host (Windows): Docker Desktop only
 ┌──────────────────────────── docker compose ─────────────────────────────────────┐
 │  web  (python:3.14-slim + GDAL, Django 6/GeoDjango/DRF)            :8000         │
 │   RoutePlanView ─► services.plan_trip                                            │
 │      ├─ geocoding.resolve ──(cache)──► ORS geocode*  ───────────────────────────────► api.heigit.org (ORS)
 │      ├─ routing client ─────(cache)──► ORS directions (1 call, 0 if cached) ────────►
 │      ├─ geometry.segment(route, 50 mi)                                           │
 │      ├─ StationRepository.find_near_route ──1 SQL──┐                             │
 │      ├─ geometry.mile_markers (numpy)               │                            │
 │      └─ optimizer.plan_fuel (pure Python)           ▼                            │
 │   JSON + GeoJSON + map_url          db (postgis/postgis)  :5432 (host 127.0.0.1:5433)
 │                                      stations_station.location geography + GiST  │
 │  redis (optional profile)            volume: pgdata                              │
 └──────────────────────────────────────────────────────────────────────────────────┘
 Offline (in the web container): task/*.csv ─► scripts/build_stations.py ─► stations_geocoded.csv (committed)
 On start (entrypoint): migrate ─► load_stations (upsert, skipped if unchanged) ─► runserver | gunicorn
 * only when the input isn't lat,lng and isn't in the local gazetteer
```

**External calls per request:** 1 in the normal case, 3 at most, 0 when cached. **SQL per request:** 1 spatial query.

## 4. API contract (short version)

`POST /api/v1/route/` `{start, finish, start_fuel_gallons?=0, max_detour_miles?=5}` returns 200 with:
- `start` and `finish`;
- `distance_miles` and `duration_hours`;
- `fuel_stops[]`;
- `total_gallons` and `total_fuel_cost`;
- `geojson` and `map_url`;
- `meta`, including `routing_api_calls` and `timings_ms{routing, spatial_query, optimizer, total}`.

Errors use `{"error": {code, message, details}}`: 400 · 422 (`location_not_found`, `location_outside_usa`, `no_feasible_fuel_plan`) · 429 · 502 · 503 (`database_unavailable`) · 504.
Also: `/api/v1/route/map/`, `/api/v1/health/` (database + PostGIS version), `/api/docs/`, `/admin/` (stations on a map).

## 5. Project structure

```
config/  stations/{models,repository,admin,management}  routing/{clients,geometry,optimizer,services,views,templates}
scripts/  tests/{unit,db,api,fixtures}  docs/{adr,perf}  postman/
Dockerfile  compose.yaml  compose.override.yaml  entrypoint.sh  .env.example  .gitattributes
requirements*.in/.txt  pyproject.toml  .github/workflows/ci.yml  README.md
```

## 6. Delivery schedule (3 days)

### Before Day 1 (about 15 minutes)
- Start **Docker Desktop** (the engine wasn't running when checked). Pull `postgis/postgis:<tag>` and `python:3.14-slim`.
- Get a free OpenRouteService API key.

### Day 1: Containers, data and optimiser
| Task | Owner | Output |
|---|---|---|
| Dockerfile (GDAL), compose base + override, entrypoint, `.env.example`, `.gitattributes`. **Confirm GeoDjango + Python 3.14 + GDAL in the image (first hour)** | DevOps | `docker compose up` runs an empty GeoDjango app against PostGIS |
| Scaffold project, settings, DRF, pytest config with database markers | BE + QA | skeleton, first green test |
| CSV parse/clean/filter/dedupe + tests | Data | stages 1–5 |
| Gazetteer matcher; geocoding run; coverage ≥ 98% | Geo | `stations_geocoded.csv`, report |
| `Station` model (geography + GiST), PostGIS migration, `load_stations` upsert | Data + BE | 6.7k stations in PostGIS |
| `optimizer.py` + unit tests + property test against the DP | Algo + QA | optimiser done (no database needed) |
| Record ORS fixtures | Geo | `tests/fixtures/*.json` |

**End of Day 1:** stations with coordinates in PostGIS inside Docker; optimiser proven correct.

### Day 2: The core flow
| Task | Owner | Output |
|---|---|---|
| `geometry.py` (resample, cumulative miles, segment, simplify, mile markers) | Geo | unit tests |
| `StationRepository.find_near_route` (pieces + `dwithin`) + `EXPLAIN ANALYZE` evidence | Geo + QA | query under 100 ms, uses the index |
| ORS/OSRM clients, `geocoding.resolve`, USA check | Geo | clients + tests |
| `plan_trip`, caching, serializers, views, error handler, `meta.timings_ms` | BE | working endpoint |
| Response builder, GeoJSON, Leaflet map page, map in the admin | BE + FE | full response + map |
| Integration/API tests; routing called once | QA | green |
| **Midday checkpoint:** if PostGIS is blocking, switch to the in-memory contingency | Geo + BE | go/no-go decision |

**End of Day 2:** Chicago→LA works end to end in Postman, with 1 routing call and the spatial query under 100 ms.

### Day 3: Hardening and submission
| Task | Owner | Output |
|---|---|---|
| CI with PostGIS service container; pre-commit | DevOps | green CI |
| Production-like run (`-f compose.yaml`, gunicorn); healthchecks; logging; throttling | DevOps + BE | |
| Performance pass (piece length, simplification); commit `docs/perf/corridor_explain.txt` | Geo + QA | |
| README (Docker quick start), ADRs 0001–0006, Postman collection + visualizer | Writer + FE | docs done |
| **Fresh-clone test:** delete the volumes, clone into a new folder, `docker compose up --build`, run the Postman collection | QA | reviewer experience checked |
| Rehearse and record the Loom (≤5 min); push; submit | Writer + all | **submitted** |

**Buffer:** about half a day, for Docker/GDAL problems or geocoding misses first.

## 7. Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Docker Desktop not running or misconfigured (WSL2, memory) | Med | High | Fix before Day 1; give it ≥ 4 GB memory. |
| GDAL/GeoDjango problems in the image, or Django 6.x on Python 3.14 | Low–Med | Med | apt GDAL in `python:3.14-slim`; checked in the first hour of Day 1. |
| Spatial query slow on long routes | Med | Med | Route split into pieces + GiST; `EXPLAIN` test; tune piece length. Contingency: in-memory repository. |
| Slow file mounts / reload on Windows (repo on `D:\`) | Med | Low | StatReloader polls for changes; move the repo into WSL if needed. |
| CRLF line endings break `entrypoint.sh` | Med | Med | `.gitattributes` with `*.sh text eol=lf`. |
| Reviewer can't start the project | Low | **High** | One command; defaults work without `.env`; fresh-clone test on Day 3. |
| City-centre coordinates miles from the real exit | High | Low–Med | 5-mile corridor; `off_route_miles` shown; exit snapping is a next step. |
| Gaps with no station (CA has 16 stations) | Med | Med | Clear 422 with the gap; optimiser fills up before sparse stretches. |
| ORS quota or a slow call during the Loom | Low | High | Caching, throttling, OSRM fallback; warm the cache before recording. |
| Overrunning 3 days | Med | High | Fixed scope; cut Redis and the visualizer first. |

## 8. Definition of Done

- [ ] With only Docker installed: `docker compose up --build` gives a working API on :8000 with 6.5k+ stations loaded
- [ ] `POST /api/v1/route/` returns the route, stops, gallons and total cost; no gap is over 500 mi
- [ ] Routing calls per request: 1 or fewer normally, 3 at most, 0 when cached (shown in `meta`)
- [ ] One spatial SQL query per request, using the GiST index; `timings_ms.spatial_query` < 100 ms coast to coast
- [ ] Time in our own code < 150 ms at the median; cached request < 100 ms
- [ ] `map_url` shows the route and stops; the admin shows stations on a map
- [ ] All error cases return the documented codes and format
- [ ] CI green against PostGIS: ruff, migrations check, pytest with ≥ 90% coverage on core modules, image build
- [ ] Optimiser property test (greedy equals DP) passes
- [ ] README (Docker quick start), ADRs, Postman collection, data quality report, `EXPLAIN` evidence committed
- [ ] Fresh-clone test passed
- [ ] Loom of 5 minutes or less (Postman demo + code walkthrough); GitHub + Loom links submitted within 3 days

## 9. Next steps (mentioned in the README and the Loom, not built)

Snapping stations to the real highway exit (OpenStreetMap exit nodes, stored in PostGIS), a configurable fuel reserve, multiple waypoints, live price feeds (the database is already the single source of truth), accounting for detour cost, state fuel-tax polygons, and pgRouting for self-hosted routing.
