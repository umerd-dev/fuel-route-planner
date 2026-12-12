"""The corridor query on the real dataset: it must use the spatial index.

On an almost empty table the planner rightly prefers a sequential scan, so
these tests load all 6,626 stations and refresh the planner's statistics,
as the running app has them.
"""

import time
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection

from stations.models import Station
from stations.repository import PostgisStationRepository, corridor_query
from tests.routing.fixtures import ors_line

RADIUS_MILES = 5


@pytest.fixture
def dataset(db):
    call_command("load_stations", stdout=StringIO())
    with connection.cursor() as cursor:
        cursor.execute(f"ANALYZE {Station._meta.db_table}")


@pytest.fixture
def coast_to_coast():
    """Seattle to Boston: 3,100 miles, 62 pieces."""
    line, _ = ors_line("seattle_boston")
    return line


def location_index() -> str:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT indexname FROM pg_indexes WHERE tablename = %s AND indexdef LIKE %s",
            [Station._meta.db_table, "%USING gist (location)%"],
        )
        (name,) = cursor.fetchone()
    return name


def test_the_corridor_query_uses_the_spatial_index(dataset, coast_to_coast):
    sql, params = corridor_query(coast_to_coast, RADIUS_MILES)
    with connection.cursor() as cursor:
        cursor.execute(f"EXPLAIN {sql}", params)
        plan = "\n".join(row[0] for row in cursor.fetchall())

    assert f"Index Scan using {location_index()}" in plan
    assert "Seq Scan" not in plan


@pytest.mark.slow
def test_the_corridor_query_is_fast_coast_to_coast(dataset, coast_to_coast):
    repository = PostgisStationRepository()
    stations = repository.find_near_route(coast_to_coast, RADIUS_MILES)
    timings = []
    for _ in range(3):
        start = time.perf_counter()
        repository.find_near_route(coast_to_coast, RADIUS_MILES)
        timings.append(time.perf_counter() - start)

    assert len(stations) > 300
    # Seconds, including simplifying and cutting the route; about 50 ms on a laptop.
    assert min(timings) < 0.1
