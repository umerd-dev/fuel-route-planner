from decimal import Decimal

import pytest
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.db import IntegrityError

from stations.models import Station


def test_geography_distance_filter_uses_real_miles(make_station):
    origin = Point(-93.6, 41.6, srid=4326)  # Des Moines, IA
    near = make_station(1, -93.6, 41.65)  # ~3.5 mi north
    make_station(2, -93.6, 41.75)  # ~10.4 mi north

    within_five = Station.objects.filter(location__dwithin=(origin, D(mi=5)))

    assert list(within_five) == [near]


def test_price_must_be_positive(make_station):
    with pytest.raises(IntegrityError):
        make_station(3, -93.6, 41.6, price="0")


def test_str_shows_name_and_place(make_station):
    assert str(make_station(4, -93.6, 41.6)) == "STOP #4 (Testville, IA)"


def test_price_keeps_all_source_decimal_places(make_station):
    station = make_station(5, -93.6, 41.6, price="3.00733333")
    station.refresh_from_db()

    assert station.price == Decimal("3.00733333")
