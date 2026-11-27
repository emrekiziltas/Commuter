#!/usr/bin/env python3
"""Daily commute report: reads commute_log.csv and prints a summary (optionally a one-file HTML report).

Usage:
    python commute_report.py                 # reads logs/commute_log.csv and prints to the terminal
    python commute_report.py --date 2026-11-26
    python commute_report.py --html          # also writes an HTML report into logs/ and opens it in the browser

By default it writes no files; every run reads the log and calculates from scratch.

Uses only the Python standard library.
"""
import argparse
import csv
import html
import statistics as st
import webbrowser
from collections import Counter
from pathlib import Path

JUMP_S = 50  # a change of this many seconds versus the previous minute counts as an event


def mm(s):
    """seconds -> short minutes display (e.g. 20.8 min)."""
    return f"{s / 60:.1f} min"


def hm_to_min(t):
    h, m = t.split(":")[:2]
    return int(h) * 60 + int(m)


def load(path):
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k in ("duration_s", "static_s", "traffic_delay_s",
                  "historic_s", "live_s", "distance_m"):
            r[k] = int(r[k])
        r["min"] = hm_to_min(r["time"])
    return rows


def find_events(win):
    ev = []
    for a, b in zip(win, win[1:]):
        d = b["duration_s"] - a["duration_s"]
        if abs(d) >= JUMP_S:
            ev.append((b["time"], a["duration_s"], b["duration_s"], d))
    return ev


