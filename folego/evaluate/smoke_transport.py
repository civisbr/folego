"""Piloto exploratório de transporte de fumaça por vento entre regiões de saúde."""

from __future__ import annotations

import argparse
import json
from datetime import timedelta
from hashlib import file_digest
from pathlib import Path

import numpy as np
import pandas as pd

CODE = "health_region_code"
KEY = ["date", CODE]
RECEIVER = "11001"
START = "2019-08-02"
END = "2019-09-30"
MIN_DISTANCE_KM = 50
MAX_DISTANCE_KM = 300
MIN_SPEED = 0.5
MAX_TRAVEL_HOURS = 24
SECTOR_COSINE = np.cos(np.deg2rad(45))
UTC_TIMES = ["00:00", "06:00", "12:00", "18:00"]
LOCAL_HOURS = {3, 9, 15, 21}
ERA5_VARIABLES = {"10m_u_component_of_wind", "10m_v_component_of_wind"}
ERA5_AREA = [-7, -74, -15, -59]
OUTCOMES = ["pm25", "previous_pm25", "aligned_frp", "reversed_frp", "local_frp"]


def _geometry(latitude, longitude, target_latitude, target_longitude):
    """Great-circle distance and east/north components of initial unit bearing."""
    lat, lon, target_lat, target_lon = np.deg2rad(
        [latitude, longitude, target_latitude, target_longitude]
    )
    delta_lon = target_lon - lon
    haversine = np.sin((target_lat - lat) / 2) ** 2 + (
        np.cos(lat) * np.cos(target_lat) * np.sin(delta_lon / 2) ** 2
    )
    distance = 2 * 6371.0088 * np.arcsin(np.sqrt(np.clip(haversine, 0, 1)))
    bearing = np.arctan2(
        np.sin(delta_lon) * np.cos(target_lat),
        np.cos(lat) * np.sin(target_lat) - np.sin(lat) * np.cos(target_lat) * np.cos(delta_lon),
    )
    return distance, np.sin(bearing), np.cos(bearing)


def source_geometry(centers: pd.DataFrame, receiver: str) -> pd.DataFrame:
    """Select and orient candidate source centers for one receiver."""
    if centers[CODE].duplicated().any():
        raise ValueError("Centros regionais duplicados.")
    if (
        not centers.latitude.between(-90, 90).all()
        or not centers.longitude.between(-180, 180).all()
    ):
        raise ValueError("Coordenadas regionais inválidas.")
    target = centers.set_index(CODE).loc[receiver]
    result = centers.copy()
    geometry = [
        _geometry(row.latitude, row.longitude, target.latitude, target.longitude)
        for row in result.itertuples()
    ]
    result[["distance_km", "east", "north"]] = geometry
    within_annulus = result.distance_km.between(MIN_DISTANCE_KM, MAX_DISTANCE_KM)
    return result.loc[within_annulus & result[CODE].ne(receiver)].reset_index(drop=True)


def _daily_input(data, values, nonnegative=True):
    data = data[KEY + values].copy()
    data["date"] = pd.to_datetime(data.date)
    if (
        data.date.dt.tz is not None
        or not data.date.eq(data.date.dt.normalize()).all()
        or data[CODE].isna().any()
        or data.duplicated(KEY).any()
    ):
        raise ValueError("Use chaves únicas região/dia local (UTC−3).")
    data[values] = data[values].apply(pd.to_numeric, errors="raise")
    if np.isinf(data[values]).any().any() or (nonnegative and data[values].lt(0).any().any()):
        raise ValueError("Valores não finitos ou negativos inesperados.")
    return data


