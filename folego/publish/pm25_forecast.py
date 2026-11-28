"""Daily CAMS PM2.5 forecast per health region, published as a static web asset.

Only the CAMS forecast itself is published, aggregated by population: the operational
backtest showed that adding PM2.5 does not improve admission forecasts, so no excess
admissions are derived from it.
"""

import json
import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl

from ..ingest.cams import retrieve_cams
from ..ingest.common import atomic_write_text, sha256_file
from ..transform.cams_forecast import FORECAST_ATTRIBUTION, regional_forecasts

DATASET = "cams-global-atmospheric-composition-forecasts"
# Same area as the archived forecasts behind the backtest, so the snapping matches.
AREA = [6, -75, -35, -33]
# Steps 3..120 h of the 00 UTC run fill local days 0-4 with eight values each.
LEAD_DAYS = 5
MAX_PM25 = 1000


def daily_request(issue: date) -> dict:
    day = issue.isoformat()
    return {
        "variable": ["particulate_matter_2.5um"],
        "date": [f"{day}/{day}"],
        "time": ["00:00"],
        "leadtime_hour": [str(h) for h in range(3, 24 * LEAD_DAYS + 1, 3)],
        "type": ["forecast"],
        "area": AREA,
        "data_format": "netcdf_zip",
    }


def export_pm25_forecast(
    series: pl.DataFrame,
    issue: date,
    regions: set[str],
    output: Path,
    *,
    source: dict,
    attribution: tuple[str, ...] = (),
) -> dict:
    """Validate the regional series of one run and write it for the site."""
    if set(series["issue_date"].unique().to_list()) != {issue}:
        raise ValueError(f"Forecast is not only the {issue} run")
    if set(series["health_region_code"].unique().to_list()) != regions:
        raise ValueError("Forecast regions differ from the published regions")
    expected = {(code, k) for code in regions for k in range(LEAD_DAYS)}
    got = set(
        zip(series["health_region_code"].to_list(), series["lead_day"].to_list(), strict=True)
    )
    if got != expected or series.height != len(expected):
        raise ValueError("Forecast must have exactly one value per region and lead day")
    values = series["pm25_forecast"].to_list()
    # Far above any daily mean on record: such a value means a unit or file error.
    if not all(isinstance(v, float) and math.isfinite(v) and 0 <= v <= MAX_PM25 for v in values):
        raise ValueError(f"Forecast values must be finite and within 0-{MAX_PM25} µg/m³")
    ordered = series.sort("health_region_code", "lead_day")
    dates = ordered.group_by("lead_day").agg(pl.col("date").unique()).sort("lead_day")
    if [d for (d,) in dates["date"].to_list()] != [
        issue + timedelta(days=k) for k in range(LEAD_DAYS)
    ]:
        raise ValueError("Lead days do not follow the run date")
    # One list of five values per region keeps the daily commit small.
    regions_out = [
        {"code": code, "pm25": [round(v, 1) for v in group["pm25_forecast"].to_list()]}
        for (code,), group in ordered.group_by("health_region_code", maintain_order=True)
    ]
    payload = {
        "schema_version": "1.0",
        "mode": "research",
        "validated": False,
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "issued_on": issue.isoformat(),
        "run": "00 UTC",
        "unit": "µg/m³",
        "local_day": "UTC-3; mean of the eight 3-hourly forecast steps of each local day",
        "weighting": "WorldPop 2020 population",
        "source": source,
        "attribution": [FORECAST_ATTRIBUTION.format(year=issue.year), *attribution],
        "data_license": "CC-BY-4.0",
        "dates": [d[0].isoformat() for d in dates["date"].to_list()],
        "regions": regions_out,
    }
    text = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    output.parent.mkdir(parents=True, exist_ok=True)
    # A public web asset: readable by the static server, unlike private reports.
    atomic_write_text(output, text + "\n", mode=0o644)
    return payload


def publish_pm25_forecast(
    issue: date, population_raster: Path, regions_geojson: Path, output: Path, **options
) -> dict:
    archive = retrieve_cams(DATASET, daily_request(issue))
    series, snapping, _ = regional_forecasts([archive], population_raster, regions_geojson)
    regions = {f["properties"]["code"] for f in json.loads(regions_geojson.read_text())["features"]}
    source = {
        "dataset": DATASET,
        "sha256": sha256_file(archive),
        "snapped_beyond_grid": snapping,
    }
    return export_pm25_forecast(series, issue, regions, output, source=source, **options)
