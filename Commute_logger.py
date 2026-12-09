#!/usr/bin/env python3
"""
commute_logger.py - Measures the drive time (with live traffic) between two points
once a minute during a time window and saves it to a CSV file.

No extra packages needed (Python standard library only).

API key (TomTom or Google, depending on the PROVIDER setting): the
GOOGLE_MAPS_API_KEY environment variable, otherwise the api_key.txt file next to
this script.

Usage:
  python commute_logger.py            # inside the window: one measurement per minute; outside it: take one live measurement and exit
  python commute_logger.py --test     # take one measurement now, print it, do not write to the CSV
  python commute_logger.py --no-live  # outside the window, exit without taking a live measurement
  python commute_logger.py --test-mail  # send a test e-mail (needs mail_config.json)
  python commute_logger.py --start 10:45 --end 11:00 --csv test_log.csv   # temporarily change the window / CSV
"""

import argparse
import csv
import hashlib
import json
import os
import re
import smtplib
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

# ============================== SETTINGS ==============================
ORIGIN = "52.19047270989583, 0.17174561405560168"          # address or "52.2053,0.1218" (lat,lon)
DESTINATION = "52.209702563133284, 0.10418857557832066"  # address or "lat,lon"

ROUTE_NAME = "home->work"                     # name shown in the CSV
PROVIDER = "tomtom"       # "tomtom" (no credit card needed, 2500 free requests a day) | "google" (needs a billing account)

TRAVEL_MODE = "DRIVE"      # DRIVE | BICYCLE | WALK | TRANSIT | TWO_WHEELER
                           # (traffic data exists only for DRIVE and TWO_WHEELER)
START = "07:15"            # first measurement
END = "08:15"              # last measurement (inclusive)
INTERVAL_S = 60            # seconds between measurements
WEEKDAYS_ONLY = False       # True: do not run the window at weekends
LOG_DIR = Path(__file__).with_name("logs")   # all CSV and log files go here
LOG_DIR.mkdir(parents=True, exist_ok=True)
CSV_PATH = LOG_DIR / "commute_log.csv"       # window and live measurements go to the same file

# ---- Single live measurement outside the window ----
LIVE_MODE = True           # when run outside the window, measure once and exit

# ---- Running-late alert (e-mail) ----
ALERT_MIN_DURATION = 60    # send an e-mail if the trip reaches this many minutes (None = off)
WORK_START = "08:30"       # send an e-mail if you would arrive after this time (None = off)
RESEND_IF_WORSE_MIN = 10   # same day: send again if the trip gets this many minutes worse
STATE_PATH = LOG_DIR / "alert_state.json"
RUN_LOG_PATH = LOG_DIR / "run_log.txt"
# =====================================================================

API_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
FIELDS = ["timestamp", "date", "weekday", "time", "route", "mode",
          "duration_s", "static_s", "traffic_delay_s", "historic_s", "live_s",
          "distance_m", "status", "kind", "route_id"]


def get_api_key():
    key = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    if not key:
        p = Path(__file__).with_name("api_key.txt")
        if p.exists():
            key = p.read_text(encoding="utf-8").strip()
    if not key:
        sys.exit("No API key: set GOOGLE_MAPS_API_KEY or create api_key.txt.")
    return key


def waypoint(s):
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*", s)
    if m:
        return {"location": {"latLng": {"latitude": float(m.group(1)),
                                        "longitude": float(m.group(2))}}}
    return {"address": s}


def parse_dur(s):
    return int(round(float(str(s).rstrip("s")))) if s is not None else None