def _association(daily):
    paired = daily.dropna(subset=OUTCOMES).copy()
    report = {
        "status": "insufficient_support",
        "paired_days": len(paired),
        "aligned_positive_days": int(paired.aligned_frp.gt(0).sum()),
        "reversed_positive_days": int(paired.reversed_frp.gt(0).sum()),
        "both_positive_days": int((paired.aligned_frp.gt(0) & paired.reversed_frp.gt(0)).sum()),
        "both_zero_days": int((paired.aligned_frp.eq(0) & paired.reversed_frp.eq(0)).sum()),
    }
    if paired.empty:
        return report
    exposures = ["aligned", "reversed", "local"]
    for name in exposures:
        paired[f"{name}_log_frp"] = np.log1p(paired[f"{name}_frp"])
    columns = [f"{name}_log_frp" for name in exposures] + ["previous_pm25"]
    calendar = pd.get_dummies(
        paired.date.dt.to_period("M").astype(str), drop_first=True, dtype=float
    )
    design = pd.concat([paired[columns], calendar], axis=1)
    design["intercept"] = 1.0
    matrix = design.to_numpy()
    if len(paired) <= matrix.shape[1] or np.linalg.matrix_rank(matrix) < matrix.shape[1]:
        return report
    coefficients, *_ = np.linalg.lstsq(matrix, paired.pm25.to_numpy(), rcond=None)
    report.update(zip(columns, coefficients[: len(columns)], strict=True))
    report["status"] = "descriptive"
    return report


def analyze_transport(centers, fires, wind, pm25, receiver, *, start=None, end=None):
    """Score fire and wind on day t−1 and fit a paired, descriptive PM model on day t."""
    sources = source_geometry(centers, receiver)
    if sources.empty:
        raise ValueError("Nenhuma região emissora na faixa de distância.")
    fires = _daily_input(fires, ["frp"])
    wind = _daily_input(wind, ["u", "v"], nonnegative=False)
    pm25 = _daily_input(pm25, ["pm25"])
    target_pm = pm25.loc[pm25[CODE].eq(receiver)].set_index("date").pm25
    if target_pm.empty and (start is None or end is None):
        raise ValueError("Sem datas de PM2,5 no receptor. Informe o intervalo de análise.")
    start = target_pm.index.min() if start is None else start
    end = target_pm.index.max() if end is None else end
    days = pd.date_range(start, end, name="date")
    if days.empty:
        raise ValueError("Intervalo de análise sem dias.")
    prior_days = days - pd.Timedelta(days=1)

    source_codes = sources[CODE].tolist()
    grid = pd.MultiIndex.from_product([prior_days, source_codes], names=KEY).to_frame(index=False)
    data = (
        grid.merge(sources, on=CODE, validate="many_to_one")
        .merge(fires, how="left", on=KEY, validate="one_to_one")
        .merge(wind, how="left", on=KEY, validate="one_to_one")
    )
    data["speed"] = np.hypot(data.u, data.v)
    speed = data.speed.where(data.speed.ge(MIN_SPEED))
    cosine = (data.u * data.east + data.v * data.north) / speed
    feasible = data.distance_km.le(speed * 3.6 * MAX_TRAVEL_HOURS)
    aligned = feasible & cosine.ge(SECTOR_COSINE)
    reversed_flow = feasible & cosine.le(-SECTOR_COSINE)
    data["aligned_frp"] = data.frp.where(aligned, 0)
    data["reversed_frp"] = data.frp.where(reversed_flow, 0)
    data["missing_wind"] = data[["u", "v"]].isna().any(axis=1)
    data["missing_fire"] = data.frp.isna()
    data["calm_sources"] = data.speed.lt(MIN_SPEED)
    data["aligned_sources"] = aligned
    data["reversed_sources"] = reversed_flow

    daily = data.groupby("date").agg(
        aligned_frp=("aligned_frp", "sum"),
        reversed_frp=("reversed_frp", "sum"),
        missing_fire=("missing_fire", "any"),
        missing_wind=("missing_wind", "any"),
        calm_sources=("calm_sources", "sum"),
        aligned_sources=("aligned_sources", "sum"),
        reversed_sources=("reversed_sources", "sum"),
    )
    daily["local_frp"] = (
        fires.loc[fires[CODE].eq(receiver)].set_index("date").frp.reindex(prior_days)
    )
    daily["missing_fire"] |= daily.local_frp.isna()
    daily.loc[daily.missing_fire | daily.missing_wind, ["aligned_frp", "reversed_frp"]] = np.nan
    daily["previous_pm25"] = target_pm.reindex(prior_days)
    daily.index = days
    daily["pm25"] = target_pm.reindex(days)
    daily["missing_pm25"] = daily[["pm25", "previous_pm25"]].isna().any(axis=1)
    daily["status"] = np.select(
        [daily.missing_fire, daily.missing_wind, daily.missing_pm25],
        ["missing_fire", "missing_wind", "missing_pm25"],
        default="complete",
    )
    daily = daily.reset_index()
    report = {
        "target_days": len(daily),
        "source_regions": len(sources),
        "source_codes": source_codes,
        "excluded_days_by_status": {
            status: int(daily.status.eq(status).sum())
            for status in ["missing_fire", "missing_wind", "missing_pm25"]
        },
        "days_missing_by_input": {
            name: int(daily[f"missing_{name}"].sum()) for name in ["fire", "wind", "pm25"]
        },
        "excluded_target_dates": daily.loc[daily.status.ne("complete"), "date"]
        .dt.strftime("%Y-%m-%d")
        .tolist(),
        "association": _association(daily),
    }
    return daily, report


