from django.contrib.gis.db import models


class Station(models.Model):
    """A truck stop with its retail diesel price and geocoded location."""

    class GeocodeSource(models.TextChoices):
        GAZETTEER = "gazetteer", "US Census Gazetteer"
        GEONAMES = "geonames", "GeoNames"
        NOMINATIM = "nominatim", "Nominatim"

    opis_id = models.PositiveIntegerField("OPIS truckstop ID", unique=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.PositiveIntegerField(null=True, blank=True)
    # The source file has up to 8 decimal places; store them unrounded.
    price = models.DecimalField("retail price (USD/gal)", max_digits=10, decimal_places=8)
    # Geography: distances are computed in metres on the spheroid, so no
    # projection has to be chosen. GeoDjango adds a GiST index by default.
    location = models.PointField(geography=True, srid=4326)
    geocode_source = models.CharField(max_length=16, choices=GeocodeSource.choices)
    duplicate_count = models.PositiveSmallIntegerField(
        default=1, help_text="Rows in the source file merged into this station."
    )
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(price__gt=0), name="station_price_positive"),
        ]

    def __str__(self):
        return f"{self.name} ({self.city}, {self.state})"


class DatasetVersion(models.Model):
    """The last dataset file loaded into the database, by content hash.

    load_stations compares the file's hash with this row and skips the load
    when nothing changed, so restarting the container does not rewrite
    every station.
    """

    name = models.CharField(max_length=50, unique=True)
    sha256 = models.CharField(max_length=64)
    rows = models.PositiveIntegerField()
    loaded_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.rows:,} rows, {self.sha256[:12]})"
