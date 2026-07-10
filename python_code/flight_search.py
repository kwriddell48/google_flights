import argparse
import json
import os
import sys
from pathlib import Path
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

try:
    from colorama import Fore, Style
except ImportError:

    class _Fallback:
        """Returns an empty string for any colour/style attribute."""
        def __getattr__(self, _name: str) -> str:
            return ""

    Fore = _Fallback()   # type: ignore[assignment]
    Style = _Fallback()  # type: ignore[assignment]

from dotenv import load_dotenv
from serpapi import GoogleSearch

# ── Display ───────────────────────────────────────────────────────────────────
MAX_RESULTS            = 20
MIN_CONNECTION_MINUTES = 90   # minimum layover between legs
MAX_CONNECTION_MINUTES = 480  # ignore layovers of 8 hours or longer

emph  = Fore.RED  + Style.BRIGHT
blue  = Fore.BLUE + Style.BRIGHT
reset = Style.RESET_ALL
bold  = Style.BRIGHT

# ── Shared query defaults ─────────────────────────────────────────────────────
_EXCLUDE_AIRLINES = "CX,F9"
_CURRENCY         = "USD"
_HL               = "en"
_TRAVEL_CLASS     = 3   # 1-Economy 2-Premium economy 3-Business 4-First
_ADULTS           = 2
_SORT_BY          = 2   # 1-Top 2-Price 3-Departure 4-Arrival 5-Duration 6-Emissions
JSON_OUTPUT_DIR = Path(__file__).resolve().parent.parent / "json_output"


# ── API ───────────────────────────────────────────────────────────────────────

def require_api_key() -> str:
    load_dotenv()
    api_key = os.getenv("SERPAPI_API_KEY")
    if not api_key:
        print("Missing SERPAPI_API_KEY. Set it in your environment or .env file.",
              file=sys.stderr)
        sys.exit(1)
    return api_key


def fetch_flights(api_key: str, params: Dict[str, Any]) -> Dict[str, Any]:
    response = GoogleSearch({**params, "api_key": api_key}).get_dict()
    error = response.get("error") or response.get("error_message")
    if error:
        print("API error response:", json.dumps(response))
        raise RuntimeError(f"API request failed: {error}")
    return response


# ── Query builder ─────────────────────────────────────────────────────────────

def build_query(
    name: str,
    departure_id: str,
    arrival_id: str,
    outbound_date: str,
    outbound_times: str,
    max_price: int,
    stops: int,
    travel_class: int = _TRAVEL_CLASS,
) -> Dict[str, Any]:
    return {
        "name": name,
        "params": {
            "engine":           "google_flights",
            "no_cache":         "true",
            "exclude_airlines": _EXCLUDE_AIRLINES,
            "currency":         _CURRENCY,
            "hl":               _HL,
            "travel_class":     travel_class,
            "adults":           _ADULTS,
            "sort_by":          _SORT_BY,
            "stops":            stops,
            "max_price":        max_price,
            "deep_search":      True,
            "show_hidden":      True,
            "type":             2,   # one-way
            "departure_id":     departure_id,
            "arrival_id":       arrival_id,
            "outbound_date":    outbound_date,
            "outbound_times":   outbound_times,
        },
    }


# ── Formatting helpers ────────────────────────────────────────────────────────