def synthetic_inputs():
    """Artificial example with known independent aligned, reverse and previous-PM terms."""
    centers = pd.DataFrame(
        [("W", 0, -1), ("E", 0, 1), ("R", 0, 0)],
        columns=[CODE, "latitude", "longitude"],
    )
    rng = np.random.default_rng(202608)
    dates = pd.date_range("2019-08-01", periods=26)
    fires, wind, pm25 = [], [], [(dates[0], "R", 7.0)]
    previous = 7.0
    for index, day in enumerate(dates[:-1]):
        west, east, local = rng.integers(5, 80, size=3)
        if index in (0, 1):
            west, east = [(10, 25), (13, 32)][index]
        u = 5 if index % 2 == 0 else -5
        v = 0
        if index in (2, 5):
            u = 0
            v = 5 if index == 5 else 0
        fires.extend([(day, "E", east), (day, "R", local)])
        if index != 6:
            fires.append((day, "W", np.nan if index == 3 else west))
        wind.append((day, "E", u, v))
        if index != 4:
            wind.append((day, "W", u, v))
        aligned = west if u > 0 else east if u < 0 else 0
        value = 5 + 3 * np.log1p(aligned) + 0.7 * np.log1p(local) + 0.25 * previous
        pm25.append((day + pd.Timedelta(days=1), "R", value))
        previous = value
    return (
        centers,
        pd.DataFrame(fires, columns=[*KEY, "frp"]),
        pd.DataFrame(wind, columns=[*KEY, "u", "v"]),
        pd.DataFrame(pm25, columns=[*KEY, "pm25"]),
    )


def validate_wind_request(request):
    if set(request.get("variable", ())) != ERA5_VARIABLES:
        raise ValueError(
            "A solicitação ERA5 precisa comprovar as duas componentes de vento a 10 m."
        )
    if (
        request.get("product_type") != ["reanalysis"]
        or request.get("time") != UTC_TIMES
        or request.get("year") != ["2019"]
        or request.get("month") != ["08", "09"]
        or request.get("day") != [f"{day:02d}" for day in range(1, 31)]
        or request.get("area") != ERA5_AREA
    ):
        raise ValueError("Os horários, a área ou o período não correspondem ao recorte do piloto.")


def _validate_wind_dataset(dataset, request):
    validate_wind_request(request)
    for component, parameter in [("u10", 165), ("v10", 166)]:
        if component not in dataset:
            raise ValueError("Componentes ERA5 u10/v10 ausentes no NetCDF.")
        field = dataset[component]
        if (
            field.dims != ("valid_time", "latitude", "longitude")
            or field.attrs.get("units") not in {"m s**-1", "m s-1", "m/s"}
            or field.attrs.get("GRIB_paramId") != parameter
            or field.attrs.get("GRIB_uvRelativeToGrid") != 0
            or field.attrs.get("GRIB_dataType") != "an"
        ):
            raise ValueError("Metadados ERA5 de orientação, altura e unidades (m/s) inválidos.")
    if dataset.attrs.get("GRIB_centre") != "ecmf":
        raise ValueError("Centro de processamento ECMWF ausente.")
    north, west, south, east = request["area"]
    if not (
        np.array_equal(dataset.latitude.values, np.arange(north, south - 0.25, -0.25))
        and np.array_equal(dataset.longitude.values, np.arange(west, east + 0.25, 0.25))
        and dataset.latitude.attrs.get("units") == "degrees_north"
        and dataset.longitude.attrs.get("units") == "degrees_east"
    ):
        raise ValueError("A grade ERA5 não corresponde ao domínio e à resolução de 0,25°.")
    times = pd.DatetimeIndex(dataset.valid_time.values)
    allowed = _requested_wind_times(request)
    if times.empty or times.has_duplicates or not times.isin(allowed).all():
        raise ValueError("Horários UTC do NetCDF incompatíveis com a solicitação do ERA5.")


