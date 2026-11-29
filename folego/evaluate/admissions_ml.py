"""Paired evaluation of experimental five-day respiratory admission totals."""

import hashlib
import json
import platform
from collections.abc import Collection
from datetime import UTC, date, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

import numpy as np
import polars as pl

from ..ingest.common import atomic_write_text, read_json_hashed, sha256_file
from ..ingest.sih_national import software_provenance
from ..transform.cams_exposure import _portable
from .metrics import peak_metrics, weekly_metrics

METHODS = ("baseline", "ml")
INTERVAL_LEVEL = 0.80
HORIZON_DAYS = 5
ISSUE_KEY = ("health_region_code", "issue_date")
NUMERIC_COLUMNS = ("observed_total", "peak_threshold", *(f"{m}_prediction" for m in METHODS))


def score_predictions(observed, predicted, lower, upper, *, peak_threshold) -> dict:
    observed, predicted, lower, upper = (
        np.asarray(values, dtype=float) for values in (observed, predicted, lower, upper)
    )
    threshold = np.asarray(peak_threshold, dtype=float)
    if (
        observed.ndim != 1
        or not observed.size
        or any(x.shape != observed.shape for x in (predicted, lower, upper))
        or threshold.shape not in ((), observed.shape)
    ):
        raise ValueError("Séries vazias ou incompatíveis")
    if (
        any(
            not np.isfinite(x).all() or (x < 0).any()
            for x in (observed, predicted, lower, upper, threshold)
        )
        or (lower > upper).any()
    ):
        raise ValueError("Contagens, limiares ou intervalos inválidos")
    error = predicted - observed
    observed_sum = observed.sum()
    true_peak, predicted_peak = observed > threshold, predicted > threshold
    hits = int((true_peak & predicted_peak).sum())
    return {
        **weekly_metrics(observed, predicted),
        "mape_positive_totals": int((observed > 0).sum()),
        "wape": float(100 * np.abs(error).sum() / observed_sum) if observed_sum else None,
        "mean_error": float(error.mean()),
        "coverage_80": float(((observed >= lower) & (observed <= upper)).mean()),
        "mean_interval_width_80": float((upper - lower).mean()),
        "peaks": {
            **peak_metrics(true_peak, predicted_peak),
            "observed": int(true_peak.sum()),
            "predicted": int(predicted_peak.sum()),
            "hits": hits,
            "false_alarms": int(predicted_peak.sum()) - hits,
            "misses": int(true_peak.sum()) - hits,
        },
    }


def _paired(frame: pl.DataFrame, partition: str) -> pl.DataFrame:
    missing = set((*ISSUE_KEY, *NUMERIC_COLUMNS)) - set(frame.columns)
    if missing or frame.is_empty():
        raise ValueError(f"Partição {partition} vazia ou incompleta ({', '.join(sorted(missing))})")
    frame = frame.select(*ISSUE_KEY, pl.col(*NUMERIC_COLUMNS).cast(pl.Float64))
    if frame.schema["issue_date"] != pl.Date or any(frame.null_count().row(0)):
        raise ValueError(f"Datas inválidas ou valores ausentes na partição {partition}")
    if frame.select(pl.struct(*ISSUE_KEY).is_duplicated().any()).item():
        raise ValueError(f"Emissão duplicada na partição {partition}")
    values = pl.col(*NUMERIC_COLUMNS)
    invalid = pl.any_horizontal(~values.is_finite() | (values < 0))
    if frame.select(invalid.any()).item():
        raise ValueError(f"Contagens ou previsões inválidas na partição {partition}")
    return frame.sort(*ISSUE_KEY)


def _calibrate(calibration: pl.DataFrame) -> dict[str, float]:
    observed = calibration["observed_total"].to_numpy()
    # Finite-sample order statistic, clipped to the largest residual if needed.
    rank = min(int(np.ceil(INTERVAL_LEVEL * (len(observed) + 1))), len(observed))
    quantiles = {}
    for method in METHODS:
        predicted = calibration[f"{method}_prediction"].to_numpy()
        scores = abs(observed - predicted) / np.sqrt(1 + predicted)
        quantiles[method] = float(np.partition(scores, rank - 1)[rank - 1])
    return quantiles


