"""The committed station dataset: written by the offline pipeline and read
by ``load_stations``. Its columns are the fields of ``GeocodedStation``.

Plain Python (no Django), so the pipeline can run outside the container.
"""

import csv
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, fields
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import IO

from stations.cleaning import StationRecord

DATASET_PATH = Path(__file__).resolve().parent / "data" / "stations_geocoded.csv"

# Where a station's coordinates came from (Station.GeocodeSource mirrors these).
GAZETTEER = "gazetteer"
GEONAMES = "geonames"
NOMINATIM = "nominatim"
SOURCES = frozenset({GAZETTEER, GEONAMES, NOMINATIM})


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


def _decimal(text: str) -> Decimal:
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ValueError(f"invalid price {text!r}") from None


def _problem(station: GeocodedStation) -> str | None:
    """What the database would reject (or a route could not use) in a row."""
    if station.geocode_source not in SOURCES:
        return f"unknown geocode source {station.geocode_source!r}"
    if station.opis_id < 1 or (station.rack_id is not None and station.rack_id < 0):
        return "IDs must be positive"
    if not 1 <= station.duplicate_count <= 32767:
        return "duplicate_count must be between 1 and 32767"
    if not (station.price.is_finite() and 0 < station.price < 100):
        return f"price must be between 0 and 100 USD/gal, not {station.price}"
    # Float comparisons are False for NaN, so this also rejects NaN.
    if not (-90 <= station.lat <= 90 and -180 <= station.lng <= 180):
        return f"coordinates {station.lat}, {station.lng} are out of range"
    return None


def parse_stations(handle: IO[str], source: object) -> Iterator[GeocodedStation]:
    """Parse dataset text, failing with the line number on a bad row.

    ``source`` names the file in error messages.
    """
    reader = csv.DictReader(handle)
    if tuple(reader.fieldnames or ()) != COLUMNS:
        raise ValueError(f"{source} must have the columns {', '.join(COLUMNS)}")
    first_line: dict[int, int] = {}  # opis_id -> line it was first seen on
    for line, row in enumerate(reader, start=2):
        try:
            station = GeocodedStation(
                **row
                | {
                    "opis_id": int(row["opis_id"]),
                    "rack_id": int(row["rack_id"]) if row["rack_id"] else None,
                    "price": _decimal(row["price"]),
                    "duplicate_count": int(row["duplicate_count"]),
                    "lat": float(row["lat"]),
                    "lng": float(row["lng"]),
                }
            )
            problem = _problem(station)
        except (TypeError, ValueError) as error:
            problem = str(error)
        if problem is None and station.opis_id in first_line:
            problem = f"OPIS ID {station.opis_id} repeats line {first_line[station.opis_id]}"
        if problem:
            raise ValueError(f"{source} line {line}: {problem}")
        first_line[station.opis_id] = line
        yield station


def read_stations(path: Path) -> Iterator[GeocodedStation]:
    with path.open(newline="", encoding="utf-8") as handle:
        yield from parse_stations(handle, path)
