from datetime import date, timedelta
from math import sqrt

import polars as pl
import pytest

from folego.evaluate.pm25_forecast_skill import (
    build_evaluation,
    read_archived_inputs,
    summarize_scores,
)

FORECAST_SCHEMA = {
    "health_region_code": pl.String,
    "issue_date": pl.Date,
    "date": pl.Date,
    "lead_day": pl.Int64,
    "pm25_forecast": pl.Float64,
}
REANALYSIS_SCHEMA = {
    "health_region_code": pl.String,
    "date": pl.Date,
    "pm25": pl.Float64,
}
FIRST = date(2025, 1, 2)
BOUNDARY = date(2024, 12, 31)


@pytest.fixture
def synthetic():
    forecasts = [
        (region, FIRST + timedelta(days=i), FIRST + timedelta(days=i), 0, predicted)
        for region, values in [("001", [15, 10, 35, 45]), ("002", [10, 10, 10, 10])]
        for i, predicted in enumerate(values)
    ]
    forecasts.extend(
        [
            ("001", BOUNDARY, BOUNDARY, 0, 8),
            ("001", BOUNDARY, BOUNDARY + timedelta(days=2), 2, 99),
            ("001", FIRST + timedelta(days=5), FIRST + timedelta(days=5), 0, 30),
            ("001", FIRST + timedelta(days=5), FIRST + timedelta(days=6), 1, 40),
            ("001", date(2025, 12, 31), date(2026, 1, 4), 4, 99),
        ]
    )
    reanalysis = [
        (region, FIRST + timedelta(days=i), value)
        for region, values in [("001", [10, 20, 35, 40]), ("002", [10, 10, 10, 10])]
        for i, value in enumerate(values)
    ]
    reanalysis.extend(
        [
            ("001", BOUNDARY, 8),
            ("001", FIRST + timedelta(days=4), 30),
            ("001", FIRST + timedelta(days=5), 20),
            ("001", date(2026, 1, 4), 50),
        ]
    )
    return (
        pl.DataFrame(forecasts, schema=FORECAST_SCHEMA, orient="row"),
        pl.DataFrame(reanalysis, schema=REANALYSIS_SCHEMA, orient="row"),
    )


def test_synthetic_pm25_error_skill_and_exact_thresholds(synthetic):
    rows = build_evaluation(*synthetic, regions=["001", "002"]).filter(
        pl.col("issue_date").is_between(FIRST, FIRST + timedelta(days=3))
        & (pl.col("lead_day") == 0)
    )
    scores, events = summarize_scores(rows)
    first, constant = scores.to_dicts()
    assert first["partition"] == "test"
    assert first["season"] == "DJF"
    assert first["n"] == 4
    assert first["bias"] == 0
    assert first["mae"] == 5
    assert first["rmse"] == pytest.approx(sqrt(37.5))
    assert first["correlation"] == pytest.approx(618.75 / sqrt(818.75 * 568.75))
    assert first["n_paired"] == 3
    assert first["n_without_baseline"] == 1
    assert first["paired_forecast_mae"] == 5
    assert first["paired_baseline_mae"] == pytest.approx(35 / 3)
    assert first["mae_skill"] == pytest.approx(1 - 15 / 35)
    assert constant["correlation"] is None
    assert constant["paired_baseline_mae"] == 0
    assert constant["mae_skill"] is None
    low, high, constant_low, _ = events.to_dicts()
    assert (low["threshold"], low["tp"], low["fp"], low["fn"], low["tn"]) == (15, 2, 1, 1, 0)
    assert (low["n_reference_positive"], low["n_forecast_positive"]) == (3, 3)
    assert low["sensitivity"] == pytest.approx(2 / 3)
    assert low["precision"] == pytest.approx(2 / 3)
    assert low["false_alarm_ratio"] == pytest.approx(1 / 3)
    assert (high["threshold"], high["tp"], high["fp"], high["fn"], high["tn"]) == (35, 2, 0, 0, 2)
    assert (constant_low["tp"], constant_low["fp"], constant_low["fn"], constant_low["tn"]) == (
        0,
        0,
        0,
        4,
    )
    assert constant_low["sensitivity"] is None
    assert constant_low["precision"] is None
    assert constant_low["false_alarm_ratio"] is None


