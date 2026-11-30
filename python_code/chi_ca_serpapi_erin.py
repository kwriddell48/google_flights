import argparse
import json
import os
import sys
from datetime import datetime, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from colorama import Fore, Style, init as colorama_init  # pyright: ignore[reportMissingImports]


TRAVEL_CLASS_ECONOMY = 1
STOPS_ONE_OR_FEWER = 2  # nonstop or 1 connection
SORT_BY_PRICE = 2
TYPE_ONE_WAY = 2

CHI_AIRPORTS = "ORD,MDW"
CA_AIRPORTS = "SFO,OAK"  # no Sacramento
EXCLUDE_AIRLINES = "F9"  # Frontier

OUTBOUND_DATES = ["2027-03-27"]  # Saturday only
RETURN_DATE = "2027-04-04"

# Highlight criteria (local times)
OUTBOUND_MIN_DEPARTURE = time(7, 0)   # leave Chicago at/after 7:00 AM
OUTBOUND_MAX_ARRIVAL = time(13, 0)    # arrive California before 1:00 PM
RETURN_MIN_DEPARTURE = time(14, 0)    # leave California at/after 2:00 PM
RETURN_MAX_ARRIVAL = time(23, 0)      # arrive Chicago no later than 11:00 PM

DEFAULT_SAVE_DIR = Path(__file__).resolve().parent.parent / "json_output"
CACHE_PREFIX = "chi_ca_erin"
LOWEST_TRIP_FILENAME = "chi_ca_erin_lowest_trip.json"


def require_api_key() -> str:
    from dotenv import load_dotenv  # pyright: ignore[reportMissingImports]

    load_dotenv()
    api_key = os.getenv("SERPAPI_API_KEY")
    if not api_key:
        print("Missing SERPAPI_API_KEY. Set it in your environment or .env file.", file=sys.stderr)
        sys.exit(1)
    return api_key


def format_money(amount: Any, currency: str = "$") -> str:
    if isinstance(amount, (int, float)):
        return f"{currency}{amount:,.2f}"
    return str(amount or "N/A")


def format_price_with_total(amount: Any, adults: int, currency: str = "$") -> str:
    """API price is already the party total; show per-person in parentheses."""
    total = format_money(amount, currency)
    if isinstance(amount, (int, float)) and adults > 0:
        return f"{total} total ({format_money(amount / adults, currency)} each)"
    return total


def format_minutes(total_minutes: Any) -> str:
    if not isinstance(total_minutes, int):
        return "N/A"
    days, remainder = divmod(total_minutes, 24 * 60)
    hours, minutes = divmod(remainder, 60)
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours or days:
        parts.append(f"{hours}h")
    parts.append(f"{minutes}m")
    return " ".join(parts)


def build_one_way_query(
    departure_id: str,
    arrival_id: str,
    outbound_date: str,
    adults: int,
) -> Dict[str, Any]:
    return {
        "engine": "google_flights",
        "type": TYPE_ONE_WAY,
        "departure_id": departure_id,
        "arrival_id": arrival_id,
        "outbound_date": outbound_date,
        "adults": adults,
        "travel_class": TRAVEL_CLASS_ECONOMY,
        "stops": STOPS_ONE_OR_FEWER,
        "exclude_airlines": EXCLUDE_AIRLINES,
        "sort_by": SORT_BY_PRICE,
        "currency": "USD",
        "hl": "en",
        "gl": "us",
        "deep_search": True,
        "show_hidden": True,
        "no_cache": "true",
    }


def fetch_flights(api_key: str, params: Dict[str, Any]) -> Dict[str, Any]:
    from serpapi import GoogleSearch  # pyright: ignore[reportMissingImports]

    response = GoogleSearch({**params, "api_key": api_key}).get_dict()
    error = response.get("error") or response.get("error_message")
    if error:
        print(json.dumps(response, indent=2))
        raise RuntimeError(f"API request failed: {error}")
    return response


def cache_path(save_dir: Path, kind: str, date: str) -> Path:
    return save_dir / f"{CACHE_PREFIX}_{kind}_{date}.json"


def expected_cache_paths(save_dir: Path) -> List[Path]:
    paths = [cache_path(save_dir, "outbound", date) for date in OUTBOUND_DATES]
    paths.append(cache_path(save_dir, "return", RETURN_DATE))
    return paths


def save_response(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=2)
    print(f"Saved raw response to {path}")


