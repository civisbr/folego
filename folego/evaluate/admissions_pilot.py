"""Private, immutable daily issuance for the prospective admissions pilot."""

import fcntl
import json
import shutil
from datetime import UTC, date, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl

from ..ingest.common import atomic_write_text, sha256_file
from ..ingest.sih_national import software_provenance
from ..models import admissions_ml as model
from ..transform.calendar import holiday_calendar, region_states
from . import admissions_ml as evaluation

ZONE = ZoneInfo("America/Sao_Paulo")
ROOT = Path("data/marts/admissions-pilot")
OUTCOMES = Path("data/marts/outcomes/daily-admissions.parquet")
CALENDAR = Path("data/marts/calendar.parquet")
REGIONS = Path("web/public/data/regions.geojson")


def issue_features(
    daily: pl.DataFrame, calendar: pl.DataFrame, issue: date, cutoff: date
) -> pl.DataFrame:
    """Build the same predictors for an unlabeled issue using whole observed windows."""
    windows = [
        (name, issue - timedelta(days=lag), model.HORIZON_DAYS, "sum")
        for name, lag in zip(model.SEASONAL_FEATURES, model.SEASONAL_LAGS, strict=True)
    ] + [
        (name, cutoff - timedelta(days=width - 1), width, "mean")
        for name, width in zip(model.HISTORY_FEATURES, model.HISTORY_WINDOWS, strict=True)
    ]
    result = calendar.select(model.REGION, "holiday", "optional_holiday")
    if result.is_empty() or result[model.REGION].n_unique() != result.height or cutoff >= issue:
        raise ValueError("Invalid issue calendar or history cutoff")
    for name, start, width, statistic in windows:
        end = start + timedelta(days=width - 1)
        if end > cutoff:
            raise ValueError("Seasonal history falls after the certified cutoff")
        counts = pl.col("admissions")
        value = counts.sum() if statistic == "sum" else counts.mean()
        totals = (
            daily.filter(pl.col("date").is_between(start, end))
            .group_by(model.REGION)
            .agg(
                pl.when(
                    (pl.len() == width)
                    & (pl.col("date").n_unique() == width)
                    & (counts.count() == width)
                )
                .then(value)
                .alias(name)
            )
        )
        result = result.join(totals, on=model.REGION, how="left", validate="1:1")
    phase = (issue.timetuple().tm_yday - 1) * (2 * np.pi / 365.2425)
    result = result.with_columns(
        pl.lit(issue).alias(model.ISSUE),
        pl.lit(issue.weekday()).alias("weekday"),
        pl.lit(np.sin(phase)).alias("year_sin"),
        pl.lit(np.cos(phase)).alias("year_cos"),
        pl.mean_horizontal(model.SEASONAL_FEATURES, ignore_nulls=False).alias(model.BASELINE),
    )
    if result.select(
        pl.any_horizontal(~pl.col(*model.MODEL_FEATURES).is_finite().fill_null(False)).any()
    ).item():
        raise ValueError("Incomplete features for the prospective issuance")
    return result.sort(model.REGION)


def _snapshot(path: Path, store: Path) -> dict:
    """Archive immutable inputs once per content hash, including certification manifests."""
    digest = sha256_file(path)
    name = f"{digest}-{path.name}"
    dest = store / name
    if not dest.exists():
        with TemporaryDirectory(dir=store) as temp:
            staged = Path(temp) / name
            shutil.copyfile(path, staged)
            if sha256_file(staged) != digest:
                raise ValueError(f"Input changed while being archived: {path}")
            staged.chmod(0o400)
            staged.replace(dest)
    return {"filename": name, "sha256": digest}


def _mart_snapshot(path: Path, store: Path) -> dict:
    manifest = _snapshot(path.with_suffix(path.suffix + ".source.json"), store)
    mart = _snapshot(path, store)
    companion = (store / mart["filename"]).with_suffix(path.suffix + ".source.json")
    if not companion.exists():
        companion.hardlink_to(store / manifest["filename"])
    elif sha256_file(companion) != manifest["sha256"]:
        raise ValueError(f"Conflicting manifests for the same mart content: {path}")
    return {"mart": mart, "manifest": manifest}


