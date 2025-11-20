# download_from_meeo.py
import botocore
import boto3
from botocore import UNSIGNED
from botocore.client import Config
import os

bucket = "meeo-s5p"
prefix_base = "NRTI"   # or "OFFL"
# pick a date prefix (YYYY/MM/DD)
date_prefix = "2025/11/18"   # change as needed

out_dir = "input"
os.makedirs(out_dir, exist_ok=True)

s3 = boto3.client("s3", config=Config(signature_version=UNSIGNED))
prefix = f"{prefix_base}/{date_prefix}/"

print("Listing objects with prefix:", prefix)
resp = s3.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=500)
if "Contents" not in resp:
    print("No objects found for prefix. Try a different date or OFFL prefix.")
    raise SystemExit(1)

for obj in resp["Contents"]:
    key = obj["Key"]
    if "NO2" in key.upper() and key.lower().endswith(".nc"):
        print("Found candidate:", key)
        outpath = os.path.join(out_dir, os.path.basename(key))
        print("Downloading to:", outpath)
        s3.download_file(bucket, key, outpath)
        print("Done")
        raise SystemExit(0)

print("No NO2 .nc found in listing. You can list full prefix to inspect keys.")
for obj in resp["Contents"][:50]:
    print(obj["Key"])
