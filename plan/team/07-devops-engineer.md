# DevOps Engineer: Docker, PostGIS, CI and Running It

**Owner role:** DevOps Engineer
**Revision 2:** **everything runs in Docker**, including PostgreSQL/PostGIS. PostgreSQL is not installed on the host, and GeoDjango's GDAL/GEOS/PROJ libraries are hard to set up on Windows.

## 1. What's on this machine (checked 2026-12-11)

| Tool | Status |
|---|---|
| Python | 3.14.11 (`py`, `python`, `python3`). **Optional for the host**: editor support and ruff only. |
| PostgreSQL | **Not installed. Not needed**: it runs in a container. |
| Docker CLI | 29.2.1, **Compose v5.0.2** |
| Docker engine | **Not running.** Start Docker Desktop (WSL2 backend) before Day 1. |
| git | 2.53 |

## 2. Development model: containers only

| Service | Image | Purpose |
|---|---|---|
| `db` | `postgis/postgis:<pg>-<postgis>` (newest stable tag, pinned on Day 1, e.g. `17-3.5`) | PostgreSQL + PostGIS. Named volume `pgdata`. Healthcheck `pg_isready`. |
| `web` | built from `Dockerfile` (`python:3.14-slim`, plus `gdal-bin libgdal-dev libgeos-dev libproj-dev binutils`) | Django. Waits for `db` to report healthy (`depends_on: condition: service_healthy`). |
| `redis` | `redis:7-alpine`, **optional**, `profiles: [redis]` | Shared cache. |

**Compose files:**
- `compose.yaml`: the production-like base. `web` runs `gunicorn` and the code is baked into the image.
- `compose.override.yaml` (committed): development overrides that `docker compose up` applies automatically. It runs `runserver 0.0.0.0:8000`, **mounts the repo into the container** (bind mount `.:/app`) so code edits reload, and sets `DJANGO_DEBUG=true`.
- Production-like run: `docker compose -f compose.yaml up --build`.

**`entrypoint.sh`:** `migrate --noinput` → `load_stations` (skipped if the data hasn't changed) → run the command.

**Port:** Postgres is published only on `127.0.0.1:5433`, which avoids clashes and makes it available to a GUI client such as DBeaver. The app connects internally at `db:5432`.

## 3. Everyday commands (Windows PowerShell or Git Bash)

```
docker compose up --build -d                     # start db + web
docker compose logs -f web
docker compose exec web python manage.py shell
docker compose run --rm web pytest
docker compose run --rm web python manage.py makemigrations
docker compose exec db psql -U fuel -d fuel      # SQL console
docker compose down            # stop (data kept)    |  down -v  # reset the database
```
These go in the README. There's no Makefile, because Windows doesn't have `make` by default.

## 4. Windows / Docker Desktop notes

- Mounting a repo on `D:\` gives slow file I/O, and file-change events don't reach the container. Django's default **StatReloader polls for changes**, so reloading still works. If it's too slow, the repo can be moved into the WSL file system later.
- Line endings: `.gitattributes` forces **LF for `*.sh`**, otherwise `entrypoint.sh` fails in Linux with `/bin/sh^M`.
- Give Docker Desktop at least 4 GB of memory.

## 5. Configuration (`.env.example`)

```
DJANGO_SECRET_KEY=change-me
DJANGO_DEBUG=true
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
POSTGRES_DB=fuel
POSTGRES_USER=fuel
POSTGRES_PASSWORD=fuel-local-only
DATABASE_URL=postgis://fuel:fuel-local-only@db:5432/fuel
ORS_API_KEY=                 # empty -> OSRM fallback
ROUTING_PROVIDER=ors
CACHE_URL=locmem://          # or redis://redis:6379/0 with --profile redis
DEFAULT_MAX_DETOUR_MILES=5
```
`.env` is git-ignored. The compose file falls back to `.env.example` defaults, so a reviewer can start it without creating `.env`. Without an ORS key, the OSRM fallback is used. **Hide the key in the Loom.**

## 6. Dependencies

`requirements.in` and `requirements-dev.in`, compiled with pip-tools inside the container into pinned `requirements*.txt`. Key packages: `Django`, `djangorestframework`, `drf-spectacular`, `psycopg[binary]`, `django-environ`, `httpx`, `numpy`, `gunicorn`. **GDAL is installed through apt** in the image, not pip.
**Day 1, first hour:** confirm the pinned Django 6.x supports Python 3.14, and that GeoDjango finds `libgdal` in the image (`python -c "from django.contrib.gis.gdal import gdal_version; print(gdal_version())"`).

## 7. CI (GitHub Actions)

```yaml
services:
  db:
    image: postgis/postgis:<same tag as compose>
    env: {POSTGRES_DB: fuel, POSTGRES_USER: fuel, POSTGRES_PASSWORD: fuel}
    options: --health-cmd pg_isready
```
Steps: build the `web` image (with the build cache) → run ruff, `makemigrations --check` and pytest with coverage inside the image against the service database → upload coverage. The image and Postgres version match local development exactly.

## 8. Running it in production-like conditions

- Structured logs per request (timings, cache hit, external call counts, status).
- Healthchecks: `db` uses `pg_isready`; `web` uses `/api/v1/health/` (database connection plus PostGIS version).
- DRF throttling protects the free ORS quota.
- pre-commit: ruff, end-of-file fixes, `detect-secrets`, a check for large files.

## 9. My tasks

1. Before Day 1: start Docker Desktop, pull the `postgis/postgis` and `python:3.14-slim` images.
2. Dockerfile (GDAL layers first so builds cache well), compose base and override, entrypoint, `.gitattributes`, `.env.example`.
3. Confirm GeoDjango + Python 3.14 + GDAL in the image (first hour of Day 1).
4. CI workflow with the PostGIS service; pre-commit.
5. Logging and healthchecks.
