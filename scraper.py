#!/usr/bin/env python3 -I
"""
Travel Tuesday Flight Price Monitor
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Queries Google Flights via the fli library every 3 minutes.
Routes: LAX/ONT/SNA → Tokyo, HCMC, Nha Trang
7-day round trips, 2 passengers.

No browser needed — uses reverse-engineered Google Flights API.

Usage:
  .venv/bin/python3 -I scraper.py                        # check every 3 min
  .venv/bin/python3 -I scraper.py --interval 60           # every 60 seconds
  .venv/bin/python3 -I scraper.py --dates 2027-03-15      # only one departure date
  .venv/bin/python3 -I scraper.py --once                  # single check then exit
"""

import argparse
import json
import os
import subprocess
import sys
import time
import random
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from fli.search import SearchFlights
from fli.models import (
    Airport,
    PassengerInfo,
    SeatType,
    SortBy,
    FlightSearchFilters,
    FlightSegment,
)

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# CONFIGURATION
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

ORIGINS = [
    [Airport.LAX, 0],
    [Airport.ONT, 0],
    [Airport.SNA, 0],
]

ROUTES = [
    {
        "label": "Tokyo",
        "dest_airports": [[Airport.NRT, 0], [Airport.HND, 0]],
        "target": 1200,   # ≤$600/pp
        "good": 1600,     # ≤$800/pp
    },
    {
        "label": "Ho Chi Minh City",
        "dest_airports": [[Airport.SGN, 0]],
        "target": 1200,   # ≤$600/pp
        "good": 1300,     # ≤$650/pp
    },
    {
        "label": "Nha Trang",
        "dest_airports": [[Airport.CXR, 0]],
        "target": 1200,   # ≤$600/pp
        "good": 1600,     # ≤$800/pp
    },
    {
        "label": "Seoul",
        "dest_airports": [[Airport.ICN, 0]],
        "target": 1200,   # ≤$600/pp
        "good": 1600,     # ≤$800/pp
    },
    {
        "label": "Mexico City",
        "dest_airports": [[Airport.MEX, 0]],
        "target": 400,    # ≤$200/pp
        "good": 500,      # ≤$250/pp
    },
]

# Blackout dates — DO NOT search flights overlapping these
# Feb 26 – Mar 3, 2027 (user blocked)
# May 12 – May 23, 2027 (user booked)

# 7-day trip windows (avoiding blackouts)
DATE_WINDOWS_7D = [
    ("2027-03-15", "2027-03-22"),
    ("2027-03-22", "2027-03-29"),
    ("2027-04-05", "2027-04-12"),
    ("2027-04-12", "2027-04-19"),
    ("2027-04-26", "2027-05-03"),
    ("2027-05-03", "2027-05-10"),   # ends before 5/12
    ("2027-05-24", "2027-05-31"),   # starts after 5/23
    ("2027-06-01", "2027-06-08"),
    ("2027-09-13", "2027-09-20"),
    ("2027-10-11", "2027-10-18"),
]

# 4-5 day trip windows (avoiding blackouts)
DATE_WINDOWS_SHORT = [
    ("2027-03-15", "2027-03-19"),
    ("2027-03-22", "2027-03-26"),
    ("2027-04-05", "2027-04-09"),
    ("2027-04-12", "2027-04-16"),
    ("2027-04-26", "2027-04-30"),
    ("2027-05-03", "2027-05-07"),   # ends before 5/12
    ("2027-05-24", "2027-05-28"),   # starts after 5/23
    ("2027-09-13", "2027-09-17"),
    ("2027-10-11", "2027-10-15"),
]

DATE_WINDOWS = DATE_WINDOWS_7D + DATE_WINDOWS_SHORT

# Solo trip routes (1 person) — December + dates around blackouts
SOLO_ROUTES = [
    {
        "label": "Tokyo",
        "dest_airports": [[Airport.NRT, 0], [Airport.HND, 0]],
        "alert_under": 700,
        "code": "TYO",
    },
    {
        "label": "Ho Chi Minh City",
        "dest_airports": [[Airport.SGN, 0]],
        "alert_under": 600,
        "code": "SGN",
    },
    {
        "label": "Nha Trang",
        "dest_airports": [[Airport.CXR, 0]],
        "alert_under": 600,
        "code": "CXR",
    },
    {
        "label": "Da Nang",
        "dest_airports": [[Airport.DAD, 0]],
        "alert_under": 600,
        "code": "DAD",
    },
    {
        "label": "Mexico City",
        "dest_airports": [[Airport.MEX, 0]],
        "alert_under": 350,
        "code": "MEX",
    },
]

# December 2026 dates
DEC_DATES = [
    ("2026-12-06", "2026-12-13"),
    ("2026-12-06", "2026-12-10"),
    ("2026-12-08", "2026-12-15"),
    ("2026-12-13", "2026-12-20"),
    ("2026-12-13", "2026-12-17"),
    ("2026-12-15", "2026-12-22"),
    ("2026-12-20", "2026-12-27"),
    ("2026-12-26", "2027-01-02"),
    ("2026-12-26", "2026-12-30"),
]

# Solo dates around blackouts (avoiding Feb 26-Mar 3 and May 12-23)
SOLO_EXTRA_DATES = [
    ("2027-03-15", "2027-03-22"),
    ("2027-03-15", "2027-03-19"),
    ("2027-03-22", "2027-03-29"),
    ("2027-04-05", "2027-04-12"),
    ("2027-04-12", "2027-04-19"),
    ("2027-04-12", "2027-04-16"),
    ("2027-04-26", "2027-05-03"),
    ("2027-05-03", "2027-05-10"),
    ("2027-05-03", "2027-05-07"),
    ("2027-05-24", "2027-05-31"),
    ("2027-05-24", "2027-05-28"),
    ("2027-06-01", "2027-06-08"),
    ("2027-09-13", "2027-09-20"),
    ("2027-10-11", "2027-10-18"),
]

