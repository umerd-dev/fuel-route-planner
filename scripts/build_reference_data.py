"""Build the reference data the location resolver ships with.

Writes ``routing/data/places.txt`` from the US Census Gazetteer (public
domain): every Census place (city, town, CDP) in the contiguous states with
its internal point, so "City, ST" input resolves without a network call.
Census Gazetteer format, trimmed to the columns the resolver reads.

Run inside the dev container; downloads are cached in ``scripts/.cache/``:

    docker compose run --rm web python -m scripts.build_reference_data
"""

import csv

from routing.locations import DATA_DIR, PLACES_PATH
from scripts.build_stations import (
    CENSUS_PLACES,
    CENSUS_URL,
    ROOT,
    open_zipped,
)
from stations.cleaning import CONTIGUOUS_US_STATES

PLACE_COLUMNS = ("USPS", "NAME", "INTPTLAT", "INTPTLONG")


def read_places() -> list[dict[str, str]]:
    with open_zipped(f"{CENSUS_URL}{CENSUS_PLACES}.zip", f"{CENSUS_PLACES}.txt") as handle:
        reader = csv.DictReader(handle, delimiter="|")
        reader.fieldnames = [name.strip() for name in reader.fieldnames or []]
        return [
            {column: row[column].strip() for column in PLACE_COLUMNS}
            for row in reader
            if row["USPS"] in CONTIGUOUS_US_STATES
        ]


def write_places(places: list[dict[str, str]]) -> None:
    with PLACES_PATH.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, PLACE_COLUMNS, delimiter="|", lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(places, key=lambda p: (p["USPS"], p["NAME"])))


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    places = read_places()
    write_places(places)
    print(f"{PLACES_PATH.relative_to(ROOT)}: {len(places):,} places")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
