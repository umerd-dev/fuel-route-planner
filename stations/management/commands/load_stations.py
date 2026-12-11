"""Load the committed station dataset into PostGIS.

    python manage.py load_stations

All rows are upserted by OPIS ID (``INSERT ... ON CONFLICT (opis_id) DO
UPDATE``) in one transaction: a failed load leaves the previous data in
place.
"""

from dataclasses import asdict
from pathlib import Path

from django.contrib.gis.geos import Point
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, transaction

from stations.dataset import DATASET_PATH, GeocodedStation, read_stations
from stations.models import Station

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


class Command(BaseCommand):
    help = "Load the geocoded station dataset into the Station table."

    def add_arguments(self, parser):
        parser.add_argument("--path", type=Path, default=DATASET_PATH)

    def handle(self, *args, path: Path, **options):
        try:
            stations = [to_station(row) for row in read_stations(path)]
        except (OSError, ValueError) as error:
            raise CommandError(str(error)) from error
        if not stations:
            raise CommandError(f"{path} has no stations; refusing to load it")

        try:
            with transaction.atomic():
                before = Station.objects.count()
                Station.objects.bulk_create(
                    stations,
                    batch_size=1000,
                    update_conflicts=True,
                    unique_fields=["opis_id"],
                    update_fields=UPDATE_FIELDS,
                )
                created = Station.objects.count() - before
        except DatabaseError as error:  # rolled back: the previous data stays
            raise CommandError(f"loading {path} failed: {error}") from error
        self.stdout.write(
            self.style.SUCCESS(
                f"Loaded {len(stations):,} stations "
                f"({created:,} new, {len(stations) - created:,} updated)"
            )
        )