SOLO_ALL_DATES = DEC_DATES + SOLO_EXTRA_DATES

PASSENGERS = 2
DEFAULT_INTERVAL = 180  # 3 minutes
CHASE_CPP = 0.015       # Chase Sapphire Reserve: 1.5 cents per point

# The fli API returns base fares without taxes/fees.
# Real booking prices (Kayak/Google) are ~1.58x higher.
PRICE_CORRECTION = 1.577

LOG_FILE = Path(__file__).parent / "prices.json"
BEST_FILE = Path(__file__).parent / "best_prices.json"
DOCS_DIR = Path(__file__).parent / "docs"
HTML_FILE = DOCS_DIR / "index.html"

# Weather quality by month (1=best, 2=good, 3=avoid)
# Used for smart ranking: a cheap flight in a bad month ranks below
# a slightly pricier one in a great month.
WEATHER = {
    "Tokyo": {
        3: (1, "Cherry blossoms"),  4: (1, "Spring, mild"),
        5: (1, "Warm, clear"),     10: (1, "Fall foliage"),
        11: (2, "Cool, crisp"),     9: (2, "Warm, some rain"),
        6: (3, "Rainy season"),     7: (3, "Hot & humid"),
        8: (3, "Hot & typhoons"),  12: (3, "Cold, peak prices"),
        1: (3, "Cold"),             2: (3, "Cold"),
    },
    "Ho Chi Minh City": {
        12: (1, "Dry, warm"),       1: (1, "Dry, warm"),
        2: (1, "Dry, warm"),        3: (1, "Dry, hot"),
        4: (1, "Dry, hot"),        11: (2, "Transition, some rain"),
        5: (2, "Getting humid"),   10: (2, "Rainy tapering off"),
        6: (3, "Monsoon"),          7: (3, "Monsoon"),
        8: (3, "Monsoon"),          9: (3, "Peak monsoon"),
    },
    "Nha Trang": {
        3: (1, "Warm, dry, beach"), 4: (1, "Beach season"),
        5: (1, "Beach season"),     6: (1, "Hot, dry"),
        7: (1, "Beach season"),     8: (1, "Beach season"),
        2: (2, "Warm, some rain"),  9: (2, "Warm, some rain"),
        10: (2, "Transition"),     11: (3, "Rainy season"),
        12: (3, "Rainy, storms"),   1: (3, "Rainy, cool"),
    },
    "Seoul": {
        3: (1, "Cherry blossoms"),  4: (1, "Spring, mild"),
        5: (1, "Warm, pleasant"),  10: (1, "Fall foliage"),
        11: (2, "Cool, crisp"),     9: (2, "Warm, some rain"),
        6: (3, "Monsoon starts"),   7: (3, "Hot, monsoon"),
        8: (3, "Hot, humid"),      12: (3, "Cold, dry"),
        1: (3, "Cold, freezing"),   2: (3, "Cold"),
    },
    "Mexico City": {
        3: (1, "Warm, dry"),        4: (1, "Warm, dry"),
        5: (1, "Warm, dry"),       11: (2, "Cool, dry"),
        2: (2, "Mild, dry"),       10: (2, "End of rainy"),
        12: (2, "Cool, festive"),   1: (2, "Cool, dry"),
        6: (3, "Rainy season"),     7: (3, "Rainy season"),
        8: (3, "Rainy season"),     9: (3, "Rainy, wettest"),
    },
}


def get_weather(dest: str, date_str: str) -> tuple[int, str]:
    """Return (score 1-3, description) for a destination+month."""
    try:
        month = int(date_str.split("-")[1])
    except (IndexError, ValueError):
        return (2, "")
    return WEATHER.get(dest, {}).get(month, (2, ""))


def weather_rank_score(price: float, weather_score: int) -> float:
    """Adjust price for ranking: bad weather gets penalized so good-weather
    flights rank higher when prices are close."""
    multipliers = {1: 1.0, 2: 1.08, 3: 1.20}
    return price * multipliers.get(weather_score, 1.08)


DEST_CODES = {
    "Tokyo": "TYO",
    "Ho Chi Minh City": "SGN",
    "Nha Trang": "CXR",
    "Seoul": "ICN",
    "Mexico City": "MEX",
}

# Manual check links for the HTML page — sites worth checking by hand
MANUAL_CHECK_LINKS = [
    {"name": "ZIPAIR Flash Sales", "url": "https://www.zipair.net/en", "note": "LAX→Tokyo nonstop, can drop to $169 one-way"},
    {"name": "VietJet", "url": "https://www.vietjetair.com", "note": "SGN→CXR domestic $25-40"},
    {"name": "VivaAerobus", "url": "https://www.vivaaerobus.com/en", "note": "LAX→MEX deals"},
    {"name": "Going.com", "url": "https://www.going.com", "note": "Real-time deal alerts & error fares"},
    {"name": "Secret Flying", "url": "https://www.secretflying.com/posts/tag/los-angeles/", "note": "Error fares from LAX"},
    {"name": "The Points Guy", "url": "https://thepointsguy.com/deals/", "note": "Curated flight deals"},
    {"name": "Chase Travel Portal", "url": "https://ultimate.chase.com", "note": "Exclusive Travel Tuesday pricing + transfer bonuses"},
]

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# TERMINAL COLORS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

R = "\033[91m"   # red
G = "\033[92m"   # green
Y = "\033[93m"   # yellow
B = "\033[94m"   # blue
C = "\033[96m"   # cyan
W = "\033[1m"    # bold
D = "\033[2m"    # dim
X = "\033[0m"    # reset


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# HELPERS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def alert(title: str, msg: str):
    """macOS desktop notification with sound."""
    try:
        subprocess.run(
            ["osascript", "-e",
             f'display notification "{msg.replace(chr(34), chr(39))}" '
             f'with title "{title.replace(chr(34), chr(39))}" sound name "Glass"'],
            check=False, capture_output=True, timeout=5,
        )
    except Exception:
        pass


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except Exception:
        return {}


