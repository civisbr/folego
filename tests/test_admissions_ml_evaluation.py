from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from folego.evaluate.admissions_ml import evaluate_predictions, score_predictions


def test_scores_five_day_totals_intervals_and_peaks_with_known_errors():
    observed = np.array([0, 5, 10, 20])
    predicted = np.array([1, 5, 12, 17])
    lower = np.array([0, 5, 10, 14])
    upper = np.array([2, 6, 13, 19])

    metrics = score_predictions(observed, predicted, lower, upper, peak_threshold=10)

    assert metrics["mae"] == pytest.approx(1.5)
    assert metrics["mape"] == pytest.approx(100 * (0 + 0.2 + 0.15) / 3)
    assert metrics["mape_excluded_zero"] == 1
    assert metrics["wape"] == pytest.approx(100 * 6 / 35)
    assert metrics["mean_error"] == 0
    assert metrics["coverage_80"] == pytest.approx(0.75)
    assert metrics["mean_interval_width_80"] == pytest.approx(2.75)
    assert metrics["peaks"] == {
        "observed": 1,
        "predicted": 2,
        "hits": 1,
        "false_alarms": 1,
        "misses": 0,
        "precision": 0.5,
        "recall": 1.0,
    }


def test_zero_totals_and_absent_peaks_keep_their_denominators():
    zeros = np.zeros(3)
    metrics = score_predictions(zeros, zeros, zeros, zeros, peak_threshold=0)

    assert metrics["mae"] == 0
    assert metrics["mape"] is None
    assert metrics["wape"] is None
    assert metrics["mape_excluded_zero"] == 3
    assert metrics["coverage_80"] == 1
    assert metrics["mean_interval_width_80"] == 0
    assert metrics["peaks"] == {
        "observed": 0,
        "predicted": 0,
        "hits": 0,
        "false_alarms": 0,
        "misses": 0,
        "precision": None,
        "recall": None,
    }


def _predictions(start, rows):
    return pl.DataFrame(
        [
            (start + timedelta(days=offset), code, count, baseline, ml, threshold)
            for offset, code, count, baseline, ml, threshold in rows
        ],
        schema=[
            "issue_date",
            "health_region_code",
            "observed_total",
            "baseline_prediction",
            "ml_prediction",
            "peak_threshold",
        ],
        orient="row",
    )


def test_pools_paired_issues_and_calibrates_five_day_intervals():
    calibration = _predictions(
        date(2024, 1, 1),
        [(i, "11004", 0, float(i), float(i) / 2, 6) for i in range(5)]
        + [(0, "11001", 0, 0.0, 0.0, 8)],
    )
    test = _predictions(
        date(2025, 7, 1),
        [
            (0, "11004", 5, 4.0, 6.0, 6),
            (1, "11004", 8, 4.0, 7.0, 6),
            (0, "11001", 2, 1.0, 3.0, 8),
        ],
    )

    national, regional = evaluate_predictions(calibration, test)

    assert national["issue_days"] == 3
    assert national["regions"] == 2
    assert national["baseline"]["mae"] == 2
    assert national["ml"]["mae"] == 1
    assert national["mae_ratio_ml_baseline"] == 0.5
    assert national["regions_by_mae"] == {"ml_better": 1, "baseline_better": 0, "ties": 1}
    assert national["calibration"]["issue_days"] == 6
    assert national["calibration"]["baseline_scaled_error_quantile"] == pytest.approx(
        4 / np.sqrt(5)
    )
    assert national["calibration"]["ml_scaled_error_quantile"] == pytest.approx(2 / np.sqrt(3))
    assert national["ml"]["coverage_80"] == 1
    assert national["ml"]["mean_interval_width_80"] == pytest.approx(22 / 3)
    assert national["ml"]["peaks"]["hits"] == 1
    assert national["baseline"]["peaks"]["misses"] == 1
    assert [row["region"] for row in regional] == ["11001", "11004"]
    assert regional[1]["july_october_2025"]["issue_days"] == 2
    assert regional[1]["july_october_2025"]["ml"]["mae"] == 1


def test_duplicate_or_incomplete_pairs_fail_before_scoring():
    calibration = _predictions(date(2024, 1, 1), [(0, "11004", 1, 1.0, 1.0, 2)])
    test = _predictions(date(2025, 1, 1), [(0, "11004", 1, 1.0, 1.0, 2)])

    with pytest.raises(ValueError, match="duplicada"):
        evaluate_predictions(calibration, pl.concat([test, test]))
    with pytest.raises(ValueError, match="ausentes"):
        evaluate_predictions(calibration, test.with_columns(pl.lit(None).alias("ml_prediction")))
