#!/usr/bin/env python3
"""Daily & weekday-aware commute report: reads commute_log.csv and prints a summary (optionally HTML).

Usage:
    python commute_report.py
    python commute_report.py --compare --target 08:30 --summary --html
    python commute_report.py --summary 15 --target 08:30
"""
import argparse
import csv
import html
import statistics as st
import webbrowser
from collections import Counter, defaultdict
from pathlib import Path

WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def mm(s):
    """seconds -> short minutes display (e.g. 20.8 min)."""
    return f"{s / 60:.1f} min"


def min_to_hm(m):
    """minutes from midnight -> HH:MM string."""
    m = int(round(m))
    return f"{(m // 60) % 24:02d}:{m % 60:02d}"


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


def find_events(win, jump_s):
    ev = []
    for a, b in zip(win, win[1:]):
        d = b["duration_s"] - a["duration_s"]
        if abs(d) >= jump_s:
            ev.append((b["time"], a["duration_s"], b["duration_s"], d))
    return ev


def calc_latest_departure(win, target_hm):
    """Finds the latest departure time in window that still arrives by target_hm."""
    target_min = hm_to_min(target_hm)
    valid = [r for r in win if (r["min"] + r["duration_s"] / 60.0) <= target_min]
    if not valid:
        return None
    best_opt = max(valid, key=lambda r: r["min"])
    arr_min = best_opt["min"] + best_opt["duration_s"] / 60.0
    return best_opt["time"], min_to_hm(arr_min), best_opt["duration_s"]


def weekday_baseline(rows, route, weekday, exclude_date=None):
    """Calculates average duration per minute-of-day for the given weekday."""
    hist = [
        r for r in rows
        if r["route"] == route and r["weekday"] == weekday
        and r["kind"] == "window" and r["date"] != exclude_date
    ]
    if not hist:
        return {}, 0
    by_min = defaultdict(list)
    days = set()
    for r in hist:
        by_min[r["min"]].append(r["duration_s"])
        days.add(r["date"])
    return {m: st.mean(vals) for m, vals in by_min.items()}, len(days)


def weekday_profile(sub_rows, wd, jump_s, fixed_times, target_hm=None):
    """Builds a full behavioral profile for a specific weekday (e.g. Tuesday)."""
    wd_rows = [r for r in sub_rows if r["weekday"] == wd]
    if not wd_rows:
        return None

    dates = sorted({r["date"] for r in wd_rows})
    by_min = defaultdict(list)
    for r in wd_rows:
        by_min[r["min"]].append(r["duration_s"])

    # Synthetic average curve for this weekday
    avg_curve = [
        {"min": m, "time": min_to_hm(m), "duration_s": st.mean(vals)}
        for m, vals in sorted(by_min.items())
    ]

    best = min(avg_curve, key=lambda x: x["duration_s"])
    worst = max(avg_curve, key=lambda x: x["duration_s"])

    # Typical first spike time across recorded days of this weekday
    first_spikes = []
    for d in dates:
        day_win = sorted([r for r in wd_rows if r["date"] == d], key=lambda r: r["min"])
        evs = find_events(day_win, jump_s)
        pos_evs = [e for e in evs if e[3] > 0]
        if pos_evs:
            first_spikes.append(hm_to_min(pos_evs[0][0]))
    avg_spike = min_to_hm(st.mean(first_spikes)) if first_spikes else "-"

    # Fixed departure averages for this weekday
    fixed_map = {}
    for t in fixed_times:
        m = hm_to_min(t)
        fixed_map[t] = st.mean(by_min[m]) if m in by_min else None

    # Latest departure for target arrival on this weekday
    target_dep = None
    if target_hm:
        res = calc_latest_departure(avg_curve, target_hm)
        target_dep = res[0] if res else "Missed"

    return {
        "weekday": wd,
        "days_count": len(dates),
        "avg_s": st.mean(r["duration_s"] for r in wd_rows),
        "min_s": min(r["duration_s"] for r in wd_rows),
        "max_s": max(r["duration_s"] for r in wd_rows),
        "best_t": best["time"],
        "best_s": best["duration_s"],
        "worst_t": worst["time"],
        "worst_s": worst["duration_s"],
        "spike_t": avg_spike,
        "fixed": fixed_map,
        "target_dep": target_dep,
        "curve": avg_curve,
    }


