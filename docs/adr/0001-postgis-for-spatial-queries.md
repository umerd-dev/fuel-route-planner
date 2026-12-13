# ADR 0001: PostGIS through GeoDjango for the stations

- **Status:** accepted
- **Date:** 2026-12-11
- **Code:** `stations/models.py`, `stations/repository.py`,
  `stations/management/commands/load_stations.py`

## Context

Every request needs the stations near its route, each with its distance
from the route. The stations come from a price file of about 8,000 rows,
6,626 once cleaned. They change only when a new price file arrives.

The brief is for a Django engineer and asks for a fast API. Most of each
request's time goes to the routing call (about 300 to 1,000 ms), so the
station lookup only has to stay well below that.

## Decision

Store the stations in **PostgreSQL with PostGIS**, through **GeoDjango**:

- `Station.location` is a `PointField(geography=True, srid=4326)`.
  Geography distances are measured in metres on the WGS 84 spheroid, so
  no projection has to be chosen for a country that spans four UTM
  zones. GeoDjango adds the GiST index.
- The stations near a route are found in one SQL query, which uses that
  index ([ADR 0005](0005-corridor-query.md)).
- The database is the single source of truth for stations and prices.
  `manage.py load_stations` loads the committed station file into it,
  upserting by OPIS ID in one transaction, and marks stations that left
  the file inactive.
- The tests run against a real PostGIS, locally and in CI, so spatial
  behaviour is tested as it runs in production.

## Alternatives considered

- **Stations in memory, with a KD-tree (scipy) or numpy.** Fast, and it
  needs no database. But every gunicorn worker would hold its own copy and
  rebuild it on start, distances would be approximate unless reprojected,
  and prices would have no shared place to be updated. It also shows less
  of the Django skills the brief asks for. It stays the contingency: the
  planner uses the `StationRepository` interface, so an in-memory version
  could replace the PostGIS one without other changes.
- **SpatiaLite** (SQLite with spatial functions). No server, but
  geography distances and index behaviour differ from PostGIS, and it
  wouldn't be the database a deployment runs.
- **Plain PostgreSQL with latitude and longitude columns.** A bounding-box
  filter on two B-tree indexes, then distances in Python. More code, and
  slower for long diagonal routes, whose box covers most of the country.
- **Mile markers in SQL (`ST_LineLocatePoint`).** It measures along the
  line in degrees, which drifts by tens of miles over a 2,000-mile route.
  The mile markers are computed in Python, from haversine distances
  along the route.

## Consequences

- **Setup:** PostGIS and GDAL are hard to install on Windows. Everything
  runs in Docker ([ADR 0006](0006-docker-only-setup.md)), so a reviewer
  installs neither.
- **Speed:** the corridor query stays well below the routing call, coast
  to coast included. [ADR 0005](0005-corridor-query.md) has the timings
  and the query plan evidence.
- **Room to grow:** live price updates, real exit locations or state tax
  areas are columns and tables in the same database.