def query_route_google(api_key):
    """One measurement with the Google Routes API. Returns dict(duration_s, static_s, distance_m)."""
    body = {
        "origin": waypoint(ORIGIN),
        "destination": waypoint(DESTINATION),
        "travelMode": TRAVEL_MODE,
    }
    if TRAVEL_MODE in ("DRIVE", "TWO_WHEELER"):
        body["routingPreference"] = "TRAFFIC_AWARE"   # no departureTime given = now
    req = urllib.request.Request(
        API_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": "routes.duration,routes.staticDuration,routes.distanceMeters",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))
    routes = data.get("routes") or []
    if not routes:
        raise RuntimeError("The API returned no route")
    rt = routes[0]
    return dict(duration_s=parse_dur(rt.get("duration")),
                static_s=parse_dur(rt.get("staticDuration")),
                distance_m=rt.get("distanceMeters"))


GEOCODE_CACHE = LOG_DIR / "geocode_cache.json"
TT_MODES = {"DRIVE": "car", "BICYCLE": "bicycle", "WALK": "pedestrian", "TWO_WHEELER": "motorcycle"}
COORD_RE = r"\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*"


def _http_json(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def tomtom_point(text, api_key):
    """Address -> 'lat,lon' (the result is cached in geocode_cache.json)."""
    m = re.fullmatch(COORD_RE, text)
    if m:
        return f"{m.group(1)},{m.group(2)}"
    cache = {}
    if GEOCODE_CACHE.exists():
        try:
            cache = json.loads(GEOCODE_CACHE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            cache = {}
    if text in cache:
        return cache[text]
    url = (f"https://api.tomtom.com/search/2/geocode/{urllib.parse.quote(text)}.json?"
           + urllib.parse.urlencode({"key": api_key, "limit": 1}))
    res = _http_json(url).get("results") or []
    if not res:
        raise RuntimeError(f"Address not found: {text}")
    pos = res[0]["position"]
    pt = f"{pos['lat']},{pos['lon']}"
    cache[text] = pt
    GEOCODE_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    return pt


ROUTES_FILE = LOG_DIR / "routes_seen.geojson"


def route_streets(rt):
    """Extracts the street names in order from the guidance steps (drops consecutive repeats)."""
    names = []
    for ins in rt.get("guidance", {}).get("instructions", []):
        name = ins.get("street") or (ins.get("roadNumbers") or [None])[0]
        if name and (not names or names[-1] != name):
            names.append(name)
    return names


def route_coords(rt):
    return [[p["longitude"], p["latitude"]]
            for leg in rt.get("legs", []) for p in leg.get("points", [])]


def save_route(res):
    """Adds each distinct route (by route_id) to routes_seen.geojson once."""
    if not res or not res.get("route_id") or not res.get("coords"):
        return
    try:
        fc = {"type": "FeatureCollection", "features": []}
        if ROUTES_FILE.exists():
            fc = json.loads(ROUTES_FILE.read_text(encoding="utf-8"))
        if any(f["properties"].get("route_id") == res["route_id"] for f in fc["features"]):
            return
        fc["features"].append({
            "type": "Feature",
            "properties": {"route_id": res["route_id"],
                           "first_seen": datetime.now().isoformat(timespec="seconds"),
                           "distance_m": res["distance_m"], "duration_s": res["duration_s"],
                           "streets": res.get("streets", [])},
            "geometry": {"type": "LineString", "coordinates": res["coords"]},
        })
        ROUTES_FILE.write_text(json.dumps(fc, ensure_ascii=False), encoding="utf-8")
        log_run(f"New route saved: {res['route_id']} ({res['distance_m']} m) -> {ROUTES_FILE.name}")
    except Exception as e:  # noqa: BLE001
        log_run(f"Could not save route: {type(e).__name__}: {e}")


def query_route_tomtom(api_key):
    """One measurement with the TomTom Routing API (includes live traffic)."""
    mode = TT_MODES.get(TRAVEL_MODE)
    if not mode:
        raise RuntimeError(f"TomTom has no {TRAVEL_MODE} mode (DRIVE/BICYCLE/WALK/TWO_WHEELER)")
    o = tomtom_point(ORIGIN, api_key)
    d = tomtom_point(DESTINATION, api_key)
    params = {"key": api_key, "travelMode": mode, "routeType": "fastest",
              "traffic": "true", "computeTravelTimeFor": "all",
              "instructionsType": "text", "language": "en-GB"}
    url = f"https://api.tomtom.com/routing/1/calculateRoute/{o}:{d}/json?" + urllib.parse.urlencode(params)
    data = _http_json(url)
    routes = data.get("routes") or []
    if not routes:
        raise RuntimeError("The API returned no route")
    sm = routes[0]["summary"]
    dur = sm["travelTimeInSeconds"]
    static = sm.get("noTrafficTravelTimeInSeconds")
    if static is None:
        static = dur - sm.get("trafficDelayInSeconds", 0)
    streets = route_streets(routes[0])
    rid = hashlib.md5(f"{sm.get('lengthInMeters')}|{'>'.join(streets)}".encode("utf-8")).hexdigest()[:6]
    return dict(duration_s=int(dur), static_s=int(static), distance_m=sm.get("lengthInMeters"),
                historic_s=sm.get("historicTrafficTravelTimeInSeconds"),
                live_s=sm.get("liveTrafficIncidentsTravelTimeInSeconds"),
                route_id=rid, streets=streets, coords=route_coords(routes[0]))


def query_route(api_key):
    if PROVIDER == "google":
        return query_route_google(api_key)
    return query_route_tomtom(api_key)


def sample(api_key):
    """Retries once on error. Returns (result_or_None, status_text)."""
    last = ""
    for attempt in (1, 2):
        try:
            return query_route(api_key), "ok"
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}: {e.read().decode('utf-8', 'ignore')[:200]}"
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
        time.sleep(3)
    return None, last.replace("\n", " ")


def write_row(res, status, kind="window"):
    path = CSV_PATH
    now = datetime.now()
    if path.exists():   # if the headers do not match, back up the old file
        with open(path, encoding="utf-8") as f:
            first = f.readline().strip()
        if first != ",".join(FIELDS):
            path.rename(path.with_name(f"{path.stem}_old_{now:%Y%m%d_%H%M%S}.csv"))
    new = not path.exists()
    dur = res["duration_s"] if res else ""
    sta = res["static_s"] if res else ""
    row = {
        "timestamp": now.isoformat(timespec="seconds"),
        "date": now.strftime("%Y-%m-%d"),
        "weekday": now.strftime("%a"),
        "time": now.strftime("%H:%M"),
        "route": ROUTE_NAME,
        "mode": TRAVEL_MODE,
        "duration_s": dur,
        "static_s": sta,
        "traffic_delay_s": (dur - sta) if (res and dur is not None and sta is not None) else "",
        "historic_s": (res.get("historic_s") if res else "") or "",
        "live_s": (res.get("live_s") if res else "") or "",
        "distance_m": res["distance_m"] if res else "",
        "status": status,
        "kind": kind,          # window = morning window, live = single measurement outside the window
        "route_id": (res.get("route_id") if res else "") or "",   # which route was used (id in routes_seen.geojson)
    }
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)
    return row


def load_mail_config():
    p = Path(__file__).with_name("mail_config.json")
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def send_mail(subject, body):
    cfg = load_mail_config()
    if not cfg:
        print("mail_config.json not found, e-mail not sent.")
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["user"]
    msg["To"] = cfg["to"]
    msg.set_content(body)
    try:
        host = cfg.get("host", "smtp.gmail.com")
        port = int(cfg.get("port", 465))
        with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30) as s:
            s.login(cfg["user"], cfg["password"])
            s.send_message(msg)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"Could not send e-mail: {type(e).__name__}: {e}")
        return False


