import csv
from datetime import date, datetime
from io import StringIO
from zipfile import ZipFile

import polars as pl

from folego.evaluate.monitorar_pm25 import (
    DailyObservation,
    HourlyObservation,
    daily_values,
    read_monitorar,
    score_forecasts,
    select_stations,
)


def reading(station, hour, value, *, day=1, municipality="3550308"):
    return HourlyObservation(station, municipality, station, datetime(2025, 1, day, hour), value)


def test_daily_aggregation_uses_unique_hours_and_drops_conflicts():
    readings = [reading("1", h, 10) for h in range(19)]
    readings += [reading("1", 0, 10), reading("1", 1, 90)]
    readings += [reading("2", h, 100) for h in range(17)]
    values = daily_values(readings)
    assert values == [DailyObservation("1", "3550308", "1", date(2025, 1, 1), 10, 18)]
    assert daily_values([reading("1", 0, 10)], shift_hours=-3, minimum_hours=1) == []


def test_selects_by_coverage_and_reports_municipality_below_minimum():
    values = daily_values(
        [
            reading("1", 0, 10),
            reading("1", 0, 10, day=2),
            reading("2", 0, 1000),
            reading("2", 0, 1000, day=2),
            reading("3", 0, 100, municipality="5300108"),
        ],
        minimum_hours=1,
    )
    selection = select_stations(values, ["3550308", "5300108"], minimum_days=2)
    assert selection["3550308"]["station"] == "1"
    assert selection["5300108"]["station"] is None
    assert selection["5300108"]["best_days"] == 1


def test_threshold_and_missing_forecasts_are_counted_on_the_correct_validity_day():
    frame = pl.DataFrame(
        {
            "health_region_code": ["35016"] * 5,
            "issue_date": [
                date(2025, 1, 1),
                date(2025, 1, 2),
                date(2025, 1, 1),
                date(2024, 12, 31),
                date(2025, 1, 2),
            ],
            "date": [
                date(2025, 1, 1),
                date(2025, 1, 2),
                date(2025, 1, 2),
                date(2025, 1, 1),
                date(2025, 1, 3),
            ],
            "lead_day": [0, 0, 1, 1, 1],
            "pm25_forecast": [15.0, 5.0, 15.0, 100.0, 35.0],
        }
    )
    values = [
        DailyObservation("1", "3550308", "Example", date(2025, 1, d), v, 24)
        for d, v in [(1, 10), (2, 15), (3, 35)]
    ]
    output = score_forecasts(frame, values, {"3550308": "35016"})
    d0, d1 = output[:2]
    assert d0["n"] == 2 and d0["missing_forecast"] == 1 and d0["mae"] == 7.5
    assert d0["events"][0] == {"threshold": 15.0, "tp": 0, "fp": 1, "fn": 1, "tn": 0}
    assert d1["n"] == 2 and d1["observed_days"] == 2 and d1["mae"] == 0
    assert d1["events"][1]["tp"] == 1


def test_archive_rejects_invalid_flag_and_reads_only_concentration(tmp_path):
    stream = StringIO()
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL)
    writer.writerow(
        [
            "id_estacao",
            "id_municipio",
            "no_estacao",
            "dh_medicao",
            "nu_concentracao",
            "st_situacao",
            "cd_flag",
            "cd_normalizado",
        ]
    )
    writer.writerows(
        [
            ["1", "3550308", "Example", "2025-01-01 00:00:00", "12", "VA", "", "MP2,5"],
            ["1", "3550308", "Example", "2025-01-01 01:00:00", "32", "IV", "", "MP2,5"],
            ["1", "3550308", "Example", "2025-01-01 02:00:00", "80", "VA", "X", "MP2,5"],
            ["1", "3550308", "Example", "2025-01-01 03:00:00", "4", "VA", "", "O3"],
        ]
    )
    archive = tmp_path / "example.zip"
    with ZipFile(archive, "w") as zip_file:
        zip_file.writestr("data.csv", stream.getvalue())
    assert list(read_monitorar(archive)) == [reading("1", 0, 12)._replace(name="Example")]
