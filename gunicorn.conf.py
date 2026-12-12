"""gunicorn settings for the production-like stack (read from the cwd).

Environment overrides: WEB_CONCURRENCY (workers) and FORWARDED_ALLOW_IPS
(proxies trusted for X-Forwarded-* headers), both read by gunicorn.
"""

import os

bind = "0.0.0.0:8000"
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))

# A worker is restarted when a request takes longer than this. Planning a
# trip can wait on four provider calls (geocoding the start and finish,
# ORS, then the OSRM fallback), each up to 16 s: a connection attempt and
# one retry of 3 s, then 10 s for the answer (routing/clients/http.py).
# tests/test_gunicorn.py keeps the two in step.
timeout = 90
keepalive = 5

# No access log: the app logs each request itself, as JSON with its query
# string, the trip asked for and what the plan cost (config/middleware.py).
# gunicorn's own messages still go to stderr.
accesslog = None
