# Commute Tools

A small set of Python scripts for the home-to-work drive. `commute_logger.py` records drive times into a CSV, and the other scripts report on that log and inspect the routes.

| Script | Purpose |
|---|---|
| `commute_logger.py` | Measures the drive time every minute in a morning window (plus one-off live measurements) and writes `logs/commute_log.csv` |
| `commute_report.py` | Daily summary of the log, printed to the terminal (optional HTML report), with weekday comparison, weekday breakdown and leave-by time |
| `commute_period_report.py` | Weekly or monthly summary of the log with trends, leave-by times and daily detail (optional HTML report) |
| `show_routes.py` | Fetch the main route and alternatives from TomTom and export them as GeoJSON |
| `view_routes.py` | Show the routes in `logs/routes_seen.geojson` on an interactive map |

All scripts use only the Python standard library (Python 3.8+), so there is nothing to install.

## Folder layout

```
Commute logger/
├── commute_logger.py
├── commute_report.py
├── commute_period_report.py
├── show_routes.py
├── view_routes.py
├── api_key.txt                  (API key, see below)
├── mail_config.json             (optional, enables e-mail alerts)
├── routes.geojson               (created by show_routes.py)
├── routes_map.html              (created by view_routes.py)
└── logs/
    ├── commute_log.csv          (written by commute_logger.py, read by the report scripts)
    ├── commute_report_<date>.html       (written by commute_report.py --html)
    ├── commute_weekly_report.html       (written by commute_period_report.py --html)
    ├── commute_monthly_report.html      (written by commute_period_report.py --period month --html)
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
- `kind`: `window` (per-minute morning measurement) or `live` (one-off).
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
python commute_report.py [--csv FILE] [--date YYYY-MM-DD] [--route NAME] [--compare]
                         [--target HH:MM] [--summary [DAYS]] [--fixed T1 T2 ...]
                         [--jump SECONDS] [--html [FILE]] [--no-open]
```

