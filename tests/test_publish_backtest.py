import copy
import hashlib
import json
from pathlib import Path

import pytest

from folego.publish.backtest import export_backtest

EVIDENCE = Path("docs/evidence/forecast-backtest-national-cams-era5-knots15_35.json")


def test_export_backtest_matches_public_asset_and_preserves_scores(tmp_path):
    from test_territory import public_validator

    output = tmp_path / "nested/backtest.json"
    payload = export_backtest(EVIDENCE, output)
    assert output.read_text() == Path("web/public/data/backtest.json").read_text()
    assert output.stat().st_mode & 0o777 == 0o644
    source = json.loads(EVIDENCE.read_text())
    assert payload["source"]["sha256"] == hashlib.sha256(EVIDENCE.read_bytes()).hexdigest()
    assert payload["regions"] == len(source["regions"]) == 413
    assert payload["evaluation"]["unit"] == "admission_counts"
    public_validator().validate(payload)
    for result, original in zip(payload["results"], source["results"], strict=True):
        for key, value in result.items():
            assert value == original[key]
    # Only pooled scores are public: no identifiers, daily counts or individual forecasts.
    assert "inputs" not in payload and "by_lead" not in payload["results"][0]
    assert set(payload["results"][0]) == {
        "outcome",
        "regions",
        "folds",
        "issue_days",
        "fold_errors",
        "stratum_errors",
        "observed_peaks",
        "median_mape_forecast",
        "median_mape_baseline",
        "median_mae_ratio_forecast_baseline",
        "share_folds_forecast_better_than_baseline",
        "peaks_forecast",
        "peaks_baseline",
    }


@pytest.mark.parametrize(
    "invalid",
    [
        "dirty",
        "regional_dirty",
        "unchecked",
        "demonstration",
        "validated",
        "design",
        "outcome",
        "duplicate",
        "nan",
        "negative",
        "fraction",
        "count",
        "provenance",
        "method_object",
        "timestamp",
        "issue_days",
        "fold_count",
        "recall",
    ],
)
def test_export_backtest_rejects_untraceable_or_invalid_evidence(tmp_path, invalid):
    payload = copy.deepcopy(json.loads(EVIDENCE.read_text()))
    if invalid == "dirty":
        payload["software"]["git_dirty"] = True
    elif invalid == "regional_dirty":
        payload["inputs"][0]["git_dirty"] = True
    elif invalid == "unchecked":
        payload["dirty_check_includes_untracked"] = False
    elif invalid == "demonstration":
        payload["mode"] = "demonstration"
    elif invalid == "validated":
        payload["validated"] = True
    elif invalid == "design":
        payload["design"] = "different period"
    elif invalid == "outcome":
        payload["results"][0]["outcome"] = "unknown"
    elif invalid == "duplicate":
        payload["results"][0]["outcome"] = payload["results"][1]["outcome"]
    elif invalid == "nan":
        payload["results"][0]["median_mape_forecast"] = float("nan")
    elif invalid == "negative":
        payload["results"][0]["median_mape_baseline"] = -1
    elif invalid == "fraction":
        payload["results"][0]["peaks_forecast"]["recall"] = 1.1
    elif invalid == "count":
        payload["results"][0]["folds"] = True
    elif invalid == "method_object":
        payload["method"] = {"daily_counts": [1, 2, 3]}
    elif invalid == "timestamp":
        payload["generated_at"] = "2026-W48-6T12:00:00Z"
    elif invalid == "issue_days":
        payload["results"][0]["issue_days"] = 0
    elif invalid == "fold_count":
        payload["results"][0]["folds"] = 10000
    elif invalid == "recall":
        payload["results"][0]["peaks_forecast"]["recall"] = 1
    else:
        payload["inputs"].pop()
    source = tmp_path / "source.json"
    source.write_text(json.dumps(payload))
    output = tmp_path / "backtest.json"
    output.write_text("last valid snapshot")
    with pytest.raises(ValueError):
        export_backtest(source, output)
    assert output.read_text() == "last valid snapshot"


def test_export_backtest_preserves_missing_scores_without_calling_them_zero(tmp_path):
    from test_territory import public_validator

    report = json.loads(EVIDENCE.read_text())
    report["results"][0]["median_mape_forecast"] = None
    source = tmp_path / "source.json"
    source.write_text(json.dumps(report))
    payload = export_backtest(source, tmp_path / "backtest.json")
    assert payload["results"][0]["median_mape_forecast"] is None
    public_validator().validate(payload)


def test_export_backtest_cannot_overwrite_its_source():
    with pytest.raises(ValueError, match="replace its evidence"):
        export_backtest(EVIDENCE, EVIDENCE)


def test_cli_export_backtest_reports_invalid_source(tmp_path, monkeypatch, capsys):
    import sys

    from folego.cli import main

    monkeypatch.setattr(
        sys, "argv", ["folego", "export-backtest", "--source", str(tmp_path / "missing")]
    )
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    assert "Não foi possível exportar a avaliação" in capsys.readouterr().err
