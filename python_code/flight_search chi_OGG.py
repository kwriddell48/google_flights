import json
import os
import sys
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

try:
    from colorama import Fore, Style
except ImportError:  # Fallback when colorama isn't installed

    class _Fallback:
        """Returns an empty string for any colour/style attribute."""

        def __getattr__(self, _name: str) -> str:
            return ""

    Fore = _Fallback()  # type: ignore[assignment]
    Style = _Fallback()  # type: ignore[assignment]

from dotenv import load_dotenv
from serpapi import GoogleSearch

# ── Display ──────────────────────────────────────────────────────────────────
MAX_RESULTS = 20
MIN_CONNECTION_MINUTES = 90   # minimum layover when chaining legs

emph  = Fore.RED  + Style.BRIGHT
blue  = Fore.BLUE + Style.BRIGHT
reset = Style.RESET_ALL
bold  = Style.BRIGHT

# ── Shared query defaults ─────────────────────────────────────────────────────
_EXCLUDE_AIRLINES = "CX,F9,TK"
_CURRENCY         = "USD"
_HL               = "en"
_TRAVEL_CLASS     = 3   # 1-Economy 2-Premium economy 3-Business 4-First
_ADULTS           = 2
_SORT_BY          = 2   # 1-Top 2-Price 3-Departure 4-Arrival 5-Duration 6-Emissions


# ── API ───────────────────────────────────────────────────────────────────────

def require_api_key() -> str:
    load_dotenv()
    api_key = os.getenv("SERPAPI_API_KEY")
    if not api_key:
        print(
            "Missing SERPAPI_API_KEY. Set it in your environment or .env file.",
            file=sys.stderr,
        )
        sys.exit(1)
    return api_key


def fetch_flights(api_key: str, params: Dict[str, Any]) -> Dict[str, Any]:
    request_params = {**params, "api_key": api_key}
    search = GoogleSearch(request_params)
    response = search.get_dict()
    error = response.get("error") or response.get("error_message")
    if error:
        #print("API error response:", json.dumps(response, indent=2))
        raise RuntimeError(f"API request failed: {error}")
    return response


# ── Query builders ────────────────────────────────────────────────────────────

def _common_params(stops: int, max_price: int) -> Dict[str, Any]:
    """Params shared by every query type."""
    return {
        "engine":           "google_flights",
        "no_cache":         "true",
        "exclude_airlines": _EXCLUDE_AIRLINES,
        "currency":         _CURRENCY,
        "hl":               _HL,
        "travel_class":     _TRAVEL_CLASS,
        "adults":           _ADULTS,
        "sort_by":          _SORT_BY,
        "stops":            stops,
        "max_price":        max_price,
        "deep_search":      True,
        "show_hidden":      True,
    }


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
            **_common_params(stops, max_price),
            "type":          2,  # 1-Round trip  2-One way  3-Multi-city
            "travel_class":  travel_class,
            "departure_id":  departure_id,
            "arrival_id":    arrival_id,
            "outbound_date": outbound_date,
            "outbound_times": outbound_times,
        },
    }


def build_multi_city_query(
    name: str,
    segments: List[Dict[str, str]],
    max_price: int,
    stops: int,
) -> Dict[str, Any]:
    multi_segments: List[Dict[str, str]] = []
    for segment in segments:
        entry: Dict[str, str] = {
            "departure_id": segment["departure_id"],
            "arrival_id":   segment["arrival_id"],
            "date":         segment["date"],
        }
        outbound_times = segment.get("outbound_times")
        if outbound_times:
            entry["times"] = outbound_times
        multi_segments.append(entry)

    return {
        "name": name,
        "params": {
            **_common_params(stops, max_price),
            "type":            3,  # 1-Round trip  2-One way  3-Multi-city
            "multi_city_json": json.dumps(multi_segments),
        },
    }


# ── Formatting helpers ────────────────────────────────────────────────────────

