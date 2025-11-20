#!/usr/bin/env python3
"""
fetch_delhi_openaq.py

Discover OpenAQ v3 locations in Delhi bbox, list parameters, filter recent stations,
and download measurements per sensor. Saves CSVs and a combined Parquet.

Requirements:
  pip install python-dotenv requests pandas pyarrow

Place your OPENAQ_API_KEY in a .env file in the same folder:
  OPENAQ_API_KEY=your_key_here

Run:
  python3 fetch_delhi_openaq.py
"""
import os
import time
import math
import requests
import pandas as pd
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
from pprint import pprint

load_dotenv()

BASE = "https://api.openaq.org/v3"
API_KEY = os.getenv("OPENAQ_API_KEY")
HEADERS = {"X-API-Key": API_KEY} if API_KEY else {}
MAX_LIMIT = 1000
SLEEP = 0.25  # seconds between page requests

# Delhi bbox (lon_min, lat_min, lon_max, lat_max)
BBOX = (76.83, 28.40, 77.35, 28.88)

# number of days to consider a station "recent" (change as needed)
RECENT_DAYS = 365

OUT_DIR = "openaq_delhi_out"
os.makedirs(OUT_DIR, exist_ok=True)


def safe_get(path, params=None):
    url = f"{BASE}{path}"
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=30)
    except Exception as e:
        print("Request error:", e)
        return None
    print("REQUEST:", r.url)
    if r.status_code >= 400:
        print("HTTP", r.status_code)
        try:
            pprint(r.json())
        except:
            print(r.text[:1000])
        return None
    try:
        return r.json()
    except Exception as e:
        print("JSON decode error:", e)
        return None


def fetch_paged(path, extra_params=None, results_key="results"):
    page = 1
    all_items = []
    while True:
        params = {"limit": MAX_LIMIT, "page": page}
        if extra_params:
            params.update(extra_params)
        resp = safe_get(path, params=params)
        if not resp:
            break
        items = resp.get(results_key) or []
        print(f"Page {page} fetched, items: {len(items)}")
        all_items.extend(items)
        if len(items) < MAX_LIMIT:
            break
        page += 1
        time.sleep(SLEEP)
    return all_items


def discover_locations_by_bbox(bbox, country="IN", limit_per_page=MAX_LIMIT):
    lon_min, lat_min, lon_max, lat_max = bbox
    bbox_str = f"{lon_min},{lat_min},{lon_max},{lat_max}"
    print("Searching locations with bbox:", bbox_str)
    params = {"bbox": bbox_str, "country": country}
    return fetch_paged("/locations", extra_params=params)


def parse_iso(dt_str):
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    except Exception:
        try:
            return datetime.strptime(dt_str, "%Y-%m-%dT%H:%M:%S%z")
        except Exception:
            return None


def is_recent(dt_obj, days=RECENT_DAYS):
    if not dt_obj:
        return False
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    return dt_obj >= cutoff


def fetch_sensor_timeseries(sensor_id):
    # try /sensors/{id}/measurements with pagination
    path = f"/sensors/{sensor_id}/measurements"
    rows = fetch_paged(path)
    if rows:
        return rows
    # fallback to generic /measurements?sensor_id=
    print("Sensor endpoint empty; falling back to /measurements?sensor_id= ...")
    rows2 = fetch_paged("/measurements", extra_params={"sensor_id": sensor_id})
    return rows2


