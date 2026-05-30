"""
modis.py — MODIS NDVI via NASA Earthdata (backup, global coverage).

Used as fallback when Sentinel Hub is unavailable or over-clouded.
Product: MOD13Q1 (16-day, 250 m NDVI composites).
"""
from __future__ import annotations

import tempfile
from datetime import datetime, timedelta

import numpy as np
from loguru import logger


def fetch_modis_ndvi(region_name: str, region_config: dict,
                     date: datetime, product: str = "MOD13Q1") -> dict:
    null = {"mean_ndvi": None, "median_ndvi": None,
            "pct_stressed": None, "cloud_cover": 100.0,
            "date": date.date(), "region": region_name}
    try:
        import earthaccess
    except ImportError:
        logger.warning("earthaccess not installed — MODIS unavailable")
        return null

    try:
        earthaccess.login(strategy="environment")
    except Exception as exc:
        logger.bind(module="modis", region=region_name).warning(
            f"NASA Earthdata auth failed: {exc}")
        return null

    bbox = region_config["bbox"]
    try:
        results = earthaccess.search_data(
            short_name=product,
            bounding_box=(bbox[0], bbox[1], bbox[2], bbox[3]),
            temporal=((date - timedelta(days=16)).strftime("%Y-%m-%d"),
                      date.strftime("%Y-%m-%d")),
            count=3,
        )
        if not results:
            return null
        with tempfile.TemporaryDirectory() as td:
            files = earthaccess.download(results[:1], local_path=td)
            if not files:
                return null
            return _parse_modis_hdf(files[0], region_name, bbox, date)
    except Exception as exc:
        logger.bind(module="modis", region=region_name).error(f"MODIS fetch: {exc}")
        return null


def _parse_modis_hdf(hdf_path: str, region_name: str,
                     bbox: list[float], date: datetime) -> dict:
    null = {"mean_ndvi": None, "median_ndvi": None,
            "pct_stressed": None, "cloud_cover": 100.0,
            "date": date.date(), "region": region_name}
    try:
        import rasterio
        from rasterio.windows import from_bounds
        subdataset = (f'HDF4_EOS:EOS_GRID:"{hdf_path}":MODIS_Grid_16DAY_250m_500m_VI:'
                      '250m 16 days NDVI')
        with rasterio.open(subdataset) as src:
            win  = from_bounds(bbox[0], bbox[1], bbox[2], bbox[3], src.transform)
            data = src.read(1, window=win).astype(float) * 0.0001
            mask = (data >= -0.2) & (data <= 1.0)
            vd   = data[mask]
            if len(vd) == 0:
                return null
            return {
                "mean_ndvi":   float(np.mean(vd)),
                "median_ndvi": float(np.median(vd)),
                "pct_stressed": float(np.sum(vd < 0.3) / len(vd) * 100),
                "cloud_cover": float((~mask).mean() * 100),
                "date":        date.date(), "region": region_name,
            }
    except Exception as exc:
        logger.bind(module="modis", region=region_name).error(f"HDF parse: {exc}")
        return null
