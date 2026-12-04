"""Evaluate a frozen calendar rule for choosing a PM2.5 observation window."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import mean, median

import httpx

SOURCE = (
    "https://services1.arcgis.com/OlP4dGNtIcnD3RYf/arcgis/rest/services/"
    "Qualidade_do_ar_dados_horarios_2011_2018/FeatureServer/2/query"
)
TRAIN_START = date(2024, 1, 1)
TEST_START = date(2025, 1, 1)
TEST_END = date(2026, 4, 1)
MORNING = range(7, 10)
AFTERNOON = range(13, 16)
MIN_MONTH_DAYS = 7
SWITCH_MARGIN = 2.0
MAX_ROWS = 10000

Row = tuple[int, float]
Pair = tuple[float, float]


def paired_days(rows: list[Row], *, offset_hours: int) -> dict[date, Pair]:
    hourly: dict[date, dict[int, set[float]]] = defaultdict(lambda: defaultdict(set))
    for stamp, value in rows:
        clock = datetime.fromtimestamp(stamp / 1000, UTC) + timedelta(hours=offset_hours)
        if clock.weekday() < 5 and (clock.hour in MORNING or clock.hour in AFTERNOON):
            hourly[clock.date()][clock.hour].add(value)

    days = {}
    for day, slots in sorted(hourly.items()):
        if all(len(slots.get(hour, ())) == 1 for hour in (*MORNING, *AFTERNOON)):
            days[day] = (
                mean(next(iter(slots[hour])) for hour in MORNING),
                mean(next(iter(slots[hour])) for hour in AFTERNOON),
            )
    return days


def score(days: dict[date, Pair]) -> dict:
    training: dict[int, list[float]] = defaultdict(list)
    for day, (morning, afternoon) in days.items():
        if TRAIN_START <= day < TEST_START:
            training[day.month].append(morning - afternoon)
    estimates = {
        month: median(values) for month, values in training.items() if len(values) >= MIN_MONTH_DAYS
    }
    monthly_rule = [
        {
            "month": month,
            "training_paired_days": len(training.get(month, [])),
            "median_morning_minus_afternoon": estimates.get(month),
            "choose_afternoon": estimates.get(month, -math.inf) >= SWITCH_MARGIN,
        }
        for month in range(1, 13)
    ]

    changes, reductions, fixed_afternoon, oracle = [], [], [], []
    for day, (morning, afternoon) in days.items():
        if TEST_START <= day < TEST_END:
            delta = morning - afternoon
            if estimates.get(day.month, -math.inf) >= SWITCH_MARGIN:
                changes.append(delta)
                reductions.append(delta)
            else:
                reductions.append(0.0)
            fixed_afternoon.append(delta)
            oracle.append(max(0.0, delta))

    weekdays = sum(
        (TEST_START + timedelta(days=day)).weekday() < 5
        for day in range((TEST_END - TEST_START).days)
    )
    return {
        "training_paired_days": sum(map(len, training.values())),
        "monthly_rule": monthly_rule,
        "eligible_weekdays": weekdays,
        "paired_days": len(reductions),
        "days_without_monthly_rule": sum(
            TEST_START <= day < TEST_END and day.month not in estimates for day in days
        ),
        "changes": len(changes),
        "improved_changes": sum(delta > 1e-9 for delta in changes),
        "worse_changes": sum(delta < -1e-9 for delta in changes),
        "equal_changes": sum(abs(delta) <= 1e-9 for delta in changes),
        "mean_reduction_vs_morning": mean(reductions) if reductions else None,
        "always_afternoon_mean_reduction_vs_morning": (
            mean(fixed_afternoon) if fixed_afternoon else None
        ),
        "oracle_mean_reduction_vs_morning": mean(oracle) if oracle else None,
    }


def fetch_rows() -> list[Row]:
    rows = []
    with httpx.Client(timeout=30) as client:
        for year in range(2024, 2027):
            response = client.get(
                SOURCE,
                params={
                    "where": (
                        "codnum = 5 AND pm2_5 >= 0 "
                        f"AND data >= TIMESTAMP '{year}-01-01 00:00:00' "
                        f"AND data < TIMESTAMP '{year + 1}-01-01 00:00:00'"
                    ),
                    "outFields": "data,pm2_5",
                    "orderByFields": "data,objectid",
                    "resultRecordCount": MAX_ROWS,
                    "returnGeometry": "false",
                    "f": "json",
                },
            )
            response.raise_for_status()
            payload = response.json()
            features = payload.get("features")
            if (
                payload.get("error")
                or payload.get("exceededTransferLimit")
                or not isinstance(features, list)
                or len(features) >= MAX_ROWS
            ):
                raise ValueError(f"Unexpected or incomplete ArcGIS data for {year}")
            for feature in features:
                row = feature["attributes"]
                stamp, value = row["data"], row["pm2_5"]
                if type(stamp) is not int or type(value) not in (int, float):
                    raise ValueError("Unexpected ArcGIS measurement type")
                if not math.isfinite(value) or value < 0:
                    raise ValueError("Unexpected ArcGIS concentration")
                rows.append((stamp, value))
    if not rows:
        raise ValueError("No measurements returned for Irajá")
    return sorted(rows)


def build_report(rows: list[Row]) -> dict:
    first = datetime.fromtimestamp(rows[0][0] / 1000, UTC).isoformat()
    last = datetime.fromtimestamp(rows[-1][0] / 1000, UTC).isoformat()
    return {
        "source": SOURCE,
        "station": {"name": "Irajá", "codnum": 5, "municipal_code": "IR"},
        "mode": "retrospective_research",
        "training_start": TRAIN_START.isoformat(),
        "holdout_start": TEST_START.isoformat(),
        "holdout_end_exclusive": TEST_END.isoformat(),
        "source_timestamp_first_as_encoded": first,
        "source_timestamp_last_as_encoded": last,
        "source_rows": len(rows),
        "normalized_rows_sha256": hashlib.sha256(
            json.dumps(rows, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest(),
        "morning_hours": list(MORNING),
        "afternoon_hours": list(AFTERNOON),
        "switch_margin_ug_m3": SWITCH_MARGIN,
        "minimum_monthly_training_days": MIN_MONTH_DAYS,
        "local_clock_as_described_by_publisher": score(paired_days(rows, offset_hours=0)),
        "utc_to_local_sensitivity": score(paired_days(rows, offset_hours=-3)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(fetch_rows())
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
