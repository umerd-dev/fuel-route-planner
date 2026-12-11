"""One shared HTTP client for the providers, and its error handling."""

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from typing import Any

import httpx

from routing.clients.base import ProviderError, ProviderTimeout

logger = logging.getLogger(__name__)

USER_AGENT = "fuel-route-planner/1.0"
# Fail fast when a provider is down; a long route takes a few seconds to
# compute, so reading gets longer.
TIMEOUT = httpx.Timeout(10.0, connect=3.0)


def build_http_client() -> httpx.Client:
    # retries=1: one more attempt when the connection itself fails. A
    # request that reached the provider is never sent twice.
    return httpx.Client(
        timeout=TIMEOUT,
        transport=httpx.HTTPTransport(retries=1),
        headers={"User-Agent": USER_AGENT},
    )


@cache
def shared_http_client() -> httpx.Client:
    """Keep-alive connections shared by every request in the process."""
    return build_http_client()


def send(
    client: httpx.Client, provider: str, method: str, url: str, **kwargs: Any
) -> tuple[httpx.Response, Any]:
    """Send a request; return the response and its JSON body (None if the
    body is not JSON). Network failures become ProviderError.

    Messages name the provider and the failure only: never the request,
    whose headers may carry an API key.
    """
    started = time.perf_counter()
    try:
        response = client.request(method, url, **kwargs)
    except httpx.TimeoutException as exc:
        logger.warning("%s timed out", provider)
        raise ProviderTimeout(f"{provider} did not answer in time") from exc
    except httpx.HTTPError as exc:
        logger.warning("%s unreachable: %s", provider, type(exc).__name__)
        raise ProviderError(f"{provider} is unreachable") from exc
    elapsed_ms = (time.perf_counter() - started) * 1000
    logger.info("%s answered %s in %.0f ms", provider, response.status_code, elapsed_ms)
    try:
        body = response.json()
    except ValueError:
        body = None
    return response, body


@contextmanager
def parsing(provider: str, response: httpx.Response) -> Iterator[None]:
    """Turn a body that is not shaped as expected into ProviderError."""
    try:
        yield
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        logger.warning("%s answered %s with an unexpected body", provider, response.status_code)
        raise ProviderError(f"{provider} answered {response.status_code} unexpectedly") from exc
