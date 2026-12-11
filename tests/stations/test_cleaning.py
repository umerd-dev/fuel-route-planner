from decimal import Decimal

import pytest

from stations.cleaning import (
    RowError,
    StationRecord,
    clean,
    deduplicate,
    is_us_station,
    normalize_row,
    read_rows,
)

HEADER = "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price\n"


def raw(**overrides):
    row = {
        "OPIS Truckstop ID": "7",
        "Truckstop Name": "WOODSHED OF BIG CABIN",
        "Address": "I-44, EXIT 283 & US-69",
        "City": "Big Cabin",
        "State": "OK",
        "Rack ID": "307",
        "Retail Price": "3.00733333",
    }
    return row | overrides


def record(opis_id=7, price="3.10", **overrides):
    values = {
        "opis_id": opis_id,
        "name": f"STOP #{opis_id}",
        "address": "I-80, EXIT 1",
        "city": "Testville",
        "state": "IA",
        "rack_id": 1,
        "price": Decimal(price),
    }
    return StationRecord(**(values | overrides))


def test_read_rows_keeps_quoted_commas(tmp_path):
    path = tmp_path / "prices.csv"
    path.write_text(HEADER + '7,WOODSHED,"I-44, EXIT 283 & US-69",Big Cabin,OK,307,3.007\n')

    (row,) = read_rows(path)

    assert row["Address"] == "I-44, EXIT 283 & US-69"


def test_read_rows_rejects_missing_columns(tmp_path):
    path = tmp_path / "prices.csv"
    path.write_text("OPIS Truckstop ID,City\n7,Big Cabin\n")

    with pytest.raises(ValueError, match="missing columns"):
        list(read_rows(path))


def test_normalize_row_ignores_non_ascii_rack_id():
    assert normalize_row(raw(**{"Rack ID": "3\u00b2"})).rack_id is None


def test_normalize_row_cleans_whitespace_and_types():
    result = normalize_row(raw(City="  New   Castle       ", State="ok", **{"Rack ID": ""}))

    assert result == StationRecord(
        opis_id=7,
        name="WOODSHED OF BIG CABIN",
        address="I-44, EXIT 283 & US-69",
        city="New Castle",
        state="OK",
        rack_id=None,
        price=Decimal("3.00733333"),
    )


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"OPIS Truckstop ID": "abc"}, "invalid_opis_id"),
        ({"OPIS Truckstop ID": "0"}, "invalid_opis_id"),
        ({"OPIS Truckstop ID": "12\u00b2"}, "invalid_opis_id"),
        ({"Truckstop Name": "  "}, "missing_name"),
        ({"City": ""}, "missing_location"),
        ({"State": "Oklahoma"}, "missing_location"),
        ({"Retail Price": "n/a"}, "invalid_price"),
        ({"Retail Price": "NaN"}, "invalid_price"),
        ({"Retail Price": "0.50"}, "price_out_of_range"),
        ({"Retail Price": "12.00"}, "price_out_of_range"),
    ],
)
def test_normalize_row_rejects_bad_rows(overrides, reason):
    with pytest.raises(RowError) as excinfo:
        normalize_row(raw(**overrides))

    assert excinfo.value.reason == reason


@pytest.mark.parametrize(
    ("state", "expected"),
    [("TX", True), ("DC", True), ("ON", False), ("AK", False), ("HI", False)],
)
def test_is_us_station(state, expected):
    assert is_us_station(record(state=state)) is expected


def test_deduplicate_keeps_lowest_price_and_counts_rows():
    rows = [
        record(20, "3.899", name="PILOT TRAVEL CENTER #1243"),
        record(9, "3.287"),
        record(20, "3.799", name="PILOT #1243"),
        record(20, "3.950"),
    ]

    result = deduplicate(rows)

    assert [(r.opis_id, r.price, r.name, r.duplicate_count) for r in result] == [
        (9, Decimal("3.287"), "STOP #9", 1),
        (20, Decimal("3.799"), "PILOT #1243", 3),
    ]


def test_deduplicate_tie_keeps_first_row():
    first, second = record(5, "3.10", name="FIRST"), record(5, "3.10", name="SECOND")

    (result,) = deduplicate([first, second])

    assert result.name == "FIRST"


def test_clean_counts_every_stage(tmp_path):
    path = tmp_path / "prices.csv"
    path.write_text(
        HEADER
        + '20,PILOT TRAVEL CENTER #1243,"I-8, EXIT 119",Gila Bend,AZ,930,3.899\n'
        + '20,PILOT #1243,"I-8, EXIT 119",Gila Bend,AZ,930,3.799\n'
        + '9,KWIK TRIP #796,"I-94, EXIT 143",Tomah,WI,420,3.287\n'
        + '55,FLYING J,"HWY 401, EXIT 1",Toronto,ON,1,4.10\n'
        + '77,BROKEN ROW,"I-1, EXIT 1",Nowhere,TX,1,n/a\n'
        + '88,TYPO STATE,"I-2, EXIT 2",Somewhere,XX,1,3.50\n'
    )

    stations, report = clean(read_rows(path))

    assert [s.opis_id for s in stations] == [9, 20]
    assert report.rows_read == 6
    assert report.rejected == {"invalid_price": 1, "invalid_state": 1}
    assert report.non_us_by_state == {"ON": 1}
    assert report.duplicate_rows_merged == 1
    assert report.stations == 2
