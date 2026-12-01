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
        "target": 650,
        "good": 800,
    },
    {
        "label": "Ho Chi Minh City",
        "dest_airports": [[Airport.SGN, 0]],
        "target": 650,
        "good": 800,
    },
    {
        "label": "Nha Trang",
        "dest_airports": [[Airport.CXR, 0]],
        "target": 650,
        "good": 800,
    },
    {
        "label": "Mexico City",
        "dest_airports": [[Airport.MEX, 0]],
        "target": 230,
        "good": 300,
    },
]

# 7-day trip windows after Feb 2027
DATE_WINDOWS = [
    ("2027-03-15", "2027-03-22"),
    ("2027-04-12", "2027-04-19"),
    ("2027-05-10", "2027-05-17"),
    ("2027-09-13", "2027-09-20"),
    ("2027-10-11", "2027-10-18"),
]

PASSENGERS = 2
DEFAULT_INTERVAL = 180  # 3 minutes
CHASE_CPP = 0.015       # Chase Sapphire Reserve: 1.5 cents per point

LOG_FILE = Path(__file__).parent / "prices.json"
BEST_FILE = Path(__file__).parent / "best_prices.json"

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

        results.append({
            "price": f.price,
            "origin": origin_code,
            "stops": f.stops,
            "duration_min": f.duration,
            "airlines": ", ".join(airlines),
        })
    return results


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# DISPLAY
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def print_header(check_num: int, ts: datetime):
    print(f"\n{W}{'━' * 78}")
    print(f"  ✈  TRAVEL TUESDAY MONITOR  │  Check #{check_num}  │  {ts.strftime('%I:%M:%S %p %Z')}")
    print(f"{'━' * 78}{X}")
    print(f"  {'Dest':<17s} {'Dates':<24s} {'Price':>9s} {'From':>5s} {'Stops':>5s}  "
          f"{'Airlines':<24s} {'Chase Pts':>10s}  {'Status'}")
    print(f"  {'─' * 17} {'─' * 24} {'─' * 9} {'─' * 5} {'─' * 5}  {'─' * 24} {'─' * 10}  {'─' * 12}")


def format_row(route_label, dates_str, flight, route, prev_best) -> tuple[float, str]:
    """Return (price, formatted_line) for sorting."""
    p = flight["price"]
    pts = chase_pts(p)
    origin = flight["origin"]
    stops = f"{flight['stops']}stop" if flight["stops"] != 1 else "1stop"
    air = flight["airlines"][:24]
    target = route["target"]
    good = route["good"]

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

    line = (f"  {route_label:<17s} {dates_str:<24s} {W}${p:>7,.0f}{X} {origin:>5s} {stops:>5s}  "
            f"{air:<24s} {C}{pts:>9,}{X}  {status}{chg}")
    return (p, line)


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
                        price_val, line = format_row(route["label"], dates_str, best, route, prev_best.get(key))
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
                            if was and best["price"] < was:
                                alert("New All-Time Low!",
                                      f"{route['label']}: ${best['price']:,.0f} "
                                      f"(was ${was:,.0f}) from {best['origin']}")

                        # Alerts — text + desktop notification
                        if best["price"] <= route["target"]:
                            alert("BUY NOW - $650 TARGET HIT!",
                                  f"{route['label']}: ${best['price']:,.0f} for 2 pax RT from {best['origin']} — {dates_str}")
                        elif best["price"] <= route["good"]:
                            alert("GOOD DEAL - Under $800!",
                                  f"{route['label']}: ${best['price']:,.0f} for 2 pax RT from {best['origin']} — {dates_str}")

                        check_results.append({
                            "route": route["label"], "dates": dates_str,
                            "price": best["price"], "origin": best["origin"],
                            "stops": best["stops"], "airlines": best["airlines"],
                            "chase_pts": chase_pts(best["price"]),
                            "num_options": len(flights),
                        })
                    else:
                        display_rows.append((999998, f"  {Y}  {route['label']:<17s} {dates_str:<24s} no flights found{X}"))
                        check_results.append({
                            "route": route["label"], "dates": dates_str, "price": None,
                        })

                    # Small delay between API calls
                    time.sleep(random.uniform(1, 3))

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
