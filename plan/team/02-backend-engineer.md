# Backend Engineer (Django): Application Architecture and API

**Owner role:** Backend Engineer
**Depends on:** Product Owner (contract), Geospatial (clients and corridor query), Algorithms (optimiser), Data (Station model), DevOps (containers)
**Revision 2:** GeoDjango + PostGIS replace SQLite and the in-memory KD-tree. Everything runs in Docker.

## 1. Stack

- **Django 6.x** (latest stable, pinned on Day 1) with **`django.contrib.gis` (GeoDjango)**.
- **PostgreSQL + PostGIS** (Docker image `postgis/postgis`, pinned tag). Database engine: `django.contrib.gis.db.backends.postgis`.
- **Django REST Framework** and **drf-spectacular** (OpenAPI docs and Swagger UI).
- **httpx** for calls to the routing provider. **psycopg 3** (binary) as the Postgres driver.
- **numpy** only for route maths: resampling, cumulative mileage, simplification. scipy is no longer needed.
- **django-environ** for settings (`DATABASE_URL=postgis://…`).
- **Django cache framework**: `LocMemCache` by default, Redis optional.

## 2. Project layout

```
config/                         # settings (base/dev/test), urls, wsgi
stations/
  models.py                     # Station (PointField, geography)
  migrations/0001_postgis.py    # CREATE EXTENSION postgis (via GeoDjango's operation)
  data/stations_geocoded.csv    # cleaned + geocoded, committed to the repo
  management/commands/load_stations.py
  repository.py                 # StationRepository.find_near_route() → list[Candidate]
  admin.py                      # GISModelAdmin: stations on a map in the admin
routing/
  clients/base.py               # RoutingClient / GeocodingClient interfaces + DTOs
  clients/openrouteservice.py
  clients/osrm.py               # fallback when no API key is set
  geocoding.py                  # lat,lng → local gazetteer → remote
  geometry.py                   # resampling, cumulative miles, segmenting, simplifying (numpy)
  optimizer.py                  # pure functions, no Django imports
  services.py                   # plan_trip(): runs the steps
  serializers.py
  views.py                      # RoutePlanView, RouteMapView, HealthView
  templates/routing/map.html
  exceptions.py
scripts/build_stations.py
tests/
```

**Layering rule:**
- views do HTTP only;
- `services` coordinates the steps;
- `repository` is the **only** code that runs spatial SQL;
- `optimizer` and `geometry` don't depend on Django.

`StationRepository` is a small interface. The PostGIS version is the only one shipped. An in-memory version is the **contingency** if PostGIS blocks progress by midday on Day 2 (see the final plan).

## 3. API contract

### `POST /api/v1/route/`
Request:
```json
{ "start": "Chicago, IL", "finish": "Los Angeles, CA",
  "start_fuel_gallons": 0, "max_detour_miles": 5 }
```
Response 200:
```json
{
  "start":  {"query": "Chicago, IL", "label": "Chicago, IL", "lat": 41.88, "lng": -87.63},
  "finish": {"query": "Los Angeles, CA", "label": "Los Angeles, CA", "lat": 34.05, "lng": -118.24},
  "distance_miles": 2017.3,
  "duration_hours": 30.1,
  "vehicle": {"range_miles": 500, "mpg": 10, "tank_gallons": 50},
  "fuel_stops": [
    {"sequence": 1, "opis_id": 12345, "name": "…", "address": "…", "city": "…", "state": "IL",
     "lat": 41.5, "lng": -88.1, "mile_marker": 3.2, "off_route_miles": 1.4,
     "price_per_gallon": "3.119", "gallons": "38.250", "cost": "119.30",
     "fuel_on_arrival_gallons": "0.000"}
  ],
  "total_gallons": "201.730",
  "total_fuel_cost": "641.92",
  "map_url": "/api/v1/route/map/?start=Chicago%2C+IL&finish=Los+Angeles%2C+CA",
  "geojson": {"type": "FeatureCollection", "features": ["route LineString", "stop Points…"]},
  "meta": {"routing_api_calls": 1, "geocoding_api_calls": 0, "cache_hit": false,
           "timings_ms": {"routing": 612, "spatial_query": 24, "optimizer": 1, "total": 655},
           "stations_considered": 213, "assumptions": ["…"]}
}
```
Money and gallons are returned as Decimal strings. `meta.timings_ms.spatial_query` shows the PostGIS query is fast.

### Other endpoints
- `GET /api/v1/route/map/?start=…&finish=…`: the Leaflet HTML page. It uses the same service, so the cache means no extra routing call.
- `GET /api/v1/health/`: checks the database connection, the PostGIS version and the station count.
- `GET /api/docs/`: Swagger UI.

### Errors
`{"error": {"code", "message", "details"}}`: `400 validation_error`; `422 location_not_found | location_outside_usa | no_feasible_fuel_plan`; `502 routing_provider_error`; `504 routing_provider_timeout`; `429 throttled`; `503 database_unavailable`.

## 4. `plan_trip` flow

```
validate → resolve(start), resolve(finish)               [0–2 remote calls]
        → cache.get(route_key) or client.route()         [0–1 remote call]
        → geometry.simplify + segment(route, ~50 mi)
        → repository.find_near_route(segments, max_detour)   [1 SQL query]
        → geometry.mile_markers(route, candidates)        [numpy]
        → optimizer.plan_fuel(...)
        → build response (+ geojson, map_url, meta)
```

## 5. Performance

- One spatial query per request, using the GiST index (details in the Geospatial file).
- Persistent database connections (`CONN_MAX_AGE=60`, `CONN_HEALTH_CHECKS=True`).
- Routes cached for 24 h, keyed on the rounded coordinates and the profile; geocodes cached for 30 d.
- A shared `httpx.Client` with keep-alive; timeouts of 3 s to connect and 10 s to read; one retry on connection errors.
- DRF throttling at 60 requests/min per IP.

## 6. My tasks

1. Scaffold the GeoDjango project and the settings split (dev/test). Point `DATABASE_URL` at the compose `db` service.
2. Serializers, views, exception handler, error format.
3. `services.plan_trip`, caching, timings in `meta`.
4. Response builder and GeoJSON.
5. drf-spectacular schema and examples.
6. Admin page with a map for stations (a small extra that reviewers notice).
