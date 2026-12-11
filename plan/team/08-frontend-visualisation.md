# Frontend / Visualisation Developer: Map Output

**Owner role:** Frontend / Visualisation Developer (part-time on this project)
**Revision 2:** the map outputs are unchanged. New: the Django admin uses `GISModelAdmin`, so reviewers can browse stations on a map at `/admin/`. It's built in and costs nothing.

## 1. Goal

"Return a map of the route." We do it three ways, all from the same service call:

| Output | For | How |
|---|---|---|
| `geojson` in the JSON response | API clients | A FeatureCollection: the route `LineString` (simplified) plus one `Point` per stop, with price, gallons and cost as properties. Can be pasted into geojson.io. |
| `map_url` → HTML page | Humans, the Loom | A Django template using **Leaflet** and OpenStreetMap tiles from a CDN. No build step. |
| Postman **Visualize** tab | The Loom demo | A `pm.visualizer.set()` template in the collection that draws the Leaflet map from the response, right inside Postman. |

## 2. HTML map page (`routing/templates/routing/map.html`)

- Route polyline, a start marker (green), a finish marker (checkered flag) and numbered fuel markers.
- Popup on each stop: name, city/state, price per gallon, gallons, cost, mile marker.
- A side panel with the distance, number of stops, total gallons and **total cost**.
- `fitBounds` to the route. OSM attribution shown, as the tile policy requires.
- The data is injected with `{{ data|json_script:"plan" }}`, so no XSS and no second request.

## 3. Keeping the response small

The full ORS geometry can have 10k+ points. We simplify it (Douglas–Peucker, about 0.001° tolerance, implemented in numpy) to fewer than 1,500 points for the response and the map. The full geometry is still used for corridor matching.

## 4. My tasks

1. Leaflet template and `RouteMapView` rendering.
2. Polyline simplifier (shared with the Backend response builder).
3. Postman visualizer script.