def maybe_alert(res):
    """Sends one e-mail a day if the duration threshold is exceeded or you would arrive late (again if it gets worse)."""
    if not res or res.get("duration_s") is None:
        return
    if not Path(__file__).with_name("mail_config.json").exists():
        return   # no mail settings: just collect data
    now = datetime.now()
    dur_min = res["duration_s"] / 60
    static_min = (res["static_s"] or res["duration_s"]) / 60
    arrive = now + timedelta(seconds=res["duration_s"])

    reasons = []
    if ALERT_MIN_DURATION and dur_min >= ALERT_MIN_DURATION:
        reasons.append(f"The trip takes {dur_min:.0f} min (threshold: {ALERT_MIN_DURATION} min)")
    if WORK_START:
        h, m = map(int, WORK_START.split(":"))
        deadline = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if arrive > deadline:
            late = (arrive - deadline).total_seconds() / 60
            reasons.append(f"If you leave now you arrive at {arrive:%H:%M}, which is {late:.0f} min after {WORK_START}")
    if not reasons:
        return

    today = now.strftime("%Y-%m-%d")
    state = {}
    if STATE_PATH.exists():
        try:
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            state = {}
    if state.get("date") == today and dur_min < state.get("max_min", 0) + RESEND_IF_WORSE_MIN:
        return

    subject = f"Traffic alert: {ROUTE_NAME} is now {dur_min:.0f} min"
    body = (f"As of {now:%H:%M}, {ROUTE_NAME}:\n"
            f"  Estimated time : {dur_min:.0f} min\n"
            f"  Without traffic: {static_min:.0f} min\n"
            f"  Traffic delay  : {dur_min - static_min:+.0f} min\n\n"
            + "\n".join("- " + r for r in reasons) + "\n")
    if send_mail(subject, body):
        STATE_PATH.write_text(json.dumps({"date": today, "max_min": dur_min}), encoding="utf-8")
        print(f"Alert e-mail sent ({dur_min:.0f} min).")