def format_flight_datetime(dt: datetime) -> str:
    """Format a datetime as 'YYYY-MM-DD HH:MM AM/PM', e.g. 2026-11-21 02:45 PM."""
    return dt.strftime("%Y-%m-%d %I:%M %p")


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
    """Format a number as currency, e.g. $1,234.00."""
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
    if not time_str:
        return None
    return parse_datetime(time_str)


def format_airport_time(airport_info: Dict[str, Any]) -> str:
    parsed = parse_airport_datetime(airport_info)
    if parsed:
        return format_flight_datetime(parsed)
    return airport_info.get("time") or "N/A"


def format_segment(segment: Dict[str, Any]) -> str:
    dep  = segment.get("departure_airport", {})
    arr  = segment.get("arrival_airport", {})
    airline       = segment.get("airline", "Unknown airline")
    flight_number = segment.get("flight_number", "Unknown flight")
    dep_id    = dep.get("id", "N/A")
    dep_time  = format_airport_time(dep)
    arr_id    = arr.get("id", "N/A")
    arr_time  = format_airport_time(arr)
    duration  = segment.get("duration", "N/A")
    cabin     = segment.get("travel_class") or segment.get("cabin_class") or "N/A"
    arr_color = (Fore.RED + Style.BRIGHT) if segment.get("overnight") else ""
    return (
        f"{bold}{airline} {flight_number}{reset} | "
        f"{dep_id} {dep_time} -> {arr_id} {arr_color}{arr_time}{reset} | "
        f"{duration} min | {cabin}"
    )


# ── Output helpers ────────────────────────────────────────────────────────────

def print_flights(title: str, flights: List[Dict[str, Any]]) -> None:
    if not flights:
        return
    print(f"\n{title}")
    print("-" * len(title))

    for idx, option in enumerate(flights[:MAX_RESULTS], start=1):
        price    = option.get("price", "N/A")
        duration = option.get("total_duration", "N/A")
        segments = option.get("flights", [])
        duration_label = format_minutes(duration) if isinstance(duration, int) else str(duration)
        price_label    = format_money(price) if isinstance(price, (int, float)) else str(price)

        print(f"{idx}. {emph}Price: {price_label}{reset} | Total duration: {duration_label}")

        for seg_index, segment in enumerate(segments):
            print(f"   - {format_segment(segment)}")
            if seg_index + 1 < len(segments):
                current_arrival = parse_airport_datetime(segment.get("arrival_airport", {}))
                next_departure  = parse_airport_datetime(
                    segments[seg_index + 1].get("departure_airport", {})
                )
                if current_arrival and next_departure:
                    layover_minutes = int(
                        (next_departure - current_arrival).total_seconds() / 60
                    )
                    if layover_minutes >= 0:
                        print(f"     {blue}Layover: {format_minutes(layover_minutes)}{reset}")
                    else:
                        print("     Layover: N/A")
                else:
                    print("     Layover: N/A")

    if len(flights) > MAX_RESULTS:
        print(f"... {len(flights) - MAX_RESULTS} more results not shown")


def print_multi_city_segments(data: Dict[str, Any]) -> None:
    raw_segments = data.get("search_parameters", {}).get("multi_city_json")
    if not raw_segments:
        return
    try:
        segments = json.loads(raw_segments)
    except (TypeError, json.JSONDecodeError):
        return
    if not segments:
        return

    print("\nMulti-city segments")
    print("-------------------")
    for idx, segment in enumerate(segments, start=1):
        departure = segment.get("departure_id", "N/A")
        arrival   = segment.get("arrival_id",   "N/A")
        date_str  = segment.get("date") or "N/A"
        times     = segment.get("times")
        times_label = f" | Times: {times}" if times else ""
        print(f"{idx}. {departure} -> {arrival} | {date_str}{times_label}")


# ── Relaxed-retry logic ───────────────────────────────────────────────────────

