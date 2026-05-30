"""
weather.py — Weather and drought data ingestion.

Primary:   Open-Meteo API  (free, no API key)
Secondary: NOAA USDM drought monitor shapefiles (weekly, Tuesdays noon ET)

Computes SPEI proxy and detects heading-stage drought events.
"""
from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta, date

import numpy as np
import pandas as pd
import requests
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

import duckdb

USDM_URL       = "https://droughtmonitor.unl.edu/data/shapefiles/USDM_current.zip"
OPEN_METEO_URL = "https://archive-api.open-meteo.com/v1/archive"
KS_OK_BBOX     = [-102, 34, -94, 40]   # lon_min,lat_min,lon_max,lat_max

# Heading-stage window: April 1 – June 15
HEADING_START_MONTH = 4
HEADING_END_MONTH   = 6
HEADING_END_DAY     = 15


def _is_heading_stage_date(check_date: date) -> bool:
    """Return True if date is within the Kansas heading-stage window."""
    m, d = check_date.month, check_date.day
    return m == 4 or m == 5 or (m == 6 and d <= 15)


def _region_centroid(bbox: list[float]) -> tuple[float, float]:
    """Return (lat, lon) centroid of [lon_min,lat_min,lon_max,lat_max]."""
    return (bbox[1] + bbox[3]) / 2, (bbox[0] + bbox[2]) / 2


def _compute_spei_proxy(precip_30d: float, et_30d: float) -> float:
    """Water-balance SPEI proxy. Negative = drought stress."""
    if et_30d == 0:
        return 0.0
    return (precip_30d - et_30d) / 60.0   # normalised by ~typical monthly ET


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=2, min=5, max=60))
def _fetch_open_meteo(lat: float, lon: float,
                      start_date: date, end_date: date,
                      variables: list[str]) -> pd.DataFrame:
    params = {
        "latitude":   lat, "longitude": lon,
        "start_date": start_date.strftime("%Y-%m-%d"),
        "end_date":   end_date.strftime("%Y-%m-%d"),
        "daily":      ",".join(variables),
        "timezone":   "UTC",
    }
    resp = requests.get(OPEN_METEO_URL, params=params, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    if "daily" not in data:
        raise ValueError(f"Open-Meteo missing 'daily' key: {data}")
    df = pd.DataFrame(data["daily"])
    df["time"] = pd.to_datetime(df["time"])
    return df.set_index("time")


def fetch_weather_metrics(region_name: str, region_config: dict,
                          as_of_date: datetime) -> dict:
    """Return 30-day weather metrics for one region."""
    bbox        = region_config["bbox"]
    crit_months = region_config.get("critical_months", [])
    lat, lon    = _region_centroid(bbox)
    end_dt      = as_of_date.date()
    start_dt    = (as_of_date - timedelta(days=32)).date()

    null_result = {"precip_30d_mm": None, "temp_avg_c": None, "et_30d_mm": None,
                   "spei_proxy": None, "drought_d2_plus_pct": None, "heading_stage_stress": False}

    try:
        df = _fetch_open_meteo(lat, lon, start_dt, end_dt,
                               ["precipitation_sum", "temperature_2m_mean",
                                "et0_fao_evapotranspiration"])
    except Exception as exc:
        logger.bind(module="weather", region=region_name).warning(f"Open-Meteo failed: {exc}")
        return null_result

    cutoff  = pd.Timestamp(as_of_date) - pd.Timedelta(days=30)
    recent  = df[df.index >= cutoff]
    precip  = float(recent.get("precipitation_sum",      pd.Series([0])).sum())
    temp    = float(recent.get("temperature_2m_mean",    pd.Series([np.nan])).mean())
    et      = float(recent.get("et0_fao_evapotranspiration", pd.Series([0])).sum())
    spei    = _compute_spei_proxy(precip, et)

    # USDM drought monitor (US regions only)
    drought_pct: float | None = None
    if region_name == "kansas_oklahoma":
        try:
            dd = fetch_drought_monitor(as_of_date)
            d2_cols = [c for c in dd.columns if any(x in c for x in ["D2","D3","D4"])]
            if d2_cols and not dd.empty:
                drought_pct = float(dd[d2_cols].sum(axis=1).iloc[-1])
        except Exception as exc:
            logger.bind(module="weather", region=region_name).warning(f"USDM failed: {exc}")

    month          = as_of_date.month
    in_heading_win = _is_heading_stage_date(as_of_date.date())
    heading_stress = bool(
        region_name == "kansas_oklahoma"
        and in_heading_win
        and drought_pct is not None
        and drought_pct > 30.0
    )

    return {
        "precip_30d_mm":      precip,
        "temp_avg_c":         temp,
        "et_30d_mm":          et,
        "spei_proxy":         spei,
        "drought_d2_plus_pct": drought_pct,
        "heading_stage_stress": heading_stress,
    }


@retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=2, min=5, max=30))
def fetch_drought_monitor(as_of_date: datetime) -> pd.DataFrame:
    """Fetch NOAA USDM shapefile and intersect with KS/OK bbox."""
    try:
        import geopandas as gpd
        from shapely.geometry import box
    except ImportError:
        logger.warning("geopandas/shapely not installed — USDM unavailable")
        return pd.DataFrame()

    resp = requests.get(USDM_URL, timeout=60)
    resp.raise_for_status()

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        shp = next((n for n in zf.namelist() if n.endswith(".shp")), None)
        if not shp:
            return pd.DataFrame()
        import tempfile, os
        with tempfile.TemporaryDirectory() as td:
            zf.extractall(td)
            gdf = gpd.read_file(os.path.join(td, shp))

    region_box  = box(*KS_OK_BBOX)
    region_area = region_box.area
    results     = {"date": as_of_date.date()}

    dm_col = "DM" if "DM" in gdf.columns else ("dm" if "dm" in gdf.columns else None)
    for cat in range(5):
        sub = gdf[gdf[dm_col] == cat] if dm_col else pd.DataFrame()
        if hasattr(sub, "geometry") and not sub.empty:
            try:
                pct = float(sub.geometry.intersection(region_box).area.sum() / region_area * 100)
            except Exception:
                pct = 0.0
        else:
            pct = 0.0
        results[f"D{cat}_pct"] = pct

    return pd.DataFrame([results])


def upsert_weather(conn: duckdb.DuckDBPyConnection, df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    required = ["date","region","precip_30d_mm","temp_avg_c","et_30d_mm",
                "spei_proxy","drought_d2_plus_pct","heading_stage_stress"]
    for col in required:
        if col not in df.columns:
            df[col] = None
    stg = df[required].copy()
    conn.register("_weather_stg", stg)
    conn.execute("""
        INSERT OR REPLACE INTO weather_weekly
        SELECT date,region,precip_30d_mm,temp_avg_c,et_30d_mm,
               spei_proxy,drought_d2_plus_pct,heading_stage_stress,
               current_timestamp,'open_meteo'
        FROM _weather_stg
    """)
    conn.unregister("_weather_stg")
    return len(stg)
