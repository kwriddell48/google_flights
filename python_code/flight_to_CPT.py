from serpapi import GoogleSearch
#import json
from colorama import Fore, Style

import os
import json

def clear():
    os.system('cls' if os.name == 'nt' else 'clear')


# Initialize Amadeus API client
#apiKey = "e3440f89471de021b3a82cc88f7b814dbd8349f92c76e1f49bf5698381b90ac3"
apiKey = "cb03a814e6a7840d8cfd7dd20460677197d9189e6ef805970b8c5fa4daaeb943"
type_of_flight = 2 # 1 - round trip, 2=one way, 3=multi
stops_of_flight =2 # 1= non-stop 2=2 stops 3=2+ stops
threshold = 18300.00
max_price = 20000

def parse_price(price_str):
    """Convert '$1,234' or 'USD 567' etc. to an integer."""
    if not price_str or price_str == "N/A":
        return None
    digits = ''.join(ch for ch in price_str if ch.isdigit())
    return int(digits) if digits else None

def format_money(amount, currency="$"):
    """
    Format a number as currency with thousands separators and 2 decimal places.
    :param amount: Numeric value of the money
    :param currency: Currency code (e.g., 'USD', 'ZAR', 'EUR')
    :return: String formatted as currency
    """
    try:
        return f"{currency}{amount:,.2f}"
    except (TypeError, ValueError):
        return f"{currency} 0.00"

def format_duration(total_minutes):
    """
    Convert a flight duration in minutes to 'Xh Ym' format.
    Example: 185 -> '3h 5m'
    """
    if total_minutes is None:
        return "N/A"
    try:
        hours = total_minutes // 60
        minutes = total_minutes % 60
        return f"{hours}h {minutes}m"
    except Exception:
        return "N/A"
def print_layovers(layovers,emph,reset):
    """
    Prints layover durations in hours and minutes.
    :param layovers: List of layover dicts with keys 'duration', 'name', and 'id'
    """
    for i, layover in enumerate(layovers, start=1):
        minutes_total = layover.get("duration", 0)
        hours = minutes_total // 60
        minutes = minutes_total % 60
        airport_name = layover.get("name", "Unknown Airport")
        airport_id = layover.get("id", "???")
        
        print(f"{emph}\tLayover {i}: {hours}h {minutes}m at {airport_name} ({airport_id}){reset}")

    
def print_flight_details(xresults):
    """
    Prints flight options from SerpAPI Google Flights results
    on a single line with: price | dep date/time | arr date/time | duration | route.
    Does not use 'legs' or 'segments'.
    """
    xflights = xresults.get("best_flights", []) or xresults.get("other_flights", [])

    for i, flight in enumerate(xflights, start=1):
        price = flight.get("price", 0)
        duration = flight.get("total_duration", 0)

        route_airports = []
        dep_time = arr_time = "N/A"

        for idx, hop in enumerate(flight.get("flights", [])):
            dep_airport = hop.get("departure_airport", {}).get("id", "")
            arr_airport = hop.get("arrival_airport", {}).get("id", "")
            if dep_airport:
                route_airports.append(dep_airport)
            if arr_airport:
                route_airports.append(arr_airport)
            flight_number = hop.get("flight_number", "")

            if idx == 0:
                dep_time = hop.get("departure_airport", {}).get("time", "N/A")
            if idx == len(flight.get("flights", [])) - 1:
                arr_time = hop.get("arrival_airport", {}).get("time", "N/A")

        # Deduplicate while preserving order
        seen = set()
        route_airports = [x for x in route_airports if not (x in seen or seen.add(x))]
        route_str = " → ".join(route_airports)

        formatted_durration = format_duration(duration)
        formatted_price = format_money(price)

        # --- NEW EMPHASIS LOGIC ---
        # numeric_price = parse_price(price)
        if price <= threshold:
            # Highlight expensive flights in red
            emph = Fore.RED + Style.BRIGHT
            reset = Style.RESET_ALL
        else:
            emph = reset = ""

        print(f"{emph}Option {i}: {formatted_price} | {dep_time} → {arr_time} | "
              f"{formatted_durration} | {route_str} | {flight_number}{reset}")

#print(f"Option {i}: {formatted_price} | {dep_time} → {arr_time} | {formatted_durration} | {route_str} | {flight_number}")
        layovers = flight.get("layovers", "N/A")
        if layovers != "N/A":
            print_layovers(layovers, emph, reset)


def search_flights(xdate):
    params = {
        "engine": "google_flights",
        "departure_id": "ORD",  # Chicago O'Hare
        "arrival_id": "CPT",    # Cape Town International
        "departure_date": xdate,
        "outbound_date": xdate,
        "return_date": "",  # One-way
        "adults": "2",
        "travel_class": 3, #1 - Economy (default) 2 - Premium economy 3 - Business 4 - First
        "layover_min": "2h",
        "max_duration": 1980,     # 33h
        "layover_duration": "180,600",
        "intermediate_airports": [
            "LHR", "CDG", "AMS", "DXB", "ZRH", "FRA", "MUC",
            "IST", "MAD", "BCN", "LIS", "FCO", "BRU", "VIE", "CPH",
        ],
        "currency": "USD",
        "hl": "en",
        "gl": "us",
        "bags": 1,
        "stops": stops_of_flight,  # 1= non-stop 2=2 stops 3=2+ stops    
        "type": type_of_flight,  # 1 - round trip, 2=one way, 3=multi
        "no_cash": "true",                # Exclude non-cash (e.g. points/miles) results
        "sort_by": 2, #price
        "deep_search": "true",
        "show_hidden": "true",
        "max_price": max_price,
        "api_key": apiKey  # Replace with your real key
    }

    search = GoogleSearch(params)
    results = search.get_dict()
    #print(json.dumps(results))
    print("<<<<<<<<<<<<<<<<<<< " + xdate)
    # Extracting flights
    flights = results.get("best_flights", []) or results.get("other_flights", [])

    if flights:
        print_flight_details(results)
           
    else:
        print("No matching flights found.")
        print(json.dumps(results,indent=2))
    
# usage
clear()

print(" ")
print(" ")
search_flights("2026-09-13")    
search_flights("2026-09-14")
search_flights("2026-09-15")
#search_flights("2026-09-16")
#search_flights("2026-09-17")