def main():
    if not API_KEY:
        print("Warning: OPENAQ_API_KEY not set. Put it in .env or environment.")
    else:
        print("OPENAQ API key found (not printing).")

    # 1) discover locations
    locations = discover_locations_by_bbox(BBOX)
    if not locations:
        print("No locations returned for bbox - aborting.")
        return

    # Save all discovered location meta
    df_locs = pd.json_normalize(locations)
    df_locs.to_csv(os.path.join(OUT_DIR, "locations_all.csv"), index=False)
    print(f"Saved {len(df_locs)} discovered locations -> locations_all.csv")

    # 2) inspect and prepare station summary
    stations = []
    for loc in locations:
        loc_id = loc.get("id")
        name = loc.get("name")
        city = loc.get("city") or loc.get("locality") or ""
        country = loc.get("country", {}).get("code")
        coords = loc.get("coordinates") or {}
        lat = coords.get("latitude")
        lon = coords.get("longitude")
        dt_last_raw = None
        dt_last = None
        if loc.get("datetimeLast"):
            # datetimeLast may be dict {'utc':..., 'local':...}
            dt_last_raw = loc["datetimeLast"].get("utc") if isinstance(loc["datetimeLast"], dict) else loc.get("datetimeLast")
            dt_last = parse_iso(dt_last_raw)
        params = []
        # sensors may be list with parameter dicts or parameter objects
        if loc.get("sensors"):
            for s in loc["sensors"]:
                p = None
                if isinstance(s.get("parameter"), dict):
                    p = s["parameter"].get("name")
                elif isinstance(s.get("parameter"), str):
                    p = s.get("parameter")
                # also sometimes 'parameter' field is missing and 'name' contains 'pm25 µg/m³'
                if not p:
                    # try to infer from sensor name
                    name_s = s.get("name", "")
                    if "pm25" in name_s.lower():
                        p = "pm25"
                    elif "no2" in name_s.lower():
                        p = "no2"
                    elif "o3" in name_s.lower():
                        p = "o3"
                    elif "pm10" in name_s.lower():
                        p = "pm10"
                    elif "hcho" in name_s.lower() or "formaldehyde" in name_s.lower():
                        p = "hcho"
                params.append({"sensor_id": s.get("id"), "parameter": p})
        stations.append({
            "id": loc_id,
            "name": name,
            "city": city,
            "country": country,
            "lat": lat,
            "lon": lon,
            "datetimeLast_raw": dt_last_raw,
            "datetimeLast": dt_last,
            "is_recent": is_recent(dt_last),
            "parameters": params
        })

    df_st = pd.DataFrame(stations)
    df_st.to_csv(os.path.join(OUT_DIR, "stations_summary_all.csv"), index=False)
    print(f"Saved stations summary -> stations_summary_all.csv (rows: {len(df_st)})")

    # 3) filter recent stations
    df_recent = df_st[df_st["is_recent"] == True].copy()
    df_recent.to_csv(os.path.join(OUT_DIR, "stations_recent.csv"), index=False)
    print(f"Stations with datetimeLast within {RECENT_DAYS} days: {len(df_recent)} -> stations_recent.csv")

    # 4) attempt to fetch measurements for recent stations first; if none recent, fallback to all stations
    to_fetch = df_recent if not df_recent.empty else df_st
    print("Number of stations to fetch sensors for:", len(to_fetch))

    all_measurements = []
    for _, row in to_fetch.iterrows():
        loc_id = int(row["id"])
        name = row["name"]
        params_list = row["parameters"] or []
        print(f"\n=== Station {loc_id} : {name} ===")
        if not params_list:
            print("No sensors listed for this station; skipping.")
            continue
        # fetch per sensor
        for s in params_list:
            sensor_id = s.get("sensor_id")
            parameter = s.get("parameter")
            if not sensor_id:
                continue
            print(f"Fetching sensor id {sensor_id} (parameter {parameter}) ...")
            rows = fetch_sensor_timeseries(sensor_id)
            print("Fetched rows:", len(rows))
            # normalize and attach metadata
            for r in rows:
                r["_station_id"] = loc_id
                r["_station_name"] = name
                r["_sensor_parameter"] = parameter
            all_measurements.extend(rows)
            # save per-sensor partial file if you want (optional)
            if rows:
                df_tmp = pd.json_normalize(rows)
                fname = os.path.join(OUT_DIR, f"sensor_{sensor_id}_sample.csv")
                df_tmp.to_csv(fname, index=False)
                print("Saved sample rows ->", fname)
            # small delay between sensors to be polite
            time.sleep(SLEEP)

    # 5) save combined results if any
    if all_measurements:
        df_all = pd.json_normalize(all_measurements)
        out_parquet = os.path.join(OUT_DIR, "delhi_measurements.parquet")
        df_all.to_parquet(out_parquet, index=False)
        df_all.to_csv(os.path.join(OUT_DIR, "delhi_measurements.csv"), index=False)
        print(f"Saved combined measurements: rows={len(df_all)} -> {out_parquet} and CSV")
    else:
        print("No measurements downloaded for selected stations/sensors. You still have the stations CSVs to inspect.")

    print("\nDONE. Inspect the files in the folder:", OUT_DIR)
    print("If you want, I can now:")
    print(" - run a bbox search for a slightly larger area (NCR) to find more stations")
    print(" - change RECENT_DAYS to 180 to be stricter")
    print(" - fetch measurements only for specific pollutant names (no2, pm25, pm10, o3, hcho)")
    print("Tell me which one next and I'll provide the exact edit.")
    

if __name__ == "__main__":
    main()
