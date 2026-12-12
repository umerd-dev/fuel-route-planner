from decimal import Decimal
from io import StringIO

import pytest
from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection

from stations.models import DatasetVersion, Station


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


@pytest.fixture
def make_station(db):
    """Factory for stations at a given longitude/latitude."""

    def make(opis_id, lng, lat, price="3.199"):
        return Station.objects.create(
            opis_id=opis_id,
            name=f"STOP #{opis_id}",
            address="I-80, EXIT 1",
            city="Testville",
            state="IA",
            price=Decimal(price),
            location=Point(lng, lat, srid=4326),
            geocode_source=Station.GeocodeSource.GAZETTEER,
        )

    return make


@pytest.fixture(scope="module")
def station_dataset(django_db_setup, django_db_blocker):
    """All 6,626 stations, loaded once for a test module and removed after.

    Committed outside the tests' transactions, so every test in the module
    sees them; the planner's statistics are refreshed as in the running app.
    """
    with django_db_blocker.unblock():
        call_command("load_stations", stdout=StringIO())
        with connection.cursor() as cursor:
            cursor.execute(f"ANALYZE {Station._meta.db_table}")
    yield
    with django_db_blocker.unblock():
        Station.objects.all().delete()
        DatasetVersion.objects.all().delete()


@pytest.fixture
def memory_cache(settings):
    """An empty in-memory cache instead of the database one."""
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    yield
    cache.clear()
