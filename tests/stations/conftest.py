from decimal import Decimal

import pytest
from django.contrib.gis.geos import Point

from stations.models import Station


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
