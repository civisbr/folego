from datetime import date

import polars as pl
import pytest

from folego.evaluate.admissions_pilot_scoring import score_ledger


def test_maturity_exact_window_and_zero_fill():
    issue = date(2026, 11, 29)
    last = date(2026, 12, 3)
    ledger = [
        {
            "issue_date": issue,
            "last_target_date": last,
            "history_shortfall_days": 89,
            "predictions": [
                {
                    "health_region_code": "11001",
                    "peak_threshold": 8,
                    "baseline_prediction": 8,
                    "baseline_lower": 6,
                    "baseline_upper": 10,
                    "ml_prediction": 10,
                    "ml_lower": 9,
                    "ml_upper": 12,
                }
            ],
        }
    ]
    sparse = pl.DataFrame(
        {
            "date": [issue, last, date(2026, 12, 4)],
            "health_region_code": "11001",
            "admissions": [4, 6, 900],
        }
    )
    pending = score_ledger(ledger, sparse, issue, date(2026, 12, 2), {"11001"})
    assert pending["pending_issues"] == 1
    assert pending["all_mature"] is None

    result = score_ledger(ledger, sparse, issue, last, {"11001"})
    assert result["pending_issues"] == 0
    assert result["all_mature"]["ml"]["mae"] == 0
    assert result["all_mature"]["baseline"]["mae"] == 2
    assert result["all_mature"]["ml"]["coverage_80"] == 1
    assert result["all_mature"]["ml"]["peaks"]["hits"] == 1
    assert result["nominal_history"] is None
    assert result["older_history"]["issue_days"] == 1
    assert result["primary_status"] == "awaiting_maturity"
    assert result["regional"][0]["region"] == "11001"

    ledger[0]["predictions"] *= 2
    with pytest.raises(ValueError, match="territorial"):
        score_ledger(ledger, sparse, issue, last, {"11001"})


def test_attendance_counts_closed_days_and_flags_impossible_coverage():
    from folego.evaluate.admissions_pilot_scoring import START, issue_attendance

    early = issue_attendance(
        [{"issue_date": START, "history_shortfall_days": 89}],
        date(2026, 11, 30),
    )
    assert early["closed_days"] == 1
    assert early["missing_days"] == 0
    assert early["older_history_days"] == 1
    assert early["coverage_risk"] == "on_track"

    late = issue_attendance(
        [{"issue_date": START, "history_shortfall_days": 89}],
        date(2027, 1, 6),
    )
    assert late["missing_days"] == 37
    assert late["coverage_risk"] == "threshold_unreachable"
