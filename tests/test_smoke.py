import pytest
from django.db import connection


@pytest.mark.django_db
def test_database_has_postgis_enabled():
    assert connection.ops.spatial_version >= (3,)


def test_geodjango_can_load_gdal():
    from django.contrib.gis.gdal import gdal_version

    assert gdal_version()
