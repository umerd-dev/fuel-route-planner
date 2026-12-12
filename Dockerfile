# syntax=docker/dockerfile:1

# --- base: system libraries + runtime Python dependencies --------------------
FROM python:3.14-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# GeoDjango system libraries (GDAL pulls in GEOS and PROJ). Installed first so
# this slow layer stays cached when only Python code or requirements change.
RUN apt-get update \
    && apt-get install -y --no-install-recommends binutils gdal-bin \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 app \
    && install -d -o app -g app /app

WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt

EXPOSE 8000
ENTRYPOINT ["sh", "/app/entrypoint.sh"]
# Bind address, workers, timeouts and the access log: gunicorn.conf.py.
CMD ["gunicorn", "config.wsgi:application"]

# --- dev: adds test and tooling dependencies (used by compose.override.yaml) --
FROM base AS dev
COPY requirements-dev.txt ./
RUN pip install -r requirements-dev.txt
COPY --chown=app:app . .
USER app

# --- runtime: production-like image (default target) -------------------------
FROM base AS runtime
COPY --chown=app:app . .
USER app
# Static files are served by WhiteNoise; DEBUG only lets settings load here.
RUN DJANGO_DEBUG=true python manage.py collectstatic --noinput