def _intervals(test: pl.DataFrame, quantiles: dict[str, float]) -> pl.DataFrame:
    limits = []
    for method, quantile in quantiles.items():
        pred = pl.col(f"{method}_prediction")
        margin = quantile * (1 + pred).sqrt()
        limits.extend(
            (
                (pred - margin).floor().clip(lower_bound=0).alias(f"{method}_lower"),
                (pred + margin).ceil().alias(f"{method}_upper"),
            )
        )
    return test.with_columns(limits)


def _paired_metrics(frame: pl.DataFrame) -> dict:
    observed = frame["observed_total"].to_numpy()
    threshold = frame["peak_threshold"].to_numpy()
    methods = {
        method: score_predictions(
            observed,
            frame[f"{method}_prediction"].to_numpy(),
            frame[f"{method}_lower"].to_numpy(),
            frame[f"{method}_upper"].to_numpy(),
            peak_threshold=threshold,
        )
        for method in METHODS
    }
    baseline_mae = methods["baseline"]["mae"]
    return {
        "issue_days": frame.height,
        **methods,
        "mae_ratio_ml_baseline": methods["ml"]["mae"] / baseline_mae if baseline_mae else None,
    }


def evaluate_predictions(calibration: pl.DataFrame, test: pl.DataFrame) -> tuple[dict, list[dict]]:
    calibration = _paired(calibration, "de calibração")
    test = _paired(test, "de teste")
    calibration_end = calibration["issue_date"].max() + timedelta(days=HORIZON_DAYS - 1)
    if calibration_end >= test["issue_date"].min():
        raise ValueError("Horizontes das partições de calibração e teste se sobrepõem")
    quantiles = _calibrate(calibration)
    test = _intervals(test, quantiles)
    national = _paired_metrics(test)
    regional = []
    wins = {"ml_better": 0, "baseline_better": 0, "ties": 0}
    for (region,), group in test.group_by("health_region_code", maintain_order=True):
        metrics = _paired_metrics(group)
        ml_mae, baseline_mae = metrics["ml"]["mae"], metrics["baseline"]["mae"]
        if ml_mae < baseline_mae:
            wins["ml_better"] += 1
        elif ml_mae > baseline_mae:
            wins["baseline_better"] += 1
        else:
            wins["ties"] += 1
        season = group.filter(pl.col("issue_date").is_between(date(2025, 7, 1), date(2025, 10, 31)))
        regional.append(
            {
                "region": region,
                **metrics,
                "july_october_2025": _paired_metrics(season) if season.height else None,
            }
        )
    national.update(
        regions=len(regional),
        regions_by_mae=wins,
        calibration={
            "issue_days": calibration.height,
            "regions": calibration["health_region_code"].n_unique(),
            **{f"{method}_scaled_error_quantile": q for method, q in quantiles.items()},
        },
    )
    return national, regional


