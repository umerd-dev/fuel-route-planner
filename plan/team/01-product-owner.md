# Product Owner / Business Analyst: Scope, Assumptions and Acceptance

**Owner role:** Product Owner
**Input:** `task/brief.md`, `DELIVERABLES.md`
**Revision 2 (2026-12-11):** switched to PostGIS first, with everything running in Docker. Added the reviewer-perspective rationale (§6).

## 1. Goal

Build a Django API. Given a start and a finish location in the USA, it returns:
- the driving route, as a map;
- the fuel stops that cost the least, with a 500-mile range;
- the total fuel cost, at 10 mpg.

It must be fast and make very few calls to the external map/routing API. The role is **Backend Django Engineer**, so the submission should show idiomatic Django: GeoDjango, the ORM, DRF and tests.

## 2. Decisions on gaps in the brief

| # | Gap in the brief | Decision | Why |
|---|---|---|---|
| A1 | What counts as "within the USA"? | The **contiguous 48 states plus DC**. Alaska and Hawaii are rejected with a clear error. | You can't drive to Hawaii. A route to Alaska goes through Canada, and we drop the Canadian stations. |
| A2 | Input format | Free text such as `"Chicago, IL"`, a full address, or `"41.88,-87.63"` (lat,lng). | Easy to use in Postman, and lets us skip geocoding entirely. |
| A3 | Fuel in the tank at the start | **Empty by default.** Stations within the first **25 miles** of the route count as being at the origin. An optional `start_fuel_gallons` field (0–50) overrides the default. | Without this, short trips would cost $0, and the brief asks for the *total money spent*. |
| A4 | Fuel left on arrival | Allowed to be zero. No safety reserve in v1. | Not asked for. |
| A5 | How far off the route a station can be | Within **5 miles** of the route by default. Configurable per request up to 25 miles. The extra distance to reach a station is not costed. | Keeps the maths simple; stated in the README. |
| A6 | A station appears more than once in the CSV | Keep the **lowest price** for each `OPIS Truckstop ID`. | The truck buys the cheapest fuel at that stop. |
| A7 | What "optimal" means | The **lowest total fuel cost**. If two plans cost the same, choose the one with fewer stops. | "Optimal mostly means cost effective." |
| A8 | How the map is returned | **GeoJSON** in the JSON response, plus a `map_url` to an HTML page with a Leaflet map. | Machine-readable data, plus something you can see in the Loom. |
| A9 | External API budget | **1 routing call** in the normal case and **at most 3** in the worst case. A repeat request makes **0** calls because results are cached. | The brief's hard requirement. |
| A10 | Storage and spatial queries | **PostgreSQL + PostGIS through GeoDjango**, running in Docker. | §6 explains why. |
| A11 | How reviewers run it | **One command:** `docker compose up --build`. Nothing to install on the host except Docker. | No need to install PostgreSQL, GDAL or Python. |

## 3. User stories and acceptance criteria

**US-1:** As an API client, I POST a start and a finish and get a route, fuel stops and total cost.
- Given `Chicago, IL` → `Los Angeles, CA`, the response returns 200 with the distance, the GeoJSON route, at least 4 fuel stops, the total gallons and the total cost.
- No gap between two stops, or between the last stop and the destination, is longer than 500 miles.
- `total_gallons` equals `distance_miles / 10` (with the default empty start), within rounding.
- `meta.routing_api_calls` is 1 or less, and the total number of external calls is 3 or less.

**US-2:** As a client, I get clear errors.
- A missing or blank field returns 400.
- A location that can't be found returns 422 `location_not_found`.
- A location outside the contiguous US returns 422 `location_outside_usa`.
- A gap with no station returns 422 `no_feasible_fuel_plan`, with the location of the gap.
- A failure of the routing provider returns 502 or 504. No stack traces are ever exposed.

**US-3:** As a reviewer, I open `map_url` and see the route with a marker at each fuel stop.

**US-4:** As a reviewer with only Docker installed, I run `docker compose up --build` and within about 2 minutes have a working API with stations loaded.

## 4. Non-functional targets

- The time spent in our own code (spatial query + optimiser + serialisation) is under **150 ms** at the median. The whole request is under about 1.5 s when the route isn't cached (the routing provider's time dominates) and under **100 ms** when it is.
- No geocoding of stations while handling a request.
- The routing API key is set as an environment variable and never committed.

## 5. Out of scope (v1)

Authentication, live fuel prices, driver hours-of-service rules, routes with several waypoints, and a frontend app.

## 6. Why PostGIS (reviewer perspective)

- The brief is hiring a **Django** engineer. **GeoDjango is part of Django**, so spatial models and ORM spatial queries show the actual job skill. A KD-tree in numpy/scipy puts the core logic outside Django.
- PostGIS is the standard tool for spatial queries in logistics, so the submission looks like production code.
- Speed isn't a deciding factor: the routing call takes about 300–1,000 ms, which outweighs a 10–40 ms spatial query.
- Our job is to remove the risks: one-command Docker startup, a route split into pieces so the spatial index helps, and the query time shown in `meta`.
