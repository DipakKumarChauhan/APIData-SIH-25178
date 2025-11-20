# download_s5p_stac.py
import requests, os, sys, json
START = "2025-11-10"
END = "2025-11-12"
BBOX = [76.9, 28.4, 77.5, 28.9]
stac_url = "https://browser.stac.dataspace.copernicus.eu/search"
payload = {
    "collections": ["sentinel-5p-l2-no2-nrti"],
    "datetime": f"{START}T00:00:00Z/{END}T23:59:59Z",
    "bbox": BBOX,
    "limit": 5
}
print("Posting STAC search...", stac_url)
r = requests.post(stac_url, json=payload, timeout=60)
print("HTTP", r.status_code)
text = r.text[:1000]
print("First 1000 chars of response:\n", text)
try:
    data = r.json()
except Exception as e:
    print("Response is not JSON:", e)
    sys.exit(1)

features = data.get("features", [])
print("Found features:", len(features))
if not features:
    sys.exit(1)

# list assets
for i, feat in enumerate(features):
    print("Feature", i)
    for k, v in feat.get("assets", {}).items():
        print("  asset:", k, "->", v.get("href"))
