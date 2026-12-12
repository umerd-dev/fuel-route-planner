"""Limits on trip planning per client address.

Every plan may geocode and route, spending the free providers' daily
quota, so the API and the map page share one budget per address: a short
burst limit and a daily one (settings.PLAN_THROTTLE_RATES). Only valid
requests count: correcting a typo spends nothing. The counts live in the
default cache, shared by all workers.
"""

from django.conf import settings
from rest_framework.throttling import SimpleRateThrottle


class PlanThrottle(SimpleRateThrottle):
    """Plans per client address in one window (``scope`` names the rate).

    The address is REMOTE_ADDR, or the client's address from
    X-Forwarded-For behind as many proxies as REST_FRAMEWORK's NUM_PROXIES.
    """

    def get_rate(self) -> str | None:
        # Read per request, not once at import, so deployments and tests
        # can change it.
        return settings.PLAN_THROTTLE_RATES[self.scope]

    def get_cache_key(self, request, view) -> str:
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class PlanBurstThrottle(PlanThrottle):
    scope = "plan_burst"


class PlanDailyThrottle(PlanThrottle):
    scope = "plan_daily"


PLAN_THROTTLES = (PlanBurstThrottle, PlanDailyThrottle)


def plan_throttle_wait(request, view) -> float | None:
    """Seconds until this address may plan again, or None if it may now.

    Every limit counts the request when it allows it, as DRF's own check
    does. A limit lowered since the address's last requests may refuse
    without knowing a wait (DRF's wait() is None then): it waits its whole
    window.
    """
    waits = []
    for throttle in (throttle_class() for throttle_class in PLAN_THROTTLES):
        if not throttle.allow_request(request, view):
            wait = throttle.wait()
            waits.append(throttle.duration if wait is None else wait)
    return max(waits, default=None)
