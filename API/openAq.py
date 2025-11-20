#!/usr/bin/env python3
import os, requests, pandas as pd
from pprint import pprint
from dotenv import load_dotenv
load_dotenv()

BASE = "https://api.openaq.org/v3"
API_KEY = os.getenv("OPENAQ_API_KEY")
HEADERS = {"X-API-Key": API_KEY} if API_KEY else {}

def safe_get(path, params=None):
    url = f"{BASE}{path}"
    r = requests.get(url, params=params, headers=HEADERS, timeout=15)
    print("\nREQUEST:", r.url)
    if r.status_code >= 400:
        print("HTTP", r.status_code)
        try:
            pprint(r.json())
        except:
            print(r.text[:1000])
        return None
    return r.json()

def find_india_locations(query="delhi", limit=100):
    # restrict to country=IN so we only get Indian locations
    params = {"country": "IN", "limit": limit, "page": 1}
    # also try adding city param (exact match) if needed
    params["q"] = query  # q is a more general query/search field
    resp = safe_get("/locations", params=params)
    if not resp:
        return []
    return resp.get("results", [])

def get_location_by_id(loc_id):
    return safe_get(f"/locations/{loc_id}")

def get_measurements_by_location(location_id, parameter=None, limit=200):
    params = {"location_id": location_id, "limit": limit}
    if parameter:
        params["parameter"] = parameter
    return safe_get("/measurements", params=params)

def get_latest_for_location(location_id, limit=100):
    # location latest (path) — useful if /measurements returns nothing
    return safe_get(f"/locations/{location_id}/latest", params={"limit": limit})

def main():
    if not API_KEY:
        print("WARNING: OPENAQ_API_KEY not set. Set it in .env or environment before running.")
    else:
        print("OPENAQ key present (won't print the value).")

    # 1) Discover locations restricted to India
    locs = find_india_locations(query="delhi", limit=200)
    if not locs:
        print("No India locations found for 'delhi'. Try removing country filter or using bbox/coordinates.")
        return

    print(f"\nFound {len(locs)} location objects. Inspecting top 10 for nice matches...\n")
    for l in locs[:10]:
        # print a compact summary but show the full dict if you want
        print("id:", l.get("id"),
              "| name:", l.get("name"),
              "| city:", l.get("city"),
              "| country:", l.get("country"),
              "| parameters:", [p.get("id") if isinstance(p, dict) else p for p in l.get("parameters", [])])
        # if you want to see complete object uncomment:
        # pprint(l); input("press enter to continue...")

    # 2) choose candidate: prefer a location whose city contains 'Delhi' or name contains 'Delhi'
    candidate = None
    for l in locs:
        name = (l.get("name") or "").lower()
        city = (l.get("city") or "").lower()
        if "delhi" in name or "delhi" in city:
            candidate = l
            break

    if not candidate:
        print("\nNo location had 'delhi' in name/city. Picking the first India location as fallback.")
        candidate = locs[0]

    loc_id = candidate.get("id")
    print("\nSelected candidate id:", loc_id)
    pprint(candidate)

    # 3) Try /locations/{id} to confirm
    print("\nFetching /locations/{id} to confirm the record:")
    loc_full = get_location_by_id(loc_id)
    if loc_full:
        pprint(loc_full)

    # 4) Try measurements for that location id (parameter optional)
    print("\nTrying /measurements?location_id=... for parameter 'no2' (if supported):")
    meas = get_measurements_by_location(loc_id, parameter="no2", limit=200)
    if meas and meas.get("results"):
        print("Got measurements count:", len(meas.get("results")))
        df = pd.json_normalize(meas["results"])
        print(df.columns.tolist())
        print(df.head().to_string())
        df.to_csv("openaq_v3_sample.csv", index=False)
        print("Saved openaq_v3_sample.csv")
        return
    else:
        print("No measurements returned via /measurements for this id (or endpoint returned 404).")

    # 5) fallback: try location latest path (some servers expose latest measurements at this path)
    print("\nTrying /locations/{id}/latest ...")
    latest = get_latest_for_location(loc_id)
    if latest and latest.get("results"):
        print("Latest results count:", len(latest.get("results")))
        df2 = pd.json_normalize(latest["results"])
        print(df2.head().to_string())
        df2.to_csv("openaq_v3_latest.csv", index=False)
        print("Saved openaq_v3_latest.csv")
        return
    else:
        print("No latest measurements either. This location may be metadata-only or currently without data.")

    print("\nIf you still expect data, try these next steps:")
    print(" - Inspect the 'results' objects above (pprint) to find a location with 'id' 8118 (example ID for New Delhi in docs).")
    print(" - Try searching with bbox (lat/lon box) or coordinates near New Delhi.")
    print(" - Remove parameter filtering (parameter=None) to see if any data exists at all for the location.")
    print(" - Confirm your API key is not restricted by project/account settings (some keys are limited to certain datasets).")

if __name__ == '__main__':
    main()
