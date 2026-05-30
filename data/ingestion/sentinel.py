"""
sentinel.py — Sentinel-2 NDVI composite ingestion via Sentinel Hub API.

Applies cloud masking (SCL classes 3,8,9,10,11) and returns per-region
NDVI statistics. Falls back to MODIS when credentials absent or API fails.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

import duckdb

# Evalscript: NDVI with cloud mask
NDVI_EVALSCRIPT = """
//VERSION=3
function setup() {
    return { input:[{bands:["B04","B08","SCL"],units:"DN"}],
             output:{bands:4,sampleType:"FLOAT32"} };
}
function evaluatePixel(s) {
    var cloud = (s.SCL==3||s.SCL==8||s.SCL==9||s.SCL==10||s.SCL==11) ? 1:0;
    var ndvi  = (s.B08+s.B04)==0 ? 0 : (s.B08-s.B04)/(s.B08+s.B04);
    var valid  = 1-cloud;
    return [ndvi*valid, cloud, valid, (ndvi<0.3&&valid)?1:0];
}
"""


def _get_sh_config():
    try:
        from sentinelhub import SHConfig
        cfg = SHConfig()
        cfg.sh_client_id     = os.environ.get("SH_CLIENT_ID", "")
        cfg.sh_client_secret = os.environ.get("SH_CLIENT_SECRET", "")
        return cfg
    except ImportError:
        return None


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=2, min=10, max=120))
def fetch_ndvi_composite(region_name: str, region_config: dict,
                         date: datetime, lookback_days: int = 10,
                         cache_dir: str = "data/raw/ndvi") -> dict:
    """Return cloud-masked NDVI stats for one region + date."""
    null_result = {"mean_ndvi": None, "median_ndvi": None,
                   "pct_stressed": None, "cloud_cover": 100.0,
                   "date": date.date(), "region": region_name}

    cfg = _get_sh_config()
    if cfg is None or not cfg.sh_client_id:
        logger.bind(module="sentinel", region=region_name).warning(
            "No Sentinel Hub credentials — using MODIS fallback")
        return _modis_fallback(region_name, region_config, date)

    try:
        from sentinelhub import (SentinelHubRequest, DataCollection,
                                 MimeType, BBox, CRS)
        bbox       = BBox(bbox=region_config["bbox"], crs=CRS.WGS84)
        start_date = date - timedelta(days=lookback_days)

        req = SentinelHubRequest(
            evalscript=NDVI_EVALSCRIPT,
            input_data=[SentinelHubRequest.input_data(
                data_collection=DataCollection.SENTINEL2_L2A,
                time_interval=(start_date.strftime("%Y-%m-%d"), date.strftime("%Y-%m-%d")),
                mosaicking_order="leastCC",
            )],
            responses=[SentinelHubRequest.output_response("default", MimeType.TIFF)],
            bbox=bbox, size=(256, 256), config=cfg,
        )
        data = req.get_data(decode_data=True, raise_download_errors=True)
        if not data:
            raise ValueError("Empty Sentinel Hub response")

        arr          = np.array(data[0], dtype=np.float32)  # H×W×4
        ndvi_band    = arr[:,:,0]
        valid_band   = arr[:,:,2]
        stressed     = arr[:,:,3]
        total_px     = arr.shape[0] * arr.shape[1]
        valid_px     = int(valid_band.sum())
        cloud_pct    = (total_px - valid_px) / total_px * 100 if total_px else 100.0
        valid_ndvi   = ndvi_band[valid_band > 0]

        if len(valid_ndvi) < 100:
            return {**null_result, "cloud_cover": cloud_pct}

        # Cache GeoTIFF
        try:
            import rasterio
            from rasterio.transform import from_bounds
            path = Path(cache_dir) / region_name / f"{date.strftime('%Y-%m-%d')}.tif"
            path.parent.mkdir(parents=True, exist_ok=True)
            bbox_c = region_config["bbox"]
            t = from_bounds(bbox_c[0], bbox_c[1], bbox_c[2], bbox_c[3],
                            arr.shape[1], arr.shape[0])
            with rasterio.open(path, "w", driver="GTiff",
                               height=arr.shape[0], width=arr.shape[1],
                               count=4, dtype=arr.dtype, crs="EPSG:4326",
                               transform=t) as dst:
                for i in range(4):
                    dst.write(arr[:,:,i], i+1)
        except Exception:
            pass

        return {
            "mean_ndvi":   float(np.mean(valid_ndvi)),
            "median_ndvi": float(np.median(valid_ndvi)),
            "pct_stressed": float(stressed.sum() / max(valid_px, 1) * 100),
            "cloud_cover": cloud_pct,
            "date":        date.date(), "region": region_name,
        }
    except Exception as exc:
        logger.bind(module="sentinel", region=region_name).error(
            f"Sentinel Hub failed: {exc}. Trying MODIS fallback.")
        return _modis_fallback(region_name, region_config, date)


def _modis_fallback(region_name: str, region_config: dict, date: datetime) -> dict:
    try:
        from data.ingestion.modis import fetch_modis_ndvi
        return fetch_modis_ndvi(region_name, region_config, date)
    except Exception as exc:
        logger.warning(f"MODIS fallback also failed: {exc}")
        return {"mean_ndvi": None, "median_ndvi": None,
                "pct_stressed": None, "cloud_cover": 100.0,
                "date": date.date(), "region": region_name}


def fetch_ndvi_timeseries(region_name: str, region_config: dict,
                          start: datetime, end: datetime,
                          interval_days: int = 10) -> pd.DataFrame:
    records = []
    current = start
    while current <= end:
        rec = fetch_ndvi_composite(region_name, region_config, current, interval_days)
        records.append(rec)
        current += timedelta(days=interval_days)
        time.sleep(1.0)
    df = pd.DataFrame(records)
    if df.empty:
        return df
    df = df.sort_values("date").reset_index(drop=True)
    df["yoy_ndvi_change"]    = None
    df["rolling_4wk_change"] = df["mean_ndvi"].rolling(4).apply(
        lambda x: x.iloc[-1] - x.iloc[0] if len(x) >= 2 else None, raw=False)
    return df


def upsert_ndvi(conn: duckdb.DuckDBPyConnection, df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    stg = df.copy()
    if "cloud_cover" in stg.columns:
        stg = stg.rename(columns={"cloud_cover": "cloud_cover_pct"})
    required = ["date","region","mean_ndvi","median_ndvi","pct_stressed",
                "cloud_cover_pct","yoy_ndvi_change","rolling_4wk_change"]
    for col in required:
        if col not in stg.columns:
            stg[col] = None
    stg = stg[required]
    conn.register("_ndvi_stg", stg)
    conn.execute("""
        INSERT OR REPLACE INTO ndvi_weekly
        SELECT date,region,mean_ndvi,median_ndvi,pct_stressed,
               cloud_cover_pct,yoy_ndvi_change,rolling_4wk_change,
               current_timestamp,'sentinel_hub'
        FROM _ndvi_stg
    """)
    conn.unregister("_ndvi_stg")
    return len(stg)
