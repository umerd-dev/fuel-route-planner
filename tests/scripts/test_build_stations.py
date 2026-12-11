import csv

import pytest

from scripts import build_stations
from scripts.build_stations import main
from stations.dataset import GAZETTEER
from stations.geocoding import Geocoder, PlaceIndex, Point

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


def test_main_applies_overrides_and_flags_unused_ones(tmp_path, capsys, offline_geocoder):
    prices, overrides = tmp_path / "prices.csv", tmp_path / "overrides.csv"
    prices.write_text(CSV)
    overrides.write_text(
        "city,state,lat,lng,source,reason\n"
        "Tomah,WI,43.98,-90.50,gazetteer,On I-94 exit 143\n"
        "Lewis,NY,44.3,-73.5,gazetteer,On I-87 exit 32\n",
        encoding="utf-8-sig",  # as Excel saves it
    )
    out = tmp_path / "out"
    args = ["--input", str(prices), "--overrides", str(overrides), "--strict"]
    args += ["--output", str(out / "s.csv"), "--report", str(out / "r.md")]

    assert main([*args, "--review", str(out / "review.csv")]) == 0

    text = (out / "r.md").read_text()
    assert "| **Geocoded** | **2 (100.00%)** |" in text
    assert "| Tomah | WI | 1 | US Census Gazetteer | On I-94 exit 143 |" in text
    assert "- Lewis, NY" in text
    assert (out / "review.csv").read_text() == "city,state,stations,source,candidate,lat,lng\n"
    assert "Cities waiting for review" not in capsys.readouterr().out


def test_main_requires_an_explicit_overrides_file_to_exist(tmp_path, offline_geocoder):
    prices = tmp_path / "prices.csv"
    prices.write_text(CSV)

    with pytest.raises(FileNotFoundError):
        main(["--input", str(prices), "--overrides", str(tmp_path / "typo.csv")])


def test_main_requires_the_price_file(capsys):
    with pytest.raises(SystemExit) as exit_info:
        main([])

    assert exit_info.value.code == 2
    assert "--input" in capsys.readouterr().err


def test_main_rejects_a_missing_price_file(tmp_path, capsys):
    with pytest.raises(SystemExit) as exit_info:
        main(["--input", str(tmp_path / "typo.csv")])

    assert exit_info.value.code == 2
    assert "typo.csv is not a file" in capsys.readouterr().err
