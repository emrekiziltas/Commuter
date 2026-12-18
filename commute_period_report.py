#!/usr/bin/env python3
"""Weekly / monthly commute report: reads commute_log.csv and summarises it per week or per month.

Usage:
    python commute_period_report.py                         # weekly, all weeks
    python commute_period_report.py --period month          # monthly
    python commute_period_report.py --period week --last 4 --target 08:30 --daily
    python commute_period_report.py --period month --html --target 08:30

Notes:
  * Headline averages use a fixed "comparison window" (default 07:40-08:05) so that days
    that were only sampled for part of the morning are comparable with fully sampled days.
  * "Leave for TARGET" is computed from the period's average curve (typical) and from the
    85th-percentile curve (safe: late only about 1 day in 7).
"""
import argparse
import csv
import datetime as dt
import html
import math
import statistics as st
import webbrowser
from collections import Counter, defaultdict
from pathlib import Path


# ---------------------------------------------------------------- helpers
def mm(s):
    return f"{s / 60:.1f} min"


def min_to_hm(m):
    m = int(round(m))
    return f"{(m // 60) % 24:02d}:{m % 60:02d}"


def hm_to_min(t):
    h, m = t.split(":")[:2]
    return int(h) * 60 + int(m)


def pct(vals, p):
    """Simple percentile (nearest-rank with interpolation)."""
    v = sorted(vals)
    if len(v) == 1:
        return float(v[0])
    k = (len(v) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def load(path):
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k in ("duration_s", "static_s", "traffic_delay_s",
                  "historic_s", "live_s", "distance_m"):
            r[k] = int(r[k])
        r["min"] = hm_to_min(r["time"])
        r["d"] = dt.date.fromisoformat(r["date"])
    return rows


def find_events(win, jump_s):
    ev = []
    for a, b in zip(win, win[1:]):
        d = b["duration_s"] - a["duration_s"]
        if abs(d) >= jump_s:
            ev.append((b["time"], a["duration_s"], b["duration_s"], d))
    return ev


def latest_departure(curve, target_hm):
    """curve: list of (minute_of_day, duration_s). Latest departure that still arrives on time."""
    tmin = hm_to_min(target_hm)
    ok = [(m, d) for m, d in curve if m + d / 60.0 <= tmin]
    if not ok:
        return None
    m, d = max(ok, key=lambda x: x[0])
    return min_to_hm(m), min_to_hm(m + d / 60.0), d


# ---------------------------------------------------------------- periods
def period_key(d, period):
    if period == "week":
        iso = d.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"
    return f"{d.year}-{d.month:02d}"


def period_label(dates, period):
    first, last = min(dates), max(dates)
    if period == "week":
        return f"{first:%d %b} - {last:%d %b}"
    return f"{first:%B %Y}"


def day_stats(day_rows, cmp_from, cmp_to, jump_s):
    day_rows = sorted(day_rows, key=lambda r: r["min"])
    cmp_rows = [r for r in day_rows if cmp_from <= r["min"] <= cmp_to] or day_rows
    peak = max(day_rows, key=lambda r: r["duration_s"])
    best = min(day_rows, key=lambda r: r["duration_s"])
    spikes = [e for e in find_events(day_rows, jump_s) if e[3] > 0]
    return {
        "date": day_rows[0]["date"],
        "weekday": day_rows[0]["weekday"],
        "n": len(day_rows),
        "avg_s": st.mean(r["duration_s"] for r in cmp_rows),
        "delay_s": st.mean(r["traffic_delay_s"] for r in cmp_rows),
        "static_s": st.mean(r["static_s"] for r in cmp_rows),
        "best_t": best["time"], "best_s": best["duration_s"],
        "peak_t": peak["time"], "peak_s": peak["duration_s"],
        "spike_t": spikes[0][0] if spikes else "-",
        "first": day_rows[0]["time"], "last": day_rows[-1]["time"],
    }


def summarize(key, rows, a, primary_dist):
    win = [r for r in rows if r["kind"] == "window"]
    live = [r for r in rows if r["kind"] == "live"]
    cmp_from, cmp_to = hm_to_min(a.cmp_from), hm_to_min(a.cmp_to)
    cmp_rows = [r for r in win if cmp_from <= r["min"] <= cmp_to] or win

    by_date = defaultdict(list)
    for r in win:
        by_date[r["date"]].append(r)
    days = [day_stats(v, cmp_from, cmp_to, a.jump) for _, v in sorted(by_date.items())]
    n_days = len(days)

    # per-minute curves (only minutes seen on at least half of the days)
    by_min = defaultdict(list)
    for r in win:
        by_min[r["min"]].append(r["duration_s"])
    need = max(1, math.ceil(n_days / 2))
    minutes = sorted(m for m, v in by_min.items() if len(v) >= need)
    avg_curve = [(m, st.mean(by_min[m])) for m in minutes]
    p85_curve = [(m, pct(by_min[m], 0.85)) for m in minutes]
    best = min(avg_curve, key=lambda x: x[1])
    worst = max(avg_curve, key=lambda x: x[1])

    fixed = {}
    for t in a.fixed:
        v = by_min.get(hm_to_min(t))
        fixed[t] = st.mean(v) if v else None

    spikes = [hm_to_min(d["spike_t"]) for d in days if d["spike_t"] != "-"]
    alt = [r for r in win if r["distance_m"] != primary_dist]

    out = {
        "key": key,
        "label": period_label([r["d"] for r in rows], a.period),
        "days": days,
        "n_days": n_days,
        "n_win": len(win),
        "avg_s": st.mean(r["duration_s"] for r in cmp_rows),
        "delay_s": st.mean(r["traffic_delay_s"] for r in cmp_rows),
        "static_s": st.mean(r["static_s"] for r in cmp_rows),
        "vs_hist": st.mean(r["duration_s"] - r["historic_s"] for r in cmp_rows),
        "best": best, "worst": worst,
        "spike_t": min_to_hm(st.mean(spikes)) if spikes else "-",
        "spike_days": f"{len(spikes)}/{n_days}",
        "fixed": fixed,
        "worst_day": max(days, key=lambda d: d["avg_s"]),
        "best_day": min(days, key=lambda d: d["avg_s"]),
        "alt_share": len(alt) / len(win) if win else 0,
        "alt_ids": Counter(r["route_id"] for r in alt).most_common(3),
        "n_live": len(live),
        "target_avg": None, "target_p85": None,
    }
    if a.target:
        out["target_avg"] = latest_departure(avg_curve, a.target)
        out["target_p85"] = latest_departure(p85_curve, a.target)
    return out


def fmt_target(res):
    if res is None:
        return "missed"
    dep, arr, d = res
    return dep


# ---------------------------------------------------------------- text report
def text_report(ps, a):
    kind = "WEEKLY" if a.period == "week" else "MONTHLY"
    L = [f"{kind} COMMUTE REPORT  {a.route}   (comparison window {a.cmp_from}-{a.cmp_to})",
         "=" * 100]
    fixed_hdr = " ".join(f"{t:>6}" for t in a.fixed)
    tgt_hdr = f" {'Leave@' + a.target + ' (avg/safe)':>24}" if a.target else ""
    L.append(f"{'Period':<9} {'Dates':<17} {'Days':>4} {'Avg':>8} {'Delay':>8} {'Delta':>8} "
             f"{'Best':>12} {'1st spike':>9}  {fixed_hdr}{tgt_hdr}")
    L.append("-" * 100)
    prev = None
    for p in ps:
        delta = f"{(p['avg_s'] - prev['avg_s']):+.0f}s" if prev else "-"
        best = f"{min_to_hm(p['best'][0])} ({p['best'][1]/60:.1f}m)"
        fx = " ".join(f"{p['fixed'][t]/60:>5.1f}m" if p["fixed"][t] else f"{'-':>6}" for t in a.fixed)
        tg = ""
        if a.target:
            tg = f" {fmt_target(p['target_avg']) + ' / ' + fmt_target(p['target_p85']):>24}"
        L.append(f"{p['key']:<9} {p['label']:<17} {p['n_days']:>4} {mm(p['avg_s']):>8} "
                 f"{mm(p['delay_s']):>8} {delta:>8} {best:>12} {p['spike_t']:>9}  {fx}{tg}")
        prev = p
    L.append("-" * 100)
    L.append("Delta = change of the average duration vs the previous period.  "
             "safe = 85th percentile curve.")

    for p in ps:
        L.append("")
        L.append(f"{p['key']}  {p['label']}  ({p['n_days']} days, {p['n_win']} window measurements)")
        L.append(f"  Worst day : {p['worst_day']['date']} {p['worst_day']['weekday']}  "
                 f"avg {mm(p['worst_day']['avg_s'])}, peak {mm(p['worst_day']['peak_s'])} at {p['worst_day']['peak_t']}")
        L.append(f"  Best day  : {p['best_day']['date']} {p['best_day']['weekday']}  "
                 f"avg {mm(p['best_day']['avg_s'])}")
        L.append(f"  Worst departure (avg curve): {min_to_hm(p['worst'][0])} ({mm(p['worst'][1])}); "
                 f"spike seen on {p['spike_days']} days")
        L.append(f"  Versus historic: {p['vs_hist']:+.0f} s (+ = slower than expected)")
        if p["alt_share"] > 0.02:
            ids = ", ".join(f"{i} x{n}" for i, n in p["alt_ids"])
            L.append(f"  Alternative route used for {p['alt_share']*100:.0f}% of measurements ({ids})")
        if a.daily:
            L.append(f"  {'Date':<11}{'Day':<4}{'Rows':>5}{'Avg':>9}{'Delay':>9}{'1st spike':>10}{'Peak':>16}")
            for d in p["days"]:
                L.append(f"  {d['date']:<11}{d['weekday']:<4}{d['n']:>5}{mm(d['avg_s']):>9}"
                         f"{mm(d['delay_s']):>9}{d['spike_t']:>10}"
                         f"{d['peak_t'] + ' (' + format(d['peak_s']/60, '.1f') + 'm)':>16}")
    return "\n".join(L)


# ---------------------------------------------------------------- HTML
def svg_trend(ps):
    W, H, L, R, T, B = 760, 280, 48, 12, 14, 44
    n = len(ps)
    ymax = (math.ceil(max(p["avg_s"] for p in ps) / 60) + 1) * 60
    slot = (W - L - R) / n
    bw = min(70, slot * 0.6)
    Y = lambda v: T + (1 - v / ymax) * (H - T - B)
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Average commute per period">']
    v = 0
    while v <= ymax:
        out.append(f'<line x1="{L}" x2="{W-R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="grid"/>')
        out.append(f'<text x="{L-8}" y="{Y(v)+4:.1f}" class="tick" text-anchor="end">{v//60}</text>')
        v += 300 if ymax > 1800 else 60
    for i, p in enumerate(ps):
        cx = L + slot * (i + 0.5)
        free = p["avg_s"] - p["delay_s"]
        out.append(f'<rect x="{cx-bw/2:.1f}" y="{Y(free):.1f}" width="{bw:.1f}" '
                   f'height="{Y(0)-Y(free):.1f}" class="b-free"/>')
        out.append(f'<rect x="{cx-bw/2:.1f}" y="{Y(p["avg_s"]):.1f}" width="{bw:.1f}" '
                   f'height="{Y(free)-Y(p["avg_s"]):.1f}" class="b-delay"/>')
        out.append(f'<text x="{cx:.1f}" y="{Y(p["avg_s"])-5:.1f}" class="val" text-anchor="middle">'
                   f'{p["avg_s"]/60:.1f}</text>')
        out.append(f'<text x="{cx:.1f}" y="{H-B+16}" class="tick" text-anchor="middle">{html.escape(p["key"])}</text>')
        out.append(f'<text x="{cx:.1f}" y="{H-B+30}" class="tick" text-anchor="middle">{p["n_days"]}d</text>')
    out.append("</svg>")
    return "\n".join(out)


def html_report(ps, a):
    e = html.escape
    kind = "Weekly" if a.period == "week" else "Monthly"
    last = ps[-1]
    prev = ps[-2] if len(ps) > 1 else None

    cards = [f'<div class="card"><span>Latest: {e(last["key"])}</span><b>{mm(last["avg_s"])}</b>'
             f'<span>{last["n_days"]} days</span></div>']
    if prev:
        d = last["avg_s"] - prev["avg_s"]
        cls = "bad" if d > 15 else ("good" if d < -15 else "")
        cards.append(f'<div class="card"><span>vs {e(prev["key"])}</span><b class="{cls}">{d:+.0f} s</b>'
                     f'<span>average duration</span></div>')
    cards.append(f'<div class="card"><span>Avg traffic delay</span><b>{mm(last["delay_s"])}</b>'
                 f'<span>free flow {mm(last["static_s"])}</span></div>')
    cards.append(f'<div class="card"><span>Typical 1st spike</span><b>{e(last["spike_t"])}</b>'
                 f'<span>seen on {last["spike_days"]} days</span></div>')
    if a.target:
        cards.append(f'<div class="card"><span>Leave for {e(a.target)}</span>'
                     f'<b class="good">{fmt_target(last["target_avg"])}</b>'
                     f'<span>safe: {fmt_target(last["target_p85"])}</span></div>')

    fixed_th = "".join(f"<th>{e(t)}</th>" for t in a.fixed)
    tgt_th = f"<th>Leave for {e(a.target)} (avg / safe)</th>" if a.target else ""
    trs, prev_p = [], None
    for p in ps:
        delta = "-"
        if prev_p:
            d = p["avg_s"] - prev_p["avg_s"]
            delta = f'<span class="{"bad" if d > 15 else ("good" if d < -15 else "")}">{d:+.0f} s</span>'
        fx = "".join(f"<td>{mm(p['fixed'][t]) if p['fixed'][t] else '-'}</td>" for t in a.fixed)
        tg = (f"<td><b>{fmt_target(p['target_avg'])}</b> / {fmt_target(p['target_p85'])}</td>"
              if a.target else "")
        trs.append(f"<tr><td><b>{e(p['key'])}</b><br><small>{e(p['label'])}</small></td>"
                   f"<td>{p['n_days']}</td><td>{mm(p['avg_s'])}</td><td>{mm(p['delay_s'])}</td>"
                   f"<td>{delta}</td><td>{min_to_hm(p['best'][0])} ({mm(p['best'][1])})</td>"
                   f"<td>{e(p['spike_t'])}</td>{fx}{tg}</tr>")
        prev_p = p

    details = []
    for p in reversed(ps):
        drows = "".join(
            f"<tr><td>{d['date']}</td><td>{d['weekday']}</td><td>{d['n']}</td><td>{mm(d['avg_s'])}</td>"
            f"<td>{mm(d['delay_s'])}</td><td>{d['spike_t']}</td>"
            f"<td>{d['peak_t']} ({mm(d['peak_s'])})</td></tr>" for d in p["days"])
        note = ""
        if p["alt_share"] > 0.02:
            ids = ", ".join(f"{e(i)} x{n}" for i, n in p["alt_ids"])
            note = (f"<p class='sub'>Alternative route used for {p['alt_share']*100:.0f}% of measurements "
                    f"({ids}).</p>")
        details.append(
            f"<details><summary><b>{e(p['key'])}</b> &middot; {e(p['label'])} &middot; "
            f"{p['n_days']} days &middot; avg {mm(p['avg_s'])}</summary>{note}"
            f"<table><tr><th>Date</th><th>Day</th><th>Rows</th><th>Avg</th><th>Delay</th>"
            f"<th>1st spike</th><th>Peak</th></tr>{drows}</table></details>")

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{kind} commute report</title>
<style>
:root{{--bg:#fafaf8;--fg:#1c1c1a;--mut:#6b6b66;--card:#fff;--line:#e4e4df;
--free:#9bb8e8;--delay:#2a6fdb;--good:#1d7a4a;--bad:#c0392b}}
@media (prefers-color-scheme:dark){{:root{{--bg:#161614;--fg:#ecece8;--mut:#9a9a94;
--card:#1f1f1c;--line:#34342f;--free:#3b5a8c;--delay:#6aa3ff;--good:#4cc38a;--bad:#ff7a6b}}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}}
main{{max-width:940px;margin:0 auto;padding:24px 16px 48px}}
h1{{font-size:22px;margin:0}} h2{{font-size:16px;margin:28px 0 8px}}
.sub{{color:var(--mut);margin:2px 0 12px}} small{{color:var(--mut)}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}}
.card b{{display:block;font-size:22px}} .card span{{color:var(--mut);font-size:13px}}
.wrap{{overflow-x:auto}}
table{{width:100%;border-collapse:collapse;background:var(--card);
border:1px solid var(--line);border-radius:10px;overflow:hidden;font-size:14px}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);white-space:nowrap}}
th{{color:var(--mut);font-weight:500;font-size:12px}} tr:last-child td{{border-bottom:0}}
.good{{color:var(--good)}} .bad{{color:var(--bad)}}
svg{{width:100%;height:auto;background:var(--card);border:1px solid var(--line);border-radius:10px}}
.grid{{stroke:var(--line)}} .tick{{fill:var(--mut);font-size:11px}} .val{{fill:var(--fg);font-size:12px}}
.b-free{{fill:var(--free)}} .b-delay{{fill:var(--delay)}}
.legend{{display:flex;gap:16px;color:var(--mut);font-size:13px;margin:6px 0}}
details{{margin:8px 0}} summary{{cursor:pointer;padding:6px 0}}
</style></head><body><main>
<h1>{kind} commute report</h1>
<p class="sub">{e(a.route)} &middot; {len(ps)} {a.period}s &middot; comparison window {e(a.cmp_from)}&ndash;{e(a.cmp_to)}</p>
<div class="cards">{''.join(cards)}</div>

<h2>Average duration per {a.period} (minutes)</h2>
{svg_trend(ps)}
<div class="legend"><span style="color:var(--free)">&#9632; free flow</span>
<span style="color:var(--delay)">&#9632; traffic delay</span></div>

<h2>Summary</h2>
<div class="wrap"><table>
<tr><th>Period</th><th>Days</th><th>Avg</th><th>Delay</th><th>Change</th><th>Best</th><th>1st spike</th>{fixed_th}{tgt_th}</tr>
{''.join(trs)}
</table></div>
<p class="sub"><small>Change = vs previous {a.period}. "Safe" departure uses the 85th-percentile curve.</small></p>

<h2>Daily detail</h2>
{''.join(details)}
</main></body></html>"""


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Weekly / monthly commute report.")
    ap.add_argument("--csv", help="default: <script folder>/logs/commute_log.csv")
    ap.add_argument("--period", choices=("week", "month"), default="week")
    ap.add_argument("--last", type=int, help="only the last N periods")
    ap.add_argument("--route", default="home->work")
    ap.add_argument("--jump", type=int, default=50, help="sudden change threshold in s (default 50)")
    ap.add_argument("--fixed", nargs="+", default=["07:30", "07:45", "08:00"])
    ap.add_argument("--target", help="target arrival HH:MM")
    ap.add_argument("--from", dest="cmp_from", default="07:40", help="comparison window start")
    ap.add_argument("--to", dest="cmp_to", default="08:05", help="comparison window end")
    ap.add_argument("--daily", action="store_true", help="print per-day rows in the text report")
    ap.add_argument("--html", nargs="?", const=True, metavar="FILE")
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()

    logs = Path(__file__).resolve().parent / "logs"
    path = Path(a.csv) if a.csv else logs / "commute_log.csv"
    if not path.exists():
        raise SystemExit(f"CSV not found: {path}")
    rows = [r for r in load(path) if r["route"] == a.route]
    if not rows:
        raise SystemExit(f"No rows found for route: {a.route}")
    if not any(r["kind"] == "window" for r in rows):
        raise SystemExit("No 'window' measurements found.")

    win_rows = [r for r in rows if r["kind"] == "window"]
    primary_dist = Counter(r["distance_m"] for r in win_rows).most_common(1)[0][0]

    groups = defaultdict(list)
    for r in rows:
        groups[period_key(r["d"], a.period)].append(r)
    keys = sorted(k for k, v in groups.items() if any(r["kind"] == "window" for r in v))
    if a.last:
        keys = keys[-a.last:]
    ps = [summarize(k, groups[k], a, primary_dist) for k in keys]

    print(text_report(ps, a))

    if a.html:
        out = (logs / f"commute_{a.period}ly_report.html") if a.html is True else Path(a.html)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html_report(ps, a), encoding="utf-8")
        print(f"\nHTML written: {out}")
        if not a.no_open:
            webbrowser.open(out.resolve().as_uri())


if __name__ == "__main__":
    main()