import argparse
import json
import os
import sys
from pathlib import Path
from datetime import datetime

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

emph  = Fore.RED  + Style.BRIGHT
blue  = Fore.BLUE + Style.BRIGHT
reset = Style.RESET_ALL
bold  = Style.BRIGHT

# ── Shared query defaults ─────────────────────────────────────────────────────
_EXCLUDE_AIRLINES = "CX,F9"  # Emirates/EK via Dubai/DXB is allowed.
_CURRENCY         = "USD"
_HL               = "en"
_TRAVEL_CLASS     = 3   # 1-Economy 2-Premium economy 3-Business 4-First
_ADULTS           = 2
_SORT_BY          = 2   # 1-Top 2-Price 3-Departure 4-Arrival 5-Duration 6-Emissions
JSON_OUTPUT_DIR = Path(__file__).resolve().parent.parent / "json_output"

_TRAVEL_CLASS_LABELS = {
    1: "Economy",
    2: "Premium Economy",
    3: "Business",
    4: "First",
}

_STOPS_LABELS = {
    0: "Any stops",
    1: "Nonstop",
    2: "One stop or fewer",
    3: "Two stops or fewer",
}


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
    """Fetch one query. Returns (best, other)."""
    data  = fetch_flights(api_key, query["params"])
    best  = data.get("best_flights",  [])
    other = data.get("other_flights", [])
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


def build_cache_filename(
    search_type: str,
    departure_id: str,
    arrival_id: str,
    travel_date: str,
    stops: int,
    travel_class: int,
    max_price: int,
) -> str:
    return (
        f"{search_type}_{departure_id}_{arrival_id}_{travel_date}"
        f"_stops{stops}_class{travel_class}_max{max_price}.json"
    )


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


def print_search_summary(
    flights: List[Dict[str, Any]],
    origin: str,
    destination: str,
    departure_date: str,
    travel_class: int,
    stops: int,
) -> None:
    class_label = _TRAVEL_CLASS_LABELS.get(travel_class, str(travel_class))
    stops_label = _STOPS_LABELS.get(stops, str(stops))
    numeric_prices = [flight.get("price") for flight in flights if isinstance(flight.get("price"), (int, float))]
    numeric_durations = [
        flight.get("total_duration")
        for flight in flights
        if isinstance(flight.get("total_duration"), int)
    ]

    print("\nSearch summary")
    print("--------------")
    print(f"Route: {origin} -> {destination}")
    print(f"Departure date: {departure_date}")
    print(f"Travel class: {class_label}")
    print(f"Stops: {stops_label}")
    print(f"Total results: {len(flights)}")
    print(f"Cheapest price: {format_money(min(numeric_prices)) if numeric_prices else 'N/A'}")
    print(f"Shortest duration: {format_minutes(min(numeric_durations)) if numeric_durations else 'N/A'}")


# ── Entry point ───────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Search Google Flights itineraries.")
    parser.add_argument(
        "--files",
        choices=("yes", "no"),
        default="no",
        help="Use saved JSON results when available. Defaults to no.",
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

    DEPARTURE_DATE  = "2026-09-15"
    MAX_PRICE       = 15000
    ORIGIN          = "ORD"
    DESTINATION     = "CPT"
    STOPS           = 2  # 2 = one stop or fewer
    TRAVEL_CLASS    = 3  # 3 = Business

    all_flights: List[Dict[str, Any]] = []
    api_key: Optional[str] = None

    flights_filename = build_cache_filename(
        "direct",
        ORIGIN,
        DESTINATION,
        DEPARTURE_DATE,
        STOPS,
        TRAVEL_CLASS,
        MAX_PRICE,
    )
    cached_flights = load_flights_json(flights_filename) if use_files else None
    if cached_flights is not None:
        all_flights.extend(cached_flights)
    else:
        api_key = api_key or require_api_key()
        try:
            best, other = run_query(api_key, build_query(
                name=f"{ORIGIN} → {DESTINATION}  (depart {DEPARTURE_DATE}, Business, one stop)",
                departure_id=ORIGIN,
                arrival_id=DESTINATION,
                outbound_date=DEPARTURE_DATE,
                outbound_times="0,23",
                max_price=MAX_PRICE,
                stops=STOPS,
                travel_class=TRAVEL_CLASS,
            ))
            all_flights.extend(best + other)
        except RuntimeError as exc:
            print(f"{ORIGIN}→{DESTINATION} query for {DEPARTURE_DATE} failed: {exc}", file=sys.stderr)

    all_flights.sort(key=lambda flight: (flight.get("price") or 0, flight.get("total_duration") or 0))
    if cached_flights is None:
        save_flights_json(flights_filename, all_flights)

    print_search_summary(
        all_flights,
        ORIGIN,
        DESTINATION,
        DEPARTURE_DATE,
        TRAVEL_CLASS,
        STOPS,
    )
    print_flights(
        f"{ORIGIN} → {DESTINATION} departing {DEPARTURE_DATE}  (Business, one stop)",
        all_flights,
    )


if __name__ == "__main__":
    main()
