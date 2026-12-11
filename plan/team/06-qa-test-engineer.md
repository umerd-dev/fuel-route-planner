# QA / Test Engineer: Test Strategy

**Owner role:** QA Engineer
**Tooling:** pytest, pytest-django, hypothesis, respx (to mock httpx), pytest-socket, pytest-cov.
**Revision 2:** database tests run against a **real PostGIS** in Docker, locally and in CI. No SQLite or SpatiaLite stand-in: spatial behaviour must match production.

## 1. Principles

- **No external network calls in tests.** Routing and geocoding responses are recorded fixtures replayed with respx. pytest-socket allows only the `db` host.
- **Split by dependency:**
  - pure-Python tests (optimizer, geometry, cleaning, geocode parsing) need no database and run in about a second;
  - `@pytest.mark.django_db` tests (repository, load command, API) need PostGIS.
- pytest-django creates `test_<db>` in the same PostGIS container. The PostGIS extension comes from the template database or migration 0001.
- Each acceptance criterion in `01-product-owner.md` has at least one API test.

## 2. How tests are run

```
docker compose run --rm web pytest                 # everything, against the compose db
docker compose run --rm web pytest -m "not db"     # fast pure-Python tests
```
CI uses the same image and a `postgis/postgis` service container, with the same tag as compose.

## 3. Test pyramid

| Layer | What we test | Examples |
|---|---|---|
| Unit: optimizer | correctness, edge cases | next-cheaper rule; fill-up rule; gap > 500; f0 > 0; zero distance; boundary at exactly 500.0; ties |
| Property: optimizer | optimality | Hypothesis: greedy cost equals the brute-force DP cost; invariants |
| Unit: geometry | route maths | cumulative miles on a known line; pieces ≤ 50 mi that cover the full route; mile marker of a point 1 mi off a synthetic route |
| **DB: repository (PostGIS)** | spatial correctness | station 4.9 mi off the route included, 5.1 mi excluded; inactive excluded; a route crossing many pieces returns no duplicates; `off_route_miles` accurate to within 0.1 mi |
| **DB: repository performance** | uses the index | `EXPLAIN` contains `Index Scan`/`Bitmap Index Scan` on the GiST index; coast-to-coast query under 100 ms (marked `slow`) |
| Unit: data pipeline | cleaning | quoted commas; dedupe keeps the lowest price; Canadian rows dropped; bad price rejected |
| DB: load_stations | idempotency | running twice gives the same count and no duplicates; a changed price is updated; a removed station becomes inactive; an unchanged hash is skipped |
| Integration: service | full flow, mocked routing | Chicago→LA: routing called **exactly once**; repeat call **0 times** |
| API (DRF APIClient) | contract | 200 response shape; 400/422/502/504 codes; error format; money as strings |
| Smoke (manual) | the real ORS API | the Postman collection, run before the Loom |

## 4. Key scenarios (fixtures)

Chicago→LA, NYC→Miami, Dallas→Houston (one stop at the origin), Seattle→Boston (performance), a synthetic sparse route (infeasible), and a route into California (only 16 CA stations).

## 5. Quality gates (CI)

- `ruff check`, `ruff format --check`
- `python manage.py makemigrations --check --dry-run`
- `pytest --cov`: **at least 90%** on `routing/` and `stations/`
- `docker compose config` is valid, and the image builds

## 6. Postman

A collection and environment in `postman/`. Test scripts check the status code, the schema, `routing_api_calls ≤ 1`, the no-gap rule, and `timings_ms.spatial_query < 100`.

## 7. My tasks

1. Pytest config, database/network markers, fixture recorder.
2. Repository spatial and `EXPLAIN` tests (with Geospatial).
3. API and integration suites.
4. Postman collection; final regression run and acceptance sign-off.
