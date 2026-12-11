from scripts.build_stations import main

CSV = """OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price
20,PILOT TRAVEL CENTER #1243,"I-8, EXIT 119",Gila Bend,AZ,930,3.899
20,PILOT #1243,"I-8, EXIT 119",Gila Bend,AZ,930,3.799
9,KWIK TRIP #796,"I-94, EXIT 143",Tomah,WI,420,3.287
55,FLYING J,"HWY 401, EXIT 1",Toronto,ON,1,4.10
77,BROKEN ROW,"I-1, EXIT 1",Nowhere,TX,1,n/a
"""


def write_csv(tmp_path):
    path = tmp_path / "prices.csv"
    path.write_text(CSV)
    return path


def test_main_writes_report(tmp_path, capsys):
    report_path = tmp_path / "out" / "report.md"

    assert main(["--input", str(write_csv(tmp_path)), "--report", str(report_path)]) == 0

    text = report_path.read_text()
    assert "| **Unique US stations** | **2** |" in text
    assert "| `invalid_price` | 1 |" in text
    assert "| ON | 1 |" in text
    assert "5 rows -> 2 unique US stations" in capsys.readouterr().out
