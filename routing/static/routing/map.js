// Draws a fuel plan's GeoJSON (from the page's #plan-data) with Leaflet.
// Text from the plan is only ever set as textContent, never as HTML.
(function () {
  "use strict";

  var data = JSON.parse(document.getElementById("plan-data").textContent);
  var map = L.map("map", { preferCanvas: true });

  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    // The page itself sends no referrer to other sites; OSM's tile policy
    // asks for one, so the tiles get the origin.
    referrerPolicy: "strict-origin-when-cross-origin",
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(map);

  function text(tag, value) {
    var node = document.createElement(tag);
    node.textContent = value;
    return node;
  }

  function popup(title, lines) {
    var box = document.createElement("div");
    box.appendChild(text("strong", title));
    lines.forEach(function (line) {
      box.appendChild(text("div", line));
    });
    return box;
  }

  var ENDS = { start: ["Start", "#16a34a"], finish: ["Finish", "#111827"] };

  var plan = L.geoJSON(data, {
    // Applied to every layer with a style, so only the route gets one: the
    // end markers keep their own.
    style: function (feature) {
      return feature.properties.kind === "route"
        ? { color: "#2563eb", weight: 4, opacity: 0.85 }
        : {};
    },
    pointToLayer: function (feature, latLng) {
      var p = feature.properties;
      if (p.kind === "fuel_stop") {
        var icon = L.divIcon({
          className: "stop-icon",
          html: text("span", String(p.sequence)),
          iconSize: [26, 26],
        });
        return L.marker(latLng, { icon: icon, title: p.name });
      }
      return L.circleMarker(latLng, {
        radius: 9,
        color: "#ffffff",
        weight: 2,
        fillColor: ENDS[p.kind][1],
        fillOpacity: 1,
      });
    },
    onEachFeature: function (feature, layer) {
      var p = feature.properties;
      if (p.kind === "fuel_stop") {
        layer.bindPopup(
          popup(p.sequence + ". " + p.name, [
            "Mile " + p.mile_marker.toFixed(1),
            p.gallons + " gal at $" + p.price_per_gallon,
            "Cost: $" + p.cost,
          ])
        );
      } else if (ENDS[p.kind]) {
        layer.bindPopup(popup(ENDS[p.kind][0], [p.label]));
      }
    },
  }).addTo(map);

  map.fitBounds(plan.getBounds(), { padding: [24, 24] });
})();
