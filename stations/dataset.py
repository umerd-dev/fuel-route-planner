"""The committed station dataset: written by the offline pipeline and read
by ``load_stations``. Its columns are the fields of ``GeocodedStation``."""

import csv
from collections.abc import Iterable
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from stations.cleaning import StationRecord


@dataclass(frozen=True, kw_only=True)
class GeocodedStation(StationRecord):
    lat: float
    lng: float
    geocode_source: str


COLUMNS = tuple(f.name for f in fields(GeocodedStation))


def write_stations(path: Path, stations: Iterable[GeocodedStation]) -> None:
    """Write the dataset with LF line endings and coordinates to 6 decimals."""
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        for station in stations:
            writer.writerow(
                asdict(station) | {"lat": f"{station.lat:.6f}", "lng": f"{station.lng:.6f}"}
            )
