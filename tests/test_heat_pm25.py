import json

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from folego.evaluate.heat_pm25 import (
    ANALYSIS_DATES,
    OUTCOMES,
    calendar_score_covariance,
    prepare_days,
    rate_ratios,
    study,
    study_file,
    synthetic_panel,
)
from folego.ingest.common import sha256_file


def test_recovers_known_interaction_and_null_control():
    results = study(synthetic_panel())
    main = results["models"]["lag_0"]
    respiratory = main[OUTCOMES[0]]
    injuries = main[OUTCOMES[1]]
    assert respiratory["status"] == injuries["status"] == "estimated"
    assert respiratory["rr"]["reference"]["estimate"] == pytest.approx(np.exp(0.06), abs=0.035)
    assert respiratory["rr"]["hot"]["estimate"] == pytest.approx(np.exp(0.22), abs=0.045)
    assert respiratory["rr"]["interaction"]["estimate"] == pytest.approx(np.exp(0.16), abs=0.04)
    assert respiratory["rr"]["interaction"]["lower"] > 1
    assert injuries["rr"]["interaction"]["estimate"] == pytest.approx(1, abs=0.045)
    assert injuries["rr"]["interaction"]["lower"] < 1 < injuries["rr"]["interaction"]["upper"]
    assert respiratory["groups"]["hot"]["days"] == injuries["groups"]["hot"]["days"]
    assert results["models"]["lag_0_2"][OUTCOMES[0]]["status"] == "estimated"


def test_rr_uses_joint_uncertainty_and_reverses_when_baseline_swaps():
    covariance = np.array([[0.04, -0.01], [-0.01, 0.09]])
    result = rate_ratios(np.array([0.1, 0.2]), covariance)
    assert result["hot"]["estimate"] == pytest.approx(np.exp(0.3))
    assert result["hot"]["lower"] == pytest.approx(np.exp(0.3 - 1.95996398454 * np.sqrt(0.11)))
    swap = np.array([[1, 1], [0, -1]])
    reversed_result = rate_ratios(swap @ [0.1, 0.2], swap @ covariance @ swap.T)
    assert reversed_result["hot"] == pytest.approx(result["reference"])
    assert reversed_result["reference"] == pytest.approx(result["hot"])
    assert reversed_result["interaction"]["estimate"] == pytest.approx(np.exp(-0.2))


def test_calendar_hac_uses_actual_days_and_bartlett_weights():
    scores = np.array([[1.0], [2.0], [3.0]])
    days = pd.to_datetime(["2023-01-01", "2023-01-02", "2023-01-04"])
    expected = 1 + 4 + 9 + 2 * (2 / 3) * 1 * 2 + 2 * (1 / 3) * 2 * 3
    assert calendar_score_covariance(days, scores, bandwidth=2)[0, 0] == pytest.approx(expected)


def test_reference_is_unique_and_lags_never_skip_a_gap_or_look_forward():
    panel = synthetic_panel()
    base, reference = prepare_days(panel)
    first = pd.Timestamp(ANALYSIS_DATES[0])
    gap = first + pd.Timedelta(days=11)
    future = first + pd.Timedelta(days=16)
    changed = panel.loc[panel["date"] != gap].copy()
    changed.loc[changed["date"] == future, ["pm25", "temperature"]] += 100
    adjusted, new_reference = prepare_days(changed)
    assert new_reference == reference
    assert reference["days"] == panel.loc[panel["date"].dt.year <= 2018, "date"].nunique()
    assert adjusted.loc[: gap - pd.Timedelta(days=1), "pm25_lag_0_2"].equals(
        base.loc[: gap - pd.Timedelta(days=1), "pm25_lag_0_2"]
    )
    assert pd.isna(adjusted.loc[gap + pd.Timedelta(days=1), "temperature_lag_1"])
    assert pd.isna(adjusted.loc[gap + pd.Timedelta(days=2), "pm25_lag_0_2"])
    day = gap + pd.Timedelta(days=3)
    assert adjusted.at[day, "pm25_lag_0_2"] == pytest.approx(
        adjusted.loc[gap + pd.Timedelta(days=1) : day, "pm25"].mean()
    )