def save_json(path: Path, data: dict):
    path.write_text(json.dumps(data, indent=2, default=str))


def chase_pts(price: float) -> int:
    return round(price / CHASE_CPP)


def origin_name(airport_name: str) -> str:
    """Shorten 'Los Angeles International Airport' → 'LAX' etc."""
    mapping = {
        "Los Angeles International Airport": "LAX",
        "Ontario International Airport": "ONT",
        "John Wayne Airport": "SNA",
    }
    return mapping.get(airport_name, airport_name[:20])


GITHUB_PAGES_URL = "https://anthean.github.io/travel-tuesday-scraper/"


def push_html():
    """Commit and push the deals page to GitHub for Pages."""
    try:
        repo_dir = Path(__file__).parent
        subprocess.run(["git", "add", "docs/index.html"], cwd=repo_dir, capture_output=True, timeout=10)
        subprocess.run(
            ["git", "commit", "-m", f"Update deals {datetime.now().strftime('%I:%M %p')}"],
            cwd=repo_dir, capture_output=True, timeout=10,
        )
        subprocess.run(["git", "push"], cwd=repo_dir, capture_output=True, timeout=30)
    except Exception:
        pass


def write_html(check_results: list[dict], session_best: dict, check_num: int, ts: datetime, solo_results: list[dict] = None):
    """Write a live deals HTML page with clickable booking links."""
    rows_html = ""
    sorted_results = sorted(
        [r for r in check_results if r.get("price")],
        key=lambda r: weather_rank_score(r["price"], r.get("weather_score", 2)),
    )

    for i, r in enumerate(sorted_results, 1):
        price = r["price"]
        dest = r["route"]
        dates = r["dates"]
        origin = r.get("origin", "LAX")
        stops = r.get("stops", "?")
        airlines = r.get("airlines", "—")
        pts = chase_pts(price)
        dest_code = DEST_CODES.get(dest, "")

        # Parse dates for booking links
        dep_date = dates.split(" → ")[0].strip() if " → " in dates else ""
        ret_date = dates.split(" → ")[1].strip() if " → " in dates else ""

        kayak_url = f"https://www.kayak.com/flights/{origin}-{dest_code}/{dep_date}/{ret_date}/2adults?sort=price_a"
        google_url = f"https://www.google.com/travel/flights?q=Flights+from+{origin}+to+{dest_code}+on+{dep_date}+through+{ret_date}+2+adults"

        # Find target/good for this route
        target = 650
        good = 800
        for rt in ROUTES:
            if rt["label"] == dest:
                target = rt["target"]
                good = rt["good"]
                break

        if price <= target:
            badge = '<span class="badge buy">BUY NOW</span>'
            row_class = "buy-row"
        elif price <= good:
            badge = '<span class="badge good">GOOD</span>'
            row_class = "good-row"
        else:
            pct = ((price - target) / target) * 100
            badge = f'<span class="badge over">+{pct:.0f}%</span>'
            row_class = ""

        rows_html += f"""<tr class="{row_class}">
  <td class="rank">{i}</td>
  <td class="price">${price:,.0f}</td>
  <td>{dest}</td>
  <td>{dates}</td>
  <td>{origin}</td>
  <td>{stops}</td>
  <td class="airlines">{airlines}</td>
  <td class="pts">{pts:,}</td>
  <td>{badge}</td>
  <td class="links"><a href="{kayak_url}" target="_blank">Kayak</a> <a href="{google_url}" target="_blank">Google</a></td>
</tr>\n"""

    # Session best summary
    best_html = ""
    for rt in ROUTES:
        rkey = rt["label"]
        if rkey in session_best:
            sb = session_best[rkey]
            pts = chase_pts(sb["price"])
            best_html += f'<div class="best-card"><div class="best-dest">{rkey}</div><div class="best-price">${sb["price"]:,.0f}</div><div class="best-detail">{pts:,} pts · {sb["origin"]} · {sb["airlines"][:30]}</div><div class="best-dates">{sb["dates"]}</div></div>\n'

    # Group results by country and trip length
    japan_7d = []
    japan_short = []
    korea_all = []
    vietnam_all = []
    mexico_all = []
    for r in sorted_results:
        dest = r["route"]
        days = r.get("trip_days", 7)
        if dest == "Tokyo":
            if days >= 6:
                japan_7d.append(r)
            else:
                japan_short.append(r)
        elif dest == "Seoul":
            korea_all.append(r)
        elif dest in ("Ho Chi Minh City", "Nha Trang"):
            vietnam_all.append(r)
        elif dest == "Mexico City":
            mexico_all.append(r)

    # Build table HTML for a country group
    def build_table(results_list, group_idx):
        if not results_list:
            return '<p style="color:var(--muted);padding:1rem;">No results yet — waiting for next scan.</p>'
        # Sort this group by weather-adjusted ranking
        results_list = sorted(results_list, key=lambda r: weather_rank_score(r["price"], r.get("weather_score", 2)))
        tbl = '<div style="overflow-x:auto"><table><thead><tr><th>#</th><th>Price (2 pax)</th><th>Per Person</th><th>City</th><th>Dates</th><th>Season</th><th>From</th><th>Stops</th><th>Airlines</th><th>Chase Pts</th><th>Status</th><th>Book Now</th></tr></thead><tbody>'
        for i, r in enumerate(results_list, 1):
            price = r["price"]
            pp = price / 2
            dest = r["route"]
            dates = r["dates"]
            origin = r.get("origin", "LAX")
            stops = r.get("stops", "?")
            airlines = r.get("airlines", "—")
            pts = chase_pts(price)
            dest_code = DEST_CODES.get(dest, "")
            dep_date = dates.split(" → ")[0].strip() if " → " in dates else ""
            ret_date = dates.split(" → ")[1].strip() if " → " in dates else ""
            kayak_url = f"https://www.kayak.com/flights/{origin}-{dest_code}/{dep_date}/{ret_date}/2adults?sort=price_a"
            google_url = f"https://www.google.com/travel/flights?q=Flights+from+{origin}+to+{dest_code}+on+{dep_date}+through+{ret_date}+2+adults"
            target = 650
            good = 800
            for rt in ROUTES:
                if rt["label"] == dest:
                    target = rt["target"]
                    good = rt["good"]
                    break
            if price <= target:
                price_badge = '<span class="badge buy">BUY NOW</span>'
                row_class = "buy-row"
            elif price <= good:
                price_badge = '<span class="badge good">GOOD DEAL</span>'
                row_class = "good-row"
            else:
                pct = ((price - target) / target) * 100
                price_badge = f'<span class="badge over">+{pct:.0f}%</span>'
                row_class = ""
            # Weather badge
            ws = r.get("weather_score", 2)
            wd = r.get("weather_desc", "")
            if ws == 1:
                weather_html = f'<span class="badge buy" title="{wd}">Best</span> <span style="font-size:0.68rem;color:var(--muted)">{wd}</span>'
            elif ws == 2:
                weather_html = f'<span class="badge good" title="{wd}">OK</span> <span style="font-size:0.68rem;color:var(--muted)">{wd}</span>'
            else:
                weather_html = f'<span class="badge" style="background:var(--red);color:var(--bg);border:1px solid var(--red)" title="{wd}">Avoid</span> <span style="font-size:0.68rem;color:var(--muted)">{wd}</span>'
            tbl += f'<tr class="{row_class}"><td class="rank">{i}</td><td class="price">${price:,.0f}</td><td class="pp">${pp:,.0f}</td><td>{dest}</td><td>{dates}</td><td style="min-width:120px">{weather_html}</td><td>{origin}</td><td>{stops}</td><td class="airlines">{airlines}</td><td class="pts">{pts:,}</td><td>{price_badge}</td><td class="links"><a href="{kayak_url}" target="_blank">Kayak</a> <a href="{google_url}" target="_blank">Google</a></td></tr>\n'
        tbl += '</tbody></table></div>'
        return tbl

    japan_7d_table = build_table(japan_7d, 0)
    japan_short_table = build_table(japan_short, 1)
    korea_table = build_table(korea_all, 2)
    vietnam_table = build_table(vietnam_all, 3)
    mexico_table = build_table(mexico_all, 4)

    # Solo tab — build a separate table for 1-person results
    solo_sorted = sorted(
        [r for r in (solo_results or []) if r.get("price")],
        key=lambda r: weather_rank_score(r["price"], r.get("weather_score", 2)),
    )

    def build_solo_table(results_list):
        if not results_list:
            return '<p style="color:var(--muted);padding:1rem;">No solo results yet — waiting for next scan.</p>'
        results_list = sorted(results_list, key=lambda r: weather_rank_score(r["price"], r.get("weather_score", 2)))
        tbl = '<div style="overflow-x:auto"><table><thead><tr><th>#</th><th>Price (1 pax)</th><th>City</th><th>Dates</th><th>Season</th><th>From</th><th>Stops</th><th>Airlines</th><th>Chase Pts</th><th>Book Now</th></tr></thead><tbody>'
        for i, r in enumerate(results_list, 1):
            price = r["price"]
            dest = r["route"]
            dates = r["dates"]
            origin = r.get("origin", "LAX")
            stops = r.get("stops", "?")
            airlines = r.get("airlines", "—")
            pts = chase_pts(price)
            code = r.get("code", DEST_CODES.get(dest, ""))
            dep_date = dates.split(" → ")[0].strip() if " → " in dates else ""
            ret_date = dates.split(" → ")[1].strip() if " → " in dates else ""
            kayak_url = f"https://www.kayak.com/flights/{origin}-{code}/{dep_date}/{ret_date}/1adults?sort=price_a"
            google_url = f"https://www.google.com/travel/flights?q=Flights+from+{origin}+to+{code}+on+{dep_date}+through+{ret_date}+1+adult"
            ws = r.get("weather_score", 2)
            wd = r.get("weather_desc", "")
            if ws == 1:
                weather_html = f'<span class="badge buy">Best</span> <span style="font-size:0.68rem;color:var(--muted)">{wd}</span>'
            elif ws == 2:
                weather_html = f'<span class="badge good">OK</span> <span style="font-size:0.68rem;color:var(--muted)">{wd}</span>'
            else:
                weather_html = f'<span class="badge" style="background:var(--red);color:var(--bg);border:1px solid var(--red)">Avoid</span> <span style="font-size:0.68rem;color:var(--muted)">{wd}</span>'
            row_class = "buy-row" if price <= 500 else ("good-row" if price <= 700 else "")
            tbl += f'<tr class="{row_class}"><td class="rank">{i}</td><td class="price">${price:,.0f}</td><td>{dest}</td><td>{dates}</td><td style="min-width:120px">{weather_html}</td><td>{origin}</td><td>{stops}</td><td class="airlines">{airlines}</td><td class="pts">{pts:,}</td><td class="links"><a href="{kayak_url}" target="_blank">Kayak</a> <a href="{google_url}" target="_blank">Google</a></td></tr>\n'
        tbl += '</tbody></table></div>'
        return tbl

    solo_table_html = build_solo_table(solo_sorted)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Travel Tuesday Live Deals</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Space+Mono:wght@400;700&display=swap">
