from datetime import date

import polars as pl
import pytest

from folego.evaluate.pm25_performance import build_series


def test_performance_keeps_date_lead_and_missing_values_distinct():
    jan1, jan2 = date(2025, 1, 1), date(2025, 1, 2)
    forecasts = pl.DataFrame(
        {
            "issue_date": [date(2024, 12, 31), jan1, jan2],
            "date": [jan1, jan2, jan2],
            "lead_day": [1, 1, 0],
            "pm25_forecast": [99.0, 12.0, 10.0],
        }
    )
    first, second, third, *_ = build_series({jan2: 11.0}, forecasts, {(jan2, 1): 13.0})
    assert first["regional"] == [None] * 5
    assert first["observed"] is None
    assert second == {
        "date": "2025-01-02",
        "observed": 11.0,
        "regional": [10.0, 12.0, None, None, None],
        "cell": [None, 13.0, None, None, None],
    }
    assert third["observed"] is None
    with pytest.raises(ValueError, match="regional inválida"):
        build_series({}, pl.concat([forecasts, forecasts]), {})
