"""Build the committed station dataset from the raw fuel price file.

Cleans the file, geocodes each station by city and state, and writes
``stations/data/stations_geocoded.csv`` plus a data quality report. Run it
inside the dev container (the raw file is not part of the runtime image):

    docker compose run --rm web python -m scripts.build_stations

Reference files (US Census Gazetteer, GeoNames) are downloaded once into
``scripts/.cache/``; Nominatim answers are cached in
``scripts/.geocode_cache.json``, so a rerun makes no network calls for
cities it has already seen.

Cities no source can place without guessing are written to
``stations/data/geocode_review.csv`` with their stations and every
candidate place. ``--strict`` exits with status 1 while any are left.
"""

import argparse
import csv
import io
import zipfile
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

import httpx

from stations.cleaning import CleaningReport, clean, read_rows
from stations.dataset import write_stations
from stations.geocoding import (
    GAZETTEER,
    GEONAMES,
    NOMINATIM,
    Geocoder,
    GeocodeReport,
    NominatimLookup,
    geocode_stations,
    read_census_gazetteer,
    read_geonames,
)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "task" / "fuel-prices-for-be-assessment.csv"
DEFAULT_OUTPUT = ROOT / "stations" / "data" / "stations_geocoded.csv"
DEFAULT_REPORT = ROOT / "stations" / "data" / "data_quality_report.md"
DEFAULT_REVIEW = ROOT / "stations" / "data" / "geocode_review.csv"
DOWNLOAD_DIR = ROOT / "scripts" / ".cache"
NOMINATIM_CACHE = ROOT / "scripts" / ".geocode_cache.json"

CENSUS_URL = "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2025_Gazetteer/"
CENSUS_PLACES = "2025_Gaz_place_national"
CENSUS_COUNTY_SUBDIVISIONS = "2025_Gaz_cousubs_national"
GEONAMES_URL = "https://download.geonames.org/export/dump/US.zip"

SOURCE_LABELS = {
    GAZETTEER: "US Census Gazetteer",
    GEONAMES: "GeoNames",
    NOMINATIM: "Nominatim (OpenStreetMap)",
}


def download(url: str) -> Path:
    """Fetch ``url`` into the download cache once and return its path."""
    path = DOWNLOAD_DIR / url.rsplit("/", 1)[1]
    if not path.exists():
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        headers = {"User-Agent": NominatimLookup.USER_AGENT}
        with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=60) as r:
            r.raise_for_status()
            with partial.open("wb") as handle:
                for chunk in r.iter_bytes():
                    handle.write(chunk)
        partial.replace(path)
    return path


@contextmanager
def open_zipped(url: str, member: str) -> Iterator[IO[str]]:
    with zipfile.ZipFile(download(url)) as archive, archive.open(member) as raw:
        yield io.TextIOWrapper(raw, encoding="utf-8", newline="")


def build_geocoder() -> Geocoder:
    """Exact names first: Census places (incorporated before CDPs), Census
    county subdivisions (New England and Mid-Atlantic towns), GeoNames.
    Then Census aliases ("Augusta" for Augusta-Richmond County), and
    Nominatim last."""
    with open_zipped(f"{CENSUS_URL}{CENSUS_PLACES}.zip", f"{CENSUS_PLACES}.txt") as handle:
        places = read_census_gazetteer(handle)
    url = f"{CENSUS_URL}{CENSUS_COUNTY_SUBDIVISIONS}.zip"
    with open_zipped(url, f"{CENSUS_COUNTY_SUBDIVISIONS}.txt") as handle:
        towns = read_census_gazetteer(handle)
    with open_zipped(GEONAMES_URL, "US.txt") as handle:
        geonames = read_geonames(handle)
    return Geocoder(
        [
            (GAZETTEER, places.names),
            (GAZETTEER, places.cdps),
            (GAZETTEER, towns.names),
            (GEONAMES, geonames),
            (GAZETTEER, places.aliases),
            (NOMINATIM, NominatimLookup(NOMINATIM_CACHE)),
        ]
    )


