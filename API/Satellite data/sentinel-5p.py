#!/usr/bin/env python3
"""
tropomi_l2_to_grid.py
Ingest Sentinel-5P L2 NO2 NetCDF(s), apply QA/cloud masks, and remap to a regular lat/lon grid (0.01°).
Outputs: Zarr store (time, lat, lon) and optionally GeoTIFF per time slice.

Usage:
  python tropomi_l2_to_grid.py --files S5P_*.nc --out zarr_output.zarr --bbox 76.9 28.4 77.5 28.9 --res 0.01

Author: ChatGPT (assistant)
"""

import os
import sys
import argparse
import logging
from glob import glob
from datetime import datetime
import numpy as np
import xarray as xr
import dask.array as da
from pyresample import geometry, kd_tree
import rioxarray
import rasterio
from rasterio.transform import from_origin
from tqdm import tqdm

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger("tropomi2grid")

# ----------------------
# Utilities
# ----------------------
def parse_args():
    p = argparse.ArgumentParser(description="Regrid TROPOMI L2 NO2 to regular lat/lon grid")
    p.add_argument("--files", nargs="+", required=True,
                   help="List of TROPOMI L2 NetCDF files or glob (quote the glob)")
    p.add_argument("--out", required=True, help="Output Zarr store path (e.g. /data/tropomi_delhi.zarr)")
    p.add_argument("--var", default="tropospheric_NO2_column", help="Variable name in L2 file")
    p.add_argument("--qa", default="qa_value", help="QA variable name")
    p.add_argument("--cloud", default="cloud_fraction", help="Cloud fraction var name (if available)")
    p.add_argument("--qa-thresh", type=float, default=0.5, help="Minimum acceptable QA value")
    p.add_argument("--cloud-thresh", type=float, default=0.3, help="Max acceptable cloud fraction")
    p.add_argument("--bbox", nargs=4, type=float, metavar=('W','S','E','N'),
                   default=[76.9, 28.4, 77.5, 28.9],
                   help="Bounding box W S E N (default: Delhi bbox + buffer)")
    p.add_argument("--res", type=float, default=0.01, help="Grid resolution in degrees (default 0.01)")
    p.add_argument("--radius_km", type=float, default=5.0, help="Radius of influence for resampling (km)")
    p.add_argument("--to-geotiff", action="store_true", help="Also write GeoTIFF files (one per input file)")
    p.add_argument("--overwrite", action="store_true", help="Overwrite output zarr if exists")
    return p.parse_args()

# ----------------------
# Main processing functions
# ----------------------
def make_target_area(bbox, res_deg):
    """
    Create pyresample AreaDefinition for a regular lat/lon grid.
    bbox: (W,S,E,N)
    res_deg: grid resolution in degrees
    """
    west, south, east, north = bbox
    lons = np.arange(west + res_deg/2.0, east, res_deg)
    lats = np.arange(north - res_deg/2.0, south, -res_deg)
    ncols = lons.size
    nrows = lats.size
    logger.info(f"Target grid: nrows={nrows}, ncols={ncols}, res={res_deg}")
    # area_id, description, proj_dict, width, height, llcorner, urcorner
    area_id = "target_latlon"
    proj_dict = {'proj': 'latlong'}
    area_def = geometry.AreaDefinition(area_id, "latlon grid", "latlon",
                                       proj_dict, ncols, nrows, (west, south, east, north))
    return area_def, lats, lons

def load_swath_coords(ds):
    """
    TROPOMI L2 swath usually has 2D lat/lon arrays. This returns flattened lat/lon and index map.
    """
    # Attempt common naming patterns
    lat = None
    lon = None
    for candidate in ["latitude", "lat", "latitude_bounds", "latitudes"]:
        if candidate in ds:
            lat = ds[candidate].values
            break
    for candidate in ["longitude", "lon", "longitudes"]:
        if candidate in ds:
            lon = ds[candidate].values
            break
    if lat is None or lon is None:
        raise ValueError("Could not find lat/lon arrays in dataset. Keys: " + ", ".join(ds.data_vars.keys()))
    return lat, lon

def read_variable(ds, varname):
    # Support variables that may be under group or different names
    if varname in ds:
        return ds[varname].values
    # try with attrs/variants
    for k in ds.data_vars:
        if varname.lower() in k.lower():
            return ds[k].values
    raise KeyError(f"Variable {varname} not found. Available: {list(ds.data_vars.keys())}")

def mask_and_flatten(var_arr, qa_arr=None, cloud_arr=None, qa_thresh=0.5, cloud_thresh=0.3):
    """
    var_arr, qa_arr, cloud_arr are 2D arrays (swath shape). Returns 1D arrays of vals, lats, lons and mask.
    """
    mask = np.ones_like(var_arr, dtype=bool)
    if qa_arr is not None:
        mask = mask & (qa_arr >= qa_thresh)
    if cloud_arr is not None:
        mask = mask & (cloud_arr <= cloud_thresh)
    # Remove nan values
    mask = mask & np.isfinite(var_arr)
    return mask

def regrid_swath_to_grid(src_lats, src_lons, src_vals, target_area, radius_of_influence_km=5.0):
    """
    Resample flattened (1D) swath arrays to target_area using pyresample.kd_tree.resample_nearest.
    src_lats, src_lons: 1D arrays in degrees
    src_vals: 1D values
    target_area: pyresample AreaDefinition
    returns: 2D array (nrows x ncols) with np.nan where no data
    """
    swath_def = geometry.SwathDefinition(lons=src_lons, lats=src_lats)
    radius_m = radius_of_influence_km * 1000.0
    logger.debug(f"Resampling with radius {radius_m} m")
    result = kd_tree.resample_nearest(src_swath_def=swath_def,
                                      trg_area_def=target_area,
                                      data=src_vals,
                                      radius_of_influence=radius_m,
                                      fill_value=np.nan)
    return result

