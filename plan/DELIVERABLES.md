# Fuel Route Planner: What We Need to Deliver

Source: `task/brief.md` (Spotter, Backend Django Engineer coding assessment)
**Deadline:** within **3 days** of receiving the exercise.

---

## 1. What to submit

| # | Deliverable | Notes |
|---|-------------|-------|
| 1 | **GitHub repository** | Public, or shared with the reviewers. Must contain the full Django project. |
| 2 | **Loom video (5 minutes max)** | Show the API working in **Postman** (or a similar tool), **and** give a quick overview of the code. |

Both links go in the reply to the assessment message.

---

## 2. Functional requirements (the API)

The API must:

1. **Accept a start and a finish location**, both inside the USA.
2. **Return a route map** from start to finish.
3. **Return the best places to fuel up along the route.** "Best" mostly means the **cheapest**, using the prices in the CSV.
4. **Respect a maximum vehicle range of 500 miles.** Long routes need several fuel stops, and the response must show each of them.
5. **Return the total fuel cost** for the trip, assuming **10 miles per gallon**.
6. **Use the provided fuel price file**: `task/fuel-prices-for-be-assessment.csv`.
7. **Use a free map/routing API** that we pick ourselves.

---

## 3. Non-functional requirements

| Requirement | Detail |
|-------------|--------|
| Framework | **Latest stable Django** (plus Django REST Framework if useful). |
| Speed | Responses should be fast: "the quicker the better". |
| External API usage | Make **1 call** to the routing API if possible. **2 or 3** is acceptable. No call per fuel station, and no geocoding of stations at request time. |
| Code quality | The code is reviewed in the Loom and on GitHub, and only about 4% of candidates move on, so it needs to be clean, structured, tested and documented. |

---

## 4. What the fuel data looks like (things we must handle)

`fuel-prices-for-be-assessment.csv`, 8,151 rows:

```
OPIS Truckstop ID, Truckstop Name, Address, City, State, Rack ID, Retail Price
```

- **No latitude or longitude.** Stations only have an address (often a highway exit such as `I-44, EXIT 283 & US-69`), a city and a state. They need coordinates before we can match them to a route. **Do this once, offline** (a management command or data migration, using something like a US cities/ZIP gazetteer or a batch geocoder), and store the results in the database. Never do it per request.
- **Duplicate station IDs:** 8,151 rows but only 6,738 unique `OPIS Truckstop ID`s. The same station appears under different names or prices, so the data needs to be deduplicated (for example, keep the lowest price or the latest row per ID).
- **Canadian rows:** ON, AB, BC, MB, SK, YT, QC, NS and NB together make up about 620 rows. The brief covers the USA only, so filter these out.
- **Price range:** $2.69 to $6.40 per gallon.

---

## 5. Suggested shape of the solution

**Endpoint (example):**
```
POST /api/route/      (or GET with ?start=...&finish=...)
{ "start": "Chicago, IL", "finish": "Los Angeles, CA" }
```

**Response (example):**
```json
{
  "start": {...}, "finish": {...},
  "distance_miles": 2015.4,
  "route_geometry": "<encoded polyline / GeoJSON>",
  "map_url": "<link or embedded HTML map>",
  "fuel_stops": [
    {"name": "...", "city": "...", "state": "...", "price": 3.12,
     "mile_marker": 412.0, "gallons": 41.2, "cost": 128.54}
  ],
  "total_gallons": 201.5,
  "total_fuel_cost": 642.10
}
```

**Request flow:**
1. Geocode the start and finish. This can be part of the single routing call if the provider accepts place names; otherwise it is one geocoding call each.
2. **One routing call** returns the route geometry and distance (candidates: OpenRouteService, OSRM, GraphHopper, Mapbox free tier).
3. Find the stations within a corridor (a few miles) of the route polyline, using a spatial or bounding-box query on the stations already geocoded.
4. Project each candidate onto the route to get its mile marker.
5. Run the **fuel optimisation**: a greedy "cheapest reachable station" or the classic gas-station DP/greedy (fill only enough to reach a cheaper station, otherwise fill up), within the 500-mile range and at 10 mpg.
6. Return the stops, the total cost and the map (a GeoJSON/polyline, a static map URL, or an HTML map rendered with Leaflet/Folium).

**Assumptions to state in the README:** the starting fuel level (for example, a full tank on departure, or that we must buy fuel at the start), and how the map is returned.

---

## 6. Checklist

- [ ] Django project on the latest stable Django, with a clear README (setup, environment variables, API key, example requests)
- [ ] One-off command to load, clean, deduplicate and geocode the CSV into the database
- [ ] Route endpoint with input validation (USA locations only)
- [ ] At most 1–3 external routing/map API calls per request
- [ ] Fuel stop optimisation that respects the 500-mile range
- [ ] Total fuel cost at 10 mpg
- [ ] Map output (route plus stop markers)
- [ ] Fast responses (precomputed coordinates, spatial filtering, optional caching)
- [ ] Tests for the optimiser and the endpoint
- [ ] Postman collection or example requests
- [ ] Loom video of 5 minutes or less: Postman demo plus a code walkthrough
- [ ] GitHub link and Loom link sent before the 3-day deadline
