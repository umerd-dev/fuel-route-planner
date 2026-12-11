#!/bin/sh
set -e

# Prepare the database only when starting the web server, not for one-off
# commands such as pytest or manage.py shell. The db service is already
# healthy here (compose waits for its healthcheck).
case "$*" in
  gunicorn*|*"manage.py runserver"*)
    python manage.py migrate --noinput
    python manage.py createcachetable
    python manage.py load_stations  # skipped when the dataset is unchanged
    ;;
esac

exec "$@"
