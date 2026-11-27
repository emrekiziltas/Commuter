# Commute Tools

A small set of Python scripts for the home-to-work drive. `commute_logger.py` records drive times into a CSV, and the other scripts report on that log and inspect the routes.

| Script | Purpose |
|---|---|
| `commute_logger.py` | Measures the drive time every minute in a morning window (plus one-off live measurements) and writes `logs/commute_log.csv` |
| `commute_report.py` | Daily summary of the log, printed to the terminal (optional HTML report) |
| `show_routes.py` | Fetch the main route and alternatives from TomTom and export them as GeoJSON |
| `view_routes.py` | Show the routes in `logs/routes_seen.geojson` on an interactive map |

All scripts use only the Python standard library, so there is nothing to install.

## Folder layout

```
Commute logger/
├── commute_logger.py
├── commute_report.py
├── show_routes.py
├── view_routes.py
├── api_key.txt                  (API key, see below)
├── mail_config.json             (optional, enables e-mail alerts)
├── routes.geojson               (created by show_routes.py)
├── routes_map.html              (created by view_routes.py)
└── logs/
    ├── commute_log.csv          (written by commute_logger.py, read by commute_report.py)
    ├── routes_seen.geojson      (written by commute_logger.py, read by view_routes.py)
    ├── run_log.txt              (run messages with timestamps)
    ├── alert_state.json         (e-mail alert state)
    └── geocode_cache.json       (cached address lookups, TomTom only)
```

---

## commute_logger.py

Measures the drive time between two points, including live traffic, and appends each measurement to `logs/commute_log.csv`.

### Settings

All settings are constants at the top of `commute_logger.py`:

| Setting | Meaning | Current value |
|---|---|---|
| `ORIGIN`, `DESTINATION` | An address or `"lat,lon"` coordinates | Coordinates set in the file |
| `ROUTE_NAME` | Name shown in the CSV `route` column | `ev->is` |
| `PROVIDER` | `"tomtom"` or `"google"` | `tomtom` |
| `TRAVEL_MODE` | `DRIVE`, `BICYCLE`, `WALK`, `TRANSIT` or `TWO_WHEELER` (traffic data exists only for `DRIVE` and `TWO_WHEELER`; TomTom has no `TRANSIT`) | `DRIVE` |
| `START`, `END` | First and last measurement of the morning window (inclusive) | `07:15`, `08:15` |
| `INTERVAL_S` | Seconds between measurements | `60` |
| `WEEKDAYS_ONLY` | Skip the window at weekends | `True` |
| `LIVE_MODE` | Take one live measurement when run outside the window | `True` |
| `ALERT_MIN_DURATION` | E-mail when the trip reaches this many minutes (`None` = off) | `60` |
| `WORK_START` | E-mail when you would arrive after this time (`None` = off) | `08:30` |
| `RESEND_IF_WORSE_MIN` | Re-send the alert the same day if the trip gets this many minutes worse | `10` |

### API key

The key is read from the `GOOGLE_MAPS_API_KEY` environment variable. If that is not set, it is read from `api_key.txt` next to the script. Despite the variable name, the same lookup is used for the TomTom key when `PROVIDER = "tomtom"`. TomTom needs no credit card and has a free daily request allowance; Google requires a billing account.

### Usage

```
python commute_logger.py [--test] [--no-live] [--test-mail] [--start HH:MM] [--end HH:MM] [--csv FILE]
```

| Option | Description |
|---|---|
| *(none)* | Inside or before the window on a weekday: waits and measures every minute until `END`. Otherwise takes one live measurement and exits |
| `--test` | Take one measurement, print it, and do not write to the CSV |
| `--no-live` | Outside the window, exit without taking a live measurement |
| `--test-mail` | Send a test e-mail and exit (needs `mail_config.json`) |
| `--start`, `--end` | Temporarily change the window (for example `--start 10:45 --end 11:00`) |
| `--csv FILE` | Write to a different CSV, for testing. A relative name is placed in `logs/` |

Examples:

```
python commute_logger.py 
python commute_logger.py --test
python commute_logger.py --start 10:45 --end 11:00 --csv test_log.csv

```

The script is meant to be started by a scheduler (for example Windows Task Scheduler) on weekday mornings. If it starts before `START` it waits for the first measurement.

### Behaviour

- **Window measurements** are written with `kind = window`. One-off measurements outside the window (including at weekends) are written with `kind = live`.
- A measurement that is more than 20 seconds late is skipped.
- On an API error the call is retried once after 3 seconds. If it still fails, a row is written with empty durations and the error in the `status` column.
- If the existing CSV has different column headers, it is renamed to `commute_log_eski_<date>_<time>.csv` and a new file is started.
- Every message is printed and also appended to `logs/run_log.txt`.

### CSV columns

```
timestamp, date, weekday, time, route, mode, duration_s, static_s,
traffic_delay_s, historic_s, live_s, distance_m, status, kind, route_id
```

- `duration_s`: drive time with current traffic. `static_s`: free-flow time. `traffic_delay_s`: the difference.
- `historic_s`: TomTom's historic-traffic estimate. `live_s`: estimate including live incidents.
- `historic_s`, `live_s` and `route_id` are filled only with TomTom. They are empty with Google.
- Durations are in seconds and distances in metres.

