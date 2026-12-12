"""Settings read from the environment.

Settings are read once, at import, so each case runs config/settings.py
afresh, as a new module, with the environment it tests; Django's own
settings are left alone. Django's deploy check runs in a process of its
own.
"""

import importlib.util
import os
import re
import secrets
import subprocess
import sys

import pytest

import config.settings

SETTINGS_FILE = config.settings.__file__
SECRET = secrets.token_urlsafe(50)
HTTPS_VARIABLES = ("DJANGO_BEHIND_TLS_PROXY", "DJANGO_HTTPS_ONLY", "DJANGO_HSTS_SECONDS")
# HSTS for subdomains and the browsers' preload list are for the domain's
# owner to decide: both reach beyond this app and are hard to undo.
OWNER_DECISIONS = {"security.W005", "security.W021"}


@pytest.fixture
def load(monkeypatch):
    """Production settings with only the given HTTPS variables set."""

    def load_with(**env: str):
        for name in HTTPS_VARIABLES:
            monkeypatch.delenv(name, raising=False)
        for name, value in ({"DJANGO_DEBUG": "false", "DJANGO_SECRET_KEY": SECRET} | env).items():
            monkeypatch.setenv(name, value)
        spec = importlib.util.spec_from_file_location("settings_under_test", SETTINGS_FILE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    return load_with


def test_https_settings_are_off_by_default(load):
    settings = load()

    for name in ("SECURE_PROXY_SSL_HEADER", "SECURE_SSL_REDIRECT", "SECURE_HSTS_SECONDS"):
        assert not hasattr(settings, name)  # Django's defaults: off
    assert not hasattr(settings, "SESSION_COOKIE_SECURE")


def test_behind_a_tls_proxy_its_forwarded_proto_is_trusted(load):
    settings = load(DJANGO_BEHIND_TLS_PROXY="true")

    assert settings.SECURE_PROXY_SSL_HEADER == ("HTTP_X_FORWARDED_PROTO", "https")
    assert not hasattr(settings, "SECURE_SSL_REDIRECT")  # the proxy may still serve HTTP


def test_https_only_redirects_and_secures_cookies(load):
    settings = load(DJANGO_HTTPS_ONLY="true", DJANGO_HSTS_SECONDS="600")

    assert settings.SECURE_SSL_REDIRECT
    assert settings.SESSION_COOKIE_SECURE and settings.CSRF_COOKIE_SECURE
    assert settings.SECURE_HSTS_SECONDS == 600
    # The container healthcheck calls the app over plain HTTP.
    assert settings.SECURE_REDIRECT_EXEMPT == [r"^api/v1/health/$"]


def test_an_https_deployment_passes_djangos_deploy_checks():
    environ = {key: value for key, value in os.environ.items() if key not in HTTPS_VARIABLES}
    environ |= {
        "DJANGO_DEBUG": "false",
        "DJANGO_SECRET_KEY": SECRET,
        "DJANGO_HTTPS_ONLY": "true",
        "DJANGO_BEHIND_TLS_PROXY": "true",
    }
    result = subprocess.run(
        [sys.executable, "manage.py", "check", "--deploy"],
        env=environ,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    warnings = set(re.findall(r"\((security\.\w+)\)", result.stdout + result.stderr))
    assert warnings <= OWNER_DECISIONS


def test_the_cache_has_room_for_every_clients_plan_counts(load):
    # Tests use an in-memory cache of their own (tests/conftest.py).
    assert load().CACHES["default"]["OPTIONS"]["MAX_ENTRIES"] == 100_000
