# ADR 0004: Routing providers and resolving locations

- **Status:** accepted
- **Date:** 2026-12-11
- **Code:** `routing/clients/`, `routing/locations.py`,
  `scripts/build_reference_data.py`; tests in `tests/routing/`

## Context

A request names a start and a finish somewhere in the USA. To plan fuel
stops we need:

1. a point for each;
2. one driving route between them, as a line with a length.

The brief asks for a free routing API, ideally called once per request,
and for a fast response. The route is for a truck. The station data
covers only the 48 contiguous states and DC.

## Decision

### Routing: OpenRouteService truck profile, OSRM as the fallback

- **Primary:** [OpenRouteService](https://openrouteservice.org/)
  `driving-hgv`, the heavy-goods-vehicle profile. It is free with a key:
  2,000 routes a day, 40 a minute. Each route is one call: `POST
  /v2/directions/driving-hgv/geojson` with `instructions: false`, which
  returns the full line and its length.
- **Fallback:** the public [OSRM](https://project-osrm.org/) server. It
  needs no key but offers only a car profile. It is used when no
  `ORS_API_KEY` is set, and also when ORS fails (unreachable, timing
  out, over quota, or answering something unexpected). A failed ORS call
  followed by OSRM makes two calls; every other request makes one.
- **No route is an answer, not a failure:** "no route" (ORS 2009/2010,
  OSRM `NoRoute`) is not retried with the fallback. Car and truck
  networks connect the same places.

In November 2026 HeiGIT moved OpenRouteService from
`api.openrouteservice.org`, which now answers `410 Gone`, to
`api.heigit.org/openrouteservice`. Geocoding moved to
`api.heigit.org/pelias/v1`. Both addresses are settings
(`ORS_BASE_URL`, `ORS_GEOCODE_URL`, `OSRM_BASE_URL`), so a future move is
a configuration change.

**Client behaviour:**

- **Shared connection:** clients share one `httpx.Client` per process,
  which keeps connections alive.
- **Timeouts:** 3 s to connect and 10 s to read, so a provider that is
  down fails fast.
- **Retries:** a failed connection is retried once. A request that
  reached the provider is never sent twice.
- **Errors:** each failure becomes one of three exceptions:
  `ProviderError` (502), `ProviderTimeout` (504) or `NoRouteFound` (422).
  Their messages name the provider and the failure, never the request,
  whose headers carry the key.

### Locations: cheapest source first

| Input | Source | Calls |
|---|---|---|
| `41.88,-87.63` | used as given | 0 |
| `Chicago, IL`, `Chicago IL`, `Chicago, Illinois` | Census places shipped with the app (`routing/data/places.txt`) | 0 |
| anything else, or a city that is ambiguous within its state | ORS geocoding, limited to the US | 1, cached 30 days (misses 1 day) |

**Census places:** a city name is accepted only when it points to one
place in its state. Illinois has two Wilmingtons, so "Wilmington, IL"
goes to the geocoder. The geocoder's answer must then be in the state
the user named. This is the same rule the station geocoder follows
(`stations/geocoding.py`), and it uses the same index code.

**Geocoder answers:** an answer covering a whole region or country
("Texas") is too vague to start a trip at, so it counts as not found.
Without an ORS key there is no geocoder. In that case only the first two
forms work, and the error message says so.

### Only the contiguous United States

The resolver rejects anything outside the 48 contiguous states and DC
with `location_outside_usa`:

- **Coordinates:** the point must lie inside the Census outline of the
  nation. That's the 1:5,000,000 cartographic boundary, clipped to the
  contiguous states and simplified to about 200 m (253 KiB).
  - At the land borders the outline puts each city on the right side:
    Detroit and Windsor, San Ysidro and Tijuana, Blaine and White Rock.
    Tests check all of these.
  - Its generalised shoreline cut off 42 coastal or island towns, such
    as Alameda, CA. A 2 km disc around each puts them back, and a test
    checks that all 31,540 Census places lie inside.
- **Named regions:** Alaska, Hawaii, the territories, Canadian provinces
  and Mexico are rejected before any call. A US-only geocoder would
  silently turn "Toronto, ON" into Toronto, Ohio.
- **Geocoder answers:** the answer must report the USA and a contiguous
  state. The geocoder searches only the USA, except when the text ends in
  a qualifier that isn't a US state ("Paris, France"). Then it searches
  the world, so the place is recognised as foreign instead of becoming
  Paris, Texas.

## Consequences

- **Request cost:** a typical request costs one routing call and no
  geocoding call.
- **Truck vs car:** truck routes avoid roads closed to trucks. Without a
  key, or when ORS is down, the route is a car route. The response
  reports the profile, so this is visible.
- **Precision:** city inputs resolve to the Census internal point, close
  to the centre. That's precise enough for a route planner whose stations
  sit on highways.
- **Reference data:** the files (1.2 MB of places, 253 KiB of outline)
  are built from public-domain Census files by
  `scripts/build_reference_data.py` and committed. They load lazily, once
  per process (about 0.7 s and 0.5 s), so management commands don't pay
  for them.
- **Fixtures:** tests replay recorded responses (`tests/fixtures/`). The
  recorder makes its requests through these same clients, so a fixture
  always answers exactly what the app sends.

## Alternatives considered

- **Google, Mapbox or HERE:** better geocoding, but these need billing
  accounts or restrict free use. The brief asks for a free API.
- **OSRM only:** no key and no quota, but no truck profile, and the
  public server is a demo with no availability promise.
- **Geocoding every input:** this costs a call, and quota, for the
  common "City, ST" case that local data answers exactly.
- **A bounding box for the USA check:** cheap, but the box around the
  contiguous states contains Toronto, Windsor, Tijuana and Vancouver.
