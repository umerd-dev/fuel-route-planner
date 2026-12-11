from dataclasses import replace
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.db import DataError

from stations.dataset import COLUMNS, DATASET_PATH, GeocodedStation, read_stations, write_stations
from stations.models import DatasetVersion, Station

BIG_CABIN = GeocodedStation(
    opis_id=7,
    name="WOODSHED OF BIG CABIN",
    address="I-44, EXIT 283",
    city="Big Cabin",
    state="OK",
    rack_id=307,
    price=Decimal("3.00733333"),
    duplicate_count=2,
    lat=36.537602,
    lng=-95.229368,
    geocode_source="gazetteer",
)
BREEZEWOOD = GeocodedStation(
    opis_id=9,
    name="TA BREEZEWOOD",
    address="I-70, EXIT 161",
    city="Breezewood",
    state="PA",
    rack_id=None,
    price=Decimal("3.459"),
    lat=39.999,
    lng=-78.24,
    geocode_source="geonames",
)


@pytest.fixture
def dataset(tmp_path):
    path = tmp_path / "stations.csv"

    def write(*stations):
        write_stations(path, stations)
        return path

    return write


def load(path=None, *args):
    out = StringIO()
    path_args = ["--path", str(path)] if path else []
    call_command("load_stations", *path_args, *args, stdout=out)
    return out.getvalue()


@pytest.mark.django_db
def test_load_creates_stations_with_lng_lat_points(dataset):
    output = load(dataset(BIG_CABIN, BREEZEWOOD))

    station = Station.objects.get(opis_id=7)
    assert (station.location.x, station.location.y) == (-95.229368, 36.537602)
    assert station.price == Decimal("3.00733333")
    assert (station.rack_id, station.duplicate_count, station.is_active) == (307, 2, True)
    assert Station.objects.get(opis_id=9).rack_id is None
    assert "2 stations (2 new, 0 updated, 0 deactivated)" in output
    assert DatasetVersion.objects.get(name="stations").rows == 2


@pytest.mark.django_db
def test_unchanged_file_is_skipped_unless_forced(dataset):
    path = dataset(BIG_CABIN)
    load(path)
    Station.objects.filter(opis_id=7).update(price=Decimal("9.99"))

    assert "up to date" in load(path)
    assert Station.objects.get(opis_id=7).price == Decimal("9.99")

    assert "0 new, 1 updated" in load(path, "--force")
    assert Station.objects.get(opis_id=7).price == Decimal("3.00733333")


@pytest.mark.django_db
def test_reload_updates_prices_and_deactivates_missing_stations(dataset):
    load(dataset(BIG_CABIN, BREEZEWOOD))

    output = load(dataset(replace(BIG_CABIN, price=Decimal("3.10"))))

    assert Station.objects.get(opis_id=7).price == Decimal("3.10")
    assert Station.objects.get(opis_id=9).is_active is False
    assert "0 new, 1 updated, 1 deactivated" in output

    load(dataset(BIG_CABIN, BREEZEWOOD))
    assert Station.objects.get(opis_id=9).is_active is True


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("content", "problem"),
    [
        (",".join(COLUMNS) + "\n", "has no stations"),
        (",".join(COLUMNS) + "\n7,A,B,C,OK,,3.1,1,36.5,-95.2,guess\n", "line 2: unknown"),
        ("opis_id,name\n7,A\n", "must have the columns"),
    ],
)
def test_bad_file_fails_and_keeps_existing_data(dataset, content, problem):
    load(dataset(BREEZEWOOD))
    path = dataset()
    path.write_text(content, encoding="utf-8")

    with pytest.raises(CommandError, match=problem):
        load(path)

    assert list(Station.objects.values_list("opis_id", "is_active")) == [(9, True)]


@pytest.mark.django_db
def test_missing_file_is_a_command_error(tmp_path):
    with pytest.raises(CommandError, match="No such file"):
        load(tmp_path / "missing.csv")


@pytest.mark.django_db
def test_stations_removed_behind_its_back_are_reloaded(dataset):
    path = dataset(BIG_CABIN, BREEZEWOOD)
    load(path)
    Station.objects.filter(opis_id=9).delete()

    assert "1 new, 1 updated" in load(path)
    assert Station.objects.filter(is_active=True).count() == 2


@pytest.mark.django_db
def test_deactivation_records_when_it_happened(dataset):
    load(dataset(BIG_CABIN, BREEZEWOOD))
    loaded_at = Station.objects.get(opis_id=9).updated_at

    load(dataset(BIG_CABIN))

    assert Station.objects.get(opis_id=9).updated_at > loaded_at


@pytest.mark.django_db
def test_database_errors_become_command_errors(dataset, monkeypatch):
    def fail(*args, **kwargs):
        raise DataError("value out of range")

    load(dataset(BREEZEWOOD))
    monkeypatch.setattr(Station.objects, "bulk_create", fail)

    with pytest.raises(CommandError, match="failed: value out of range"):
        load(dataset(BIG_CABIN))
    assert list(Station.objects.values_list("opis_id", "is_active")) == [(9, True)]


@pytest.mark.django_db
def test_committed_dataset_loads():
    rows = sum(1 for _ in read_stations(DATASET_PATH))

    assert f"{rows:,} stations" in load()
    assert Station.objects.count() == rows
