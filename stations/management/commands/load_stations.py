"""Load the committed station dataset into PostGIS.

    python manage.py load_stations [--force]

Runs on every container start, so it is idempotent and cheap: the file's
SHA-256 is stored in DatasetVersion, and an unchanged file is skipped
before it is even parsed. Otherwise all rows are upserted by OPIS ID
(``INSERT ... ON CONFLICT (opis_id) DO UPDATE``) and stations missing from
the file are marked inactive (kept, so their history stays, but never
offered as a fuel stop). Everything happens in one transaction: a failed
load leaves the previous data in place.
"""

import hashlib
import io
from dataclasses import asdict
from pathlib import Path

from django.contrib.gis.geos import Point
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from stations.dataset import DATASET_PATH, GeocodedStation, parse_stations
from stations.models import DatasetVersion, Station

DATASET = "stations"
LOCK_ID = 7_201_100  # pg advisory lock key: one loader at a time
# Every column a reload may change: all but the key it matches on.
UPDATE_FIELDS = [
    field.name
    for field in Station._meta.concrete_fields
    if not field.primary_key and field.name != "opis_id"
]


def to_station(row: GeocodedStation) -> Station:
    fields = asdict(row)
    location = Point(fields.pop("lng"), fields.pop("lat"), srid=4326)  # x is longitude
    return Station(**fields, location=location)


def parse(path: Path, data: bytes) -> list[Station]:
    """Build stations from the file's bytes (the same bytes that were hashed)."""
    try:
        text = io.StringIO(data.decode(), newline="")
        stations = [to_station(row) for row in parse_stations(text, path)]
    except ValueError as error:  # includes UnicodeDecodeError
        raise CommandError(str(error)) from error
    if not stations:
        raise CommandError(f"{path} has no stations; refusing to load it")
    return stations


def is_loaded(version: DatasetVersion | None, sha256: str) -> bool:
    """This file was loaded, and its stations are still all there."""
    return (
        version is not None
        and version.sha256 == sha256
        and Station.objects.filter(is_active=True).count() == version.rows
    )


class Command(BaseCommand):
    help = "Load the geocoded station dataset into the Station table."

    def add_arguments(self, parser):
        parser.add_argument("--path", type=Path, default=DATASET_PATH)
        parser.add_argument(
            "--force", action="store_true", help="load even if the file is unchanged"
        )

    def handle(self, *args, path: Path, force: bool, **options):
        try:
            data = path.read_bytes()
        except OSError as error:
            raise CommandError(str(error)) from error
        sha256 = hashlib.sha256(data).hexdigest()

        try:
            with transaction.atomic():
                # Containers starting together wait here and then see the new hash.
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK_ID])
                version = DatasetVersion.objects.filter(name=DATASET).first()
                if not force and is_loaded(version, sha256):
                    self.stdout.write(f"Stations are up to date ({version.rows:,} rows); skipped")
                    return
                stations = parse(path, data)
                before = Station.objects.count()
                Station.objects.bulk_create(
                    stations,
                    batch_size=1000,
                    update_conflicts=True,
                    unique_fields=["opis_id"],
                    update_fields=UPDATE_FIELDS,
                )
                created = Station.objects.count() - before
                deactivated = (
                    Station.objects.filter(is_active=True)
                    .exclude(opis_id__in=[station.opis_id for station in stations])
                    .update(is_active=False, updated_at=timezone.now())  # update() skips auto_now
                )
                DatasetVersion.objects.update_or_create(
                    name=DATASET, defaults={"sha256": sha256, "rows": len(stations)}
                )
        except DatabaseError as error:  # rolled back: the previous data stays
            raise CommandError(f"loading {path} failed: {error}") from error
        self.stdout.write(
            self.style.SUCCESS(
                f"Loaded {len(stations):,} stations ({created:,} new, "
                f"{len(stations) - created:,} updated, {deactivated:,} deactivated)"
            )
        )
