# Technical Writer / Developer Advocate: Docs, Postman and Loom

**Owner role:** Technical Writer
**Revision 2:** setup instructions are Docker-only; ADRs updated for PostGIS; Loom explains the spatial design.

## 1. README.md structure

1. One-line pitch, CI badge, a screenshot of the map.
2. **Quick start (only Docker needed):**
   ```
   git clone … && cd fuel-route-planner
   cp .env.example .env        # optional: add ORS_API_KEY
   docker compose up --build
   # → http://localhost:8000/api/docs/
   ```
3. Getting a free ORS key. What happens without one (OSRM fallback).
4. **API reference:** request/response examples, error codes, a link to Swagger.
5. **How it works:** a flow diagram, the external call budget, the PostGIS corridor query (route split into pieces + GiST index), the optimiser in one paragraph.
6. **Assumptions** (PO decisions A1–A11).
7. Data pipeline and refreshing prices.
8. Development commands (`docker compose run --rm web pytest`, etc.).
9. Limitations and next steps.

## 2. ADRs (`docs/adr/`)

- 0001: Routing provider: OpenRouteService with an OSRM fallback
- 0002: Station geocoding: offline gazetteer, committed CSV
- 0003: Fuel optimiser: next-cheaper greedy, with proof sketch
- **0004: PostGIS (GeoDjango) for spatial queries.** Covers: the KD-tree alternative and why it lost (Django-native, one shared source of truth, room for spatial features, latency dominated by routing); splitting the route for index efficiency; why mile markers are computed in Python; the in-memory contingency.
- **0005: Everything in Docker:** no host Postgres or GDAL; reviewers need only Docker.
- 0006: Empty-tank start assumption

## 3. Postman deliverables

A collection and a `local` environment: Chicago→LA, NYC→Miami, Dallas→Houston, a cached repeat, lat,lng input, outside the USA, a missing field, an infeasible route. The Visualize tab draws the map.

## 4. Loom script (5 minutes max: aim for 4:30)

| Time | Content |
|---|---|
| 0:00–0:20 | What the API does. Stack: Django 6 + GeoDjango/PostGIS + DRF, all in Docker. |
| 0:20–2:00 | **Postman:** Chicago→LA. Stops, prices, **total cost**; `meta.routing_api_calls = 1`; `timings_ms` (routing about 600 ms, spatial query about 20 ms). Map. Repeat request: **0 calls**. One error case. |
| 2:00–4:00 | **Code:** `compose.yaml` (one command) → `build_stations.py` (no coordinates, so offline geocoding) → `Station.location` geography + GiST → `repository.find_near_route` (pieces + `dwithin`, one query) → `optimizer.py` (greedy, why it's optimal) → tests (real PostGIS, property test against the DP). |
| 4:00–4:30 | Trade-offs (PostGIS vs KD-tree in one sentence; city-centre accuracy). Next steps. |

Rehearse once with a timer. Warm the cache. Hide `.env`.

## 5. My tasks

1. README and ADRs (draft Day 2, final Day 3).
2. Postman collection export.
3. Loom script and recording checklist.
