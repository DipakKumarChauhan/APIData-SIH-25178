# find_and_download_meeo.py
# Scans meeo-s5p NRTI/OFFL for a date range and downloads the first NO2 .nc found.
import os, sys
from datetime import datetime, timedelta
import boto3
from botocore.client import Config
from botocore import UNSIGNED

bucket = "meeo-s5p"
s3 = boto3.client("s3", config=Config(signature_version=UNSIGNED))

out_dir = "input"
os.makedirs(out_dir, exist_ok=True)

# date range to scan (adjust start_date if you want older)
start_date = datetime(2025, 11, 5)
end_date   = datetime(2025, 11, 19)  # exclusive
prefix_bases = ["NRTI", "OFFL"]

def list_prefix(bucket, prefix):
    try:
        resp = s3.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=1000)
        return resp.get("Contents", [])
    except Exception as e:
        print("List error for", prefix, ":", e)
        return []

found = False
for base in prefix_bases:
    d = start_date
    while d < end_date and not found:
        prefix = f"{base}/{d.year:04d}/{d.month:02d}/{d.day:02d}/"
        print("Checking prefix:", prefix)
        objs = list_prefix(bucket, prefix)
        if not objs:
            # print("No objects for", prefix)
            d += timedelta(days=1)
            continue
        # inspect keys for NO2 .nc
        for obj in objs:
            key = obj["Key"]
            if ("no2" in key.lower() or "NO2" in key) and key.lower().endswith(".nc"):
                print("Found candidate:", key)
                outpath = os.path.join(out_dir, os.path.basename(key))
                print("Downloading to:", outpath)
                try:
                    s3.download_file(bucket, key, outpath)
                    print("Downloaded:", outpath)
                    found = True
                    break
                except Exception as ex:
                    print("Download error:", ex)
                    # try next object
        d += timedelta(days=1)
    if found:
        break

if not found:
    print("No NO2 .nc found in the scanned date range and prefixes.")
    print("Try widening the date range (start_date earlier) or check network connectivity.")
else:
    print("Success. Files in ./input:")
    for f in os.listdir(out_dir):
        print(" ", f)