def relax_multi_city_params(params: Dict[str, Any]) -> Dict[str, Any]:
    """Return a copy of params with price/filter constraints removed."""
    relaxed = dict(params)
    for key in ("max_price", "deep_search", "show_hidden"):
        relaxed.pop(key, None)
    relaxed["stops"] = 3

    raw_segments = relaxed.get("multi_city_json")
    if not raw_segments:
        return relaxed
    try:
        segments = json.loads(raw_segments)
    except (TypeError, json.JSONDecodeError):
        return relaxed

    for segment in segments:
        segment.pop("times", None)
        segment.pop("outbound_times", None)
    relaxed["multi_city_json"] = json.dumps(segments)
    return relaxed


def run_segment_checks(
    api_key: str, base_params: Dict[str, Any], segments: List[Dict[str, Any]]
) -> None:
    print("\nFallback: checking segments individually (one-way)")
    print("-------------------------------------------------")
    for idx, segment in enumerate(segments, start=1):
        params: Dict[str, Any] = {
            "engine":       "google_flights",
            "type":         2,
            "hl":           base_params.get("hl", _HL),
            "currency":     base_params.get("currency", _CURRENCY),
            "departure_id": segment.get("departure_id"),
            "arrival_id":   segment.get("arrival_id"),
            "outbound_date": segment.get("date"),
            "stops":        base_params.get("stops", 3),
            "travel_class": base_params.get("travel_class", _TRAVEL_CLASS),
        }
        segment_times = segment.get("times") or segment.get("outbound_times")
        if segment_times:
            params["outbound_times"] = segment_times

        print(
            f"\nSegment {idx}: {params['departure_id']} -> "
            f"{params['arrival_id']} ({params['outbound_date']})"
        )
        data = fetch_flights(api_key, params)
        print_flights("Best flights",  data.get("best_flights",  []))
        print_flights("Other flights", data.get("other_flights", []))


def _print_and_fallback(
    api_key: str,
    params: Dict[str, Any],
    data: Dict[str, Any],
) -> tuple[List[Any], List[Any]]:
    """
    Print best/other flights from an already-fetched response.
    If both are empty, retry once with relaxed params (one extra API call).
    Returns (best, other) so callers can chain departure tokens.
    """
    best  = data.get("best_flights",  [])
    other = data.get("other_flights", [])
    print_flights("Best flights",  best)
    print_flights("Other flights", other)

    if not best and not other:
        print("\nNo results found. Retrying with relaxed filters.")
        print("----------------------------------------------")
        relaxed      = relax_multi_city_params(params)
        relaxed_data = fetch_flights(api_key, relaxed)
        best  = relaxed_data.get("best_flights",  [])
        other = relaxed_data.get("other_flights", [])
        print_flights("Best flights (relaxed)",  best)
        print_flights("Other flights (relaxed)", other)

        raw_segments = relaxed.get("multi_city_json")
        if raw_segments:
            try:
                run_segment_checks(api_key, relaxed, json.loads(raw_segments))
            except (TypeError, json.JSONDecodeError):
                pass

    return best, other


# ── Query runner ──────────────────────────────────────────────────────────────

def run_query(api_key: str, query: Dict[str, Any]) -> tuple[List[Any], List[Any]]:
    """Fetch, print, and return (best, other) for a single query."""
    name   = query["name"]
    params = query["params"]
    print(f"\n=== {name} ===")
    data = fetch_flights(api_key, params)
    return _print_and_fallback(api_key, params, data)


# ── Internal leg matching ─────────────────────────────────────────────────────

def _leg_arrival_dt(option: Dict[str, Any]) -> Optional[datetime]:
    """Return the final arrival datetime of a flight option."""
    flights = option.get("flights", [])
    if not flights:
        return None
    return parse_airport_datetime(flights[-1].get("arrival_airport", {}))


def _leg_departure_dt(option: Dict[str, Any]) -> Optional[datetime]:
    """Return the first departure datetime of a flight option."""
    flights = option.get("flights", [])
    if not flights:
        return None
    return parse_airport_datetime(flights[0].get("departure_airport", {}))