<style>
  :root {{ --bg:#fafaf8; --fg:#1a1a1a; --muted:#6b6b6b; --surface:#fff; --alt:#f0efeb; --border:#e2e0db; --green:#2d7a4f; --green-bg:#edf7f1; --yellow:#b8860b; --yellow-bg:#fdf6e3; --red:#c44b2b; --accent:#c44b2b; --chase:#004977; --chase-bg:#e8f1f8; }}
  @media(prefers-color-scheme:dark) {{ :root {{ --bg:#141413; --fg:#e8e7e3; --muted:#9a9890; --surface:#1e1e1c; --alt:#252523; --border:#333330; --green:#5ec48a; --green-bg:#1a2b22; --yellow:#d4a62a; --yellow-bg:#2a2510; --red:#e06b4f; --accent:#e06b4f; --chase:#5ba8d9; --chase-bg:#1a2530; }} }}
  *{{ box-sizing:border-box; }} body {{ font-family:'DM Sans',system-ui,sans-serif; background:var(--bg); color:var(--fg); margin:0; padding:1rem; line-height:1.5; }}
  .wrap {{ max-width:1150px; margin:0 auto; }}
  h1 {{ font-family:'Space Mono',monospace; font-size:1.25rem; margin:0 0 0.2rem; }}
  .sub {{ color:var(--muted); font-size:0.82rem; margin-bottom:1rem; }}
  .best-row {{ display:flex; gap:0.6rem; flex-wrap:wrap; margin-bottom:1.25rem; }}
  .best-card {{ background:var(--surface); border:1px solid var(--border); border-radius:8px; padding:0.6rem 0.8rem; min-width:160px; flex:1; }}
  .best-dest {{ font-size:0.7rem; color:var(--muted); text-transform:uppercase; letter-spacing:0.05em; font-weight:600; }}
  .best-price {{ font-family:'Space Mono',monospace; font-size:1.3rem; font-weight:700; color:var(--green); }}
  .best-detail {{ font-size:0.72rem; color:var(--chase); }}
  .best-dates {{ font-size:0.68rem; color:var(--muted); }}
  .tabs {{ display:flex; gap:0; border-bottom:2px solid var(--border); margin-bottom:1rem; }}
  .tab {{ font-family:'Space Mono',monospace; font-size:0.8rem; padding:0.55rem 1.1rem; background:none; border:none; color:var(--muted); cursor:pointer; border-bottom:2px solid transparent; margin-bottom:-2px; letter-spacing:0.02em; transition:all 0.15s; }}
  .tab:hover {{ color:var(--fg); }}
  .tab.active {{ color:var(--accent); border-bottom-color:var(--accent); font-weight:700; }}
  .tab-content {{ display:none; }} .tab-content.active {{ display:block; }}
  .tab .count {{ font-size:0.7rem; background:var(--alt); border-radius:8px; padding:0.1rem 0.4rem; margin-left:0.3rem; }}
  table {{ width:100%; border-collapse:collapse; font-size:0.8rem; }}
  th {{ text-align:left; padding:0.35rem 0.45rem; border-bottom:2px solid var(--border); font-size:0.68rem; text-transform:uppercase; letter-spacing:0.04em; color:var(--muted); font-weight:600; position:sticky; top:0; background:var(--bg); }}
  td {{ padding:0.4rem 0.45rem; border-bottom:1px solid var(--border); }}
  tr:hover {{ background:var(--surface); }}
  .buy-row {{ background:var(--green-bg); }} .good-row {{ background:var(--yellow-bg); }}
  .rank {{ color:var(--muted); font-weight:600; width:2rem; }}
  .price {{ font-family:'Space Mono',monospace; font-weight:700; font-size:0.9rem; }}
  .pp {{ font-family:'Space Mono',monospace; font-size:0.78rem; color:var(--muted); }}
  .pts {{ font-family:'Space Mono',monospace; color:var(--chase); font-size:0.75rem; }}
  .airlines {{ max-width:180px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
  .badge {{ font-size:0.65rem; font-weight:700; padding:0.12rem 0.35rem; border-radius:4px; white-space:nowrap; }}
  .badge.buy {{ background:var(--green-bg); color:var(--green); border:1px solid var(--green); }}
  .badge.good {{ background:var(--yellow-bg); color:var(--yellow); border:1px solid var(--yellow); }}
  .badge.over {{ color:var(--muted); }}
  .links {{ white-space:nowrap; }}
  .links a {{ color:var(--accent); text-decoration:none; font-size:0.75rem; padding:0.18rem 0.4rem; border:1px solid var(--accent); border-radius:4px; margin-right:0.2rem; display:inline-block; }}
  .links a:hover {{ background:var(--accent); color:var(--bg); }}
  .footer {{ margin-top:1.5rem; color:var(--muted); font-size:0.7rem; border-top:1px solid var(--border); padding-top:0.5rem; }}
  .update-bar {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:0.75rem; flex-wrap:wrap; gap:0.5rem; }}
  .last-update {{ font-family:'Space Mono',monospace; font-size:0.75rem; color:var(--muted); }}
  @media(max-width:800px) {{ table {{ font-size:0.72rem; }} .airlines {{ max-width:100px; }} .links a {{ font-size:0.68rem; padding:0.12rem 0.3rem; }} }}
</style>
</head>
<body>
<div class="wrap">
  <h1>Travel Tuesday Live Deals</h1>
  <div class="sub">2 passengers · 7-day round trips · Departing from LAX / ONT / SNA</div>

  <div class="update-bar">
    <span class="last-update">Check #{check_num} · Updated {ts.strftime('%I:%M:%S %p PST')} · Next scan in ~3 min</span>
  </div>

  <div class="best-row">{best_html}</div>

  <div class="tabs">
    <button class="tab active" onclick="showTab('japan')">Japan <span class="count">{len(japan_7d) + len(japan_short)}</span></button>
    <button class="tab" onclick="showTab('korea')">Korea <span class="count">{len(korea_all)}</span></button>
    <button class="tab" onclick="showTab('vietnam')">Vietnam <span class="count">{len(vietnam_all)}</span></button>
    <button class="tab" onclick="showTab('mexico')">Mexico <span class="count">{len(mexico_all)}</span></button>
    <button class="tab" onclick="showTab('all')">All 2pax <span class="count">{len(sorted_results)}</span></button>
    <button class="tab" onclick="showTab('solo')" style="border-left:2px solid var(--border);margin-left:0.5rem;padding-left:1.1rem;">Solo (1 pax) <span class="count">{len(solo_sorted)}</span></button>
  </div>

  <div class="tab-content active" id="tab-japan">
    <h3 style="font-family:'Space Mono',monospace;font-size:0.85rem;margin:0 0 0.5rem;">7-Day Trips</h3>
    {japan_7d_table}
    <h3 style="font-family:'Space Mono',monospace;font-size:0.85rem;margin:1.25rem 0 0.5rem;">4-5 Day Trips</h3>
    {japan_short_table}
  </div>
  <div class="tab-content" id="tab-korea">{korea_table}</div>
  <div class="tab-content" id="tab-vietnam">{vietnam_table}</div>
  <div class="tab-content" id="tab-mexico">{mexico_table}</div>
  <div class="tab-content" id="tab-all">{build_table(sorted_results, 5)}</div>
  <div class="tab-content" id="tab-solo">{solo_table_html}</div>

  <h3 style="font-family:'Space Mono',monospace;font-size:0.85rem;margin:1.5rem 0 0.5rem;">Check These Manually (deals the scraper can't catch)</h3>
  <div style="display:flex;flex-wrap:wrap;gap:0.5rem;margin-bottom:1.5rem;">
    {"".join(f'<a href="{l["url"]}" target="_blank" style="display:block;background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:0.5rem 0.75rem;text-decoration:none;color:var(--fg);min-width:200px;flex:1;"><div style="font-weight:700;font-size:0.82rem;">{l["name"]}</div><div style="font-size:0.72rem;color:var(--muted);">{l["note"]}</div></a>' for l in MANUAL_CHECK_LINKS)}
  </div>

  <div style="display:flex;flex-wrap:wrap;gap:0.5rem;margin-bottom:1.5rem;">
    <span style="font-size:0.75rem;color:var(--muted);font-weight:600;width:100%;">Google Flights (already scraped — click to see full results):</span>
    {"".join(f'<a href="https://www.google.com/travel/flights?q=Flights+from+LAX+to+{code}+on+2027-03-15+through+2027-03-22+2+adults" target="_blank" style="font-size:0.78rem;color:var(--accent);padding:0.2rem 0.5rem;border:1px solid var(--accent);border-radius:4px;text-decoration:none;">LAX → {name}</a>' for name, code in DEST_CODES.items())}
  </div>

  <div class="footer">
    Prices from Google Flights for 2 passengers round-trip. Chase Sapphire Reserve points at 1.5&cent;/pt.<br>
    Targets: Japan &amp; Vietnam: &le;$650 BUY NOW / &le;$800 GOOD · Mexico: &le;$230 BUY NOW / &le;$300 GOOD<br>
    Page auto-refreshes. Scraper runs every 3 minutes. <a href="https://github.com/anthean/travel-tuesday-scraper" target="_blank" style="color:var(--accent)">GitHub repo</a>
  </div>
</div>
<script>
function showTab(id) {{
  document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  document.getElementById('tab-'+id).classList.add('active');
  event.target.closest('.tab').classList.add('active');
}}
setTimeout(() => location.reload(), 200000);
</script>
</body>
</html>"""
    DOCS_DIR.mkdir(exist_ok=True)
    HTML_FILE.write_text(html)
    push_html()


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SEARCH ENGINE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def search_route(searcher: SearchFlights, route: dict, depart: str, ret: str) -> list[dict]:
    """Search Google Flights for a route. Returns list of flight dicts."""
    filters = FlightSearchFilters(
        passenger_info=PassengerInfo(adults=PASSENGERS),
        flight_segments=[
            FlightSegment(
                departure_airport=ORIGINS,
                arrival_airport=route["dest_airports"],
                travel_date=depart,
            ),
            FlightSegment(
                departure_airport=route["dest_airports"],
                arrival_airport=ORIGINS,
                travel_date=ret,
            ),
        ],
        seat_type=SeatType.ECONOMY,
        sort_by=SortBy.CHEAPEST,
    )

    flights = searcher.search(filters)
    results = []
    for f in flights:
        dep_airport = f.legs[0].departure_airport
        dep_name = dep_airport.value if hasattr(dep_airport, "value") else str(dep_airport)
        origin_code = origin_name(dep_name)

        airlines = []
        seen = set()
        for leg in f.legs:
            name = leg.airline.value
            if name not in seen:
                airlines.append(name)
                seen.add(name)

        if f.price is None:
            continue
        results.append({
            "price": round(f.price * PRICE_CORRECTION),
            "origin": origin_code,
            "stops": f.stops,
            "duration_min": f.duration,
            "airlines": ", ".join(airlines),
        })
    # Filter out unrealistic flights over 24 hours
    results = [r for r in results if r["duration_min"] <= 1440]
    return results


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# DISPLAY
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def print_header(check_num: int, ts: datetime):
    print(f"\n{W}{'━' * 78}")
    print(f"  ✈  TRAVEL TUESDAY MONITOR  │  Check #{check_num}  │  {ts.strftime('%I:%M:%S %p %Z')}")
    print(f"{'━' * 78}{X}")
    print(f"  {'Dest':<17s} {'Dates':<24s} {'Price':>9s} {'/ PP':>7s} {'From':>5s} {'Stops':>5s}  "
          f"{'Airlines':<22s} {'Season':<16s} {'Chase Pts':>10s}  {'Status'}")
    print(f"  {'─' * 17} {'─' * 24} {'─' * 9} {'─' * 7} {'─' * 5} {'─' * 5}  {'─' * 22} {'─' * 16} {'─' * 10}  {'─' * 12}")


def format_row(route_label, dates_str, flight, route, prev_best, depart_date: str) -> tuple[float, str]:
    """Return (weather_adjusted_price, formatted_line) for sorting."""
    p = flight["price"]
    pp = p / 2
    pts = chase_pts(p)
    origin = flight["origin"]
    stops = f"{flight['stops']}stop" if flight["stops"] != 1 else "1stop"
    air = flight["airlines"][:22]
    target = route["target"]
    good = route["good"]

    w_score, w_desc = get_weather(route_label, depart_date)
    w_labels = {1: f"{G}Best{X}", 2: f"{Y}OK{X}", 3: f"{R}Avoid{X}"}
    w_tag = f"{w_labels.get(w_score, '?')} {D}{w_desc[:10]}{X}"

    chg = ""
    if prev_best is not None:
        diff = p - prev_best
        if diff < 0:
            chg = f" {G}↓${abs(diff):,.0f}{X}"
        elif diff > 0:
            chg = f" {R}↑${diff:,.0f}{X}"

    if p <= target:
        status = f"{G}{W}🎯 BUY NOW!{X}"
    elif p <= good:
        status = f"{Y}{W}✓ GOOD{X}"
    else:
        over = ((p - target) / target) * 100
        status = f"{D}+{over:.0f}%{X}"

    line = (f"  {route_label:<17s} {dates_str:<24s} {W}${p:>7,.0f}{X} {D}${pp:>5,.0f}{X} {origin:>5s} {stops:>5s}  "
            f"{air:<22s} {w_tag:<27s} {C}{pts:>9,}{X}  {status}{chg}")
    rank_price = weather_rank_score(p, w_score)
    return (rank_price, line)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# MAIN
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def run(args):
    print(f"\n{W}{C}✈  Travel Tuesday Flight Price Monitor{X}")
    print(f"   Source: Google Flights (via fli — no browser needed)")
    print(f"   Origins: LAX, ONT (Ontario), SNA (John Wayne)")
    print(f"   Destinations: {', '.join(r['label'] for r in ROUTES)}")
    print(f"   Passengers: {PASSENGERS}  │  Trip: 7 days  │  Interval: {args.interval}s")
    print(f"   Chase Sapphire Reserve: {CHASE_CPP * 100:.1f}¢/pt")
    print(f"   Targets: ≤${ROUTES[0]['target']:,} BUY NOW  |  ≤${ROUTES[0]['good']:,} GOOD  (2 pax RT)")
    print(f"   Log: {LOG_FILE}")
    print(f"   Live deals page: {HTML_FILE}")

    dates = DATE_WINDOWS
    if args.dates:
        dates = [(d, r) for d, r in DATE_WINDOWS if d == args.dates]
        if not dates:
            print(f"{R}No matching date window for {args.dates}{X}")
            sys.exit(1)
        print(f"   Filtered to: {dates[0][0]} → {dates[0][1]}")

    searcher = SearchFlights()
    check_num = 0
    session_best: dict[str, dict] = {}
    all_time_best = load_json(BEST_FILE)
    prev_best: dict[str, float] = {}

    try:
        while True:
            check_num += 1
            ts = datetime.now()
            print_header(check_num, ts)

            check_results = []
            display_rows = []  # (price, formatted_line) for sorting

            for route in ROUTES:
                for depart, ret in dates:
                    dates_str = f"{depart} → {ret}"
                    key = f"{route['label']}|{dates_str}"

                    try:
                        flights = search_route(searcher, route, depart, ret)
                    except Exception as e:
                        display_rows.append((999999, f"  {R}⚠ {route['label']:<17s} {dates_str:<24s} Error: {e}{X}"))
                        check_results.append({
                            "route": route["label"], "dates": dates_str,
                            "price": None, "error": str(e),
                        })
                        continue

                    if flights:
                        best = flights[0]  # already sorted cheapest
                        price_val, line = format_row(route["label"], dates_str, best, route, prev_best.get(key), depart)
                        display_rows.append((price_val, line))

                        prev_best[key] = best["price"]

                        # Session best
                        rkey = route["label"]
                        if rkey not in session_best or best["price"] < session_best[rkey]["price"]:
                            session_best[rkey] = {
                                "price": best["price"], "dates": dates_str,
                                "origin": best["origin"], "airlines": best["airlines"],
                                "time": ts.isoformat(),
                            }

                        # All-time best
                        if rkey not in all_time_best or best["price"] < all_time_best[rkey].get("price", 999999):
                            was = all_time_best.get(rkey, {}).get("price")
                            all_time_best[rkey] = {
                                "price": best["price"], "dates": dates_str,
                                "origin": best["origin"], "airlines": best["airlines"],
                                "time": ts.isoformat(),
                            }
                            save_json(BEST_FILE, all_time_best)
                            # No alert here — only alert on specific thresholds below

                        # Alerts — ONLY for these specific thresholds, nothing else
                        is_tokyo = route["label"] == "Tokyo"
                        is_vietnam = route["label"] in ("Ho Chi Minh City", "Nha Trang")
                        is_mexico = route["label"] == "Mexico City"

                        if is_tokyo and best["price"] <= 1400 and depart > "2027-03-22":
                            alert(f"TOKYO DEAL: ${best['price']:,.0f} total!",
                                  f"${best['price']/2:,.0f}/pp · {best['airlines'][:25]} · {dates_str}")
                        elif is_vietnam and best["price"] <= 1100:
                            # Under $1,100 total for 2 pax
                            alert(f"VIETNAM DEAL: ${best['price']:,.0f} total!",
                                  f"{route['label']}: ${best['price']/2:,.0f}/pp from {best['origin']} — {dates_str}")

                        from datetime import date as date_type
                        d1 = date_type.fromisoformat(depart)
                        d2 = date_type.fromisoformat(ret)
                        trip_days = (d2 - d1).days
                        w_score, w_desc = get_weather(route["label"], depart)

                        check_results.append({
                            "route": route["label"], "dates": dates_str,
                            "price": best["price"], "origin": best["origin"],
                            "stops": best["stops"], "airlines": best["airlines"],
                            "chase_pts": chase_pts(best["price"]),
                            "num_options": len(flights),
                            "trip_days": trip_days,
                            "weather_score": w_score,
                            "weather_desc": w_desc,
                        })
                    else:
                        display_rows.append((999998, f"  {Y}  {route['label']:<17s} {dates_str:<24s} no flights found{X}"))
                        check_results.append({
                            "route": route["label"], "dates": dates_str, "price": None,
                        })

                    # Small delay between API calls
                    time.sleep(random.uniform(1, 3))

            # Solo searches (1 person) — December + dates around blackouts
            solo_results = []
            for route in SOLO_ROUTES:
                for depart, ret in SOLO_ALL_DATES:
                    dates_str = f"{depart} → {ret}"
                    try:
                        solo_filters = FlightSearchFilters(
                            passenger_info=PassengerInfo(adults=1),
                            flight_segments=[
                                FlightSegment(
                                    departure_airport=ORIGINS,
                                    arrival_airport=route["dest_airports"],
                                    travel_date=depart,
                                ),
                                FlightSegment(
                                    departure_airport=route["dest_airports"],
                                    arrival_airport=ORIGINS,
                                    travel_date=ret,
                                ),
                            ],
                            seat_type=SeatType.ECONOMY,
                            sort_by=SortBy.CHEAPEST,
                        )
                        solo_flights = searcher.search(solo_filters)
                        for sf in solo_flights:
                            if sf.price is None or sf.duration is None or sf.duration > 1440:
                                continue
                            real_price = round(sf.price * PRICE_CORRECTION)
                            dep_ap = sf.legs[0].departure_airport
                            dep_name = dep_ap.value if hasattr(dep_ap, "value") else str(dep_ap)
                            orig = origin_name(dep_name)
                            air = ", ".join(dict.fromkeys(leg.airline.value for leg in sf.legs))
                            from datetime import date as date_type
                            d1 = date_type.fromisoformat(depart)
                            d2 = date_type.fromisoformat(ret)
                            trip_days = (d2 - d1).days
                            w_score, w_desc = get_weather(route["label"], depart)

                            solo_results.append({
                                "route": route["label"],
                                "dates": dates_str,
                                "price": real_price,
                                "origin": orig,
                                "stops": sf.stops,
                                "airlines": air,
                                "chase_pts": chase_pts(real_price),
                                "trip_days": trip_days,
                                "weather_score": w_score,
                                "weather_desc": w_desc,
                                "code": route.get("code", ""),
                            })

                            if real_price <= route["alert_under"]:
                                alert(f"SOLO DEAL: {route['label']} ${real_price}!",
                                      f"1 person RT · {air} · {orig} · {dates_str}")
                            break
                    except Exception:
                        pass
                    time.sleep(random.uniform(1, 2))

            # Sort all rows cheapest first and print
            display_rows.sort(key=lambda x: x[0])
            for _, line in display_rows:
                print(line)

            # Save log
            log = load_json(LOG_FILE)
            if "checks" not in log:
                log["checks"] = []
            log["checks"].append({"timestamp": ts.isoformat(), "results": check_results})
            save_json(LOG_FILE, log)

            # Write live HTML dashboard
            write_html(check_results, session_best, check_num, ts, solo_results)

            # Session summary
            print(f"\n  {W}── Session Best (across all checks) ──{X}")
            for route in ROUTES:
                rkey = route["label"]
                if rkey in session_best:
                    sb = session_best[rkey]
                    pts = chase_pts(sb["price"])
                    at = all_time_best.get(rkey, {}).get("price")
                    at_str = ""
                    if at and sb["price"] <= at:
                        at_str = f"  {G}★ ALL-TIME LOW{X}"
                    print(f"    {rkey:<20s}  {W}${sb['price']:>7,.0f}{X}  │  "
                          f"{C}{pts:>8,} pts{X}  │  from {sb['origin']}  │  "
                          f"{sb['airlines'][:30]}{at_str}")
                else:
                    print(f"    {rkey:<20s}  {D}no data{X}")

            if args.once:
                print(f"\n  {D}Single check complete. Exiting.{X}")
                break

            next_ts = ts + timedelta(seconds=args.interval)
            print(f"\n  {D}Next check at {next_ts.strftime('%I:%M:%S %p')} "
                  f"(Ctrl+C to stop){X}")
            time.sleep(args.interval + random.uniform(-10, 10))

    except KeyboardInterrupt:
        print(f"\n\n{W}Stopped.{X} {check_num} checks logged to {LOG_FILE}")
        print(f"All-time bests in {BEST_FILE}")


def main():
    parser = argparse.ArgumentParser(description="Travel Tuesday Flight Price Monitor")
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL,
                        help=f"Seconds between checks (default: {DEFAULT_INTERVAL})")
    parser.add_argument("--dates", type=str, default=None,
                        help="Only check one departure date (e.g., 2027-03-15)")
    parser.add_argument("--once", action="store_true",
                        help="Run a single check and exit")
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
