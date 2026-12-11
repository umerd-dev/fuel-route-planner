"""Clean the raw OPIS fuel price file into one record per US truck stop.

Pure Python (no Django): used by the offline ``scripts/build_stations.py``
pipeline and unit-tested on small CSV snippets.
"""

import csv
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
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

# Plausible retail diesel price range (USD/gal); anything outside is a data error.
MIN_PRICE = Decimal("1")
MAX_PRICE = Decimal("10")

_WHITESPACE = re.compile(r"\s+")
_STATE_CODE = re.compile(r"[A-Z]{2}")

# The 48 contiguous states + DC: the only area reachable by road once the
# Canadian provinces in the source (ON, AB, BC, ...) are dropped. Alaska and
# Hawaii are excluded here so no later layer needs its own special case.
# fmt: off
CONTIGUOUS_US_STATES = frozenset({
    "AL", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "ID", "IL",
    "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT",
    "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI",
    "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
})
# fmt: on

# Real regions outside the service area; any other code is a data error.
OUT_OF_AREA_REGIONS = frozenset(
    {"AK", "HI"}  # non-contiguous US states
    | {"AB", "BC", "MB", "NB", "NL", "NS", "NT", "NU", "ON", "PE", "QC", "SK", "YT"}  # Canada
)


@dataclass(frozen=True)
class StationRecord:
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    rack_id: int | None
    price: Decimal
    duplicate_count: int = 1


class RowError(ValueError):
    """A source row that cannot be used; ``reason`` is a short report key."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason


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


def _is_ascii_int(value: str) -> bool:
    """``str.isdigit`` also accepts e.g. "²", which ``int()`` cannot parse."""
    return value.isascii() and value.isdecimal()


def _text(value: str | None) -> str:
    """Strip and collapse whitespace (cities are padded to 40 chars in the source)."""
    return _WHITESPACE.sub(" ", value or "").strip()


def normalize_row(row: dict[str, str]) -> StationRecord:
    """Turn one raw row into a validated record, or raise RowError."""
    raw_id = _text(row.get("OPIS Truckstop ID"))
    if not _is_ascii_int(raw_id) or int(raw_id) == 0:
        raise RowError("invalid_opis_id", raw_id)

    name, city = _text(row.get("Truckstop Name")), _text(row.get("City"))
    state = _text(row.get("State")).upper()
    if not name:
        raise RowError("missing_name", raw_id)
    if not city or not _STATE_CODE.fullmatch(state):
        raise RowError("missing_location", raw_id)

    try:
        price = Decimal(_text(row.get("Retail Price")))
    except InvalidOperation:
        raise RowError("invalid_price", raw_id) from None
    if not price.is_finite():  # "NaN" / "Infinity" parse but cannot be compared
        raise RowError("invalid_price", raw_id)
    if not MIN_PRICE <= price <= MAX_PRICE:
        raise RowError("price_out_of_range", f"{raw_id}: {price}")

    raw_rack = _text(row.get("Rack ID"))
    return StationRecord(
        opis_id=int(raw_id),
        name=name,
        address=_text(row.get("Address")),
        city=city,
        state=state,
        rack_id=int(raw_rack) if _is_ascii_int(raw_rack) else None,
        price=price,
    )


def is_us_station(record: StationRecord) -> bool:
    """True for stations in the contiguous USA (48 states + DC)."""
    return record.state in CONTIGUOUS_US_STATES


def deduplicate(records: Iterable[StationRecord]) -> list[StationRecord]:
    """Merge rows that share an OPIS ID, keeping the lowest price.

    The same truck stop appears up to 6 times (name variants such as
    "PILOT TRAVEL CENTER #1243" / "PILOT #1243", different rack prices). A
    driver pays the cheapest available price, so that row wins; ties keep the
    first occurrence. The merged row count is kept for auditing.
    """
    best: dict[int, StationRecord] = {}
    counts: Counter[int] = Counter()
    for record in records:
        counts[record.opis_id] += 1
        current = best.get(record.opis_id)
        if current is None or record.price < current.price:
            best[record.opis_id] = record
    return [
        replace(record, duplicate_count=counts[opis_id]) for opis_id, record in sorted(best.items())
    ]


@dataclass
class CleaningReport:
    """Counts for the data quality report."""

    rows_read: int = 0
    rejected: Counter[str] = field(default_factory=Counter)
    non_us_by_state: Counter[str] = field(default_factory=Counter)
    duplicate_rows_merged: int = 0
    stations: int = 0


def clean(rows: Iterable[dict[str, str]]) -> tuple[list[StationRecord], CleaningReport]:
    """Run every cleaning stage and count what each one removed."""
    report = CleaningReport()
    kept: list[StationRecord] = []
    for row in rows:
        report.rows_read += 1
        try:
            record = normalize_row(row)
        except RowError as error:
            report.rejected[error.reason] += 1
            continue
        if not is_us_station(record):
            if record.state in OUT_OF_AREA_REGIONS:
                report.non_us_by_state[record.state] += 1
            else:
                report.rejected["invalid_state"] += 1
            continue
        kept.append(record)

    stations = deduplicate(kept)
    report.duplicate_rows_merged = len(kept) - len(stations)
    report.stations = len(stations)
    return stations, report
