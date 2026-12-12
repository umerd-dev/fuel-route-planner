"""Container healthcheck: exit 0 when /api/v1/health/ answers 200.

Run inside the web container (compose.yaml); it needs no Django setup.
The request carries a Host the app accepts (the first of
DJANGO_ALLOWED_HOSTS), so the check works wherever the app is deployed.
"""

import http.client
import os
import sys
import urllib.request

URL = "http://127.0.0.1:8000/api/v1/health/"
TIMEOUT_SECONDS = 5


def host_header(allowed_hosts: str) -> str:
    """A Host value ALLOWED_HOSTS accepts: its first entry, made concrete."""
    first = allowed_hosts.split(",")[0].strip()
    if first in ("", "*"):
        return "localhost"
    return first.removeprefix(".")  # ".example.com" allows example.com


def main(url: str = URL) -> int:
    host = host_header(os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost"))
    request = urllib.request.Request(url, headers={"Host": host})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return 0 if response.status == 200 else 1
    # URLError and timeouts are OSErrors; a dropped connection may also be
    # an HTTPException (RemoteDisconnected is both).
    except (OSError, http.client.HTTPException) as exc:
        print(f"unhealthy: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
