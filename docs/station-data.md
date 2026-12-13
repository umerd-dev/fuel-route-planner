# Station data: from a price file to PostGIS

The planner needs a point for every station, but the price file has none: only a name, an address (mostly a highway exit, such as "I-44, EXIT 283 & US-69"), a city and a state. So the stations are prepared **once, offline**, by `scripts/build_stations.py`, and the result is committed. Every container start then loads that file into PostGIS. At runtime, no station is ever geocoded.

[Architecture](architecture.md#the-station-data-from-price-file-to-postgis) draws the pipeline, and [ADR 0002](adr/0002-station-geocoding.md) gives the reasons and the alternatives. The counts for the current price file are in [`data_quality_report.md`](../stations/data/data_quality_report.md), which every build rewrites.

- [What each step does](#what-each-step-does)
- [Load a new price file yourself](#load-a-new-price-file-yourself)
- [The files](#the-files)

## What each step does

### 1. Clean (`stations/cleaning.py`)

The file must have these columns, in any order: `OPIS Truckstop ID`, `Truckstop Name`, `Address`, `City`, `State`, `Rack ID`, `Retail Price`. Then each row is checked:

| Check | What happens to the row |
|---|---|
| OPIS ID not a whole number, or name missing | Rejected (`invalid_opis_id`, `missing_name`) |
| City missing, or state not a two-letter code | Rejected (`missing_location`) |
| Price not a number, or outside $1 to $10 a gallon (`MIN_PRICE`, `MAX_PRICE`) | Rejected (`invalid_price`, `price_out_of_range`) |
| State is Alaska, Hawaii or a Canadian province | Dropped: no road route from the contiguous USA |
| State is a two-letter code that isn't a US state, DC or a Canadian province | Rejected (`invalid_state`) |
| Same OPIS ID as another row | Merged, keeping the **lowest price**, because a driver pays the cheapest one |

Spaces are tidied and states upper-cased. The report counts every rejected, dropped and merged row.

### 2. Geocode by city and state (`stations/geocoding.py`)

Each station is placed at the centre of its city. The sources are tried in this order:

1. **Reviewed overrides** (`stations/data/geocode_overrides.csv`): places a person has chosen.
2. **US Census Gazetteer**: incorporated places, then census-designated places, then county subdivisions (towns and townships). It places most stations.
3. **GeoNames**: US populated places.
4. **Census place aliases**: shorter forms of long Census names, such as Louisville for "Louisville/Jefferson County metro government", or Boise for "Boise City city".
5. **OpenStreetMap Nominatim**, as a last resort, for the few towns left.

The first source with a single answer wins. A source that finds the name **ambiguous ends the search**: a later, weaker source with one match would only be guessing which place is meant. It follows the usage policy: one request a second, an application User-Agent, and every answer cached.

**Matching:**
- **Spelling:** names are compared without case, spaces or punctuation, and with common abbreviations expanded: "St" is "Saint", "Ft" is "Fort", "Mt" is "Mount".
- **No guessing:** within each source, a name is accepted only if all its entries in the state are within **25 miles** of each other (`AMBIGUITY_MILES`). Tennessee has 12 places named Antioch; a wrong pick would put the station far from its exit.
- **Review:** a city that is ambiguous, or that no source knows, is left out and written to `geocode_review.csv`, with every candidate place, for a person to decide.

### 3. Write the dataset and the report

The build writes the dataset, the quality report and the review file ([The files](#the-files)). Given the same price file, overrides and Nominatim cache, it writes the same files, byte for byte. The cache isn't committed, so on another machine the few towns that reach Nominatim are asked again.

### 4. Load into PostGIS (`manage.py load_stations`)

`entrypoint.sh` runs it on every start of the web server, after the migrations:
- **Skipped when unchanged:** the file's SHA-256 is stored with the number of stations. The load is skipped, before the rows are parsed, while the hash matches and every one of those stations is still active.
- **Otherwise upserted:** every station is inserted or updated by OPIS ID, with its location as a geography point.
- **Inactive, not deleted:** a station that is **missing from the file is marked inactive**. It is kept, but never offered as a fuel stop.
- **One transaction:** a failed load leaves the previous data in place. An advisory lock keeps two containers from loading at once.

## Load a new price file yourself

The commands run in the development container, which sees the project folder as `/app`. So **put the new file inside the project folder**: the `data/` folder is meant for it, and git and the Docker build both ignore it. For example, use `data/prices-2027-01.csv`, and give its path relative to the project.

> The new file replaces the station list: stations that aren't in it become inactive. Use a complete price file, not a few changed rows.

**1. Build the dataset**

```sh
docker compose run --rm web python -m scripts.build_stations --input data/prices-2027-01.csv
```

The first run downloads the Census Gazetteer and GeoNames reference files into `scripts/.cache/`, and asks Nominatim about the few towns the other sources don't know. Later runs reuse both caches. For the December 2026 price file, the output is:

```
8,151 rows -> 6,626 unique US stations -> 6,626 geocoded (100.00%)
Wrote /app/stations/data/stations_geocoded.csv, /app/stations/data/data_quality_report.md and /app/stations/data/geocode_review.csv
```

Read `stations/data/data_quality_report.md`, and check the rejected and dropped counts in particular.

**2. Review ambiguous cities, if any**

If the output ends with `Cities waiting for review: N`, those cities' stations were left out. Open `stations/data/geocode_review.csv`. It has one row per candidate place, with the stations that need it:

```csv
city,state,stations,source,candidate,lat,lng
Antioch,TN,"900001 TEST STOP A (I-24, EXIT 62)",geonames,"Antioch (PPL, county 037, geonameid 4602804)",36.06006,-86.67222
Antioch,TN,"900001 TEST STOP A (I-24, EXIT 62)",geonames,"Antioch (PPL, county 003, geonameid 4602803)",35.78979,-88.97423
```

The station's address usually decides it. Here, I-24 exit 62 is in Davidson County. Copy the right candidate into `stations/data/geocode_overrides.csv`, with a reason:

```csv
city,state,lat,lng,source,reason
Antioch,TN,36.06006,-86.67222,geonames,"I-24 exit 62: Antioch in Davidson County (geonameid 4602804)"
```

The build refuses an override whose point is outside its state's bounds, which catches another city's coordinates pasted in by mistake. Then run step 1 again. Add `--strict` to make the build exit with status 1 while any city is waiting, which is useful in a script or CI.

**3. Load it**

Load it into the running stack:

```sh
docker compose run --rm web python manage.py load_stations
```

The next start would also load it, because its hash changed. But `docker compose up` doesn't restart a container that is already running, so use the command above, or `docker compose restart web`. The production-like stack copies the file into its image, so it needs `docker compose -f compose.yaml up --build` to pick up a new file.

It prints, for example, `Loaded 6,630 stations (12 new, 6,618 updated, 8 deactivated)`. `/api/v1/health/` shows the number of active stations. New plans use the new prices straight away; cached routes are kept, because a route doesn't depend on the stations.

**4. Commit the result**

Commit `stations_geocoded.csv`, `data_quality_report.md`, `geocode_review.csv` and any new overrides, so every other machine loads the same stations on its next start (after `--build`, for the production-like stack). The price file itself doesn't need to be committed.

### Options

Besides `--input` and `--strict`:

| Command | Option | Use |
|---|---|---|
| `scripts.build_stations` | `--overrides PATH` | Another overrides file (default `stations/data/geocode_overrides.csv`) |
| | `--output`, `--report`, `--review` | Write elsewhere (see below) |
| `load_stations` | `--path PATH` | Load another dataset file (default `stations/data/stations_geocoded.csv`) |
| | `--force` | Load even if the file is unchanged |

To try a new price file without touching the committed data, write the output elsewhere in `data/`. It must be in the project folder, because the container is removed when the command ends:

```sh
docker compose run --rm web python -m scripts.build_stations --input data/prices-2027-01.csv \
  --output data/try/stations.csv --report data/try/report.md --review data/try/review.csv
```

## The files

| File | Written by | Committed | Contents |
|---|---|---|---|
| The price file | You | No | The raw OPIS prices |
| `stations/data/stations_geocoded.csv` | The build | Yes | The stations the app loads: coordinates, their source, and how many rows were merged |
| `stations/data/data_quality_report.md` | The build | Yes | Counts at every step, dropped rows by province, stations per source, overrides with reasons |
| `stations/data/geocode_review.csv` | The build | Yes | Cities waiting for a person; only a header when none |
| `stations/data/geocode_overrides.csv` | A person | Yes | Reviewed places, each with its reason |
| `scripts/.cache/`, `scripts/.geocode_cache.json` | The build | No | Downloaded reference files and Nominatim answers |