def log_run(msg):
    """Prints every message and appends it to run_log.txt with a timestamp."""
    print(msg)
    try:
        with open(RUN_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}\n")
    except Exception:  # noqa: BLE001
        pass


def at(base, hhmm):
    h, m = map(int, hhmm.split(":"))
    return base.replace(hour=h, minute=m, second=0, microsecond=0)


def today_at(hhmm):
    return at(datetime.now(), hhmm)


def run_window(api_key, first, last):
    """Measures every INTERVAL_S seconds from first to last and writes to CSV_PATH."""
    n = int((last - first).total_seconds() // INTERVAL_S) + 1
    targets = [first + timedelta(seconds=i * INTERVAL_S) for i in range(n)]
    log_run(f"{n} measurements planned: {targets[0]:%H:%M} - {targets[-1]:%H:%M}  ->  {CSV_PATH}")
    for t in targets:
        wait = (t - datetime.now()).total_seconds()
        if wait < -20:          # skip a measurement that is too late
            continue
        if wait > 0:
            time.sleep(wait)
        res, status = sample(api_key)
        row = write_row(res, status, "window")
        save_route(res)
        if res:
            maybe_alert(res)
            print(f"{row['time']}  {res['duration_s'] / 60:5.1f} min  (+{row['traffic_delay_s'] / 60:.1f} min traffic)")
        else:
            print(f"{row['time']}  ERROR: {status}")
    log_run("Window finished.")


def live_once(api_key):
    """Takes a single live measurement outside the window, prints it and saves it to the CSV."""
    res, status = sample(api_key)
    row = write_row(res, status, "live")
    save_route(res)
    if res:
        log_run(f"Live measurement: {res['duration_s'] / 60:.1f} min "
                f"({res['static_s'] / 60:.1f} min without traffic, "
                f"+{row['traffic_delay_s'] / 60:.1f} min traffic)  ->  {CSV_PATH.name}")
    else:
        log_run(f"Live measurement ERROR: {status}")


def main():
    global START, END, CSV_PATH
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true", help="take 1 measurement, print it, do not write to the CSV")
    ap.add_argument("--no-live", action="store_true", help="outside the window, exit without taking a live measurement")
    ap.add_argument("--test-mail", action="store_true", help="send a test e-mail and exit")
    ap.add_argument("--start", help="temporarily change the start time (example 10:45)")
    ap.add_argument("--end", help="temporarily change the end time (example 11:00)")
    ap.add_argument("--csv", help="write to a different CSV file (for testing, example test_log.csv)")
    args = ap.parse_args()
    if args.start:
        START = args.start
    if args.end:
        END = args.end
    if args.csv:
        CSV_PATH = Path(args.csv) if os.path.isabs(args.csv) else LOG_DIR / args.csv

    if args.test_mail:
        ok = send_mail("Commute logger test", "Mail settings are working.")
        print("Test e-mail sent." if ok else "Test e-mail could not be sent.")
        return

    if "YOUR_ADDRESS" in ORIGIN or "YOUR_ADDRESS" in DESTINATION:
        sys.exit("ORIGIN and DESTINATION are still placeholders. Put real addresses at the top of the file.")

    api_key = get_api_key()
    log_run(f"Script started (args: {' '.join(sys.argv[1:]) or '-'})")

    if args.test:
        res, status = sample(api_key)
        if res:
            print(f"Duration: {res['duration_s'] / 60:.1f} min ({res['static_s'] / 60:.1f} min without traffic), "
                  f"distance {res['distance_m'] / 1000:.1f} km")
        else:
            print("Error:", status)
        return

    now = datetime.now()
    weekend = WEEKDAYS_ONLY and now.weekday() >= 5

    last = today_at(END)
    if not weekend and now <= last + timedelta(seconds=30):
        run_window(api_key, today_at(START), last)   # inside the window or before it
        return

    # outside the window (already over, or weekend)
    if LIVE_MODE and not args.no_live:
        live_once(api_key)
    else:
        why = "weekend" if weekend else f"the time window has passed ({START}-{END})"
        log_run(f"{why}, exiting.")


if __name__ == "__main__":
    main()
