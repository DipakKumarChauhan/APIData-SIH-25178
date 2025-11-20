# gee_download_s5p_no2.py
import ee, json, os, sys
from datetime import datetime

# Initialize (run earthengine authenticate first if not done)
ee.Initialize(project='sih-25178')

# CONFIG
bbox = [76.9, 28.4, 77.5, 28.9]   # West, South, East, North (Delhi + buffer)
start_date = '2025-11-10'
end_date   = '2025-11-12'         # exclusive end in filterDate
out_dir = "input"
os.makedirs(out_dir, exist_ok=True)
scale_m = 1000   # meters per pixel ~ 1 km; adjust to 100 or 500 for higher res (slower & larger)

# Try common S5P L3 collections (catalog names sometimes vary)
# I provide two fallbacks; try the first and fall back to second if it errors.
collections_to_try = [
    'COPERNICUS/S5P/NRTI/L3_NO2',   # often NRTI L3
    'COPERNICUS/S5P/OFFL/L3_NO2',   # offline L3
    'COPERNICUS/S5P/NRTI/L3'        # general
]

img = None
for coll in collections_to_try:
    try:
        col = ee.ImageCollection(coll).filterDate(start_date, end_date)
        # list bands to inspect
        first = col.first()
        if first is None:
            print(f"No images in collection {coll} for date range")
            continue
        print("Trying collection:", coll)
        # Try to select tropospheric column or NO2 band variants
        possible_bands = ['NO2_column_number_density',
                          'tropospheric_NO2_column_number_density',
                          'NO2_column', 'tropospheric_NO2_column']
        bands = first.bandNames().getInfo()
        print("Bands available:", bands)
        # pick best band present
        chosen_band = None
        for b in possible_bands:
            if b in bands:
                chosen_band = b
                break
        if chosen_band is None:
            # If no expected band, use first band
            chosen_band = bands[0]
            print("Using first available band:", chosen_band)
        img = col.select(chosen_band).mean().clip(ee.Geometry.Rectangle(bbox))
        band_name = chosen_band
        break
    except Exception as e:
        print("Collection error:", coll, e)
        continue

if img is None:
    print("Failed to find a suitable S5P L3 collection. Try GEE code editor to inspect catalog names.")
    sys.exit(1)

# Build download URL (small-ish region recommended)
geom = ee.Geometry.Rectangle(bbox)
region = geom.bounds().getInfo()['coordinates']  # polygon coords

params = {
    'region': json.dumps(region),
    'scale': scale_m,
    'crs': 'EPSG:4326',
    'fileFormat': 'GeoTIFF'
}

# create temporary filename
timestamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
out_filename = os.path.join(out_dir, f"s5p_no2_{start_date}_{end_date}_{scale_m}m_{timestamp}.tif")

# generate download URL
try:
    url = img.getDownloadURL(params)
    print("Download URL (use curl or browser):")
    print(url)
    print("\nUse this to download locally to file:")
    print(f"curl -L \"{url}\" -o {out_filename}")
    print("\nAfter download, inspect with: ncdump or rasterio")
except Exception as e:
    print("Failed to generate download URL:", e)
    print("Consider exporting to Drive/Cloud from GEE or using Code Editor.")
    sys.exit(1)
