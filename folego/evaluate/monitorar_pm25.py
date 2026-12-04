"""Bounded comparison of regional CAMS forecasts with MonitorAr point measurements."""

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple
from zipfile import ZipFile

import polars as pl

from ..ingest.common import sha256_file
from .pm25_forecast_skill import FORECAST_COLUMNS, LEADS, THRESHOLDS

START = date(2025, 1, 1)
END = date(2025, 12, 31)
MUNICIPALITIES = ("3304557", "3550308", "5300108")
REQUIRED_FIELDS = (
    "id_estacao",
    "id_municipio",
    "no_estacao",
    "dh_medicao",
    "nu_concentracao",
    "st_situacao",
    "cd_flag",
    "cd_normalizado",
)


class HourlyObservation(NamedTuple):
    station: str
    municipality: str
    name: str
    time: datetime
    concentration: float


class DailyObservation(NamedTuple):
    station: str
    municipality: str
    name: str
    day: date
    concentration: float
    hours: int


def read_monitorar(
    archive: Path,
    *,
    municipalities: tuple[str, ...] = MUNICIPALITIES,
    require_validation_flag: bool = False,
) -> Iterator[HourlyObservation]:
    """Read the official 2025 ZIP in place, retaining only the declared pilot municipalities."""
    with ZipFile(archive) as zipped:
        [member] = [entry for entry in zipped.namelist() if entry.lower().endswith(".csv")]
        with zipped.open(member) as source:
            header = next(csv.reader([source.readline().decode("utf-8-sig")]))
            if not set(REQUIRED_FIELDS).issubset(header):
                raise ValueError("O CSV do MonitorAr não contém todas as colunas necessárias.")
            columns = [header.index(field) for field in REQUIRED_FIELDS]
            for line in source:
                # MP2,5 contains the CSV delimiter, so the field is necessarily quoted.
                if b'"MP2,5"' not in line:
                    continue
                row = next(csv.reader([line.decode("utf-8")]))
                if len(row) != len(header):
                    raise ValueError("Linha de MP2,5 com número inesperado de campos.")
                station, municipality, name, stamp, value, state, flag, pollutant = (
                    row[index] for index in columns
                )
                if (
                    municipality not in municipalities
                    or pollutant != "MP2,5"
                    or state != "VA"
                    or flag not in (("V",) if require_validation_flag else ("", "V"))
                    or not station
                    or not value
                ):
                    continue
                timestamp = datetime.fromisoformat(stamp)
                if timestamp.tzinfo is not None:
                    raise ValueError("A análise requer horários sem fuso declarados na exportação.")
                if timestamp.minute or timestamp.second or timestamp.microsecond:
                    continue
                concentration = float(value)
                if math.isfinite(concentration) and concentration >= 0:
                    yield HourlyObservation(station, municipality, name, timestamp, concentration)


def daily_values(
    observations: Iterable[HourlyObservation], *, shift_hours: int = 0, minimum_hours: int = 18
) -> list[DailyObservation]:
    hours = {}
    metadata = {}
    shift = timedelta(hours=shift_hours)
    for record in observations:
        stamp = record.time + shift
        if not START <= stamp.date() <= END:
            continue
        previous = metadata.setdefault(record.station, (record.municipality, record.name))
        if previous[0] != record.municipality:
            raise ValueError("Uma estação possui mais de um município.")
        key = (record.station, stamp)
        if key not in hours:
            hours[key] = record.concentration
        elif hours[key] != record.concentration:
            hours[key] = None
    days = defaultdict(list)
    for (station, stamp), value in sorted(hours.items()):
        if value is not None:
            days[(station, stamp.date())].append(value)
    return [
        DailyObservation(
            station, *metadata[station], day, math.fsum(values) / len(values), len(values)
        )
        for (station, day), values in days.items()
        if len(values) >= minimum_hours
    ]


def select_stations(
    values: Iterable[DailyObservation], municipalities: Iterable[str], *, minimum_days: int = 240
) -> dict:
    counts = Counter((value.municipality, value.station) for value in values)
    names = {value.station: value.name for value in values}
    selection = {}
    for municipality in municipalities:
        candidates = sorted(
            ((-days, station) for (city, station), days in counts.items() if city == municipality)
        )
        count, best = candidates[0] if candidates else (0, None)
        station = best if -count >= minimum_days else None
        selection[municipality] = {
            "station": station,
            "name": names.get(station),
            "best_days": -count,
            "candidates_with_eligible_days": len(candidates),
        }
    return selection