def write_review(path: Path, geocoding: GeocodeReport, geocoder: Geocoder) -> None:
    """One row per candidate place of each city waiting for review.

    The stations' highway addresses usually show which candidate is meant
    ("I-55, EXIT 240" is the Wilmington on I-55). A city with no candidate
    at all gets one row with the candidate columns empty.
    """
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["city", "state", "stations", "source", "candidate", "lat", "lng"])
        for (city, state), stations in sorted(geocoding.unmatched.items()):
            listed = "; ".join(f"{s.opis_id} {s.name} ({s.address})" for s in stations)
            options = geocoder.candidates(city, state) or [("", None)]
            for source, candidate in options:
                place = [candidate.label, *candidate.point] if candidate else ["", "", ""]
                writer.writerow([city, state, listed, source, *place])


def _breakdown(title: str, label: str, counts: Counter[str], cell: str = "{}") -> list[str]:
    """A "label | rows" table for one counter, or nothing when it is empty."""
    if not counts:
        return []
    rows = [f"| {cell.format(key)} | {n:,} |" for key, n in counts.most_common()]
    return ["", f"### {title}", "", f"| {label} | Rows |", "|---|---:|", *rows]


def geocoded_share(cleaning: CleaningReport, geocoding: GeocodeReport) -> str:
    share = geocoding.by_source.total() / cleaning.stations if cleaning.stations else 0
    return f"{share:.2%}"


def render_report(cleaning: CleaningReport, geocoding: GeocodeReport, source: Path) -> str:
    lines = [
        "# Station data quality report",
        "",
        "Generated by `python -m scripts.build_stations`.",
        "",
        f"Source: `{source.name}`",
        "",
        "## Cleaning",
        "",
        "| Step | Rows |",
        "|---|---:|",
        f"| Rows read | {cleaning.rows_read:,} |",
        f"| Rejected (invalid data) | {cleaning.rejected.total():,} |",
        f"| Dropped (outside the contiguous USA) | {cleaning.non_us_by_state.total():,} |",
        f"| Merged duplicates (same OPIS ID) | {cleaning.duplicate_rows_merged:,} |",
        f"| **Unique US stations** | **{cleaning.stations:,}** |",
        *_breakdown("Rejected rows by reason", "Reason", cleaning.rejected, cell="`{}`"),
        *_breakdown("Dropped rows by province/state", "Code", cleaning.non_us_by_state),
        "",
        "## Geocoding",
        "",
        "The file has no coordinates and its addresses are mostly highway exits, so",
        "each station is placed at its city. A city name is only used when it points",
        "to one place in its state; ambiguous or unknown names are never guessed but",
        "listed in `geocode_review.csv` with every candidate place.",
        "",
        "| Source | Stations |",
        "|---|---:|",
        *(f"| {label} | {geocoding.by_source[key]:,} |" for key, label in SOURCE_LABELS.items()),
        f"| Waiting for review (left out) | {sum(map(len, geocoding.unmatched.values())):,} |",
        f"| **Geocoded** | **{geocoding.by_source.total():,}"
        f" ({geocoded_share(cleaning, geocoding)})** |",
    ]
    if geocoding.unmatched:
        lines += [
            "",
            "### Waiting for review",
            "",
            "Candidates are in `geocode_review.csv`.",
            "",
            "| City | State | Stations |",
            "|---|---|---:|",
        ]
        lines += [
            f"| {city} | {state} | {len(stations):,} |"
            for (city, state), stations in sorted(geocoding.unmatched.items())
        ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the geocoded station dataset.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--review", type=Path, default=DEFAULT_REVIEW)
    parser.add_argument(
        "--strict", action="store_true", help="exit with status 1 if any city needs review"
    )
    args = parser.parse_args(argv)

    stations, cleaning = clean(read_rows(args.input))
    geocoder = build_geocoder()
    geocoded, geocoding = geocode_stations(stations, geocoder)

    for path in (args.output, args.report, args.review):
        path.parent.mkdir(parents=True, exist_ok=True)
    write_stations(args.output, geocoded)
    write_review(args.review, geocoding, geocoder)
    report = render_report(cleaning, geocoding, args.input)
    args.report.write_text(report, encoding="utf-8", newline="\n")
    print(
        f"{cleaning.rows_read:,} rows -> {cleaning.stations:,} unique US stations"
        f" -> {len(geocoded):,} geocoded ({geocoded_share(cleaning, geocoding)})"
    )
    print(f"Wrote {args.output}, {args.report} and {args.review}")
    if geocoding.unmatched:
        print(f"Cities waiting for review: {len(geocoding.unmatched)} (see {args.review})")
        if args.strict:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