def load_response(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(str(path))
    with open(path, encoding="utf-8-sig") as file:
        return json.load(file)


def is_frontier_option(option: Dict[str, Any]) -> bool:
    for segment in option.get("flights") or []:
        airline = (segment.get("airline") or "").lower()
        flight_number = (segment.get("flight_number") or "").upper()
        if "frontier" in airline or flight_number.startswith("F9"):
            return True
    return False


def extract_options(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    options = list(data.get("best_flights", []) or []) + list(data.get("other_flights", []) or [])
    return [option for option in options if not is_frontier_option(option)]


def option_sort_key(option: Dict[str, Any]) -> Tuple[Any, ...]:
    flights = option.get("flights") or []
    dep_time = ""
    if flights:
        dep_time = flights[0].get("departure_airport", {}).get("time") or ""
    return (option.get("price") or 0, dep_time)


def option_identity(option: Dict[str, Any]) -> str:
    flights = option.get("flights") or []
    parts = [str(option.get("price"))]
    for segment in flights:
        dep = segment.get("departure_airport", {})
        arr = segment.get("arrival_airport", {})
        parts.append(
            f"{segment.get('flight_number')}|{dep.get('id')}|{dep.get('time')}|"
            f"{arr.get('id')}|{arr.get('time')}"
        )
    return "||".join(parts)


def parse_segment_datetime(option: Dict[str, Any], airport_key: str) -> Optional[datetime]:
    flights = option.get("flights") or []
    if not flights:
        return None
    segment = flights[0] if airport_key == "departure_airport" else flights[-1]
    value = segment.get(airport_key, {}).get("time")
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def is_eligible_outbound(option: Dict[str, Any]) -> bool:
    departure = parse_segment_datetime(option, "departure_airport")
    arrival = parse_segment_datetime(option, "arrival_airport")
    if departure is None or arrival is None:
        return False
    return departure.time() >= OUTBOUND_MIN_DEPARTURE and arrival.time() < OUTBOUND_MAX_ARRIVAL


def is_eligible_return(option: Dict[str, Any]) -> bool:
    departure = parse_segment_datetime(option, "departure_airport")
    arrival = parse_segment_datetime(option, "arrival_airport")
    if departure is None or arrival is None:
        return False
    # Same calendar day and no later than 11:00 PM (exclude overnight arrivals).
    same_day = arrival.date() == departure.date()
    return (
        departure.time() >= RETURN_MIN_DEPARTURE
        and same_day
        and arrival.time() <= RETURN_MAX_ARRIVAL
    )


def find_cheapest_matching(
    options: List[Dict[str, Any]],
    predicate,
) -> List[Dict[str, Any]]:
    """Return all options matching predicate that tie for the lowest price."""
    eligible = [option for option in options if predicate(option)]
    if not eligible:
        return []
    best_price = min(
        (option.get("price") for option in eligible if isinstance(option.get("price"), (int, float))),
        default=None,
    )
    if best_price is None:
        return []
    return [option for option in eligible if option.get("price") == best_price]


def style_line(text: str, highlight: bool) -> str:
    if not highlight:
        return text
    return f"{Fore.RED}{Style.BRIGHT}{text}{Style.RESET_ALL}"


def print_flight_option(
    index: int,
    option: Dict[str, Any],
    adults: int,
    highlight: bool = False,
) -> None:
    segments = option.get("flights") or []
    duration = option.get("total_duration")
    if duration is None and segments:
        duration = segments[0].get("duration")

    header = (
        f"{index}. Price: {format_price_with_total(option.get('price'), adults)} | "
        f"Duration: {format_minutes(duration)}"
    )
    print(style_line(header, highlight))

    if not segments:
        print(style_line("   No flight segments returned.", highlight))
        return

    for segment in segments:
        dep = segment.get("departure_airport", {})
        arr = segment.get("arrival_airport", {})
        line = (
            f"   {segment.get('airline', '?')} {segment.get('flight_number', '?')} | "
            f"Leave {dep.get('id', '?')} at {dep.get('time', 'N/A')} -> "
            f"Arrive {arr.get('id', '?')} at {arr.get('time', 'N/A')} | "
            f"{format_minutes(segment.get('duration'))} | "
            f"{segment.get('travel_class', 'N/A')}"
        )
        print(style_line(line, highlight))


def print_section(
    title: str,
    options: List[Dict[str, Any]],
    max_results: int,
    adults: int,
    highlight_options: Optional[List[Dict[str, Any]]] = None,
) -> None:
    print(f"\n=== {title} ===")
    if not options:
        print("No matching economy options returned.")
        return

    options = sorted(options, key=option_sort_key)
    print(f"Total options: {len(options)}")
    print(f"Cheapest: {format_price_with_total(options[0].get('price'), adults)}")
    highlight_ids = {option_identity(option) for option in (highlight_options or [])}
    shown = options if max_results <= 0 else options[:max_results]
    for index, option in enumerate(shown, start=1):
        is_best = option_identity(option) in highlight_ids
        print_flight_option(index, option, adults=adults, highlight=is_best)
    if max_results > 0 and len(options) > max_results:
        print(f"... {len(options) - max_results} more results not shown")


def fetch_outbound_live(api_key: str, adults: int, save_dir: Path) -> Dict[str, List[Dict[str, Any]]]:
    by_date: Dict[str, List[Dict[str, Any]]] = {}
    for date in OUTBOUND_DATES:
        params = build_one_way_query(CHI_AIRPORTS, CA_AIRPORTS, date, adults)
        try:
            data = fetch_flights(api_key, params)
        except RuntimeError as exc:
            print(f"Outbound {date} multi-airport search failed: {exc}", file=sys.stderr)
            data = fetch_outbound_fallback(api_key, date, adults)

        path = cache_path(save_dir, "outbound", date)
        save_response(path, data)
        by_date[date] = extract_options(data)
    return by_date


def fetch_outbound_fallback(api_key: str, date: str, adults: int) -> Dict[str, Any]:
    """Per-airport-pair searches when comma-separated airports fail."""
    combined: Dict[str, Any] = {"best_flights": [], "other_flights": [], "fallback": True}
    for dep in CHI_AIRPORTS.split(","):
        for arr in CA_AIRPORTS.split(","):
            params = build_one_way_query(dep, arr, date, adults)
            try:
                data = fetch_flights(api_key, params)
            except RuntimeError as exc:
                print(f"  Fallback {dep}->{arr} on {date} failed: {exc}", file=sys.stderr)
                continue
            combined["best_flights"].extend(data.get("best_flights") or [])
            combined["other_flights"].extend(data.get("other_flights") or [])
    return combined


def fetch_return_live(api_key: str, adults: int, save_dir: Path) -> List[Dict[str, Any]]:
    params = build_one_way_query(CA_AIRPORTS, CHI_AIRPORTS, RETURN_DATE, adults)
    try:
        data = fetch_flights(api_key, params)
    except RuntimeError as exc:
        print(f"Return {RETURN_DATE} multi-airport search failed: {exc}", file=sys.stderr)
        data = fetch_return_fallback(api_key, adults)

    path = cache_path(save_dir, "return", RETURN_DATE)
    save_response(path, data)
    return extract_options(data)


def fetch_return_fallback(api_key: str, adults: int) -> Dict[str, Any]:
    combined: Dict[str, Any] = {"best_flights": [], "other_flights": [], "fallback": True}
    for dep in CA_AIRPORTS.split(","):
        for arr in CHI_AIRPORTS.split(","):
            params = build_one_way_query(dep, arr, RETURN_DATE, adults)
            try:
                data = fetch_flights(api_key, params)
            except RuntimeError as exc:
                print(f"  Fallback {dep}->{arr} on {RETURN_DATE} failed: {exc}", file=sys.stderr)
                continue
            combined["best_flights"].extend(data.get("best_flights") or [])
            combined["other_flights"].extend(data.get("other_flights") or [])
    return combined


def load_from_cache(save_dir: Path) -> Tuple[Dict[str, List[Dict[str, Any]]], List[Dict[str, Any]]]:
    missing = [path for path in expected_cache_paths(save_dir) if not path.exists()]
    if missing:
        print("Missing cached response file(s):", file=sys.stderr)
        for path in missing:
            print(f"  {path}", file=sys.stderr)
        print(
            "Run once without --from-cache to fetch and save SerpAPI responses.",
            file=sys.stderr,
        )
        sys.exit(1)

    outbound: Dict[str, List[Dict[str, Any]]] = {}
    for date in OUTBOUND_DATES:
        data = load_response(cache_path(save_dir, "outbound", date))
        outbound[date] = extract_options(data)

    return_data = load_response(cache_path(save_dir, "return", RETURN_DATE))
    return outbound, extract_options(return_data)


def lowest_trip_path(save_dir: Path) -> Path:
    return save_dir / LOWEST_TRIP_FILENAME


def flight_snapshot(option: Dict[str, Any]) -> Dict[str, Any]:
    """Compact flight details for the saved lowest-trip record."""
    segments = []
    for segment in option.get("flights") or []:
        dep = segment.get("departure_airport", {})
        arr = segment.get("arrival_airport", {})
        segments.append(
            {
                "airline": segment.get("airline"),
                "flight_number": segment.get("flight_number"),
                "travel_class": segment.get("travel_class"),
                "duration": segment.get("duration"),
                "departure_airport": {
                    "id": dep.get("id"),
                    "time": dep.get("time"),
                },
                "arrival_airport": {
                    "id": arr.get("id"),
                    "time": arr.get("time"),
                },
            }
        )
    return {
        "price": option.get("price"),
        "total_duration": option.get("total_duration"),
        "flights": segments,
    }


def build_trip_record(
    outbound: Dict[str, Any],
    returning: Dict[str, Any],
    adults: int,
    queried_at: str,
) -> Optional[Dict[str, Any]]:
    outbound_price = outbound.get("price")
    return_price = returning.get("price")
    if not isinstance(outbound_price, (int, float)) or not isinstance(return_price, (int, float)):
        return None
    # API prices are already totals for all adults on each one-way leg.
    party_total = outbound_price + return_price
    return {
        "queried_at": queried_at,
        "adults": adults,
        "outbound": flight_snapshot(outbound),
        "return": flight_snapshot(returning),
        "per_person_total": party_total / adults,
        "party_total": party_total,
    }


def load_lowest_trip(save_dir: Path) -> Optional[Dict[str, Any]]:
    path = lowest_trip_path(save_dir)
    if not path.exists():
        return None
    try:
        return load_response(path)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Warning: could not read {path}: {exc}", file=sys.stderr)
        return None


def save_lowest_trip(save_dir: Path, record: Dict[str, Any]) -> None:
    path = lowest_trip_path(save_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        json.dump(record, file, indent=2)
    print(f"Saved new lowest trip record to {path}")


def print_saved_leg(label: str, option: Dict[str, Any], adults: int) -> None:
    print(style_line(f"{label}:", True))
    print_flight_option(1, option, adults=adults, highlight=True)


def compare_and_maybe_save_lowest(
    current: Dict[str, Any],
    save_dir: Path,
) -> None:
    print("\n=== Lowest trip tracker ===")
    previous = load_lowest_trip(save_dir)
    current_total = current["party_total"]
    adults = current["adults"]

    if previous is None:
        print(
            f"No prior lowest trip on file. "
            f"Saving current total {format_money(current_total)} "
            f"(queried {current['queried_at']})."
        )
        save_lowest_trip(save_dir, current)
        return

    previous_total = previous.get("party_total")
    previous_at = previous.get("queried_at", "unknown")
    if not isinstance(previous_total, (int, float)):
        print("Prior lowest-trip file is missing party_total; saving current run.")
        save_lowest_trip(save_dir, current)
        return

    difference = current_total - previous_total
    print(
        f"Prior lowest total: {format_money(previous_total)} "
        f"for {previous.get('adults', '?')} adult(s) "
        f"(queried {previous_at})"
    )
    print(
        f"Current total:      {format_money(current_total)} "
        f"for {adults} adult(s) "
        f"(queried {current['queried_at']})"
    )

    if difference < 0:
        print(
            style_line(
                f"New low by {format_money(abs(difference))} - updating saved lowest trip.",
                True,
            )
        )
        save_lowest_trip(save_dir, current)
    elif difference > 0:
        print(
            f"Current is {format_money(difference)} higher than the saved low - "
            "keeping the prior lowest trip."
        )
        print_saved_leg("Saved lowest outbound", previous.get("outbound") or {}, previous.get("adults") or adults)
        print_saved_leg("Saved lowest return", previous.get("return") or {}, previous.get("adults") or adults)
        print(
            style_line(
                f"Saved lowest round-trip total: {format_money(previous_total)} "
                f"(queried {previous_at})",
                True,
            )
        )
    else:
        print("Current total matches the saved lowest trip - keeping existing record.")


def print_best_trip_summary(
    best_outbound: List[Dict[str, Any]],
    best_return: List[Dict[str, Any]],
    adults: int,
    save_dir: Path,
) -> None:
    print("\n=== Best trip summary ===")
    print(
        "Best outbound: leave at/after 7:00 AM, arrive before 1:00 PM (cheapest). "
        "Best return: leave at/after 2:00 PM, arrive by 11:00 PM (cheapest)."
    )

    outbound = min(best_outbound, key=option_sort_key) if best_outbound else None
    returning = min(best_return, key=option_sort_key) if best_return else None

    if outbound is None:
        print("No eligible best outbound flight found.")
    else:
        print(style_line("Outbound:", True))
        print_flight_option(1, outbound, adults=adults, highlight=True)

    if returning is None:
        print("No eligible best return flight found.")
    else:
        print(style_line("Return:", True))
        print_flight_option(1, returning, adults=adults, highlight=True)

    if outbound is None or returning is None:
        print("Cannot compute round-trip total without both best legs.")
        return

    queried_at = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    record = build_trip_record(outbound, returning, adults, queried_at)
    if record is None:
        print("Cannot compute round-trip total: missing numeric prices.")
        return

    print(
        style_line(
            f"Round-trip total: {format_money(record['party_total'])} for {adults} adult(s) | "
            f"{format_money(record['per_person_total'])} each",
            True,
        )
    )
    compare_and_maybe_save_lowest(record, save_dir)


def analyze_and_print(
    outbound_by_date: Dict[str, List[Dict[str, Any]]],
    return_options: List[Dict[str, Any]],
    max_results: int,
    adults: int,
    save_dir: Path,
) -> None:
    print("Chicago (ORD/MDW) <-> California (SFO/OAK) [Erin]")
    print(
        f"Economy, nonstop or 1 stop, {adults} adult(s). "
        "Frontier (F9) excluded. "
        "Listed prices are party totals from Google Flights; parentheses show per person."
    )
    print(
        "Outbound and return CA airports can differ "
        "(e.g. fly into SFO, home from OAK). Sum one-way totals for an estimated open-jaw total."
    )
    print(
        "Highlight (bold red): cheapest outbound leaving at/after 7:00 AM and "
        "arriving before 1:00 PM; cheapest return leaving at/after 2:00 PM "
        "and arriving by 11:00 PM."
    )

    all_outbound: List[Dict[str, Any]] = []
    for date in OUTBOUND_DATES:
        all_outbound.extend(outbound_by_date.get(date, []))

    best_outbound = find_cheapest_matching(all_outbound, is_eligible_outbound)
    best_return = find_cheapest_matching(return_options, is_eligible_return)

    for date in OUTBOUND_DATES:
        options = outbound_by_date.get(date, [])
        print_section(
            f"Outbound economy on {date} (ORD/MDW -> SFO/OAK)",
            options,
            max_results,
            adults=adults,
            highlight_options=best_outbound,
        )

    print_section(
        f"All outbound dates combined ({', '.join(OUTBOUND_DATES)})",
        all_outbound,
        max_results,
        adults=adults,
        highlight_options=best_outbound,
    )
    print_section(
        f"Return economy on {RETURN_DATE} (SFO/OAK -> ORD/MDW)",
        return_options,
        max_results,
        adults=adults,
        highlight_options=best_return,
    )
    print_best_trip_summary(best_outbound, best_return, adults, save_dir)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Erin: Search economy flights Chicago (ORD/MDW) to "
            "SFO/OAK (Mar 27 2027, up to 1 stop) and return Apr 4 2027 via SerpAPI."
        )
    )
    parser.add_argument("--adults", type=int, default=4)
    parser.add_argument(
        "--max-results",
        type=int,
        default=0,
        help="Max options to print per section (0 = show all).",
    )
    parser.add_argument(
        "--from-cache",
        action="store_true",
        help="Re-analyze saved JSON responses; do not call SerpAPI.",
    )
    parser.add_argument(
        "--save-dir",
        type=Path,
        default=DEFAULT_SAVE_DIR,
        help=f"Directory for cached JSON responses (default: {DEFAULT_SAVE_DIR})",
    )
    return parser.parse_args()


def main() -> None:
    colorama_init()
    args = parse_args()
    save_dir = args.save_dir.resolve()

    if args.from_cache:
        outbound_by_date, return_options = load_from_cache(save_dir)
        print(f"Loaded cached responses from {save_dir}")
    else:
        save_dir.mkdir(parents=True, exist_ok=True)
        api_key = require_api_key()
        outbound_by_date = fetch_outbound_live(api_key, args.adults, save_dir)
        return_options = fetch_return_live(api_key, args.adults, save_dir)

    analyze_and_print(
        outbound_by_date,
        return_options,
        args.max_results,
        args.adults,
        save_dir,
    )


if __name__ == "__main__":
    main()