def _requested_wind_times(request):
    return pd.to_datetime(
        [
            f"2019-{month}-{day} {hour}"
            for month in request["month"]
            for day in request["day"]
            for hour in UTC_TIMES
        ]
    )


def _local_wind(samples):
    local_time = pd.to_datetime(samples.valid_time) - pd.Timedelta(hours=3)
    samples = samples.assign(date=local_time.dt.normalize(), hour=local_time.dt.hour)
    groups = samples.groupby(KEY)
    means = groups[["u", "v"]].mean()
    hours = groups.hour.agg(frozenset)
    complete = (
        hours.eq(frozenset(LOCAL_HOURS))
        & groups.size().eq(len(LOCAL_HOURS))
        & groups[["u", "v"]].count().eq(len(LOCAL_HOURS)).all(axis=1)
    )
    return means.loc[complete].reset_index()


def read_era5_wind(path, request, sources):
    """Read nearest ERA5 cells and use four UTC−3 slots per local source day."""
    import xarray as xr

    with xr.open_dataset(path, engine="netcdf4") as dataset:
        _validate_wind_dataset(dataset, request)
        codes = sources[CODE].tolist()
        variables = dataset[["u10", "v10"]]
        points = {
            axis: xr.DataArray(sources[axis], dims=CODE, coords={CODE: codes})
            for axis in ["latitude", "longitude"]
        }
        selected = variables.sel(points, method="nearest").to_dataframe().reset_index()
        selected = selected.rename(columns={"u10": "u", "v10": "v"})
        cells = selected[[CODE, "latitude", "longitude"]].drop_duplicates()
        cells = cells.merge(sources[[CODE, "distance_km"]], on=CODE, validate="one_to_one")
        samples = selected[["valid_time", CODE, "u", "v"]]
        wind = _local_wind(samples)
        requested_times = _requested_wind_times(request) - pd.Timedelta(hours=3)
        covered = wind.groupby("date")[CODE].nunique()
        complete_days = covered.index[covered.eq(len(codes))]
        metadata = {
            "utc_samples": dataset.sizes["valid_time"],
            "local_days_incomplete": (
                requested_times.normalize()
                .unique()
                .difference(complete_days)
                .strftime("%Y-%m-%d")
                .tolist()
            ),
            "local_sample_hours": sorted(LOCAL_HOURS),
            "grid_resolution_degrees": 0.25,
            "grid_cells": cells.to_dict("records"),
        }
    return wind, metadata


def _read_centers(path):
    features = json.loads(path.read_text())["features"]
    return pd.DataFrame(
        [
            (str(props["code"]), *props["center"][::-1])
            for props in (feature["properties"] for feature in features)
        ],
        columns=[CODE, "latitude", "longitude"],
    )


def _check_receiver_domain(centers):
    target = centers.set_index(CODE).loc[RECEIVER]
    north, west, south, east = ERA5_AREA
    latitude, longitude = target.latitude, target.longitude
    edges = [(north, longitude), (south, longitude), (latitude, west), (latitude, east)]
    if not (south < latitude < north and west < longitude < east):
        raise ValueError("Centro receptor fora do domínio de vento.")
    if min(_geometry(latitude, longitude, *edge)[0] for edge in edges) < MAX_DISTANCE_KM:
        raise ValueError("O anel de fontes está truncado pelo domínio de vento.")