def test_duplicate_keys_and_conflicting_exposure_fail():
    panel = synthetic_panel()
    with pytest.raises(ValueError, match="Duplic"):
        prepare_days(pd.concat([panel, panel.iloc[[0]]]))
    panel.loc[0, "pm25"] += 1
    with pytest.raises(ValueError, match="exposi"):
        prepare_days(panel)


def test_unsupported_models_report_status_without_ratios():
    panel = synthetic_panel()
    active = panel["date"] >= ANALYSIS_DATES[0]
    panel.loc[active, "temperature"] = 25.0
    results = study(panel)
    assert results["models"]["lag_0"][OUTCOMES[0]]["status"] == "regime_insuficiente"
    assert "rr" not in results["models"]["lag_0"][OUTCOMES[0]]

    panel = synthetic_panel()
    _, reference = prepare_days(panel)
    panel.loc[active & panel["temperature"].gt(reference["threshold_c"]), "pm25"] += 100
    result = study(panel)["models"]["lag_0"][OUTCOMES[0]]
    assert result["status"] == "sobreposicao_pm25_insuficiente"
    assert result["pm25_overlap_ug_m3"] == 0
    assert "rr" not in result


def test_models_pair_outcomes_and_suppress_small_aggregates():
    panel = synthetic_panel()
    active = panel["date"] >= ANALYSIS_DATES[0]
    injury = panel["outcome"].eq(OUTCOMES[1])
    panel.loc[active & injury, "admissions"] = 0
    selected = panel.index[active & injury][:2]
    panel.loc[selected[0], "admissions"] = 2
    panel.loc[selected[1], "admissions"] = np.nan
    reports = study(panel)["models"]["lag_0"]
    assert reports[OUTCOMES[0]]["status"] == "estimated"
    assert reports[OUTCOMES[1]]["status"] == "eventos_insuficientes"
    assert "rr" not in reports[OUTCOMES[1]]
    for regime in ("hot", "reference"):
        assert reports[OUTCOMES[1]]["groups"][regime]["admissions"] is None
        assert (
            reports[OUTCOMES[1]]["groups"][regime]["days"]
            == (reports[OUTCOMES[0]]["groups"][regime]["days"])
        )
    assert reports[OUTCOMES[1]]["exclusions"]["admissions_unavailable"] == 1
    assert "population" not in reports[OUTCOMES[0]]


def test_file_reader_selects_only_region_age_and_outcomes(tmp_path):
    panel = synthetic_panel()
    stray = panel.iloc[[0]]
    other_strata = [
        stray.assign(health_region_code="99999"),
        stray.assign(age_group="all"),
        stray.assign(outcome="all"),
    ]
    private = pd.concat([panel, *other_strata], ignore_index=True)
    private["date"] = private["date"].dt.date
    path = tmp_path / "panel.parquet"
    pq.write_table(pa.Table.from_pandas(private), path)
    sidecar = path.with_suffix(".parquet.source.json")
    with pytest.raises(FileNotFoundError, match="panel.parquet.source.json"):
        study_file(path)
    sidecar.write_text(
        json.dumps(
            {
                "dates": ["2012-01-01", "2025-12-30"],
                "admission_window": ["2012-01-01", "2026-01-31"],
                "pm25_source_column": "pm25",
            }
        )
    )
    with pytest.raises(ValueError, match="SHA-256"):
        study_file(path, expected_sha256="0" * 64)
    output = study_file(path, expected_sha256=sha256_file(path))
    assert output["source"]["projected_rows"] == len(panel)
    assert output["source"]["manifest_sha256"] == sha256_file(sidecar)
    assert output["models"] == study(panel)["models"]
