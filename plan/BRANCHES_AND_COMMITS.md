# Branch and Commit Plan

This is a **plan, not a script.** It sets out the expected branches and commits for each specialist, following [`gitrules.md`](../gitrules.md). Real development will differ: commits may be split, merged, reordered, or added to fix problems. Use it to see the shape of the work and the order of merges.

**Dates** are the expected branch **creation** dates. They move with the real calendar.

| Day | Date | Focus (from [FINAL_PLAN.md](FINAL_PLAN.md) §6) |
|---|---|---|
| Day 0 | 2026-12-11 | Planning documents |
| Day 1 | 2026-12-12 | Containers, data, optimiser |
| Day 2 | 2026-12-13 | Core flow (routing, corridor, API, map) |
| Day 3 | 2026-12-14 | Hardening, docs, submission |

**Merge strategy:** rebase and merge (linear history). **No AI attribution** in any commit or PR.

---

## 1. Branch overview and merge order

| # | Branch | Owner | Depends on | Day |
|---|---|---|---|---|
| B0 | `docs/2026-12-11/project-planning` | PO + Writer | – | 0 |
| B1 | `chore/2026-12-12/docker-geodjango-setup` | DevOps + BE | B0 | 1 |
| B2 | `feat/2026-12-12/station-model` | Data + BE | B1 | 1 |
| B3 | `feat/2026-12-12/station-data-pipeline` | Data | B1 | 1 |
| B4 | `feat/2026-12-12/station-geocoding` | Geo | B3 | 1 |
| B5 | `feat/2026-12-12/load-stations-command` | Data | B2, B4 | 1 |
| B6 | `feat/2026-12-12/fuel-optimizer` | Algo + QA | B1 | 1 |
| B7 | `test/2026-12-13/routing-fixtures` | Geo + QA | B1 | 2 |
| B8 | `feat/2026-12-13/routing-clients` | Geo | B7 | 2 |
| B9 | `feat/2026-12-13/route-geometry` | Geo | B1 | 2 |
| B10 | `feat/2026-12-13/corridor-query` | Geo + QA | B5, B9 | 2 |
| B11 | `feat/2026-12-13/route-plan-api` | BE + QA | B6, B8, B10 | 2 |
| B12 | `feat/2026-12-13/route-map` | FE | B11 | 2 |
| B13 | `chore/2026-12-14/ci-pipeline` | DevOps | B1 (opened early, extended as tests land) | 3 |
| B14 | `chore/2026-12-14/production-hardening` | DevOps + BE | B11 | 3 |
| B15 | `refactor/2026-12-14/corridor-performance` | Geo + QA | B10, B11 | 3 |
| B16 | `docs/2026-12-14/readme-and-adrs` | Writer | B11, B12 | 3 |
| B17 | `docs/2026-12-14/postman-collection` | Writer + FE + QA | B12 | 3 |
| B18 | `fix/2026-12-14/fresh-clone-findings` | QA | all | 3 |
| C1 | `feat/2026-12-13/in-memory-station-repository` | Geo + BE | B5, B9 | **only if** the Day 2 midday checkpoint fails |

```
B0 ─► B1 ─┬─► B2 ───────────────┐
          ├─► B3 ─► B4 ─────────┴─► B5 ─┐
          ├─► B6 ───────────────────────┤
          ├─► B9 ───────────────────────┼─► B10 ─┐
          ├─► B7 ─► B8 ─────────────────┼────────┼─► B11 ─► B12 ─┬─► B16
          └─► B13 (CI, early)           │        │               ├─► B17
                                        B6 ──────┘   B11 ─► B14   └─► B18 ─► submit
                                                     B10+B11 ─► B15
```

Several people can work at once on Day 1 (B2/B3/B6 after B1) and Day 2 (B7–B9 alongside each other).

---

## 2. Expected commits by branch

Subjects follow the rules: 50 characters or fewer, imperative, capitalised, no period.

