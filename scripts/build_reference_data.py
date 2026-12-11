"""Build the reference data the location resolver ships with.

Writes, from US Census files (public domain):

- ``routing/data/places.txt``: every Census place (city, town, CDP) in the
  contiguous states with its internal point, so "City, ST" input resolves
  without a network call. Census Gazetteer format, trimmed to the columns
  the resolver reads.
- ``routing/data/contiguous_us.geojson``: the outline of the contiguous
  United States, to reject coordinates outside it.

Run inside the dev container (it needs GDAL); downloads are cached in
``scripts/.cache/``:

    docker compose run --rm web python -m scripts.build_reference_data
"""

import csv
import json
import os
import zipfile

# GDAL reads the settings when imported.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from django.contrib.gis.gdal import DataSource
from django.contrib.gis.geos import GEOSGeometry, MultiPolygon, Point, Polygon

from routing.locations import DATA_DIR, OUTLINE_PATH, PLACES_PATH
from scripts.build_stations import (
    CENSUS_PLACES,
    CENSUS_URL,
    DOWNLOAD_DIR,
    ROOT,
    download,
    open_zipped,
)
from stations.cleaning import CONTIGUOUS_US_STATES

PLACE_COLUMNS = ("USPS", "NAME", "INTPTLAT", "INTPTLONG")

# Cartographic boundary of the nation at 1:5,000,000: accurate at the land
# borders (Detroit and Windsor, El Paso and Ciudad Juarez fall on the right
# sides) and small once simplified.
NATION_URL = "https://www2.census.gov/geo/tiger/GENZ2024/shp/cb_2024_us_nation_5m.zip"
# Keeps the 48 states and DC; drops Alaska, Hawaii and the territories.
CONTIGUOUS_BOX = (-125.5, 24.0, -66.5, 49.6)
SIMPLIFY_DEGREES = 0.002  # about 200 m
# The generalised shoreline cuts off some coastal and island towns
# (Alameda, CA); a disc this size (about 2 km) around each puts them back.
PLACE_PATCH_DEGREES = 0.02
DECIMALS = 5  # about 1 m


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


def nation_outline() -> GEOSGeometry:
    archive = download(NATION_URL)
    folder = DOWNLOAD_DIR / archive.stem
    with zipfile.ZipFile(archive) as handle:
        handle.extractall(folder)
    shapefile = next(folder.glob("*.shp"))
    nation = DataSource(str(shapefile))[0][0].geom.geos
    box = Polygon.from_bbox(CONTIGUOUS_BOX)
    box.srid = nation.srid
    return nation.intersection(box).simplify(SIMPLIFY_DEGREES, preserve_topology=True)


def patch_places(outline: GEOSGeometry, places: list[dict[str, str]]) -> tuple[GEOSGeometry, int]:
    """Add a small disc around every place the outline leaves out."""
    prepared = outline.prepared
    points = (Point(float(p["INTPTLONG"]), float(p["INTPTLAT"]), srid=outline.srid) for p in places)
    missed = [point for point in points if not prepared.contains(point)]
    if not missed:
        return outline, 0
    discs = MultiPolygon([point.buffer(PLACE_PATCH_DEGREES, quadsegs=4) for point in missed])
    return outline.union(discs.unary_union), len(missed)


def rounded(coordinates):
    if isinstance(coordinates[0], (int, float)):
        return [round(value, DECIMALS) for value in coordinates]
    return [rounded(part) for part in coordinates]


def write_outline(outline: GEOSGeometry) -> None:
    if not isinstance(outline, MultiPolygon):
        outline = MultiPolygon(outline)
    geometry = json.loads(outline.json)
    geometry["coordinates"] = rounded(geometry["coordinates"])
    OUTLINE_PATH.write_text(json.dumps(geometry, separators=(",", ":")) + "\n", encoding="utf-8")


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    places = read_places()
    write_places(places)
    print(f"{PLACES_PATH.relative_to(ROOT)}: {len(places):,} places")
    outline, patched = patch_places(nation_outline(), places)
    write_outline(outline)
    print(
        f"{OUTLINE_PATH.relative_to(ROOT)}: {outline.num_coords:,} points, {patched} places patched"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
