from decimal import Decimal

from stations.dataset import COLUMNS, GeocodedStation, write_stations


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