### Day 0: 2026-12-11

#### B0 `docs/2026-12-11/project-planning`: PO + Writer
1. `docs: Add git rules for commits and branches`
2. `docs: Add assessment deliverables summary`
3. `docs: Add specialist implementation plans`
4. `docs: Add consolidated implementation plan`
5. `docs: Add branch and commit plan`

> Open question: commit `task/brief.md`? It's a personal hiring email. **Recommended:** don't commit it; add `task/brief.md` to `.gitignore`. Commit only the CSV (B3).

### Day 1: 2026-12-12

#### B1 `chore/2026-12-12/docker-geodjango-setup`: DevOps + BE
1. `chore: Add gitattributes and extend gitignore`
2. `chore: Add pinned Python requirements`
3. `chore: Add Dockerfile with GDAL for GeoDjango`
4. `chore: Add compose stack with PostGIS service`
5. `chore: Add dev compose override with live reload`
6. `feat: Scaffold Django project with GeoDjango`
7. `chore: Read settings from environment variables`
8. `chore: Add env example with safe local defaults`
9. `chore: Add entrypoint that applies migrations`
10. `chore: Configure ruff and pytest`
11. `test: Add smoke test for PostGIS connection`

#### B2 `feat/2026-12-12/station-model`: Data + BE
1. `feat: Add stations app with Station model`
2. `feat: Enable PostGIS extension in migration`
3. `feat: Register Station in GIS admin`

#### B3 `feat/2026-12-12/station-data-pipeline`: Data
1. `feat: Add raw fuel price dataset`
2. `feat: Add CSV parser for fuel price file`
3. `feat: Normalize and validate station rows`
4. `feat: Drop non-US stations from dataset`
5. `feat: Deduplicate stations by OPIS ID`
6. `test: Add tests for station cleaning stages`
7. `feat: Generate data quality report`

#### B4 `feat/2026-12-12/station-geocoding`: Geo
1. `feat: Add gazetteer matcher for city and state`
2. `feat: Add GeoNames fallback for small towns`
3. `feat: Add throttled Nominatim fallback`
4. `test: Add tests for city name normalization`
5. `feat: Add geocoded stations dataset`
6. `docs: Add data quality report for stations`

#### B5 `feat/2026-12-12/load-stations-command`: Data
1. `feat: Add load_stations management command`
2. `feat: Skip station reload when data is unchanged`
3. `feat: Deactivate stations missing from dataset`
4. `test: Add idempotency tests for station loading`
5. `chore: Load stations in container entrypoint`

#### B6 `feat/2026-12-12/fuel-optimizer`: Algo + QA
1. `feat: Add fuel plan data classes`
2. `feat: Add next cheaper station fuel optimizer`
3. `feat: Support starting fuel and origin snapping`
4. `feat: Raise error when fuel gap exceeds range`
5. `test: Add unit tests for fuel optimizer`
6. `test: Add property test against brute force DP`
7. `docs: Add ADR for fuel optimizer`

### Day 2: 2026-12-13

#### B7 `test/2026-12-13/routing-fixtures`: Geo + QA
1. `test: Add fixture recorder for routing responses`
2. `test: Add recorded route fixtures`
3. `test: Block external network access in tests`

#### B8 `feat/2026-12-13/routing-clients`: Geo
1. `feat: Add routing and geocoding client interfaces`
2. `feat: Add OpenRouteService routing client`
3. `feat: Add OSRM fallback routing client`
4. `feat: Add location resolver with local gazetteer`
5. `feat: Add ORS geocoding fallback`
6. `feat: Reject locations outside contiguous US`
7. `test: Add tests for routing clients and resolver`

#### B9 `feat/2026-12-13/route-geometry`: Geo
1. `feat: Add route resampling and mileage helpers`
2. `feat: Split route into 50 mile segments`
3. `feat: Add route simplification`
4. `feat: Compute station mile markers along route`
5. `test: Add tests for route geometry helpers`

