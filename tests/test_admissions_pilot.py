from datetime import date

import polars as pl
import pytest

from folego.evaluate.admissions_pilot import issue_features
from folego.models.admissions_ml import BASELINE, HISTORY_FEATURES, SEASONAL_FEATURES


def test_pilot_uses_only_complete_certified_history():
    issue = date(2026, 11, 29)
    cutoff = date(2026, 1, 31)
    days = pl.date_range(date(2023, 1, 1), date(2026, 5, 1), eager=True)
    observations = pl.DataFrame(
        {"date": days, "health_region_code": "11001", "admissions": 7}
    ).with_columns(pl.when(pl.col("date") > cutoff).then(900).otherwise(7).alias("admissions"))
    calendar = pl.DataFrame(
        {"health_region_code": ["11001"], "holiday": [0], "optional_holiday": [0]}
    )
    features = issue_features(observations, calendar, issue, cutoff).row(0, named=True)
    assert features[BASELINE] == 35
    assert [features[name] for name in SEASONAL_FEATURES] == [35] * 3
    assert [features[name] for name in HISTORY_FEATURES] == [7] * 2
    assert "observed_total" not in features

    incomplete = observations.filter(pl.col("date") != cutoff)
    with pytest.raises(ValueError, match="Incomplete"):
        issue_features(incomplete, calendar, issue, cutoff)
