#!/usr/bin/env python3
"""
view_routes.py - Shows the routes in logs/routes_seen.geojson on a map.

Usage:
  python view_routes.py                    # reads logs/routes_seen.geojson
  python view_routes.py other.geojson      # a different GeoJSON file

Creates routes_map.html, starts a small local server (http://localhost) and opens it in the browser.
An internet connection is needed for the map tiles. Press Ctrl+C to stop.
Click a route in the list on the left to hide or show it.
"""
import json
import sys
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).parent
src = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "logs" / "routes_seen.geojson"
if not src.exists():
    raise SystemExit(f"File not found: {src}")

data = json.loads(src.read_text(encoding="utf-8"))
if not data.get("features"):
    raise SystemExit("There are no routes in the file.")

HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Routes</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>
  html, body { height: 100%; margin: 0; font-family: system-ui, sans-serif; }
  #wrap { display: flex; height: 100%; }
  #side { width: 340px; overflow-y: auto; padding: 12px; box-sizing: border-box; border-right: 1px solid #ccc; }
  #map { flex: 1; }
  .head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
  h1 { font-size: 16px; margin: 0; }
  select { font-size: 12px; padding: 3px 6px; border-radius: 4px; border: 1px solid #ccc; background: #fff; }
  .r { border: 1px solid #ddd; border-radius: 6px; padding: 8px; margin-bottom: 8px; cursor: pointer; }
  .r.off { opacity: .4; }
  .sw { display: inline-block; width: 14px; height: 14px; border-radius: 3px; vertical-align: -2px; margin-right: 6px; }
  .m { font-size: 12px; color: #555; margin-top: 4px; }
  .s { font-size: 12px; margin-top: 4px; }
  @media (max-width: 700px) { #wrap { flex-direction: column-reverse; } #side { width: auto; height: 40%; border-right: 0; border-top: 1px solid #ccc; } }
</style>
</head>
<body>
<div id="wrap">
  <div id="side">
    <div class="head">
      <h1>Routes seen</h1>
      <select id="sort">
        <option value="asc">Distance: Shortest first</option>
        <option value="desc">Distance: Longest first</option>
        <option value="orig">Default order</option>
      </select>
    </div>
    <div id="list"></div>
  </div>
  <div id="map"></div>
</div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const data = __DATA__;
const colors = ["#e6194b", "#4363d8", "#3cb44b", "#f58231", "#911eb4", "#008080", "#9a6324", "#800000"];
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

const map = L.map("map");
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",
  { maxZoom: 19, attribution: "&copy; OpenStreetMap contributors" }).addTo(map);

if (location.protocol === "file:") {
  const n = document.createElement("div");
  n.style.cssText = "position:absolute;z-index:1000;left:352px;top:8px;background:#fff3cd;border:1px solid #e0c36a;padding:6px 10px;border-radius:6px;font-size:12px;max-width:360px";
  n.textContent = "To see the map background, open this page with 'python view_routes.py'. When it is opened as a file, the map server blocks the requests; the route lines are still drawn.";
  document.body.appendChild(n);
}

const all = L.featureGroup();
const list = document.getElementById("list");
const sortSelect = document.getElementById("sort");

// Her rotanın harita çizgisini ve DOM kartını bir kez oluşturup saklıyoruz
const items = data.features.map((f, i) => {
  const p = f.properties || {};
  const color = colors[i % colors.length];
  const latlngs = f.geometry.coordinates.map(c => [c[1], c[0]]);
  const line = L.polyline(latlngs, { color: color, weight: 5, opacity: 0.85 });
  const dist = typeof p.distance_m === "number" ? p.distance_m : Infinity;
  const km = p.distance_m ? (p.distance_m / 1000).toFixed(2) + " km" : "";
  const min = p.duration_s ? (p.duration_s / 60).toFixed(1) + " min" : "";
  const streets = (p.streets || []).join(" > ");

  line.bindPopup("<b>" + esc(p.route_id || i) + "</b><br>" + esc(km) + " &middot; " + esc(min) +
                 "<br>" + esc(streets));
  line.addTo(all);

  const div = document.createElement("div");
  div.className = "r";
  div.innerHTML = '<span class="sw" style="background:' + color + '"></span><b>' + esc(p.route_id || i) +
    "</b> &mdash; " + esc(km) + " &middot; " + esc(min) +
    '<div class="m">First seen: ' + esc(p.first_seen || "-") + "</div>" +
    '<div class="s">' + esc(streets) + "</div>";

  let on = true;
  div.addEventListener("click", () => {
    on = !on;
    div.classList.toggle("off", !on);
    if (on) { line.addTo(all); } else { all.removeLayer(line); }
  });

  if (i === 0) {
    L.circleMarker(latlngs[0], { radius: 7, color: "#111", fillColor: "#fff", fillOpacity: 1 })
      .bindTooltip("Start (home)").addTo(all);
    L.circleMarker(latlngs[latlngs.length - 1], { radius: 7, color: "#111", fillColor: "#111", fillOpacity: 1 })
      .bindTooltip("End (work)").addTo(all);
  }

  return { origIndex: i, dist, div };
});

function renderList() {
  const mode = sortSelect.value;
  const sorted = [...items].sort((a, b) => {
    if (mode === "asc") return a.dist - b.dist;
    if (mode === "desc") return b.dist - a.dist;
    return a.origIndex - b.origIndex;
  });
  list.innerHTML = "";
  sorted.forEach(item => list.appendChild(item.div));
}

sortSelect.addEventListener("change", renderList);
renderList(); // İlk açılışta mesafeye göre (kısadan uzuna) sıralar

all.addTo(map);
map.fitBounds(all.getBounds().pad(0.1));
</script>
</body>
</html>
"""

payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
out = HERE / "routes_map.html"
out.write_text(HTML.replace("__DATA__", payload), encoding="utf-8")
print(f"Map file: {out}")

# Serve the map over http://localhost: OpenStreetMap blocks the tile requests of pages
# opened as files (file://) but does not block the ones coming from localhost.
class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


handler = partial(Quiet, directory=str(HERE))
server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
url = f"http://localhost:{server.server_address[1]}/routes_map.html"
print(f"Opening in the browser: {url}")
print("Press Ctrl+C in this window to stop.")
webbrowser.open(url)
try:
    server.serve_forever()
except KeyboardInterrupt:
    pass
finally:
    server.server_close()