#### B10 `feat/2026-12-13/corridor-query`: Geo + QA
1. `feat: Add station repository interface`
2. `feat: Find stations near route with PostGIS`
3. `test: Add spatial tests for corridor query`
4. `test: Assert corridor query uses spatial index`
5. `docs: Add EXPLAIN output for corridor query`

> **Midday checkpoint.** If B10 is blocked by PostGIS problems, open **C1** instead:
> 1. `feat: Add in-memory station repository`
> 2. `test: Run corridor tests against both backends`
> 3. `docs: Record fallback to in-memory repository`

#### B11 `feat/2026-12-13/route-plan-api`: BE + QA
1. `feat: Add trip planning service`
2. `feat: Cache routes and geocoding results`
3. `feat: Add route plan request serializer`
4. `feat: Add route plan endpoint`
5. `feat: Add consistent API error responses`
6. `feat: Report API calls and timings in meta`
7. `feat: Add health check endpoint`
8. `feat: Add OpenAPI docs with Swagger UI`
9. `test: Add API tests for route plan endpoint`
10. `test: Assert one routing call per request`

#### B12 `feat/2026-12-13/route-map`: FE
1. `feat: Add GeoJSON output for route and stops`
2. `feat: Add Leaflet map page for route plans`
3. `test: Add tests for map page rendering`

### Day 3: 2026-12-14

#### B13 `chore/2026-12-14/ci-pipeline`: DevOps
1. `chore: Add CI workflow with PostGIS service`
2. `chore: Enforce coverage threshold in CI`
3. `chore: Add pre-commit hooks`

> In practice B13 can be opened on Day 1 right after B1, so every later PR runs in CI. The date in the branch name then becomes `2026-12-12`.

#### B14 `chore/2026-12-14/production-hardening`: DevOps + BE
1. `chore: Run gunicorn in base compose file`
2. `chore: Add container healthchecks`
3. `feat: Add request throttling`
4. `chore: Add structured request logging`

#### B15 `refactor/2026-12-14/corridor-performance`: Geo + QA (only if needed)
1. `refactor: Tune segment length and simplification`
2. `test: Add performance test for trip planning`
3. `docs: Update EXPLAIN output after tuning`

#### B16 `docs/2026-12-14/readme-and-adrs`: Writer
1. `docs: Write README with Docker quick start`
2. `docs: Add API reference and assumptions`
3. `docs: Add ADRs for routing and geocoding`
4. `docs: Add ADRs for PostGIS and Docker setup`
5. `docs: Add map screenshot to README`

#### B17 `docs/2026-12-14/postman-collection`: Writer + FE + QA
1. `docs: Add Postman collection and environment`
2. `docs: Add Postman map visualizer`

#### B18 `fix/2026-12-14/fresh-clone-findings`: QA
Contents depend on what the fresh-clone test finds. Likely examples:
1. `fix: Use LF line endings for entrypoint script`
2. `fix: Wait for database before loading stations`
3. `docs: Clarify setup steps in README`

---

## 3. Example commit with a body

```
feat: Add next cheaper station fuel optimizer

At each station, buy just enough fuel to reach the next cheaper
station within range; if none exists, fill the tank and move to the
cheapest station in range. The destination is a zero-price node so
the truck arrives empty.

The greedy is optimal for a fixed route with linear cost; a property
test compares it against a brute-force DP on small instances.
```

---

## 4. Totals (planned)

| Day | Branches | Commits (approx.) |
|---|---|---|
| Day 0 | 1 | 5 |
| Day 1 | 6 | 39 |
| Day 2 | 6 | 33 |
| Day 3 | 6 | 20 |
| **Total** | **19** (+1 contingency) | **~97** |

A clean, linear history of focused commits is itself something the reviewer sees. It shows the work was done in small, tested steps.
