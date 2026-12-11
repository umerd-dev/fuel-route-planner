import csv

import pytest

from scripts import build_stations
from scripts.build_stations import main
from stations.geocoding import GAZETTEER, Geocoder, PlaceIndex, Point

CSV = """OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price
20,PILOT TRAVEL CENTER #1243,"I-8, EXIT 119",Gila Bend,AZ,930,3.899
20,PILOT #1243,"I-8, EXIT 119",Gila Bend,AZ,930,3.799
9,KWIK TRIP #796,"I-94, EXIT 143",Tomah,WI,420,3.287
55,FLYING J,"HWY 401, EXIT 1",Toronto,ON,1,4.10
77,BROKEN ROW,"I-1, EXIT 1",Nowhere,TX,1,n/a
"""


@pytest.fixture
def offline_geocoder(monkeypatch):
    """Knows Gila Bend only, so Tomah needs review."""
    index = PlaceIndex()
    index.add("GILABEND", "AZ", Point(32.947, -112.717))
    monkeypatch.setattr(
        build_stations,
        "build_geocoder",
        lambda overrides: Geocoder([(GAZETTEER, index)], overrides),
    )


def test_main_writes_dataset_and_report(tmp_path, capsys, offline_geocoder):
    prices = tmp_path / "prices.csv"
    prices.write_text(CSV)
    out = tmp_path / "out"
    output, report, review = out / "stations.csv", out / "report.md", out / "review.csv"

    no_overrides = tmp_path / "overrides.csv"
    no_overrides.write_text("city,state,lat,lng,source,reason\n")
    args = ["--input", str(prices), "--output", str(output), "--report", str(report)]
    args += ["--overrides", str(no_overrides)]
    assert main([*args, "--review", str(review)]) == 0

    (row,) = csv.DictReader(output.open(encoding="utf-8"))
    assert row == {
        "opis_id": "20",
        "name": "PILOT #1243",
        "address": "I-8, EXIT 119",
        "city": "Gila Bend",
        "state": "AZ",
        "rack_id": "930",
        "price": "3.799",
        "duplicate_count": "2",
        "lat": "32.947000",
        "lng": "-112.717000",
        "geocode_source": "gazetteer",
    }
    text = report.read_text()
    assert "| **Unique US stations** | **2** |" in text
    assert "| `invalid_price` | 1 |" in text
    assert "| ON | 1 |" in text
    assert "| US Census Gazetteer | 1 |" in text
    assert "| **Geocoded** | **1 (50.00%)** |" in text
    assert "| Tomah | WI | 1 |" in text
    assert list(csv.reader(review.open(encoding="utf-8"))) == [
        ["city", "state", "stations", "source", "candidate", "lat", "lng"],
        ["Tomah", "WI", "9 KWIK TRIP #796 (I-94, EXIT 143)", "", "", "", ""],
    ]
    printed = capsys.readouterr().out
    assert "5 rows -> 2 unique US stations -> 1 geocoded (50.00%)" in printed
    assert "Cities waiting for review: 1" in printed

    assert main([*args, "--review", str(review), "--strict"]) == 1
