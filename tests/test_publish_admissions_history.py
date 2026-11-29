import json
from datetime import date
from pathlib import Path

import polars as pl
import pytest
from jsonschema import Draft202012Validator

from folego.publish.admissions_history import historical_payload

DATA = Path(__file__).resolve().parents[1] / "web/public/data"


def test_historical_snapshot_schema_and_all_dates():
    report = json.loads((DATA / "admissions-history.json").read_text())
    Draft202012Validator(json.loads((DATA / "schema.json").read_text())).validate(report)
    dates = pl.date_range(date(2025, 1, 1), date(2025, 12, 31), eager=True)
    assert [row["date"] for row in report["series"]] == [day.isoformat() for day in dates]
    assert report["metrics"]["seasonal"]["mae"] < report["metrics"]["model"]["mae"]


def test_historical_export_rejects_synthetic_or_incomplete_coverage():
    summary = {"scope": "national", "synthetic": True, "results": {"regions": 439}}
    with pytest.raises(ValueError, match="dados reais"):
        historical_payload(pl.DataFrame(), summary)

    summary["synthetic"] = False
    small = pl.DataFrame(
        {
            "issue_date": [date(2025, 1, 1)],
            "health_region_code": ["11001"],
            "observed_total": [3],
            "baseline_prediction": [4.0],
            "ml_prediction": [4.2],
        }
    )
    with pytest.raises(ValueError, match="Série nacional incompleta"):
        historical_payload(small, summary)


def test_private_regional_reports_cannot_enter_web_workspace(tmp_path):
    from folego.evaluate.admissions_ml import run_admissions_ml_backtest

    link = tmp_path / "redirect"
    link.symlink_to(DATA, target_is_directory=True)
    with pytest.raises(ValueError, match="fora de web/"):
        run_admissions_ml_backtest(tmp_path / "outcomes", tmp_path / "calendar", link)