def svg_chart(win, baseline=None):
    W, H, L, R, T, B = 760, 300, 56, 16, 16, 40
    xs = [r["min"] for r in win]
    ys = [r["duration_s"] for r in win] + [r["historic_s"] for r in win] + [r["static_s"] for r in win]
    if baseline:
        ys += list(baseline.values())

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

    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Trip duration by departure time">']
    v = (y0 // 60 + 1) * 60
    while v < y1:
        out.append(f'<line x1="{L}" x2="{W-R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="grid"/>')
        out.append(f'<text x="{L-8}" y="{Y(v)+4:.1f}" class="tick" text-anchor="end">{v//60} min</text>')
        v += 60
    t = (x0 // 10 + (1 if x0 % 10 else 0)) * 10
    while t <= x1:
        out.append(f'<text x="{X(t):.1f}" y="{H-B+18}" class="tick" text-anchor="middle">'
                   f'{t//60:02d}:{t%60:02d}</text>')
        t += 10

    out.append(f'<path d="{path("static_s")}" class="l-static"/>')
    out.append(f'<path d="{path("historic_s")}" class="l-hist"/>')

    if baseline:
        b_pts = [(r["min"], baseline[r["min"]]) for r in win if r["min"] in baseline]
        if b_pts:
            b_d = " ".join(f"{'M' if i == 0 else 'L'}{X(m):.1f},{Y(val):.1f}"
                           for i, (m, val) in enumerate(b_pts))
            out.append(f'<path d="{b_d}" class="l-base"/>')

    out.append(f'<path d="{path("duration_s")}" class="l-live"/>')
    best = min(win, key=lambda r: r["duration_s"])
    worst = max(win, key=lambda r: r["duration_s"])
    for r, cls in ((best, "dot-best"), (worst, "dot-worst")):
        out.append(f'<circle cx="{X(r["min"]):.1f}" cy="{Y(r["duration_s"]):.1f}" r="5" class="{cls}"/>')
    out.append("</svg>")
    return "\n".join(out)


def build(rows, date, route, jump_s, fixed_times, target_hm=None, compare=False, summary_n=None):
    day = [r for r in rows if r["date"] == date and r["route"] == route]
    win = sorted([r for r in day if r["kind"] == "window"], key=lambda r: r["min"])
    live = sorted([r for r in day if r["kind"] == "live"], key=lambda r: r["min"])
    if not win:
        raise SystemExit(f"No 'window' measurements for {date} ({route}).")

    weekday = day[0]["weekday"]
    baseline, base_days = weekday_baseline(rows, route, weekday, date) if compare else ({}, 0)

    dur = [r["duration_s"] for r in win]
    static = st.median(r["static_s"] for r in win)
    avg_delay = st.mean(r["traffic_delay_s"] for r in win)
    vs_hist = st.mean(r["duration_s"] - r["historic_s"] for r in win)
    best = min(win, key=lambda r: r["duration_s"])
    worst = max(win, key=lambda r: r["duration_s"])
    events = find_events(win, jump_s)

    e = html.escape

    target_card = ""
    if target_hm:
        res = calc_latest_departure(win, target_hm)
        if res:
            dep_t, arr_t, d_s = res
            target_card = (f'<div class="card"><span>Latest for {e(target_hm)}</span>'
                           f'<b class="good">{dep_t}</b><span>arrives ~{arr_t} ({mm(d_s)})</span></div>')
        else:
            target_card = (f'<div class="card"><span>Latest for {e(target_hm)}</span>'
                           f'<b class="bad">Missed</b><span>even {win[0]["time"]} is late</span></div>')

    compare_card = ""
    if compare and baseline:
        overlap = [r["duration_s"] - baseline[r["min"]] for r in win if r["min"] in baseline]
        if overlap:
            diff_base = st.mean(overlap)
            b_cls = "bad" if diff_base > 15 else ("good" if diff_base < -15 else "")
            compare_card = (f'<div class="card"><span>Vs. {base_days} {weekday}s</span>'
                            f'<b class="{b_cls}">{diff_base:+.0f} s</b><span>your own history</span></div>')

    # Weekday breakdown section (if --summary is enabled)
    weekday_section = ""
    if summary_n is not None:
        route_rows = [r for r in rows if r["route"] == route and r["kind"] == "window"]
        all_dates = sorted({r["date"] for r in route_rows})
        dates = all_dates[-summary_n:] if summary_n else all_dates
        sub = [r for r in route_rows if r["date"] in dates]

        fixed_headers = "".join(f"<th>{e(t)}</th>" for t in fixed_times)
        target_th = f"<th>Leave for {e(target_hm)}</th>" if target_hm else ""
        wd_rows_html = []
        for wd in WEEKDAYS:
            prof = weekday_profile(sub, wd, jump_s, fixed_times, target_hm)
            if not prof:
                continue
            f_cells = "".join(
                f"<td>{mm(prof['fixed'][t]) if prof['fixed'][t] else '-'}</td>"
                for t in fixed_times
            )
            t_cell = f"<td class='good'><b>{prof['target_dep']}</b></td>" if target_hm else ""
            wd_rows_html.append(
                f"<tr><td><b>{wd}</b> ({prof['days_count']}d)</td>"
                f"<td>{mm(prof['avg_s'])}</td>"
                f"<td>{prof['best_t']} ({mm(prof['best_s'])})</td>"
                f"<td>{prof['spike_t']}</td>"
                f"{f_cells}{t_cell}</tr>"
            )
        weekday_section = f"""
<h2>Weekday Breakdown ({dates[0]} &rarr; {dates[-1]}, {len(dates)} days)</h2>
<table>
<tr><th>Day</th><th>Avg</th><th>Best</th><th>1st Spike</th>{fixed_headers}{target_th}</tr>
{''.join(wd_rows_html)}
</table>"""

    dist_mode = Counter(r["distance_m"] for r in day).most_common(1)[0][0]
    odd_dist = [r for r in day if r["distance_m"] != dist_mode]
    no_id = [r for r in day if not r.get("route_id")]
    notes = []
    if odd_dist:
        times = ", ".join(sorted({r["time"] for r in odd_dist})[:6])
        more = "..." if len({r["time"] for r in odd_dist}) > 6 else ""
        notes.append(f"{len(odd_dist)} rows have a distance different from {dist_mode} m, e.g. {times}{more}.")
    if no_id:
        notes.append(f"{len(no_id)} rows have an empty route_id.")
    if len(win) < 20:
        notes.append(f"Only {len(win)} measurements in the window; limited reliability.")

    fixed = []
    for t in fixed_times:
        m = hm_to_min(t)
        hit = next((r for r in win if r["min"] == m), None)
        if hit:
            fixed.append((t, hit["duration_s"], hit["duration_s"] - best["duration_s"]))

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
    ) or f"<tr><td colspan='3'>No {', '.join(fixed_times)} measurements.</td></tr>"
    note_html = "".join(f"<li>{e(n)}</li>" for n in notes) or "<li>No problems found.</li>"

    hist_cls = "bad" if vs_hist > 15 else ("good" if vs_hist < -15 else "")
    hist_txt = (f"{abs(vs_hist):.0f} s {'slower' if vs_hist > 0 else 'faster'}"
                if abs(vs_hist) >= 5 else "as expected")
    base_legend = f'<span style="color:var(--base)">dashed-dot: avg {weekday}</span>' if baseline else ""

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Commute report {e(date)}</title>
<style>
:root{{--bg:#fafaf8;--fg:#1c1c1a;--mut:#6b6b66;--card:#fff;--line:#e4e4df;
--live:#2a6fdb;--hist:#b8791f;--static:#8a8a85;--base:#8e44ad;--good:#1d7a4a;--bad:#c0392b}}
@media (prefers-color-scheme:dark){{:root{{--bg:#161614;--fg:#ecece8;--mut:#9a9a94;
--card:#1f1f1c;--line:#34342f;--live:#6aa3ff;--hist:#e0a24a;--static:#8a8a85;--base:#bb8fce;
--good:#4cc38a;--bad:#ff7a6b}}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}}
main{{max-width:860px;margin:0 auto;padding:24px 16px 48px}}
h1{{font-size:22px;margin:0}} h2{{font-size:16px;margin:28px 0 8px}}
.sub{{color:var(--mut);margin:2px 0 18px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}}
.card b{{display:block;font-size:22px}} .card span{{color:var(--mut);font-size:13px}}
table{{width:100%;border-collapse:collapse;background:var(--card);
border:1px solid var(--line);border-radius:10px;overflow:hidden;font-size:14px}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line)}}
th{{color:var(--mut);font-weight:500;font-size:12px}} tr:last-child td{{border-bottom:0}}
.good{{color:var(--good)}} .bad{{color:var(--bad)}}
svg{{width:100%;height:auto;background:var(--card);border:1px solid var(--line);border-radius:10px}}
.grid{{stroke:var(--line)}} .tick{{fill:var(--mut);font-size:11px}}
.l-live{{fill:none;stroke:var(--live);stroke-width:2.2}}
.l-hist{{fill:none;stroke:var(--hist);stroke-width:1.6;stroke-dasharray:6 4}}
.l-base{{fill:none;stroke:var(--base);stroke-width:1.8;stroke-dasharray:8 3 2 3}}
.l-static{{fill:none;stroke:var(--static);stroke-width:1.4;stroke-dasharray:2 4}}
.dot-best{{fill:var(--good)}} .dot-worst{{fill:var(--bad)}}
.legend{{display:flex;gap:16px;flex-wrap:wrap;color:var(--mut);font-size:13px;margin:6px 0}}
ul{{margin:0;padding-left:20px}}
</style></head><body><main>
<h1>Commute report</h1>
<p class="sub">{e(date)} ({e(weekday)}) &middot; {e(route)} &middot; {len(win)} window measurements, {len(live)} one-off</p>

<div class="cards">
<div class="card"><span>Average duration</span><b>{mm(st.mean(dur))}</b></div>
<div class="card"><span>Best departure</span><b>{e(best['time'])}</b><span>{mm(best['duration_s'])}</span></div>
<div class="card"><span>Worst departure</span><b>{e(worst['time'])}</b><span>{mm(worst['duration_s'])}</span></div>
<div class="card"><span>Avg. traffic delay</span><b>{mm(avg_delay)}</b><span>free flow {mm(static)}</span></div>
<div class="card"><span>Versus historic</span><b class="{hist_cls}">{hist_txt}</b></div>
{compare_card}
{target_card}
</div>

<h2>Duration by departure time</h2>
{svg_chart(win, baseline)}
<div class="legend"><span style="color:var(--live)">solid: actual</span>
<span style="color:var(--hist)">dashed: historic</span>
{base_legend}
<span>dotted: free flow</span>
<span class="good">&#9679; best</span><span class="bad">&#9679; worst</span></div>

{weekday_section}

<h2>Sudden changes (&ge; {jump_s} s / minute)</h2>
<table><tr><th>Time</th><th>Duration</th><th>Change</th></tr>{ev_rows}</table>

<h2>Fixed departure times, compared with the best departure</h2>
<table><tr><th>Departure</th><th>Duration</th><th>Difference</th></tr>{fixed_rows}</table>

<h2>One-off measurements during the day</h2>
<table><tr><th>Time</th><th>Duration</th><th>Traffic delay</th><th>Distance</th></tr>{live_rows}</table>

<h2>Data quality</h2>
<ul>{note_html}</ul>
</main></body></html>"""


def text_report(rows, date, route, jump_s, fixed_times, target_hm=None, compare=False):
    day = [r for r in rows if r["date"] == date and r["route"] == route]
    win = sorted([r for r in day if r["kind"] == "window"], key=lambda r: r["min"])
    live = sorted([r for r in day if r["kind"] == "live"], key=lambda r: r["min"])
    if not win:
        raise SystemExit(f"No 'window' measurements for {date} ({route}).")

    weekday = day[0]["weekday"]
    dur = [r["duration_s"] for r in win]
    best = min(win, key=lambda r: r["duration_s"])
    worst = max(win, key=lambda r: r["duration_s"])
    last = win[-1]
    vs_hist = st.mean(r["duration_s"] - r["historic_s"] for r in win)

    L = []
    L.append(f"COMMUTE REPORT  {date} ({weekday})  {route}")
    L.append(f"Window: {win[0]['time']}-{win[-1]['time']}  ({len(win)} measurements, {len(live)} one-off)")
    L.append("-" * 64)
    L.append(f"Average           : {mm(st.mean(dur))}")
    L.append(f"Best departure    : {best['time']}  {mm(best['duration_s'])}")
    L.append(f"Worst departure   : {worst['time']}  {mm(worst['duration_s'])}")
    L.append(f"Latest measurement: {last['time']}  {mm(last['duration_s'])}")
    L.append(f"Traffic delay     : avg. {mm(st.mean(r['traffic_delay_s'] for r in win))}"
             f"  (free flow {mm(st.median(r['static_s'] for r in win))})")
    L.append(f"Versus historic   : {vs_hist:+.0f} s (+ = slower than expected)")

    if compare:
        baseline, base_days = weekday_baseline(rows, route, weekday, date)
        overlap = [r["duration_s"] - baseline[r["min"]] for r in win if r["min"] in baseline]
        if overlap:
            L.append(f"Vs. {base_days} past {weekday}s : {st.mean(overlap):+.0f} s (personal baseline)")

    if target_hm:
        res = calc_latest_departure(win, target_hm)
        if res:
            dep_t, arr_t, d_s = res
            L.append(f"Target {target_hm}      : leave by {dep_t} (arrives ~{arr_t}, {mm(d_s)})")
        else:
            L.append(f"Target {target_hm}      : NOT ACHIEVABLE in recorded window")

    L.append("")
    L.append("Fixed departure times (difference from the best):")
    any_fixed = False
    for t in fixed_times:
        hit = next((r for r in win if r["min"] == hm_to_min(t)), None)
        if hit:
            any_fixed = True
            L.append(f"  {t}  {mm(hit['duration_s'])}  (+{hit['duration_s'] - best['duration_s']} s)")
    if not any_fixed:
        L.append("  no measurements")

    L.append("")
    L.append(f"Sudden changes (>= {jump_s} s/min):")
    ev = find_events(win, jump_s)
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
        notes.append(f"{len(odd)} measurements have a distance different from {dist_mode} m (route may have changed)")
    if len(win) < 20:
        notes.append(f"only {len(win)} measurements in the window, results are of limited reliability")
    if notes:
        L.append("")
        L.append("Data quality:")
        L += [f"  - {n}" for n in notes]
    return "\n".join(L)


def multi_day_summary(rows, route, jump_s, fixed_times, target_hm=None, last_n=None):
    """Prints a detailed weekday-by-weekday breakdown across all days or the last N days."""
    route_rows = [r for r in rows if r["route"] == route and r["kind"] == "window"]
    all_dates = sorted({r["date"] for r in route_rows})
    dates = all_dates[-last_n:] if last_n else all_dates
    sub = [r for r in route_rows if r["date"] in dates]

    L = []
    L.append(f"WEEKDAY BREAKDOWN  ({dates[0]} .. {dates[-1]}, {len(dates)} days)  {route}")
    L.append("=" * 84)

    fixed_hdr = "  ".join(f"{t:>7}" for t in fixed_times)
    target_hdr = f"  {'Leave@' + target_hm:>12}" if target_hm else ""
    L.append(f"{'Day':<9} {'Avg':>8} {'Best':>13} {'1st Spike':>10}  {fixed_hdr}{target_hdr}")
    L.append("-" * 84)

    for wd in WEEKDAYS:
        prof = weekday_profile(sub, wd, jump_s, fixed_times, target_hm)
        if not prof:
            continue
        day_lbl = f"{wd} ({prof['days_count']}d)"
        best_lbl = f"{prof['best_t']} ({prof['best_s']/60:.1f}m)"
        fixed_vals = "  ".join(
            f"{prof['fixed'][t]/60:>6.1f}m" if prof['fixed'][t] is not None else f"{'-':>7}"
            for t in fixed_times
        )
        target_val = f"  {prof['target_dep']:>12}" if target_hm else ""
        L.append(f"{day_lbl:<9} {mm(prof['avg_s']):>8} {best_lbl:>13} {prof['spike_t']:>10}  {fixed_vals}{target_val}")

    L.append("-" * 84)
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="Generate daily & weekday-aware commute reports.")
    ap.add_argument("--csv", help="default: <script folder>/logs/commute_log.csv")
    ap.add_argument("--date", help="YYYY-MM-DD (default: the latest day in the CSV)")
    ap.add_argument("--route", default="home->work", help="route filter (default: home->work)")
    ap.add_argument("--jump", type=int, default=50, help="sudden change threshold in seconds (default: 50)")
    ap.add_argument("--fixed", nargs="+", default=["07:30", "07:45", "08:00"],
                    help="space-separated departure times to compare (default: 07:30 07:45 08:00)")
    ap.add_argument("--target", help="target arrival time HH:MM to calculate latest departure")
    ap.add_argument("--compare", action="store_true",
                    help="compare selected day against your historical average for that same weekday")
    ap.add_argument("--summary", nargs="?", const=True, type=int, metavar="DAYS",
                    help="show weekday-by-weekday breakdown (all days, or last N days)")
    ap.add_argument("--html", nargs="?", const=True, metavar="FILE",
                    help="write an HTML report (without path: logs/commute_report_<date>.html)")
    ap.add_argument("--no-open", action="store_true", help="do not open the generated HTML in browser")
    a = ap.parse_args()

    logs = Path(__file__).resolve().parent / "logs"
    csv_path = Path(a.csv) if a.csv else logs / "commute_log.csv"
    if not csv_path.exists():
        raise SystemExit(f"CSV not found: {csv_path}")
    rows = load(csv_path)

    route_rows = [r for r in rows if r["route"] == a.route]
    if not route_rows:
        raise SystemExit(f"No rows found for route: {a.route}")

    date = a.date or max(r["date"] for r in route_rows)
    print(text_report(rows, date, a.route, a.jump, a.fixed, a.target, a.compare))

    summary_n = None
    if a.summary:
        summary_n = 0 if a.summary is True else a.summary
        print("\n" + multi_day_summary(rows, a.route, a.jump, a.fixed, a.target, summary_n))

    if a.html:
        out = logs / f"commute_report_{date}.html" if a.html is True else Path(a.html)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            build(rows, date, a.route, a.jump, a.fixed, a.target, a.compare, summary_n),
            encoding="utf-8"
        )
        print(f"\nHTML written: {out}")
        if not a.no_open:
            webbrowser.open(out.resolve().as_uri())


if __name__ == "__main__":
    main()