import pytest


@pytest.fixture(autouse=True)
def plain_static_storage(settings):
    """Serve static files without collectstatic in tests.

    Tests run with DEBUG off, so the production manifest storage (and
    WhiteNoise's STATIC_ROOT scan) would expect collected files.
    """
    settings.WHITENOISE_AUTOREFRESH = True
    settings.STORAGES = {
        **settings.STORAGES,
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