### Route tracking (TomTom)

Each measurement gets a `route_id`, a short hash of the route length and its street names. The first time a new `route_id` is seen, its geometry is saved to `logs/routes_seen.geojson` (with first-seen time, distance, duration and streets). A change in `route_id` or `distance_m` in the CSV means the fastest route changed.

### E-mail alerts (optional)

Alerts are sent only if `mail_config.json` exists next to the script. It needs `user`, `password` and `to`, and may set `host` (default `smtp.gmail.com`) and `port` (default `465`, SSL).

An alert is sent when the trip reaches `ALERT_MIN_DURATION` minutes, or when leaving now would get you to work after `WORK_START`. At most one alert is sent per day, unless the trip gets `RESEND_IF_WORSE_MIN` minutes worse than the last alert. The state is kept in `logs/alert_state.json`. Use `--test-mail` to check the mail settings.

---

## commute_report.py

Reads the commute log and prints a daily summary. By default it writes no files: each run reads the log, calculates the figures and prints them. It looks for `logs/commute_log.csv` next to the script.

```
python commute_report.py [--csv FILE] [--date YYYY-MM-DD] [--html [FILE]]
```

| Option | Description | Default |
|---|---|---|
| `--date YYYY-MM-DD` | Report on a specific day | Latest date in the CSV |
| `--csv FILE` | Read a different CSV file | `logs/commute_log.csv` |
| `--html [FILE]` | Also write an HTML report and open it in the default browser. Without a path it is saved as `logs/commute_report_<date>.html` | Off |
| `-h` | Show help | |

Examples:

```
python commute_report.py
python commute_report.py --date 2026-11-26
python commute_report.py --date 2026-11-26 --html
python commute_report.py --csv C:\other\path\log.csv
python commute_report.py --html C:\Users\you\Desktop\report.html
```

### Report contents

- **Window**: time range and number of per-minute measurements for the day, plus the number of one-off ("live") measurements.
- **Average, best and worst departure**: with the time and duration of each, and the most recent measurement.
- **Traffic delay**: average delay against the free-flow time (`static_s`).
- **Versus historic**: average difference between the actual duration and TomTom's historic expectation (`historic_s`). A positive value means slower than expected.
- **Fixed departure times**: 07:30, 07:45 and 08:00 compared with the best departure.
- **Sudden changes**: minute-to-minute jumps of 50 seconds or more.
- **One-off measurements**: any `live` rows for the day (for example the 16:00 return trip).
- **Data quality notes**: rows whose distance differs from the day's most common value (the route may have changed), and a warning when the window has fewer than 20 measurements.

The HTML report adds summary cards and a chart of duration by departure time, with the historic and free-flow lines for reference. It supports light and dark mode.

The sudden-change threshold is the `JUMP_S` constant at the top of `commute_report.py` (default 50 seconds). Only `kind = window` rows are used for the main statistics.

---

## show_routes.py

Asks TomTom for the main route plus up to three alternatives between the origin and destination, prints each one's distance, duration and the road names it uses, and writes `routes.geojson`.

```
python show_routes.py            # for right now
python show_routes.py 07:45      # for the next 07:45 (predicted from historic traffic)
```

- Must be run from the same folder as `commute_logger.py`. It loads that file and reuses its settings (origin, destination, travel mode) and its API key lookup.
- Needs an internet connection and a valid TomTom API key.
- With a time argument (`HH:MM`) it uses the next occurrence of that time. If the time has already passed today, it uses tomorrow.
- Output for each route: label (main or alternative), distance in metres, duration in minutes, the no-traffic duration, and the street names in order.
- To see the routes on a map, paste the contents of `routes.geojson` into <https://geojson.io>.

---

## view_routes.py

Shows the routes in a GeoJSON file on an interactive map. By default it reads `logs/routes_seen.geojson`, the file `commute_logger.py` builds up as it sees new routes.

```
python view_routes.py                  # reads logs/routes_seen.geojson
python view_routes.py other.geojson    # reads a different GeoJSON file
```

- Writes `routes_map.html`, starts a small local web server on `http://localhost` (random port) and opens it in the browser. Press `Ctrl+C` in the terminal to stop it.
- Needs an internet connection for the map tiles (Leaflet and OpenStreetMap).
- The list on the left shows each route with its `route_id`, distance, duration, first-seen time and streets. Click a route to hide or show it. Clicking a line on the map opens a popup with the same details.
- The start (home) and end (work) points are marked on the first route.
- Open the map through the script rather than double-clicking `routes_map.html`. OpenStreetMap blocks tile requests from pages opened as files, so the background map would be missing (the route lines still draw).
- If the GeoJSON file is missing or has no routes, the script exits with a message. `routes_seen.geojson` only exists once `commute_logger.py` has run with TomTom.

---

## Notes

- With only a few days of data the report figures describe what was observed that day. They are not forecasts. Day-to-day comparisons become more meaningful once a few weeks have accumulated.
- Compare similar days only, since weekdays, school holidays and bank holidays behave differently.