def svg_chart(win):
    W, H, L, R, T, B = 760, 300, 56, 16, 16, 40
    xs = [r["min"] for r in win]
    ys = [r["duration_s"] for r in win] + [r["historic_s"] for r in win] \
        + [r["static_s"] for r in win]
    x0, x1 = min(xs), max(xs)
    y0 = (min(ys) // 60) * 60 - 60
    y1 = ((max(ys) + 59) // 60) * 60 + 60
    if x1 == x0:
        x1 += 1

    def X(v): return L + (v - x0) / (x1 - x0) * (W - L - R)
    def Y(v): return T + (1 - (v - y0) / (y1 - y0)) * (H - T - B)

    def path(key):
        return " ".join(f"{'M' if i == 0 else 'L'}{X(r['min']):.1f},{Y(r[key]):.1f}"
                        for i, r in enumerate(win))

    out = [f'<svg viewBox="0 0 {W} {H}" role="img" '
           f'aria-label="Trip duration by departure time">']
    # y grid (minutes)
    v = (y0 // 60 + 1) * 60
    while v < y1:
        out.append(f'<line x1="{L}" x2="{W-R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="grid"/>')
        out.append(f'<text x="{L-8}" y="{Y(v)+4:.1f}" class="tick" text-anchor="end">{v//60} min</text>')
        v += 60
    # x labels (every 10 minutes)
    t = (x0 // 10 + (1 if x0 % 10 else 0)) * 10
    while t <= x1:
        out.append(f'<text x="{X(t):.1f}" y="{H-B+18}" class="tick" text-anchor="middle">'
                   f'{t//60:02d}:{t%60:02d}</text>')
        t += 10
    out.append(f'<path d="{path("static_s")}" class="l-static"/>')
    out.append(f'<path d="{path("historic_s")}" class="l-hist"/>')
    out.append(f'<path d="{path("duration_s")}" class="l-live"/>')
    best = min(win, key=lambda r: r["duration_s"])
    worst = max(win, key=lambda r: r["duration_s"])
    for r, cls in ((best, "dot-best"), (worst, "dot-worst")):
        out.append(f'<circle cx="{X(r["min"]):.1f}" cy="{Y(r["duration_s"]):.1f}" r="5" class="{cls}"/>')
    out.append("</svg>")
    return "\n".join(out)


def build(rows, date):
    day = [r for r in rows if r["date"] == date]
    win = sorted([r for r in day if r["kind"] == "window"], key=lambda r: r["min"])
    live = sorted([r for r in day if r["kind"] == "live"], key=lambda r: r["min"])
    if not win:
        raise SystemExit(f"No 'window' measurements for {date}.")

    dur = [r["duration_s"] for r in win]
    static = st.median(r["static_s"] for r in win)
    avg_delay = st.mean(r["traffic_delay_s"] for r in win)
    vs_hist = st.mean(r["duration_s"] - r["historic_s"] for r in win)
    best = min(win, key=lambda r: r["duration_s"])
    worst = max(win, key=lambda r: r["duration_s"])
    events = find_events(win)

    # data quality
    dist_mode = Counter(r["distance_m"] for r in day).most_common(1)[0][0]
    odd_dist = [r for r in day if r["distance_m"] != dist_mode]
    no_id = [r for r in day if not r.get("route_id")]
    notes = []
    if odd_dist:
        times = ", ".join(sorted({r["time"] for r in odd_dist})[:6])
        more = "..." if len({r["time"] for r in odd_dist}) > 6 else ""
        notes.append(f"{len(odd_dist)} rows have a distance different from the most common value "
                     f"({dist_mode} m), e.g. {times}{more} - the route may have changed.")
    if no_id:
        notes.append(f"{len(no_id)} rows have an empty route_id.")
    if len(win) < 20:
        notes.append(f"Only {len(win)} measurements in the window; results are of limited reliability.")

    # comparison of fixed departure times
    fixed = []
    for t in ("07:30", "07:45", "08:00"):
        m = hm_to_min(t)
        hit = next((r for r in win if r["min"] == m), None)
        if hit:
            fixed.append((t, hit["duration_s"], hit["duration_s"] - best["duration_s"]))

    e = html.escape
    ev_rows = "".join(
        f"<tr><td>{e(t)}</td><td>{mm(a)} &rarr; {mm(b)}</td>"
        f"<td class='{'bad' if d > 0 else 'good'}'>{'+' if d > 0 else ''}{d} s</td></tr>"
        for t, a, b, d in events) or "<tr><td colspan='3'>No notable sudden changes.</td></tr>"
    live_rows = "".join(
        f"<tr><td>{e(r['time'])}</td><td>{mm(r['duration_s'])}</td>"
        f"<td>{mm(r['traffic_delay_s'])}</td><td>{r['distance_m']/1000:.2f} km</td></tr>"
        for r in live) or "<tr><td colspan='4'>No one-off measurements for this day.</td></tr>"
    fixed_rows = "".join(
        f"<tr><td>{t}</td><td>{mm(d)}</td><td>+{diff} s</td></tr>" for t, d, diff in fixed
    ) or "<tr><td colspan='3'>No 07:30 / 07:45 / 08:00 measurements.</td></tr>"
    note_html = "".join(f"<li>{e(n)}</li>" for n in notes) or "<li>No problems found.</li>"
    weekday = day[0]["weekday"]
    hist_cls = "bad" if vs_hist > 15 else ("good" if vs_hist < -15 else "")
    hist_txt = (f"{abs(vs_hist):.0f} s {'slower' if vs_hist > 0 else 'faster'}"
                if abs(vs_hist) >= 5 else "as expected")

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Commute report {e(date)}</title>
<style>
:root{{--bg:#fafaf8;--fg:#1c1c1a;--mut:#6b6b66;--card:#fff;--line:#e4e4df;
--live:#2a6fdb;--hist:#b8791f;--static:#8a8a85;--good:#1d7a4a;--bad:#c0392b}}
@media (prefers-color-scheme:dark){{:root{{--bg:#161614;--fg:#ecece8;--mut:#9a9a94;
--card:#1f1f1c;--line:#34342f;--live:#6aa3ff;--hist:#e0a24a;--static:#8a8a85;
--good:#4cc38a;--bad:#ff7a6b}}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}}
main{{max-width:820px;margin:0 auto;padding:24px 16px 48px}}
h1{{font-size:22px;margin:0}} h2{{font-size:16px;margin:28px 0 8px}}
.sub{{color:var(--mut);margin:2px 0 18px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}}
.card b{{display:block;font-size:22px}} .card span{{color:var(--mut);font-size:13px}}
table{{width:100%;border-collapse:collapse;background:var(--card);
border:1px solid var(--line);border-radius:10px;overflow:hidden}}
th,td{{text-align:left;padding:8px 12px;border-bottom:1px solid var(--line)}}
th{{color:var(--mut);font-weight:500;font-size:13px}} tr:last-child td{{border-bottom:0}}
.good{{color:var(--good)}} .bad{{color:var(--bad)}}
svg{{width:100%;height:auto;background:var(--card);border:1px solid var(--line);border-radius:10px}}
.grid{{stroke:var(--line)}} .tick{{fill:var(--mut);font-size:11px}}
.l-live{{fill:none;stroke:var(--live);stroke-width:2.2}}
.l-hist{{fill:none;stroke:var(--hist);stroke-width:1.6;stroke-dasharray:6 4}}
.l-static{{fill:none;stroke:var(--static);stroke-width:1.4;stroke-dasharray:2 4}}
.dot-best{{fill:var(--good)}} .dot-worst{{fill:var(--bad)}}
.legend{{display:flex;gap:16px;flex-wrap:wrap;color:var(--mut);font-size:13px;margin:6px 0}}
ul{{margin:0;padding-left:20px}}
</style></head><body><main>
<h1>Commute report</h1>
<p class="sub">{e(date)} ({e(weekday)}) &middot; home &rarr; work &middot; {len(win)} window measurements, {len(live)} one-off</p>

<div class="cards">
<div class="card"><span>Average duration</span><b>{mm(st.mean(dur))}</b></div>
<div class="card"><span>Best departure</span><b>{e(best['time'])}</b><span>{mm(best['duration_s'])}</span></div>
<div class="card"><span>Worst departure</span><b>{e(worst['time'])}</b><span>{mm(worst['duration_s'])}</span></div>
<div class="card"><span>Avg. traffic delay</span><b>{mm(avg_delay)}</b><span>free flow {mm(static)}</span></div>
<div class="card"><span>Versus historic</span><b class="{hist_cls}">{hist_txt}</b></div>
</div>

<h2>Duration by departure time</h2>
{svg_chart(win)}
<div class="legend"><span style="color:var(--live)">solid: actual</span>
<span style="color:var(--hist)">dashed: historic</span>
<span>dotted: free flow (static)</span>
<span class="good">&#9679; best</span><span class="bad">&#9679; worst</span></div>

<h2>Sudden changes (&ge; {JUMP_S} s / minute)</h2>
<table><tr><th>Time</th><th>Duration</th><th>Change</th></tr>{ev_rows}</table>

<h2>Fixed departure times, compared with the best departure</h2>
<table><tr><th>Departure</th><th>Duration</th><th>Difference</th></tr>{fixed_rows}</table>

<h2>One-off measurements during the day</h2>
<table><tr><th>Time</th><th>Duration</th><th>Traffic delay</th><th>Distance</th></tr>{live_rows}</table>

<h2>Data quality</h2>
<ul>{note_html}</ul>
</main></body></html>"""


def text_report(rows, date):
    day = [r for r in rows if r["date"] == date]
    win = sorted([r for r in day if r["kind"] == "window"], key=lambda r: r["min"])
    live = sorted([r for r in day if r["kind"] == "live"], key=lambda r: r["min"])
    if not win:
        raise SystemExit(f"No 'window' measurements for {date}.")
    dur = [r["duration_s"] for r in win]
    best = min(win, key=lambda r: r["duration_s"])
    worst = max(win, key=lambda r: r["duration_s"])
    last = win[-1]
    vs_hist = st.mean(r["duration_s"] - r["historic_s"] for r in win)
    L = []
    L.append(f"COMMUTE REPORT  {date} ({day[0]['weekday']})  home -> work")
    L.append(f"Window: {win[0]['time']}-{win[-1]['time']}  ({len(win)} measurements, {len(live)} one-off)")
    L.append("-" * 56)
    L.append(f"Average           : {mm(st.mean(dur))}")
    L.append(f"Best departure    : {best['time']}  {mm(best['duration_s'])}")
    L.append(f"Worst departure   : {worst['time']}  {mm(worst['duration_s'])}")
    L.append(f"Latest measurement: {last['time']}  {mm(last['duration_s'])}")
    L.append(f"Traffic delay     : avg. {mm(st.mean(r['traffic_delay_s'] for r in win))}"
             f"  (free flow {mm(st.median(r['static_s'] for r in win))})")
    L.append(f"Versus historic   : {vs_hist:+.0f} s (+ = slower than expected)")
    L.append("")
    L.append("Fixed departure times (difference from the best):")
    any_fixed = False
    for t in ("07:30", "07:45", "08:00"):
        hit = next((r for r in win if r["min"] == hm_to_min(t)), None)
        if hit:
            any_fixed = True
            L.append(f"  {t}  {mm(hit['duration_s'])}  (+{hit['duration_s'] - best['duration_s']} s)")
    if not any_fixed:
        L.append("  no measurements")
    L.append("")
    L.append(f"Sudden changes (>= {JUMP_S} s/min):")
    ev = find_events(win)
    for t, a, b, d in ev:
        L.append(f"  {t}  {mm(a)} -> {mm(b)}  ({d:+d} s)")
    if not ev:
        L.append("  none")
    if live:
        L.append("")
        L.append("One-off measurements during the day:")
        for r in live:
            L.append(f"  {r['time']}  {mm(r['duration_s'])}  (delay {mm(r['traffic_delay_s'])})")
    dist_mode = Counter(r["distance_m"] for r in day).most_common(1)[0][0]
    odd = {r["time"] for r in day if r["distance_m"] != dist_mode}
    notes = []
    if odd:
        notes.append(f"{len(odd)} measurements have a distance different from {dist_mode} m (the route may have changed)")
    if len(win) < 20:
        notes.append(f"only {len(win)} measurements in the window, results are of limited reliability")
    if notes:
        L.append("")
        L.append("Data quality:")
        L += [f"  - {n}" for n in notes]
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", help="default: <script folder>/logs/commute_log.csv")
    ap.add_argument("--date", help="YYYY-MM-DD (default: the latest day in the CSV)")
    ap.add_argument("--html", nargs="?", const=True, metavar="FILE",
                    help="also write an HTML report (without a path: logs/commute_report_<date>.html)")
    a = ap.parse_args()
    logs = Path(__file__).resolve().parent / "logs"
    csv_path = Path(a.csv) if a.csv else logs / "commute_log.csv"
    if not csv_path.exists():
        raise SystemExit(f"CSV not found: {csv_path}")
    rows = load(csv_path)
    date = a.date or max(r["date"] for r in rows)
    print(text_report(rows, date))
    if a.html:
        out = logs / f"commute_report_{date}.html" if a.html is True else Path(a.html)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(build(rows, date), encoding="utf-8")
        print(f"\nHTML written: {out}")
        webbrowser.open(out.resolve().as_uri())


if __name__ == "__main__":
    main()