def parse_datetime(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %I:%M %p"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def format_money(amount: Any, currency: str = "$") -> str:
    try:
        return f"{currency}{amount:,.2f}"
    except (TypeError, ValueError):
        return f"{currency}0.00"


def format_minutes(total_minutes: int) -> str:
    if total_minutes < 0:
        return "N/A"
    days, remainder = divmod(total_minutes, 24 * 60)
    hours, minutes  = divmod(remainder, 60)
    parts: List[str] = []
    if days:
        parts.append(f"{days}d")
    if hours or days:
        parts.append(f"{hours}h")
    parts.append(f"{minutes}m")
    return " ".join(parts)


def parse_airport_datetime(airport_info: Dict[str, Any]) -> Optional[datetime]:
    date_str = airport_info.get("date")
    time_str = airport_info.get("time")
    if date_str and time_str:
        return parse_datetime(f"{date_str} {time_str}")
    return parse_datetime(time_str) if time_str else None


def format_airport_time(airport_info: Dict[str, Any]) -> str:
    parsed = parse_airport_datetime(airport_info)
    if parsed:
        return parsed.strftime("%Y-%m-%d %I:%M %p")
    return airport_info.get("time") or "N/A"


def format_segment(segment: Dict[str, Any]) -> str:
    dep   = segment.get("departure_airport", {})
    arr   = segment.get("arrival_airport",   {})
    cabin = segment.get("travel_class") or segment.get("cabin_class") or "N/A"
    color = (Fore.RED + Style.BRIGHT) if segment.get("overnight") else ""
    duration = segment.get("duration")
    duration_label = format_minutes(duration) if isinstance(duration, int) else "N/A"
    return (
        f"{bold}{segment.get('airline', '?')} {segment.get('flight_number', '?')}{reset} | "
        f"{dep.get('id', '?')} {format_airport_time(dep)} -> "
        f"{arr.get('id', '?')} {color}{format_airport_time(arr)}{reset} | "
        f"{duration_label} | {cabin}"
    )


# ── Output ────────────────────────────────────────────────────────────────────

def print_flights(title: str, flights: List[Dict[str, Any]]) -> None:
    if not flights:
        return
    print(f"\n{title}")
    print("-" * len(title))
    for idx, option in enumerate(flights[:MAX_RESULTS], start=1):
        price    = option.get("price", "N/A")
        duration = option.get("total_duration", "N/A")
        price_label    = format_money(price) if isinstance(price, (int, float)) else str(price)
        duration_label = format_minutes(duration) if isinstance(duration, int) else str(duration)
        print(f"{idx}. {emph}Price: {price_label}{reset} | Total: {duration_label}")
        segments = option.get("flights", [])
        for i, seg in enumerate(segments):
            print(f"   - {format_segment(seg)}")
            if i + 1 < len(segments):
                arr_dt = parse_airport_datetime(seg.get("arrival_airport", {}))
                dep_dt = parse_airport_datetime(segments[i + 1].get("departure_airport", {}))
                if arr_dt and dep_dt:
                    mins = int((dep_dt - arr_dt).total_seconds() / 60)
                    print(f"     {blue}Layover: {format_minutes(mins)}{reset}")
    if len(flights) > MAX_RESULTS:
        print(f"... {len(flights) - MAX_RESULTS} more results not shown")


# ── Query runner ──────────────────────────────────────────────────────────────

def run_query(api_key: str, query: Dict[str, Any]) -> tuple[List[Any], List[Any]]:
    """Fetch and print one query. Returns (best, other)."""
    print(f"\n=== {query['name']} ===")
    data  = fetch_flights(api_key, query["params"])
    best  = data.get("best_flights",  [])
    other = data.get("other_flights", [])
    print_flights("Best flights",  best)
    print_flights("Other flights", other)
    if not best and not other:
        print("  No results returned.")
        print(json.dumps(data, indent=2))
    return best, other


def save_flights_json(filename: str, flights: List[Dict[str, Any]]) -> None:
    JSON_OUTPUT_DIR.mkdir(exist_ok=True)
    path = JSON_OUTPUT_DIR / filename
    with open(path, "w", encoding="utf-8") as file:
        json.dump(flights, file, indent=2)
    print(f"Saved {len(flights)} results to {path}")


def build_leg_filename(leg_name: str, departure_id: str, arrival_id: str) -> str:
    return f"{leg_name}_{departure_id}_{arrival_id}.json"


def load_flights_json(filename: str) -> Optional[List[Dict[str, Any]]]:
    path = JSON_OUTPUT_DIR / filename
    if not path.exists():
        return None
    with open(path, "r", encoding="utf-8") as file:
        flights = json.load(file)
    if not isinstance(flights, list):
        raise ValueError(f"{path} must contain a JSON list of flight results.")
    print(f"Loaded {len(flights)} results from {path}")
    return flights


# ── Leg matching ──────────────────────────────────────────────────────────────

def _arrival_dt(option: Dict[str, Any]) -> Optional[datetime]:
    flights = option.get("flights", [])
    return parse_airport_datetime(flights[-1]["arrival_airport"]) if flights else None


def _departure_dt(option: Dict[str, Any]) -> Optional[datetime]:
    flights = option.get("flights", [])
    return parse_airport_datetime(flights[0]["departure_airport"]) if flights else None


def _arrival_airport_id(option: Dict[str, Any]) -> str:
    flights = option.get("flights", [])
    if not flights:
        return "connection"
    return flights[-1].get("arrival_airport", {}).get("id") or "connection"


def _departure_airport_id(option: Dict[str, Any]) -> str:
    flights = option.get("flights", [])
    if not flights:
        return "connection"
    return flights[0].get("departure_airport", {}).get("id") or "connection"


def _cabin(option: Dict[str, Any]) -> str:
    flights = option.get("flights", [])
    return flights[0].get("travel_class", "").strip().lower() if flights else ""


def _is_nonstop(option: Dict[str, Any]) -> bool:
    return len(option.get("flights", [])) == 1


def match_legs(
    leg1_results: List[Dict[str, Any]],
    leg2_results: List[Dict[str, Any]],
    min_connection: int = MIN_CONNECTION_MINUTES,
    max_connection: int = MAX_CONNECTION_MINUTES,
    leg1_cabin: Optional[str] = None,
    leg2_cabin: Optional[str] = None,
    require_leg1_nonstop: bool = False,
    require_leg2_nonstop: bool = False,
) -> List[Dict[str, Any]]:
    """
    Cross-join leg1 × leg2, keeping pairs where leg2 departs at least
    `min_connection` minutes after leg1 arrives, with optional cabin and
    nonstop filters applied before the join.
    Sorted by combined price, then combined door-to-door duration.
    """
    if leg1_cabin:
        leg1_results = [r for r in leg1_results if leg1_cabin.lower() in _cabin(r)]
    if leg2_cabin:
        leg2_results = [r for r in leg2_results if leg2_cabin.lower() in _cabin(r)]
    if require_leg1_nonstop:
        leg1_results = [r for r in leg1_results if _is_nonstop(r)]
    if require_leg2_nonstop:
        leg2_results = [r for r in leg2_results if _is_nonstop(r)]

    matches = []
    for leg1 in leg1_results:
        arr_dt = _arrival_dt(leg1)
        leg1_arrival_id = _arrival_airport_id(leg1)
        if not arr_dt or leg1_arrival_id == "connection":
            continue
        earliest = arr_dt + timedelta(minutes=min_connection)
        for leg2 in leg2_results:
            if _departure_airport_id(leg2) != leg1_arrival_id:
                continue
            dep_dt = _departure_dt(leg2)
            if not dep_dt or dep_dt < earliest:
                continue
            layover = int((dep_dt - arr_dt).total_seconds() / 60)
            if layover >= max_connection:
                continue
            matches.append({
                "leg1":            leg1,
                "leg2":            leg2,
                "layover_minutes": layover,
                "total_price":     (leg1.get("price") or 0) + (leg2.get("price") or 0),
                "total_duration":  (leg1.get("total_duration") or 0) + layover + (leg2.get("total_duration") or 0),
            })

    matches.sort(key=lambda m: (m["total_price"], m["total_duration"]))
    return matches


def print_matched_itineraries(matches: List[Dict[str, Any]], hub: str = "connection") -> None:
    print(f"\n{'═'*60}")
    print("MATCHED ITINERARIES  (sorted by price, then total duration)")
    print(f"{'═'*60}")
    if not matches:
        print("No valid connections found.")
        return
    for idx, m in enumerate(matches[:MAX_RESULTS], start=1):
        connection = _arrival_airport_id(m["leg1"])
        print(
            f"\n{idx}. {emph}Total: {format_money(m['total_price'])}{reset} | "
            f"Door-to-door: {format_minutes(m['total_duration'])} | "
            f"via {connection} layover: {format_minutes(m['layover_minutes'])}"
        )
        print("   ── Leg 1 ──")
        for seg in m["leg1"].get("flights", []):
            print(f"   - {format_segment(seg)}")
        print("   ── Leg 2 ──")
        for seg in m["leg2"].get("flights", []):
            print(f"   - {format_segment(seg)}")
    if len(matches) > MAX_RESULTS:
        print(f"\n... {len(matches) - MAX_RESULTS} more combinations not shown")


# ── Entry point ───────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Search and match Google Flights itineraries.")
    parser.add_argument(
        "--files",
        choices=("yes", "no"),
        default="no",
        help="Use saved leg1/leg2 JSON files when available. Defaults to no.",
    )
    parser.add_argument(
        "files_arg",
        nargs="?",
        choices=("files=yes", "files=no"),
        help="Alternative form for --files, for example: files=yes.",
    )
    args = parser.parse_args()
    if args.files_arg:
        args.files = args.files_arg.split("=", 1)[1]
    del args.files_arg
    return args


def main() -> None:
    args = parse_args()
    use_files = args.files == "yes"

    os.system("cls" if os.name == "nt" else "clear")

    DATE                = "2026-09-16"
    LEG2_DEPARTURE_DATE = "2026-09-17"
    MAX_PRICE           = 15000
    ORIGIN              = "ORD"
    DESTINATION         = "CPT"
#    HUBS = [
#        "IAD", "EWR", "ATL", "DCA", "LGA", "JFK",
#        "ADD", "AMS", "CDG", "FRA", "ZRH", "IST",
#    ]

    HUBS = [
        "AMS", "CDG", "FRA", "ZRH", "IST","LHR",
    ]
    all_leg1: List[Dict[str, Any]] = []
    all_leg2: List[Dict[str, Any]] = []
    api_key: Optional[str] = None

    # ── Leg 1: origin → all hubs in one query  (Business, nonstop) ─────────
    # SerpAPI accepts a comma-separated list for arrival_id too.
    hubs_str = ",".join(HUBS)
    leg1_filename = build_leg_filename("leg1", ORIGIN, DESTINATION)
    cached_leg1 = load_flights_json(leg1_filename) if use_files else None
    if cached_leg1 is not None:
        all_leg1.extend(cached_leg1)
    else:
        api_key = api_key or require_api_key()
        try:
            best1, other1 = run_query(api_key, build_query(
                name=f"{ORIGIN} → [{hubs_str}]  ({DATE}, Business, nonstop)",
                departure_id=ORIGIN,
                arrival_id=hubs_str,
                outbound_date=DATE,
                outbound_times="0,23",
                max_price=MAX_PRICE,
                stops=1,          # 1 = nonstop
                travel_class=3,   # 3 = Business
            ))
            all_leg1.extend(best1 + other1)
            save_flights_json(leg1_filename, all_leg1)
        except RuntimeError as exc:
            print(f"{ORIGIN}→hubs query failed: {exc}", file=sys.stderr)

    if not all_leg1:
        print("Skipping leg 2 query because leg 1 returned no results.")
        print_matched_itineraries([], hub="via hub")
        return

    # ── Leg 2: all hubs → destination in one query  (Business, one stop) ────
    # Fetch the full day and let match_legs apply the connection-time filters.
    hubs_str = ",".join(HUBS)
    leg2_filename = build_leg_filename("leg2", ORIGIN, DESTINATION)
    cached_leg2 = load_flights_json(leg2_filename) if use_files else None
    if cached_leg2 is not None:
        all_leg2.extend(cached_leg2)
    else:
        api_key = api_key or require_api_key()
        try:
            best2, other2 = run_query(api_key, build_query(
                name=f"[{hubs_str}] → {DESTINATION}  ({LEG2_DEPARTURE_DATE}, Business, one stop)",
                departure_id=hubs_str,
                arrival_id=DESTINATION,
                outbound_date=LEG2_DEPARTURE_DATE,
                outbound_times="0,23",
                max_price=MAX_PRICE,
                stops=2,          # 2 = one stop or fewer
                travel_class=3,   # 3 = Business
            ))
            all_leg2.extend(best2 + other2)
            save_flights_json(leg2_filename, all_leg2)
        except RuntimeError as exc:
            print(f"Hub→{DESTINATION} (Business) query failed: {exc}", file=sys.stderr)

    # ── Match internally ──────────────────────────────────────────────────────
    matches = match_legs(
        all_leg1,
        all_leg2,
        leg2_cabin="business",
        require_leg1_nonstop=True,
        require_leg2_nonstop=False,
    )

    print_matched_itineraries(matches, hub="via hub")


if __name__ == "__main__":
    main()
