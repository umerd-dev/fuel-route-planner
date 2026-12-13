# Architecture

The app is one Django project in two containers: `web` (Django, served by gunicorn) and `db` (PostgreSQL with PostGIS). It calls two routing providers over HTTP. The stations are prepared once, offline, and loaded into PostGIS when the container starts.

- [Components](#components)
- [A trip plan, step by step](#a-trip-plan-step-by-step)
- [The station data, from price file to PostGIS](#the-station-data-from-price-file-to-postgis)

## Components

```mermaid
flowchart TB
    api_client["Postman, curl"]
    browser["Browser: map page, Swagger UI"]

    subgraph web["web container: Django on gunicorn"]
        views["Views: RoutePlanView, RouteMapView, HealthView<br/>request log, throttle per client address"]
        planner["plan_trip<br/>routing/services.py"]
        locations["Location resolver<br/>Census places shipped with the app"]
        routing["Routing clients<br/>ORS, OSRM fallback"]
        repository["Station repository<br/>one corridor query"]
        optimizer["Optimizer<br/>cheapest stops and gallons"]
    end

    subgraph db["db container: PostgreSQL + PostGIS"]
        stations[("Stations<br/>geography points, GiST index")]
        cache[("Cache table<br/>routes, geocodes, throttle counts")]
    end

    subgraph providers["External providers"]
        ors["OpenRouteService<br/>truck routing, geocoding"]
        osrm["Public OSRM<br/>car routing, no key"]
    end

    api_client --> views
    browser --> views
    views --> planner
    planner --> locations
    planner --> routing
    planner --> repository
    planner --> optimizer
    locations -. "free text only" .-> ors
    routing --> ors
    routing -. "no key, or ORS failed" .-> osrm
    repository --> stations
    views --> cache
    planner --> cache
```

| Part | What it does | Code |
|---|---|---|
| Views | Validate the input, check the throttle, call the planner, shape the response. The API and the map page share all of it. | `routing/views.py`, `routing/serializers.py` |
| Planner | Runs the steps below and times each one (`meta.timings_ms`). | `routing/services.py` |
| Location resolver | `"lat,lng"` as given, `"City, ST"` from the Census places shipped with the app, anything else from the ORS geocoder (cached 30 days). Refuses places outside the contiguous USA. | `routing/locations.py`, `routing/data/` |
| Routing clients | One call per route, two when ORS fails and OSRM answers: ORS truck profile with a key, OSRM car profile without one or as the fallback. Each provider's format stays inside its client. | `routing/clients/` |
| Station repository | One PostGIS query for the stations within the detour distance of the route. | `stations/repository.py` |
| Optimizer | Chooses the stops and gallons: the cheapest plan for the route. Pure Python, no Django. | `routing/optimizer.py` |
| Cache | Django's database cache, in PostgreSQL: shared by every gunicorn worker and kept across restarts. | `config/settings.py` |

The decisions behind each part are in the [ADRs](adr/).

## A trip plan, step by step

`POST /api/v1/route/ {"start": "Chicago, IL", "finish": "Los Angeles, CA"}`:

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant V as RoutePlanView
    participant P as plan_trip
    participant L as Location resolver
    participant K as Cache (PostgreSQL)
    participant R as Routing client
    participant X as ORS / OSRM
    participant S as Stations (PostGIS)
    participant O as Optimizer

    C->>V: POST start, finish, start_fuel_gallons, max_detour_miles
    V->>V: validate (400 validation_error)
    V->>K: throttle count for the client address (429 throttled)
    V->>P: plan the trip
    P->>L: resolve start and finish
    Note over L: "City, ST" and "lat,lng" need no call.<br/>Other text: ORS geocoder, cached.<br/>Outside the contiguous USA: 422.
    L-->>P: two points
    P->>K: route cached for this profile and these points?
    alt cached
        K-->>P: route line (0 provider calls)
    else not cached
        P->>R: route(start, finish)
        R->>X: one directions request (a second to OSRM if ORS fails)
        X-->>R: route geometry
        R-->>P: route
        P->>K: store for 24 h, a fallback route for 1 h
    end
    P->>S: stations within the detour distance (one query)
    S-->>P: stations, each with its distance from the route
    P->>P: place each station along the route (its mile marker)
    P->>O: stations, route length, fuel at the start
    O-->>P: stops and gallons, or no feasible plan (422)
    P-->>V: plan, totals and meta
    V-->>C: 200 JSON: fuel_stops, total_fuel_cost, geojson, map_url, meta
```

The map page (`GET /api/v1/route/map/?start=...&finish=...`) runs the same steps, and draws the GeoJSON with Leaflet.

The README lists the [external calls per request](../README.md#how-it-works) and the measured speed.

## The station data, from price file to PostGIS

The price file has no coordinates, so the stations are placed once, offline, and the result is committed. At runtime, no station is ever geocoded.

```mermaid
flowchart LR
    raw["Price file (CSV)<br/>no coordinates"]

    subgraph build["Offline: scripts/build_stations.py"]
        clean["Clean<br/>validate rows, drop non-US,<br/>merge duplicate OPIS IDs"]
        geocode["Geocode by city and state<br/>overrides, Census Gazetteer,<br/>GeoNames, Nominatim"]
    end

    overrides[("geocode_overrides.csv<br/>reviewed by a person")]
    review[("geocode_review.csv<br/>ambiguous cities")]
    dataset[("stations_geocoded.csv<br/>committed")]
    report[("data_quality_report.md")]

    subgraph start["Every container start: entrypoint.sh"]
        load["manage.py load_stations<br/>skipped when the file is unchanged"]
    end

    pg[("PostGIS<br/>stations_station")]

    raw --> clean --> geocode
    overrides --> geocode
    geocode --> dataset
    geocode --> report
    geocode -. "names no source can place" .-> review
    review -. "a person picks the place" .-> overrides
    dataset --> load --> pg
```

How to run it, how to review cities, and how to load a new price file: [Station data](station-data.md).

The folders are listed in the README's [project layout](../README.md#project-layout).
