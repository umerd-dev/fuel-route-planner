# ADR 0006: Everything in Docker

- **Status:** accepted
- **Date:** 2026-12-11
- **Code:** `Dockerfile`, `compose.yaml`, `compose.override.yaml`,
  `entrypoint.sh`, `.github/workflows/ci.yml`

## Context

The app needs Python 3.14, PostgreSQL with PostGIS, and GDAL, GEOS and
PROJ for GeoDjango. On Windows and macOS these are slow and fragile to
install by hand, and versions differ between machines. A reviewer should
be able to run the project with one command, and the tests should run
against the same database everywhere.

## Decision

**Only Docker is installed on the host.** Everything else runs in
containers:

- **`db`:** `postgis/postgis:18-3.7`, with its data in a named volume. It
  is published on `127.0.0.1:5433` for a SQL client.
- **`web`:** built from the `Dockerfile` on `python:3.14-slim`, with GDAL
  from apt. Its three stages are a shared base, `dev` (adds the test
  tools) and `runtime` (the default, with static files collected).
- **Two compose files:**
  - `compose.yaml` is the production-like stack: gunicorn, `DEBUG` off,
    and healthchecks for both services;
  - `compose.override.yaml`, which `docker compose up` applies
    automatically, makes it the development stack: the dev server, the
    source mounted so changes reload, and `DEBUG` on.
- **`entrypoint.sh` prepares the database** whenever the web server
  starts: it applies migrations, creates the cache table and loads the
  stations, skipping the load when the file is unchanged. So
  `docker compose up --build` is the whole setup.
- **Tests run in the dev container** against the real PostGIS
  (`docker compose run --rm web pytest`). CI builds the same image and
  runs the same commands.

## Alternatives considered

- **PostgreSQL and GDAL on the host.** That's the usual Django setup, but
  it means OSGeo4W or Homebrew packages, matching library versions, and
  instructions for each operating system.
- **SpatiaLite for tests.** No database server, but spatial behaviour
  differs from PostGIS, so tests could pass against a database the app
  never runs on.
- **A cloud database.** That needs an account and credentials for each
  reviewer.

## Consequences

- **One command:** `docker compose up --build` runs the app; no `.env` is
  needed for development.
- **Same everywhere:** the developer, CI and a reviewer run the same
  image and database versions.
- **Costs:** the first build takes a few minutes, mostly for GDAL; later
  builds reuse the cached layers. On Windows, a source tree mounted from
  the host has slower file access, and the dev server notices changes by
  polling.
- **Host tools are optional:** a host Python is only for the editor and
  pre-commit.