def _is_cabin_match(option: Dict[str, Any], cabin_name: str) -> bool:
    """
    Return True if the option's first segment is in the requested cabin.
    """
    flights = option.get("flights", [])
    if not flights:
        return False
    cabin = flights[0].get("travel_class", "").strip().lower()
    target = cabin_name.strip().lower()
    if not cabin:
        return False
    return cabin == target or target in cabin


def _is_nonstop(option: Dict[str, Any]) -> bool:
    flights = option.get("flights", [])
    return len(flights) == 1


def _leg_arrival_id(option: Dict[str, Any]) -> Optional[str]:
    flights = option.get("flights", [])
    if not flights:
        return None
    return flights[-1].get("arrival_airport", {}).get("id")


def _leg_departure_id(option: Dict[str, Any]) -> Optional[str]:
    flights = option.get("flights", [])
    if not flights:
        return None
    return flights[0].get("departure_airport", {}).get("id")


def match_legs(
    leg1_results: List[Dict[str, Any]],
    leg2_results: List[Dict[str, Any]],
    min_connection: int = MIN_CONNECTION_MINUTES,
    filter_leg2: bool = False,
    leg2_cabins: Optional[List[str]] = None,
    require_leg2_nonstop: bool = False,
) -> List[Dict[str, Any]]:
    """
    Cross-join leg1 and leg2 results, keeping only pairs where the leg2
    departure is at least `min_connection` minutes after the leg1 arrival.
    When filter_leg2=True, leg2 options that are not in `leg2_cabins`
    are discarded before matching.
    Returns matches sorted by combined price then combined duration.
    """
    if filter_leg2 and leg2_cabins:
        leg2_results = [
            r for r in leg2_results
            if any(_is_cabin_match(r, cabin) for cabin in leg2_cabins)
        ]
    matches = []
    for leg1 in leg1_results:
        arr_dt = _leg_arrival_dt(leg1)
        arr_id = _leg_arrival_id(leg1)
        if not arr_dt:
            continue
        earliest_dep = arr_dt + timedelta(minutes=min_connection)

        for leg2 in leg2_results:
            dep_dt = _leg_departure_dt(leg2)
            dep_id = _leg_departure_id(leg2)
            if not dep_dt or dep_dt < earliest_dep:
                continue
            if arr_id and dep_id and arr_id != dep_id:
                continue
            if require_leg2_nonstop and not _is_nonstop(leg2):
                continue

            layover   = int((dep_dt - arr_dt).total_seconds() / 60)
            price1    = leg1.get("price") or 0
            price2    = leg2.get("price") or 0
            dur1      = leg1.get("total_duration") or 0
            dur2      = leg2.get("total_duration") or 0
            matches.append({
                "leg1":            leg1,
                "leg2":            leg2,
                "layover_minutes": layover,
                "total_price":     price1 + price2,
                "total_duration":  dur1 + layover + dur2,
            })

    matches.sort(key=lambda m: (m["total_price"], m["total_duration"]))
    return matches


