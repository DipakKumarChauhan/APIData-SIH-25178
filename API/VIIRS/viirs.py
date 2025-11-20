import os
import requests
import pandas as pd
import io
import json
from datetime import datetime
from dotenv import load_dotenv

# Load environment variables from .env
load_dotenv()
MAP_KEY = os.getenv("FIRMS_MAP_KEY")

if MAP_KEY is None:
    raise SystemExit("❌ FIRMS_MAP_KEY not found in .env")

# Optional spatial
try:
    import geopandas as gpd
    from shapely.geometry import Point
    HAS_GPD = True
except Exception:
    HAS_GPD = False

# FIRMS API template
FIRMS_AREA_URL = "https://firms.modaps.eosdis.nasa.gov/api/area/csv/{map_key}/{source}/{bbox}/{day_range}"

# Delhi bounding box (west, south, east, north)
DELHI_BBOX = "76.84,28.40,77.38,28.94"

def fetch_viirs_delhi(source="VIIRS_SNPP_NRT", day_range=3, date=None):
    url = FIRMS_AREA_URL.format(
        map_key=MAP_KEY,
        source=source,
        bbox=DELHI_BBOX,
        day_range=day_range
    )

    if date:
        url += f"/{date}"

    print("Requesting:", url)
    r = requests.get(url, timeout=60)
    r.raise_for_status()

    df = pd.read_csv(io.BytesIO(r.content))
    return df


def df_to_geojson(df, lon_col="longitude", lat_col="latitude"):
    if HAS_GPD:
        gdf = gpd.GeoDataFrame(df, geometry=[Point(xy) for xy in zip(df[lon_col], df[lat_col])])
        gdf.crs = "EPSG:4326"
        return json.loads(gdf.to_json())
    else:
        features = []
        for _, row in df.iterrows():
            props = row.drop([lon_col, lat_col]).to_dict()
            features.append({
                "type": "Feature",
                "properties": props,
                "geometry": {"type": "Point", "coordinates": [row[lon_col], row[lat_col]]}
            })
        return {"type": "FeatureCollection", "features": features}


if __name__ == "__main__":
    SOURCE = "VIIRS_SNPP_NRT"  # you can change to VIIRS_NOAA20_NRT or VIIRS_SNPP_SP
    DAY_RANGE = 7              # last 7 days

    df = fetch_viirs_delhi(SOURCE, DAY_RANGE)

    print(f"Fetched {len(df)} rows")
    print(df.head())

    timestamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    base_name = f"viirs_delhi_{SOURCE}_{timestamp}"

    # Save CSV
    csv_path = base_name + ".csv"
    df.to_csv(csv_path, index=False)
    print("Saved CSV →", csv_path)

    # Save GeoJSON
    geojson_data = df_to_geojson(df)
    geojson_path = base_name + ".geojson"
    with open(geojson_path, "w") as f:
        json.dump(geojson_data, f)

    print("Saved GeoJSON →", geojson_path)
