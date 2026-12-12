# ADR 0005: Finding the stations near a route

- **Status:** accepted
- **Date:** 2026-12-12
- **Code:** `stations/repository.py`, `routing/geometry.py`;
  `scripts/explain_corridor.py`; tests in
  `tests/stations/test_repository.py` and
  `tests/stations/test_corridor_index.py`
- **Evidence:** `docs/perf/corridor_explain.txt`

## Context

Each request needs the stations within a few miles of the route (5 by
default), each with its distance from the route. A coast-to-coast route
is over 3,000 miles and 20,000+ points long; the table holds 6,626
stations with a GiST index on `location` (geography, SRID 4326). The
brief asks for a fast API.

## Decision

1. **Cut the route into pieces.** The route is simplified (Douglas-Peucker
   at about 100 m, well inside the corridor) and cut every 50 miles
   (`FUEL_PLANNER["SEGMENT_MILES"]`). One buffer around the whole line
   would have a bounding box covering half the country, and the index
   would return most of the table. No edge of the simplified line is
   longer than 10 miles: PostGIS joins points with great-circle arcs, and
   a long east-west edge would bow away from the road (0.08 mile for 50
   miles at 47 N; under 0.005 mile for 10).

2. **Join the pieces to the stations, in one SQL statement.** The pieces
   are passed as one `geography[]` parameter and unnested; each is joined
   to the stations with `ST_DWithin`. Postgres runs one index scan per
   piece, and checks each station it finds only against that piece.
   `MIN(ST_Distance)` over the pieces a station matched is its exact
   distance from the (simplified) route: the route's nearest point to a
   station within the radius lies on one of those pieces. `GROUP BY` the
   primary key returns each station once.

3. **Keep spatial SQL in one place.** `StationRepository` is the
   interface the planner uses; `PostgisStationRepository` is the only
   code that runs spatial SQL. It takes the whole `RouteLine` and does
   the simplifying and cutting itself, so no caller can pass an uncut
   line and lose the index.

## Why not the ORM

The team plan said "ORM only". The ORM can express this query only as one
`location__dwithin` per piece, ORed in a WHERE clause. Postgres then uses
the index for each piece (a BitmapOr), but re-checks every station it
returns against the ORed conditions in turn until one matches: about 30
spheroid distance calculations per station. Seattle to Boston, 62 pieces,
373 stations:

| Form | Query time |
|---|---:|
| ORM, ORed `dwithin` | about 170 ms |
| Join over the pieces | about 15 ms |

With simplifying and cutting the route, the repository takes about 50 ms
end to end for that route; the other recorded routes take less.

The statement is parameterized: the pieces and the radius are bound
parameters, and only the model's own table name is formatted in.

## Alternatives considered

- **Fewer, longer pieces with the ORM** (200 miles: about 70 ms). Bigger
  bounding boxes return more stations to re-check; still several times
  slower.
- **One `ST_DWithin` against the whole route** (about 40 ms). Its bounding
  box covers most of the country, so the cost grows with the table, not
  the route.
- **A UNION of one ORM query per piece.** Each part repeats the whole
  route for the distance: slower than the ORed form.
- **Stations in memory (numpy or a KD-tree).** Fast, but it duplicates the
  database in every worker and loses the exact spheroid distances. It
  stays the contingency if PostGIS ever blocks progress; the repository
  interface allows it.

## Consequences

- The query is tested against a real PostGIS: radius boundaries at exact
  WGS 84 offsets (4.9 miles in, 5.1 out), off-route distances, inactive
  stations, and stations near several pieces returned once.
- A test loads the real dataset and checks that the plan uses the GiST
  index and no sequential scan; a slow-marked test checks the
  coast-to-coast time stays under 100 ms.
- `python -m scripts.explain_corridor` regenerates the evidence after any
  change to the query, the data or the segment length.