def print_matched_itineraries(matches: List[Dict[str, Any]]) -> None:
    print(f"\n{'═'*60}")
    print("MATCHED ITINERARIES  (sorted by price, then total duration)")
    print(f"{'═'*60}")

    if not matches:
        print("No valid connections found within the minimum connection time.")
        return

    for idx, match in enumerate(matches[:MAX_RESULTS], start=1):
        price    = format_money(match["total_price"])
        duration = format_minutes(match["total_duration"])
        layover  = format_minutes(match["layover_minutes"])

        leg1_flights = match.get("leg1", {}).get("flights", [])
        hub = None
        if leg1_flights:
            hub = leg1_flights[-1].get("arrival_airport", {}).get("id")
        hub_label = hub or "connection"
        print(f"\n{idx}. {emph}Total: {price}{reset} | Door-to-door: {duration} | {hub_label} layover: {layover}")
        print("   ── Leg 1 ──")
        for seg in match["leg1"].get("flights", []):
            print(f"   - {format_segment(seg)}")
        print("   ── Leg 2 ──")
        for seg in match["leg2"].get("flights", []):
            print(f"   - {format_segment(seg)}")

    if len(matches) > MAX_RESULTS:
        print(f"\n... {len(matches) - MAX_RESULTS} more combinations not shown")


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    api_key = require_api_key()
    os.system("cls" if os.name == "nt" else "clear")

    # ── Trip parameters ───────────────────────────────────────────────────────
    DATE = "2026-11-17"
    TARGET_ARRIVAL_DATE = "2026-11-17"
    MAX_PRICE = 15000
    STOPS = 1   # 1=non-stop  2=1 stop  3=2+ stops
    HUBS = [
        "LAX", "SFO", "SEA", "PDX",
        "DEN", "SLC", "PHX",
        "DFW", "IAH",
        "HNL",
    ]

    all_leg1: List[Dict[str, Any]] = []
    all_leg2: List[Dict[str, Any]] = []

    # ── Query all leg 1 routes first ────────────────────────────────────────
    for hub in HUBS:
        try:
            best1, other1 = run_query(api_key, build_query(
                name=f"ORD → {hub}  ({DATE}, First)",
                departure_id="ORD",
                arrival_id=hub,
                outbound_date=DATE,
                outbound_times="00,23",
                max_price=MAX_PRICE,
                stops=STOPS,
                travel_class=4,
            ))
        except RuntimeError as exc:
            print(f"ORD→{hub} query failed: {exc}", file=sys.stderr)
            continue

        leg1_results = best1 + other1
        all_leg1.extend(leg1_results)
        # leg1 arrivals are used later in matching, not in leg2 queries

    # ── Query all leg 2 routes next ─────────────────────────────────────────
    for hub in HUBS:
        leg2_date = TARGET_ARRIVAL_DATE
        leg2_start_hour = 0
        try:
            best2, other2 = run_query(api_key, build_query(
                name=f"{hub} → OGG  ({leg2_date}, nonstop First)",
                departure_id=hub,
                arrival_id="OGG",
                outbound_date=leg2_date,
                outbound_times=f"{leg2_start_hour},23",
                max_price=MAX_PRICE,
                stops=1,   # nonstop only
                travel_class=4,
            ))
        except RuntimeError as exc:
            print(f"{hub}→OGG query failed: {exc}", file=sys.stderr)
            continue
        leg2_results = best2 + other2
        if not leg2_results:
            try:
                best2, other2 = run_query(api_key, build_query(
                    name=f"{hub} → OGG  ({leg2_date}, nonstop Economy)",
                    departure_id=hub,
                    arrival_id="OGG",
                    outbound_date=leg2_date,
                    outbound_times=f"{leg2_start_hour},23",
                    max_price=MAX_PRICE,
                    stops=1,   # nonstop only
                    travel_class=1,
                ))
            except RuntimeError as exc:
                print(f"{hub}→OGG economy query failed: {exc}", file=sys.stderr)
                continue
            leg2_results = best2 + other2

        all_leg2.extend(leg2_results)

    # ── Match results internally ────────────────────────────────────────────
    matches = match_legs(
        all_leg1,
        all_leg2,
        filter_leg2=True,
        leg2_cabins=["first", "economy"],
        require_leg2_nonstop=True,
    )
    filtered_matches: List[Dict[str, Any]] = []
    for match in matches:
        leg2_arrival = _leg_arrival_dt(match.get("leg2", {}))
        if leg2_arrival and leg2_arrival.strftime("%Y-%m-%d") == TARGET_ARRIVAL_DATE:
            filtered_matches.append(match)

    print_matched_itineraries(filtered_matches)


if __name__ == "__main__":
    main()
