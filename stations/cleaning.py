"""Clean the raw OPIS fuel price file into one record per US truck stop.

Pure Python (no Django): used by the offline ``scripts/build_stations.py``
pipeline and unit-tested on small CSV snippets.
"""

import csv
from collections.abc import Iterator
from pathlib import Path

COLUMNS = (
    "OPIS Truckstop ID",
    "Truckstop Name",
    "Address",
    "City",
    "State",
    "Rack ID",
    "Retail Price",
)


def read_rows(path: Path) -> Iterator[dict[str, str]]:
    """Yield raw rows as dicts keyed by the source column names.

    The csv module handles quoted fields that contain commas, e.g.
    ``"I-44, EXIT 283 & US-69"``.
    """
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = set(COLUMNS) - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{path} is missing columns: {sorted(missing)}")
        yield from reader