def test_calendar_exclusions_and_no_skipping_the_previous_issue(synthetic):
    forecasts, eac4 = synthetic
    # A lead at the first issue in the test can use the last development day's D0.
    edge = pl.DataFrame(
        [("001", date(2025, 1, 1), FIRST, 1, 12)], schema=FORECAST_SCHEMA, orient="row"
    )
    rows = build_evaluation(pl.concat([forecasts, edge]), eac4, regions=["001", "002"]).filter(
        pl.col("health_region_code") == "001"
    )

    def row(day, lead):
        return rows.filter((pl.col("issue_date") == day) & (pl.col("lead_day") == lead)).row(
            0, named=True
        )

    assert row(BOUNDARY, 0)["status"] == "evaluated"
    assert row(BOUNDARY, 2)["status"] == "cross_partition"
    assert row(BOUNDARY, 2)["forecast_available"]
    assert row(date(2025, 12, 31), 4)["status"] == "cross_partition"
    assert row(date(2025, 1, 1), 1)["pm25_baseline"] == 8
    assert row(FIRST + timedelta(days=4), 0)["status"] == "missing_forecast"
    assert row(FIRST + timedelta(days=5), 0)["status"] == "evaluated"
    assert row(FIRST + timedelta(days=5), 0)["pm25_baseline"] is None
    assert row(FIRST + timedelta(days=5), 1)["status"] == "missing_eac4"
    by_lead, _ = summarize_scores(rows, by=("partition", "lead_day"))
    report = by_lead.filter((pl.col("partition") == "test") & (pl.col("lead_day") == 4)).row(
        0, named=True
    )
    assert report["n_calendar"] == 365
    assert report["n_eligible"] == 361
    assert report["n_cross_partition"] == 4
    assert report["n_cross_partition_with_forecast"] == 1
    assert report["n_missing_forecast"] == 361
    assert report["n"] == 0
    assert report["bias"] is None


def test_baseline_uses_only_prior_d0_of_same_region(synthetic):
    forecasts, eac4 = synthetic
    cutoff = FIRST + timedelta(days=2)
    rows = build_evaluation(forecasts, eac4, regions=["001", "002"])
    modified_forecasts = forecasts.with_columns(
        pl.when(pl.col("issue_date") >= cutoff)
        .then(pl.col("pm25_forecast") + 100)
        .otherwise(pl.col("pm25_forecast"))
        .alias("pm25_forecast")
    )
    modified_eac4 = eac4.with_columns(pl.col("pm25") + 100)
    updated = build_evaluation(modified_forecasts, modified_eac4, regions=["001", "002"])
    for frame in [rows, updated]:
        at_cutoff = frame.filter(pl.col("issue_date") == cutoff)
        assert at_cutoff["pm25_baseline"].to_list() == [10] * 10
        following = frame.filter(pl.col("issue_date") == cutoff + timedelta(days=1))
        expected = [35] * 5 + [10] * 5 if frame is rows else [135] * 5 + [110] * 5
        assert following["pm25_baseline"].to_list() == expected
        next_day = frame.filter((pl.col("issue_date") == FIRST) & (pl.col("lead_day") == 0))
        assert next_day["pm25_baseline"].null_count() == 2
    assert rows.filter(pl.col("issue_date") <= cutoff)["pm25_baseline"].equals(
        updated.filter(pl.col("issue_date") <= cutoff)["pm25_baseline"]
    )


@pytest.mark.parametrize(
    ("column", "value", "message"),
    [
        ("lead_day", 5, "antecedência"),
        ("pm25_forecast", float("nan"), "finitas"),
        ("date", date(2025, 1, 1), "data de validade"),
    ],
)
def test_malformed_forecast_rejected(synthetic, column, value, message):
    forecasts, eac4 = synthetic
    with pytest.raises(ValueError, match=message):
        build_evaluation(
            forecasts.head(1).with_columns(pl.lit(value).alias(column)),
            eac4,
            regions=["001"],
        )


def test_duplicate_keys_rejected(synthetic):
    forecasts, eac4 = synthetic
    with pytest.raises(ValueError, match="duplicadas"):
        build_evaluation(pl.concat([forecasts, forecasts]), eac4, regions=["001", "002"])
    with pytest.raises(ValueError, match="duplicadas"):
        build_evaluation(forecasts, pl.concat([eac4, eac4]), regions=["001", "002"])


def test_real_reader_projects_and_filters_local_parquets(synthetic, tmp_path):
    forecasts, eac4 = synthetic
    with pytest.raises(FileNotFoundError, match="pm25-forecast-daily.parquet"):
        read_archived_inputs(tmp_path, regions=["001"])
    forecasts.with_columns(pl.lit(100).alias("population")).write_parquet(
        tmp_path / "pm25-forecast-daily.parquet"
    )
    eac4.with_columns(pl.lit(100).alias("population")).write_parquet(
        tmp_path / "pm25-daily.parquet"
    )
    actual_forecasts, actual_eac4 = read_archived_inputs(tmp_path, regions=["001"])
    assert actual_forecasts.equals(forecasts.filter(pl.col("health_region_code") == "001"))
    assert actual_eac4.equals(eac4.filter(pl.col("health_region_code") == "001"))


def test_season_uses_target_date(synthetic):
    forecasts, eac4 = synthetic
    forecast = pl.DataFrame(
        [("001", date(2025, 2, 28), date(2025, 3, 1), 1, 20)],
        schema=FORECAST_SCHEMA,
        orient="row",
    )
    reference = pl.DataFrame(
        [("001", date(2025, 3, 1), 25)], schema=REANALYSIS_SCHEMA, orient="row"
    )
    rows = build_evaluation(
        pl.concat([forecasts, forecast]), pl.concat([eac4, reference]), regions=["001"]
    )
    row = rows.filter((pl.col("issue_date") == date(2025, 2, 28)) & (pl.col("lead_day") == 1)).row(
        0, named=True
    )
    assert row["status"] == "evaluated"
    assert row["season"] == "MAM"
