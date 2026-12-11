# Data Engineer: Fuel Price Data Pipeline

**Owner role:** Data Engineer
**Depends on:** Geospatial (geocoding step), Backend (model), DevOps (containers)
**Revision 2:** target database is PostGIS in Docker; `location` is a geography PointField; loading runs in the container entrypoint.

## 1. What's in the file (profiled)

- **8,151 rows**, but only **6,738 unique `OPIS Truckstop ID`s**. Duplicates have different name spellings, and sometimes different prices or rack IDs.
- About **620 Canadian rows**: ON 217, AB 180, BC 121, MB 42, SK 36, YT 8, QC 6, NS 6, NB 4.
- States with the most rows: TX 790, IL 774, MI 327, GA 311. **Only 16 rows in California.**
- Prices range from $2.687 to $6.399. No coordinates. Addresses contain quoted commas.

## 2. Pipeline

```
raw CSV ──► scripts/build_stations.py   (offline, one-off; run in the web container)
              parse → normalise → validate → filter US-48+DC → dedupe (lowest price)
              → geocode → stations/data/stations_geocoded.csv + data_quality_report.md
        ──► manage.py load_stations     (idempotent; runs in the entrypoint on every start)
              read CSV → build Station(location=Point(lng, lat, srid=4326))
              → bulk_create(update_conflicts=True, unique_fields=["opis_id"], update_fields=[...])
              → mark stations missing from the file as inactive → report counts
```

- Django's `bulk_create(..., update_conflicts=True)` gives a native Postgres upsert (`ON CONFLICT DO UPDATE`). 6.7k rows load in under 2 s.
- **Skip if nothing changed:** the command stores a hash of the CSV in a small `DatasetVersion` table, so a container restart doesn't reload the data. `--force` reloads anyway.

## 3. `Station` model

| Field | Type | Notes |
|---|---|---|
| `opis_id` | `PositiveIntegerField(unique=True)` | natural key, used for upserts |
| `name`, `address`, `city` | `CharField` | |
| `state` | `CharField(2, db_index=True)` | |
| `rack_id` | `PositiveIntegerField(null=True)` | |
| `price` | `DecimalField(max_digits=10, decimal_places=6)` | |
| `location` | `PointField(geography=True, srid=4326, spatial_index=True)` | **GiST index** |
| `geocode_source` | `CharField(choices)` | gazetteer / geonames / nominatim |
| `duplicate_count` | `PositiveSmallIntegerField` | |
| `is_active` | `BooleanField(default=True, db_index=True)` | |
| `updated_at` | `DateTimeField(auto_now=True)` | |

Migration `0001` runs GeoDjango's `CreateExtension("postgis")` before creating the table. The `postgis/postgis` image already enables PostGIS in the default database, but this keeps the migration self-contained.

## 4. Data quality report (generated, committed)

Counts at each step (rows read, rejected by reason, Canadian rows dropped, duplicates merged, geocoded by source, unmatched), plus the list of unmatched city/state pairs.

## 5. Updating prices later

Rerun `python -m scripts.build_stations --input <new price file>` (the geocode cache means only new cities are looked up), then `load_stations`. The database is the single source of truth, so **every app instance sees new prices immediately**, with no index to reload. That's one of the benefits of PostGIS.

## 6. My tasks

1. Parse/clean/filter/dedupe stages with unit tests (pure Python, no database).
2. `Station` model, PostGIS migration, `GISModelAdmin`.
3. `load_stations` with upsert, skip-if-unchanged, inactive marking, and idempotency tests (against PostGIS).
4. Data quality report.
