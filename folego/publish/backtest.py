"""Publish historical forecast scores only, never admission forecasts or patient counts."""

import json
import math
import re
from datetime import datetime
from pathlib import Path

from ..ingest.common import atomic_write_text, read_json_hashed
from ..transform.cams_exposure import _portable
from .export_web import STUDY_OUTCOMES, _commit

DESIGN = (
    "issue days 1 Jul-31 Oct 2019-2025, model trained up to 1 July - 62 days; "
    "lead days 0-4 of the 00 UTC CAMS forecast, earlier lags observed; scored on daily counts "
    "per lead day and on each issue's 5-day total; oracle = same model with observed PM2.5, "
    "baseline = refit without PM2.5; time spline 6 df + 3 harmonics; peaks are 5-day totals "
    "above the training P90"
)
METHOD = (
    "Per region and outcome (all ages), one fold per year; each issue day predicts"
    " lead days 0-4 with the archived forecast as future PM2.5 (forecast), with the"
    " observed PM2.5 (observed, an oracle) and without PM2.5 (baseline). MAE/MAPE of"
    " each issue's 5-day total; peaks are 5-day totals above the training P90."
    " Consecutive issues overlap by four days, so one high stretch can count as"
    " several observed peaks and hits."
)
COUNTS = ("regions", "folds", "issue_days", "fold_errors", "stratum_errors", "observed_peaks")
SCORES = (
    "median_mape_forecast",
    "median_mape_baseline",
    "median_mae_ratio_forecast_baseline",
    "share_folds_forecast_better_than_baseline",
)


def _number(value, maximum=None):
    return (
        type(value) in (int, float)
        and math.isfinite(value)
        and value >= 0
        and (maximum is None or value <= maximum)
    )


def export_backtest(source: Path, output: Path) -> dict:
    if source.resolve() == output.resolve():
        raise ValueError("The output cannot replace its evidence source")
    report, digest = read_json_hashed(source)
    if report.get("mode") != "research" or report.get("validated") is not False:
        raise ValueError("The backtest must be marked as unvalidated research")
    if (
        report.get("any_region_dirty") is not False
        or report.get("dirty_check_includes_untracked") is not True
        or report.get("software", {}).get("git_dirty") is not False
        or report.get("software", {}).get("git_dirty_includes_untracked") is not True
        or not report.get("inputs")
        or any(row.get("git_dirty") is not False for row in report["inputs"])
    ):
        raise ValueError("Backtest evidence must trace to clean committed code")
    if (
        report.get("design") != DESIGN
        or report.get("method") != METHOD
        or report.get("model_spec_version") != 7
        or report.get("exposure_source") != "CAMS"
        or report.get("meteorology") != "ERA5"
        or report.get("backtest_inputs")
        != "archived CAMS PM2.5 forecasts; weather, holidays and SRAG observed"
    ):
        raise ValueError("Unsupported backtest design; review the page before publishing")
    generated = report["generated_at"]
    if (
        not isinstance(generated, str)
        or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})", generated
        )
        or datetime.fromisoformat(generated).tzinfo is None
    ):
        raise ValueError("Backtest timestamp must include its time zone")
    regions = report["regions"]
    if not regions or len(set(regions)) != len(regions):
        raise ValueError("Invalid region coverage")
    if {row["region"] for row in report["inputs"]} != set(regions) or len(report["inputs"]) != len(
        regions
    ):
        raise ValueError("Regional provenance does not match coverage")
    results = []
    for row in report["results"]:
        if row["outcome"] not in STUDY_OUTCOMES:
            raise ValueError("Unknown backtest outcome")
        entry = {key: row[key] for key in ("outcome", *COUNTS, *SCORES)}
        if any(type(entry[key]) is not int or entry[key] < 0 for key in COUNTS):
            raise ValueError("Invalid backtest denominator")
        if (
            not 0 < entry["regions"] <= len(regions)
            or not 0 < entry["folds"] <= 7 * entry["regions"]
            or not entry["folds"] <= entry["issue_days"] <= 123 * entry["folds"]
            or entry["observed_peaks"] > entry["issue_days"]
            or entry["folds"] + entry["fold_errors"] > 7 * len(regions)
        ):
            raise ValueError("No evaluated region folds")
        for key in SCORES:
            maximum = 1 if key.startswith("share_") else None
            if entry[key] is not None and not _number(entry[key], maximum):
                raise ValueError("Invalid backtest score")
        for variant in ("forecast", "baseline"):
            scores = row[f"peaks_{variant}"]
            if any(
                scores[key] is not None and not _number(scores[key], 1)
                for key in ("precision", "recall")
            ):
                raise ValueError("Invalid peak score")
            if (
                type(scores["hits"]) is not int
                or not 0 <= scores["hits"] <= entry["observed_peaks"]
            ):
                raise ValueError("Invalid peak denominator")
            expected_recall = (
                scores["hits"] / entry["observed_peaks"] if entry["observed_peaks"] else None
            )
            if (
                (expected_recall is None and scores["recall"] is not None)
                or (
                    expected_recall is not None
                    and (
                        scores["recall"] is None
                        or not math.isclose(
                            scores["recall"], expected_recall, rel_tol=1e-9, abs_tol=1e-12
                        )
                    )
                )
                or (
                    scores["hits"] > 0 and (scores["precision"] is None or scores["precision"] == 0)
                )
            ):
                raise ValueError("Peak scores contradict their denominators")
            entry[f"peaks_{variant}"] = {
                key: scores[key] for key in ("precision", "recall", "hits")
            }
        results.append(entry)
    if len(results) != len(STUDY_OUTCOMES) or {r["outcome"] for r in results} != STUDY_OUTCOMES:
        raise ValueError("Missing or duplicate backtest outcomes")
    payload = {
        "schema_version": "1.0",
        "kind": "admissions_backtest",
        "mode": "research",
        "validated": False,
        "generated_at": generated,
        "regions": len(regions),
        "evaluation": {
            "years": list(range(2019, 2026)),
            "months": [7, 8, 9, 10],
            "lead_days": [0, 1, 2, 3, 4],
            "total_days": 5,
            "training_delay_days": 62,
            "age_group": "all",
            "unit": "admission_counts",
            "aggregation": "median_across_region_year_folds",
        },
        "source": {
            "path": _portable(source),
            "sha256": digest,
            "git_commit": _commit(report),
            "region_commits": sorted({_commit({"software": row}) for row in report["inputs"]}),
            "method": report["method"],
            "design": report["design"],
            "backtest_inputs": report["backtest_inputs"],
        },
        "results": results,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        output,
        json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
        mode=0o644,
    )
    return payload