def run_admissions_ml_backtest(
    outcomes_path: Path,
    calendar_path: Path,
    output_dir: Path,
    *,
    regions: Collection[str] | None = None,
    public_history: Path | None = None,
) -> dict:
    """Fit and score a fixed retrospective protocol, then write private and pooled metrics."""
    from ..models import admissions_ml as model
    from . import metrics

    project_web = Path(__file__).resolve().parents[2] / "web"
    if output_dir.resolve().is_relative_to(project_web):
        raise ValueError("Relatórios regionais privados exigem uma pasta fora de web/")
    if public_history is not None:
        if regions is not None:
            raise ValueError("A série pública exige a avaliação nacional com dados reais")
        if public_history.resolve() in {
            outcomes_path.resolve(),
            calendar_path.resolve(),
            outcomes_path.with_suffix(outcomes_path.suffix + ".source.json").resolve(),
            calendar_path.with_suffix(calendar_path.suffix + ".source.json").resolve(),
            (output_dir / "national-summary.json").resolve(),
            (output_dir / "selected-summary.json").resolve(),
        }:
            raise ValueError("A série pública exige um caminho de saída separado")

    outcomes, outcomes_manifest = _describe_input(outcomes_path)
    calendar, calendar_manifest = _describe_input(calendar_path)
    inputs = {
        "outcomes": {
            **outcomes,
            "admission_window": outcomes_manifest.get("admission_window"),
            "competences": outcomes_manifest.get("competences"),
            "maturity_months": outcomes_manifest.get("maturity_months"),
        },
        "calendar": {
            **calendar,
            "dates": calendar_manifest.get("dates"),
            "holidays_package": calendar_manifest.get("holidays_package"),
            "territories_sha256": [
                item["sha256"] for item in calendar_manifest.get("inputs", {}).get("regions", [])
            ],
        },
    }
    software = {
        **software_provenance(),
        "python": platform.python_version(),
        **{package: version(package) for package in ("numpy", "scipy", "scikit-learn", "holidays")},
        "source_sha256": {
            _portable(path): sha256_file(path)
            for path in (Path(__file__), Path(model.__file__), Path(metrics.__file__))
        },
    }
    daily = model.load_daily_admissions(outcomes_path, calendar_path, regions=regions)
    features = model.build_admissions_ml_features(daily)
    calibration, test, design = model.predict_admissions_ml(features)
    national, regional = evaluate_predictions(calibration, test)
    shared = {
        "generated_at": datetime.now(UTC).isoformat(),
        "mode": "research",
        "validated": False,
        "synthetic": any(
            manifest.get("synthetic") is True or manifest.get("mode") == "synthetic"
            for manifest in (outcomes_manifest, calendar_manifest)
        ),
        "scope": "national" if regions is None else "selected_regions",
        "outcome": "respiratory",
        "age_group": "all",
        "horizon_days": HORIZON_DAYS,
        "inputs": inputs,
        "software": software,
        "design": design,
        "intervals": {
            "nominal_coverage": INTERVAL_LEVEL,
            "calibration": (
                "Por método, quantil empírico agrupado do erro absoluto dividido por "
                "sqrt(1 + previsão), com ordem ceil(0,8 * (n + 1)) limitada a n."
            ),
            "bounds": "Arredondamento para fora em contagens, com limite inferior em zero.",
        },
    }
    summary = {**shared, "results": national}
    if public_history is not None:
        from ..publish.admissions_history import historical_payload

        history = historical_payload(test, summary)
    private = {**shared, "classification": "private", "results": regional}
    output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Each summary points to the private metrics for the same run, including concurrent runs.
    private_filename = f"regional-metrics-{uuid4().hex}.json"
    private_text = _json_text(private)
    summary = {
        **summary,
        "private_regional_report": {
            "filename": private_filename,
            "sha256": hashlib.sha256(private_text.encode()).hexdigest(),
        },
    }
    atomic_write_text(output_dir / private_filename, private_text)
    summary_filename = "national-summary.json" if regions is None else "selected-summary.json"
    atomic_write_text(output_dir / summary_filename, _json_text(summary))
    if public_history is not None:
        public_history.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(public_history, _json_text(history), mode=0o644)
    return summary


def _describe_input(path: Path) -> tuple[dict, dict]:
    manifest_path = path.with_suffix(path.suffix + ".source.json")
    manifest, manifest_sha256 = read_json_hashed(manifest_path)
    if not isinstance(manifest, dict):
        raise ValueError(f"Manifesto inválido em {manifest_path}")
    return {
        "path": _portable(path),
        "sha256": sha256_file(path),
        "manifest_sha256": manifest_sha256,
    }, manifest


def _json_text(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
