"""Export matched historical PM2.5 series for the public performance page."""

import argparse
import json
import math
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl

from ..ingest.common import atomic_write_text, sha256_file
from ..transform.cams_forecast import _netcdf_members, forecast_daily_cell_means
from .monitorar_pm25 import END, START, daily_values, read_monitorar
from .pm25_forecast_skill import FORECAST_COLUMNS, LEADS

STATION = "383"
REGION = "33005"
ADDITIONAL_STATIONS = ("126593", "188")
LATITUDE, LONGITUDE = -22.902778, -43.2075


def point_forecasts(archive: Path) -> tuple[dict, dict]:
    """Extract the nearest CAMS cell before calculating local-day means."""
    import xarray as xr

    values = {}
    cells = set()
    with TemporaryDirectory() as folder:
        for path in _netcdf_members(archive, Path(folder)):
            with xr.open_dataset(path) as source:
                field = source["pm2p5"]
                longitude = (field["longitude"] + 180) % 360 - 180
                field = field.assign_coords(longitude=longitude).sortby("longitude")
                field = field.sel(latitude=[LATITUDE], longitude=[LONGITUDE], method="nearest")
                lat, lon = (float(field[axis].item()) for axis in ("latitude", "longitude"))
                if abs(lat - LATITUDE) > 0.41 or abs(lon - LONGITUDE) > 0.41:
                    raise ValueError("A grade CAMS informada está fora do entorno da estação.")
                cells.add((lat, lon))
                for issue, daily in forecast_daily_cell_means(field):
                    issued = date.fromisoformat(str(issue))
                    for timestamp in daily["date"].values:
                        day = date.fromisoformat(str(timestamp)[:10])
                        lead = (day - issued).days
                        value = float(daily.sel(date=timestamp).item())
                        if START <= issued <= day <= END and lead in LEADS:
                            key = (day, lead)
                            if key in values or not math.isfinite(value) or value < 0:
                                raise ValueError(
                                    "A grade CAMS contém data repetida ou valor inválido."
                                )
                            values[key] = value
    if len(cells) != 1 or not values:
        raise ValueError("O recorte precisa conter previsões válidas de uma única célula.")
    lat, lon = cells.pop()
    return values, {"latitude": lat, "longitude": lon, "sha256": sha256_file(archive)}


def build_series(observed: dict, forecasts: pl.DataFrame, cell: dict) -> list[dict]:
    regional = {}
    for issue, day, lead, value in forecasts.select(
        "issue_date", "date", "lead_day", "pm25_forecast"
    ).iter_rows():
        if not START <= issue <= day <= END:
            continue
        key = (day, lead)
        if (
            lead not in LEADS
            or day - issue != timedelta(days=lead)
            or key in regional
            or not math.isfinite(value)
            or value < 0
        ):
            raise ValueError("Previsão regional inválida para o histórico.")
        regional[key] = value
    return [
        {
            "date": day.isoformat(),
            "observed": observed.get(day),
            "regional": [regional.get((day, lead)) for lead in LEADS],
            "cell": [cell.get((day, lead)) for lead in LEADS],
        }
        for day in pl.date_range(START, END, "1d", eager=True)
    ]


def export(archive: Path, forecast: Path, output: Path, *, point: Path | None = None) -> None:
    # The original station keeps the published protocol. New stations require an explicit V flag.
    rio = daily_values(row for row in read_monitorar(archive) if row.station == STATION)
    extra = daily_values(
        row
        for row in read_monitorar(
            archive, municipalities=("4106902", "2910057"), require_validation_flag=True
        )
        if row.station in ADDITIONAL_STATIONS
    )
    cell, metadata = point_forecasts(point) if point else ({}, None)
    regions = {STATION: REGION, "126593": "41002", "188": "29004"}
    forecasts = (
        pl.scan_parquet(forecast)
        .filter(
            pl.col("health_region_code").is_in(list(regions.values())),
            pl.col("issue_date").is_between(START, END),
        )
        .select(FORECAST_COLUMNS)
        .collect()
    )
    stations = []
    for station, region in regions.items():
        daily = [row for row in rio + extra if row.station == station]
        regional = forecasts.filter(pl.col("health_region_code") == region)
        if len(daily) < 240 or regional.is_empty():
            raise ValueError(f"Cobertura histórica insuficiente na estação {station}.")
        stations.append(
            {
                "id": station,
                "name": daily[0].name,
                "region": region,
                "cell": metadata if station == STATION else None,
                "series": build_series(
                    {row.day: row.concentration for row in daily},
                    regional,
                    cell if station == STATION else {},
                ),
            }
        )
    report = {
        "mode": "research",
        "validated": False,
        "sources": {
            "monitorar_sha256": sha256_file(archive),
            "regional_sha256": sha256_file(forecast),
        },
        "stations": stations,
    }
    atomic_write_text(output, json.dumps(report, ensure_ascii=False, allow_nan=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--monitorar", required=True, type=Path)
    parser.add_argument("--forecast", required=True, type=Path)
    parser.add_argument("--point", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    export(args.monitorar, args.forecast, args.output, point=args.point)


if __name__ == "__main__":
    main()
