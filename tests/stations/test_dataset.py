from decimal import Decimal

import pytest

from stations import dataset
from stations.dataset import COLUMNS, GeocodedStation, read_stations, write_stations
from stations.models import Station


def test_write_stations_writes_every_field(tmp_path):
    path = tmp_path / "stations.csv"
    station = GeocodedStation(
        opis_id=7,
        name="WOODSHED OF BIG CABIN",
        address="I-44, EXIT 283 & US-69",
        city="Big Cabin",
        state="OK",
        rack_id=None,
        price=Decimal("3.00733333"),
        lat=36.5376021,
        lng=-95.2293684,
        geocode_source="gazetteer",
    )

    write_stations(path, [station])

    assert path.read_bytes().decode() == (
        ",".join(COLUMNS) + "\n"
        '7,WOODSHED OF BIG CABIN,"I-44, EXIT 283 & US-69",Big Cabin,OK,,3.00733333,1,'
        "36.537602,-95.229368,gazetteer\n"
    )


def test_geocode_sources_match_model_choices():
    assert {dataset.GAZETTEER, dataset.GEONAMES, dataset.NOMINATIM} == dataset.SOURCES
    assert set(Station.GeocodeSource.values) == dataset.SOURCES


def test_read_stations_round_trips_the_written_file(tmp_path):
    path = tmp_path / "stations.csv"
    station = GeocodedStation(
        opis_id=7,
        name="WOODSHED OF BIG CABIN",
        address="I-44, EXIT 283 & US-69",
        city="Big Cabin",
        state="OK",
        rack_id=307,
        price=Decimal("3.00733333"),
        duplicate_count=2,
        lat=36.537602,
        lng=-95.229368,
        geocode_source="gazetteer",
    )
    write_stations(path, [station])

    assert list(read_stations(path)) == [station]


@pytest.mark.parametrize(
    ("row", "problem"),
    [
        ("7,A,B,C,OK,,cheap,1,36.5,-95.2,gazetteer", "line 2: invalid price 'cheap'"),
        ("7,A,B,C,OK,,3.1,1,36.5,-95.2,guess", "line 2: unknown geocode source 'guess'"),
        ("7,A,B,C,OK,,0,1,36.5,-95.2,gazetteer", "line 2: price must be between 0 and 100"),
        ("7,A,B,C,OK,,NaN,1,36.5,-95.2,gazetteer", "line 2: price must be between"),
        ("7,A,B,C,OK,,100,1,36.5,-95.2,gazetteer", "line 2: price must be between"),
        ("7,A,B,C,OK,,3.1,1,nan,-95.2,gazetteer", "line 2: coordinates nan, -95.2 are out"),
        ("7,A,B,C,OK,,3.1,1,36.5,-195.2,gazetteer", "line 2: coordinates .* out of range"),
        ("-7,A,B,C,OK,,3.1,1,36.5,-95.2,gazetteer", "line 2: IDs must be positive"),
        ("7,A,B,C,OK,-1,3.1,1,36.5,-95.2,gazetteer", "line 2: IDs must be positive"),
        ("7,A,B,C,OK,,3.1,0,36.5,-95.2,gazetteer", "line 2: duplicate_count must be"),
        (
            "7,A,B,C,OK,,3.1,1,36.5,-95.2,gazetteer\n7,A,B,C,OK,,3.2,1,36.5,-95.2,gazetteer",
            "line 3: OPIS ID 7 repeats line 2",
        ),
    ],
)
def test_read_stations_names_the_bad_line(tmp_path, row, problem):
    path = tmp_path / "stations.csv"
    path.write_text(",".join(COLUMNS) + "\n" + row + "\n")

    with pytest.raises(ValueError, match=problem):
        list(read_stations(path))


def test_read_stations_requires_the_dataset_columns(tmp_path):
    path = tmp_path / "stations.csv"
    path.write_text("opis_id,name\n7,A\n")

    with pytest.raises(ValueError, match="must have the columns"):
        list(read_stations(path))