def score_forecasts(
    forecasts: pl.DataFrame,
    values: Iterable[DailyObservation],
    municipality_regions: dict[str, str],
) -> list[dict]:
    forecasts = forecasts.filter(pl.col("issue_date").is_between(START, END)).select(
        FORECAST_COLUMNS
    )
    if forecasts.filter(
        ~pl.col("lead_day").is_in(LEADS).fill_null(False)
        | (pl.col("date") != pl.col("issue_date") + pl.duration(days=pl.col("lead_day"))).fill_null(
            True
        )
        | ~pl.col("pm25_forecast").is_finite().fill_null(False)
        | (pl.col("pm25_forecast") < 0)
    ).height:
        raise ValueError("Há antecedências, datas ou concentrações inválidas na previsão.")
    lookup = {}
    for row in forecasts.iter_rows(named=True):
        key = (row["health_region_code"], row["date"], row["lead_day"])
        if key in lookup:
            raise ValueError("Há previsões duplicadas para a mesma região, data e antecedência.")
        lookup[key] = row["pm25_forecast"]

    by_station = defaultdict(list)
    for value in values:
        by_station[value.station].append(value)
    if not by_station:
        raise ValueError("Nenhuma estação do recorte tem observações elegíveis.")
    output = []
    for station, records in sorted(by_station.items()):
        municipality = records[0].municipality
        region = municipality_regions[municipality]
        if len({value.day for value in records}) != len(records):
            raise ValueError("Há observações diárias duplicadas para a mesma estação.")
        for lead in LEADS:
            observed = [value for value in records if value.day - timedelta(days=lead) >= START]
            pairs = [
                (lookup[key], value.concentration)
                for value in observed
                if (key := (region, value.day, lead)) in lookup
            ]
            output.append(
                {
                    "municipality": municipality,
                    "health_region_code": region,
                    "station": station,
                    "lead_day": lead,
                    "observed_days": len(observed),
                    "outside_window": len(records) - len(observed),
                    "missing_forecast": len(observed) - len(pairs),
                }
                | summarize_pairs(pairs)
            )
    return output


def summarize_pairs(pairs: list[tuple[float, float]]) -> dict:
    errors = [forecast - observed for forecast, observed in pairs]
    results = []
    for threshold in THRESHOLDS:
        flags = Counter(
            (forecast >= threshold, observed >= threshold) for forecast, observed in pairs
        )
        results.append(
            {
                "threshold": threshold,
                "tp": flags[True, True],
                "fp": flags[True, False],
                "fn": flags[False, True],
                "tn": flags[False, False],
            }
        )
    return {
        "n": len(errors),
        "mae": math.fsum(map(abs, errors)) / len(errors) if errors else None,
        "bias": math.fsum(errors) / len(errors) if errors else None,
        "events": results,
    }


def run_study(archive: Path, forecast: Path, municipalities: Path) -> dict:
    readings = list(read_monitorar(archive))
    daily = daily_values(readings)
    selection = select_stations(daily, MUNICIPALITIES)
    selected = {entry["station"] for entry in selection.values() if entry["station"] is not None}
    with municipalities.open(encoding="utf-8") as source:
        region_map = {
            row["ibge_code"]: row["health_region_code"]
            for row in csv.DictReader(source)
            if row["ibge_code"] in MUNICIPALITIES
        }
    if set(region_map) != set(MUNICIPALITIES):
        raise ValueError("Faltam municípios do recorte na correspondência territorial.")
    regions = list(region_map.values())
    forecasts = (
        pl.scan_parquet(forecast)
        .filter(
            pl.col("health_region_code").is_in(regions), pl.col("issue_date").is_between(START, END)
        )
        .select(FORECAST_COLUMNS)
        .collect()
    )
    results = {}
    for offset, values in (
        (0, daily),
        (
            -3,
            daily_values(
                (value for value in readings if value.station in selected), shift_hours=-3
            ),
        ),
    ):
        results[str(offset)] = score_forecasts(
            forecasts, [value for value in values if value.station in selected], region_map
        )
    return {
        "mode": "historical_research",
        "period": [START.isoformat(), END.isoformat()],
        "minimum_hours": 18,
        "minimum_days": 240,
        "timestamp_offsets_hours": [0, -3],
        "selection": selection,
        "scores": results,
        "inputs": {
            "monitorar_zip_sha256": sha256_file(archive),
            "cams_forecast_sha256": sha256_file(forecast),
            "territory_sha256": sha256_file(municipalities),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--monitorar", type=Path, required=True)
    parser.add_argument("--forecast", type=Path, required=True)
    parser.add_argument(
        "--municipalities", type=Path, default=Path("web/public/data/municipalities.csv")
    )
    args = parser.parse_args()
    print(
        json.dumps(
            run_study(args.monitorar, args.forecast, args.municipalities),
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