# ----------------------
# High-level pipeline
# ----------------------
def process_single_file(ncfile, varname, qa_name, cloud_name, qa_thresh, cloud_thresh, target_area, lats_1d, lons_1d, radius_km):
    logger.info(f"Processing file: {ncfile}")
    ds = xr.open_dataset(ncfile, mask_and_scale=True)
    # load coords (2D)
    src_lat, src_lon = load_swath_coords(ds)
    # pick variable, qa, cloud if present
    try:
        var = read_variable(ds, varname)
    except Exception as e:
        logger.error(f"Cannot read variable {varname}: {e}")
        ds.close()
        raise
    qa = None
    cloud = None
    if qa_name in ds:
        qa = ds[qa_name].values
    else:
        # attempt variants
        for k in ds.variables:
            if 'qa' in k.lower():
                qa = ds[k].values
                logger.info(f"Using QA var {k}")
                break
    if cloud_name in ds:
        cloud = ds[cloud_name].values
    else:
        for k in ds.variables:
            if 'cloud' in k.lower():
                cloud = ds[k].values
                logger.info(f"Using cloud var {k}")
                break

    # mask
    mask = mask_and_flatten(var, qa, cloud, qa_thresh, cloud_thresh)
    # flatten
    flat_vals = var[mask]
    flat_lats = src_lat[mask]
    flat_lons = src_lon[mask]

    if flat_vals.size == 0:
        logger.warning("No valid pixels after QA/cloud masking")
        ds.close()
        return None, None

    # resample
    grid = regrid_swath_to_grid(flat_lats, flat_lons, flat_vals, target_area, radius_km)
    ds.close()
    return grid, (flat_lats.size)

def main():
    args = parse_args()
    # expand globs in files
    files = []
    for f in args.files:
        files.extend(sorted(glob(f)))
    if len(files) == 0:
        logger.error("No files matched")
        sys.exit(1)

    if os.path.exists(args.out) and not args.overwrite:
        logger.error(f"Output {args.out} exists. Use --overwrite to replace.")
        sys.exit(1)
    if os.path.exists(args.out) and args.overwrite:
        logger.info("Overwriting existing output")
        try:
            import shutil
            shutil.rmtree(args.out)
        except Exception as e:
            logger.error(f"Failed to remove existing output: {e}")

    # Make target grid area and lat/lon arrays
    target_area, lats, lons = make_target_area(args.bbox, args.res)

    # Prepare xarray dataset for zarr (time, lat, lon)
    time_coords = []
    grids = []

    for ncfile in tqdm(files, desc="files"):
        try:
            grid, count = process_single_file(ncfile, args.var, args.qa, args.cloud,
                                              args.qa_thresh, args.cloud_thresh,
                                              target_area, lats, lons, args.radius_km)
            # Infer timestamp from file attribute or filename
            try:
                ds_tmp = xr.open_dataset(ncfile)
                if 'time' in ds_tmp.coords:
                    time_val = np.datetime64(ds_tmp['time'].values)
                else:
                    # Fallback: parse filename date/time
                    basename = os.path.basename(ncfile)
                    time_val = np.datetime64(datetime.utcnow())  # fallback to now
                ds_tmp.close()
            except Exception:
                time_val = np.datetime64(datetime.utcnow())

            if grid is None:
                logger.warning(f"No grid produced for {ncfile}")
                continue

            time_coords.append(time_val)
            grids.append(grid)
            # optionally write GeoTIFF for quick inspection
            if args.to_geotiff:
                out_tif = os.path.splitext(os.path.basename(ncfile))[0] + ".tif"
                # compute transform
                west, south, east, north = args.bbox
                pixel_size = args.res
                transform = from_origin(west, north, pixel_size, pixel_size)
                # flip grid if necessary (pyresample gives (rows, cols) with lat descending)
                arr = np.flipud(grid)  # ensure geotiff top-left is northernmost row
                # replace nan with nodata
                nodata = -9999.0
                arr_out = np.where(np.isfinite(arr), arr, nodata).astype(np.float32)
                new_profile = {
                    'driver': 'GTiff',
                    'dtype': 'float32',
                    'count': 1,
                    'height': arr_out.shape[0],
                    'width': arr_out.shape[1],
                    'transform': transform,
                    'crs': 'EPSG:4326',
                    'nodata': nodata
                }
                with rasterio.open(out_tif, 'w', **new_profile) as dst:
                    dst.write(arr_out, 1)
                logger.info(f"Wrote GeoTIFF {out_tif}")

        except Exception as e:
            logger.exception(f"Failed to process {ncfile}: {e}")

    if len(grids) == 0:
        logger.error("No grids produced. Exiting.")
        sys.exit(1)

    # stack into xarray DataArray
    grids_arr = np.stack(grids, axis=0)  # time, rows, cols
    # create xarray dataset
    xr_ds = xr.Dataset(
        {
            args.var: (("time", "lat", "lon"), grids_arr)
        },
        coords={
            "time": time_coords,
            "lat": lats,
            "lon": lons
        }
    )

    # write to zarr
    logger.info(f"Writing Zarr to {args.out}")
    xr_ds.to_zarr(args.out, mode="w")
    logger.info("Done writing Zarr store")

if __name__ == "__main__":
    main()
