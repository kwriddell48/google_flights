import argparse
import json
import os
import sys
from pathlib import Path
from datetime import datetime
from typing import Any, Dict, List

from dotenv import load_dotenv  # pyright: ignore[reportMissingImports]
from serpapi import GoogleSearch  # pyright: ignore[reportMissingImports]


EMIRATES_CODE = "EK"
TRAVEL_CLASS_BUSINESS = 3
SORT_BY_PRICE = 2
JSON_OUTPUT_DIR = Path(__file__).resolve().parent.parent / "json_output"

SKIP_MULTI_CITY = True  # SerpAPI multi-city returns incomplete segments; use per-leg queries

DEFAULT_LEGS = [
    {"departure_id": "ORD", "arrival_id": "DXB", "date": "2026-09-13"},
    {"departure_id": "DXB", "arrival_id": "CPT", "date": "2026-09-16"},
    {"departure_id": "JNB", "arrival_id": "ORD", "date": "2026-09-29"},
]


def require_api_key() -> str:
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


def parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def get_layover_minutes(
    arriving_segment: Dict[str, Any],
    departing_segment: Dict[str, Any],
) -> int | None:
    arrival_time = parse_datetime(arriving_segment.get("arrival_airport", {}).get("time"))
    departure_time = parse_datetime(departing_segment.get("departure_airport", {}).get("time"))
    if not arrival_time or not departure_time:
        return None
    return int((departure_time - arrival_time).total_seconds() // 60)


def build_query(
    legs: List[Dict[str, str]],
    adults: int,
    max_price: int,
) -> Dict[str, Any]:
    return {
        "engine": "google_flights",
        "type": 3,  # multi-city
        "multi_city_json": json.dumps(legs),
        "adults": adults,
        "travel_class": TRAVEL_CLASS_BUSINESS,
        "sort_by": SORT_BY_PRICE,
        "currency": "USD",
        "hl": "en",
        "gl": "us",
        "max_price": max_price,
        "include_airlines": EMIRATES_CODE,
        "deep_search": True,
        "show_hidden": True,
        "no_cache": "true",
    }


def build_one_way_query(
    leg: Dict[str, str],
    adults: int,
    max_price: int,
) -> Dict[str, Any]:
    return {
        "engine": "google_flights",
        "type": 2,  # one-way
        "departure_id": leg["departure_id"],
        "arrival_id": leg["arrival_id"],
        "outbound_date": leg["date"],
        "adults": adults,
        "travel_class": TRAVEL_CLASS_BUSINESS,
        "sort_by": SORT_BY_PRICE,
        "currency": "USD",
        "hl": "en",
        "gl": "us",
        "max_price": max_price,
        "include_airlines": EMIRATES_CODE,
        "deep_search": True,
        "show_hidden": True,
        "no_cache": "true",
    }


def fetch_flights(api_key: str, params: Dict[str, Any]) -> Dict[str, Any]:
    response = GoogleSearch({**params, "api_key": api_key}).get_dict()
    error = response.get("error") or response.get("error_message")
    if error:
        print(json.dumps(response, indent=2))
        raise RuntimeError(f"API request failed: {error}")
    return response


def is_emirates_option(option: Dict[str, Any]) -> bool:
    flights = option.get("flights", [])
    if not flights:
        return False
    return all(
        (segment.get("flight_number") or "").startswith(EMIRATES_CODE)
        or "emirates" in (segment.get("airline") or "").lower()
        for segment in flights
    )


def print_segment(segment: Dict[str, Any], indent: str = "   - ") -> None:
    dep = segment.get("departure_airport", {})
    arr = segment.get("arrival_airport", {})
    duration = format_minutes(segment.get("duration"))
    print(
        f"{indent}{segment.get('airline', '?')} {segment.get('flight_number', '?')} | "
        f"{dep.get('id', '?')} {dep.get('time', 'N/A')} -> "
        f"{arr.get('id', '?')} {arr.get('time', 'N/A')} | "
        f"{duration} | {segment.get('travel_class', 'N/A')}"
    )


def split_segments_by_trip_legs(
    option: Dict[str, Any],
    legs: List[Dict[str, str]],
) -> List[List[Dict[str, Any]]]:
    segments = option.get("flights", [])
    grouped_segments: List[List[Dict[str, Any]]] = []
    segment_index = 0

    for leg in legs:
        leg_segments: List[Dict[str, Any]] = []
        while segment_index < len(segments):
            segment = segments[segment_index]
            leg_segments.append(segment)
            segment_index += 1
            arrival_id = segment.get("arrival_airport", {}).get("id")
            if arrival_id == leg["arrival_id"]:
                break
        grouped_segments.append(leg_segments)

    return grouped_segments


def option_has_all_trip_legs(option: Dict[str, Any], legs: List[Dict[str, str]]) -> bool:
    grouped_segments = split_segments_by_trip_legs(option, legs)
    if len(grouped_segments) != len(legs):
        return False

    for leg, leg_segments in zip(legs, grouped_segments):
        if not leg_segments:
            return False
        first_departure = leg_segments[0].get("departure_airport", {}).get("id")
        final_arrival = leg_segments[-1].get("arrival_airport", {}).get("id")
        if first_departure != leg["departure_id"] or final_arrival != leg["arrival_id"]:
            return False

    return True


def print_multi_city_results(
    legs: List[Dict[str, str]],
    options: List[Dict[str, Any]],
    max_results: int,
) -> None:
    print("\n=== Emirates Business Multi-City Search ===")
    for index, leg in enumerate(legs, start=1):
        print(f"Leg {index}: {leg['departure_id']} -> {leg['arrival_id']} on {leg['date']}")
    if not options:
        print("No Emirates business-class multi-city options returned.")
        return

    options.sort(key=lambda option: (option.get("price") or 0, option.get("total_duration") or 0))
    complete = [o for o in options if option_has_all_trip_legs(o, legs)]
    incomplete = [o for o in options if not option_has_all_trip_legs(o, legs)]

    print(f"Total Emirates options: {len(options)} ({len(complete)} complete, {len(incomplete)} incomplete)")
    if complete:
        print(f"Cheapest complete: {format_money(complete[0].get('price'))}")
        print(f"Shortest complete: {format_minutes(min(o.get('total_duration') or 0 for o in complete))}")
    if incomplete:
        print(f"Cheapest incomplete (likely partial API result): {format_money(incomplete[0].get('price'))}")

    for index, option in enumerate(options[:max_results], start=1):
        is_complete = option_has_all_trip_legs(option, legs)
        flag = "" if is_complete else " ⚠ INCOMPLETE"
        print(f"\n{index}.{flag} Price: {format_money(option.get('price'))} | Total: {format_minutes(option.get('total_duration'))}")
        for leg_index, (leg, leg_segments) in enumerate(
            zip(legs, split_segments_by_trip_legs(option, legs)),
            start=1,
        ):
            leg_duration = sum(s.get("duration") or 0 for s in leg_segments)
            print(
                f"   Leg {leg_index}: {leg['departure_id']} -> {leg['arrival_id']} "
                f"on {leg['date']}"
                + (f" | {format_minutes(leg_duration)}" if leg_duration else "")
            )
            if not leg_segments:
                print("     *** No segments (incomplete API result) ***")
                continue
            for seg_index, segment in enumerate(leg_segments):
                print_segment(segment, indent="     - ")
                if seg_index + 1 < len(leg_segments):
                    layover = get_layover_minutes(segment, leg_segments[seg_index + 1])
                    if layover is not None:
                        print(f"       Layover: {format_minutes(layover)}")

    if len(options) > max_results:
        print(f"\n... {len(options) - max_results} more results not shown")


def print_single_leg_results(
    leg_index: int,
    leg: Dict[str, str],
    options: List[Dict[str, Any]],
    max_results: int,
) -> None:
    print(
        f"\n=== Leg {leg_index}: Emirates Business "
        f"{leg['departure_id']} -> {leg['arrival_id']} on {leg['date']} ==="
    )
    if not options:
        print("No Emirates business-class options returned for this leg.")
        return

    options.sort(key=lambda option: (option.get("price") or 0, option.get("total_duration") or 0))
    print(f"Total Emirates options: {len(options)}")
    print(f"Cheapest: {format_money(options[0].get('price'))}")
    print(f"Shortest: {format_minutes(min(option.get('total_duration') or 0 for option in options))}")
    for option_index, option in enumerate(options[:max_results], start=1):
        print(
            f"{option_index}. Price: {format_money(option.get('price'))} | "
            f"Total: {format_minutes(option.get('total_duration'))}"
        )
        segments = option.get("flights", [])
        for segment_index, segment in enumerate(segments):
            print_segment(segment)
            if segment_index + 1 < len(segments):
                layover_minutes = get_layover_minutes(segment, segments[segment_index + 1])
                if layover_minutes is not None:
                    print(f"     Layover: {format_minutes(layover_minutes)}")
    if len(options) > max_results:
        print(f"... {len(options) - max_results} more results not shown")


def print_trip_summary(
    legs: List[Dict[str, str]],
    leg_results: List[List[Dict[str, Any]]],
) -> None:
    print("\n=== Trip Summary (Cheapest Per Leg) ===")
    total = 0
    all_have_results = True
    for leg_index, (leg, options) in enumerate(zip(legs, leg_results), start=1):
        if not options:
            print(f"  Leg {leg_index}: {leg['departure_id']} -> {leg['arrival_id']} — no results")
            all_have_results = False
            continue
        cheapest = options[0]
        price = cheapest.get("price") or 0
        total += price
        print(
            f"  Leg {leg_index}: {leg['departure_id']} -> {leg['arrival_id']} on {leg['date']} | "
            f"{format_money(price)} | {format_minutes(cheapest.get('total_duration'))}"
        )
    if all_have_results:
        print(f"  {'─' * 50}")
        print(f"  Estimated total (2 adults, cheapest per leg): {format_money(total)}")


def print_each_leg_results(
    api_key: str,
    legs: List[Dict[str, str]],
    adults: int,
    max_price: int,
    max_results: int,
    save_json: bool,
    multi_city_price: Any = None,
) -> None:
    if multi_city_price is not None:
        print(f"\nMulti-city price (incomplete): {format_money(multi_city_price)}")
    print("\nSearching each leg separately...")

    leg_results: List[List[Dict[str, Any]]] = []

    for leg_index, leg in enumerate(legs, start=1):
        try:
            data = fetch_flights(api_key, build_one_way_query(leg, adults, max_price))
        except RuntimeError as exc:
            print(
                f"Leg {leg_index} {leg['departure_id']}->{leg['arrival_id']} failed: {exc}",
                file=sys.stderr,
            )
            leg_results.append([])
            continue

        if save_json:
            filename = f"emirates_leg{leg_index}_{leg['departure_id']}_{leg['arrival_id']}_{leg['date']}.json"
            with open(JSON_OUTPUT_DIR / filename, "w", encoding="utf-8") as file:
                json.dump(data, file, indent=2)
            print(f"Saved raw response to {JSON_OUTPUT_DIR / filename}")

        flights = data.get("best_flights", []) + data.get("other_flights", [])
        emirates_options = [option for option in flights if is_emirates_option(option)]
        emirates_options.sort(key=lambda o: (o.get("price") or 0, o.get("total_duration") or 0))
        leg_results.append(emirates_options)
        print_single_leg_results(leg_index, leg, emirates_options, max_results)

    print_trip_summary(legs, leg_results)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Search Emirates business-class flights with SerpAPI.")
    parser.add_argument("--adults", type=int, default=2)
    parser.add_argument("--max-price", type=int, default=20000)
    parser.add_argument("--max-results", type=int, default=10)
    parser.add_argument("--save-json", action="store_true", help="Save raw SerpAPI responses to JSON files.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    JSON_OUTPUT_DIR.mkdir(exist_ok=True)
    api_key = require_api_key()

    if SKIP_MULTI_CITY:
        print_each_leg_results(
            api_key,
            DEFAULT_LEGS,
            args.adults,
            args.max_price,
            args.max_results,
            args.save_json,
        )
        return

    params = build_query(
        legs=DEFAULT_LEGS,
        adults=args.adults,
        max_price=args.max_price,
    )
    try:
        data = fetch_flights(api_key, params)
    except RuntimeError as exc:
        print(f"Multi-city search failed: {exc}", file=sys.stderr)
        print_each_leg_results(
            api_key,
            DEFAULT_LEGS,
            args.adults,
            args.max_price,
            args.max_results,
            args.save_json,
        )
        return

    if args.save_json:
        filename = "emirates_multi_city.json"
        with open(JSON_OUTPUT_DIR / filename, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=2)
        print(f"Saved raw response to {JSON_OUTPUT_DIR / filename}")

    flights = data.get("best_flights", []) + data.get("other_flights", [])
    emirates_options = [option for option in flights if is_emirates_option(option)]

    # Sanity check: if multi-city price is less than any single-leg cheapest, it's bogus
    cheapest_multi = emirates_options[0].get("price") if emirates_options else None
    print_multi_city_results(DEFAULT_LEGS, emirates_options, args.max_results)

    if not any(option_has_all_trip_legs(option, DEFAULT_LEGS) for option in emirates_options):
        print(
            "\nThe multi-city response did not include complete segments for all "
            "three requested legs."
        )
        print_each_leg_results(
            api_key,
            DEFAULT_LEGS,
            args.adults,
            args.max_price,
            args.max_results,
            args.save_json,
            cheapest_multi,
        )


if __name__ == "__main__":
    main()
