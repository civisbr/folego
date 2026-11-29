import json
from datetime import date

import numpy as np
import polars as pl
import pytest

from folego.models.admissions_ml import (
    build_admissions_ml_features,
    load_daily_admissions,
    predict_admissions_ml,
)


@pytest.fixture(scope="module")
def synthetic_daily():
    days = pl.date_range(date(2015, 1, 1), date(2026, 1, 4), eager=True)
    rng = np.random.default_rng(42)
    frames = []
    for region, level in [("11001", 5), ("11002", 50)]:
        holiday = rng.random(len(days)) < 0.08
        # Artificial calendar spikes add exactly 100 admissions on their day.
        frames.append(
            pl.DataFrame(
                {
                    "date": days,
                    "health_region_code": region,
                    "admissions": level + 100 * holiday,
                    "holiday": holiday.astype(int),
                    "optional_holiday": 0,
                }
            )
        )
    return pl.concat(frames)


def _first_holdout(features):
    return features.filter(
        (pl.col("issue_date") == date(2025, 1, 1)) & (pl.col("health_region_code") == "11001")
    ).row(0, named=True)


def test_uses_exact_seasonal_lags_and_only_mature_history(synthetic_daily):
    features = build_admissions_ml_features(synthetic_daily)
    original = _first_holdout(features)
    daily = synthetic_daily.filter(pl.col("health_region_code") == "11001")
    reference_dates = [date(2024, 1, 3), date(2023, 1, 4), date(2022, 1, 5)]
    expected = np.mean(
        [daily.filter(pl.col("date") >= day).head(5)["admissions"].sum() for day in reference_dates]
    )
    assert original["baseline_prediction"] == pytest.approx(expected)
    changed = synthetic_daily.with_columns(
        pl.when(pl.col("date") > date(2024, 6, 30))
        .then(pl.col("admissions") + 1_000)
        .otherwise(pl.col("admissions"))
        .alias("admissions")
    )
    after = _first_holdout(build_admissions_ml_features(changed))
    assert after.pop("observed_total") == original.pop("observed_total") + 5_000
    assert after == original


def test_loader_sums_only_respiratory_ages_and_fills_only_certified_days(tmp_path):
    outcomes, calendar = tmp_path / "outcomes.parquet", tmp_path / "calendar.parquet"
    dates = pl.date_range(date(2025, 12, 31), date(2026, 1, 4), eager=True)
    mart = pl.DataFrame(
        {
            "date": [dates[0]] * 6 + [dates[4], date(2026, 1, 5)],
            "health_region_code": ["11001"] * 8,
            "outcome": ["respiratory"] * 4 + ["asthma", "pneumonia"] + ["respiratory"] * 2,
            "age_group": ["0-4", "5-14", "15-59", "60+", "0-4", "0-4", "60+", "60+"],
            "admissions": [1, 2, 3, 4, 15, 26, 40, 99],
        }
    )
    mart.write_parquet(outcomes)
    outcomes.with_suffix(".parquet.source.json").write_text(
        json.dumps(
            {
                "sparse": True,
                "maturity_months": 6,
                "admission_window": ["2025-12-31", "2026-01-04"],
            }
        )
    )
    pl.DataFrame(
        {
            "date": [dates[0]],
            "health_region_code": ["11001"],
            "holiday": [0],
            "optional_holiday": [1],
        }
    ).write_parquet(calendar)

    daily = load_daily_admissions(outcomes, calendar).sort("date")
    assert daily["date"].to_list() == dates.to_list()
    assert daily["admissions"].to_list() == [10, 0, 0, 0, 40]
    assert daily["optional_holiday"].to_list() == [1, None, None, None, None]
    end_issue = build_admissions_ml_features(daily).row(0, named=True)
    assert end_issue["issue_date"] == date(2025, 12, 31)
    assert end_issue["observed_total"] == 50

    mart.with_columns(pl.col("admissions") + 0.5).write_parquet(outcomes)
    with pytest.raises(ValueError, match="must be integer counts"):
        load_daily_admissions(outcomes, calendar)


def test_known_holiday_effect_improves_holdout_against_seasonal_baseline(synthetic_daily):
    features = build_admissions_ml_features(synthetic_daily)
    calibration, test, _ = predict_admissions_ml(features)

    assert calibration["issue_date"].min() == date(2024, 1, 1)
    assert calibration["issue_date"].max() == date(2024, 6, 26)
    assert test["issue_date"].min() == date(2025, 1, 1)
    assert test["issue_date"].max() == date(2025, 12, 31)
    assert test.height == 2 * 365
    ml_mae = (test["observed_total"] - test["ml_prediction"]).abs().mean()
    baseline_mae = (test["observed_total"] - test["baseline_prediction"]).abs().mean()
    assert ml_mae < 0.85 * baseline_mae