def _read_mart(path, variables, codes):
    import pyarrow.parquet as pq

    return pq.read_table(
        path,
        columns=KEY + variables,
        filters=[
            (CODE, "in", list(codes)),
            ("date", ">=", pd.Timestamp(START).date() - timedelta(days=1)),
            ("date", "<=", pd.Timestamp(END).date()),
        ],
        use_threads=False,
    ).to_pandas(use_threads=False)


def _fingerprint(path):
    with path.open("rb") as file:
        return {"bytes": path.stat().st_size, "sha256": file_digest(file, "sha256").hexdigest()}


def run_real_pilot(*, fires, pm25, era5, request, regions):
    """Run the fixed Vale do Jamari pilot using external, pre-existing files."""
    paths = {
        "fires": Path(fires),
        "pm25": Path(pm25),
        "era5": Path(era5),
        "request": Path(request),
        "regions": Path(regions),
        "fires_manifest": Path(f"{fires}.source.json"),
        "pm25_manifest": Path(f"{pm25}.source.json"),
    }
    missing = [f"{key} ({path})" for key, path in paths.items() if not path.is_file()]
    if missing:
        return None, {"data": "real", "status": "unavailable", "missing_inputs": missing}
    try:
        fire_manifest = json.loads(paths["fires_manifest"].read_text())
        pm_manifest = json.loads(paths["pm25_manifest"].read_text())
        wind_request = json.loads(paths["request"].read_text())
        validate_wind_request(wind_request)
        if (
            fire_manifest.get("local_day") != "UTC-3"
            or fire_manifest.get("parameters", {}).get("source") != "VIIRS_SNPP_SP"
            or not isinstance(fire_manifest.get("outage_days"), list)
            or pm_manifest.get("local_day") != "UTC-3, mean of 8 three-hourly analyses"
            or not any(
                "CAMS global reanalysis (EAC4)" in s for s in pm_manifest.get("attribution", [])
            )
        ):
            raise ValueError("Verifique as fontes FIRMS VIIRS S-NPP, CAMS EAC4 e os dias UTC−3.")
        centers = _read_centers(paths["regions"])
        _check_receiver_domain(centers)
        sources = source_geometry(centers, RECEIVER)
        wind, wind_metadata = read_era5_wind(paths["era5"], wind_request, sources)
        fires = _read_mart(paths["fires"], ["frp"], [RECEIVER, *sources[CODE]])
        fires.loc[
            pd.to_datetime(fires.date).isin(pd.to_datetime(fire_manifest["outage_days"])), "frp"
        ] = np.nan
        pm25 = _read_mart(paths["pm25"], ["pm25"], [RECEIVER])
        days, report = analyze_transport(
            centers,
            fires,
            wind,
            pm25,
            RECEIVER,
            start=START,
            end=END,
        )
    except (ImportError, OSError, ValueError, KeyError, TypeError) as error:
        return None, {"data": "real", "status": "unavailable", "reason": str(error)}
    return days, {
        "data": "real",
        "status": "historical_exploratory"
        if report["association"]["paired_days"]
        else "unavailable",
        "receiver": RECEIVER,
        "target_period_utc_minus_3": [START, END],
        "era5_dataset": "reanalysis-era5-single-levels",
        "era5_request": wind_request,
        "wind": wind_metadata,
        "inputs": {name: _fingerprint(path) for name, path in paths.items()},
        **report,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--real", action="store_true", help="Executar o piloto histórico.")
    for arg in ["fires", "pm25", "era5", "request", "regions"]:
        parser.add_argument(f"--{arg}", type=Path)
    args = parser.parse_args()
    if args.real:
        inputs = {
            name: getattr(args, name) for name in ["fires", "pm25", "era5", "request", "regions"]
        }
        missing = [name for name, path in inputs.items() if path is None]
        if missing:
            parser.error("Informe os caminhos dos insumos: " + ", ".join(missing))
        _, report = run_real_pilot(**inputs)
    else:
        _, report = analyze_transport(*synthetic_inputs(), "R")
        report = {"data": "synthetic", **report}
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return int(report.get("status") == "unavailable")


if __name__ == "__main__":
    raise SystemExit(main())
