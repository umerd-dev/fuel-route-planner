# Geospatial / GIS Engineer: Geocoding, Routing and Corridor Matching

**Owner role:** Geospatial Engineer
**Depends on:** Data Engineer (clean station list), Backend (interfaces), DevOps (PostGIS container)
**Revision 2:** stations near the route are now found with a **PostGIS query**, not a scipy KD-tree.

## 1. Geocoding the stations (offline, one time): unchanged

The CSV has no coordinates, and its addresses are mostly highway exits. We geocode on **city + state**:
1. **US Census Gazetteer "Places"** (public domain). Matched on normalised `(city, state)`: uppercase, remove punctuation, expand `ST`/`FT`/`MT`, drop `CITY`/`TOWN`/`VILLAGE`/`CDP`.
2. **GeoNames US populated places** (CC-BY) for unincorporated towns.
3. **Nominatim** as a last resort: 1 request/s, generic User-Agent, results cached in `scripts/.geocode_cache.json`.
4. Anything still unmatched is reported and left out. Target: **at least 98%** geocoded.

The output, `stations/data/stations_geocoded.csv` (with lat, lng, geocode_source), is committed to the repo.
**Known limitation:** coordinates are city centres; the 5-mile corridor absorbs most of the error. Snapping stations to the real highway exit is a next step.
`build_stations.py` uses only the standard library and httpx, and runs in the `web` container (`docker compose run --rm web python -m scripts.build_stations --input task/fuel-prices-for-be-assessment.csv`).

## 2. Routing provider: unchanged

**OpenRouteService** `driving-hgv` (free: 2,000 directions/day, 40/min). One call: `POST /v2/directions/driving-hgv/geojson` with `instructions: false`.
**OSRM public demo** is the fallback when there's no `ORS_API_KEY`.

## 3. Resolving the start and finish: unchanged

1. If the input is `lat,lng`, use it directly: **0 calls**.
2. If it's `City, ST`, look it up in the local gazetteer index (loaded from a small committed CSV): **0 calls**.
3. Otherwise, call **ORS geocode/search** with `boundary.country=US`: **1 call**, cached for 30 days.

USA check: the state must be one of the 48 contiguous states or DC, plus a bounding-box check for lat,lng input.

## 4. Stations near the route with PostGIS (new)

**Schema** (shared with the Data Engineer):
`Station.location = PointField(geography=True, srid=4326)` with a **GiST index** (GeoDjango creates it automatically with `spatial_index=True`).
`geography` measures distance in **metres on the globe**, so we never have to choose a map projection.

**Why split the route:** a single 2,000-mile diagonal line has a bounding box covering half the country. The GiST index would then match most stations and rely on exact distance checks. Splitting the simplified route into **~50-mile pieces** gives about 40 small boxes, each searched with the index, and Postgres combines the results (BitmapOr).

**Query (ORM only, no raw SQL):**
```python
segments = geometry.segment(route_coords, max_len_miles=50)   # list[LineString(srid=4326)]
radius = D(mi=max_detour_miles)
q = reduce(operator.or_, (Q(location__dwithin=(seg, radius)) for seg in segments))
candidates = (Station.objects.filter(is_active=True).filter(q)
              .annotate(off_route=Distance("location", route_line))   # geography → metres
              .only("opis_id", "name", "address", "city", "state", "price", "location"))
```

**Mile markers are worked out in Python, not with `ST_LineLocatePoint`.** That function measures along the line in *degrees*, which skews the result by tens of miles over a coast-to-coast route, and that matters with a 500-mile limit. Instead, `geometry.py` resamples the full route every 0.5 miles with cumulative haversine mileage (numpy), and gives each of the few hundred candidates the mileage of its nearest route point. That's accurate to within about 0.25 miles and takes under 2 ms.

**Expected timings:** spatial query about **10–40 ms** for coast to coast on 6.7k stations (we measure on Day 2 with `EXPLAIN ANALYZE` and commit the plan as `docs/perf/corridor_explain.txt`). Mile markers under 2 ms.

**Tuning options, if needed:**
- piece length of 25–100 miles;
- simplification tolerance of about 100 m;
- `ST_Subdivide` on the database side;
- precomputing a `geometry` column in an equal-distance projection, to speed up the index further.

## 5. Contingency

If PostGIS setup blocks progress by **midday on Day 2**, we put an in-memory version of `StationRepository` behind the same interface. It is fed from the same table using plain lat/lng numpy arrays, and the shared tests apply to both versions. It is not built unless needed.

## 6. My tasks

1. Gazetteer matcher, geocoding run, coverage report.
2. ORS and OSRM clients behind `RoutingClient`.
3. `geocoding.resolve` and the USA check.
4. `geometry.py` (resample, cumulative miles, segment, simplify, mile markers) with unit tests.
5. `StationRepository.find_near_route` (PostGIS) with `EXPLAIN ANALYZE` evidence.
6. Recorded routing fixtures (Chicago→LA, NYC→Miami, Seattle→Boston, Dallas→Houston).