| Option | Description | Default |
|---|---|---|
| `--date YYYY-MM-DD` | Report on a specific day | Latest date in the CSV |
| `--csv FILE` | Read a different CSV file | `logs/commute_log.csv` |
| `--route NAME` | Route to report on. Must match the `route` column of the CSV (the logger's `ROUTE_NAME`) | `home->work` |
| `--compare` | Compare the day with your own average for the same weekday | Off |
| `--target HH:MM` | Target arrival time; shows the latest departure that still arrives by then | Off |
| `--summary [DAYS]` | Add a weekday-by-weekday breakdown, for all days or only the last N days | Off |
| `--fixed T1 T2 ...` | Departure times to compare, space-separated | `07:30 07:45 08:00` |
| `--jump SECONDS` | Minute-to-minute change that counts as a sudden change | `50` |
| `--html [FILE]` | Also write an HTML report and open it in the default browser. Without a path it is saved as `logs/commute_report_<date>.html` | Off |
| `--no-open` | Write the HTML but do not open the browser | Off |
| `-h` | Show help | |

> **Route name:** the default route filter is `home->work`. If your log uses a different `ROUTE_NAME` (for example `ev->is`), pass it with `--route`, otherwise the report stops with "No rows found for route".

Examples:

```
python commute_report.py
python commute_report.py --date 2026-11-26
python commute_report.py --compare --target 08:30
python commute_report.py --compare --target 08:30 --summary --html
python commute_report.py --summary 15 --target 08:30
python commute_report.py --route "ev->is" --html --no-open
python commute_report.py --csv C:\other\path\log.csv
python commute_report.py --html C:\Users\you\Desktop\report.html
```

### Report contents

- **Window**: time range and number of per-minute measurements for the day, plus the number of one-off ("live") measurements.
- **Average, best and worst departure**: with the time and duration of each, and the most recent measurement.
- **Traffic delay**: average delay against the free-flow time (`static_s`).
- **Versus historic**: average difference between the actual duration and TomTom's historic expectation (`historic_s`). A positive value means slower than expected.
- **Versus past weekdays** (`--compare`): average difference from your own history for the same weekday and departure minute.
- **Target** (`--target`): the latest departure in the window that still arrives by the target time, with the expected arrival.
- **Fixed departure times**: by default 07:30, 07:45 and 08:00 compared with the best departure (change with `--fixed`).
- **Sudden changes**: minute-to-minute jumps of `--jump` seconds or more (default 50).
- **One-off measurements**: any `live` rows for the day (for example the 16:00 return trip).
- **Weekday breakdown** (`--summary`): for each weekday, the average duration, best departure, typical time of the first spike, the fixed departure times and, with `--target`, the latest departure for the target.
- **Data quality notes**: rows whose distance differs from the day's most common value (the route may have changed), and a warning when the window has fewer than 20 measurements.

The HTML report adds summary cards and a chart of duration by departure time, with the historic and free-flow lines (and the weekday average with `--compare`) for reference. It supports light and dark mode. Only `kind = window` rows are used for the main statistics.

---

## commute_period_report.py

Summarises the log per week or per month, so you can see trends over time instead of one day. It reads the same `logs/commute_log.csv` and, like `commute_report.py`, writes files only when `--html` is given.

```
python commute_period_report.py [--period week|month] [--last N] [--target HH:MM]
                                [--fixed T1 T2 ...] [--from HH:MM] [--to HH:MM]
                                [--jump SECONDS] [--daily] [--route NAME] [--csv FILE]
                                [--html [FILE]] [--no-open]
```

| Option | Description | Default |
|---|---|---|
| `--period week\|month` | Group by ISO week (Monday to Sunday) or by calendar month | `week` |
| `--last N` | Only the last N periods | All |
| `--target HH:MM` | Arrival deadline; adds leave-by times | Off |
| `--fixed T1 T2 ...` | Departure times to compare | `07:30 07:45 08:00` |
| `--from HH:MM`, `--to HH:MM` | Comparison window used for the headline averages | `07:40`, `08:05` |
| `--jump SECONDS` | Minute-to-minute change that counts as a spike | `50` |
| `--daily` | Print per-day rows under each period in the text report | Off |
| `--route NAME` | Route to report on (must match the CSV `route` column, see the note above) | `home->work` |
| `--csv FILE` | Read a different CSV file | `logs/commute_log.csv` |
| `--html [FILE]` | Also write an HTML report. Without a path: `logs/commute_weekly_report.html` or `logs/commute_monthly_report.html` | Off |
| `--no-open` | Write the HTML but do not open the browser | Off |

Examples:

```
python commute_period_report.py
python commute_period_report.py --period month --target 08:30 --html
python commute_period_report.py --last 4 --daily --target 08:30
python commute_period_report.py --route "ev->is" --period month
```

### What each period shows

- **Days, Avg, Delay**: number of days with data, average trip time and average traffic delay in the comparison window.
- **Delta / Change**: difference in average duration compared with the previous period.
- **Best**: departure minute with the lowest average duration over the period.
- **1st spike**: average time of the first sudden increase and on how many days it occurred.
- **Fixed departures**: average duration when leaving at each `--fixed` time.
- **Leave@target (avg / safe)**: latest departure that still arrives by `--target`.
  - *avg* uses the period's average curve, so you arrive on time about half of the days.
  - *safe* uses the 85th-percentile curve, so you arrive late roughly one day in seven.
- **Worst and best day**: with average and peak.
- **Alternative route**: share of measurements on a route other than the most common one, with the `route_id` values.
- **Daily detail**: per-day average, delay, first spike and peak (`--daily` in the text report, collapsible sections in the HTML).

The HTML report adds summary cards, a stacked bar chart of free-flow time plus traffic delay per period, and a summary table. It supports light and dark mode.

### Design notes

- **Comparison window.** Some days are sampled for only part of the morning, while others cover the full window. Headline averages therefore use a fixed window (07:40 to 08:05 by default) so periods are comparable. Change it with `--from` and `--to`.
- **Curve coverage.** A departure minute is included in the best/worst and leave-by curves only if at least half of the period's days measured it.
- **Partial periods.** A week or month with few days (for example a month that has just started) is shown with its day count. Read its averages with caution.
- **Mixed routes.** Averages include whichever route was fastest at each measurement. Check the alternative-route note if a period looks unusually slow or fast.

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

## Typical workflow

```
# Every morning the scheduler runs the logger
python commute_logger.py

# Look at one day, compared with your usual for that weekday
python commute_report.py --compare --target 08:30

# Each week or month: trends, and when to leave for a 08:30 start
python commute_period_report.py --target 08:30 --last 4 --daily
python commute_period_report.py --period month --target 08:30 --html
```

## Notes

- With only a few days of data the report figures describe what was observed. They are not forecasts. Day-to-day and week-to-week comparisons become more meaningful once a few weeks have accumulated.
- Compare similar days only, since weekdays, school holidays and bank holidays behave differently.