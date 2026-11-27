#!/usr/bin/env python3
"""
show_routes.py - Gets the main route and its alternatives from TomTom, prints the
distance, duration and street names of each one, and creates a routes.geojson file.
(Paste the contents of routes.geojson into https://geojson.io to see them on a map.)

Usage:  python show_routes.py          # for right now
        python show_routes.py 07:45    # for the next 07:45 (predicted from historic traffic)
Run it in the same folder as commute_logger.py (it reads the settings and api_key.txt from there).
"""
import importlib.util
import json
import sys
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
src = next(HERE.glob("[cC]ommute_logger.py"), None)
if src is None:
    raise SystemExit("commute_logger.py not found in this folder.")
spec = importlib.util.spec_from_file_location("commute_logger", src)
cl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cl)


def street_list(route):
    """Extracts the street names in order from the guidance steps (drops consecutive repeats)."""
    names = []
    for ins in route.get("guidance", {}).get("instructions", []):
        name = ins.get("street") or (ins.get("roadNumbers") or [None])[0]
        if name and (not names or names[-1] != name):
            names.append(name)
    return names


def main():
    api_key = cl.get_api_key()
    o = cl.tomtom_point(cl.ORIGIN, api_key)
    d = cl.tomtom_point(cl.DESTINATION, api_key)
    params = {
        "key": api_key,
        "travelMode": cl.TT_MODES.get(cl.TRAVEL_MODE, "car"),
        "routeType": "fastest",
        "traffic": "true",
        "maxAlternatives": 3,
        "instructionsType": "text",
        "language": "en-GB",
    }
    if len(sys.argv) > 1:   # example: python show_routes.py 07:45
        h, m = map(int, sys.argv[1].split(":"))
        now = datetime.now().astimezone()
        dep = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if dep <= now:
            dep += timedelta(days=1)
        params["departAt"] = dep.isoformat(timespec="seconds")
        print(f"Departure time: {params['departAt']}")
    url = f"https://api.tomtom.com/routing/1/calculateRoute/{o}:{d}/json?" + urllib.parse.urlencode(params)
    data = cl._http_json(url)

    features = []
    for i, rt in enumerate(data.get("routes", [])):
        sm = rt["summary"]
        dur = sm["travelTimeInSeconds"]
        static = sm.get("noTrafficTravelTimeInSeconds")
        dist = sm.get("lengthInMeters")
        streets = street_list(rt)
        label = "MAIN (fastest)" if i == 0 else f"ALTERNATIVE {i}"
        print(f"\n[{i}] {label}: {dist} m, {dur / 60:.1f} min"
              + (f" ({static / 60:.1f} min without traffic)" if static else ""))
        print("    " + " > ".join(streets) if streets else "    (no street name info)")

        coords = [[p["longitude"], p["latitude"]]
                  for leg in rt.get("legs", []) for p in leg.get("points", [])]
        features.append({
            "type": "Feature",
            "properties": {"index": i, "label": label, "distance_m": dist,
                           "duration_s": dur, "streets": streets},
            "geometry": {"type": "LineString", "coordinates": coords},
        })

    out = HERE / "routes.geojson"
    out.write_text(json.dumps({"type": "FeatureCollection", "features": features},
                              ensure_ascii=False), encoding="utf-8")
    print(f"\nMap file: {out}  (paste its contents into geojson.io)")


if __name__ == "__main__":
    main()
