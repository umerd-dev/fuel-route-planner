# ADR 0002: Geocoding the stations offline, once

- **Status:** accepted
- **Date:** 2026-12-11
- **Code:** `scripts/build_stations.py`, `stations/cleaning.py`,
  `stations/geocoding.py`
- **Output:** `stations/data/stations_geocoded.csv`,
  `stations/data/data_quality_report.md`,
  `stations/data/geocode_overrides.csv`, `stations/data/geocode_review.csv`

## Context

The price file has a name, an address, a city and a state for each
station, but no coordinates. Most addresses are highway exits, such as
"I-290 EXIT 18A" or "I-80, EXIT 143 & CR-S14", which geocoders can't place.
The file also has Canadian stations, and some stations appear more than
once.

The planner needs a point for every station before any request arrives.

## Decision

A **one-time build script** cleans the file and geocodes the stations,
and its output is **committed**. The counts below are for the price file
of December 2026; the build regenerates them in
[`data_quality_report.md`](../../stations/data/data_quality_report.md).

1. **Clean:** drop rows outside the 48 contiguous states and DC (620, all
   Canadian), and merge duplicate OPIS IDs, keeping the lowest price (905
   rows merged). 6,626 stations remain.
2. **Place each station at its city**, from these sources in order:
   - the **US Census Gazetteer** (places and county subdivisions):
     6,425 stations;
   - **GeoNames**: 193;
   - **OpenStreetMap Nominatim**, as a last resort: 8. It follows the
     Nominatim usage policy (one request a second, an application
     User-Agent, every answer cached), and only these few towns reach it.
3. **Never guess an ambiguous name.** A name is accepted only when all its
   places in the state are within 25 miles of each other. Pennsylvania
   alone has many "Washington" townships, and a wrong guess would put a
   station hundreds of miles from its exit. Ambiguous cities are written
   to `geocode_review.csv` with every candidate place.
4. **A person resolves them.** The reviewer picks the place the stations'
   highway addresses point to and records it, with the reason, in
   `geocode_overrides.csv`. Overrides are applied before every source; 23
   stations are placed this way, such as Antioch, TN at I-24 exit 62.
5. **Commit the result.** Every container start loads
   `stations_geocoded.csv` into PostGIS. Runtime never geocodes a station.

All 6,626 stations are placed. The report records every step's counts,
and every override with its reason.

## Alternatives considered

- **Geocode the full address with an online geocoder.** The exit
  addresses mostly fail or resolve to the wrong place, free geocoders
  limit how fast and how often they may be called, and the results would
  change between runs.
- **Geocode at request time.** It would make thousands of calls per
  request, or need a cache that is the same committed file under another
  name.
- **Pick the biggest place when a name is ambiguous.** Simple, but wrong
  for the many small exit towns that share a name with a bigger one in the
  same state.

## Consequences

- **Precision:** each station sits at its city's centre, not at its exit,
  typically within a few miles. That's well inside the default 5-mile
  corridor, but a station's `off_route_miles` and mile marker are
  approximate. Snapping stations to their real exits from OpenStreetMap is
  the next step.
- **Reproducible:** the build is deterministic. The reference files and
  Nominatim answers are cached, so a rerun makes no network calls for the
  cities it has seen, and `--strict` fails while any city waits for
  review.
- **New prices:** run the script on the new file, review any new
  ambiguous cities, and commit the result. The next start loads it.