def run_pilot() -> Path:
    issue = datetime.now(ZONE).date()
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    # This path is intentionally private, including when started by a timer.
    if not ROOT.resolve().is_relative_to(Path("data").absolute()):
        raise ValueError("The pilot directory must stay in the private data tree")
    with (ROOT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _run_locked(issue)


def _run_locked(issue: date) -> Path:
    store = ROOT / "inputs"
    store.mkdir(mode=0o700, exist_ok=True)
    ledger = ROOT / "issues"
    ledger.mkdir(mode=0o700, exist_ok=True)
    output = ledger / f"{issue}.json"
    if output.exists():
        return output

    frozen_file = ROOT / "protocol-v1.json"
    current = _mart_snapshot(OUTCOMES, store)
    sources = {
        Path(path).parent.name + "/" + Path(path).name: sha256_file(Path(path))
        for path in (__file__, model.__file__, evaluation.__file__)
    }
    packages = {name: version(name) for name in ("numpy", "polars", "scikit-learn", "holidays")}
    if frozen_file.exists():
        frozen = json.loads(frozen_file.read_text())
    else:
        frozen = {
            "outcomes": current,
            "calendar": _mart_snapshot(CALENDAR, store),
            "regions": _snapshot(REGIONS, store),
            "sources": sources,
            "packages": packages,
        }
        atomic_write_text(frozen_file, json.dumps(frozen, indent=2) + "\n")
    if frozen["sources"] != sources or frozen["packages"] != packages:
        raise ValueError(
            "Protocol code or dependencies changed. Preserve this pilot before starting a new one."
        )

    calibration_mart = store / frozen["outcomes"]["mart"]["filename"]
    calendar_mart = store / frozen["calendar"]["mart"]["filename"]
    training = model.load_daily_admissions(calibration_mart, calendar_mart)
    features = model.build_admissions_ml_features(training)
    current_mart = store / current["mart"]["filename"]
    daily = (
        training
        if current_mart == calibration_mart
        else model.load_daily_admissions(current_mart, calendar_mart)
    )
    manifest = json.loads((store / current["manifest"]["filename"]).read_text())
    if manifest.get("mode") == "synthetic" or manifest.get("synthetic") is True:
        raise ValueError("A real prospective pilot requires real SIH data")
    certified = date.fromisoformat(manifest["admission_window"][1])
    month = issue.year * 12 + issue.month - 1 - model.MATURITY_MONTHS
    nominal = date(month // 12, month % 12 + 1, 1) - timedelta(days=1)
    cutoff = min(nominal, certified)
    states = region_states(store / frozen["regions"]["filename"])
    if len(states) != 439 or states.keys() != set(daily[model.REGION].unique()):
        raise ValueError("Territorial coverage differs from the frozen national pilot")
    issuance = issue_features(daily, holiday_calendar(issue, issue, states), issue, cutoff)
    calibration, predictions, design = model.predict_admissions_ml(features, issuance=issuance)
    predictions = evaluation._intervals(predictions, evaluation._calibrate(calibration)).drop(
        model.ISSUE, model.TARGET
    )

    issued_at = datetime.now(UTC)
    if issued_at.astimezone(ZONE).date() != issue:
        raise ValueError("Execution crossed midnight; retry for the current date")
    report = {
        "mode": "research",
        "classification": "private",
        "validated": False,
        "protocol": "prospective-v1",
        "issue_date": issue.isoformat(),
        "issued_at": issued_at.isoformat(),
        "last_target_date": (issue + timedelta(days=model.HORIZON_DAYS - 1)).isoformat(),
        "history_cutoff": cutoff.isoformat(),
        "nominal_cutoff": nominal.isoformat(),
        "history_shortfall_days": (nominal - cutoff).days,
        "interval_level": 0.8,
        "outcomes_as_of_issuance": current,
        "frozen_training": frozen,
        "software": software_provenance(),
        "design": design,
        "predictions": predictions.to_dicts(),
    }
    atomic_write_text(output, json.dumps(report, allow_nan=False, indent=2) + "\n")
    return output


if __name__ == "__main__":
    print(run_pilot())
