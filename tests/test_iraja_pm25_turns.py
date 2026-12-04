from datetime import UTC, date, datetime

from folego.evaluate.iraja_pm25_turns import paired_days, score


def _rows(day: date, morning: int, afternoon: int) -> list[tuple[int, int]]:
    return [
        (
            int(datetime(day.year, day.month, day.day, hour, 30, tzinfo=UTC).timestamp()) * 1000,
            value,
        )
        for hours, value in ((range(7, 10), morning), (range(13, 16), afternoon))
        for hour in hours
    ]


def test_paired_days_rejects_missing_and_conflicting_hours():
    good = _rows(date(2024, 1, 2), 12, 7)
    bad = _rows(date(2024, 1, 3), 12, 7)
    incomplete = _rows(date(2024, 1, 4), 12, 7)[1:]
    rows = good + [good[0]] + bad + [(bad[1][0], 30)] + incomplete
    assert paired_days(rows, offset_hours=0) == {date(2024, 1, 2): (12, 7)}
    assert paired_days(rows, offset_hours=-3) == {}


def test_model_freezes_the_choice_and_counts_worse_remarkings():
    days = {date(2024, 1, day): (10, 4) for day in (2, 3, 4, 5, 8, 9, 10)}
    days.update(
        {
            date(2025, 1, 2): (10, 4),
            date(2025, 1, 3): (5, 9),
            date(2025, 1, 6): (10, 10),
            date(2025, 2, 3): (12, 3),
        }
    )
    result = score(days)
    assert result["paired_days"] == 4
    assert result["changes"] == 3
    assert result["improved_changes"] == 1
    assert result["worse_changes"] == 1
    assert result["equal_changes"] == 1
    assert result["days_without_monthly_rule"] == 1
    assert result["mean_reduction_vs_morning"] == 0.5
    assert result["always_afternoon_mean_reduction_vs_morning"] == 2.75
    assert result["oracle_mean_reduction_vs_morning"] == 3.75
