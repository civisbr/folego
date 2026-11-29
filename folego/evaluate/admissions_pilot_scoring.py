"""Score the frozen prospective pilot only after the SIH certifies each target window."""

import fcntl
import json
import math
from datetime import UTC, date, datetime, timedelta

import polars as pl

from ..ingest.common import atomic_write_text, read_json_hashed, sha256_file
from ..models.admissions_ml import HORIZON_DAYS, MATURITY_MONTHS
from ..transform.calendar import region_states
from .admissions_ml import _paired_metrics
from .admissions_pilot import OUTCOMES, ROOT, ZONE

START = date(2026, 11, 29)
DAYS = 365
END = START + timedelta(days=DAYS - 1)
CRITERIA = {
    "minimum_nominal_issue_share": 0.90,
    "maximum_mae_ratio_ml_baseline": 0.95,
    "coverage_80_range": [0.75, 0.85],
    "peaks": "recall and precision both at least the seasonal reference",
}
REGION = "health_region_code"


def issue_attendance(ledger: list[dict], as_of: date) -> dict:
    """Count closed days and the best possible coverage by the end of the pilot."""
    recorded = {entry["issue_date"]: entry for entry in ledger}
    closed_days = max(0, min(DAYS, (as_of - START).days))
    closed_recorded = {
        day: entry for day, entry in recorded.items() if START <= day <= END and day < as_of
    }
    missing = closed_days - len(closed_recorded)
    older = sum(entry["history_shortfall_days"] > 0 for entry in closed_recorded.values())
    needed = math.ceil(DAYS * CRITERIA["minimum_nominal_issue_share"])
    remaining_allowance = DAYS - needed - missing - older
    if remaining_allowance < 0:
        risk = "threshold_unreachable"
    elif remaining_allowance <= (DAYS - needed) // 2:
        risk = "limited_margin"
    else:
        risk = "on_track"
    return {
        "closed_days": closed_days,
        "missing_days": missing,
        "older_history_days": older,
        "nominal_history_days": closed_days - missing - older,
        "today_history_shortfall_days": recorded.get(as_of, {}).get("history_shortfall_days"),
        "remaining_days_allowed_without_nominal_history": remaining_allowance,
        "best_possible_nominal_share": (DAYS - missing - older) / DAYS,
        "coverage_risk": risk,
    }


def score_ledger(
    ledger: list[dict],
    daily: pl.DataFrame,
    certified_start: date,
    certified_end: date,
    regions: set[str],
) -> dict:
    seen = set()
    rows = []
    windows = []
    pending = 0
    for issue in ledger:
        day = issue["issue_date"]
        last = day + timedelta(days=HORIZON_DAYS - 1)
        if not START <= day <= END or day in seen or issue["last_target_date"] != last:
            raise ValueError("Invalid or repeated pilot issuance date")
        seen.add(day)
        predictions = issue["predictions"]
        if len(predictions) != len(regions) or {r[REGION] for r in predictions} != regions:
            raise ValueError("Inconsistent territorial coverage in pilot ledger")
        shortfall = issue["history_shortfall_days"]
        if type(shortfall) is not int or shortfall < 0:
            raise ValueError("Invalid pilot history shortfall")
        if day < certified_start or last > certified_end:
            pending += 1
            continue
        windows.extend(
            {"issue_date": day, "date": day + timedelta(days=lead)} for lead in range(HORIZON_DAYS)
        )
        rows.extend(
            {**prediction, "issue_date": day, "history_shortfall_days": shortfall}
            for prediction in predictions
        )
    report = {
        "scheduled_issues": DAYS,
        "recorded_issues": len(seen),
        "pending_issues": pending,
        "mature_issues": len(seen) - pending,
        "nominal_mature_issues": 0,
        "primary_status": "awaiting_maturity",
        "primary_checks": None,
        "all_mature": None,
        "nominal_history": None,
        "older_history": None,
        "regional": [],
    }
    if certified_end >= END + timedelta(days=HORIZON_DAYS - 1):
        report["primary_status"] = "insufficient_nominal_coverage"
    if not rows:
        return report

    # The certified mart is sparse. An absent region/day contributes zero inside its
    # certified range, including when all five dates for a region are absent.
    totals = (
        pl.DataFrame(windows)
        .join(daily.select("date", REGION, "admissions"), on="date", how="inner")
        .group_by("issue_date", REGION)
        .agg(pl.col("admissions").sum().alias("observed_total"))
    )
    paired = (
        pl.DataFrame(rows)
        .join(totals, on=["issue_date", REGION], how="left", validate="1:1")
        .with_columns(pl.col("observed_total").fill_null(0))
        .sort("issue_date", REGION)
    )
    nominal = paired.filter(pl.col("history_shortfall_days") == 0)
    older = paired.filter(pl.col("history_shortfall_days") > 0)
    nominal_count = nominal["issue_date"].n_unique()
    report.update(
        all_mature=_paired_metrics(paired),
        nominal_history=_paired_metrics(nominal) if nominal.height else None,
        older_history=_paired_metrics(older) if older.height else None,
        nominal_mature_issues=nominal_count,
        regional=[
            {"region": code, **_paired_metrics(group)}
            for (code,), group in paired.group_by(REGION, maintain_order=True)
        ],
    )
    if (
        report["primary_status"] == "insufficient_nominal_coverage"
        and nominal_count / DAYS >= CRITERIA["minimum_nominal_issue_share"]
    ):
        scores = report["nominal_history"]
        ratio = scores["mae_ratio_ml_baseline"]
        coverage = scores["ml"]["coverage_80"]
        low, high = CRITERIA["coverage_80_range"]
        checks = {
            "mae": ratio is not None and ratio <= CRITERIA["maximum_mae_ratio_ml_baseline"],
            "coverage": low <= coverage <= high,
        }
        for metric in ("precision", "recall"):
            ml = scores["ml"]["peaks"][metric]
            baseline = scores["baseline"]["peaks"][metric]
            checks[f"peak_{metric}"] = ml is not None and baseline is not None and ml >= baseline
        report["primary_checks"] = checks
        report["primary_status"] = "criteria_met" if all(checks.values()) else "criteria_not_met"
    return report


def run_scoring() -> dict:
    if not ROOT.is_dir() or not ROOT.resolve().is_relative_to(ROOT.parents[1].absolute()):
        raise ValueError("Local private pilot directory is missing")
    with (ROOT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _score_locked()


def _score_locked() -> dict:
    contract = {
        "criteria": CRITERIA,
        "window": [START.isoformat(), END.isoformat()],
        "recorded_on": START.isoformat(),
    }
    contract_path = ROOT / "evaluation-contract-v1.json"
    if contract_path.exists():
        if json.loads(contract_path.read_text()) != contract:
            raise ValueError("Pilot acceptance criteria differ from the registered contract")
    else:
        atomic_write_text(contract_path, json.dumps(contract, indent=2) + "\n")
    frozen = json.loads((ROOT / "protocol-v1.json").read_text())
    regions = set(region_states(ROOT / "inputs" / frozen["regions"]["filename"]))
    manifest, digest = read_json_hashed(OUTCOMES.with_suffix(".parquet.source.json"))
    if (
        manifest.get("sparse") is not True
        or manifest.get("maturity_months") != MATURITY_MONTHS
        or manifest.get("mode") == "synthetic"
        or manifest.get("synthetic") is True
    ):
        raise ValueError("Expected certified real SIH counts with six-month maturity")
    certified_start, certified_end = map(date.fromisoformat, manifest["admission_window"])

    ledger, issue_hashes = [], {}
    for path in sorted((ROOT / "issues").glob("*.json")):
        day = date.fromisoformat(path.stem)
        if not START <= day <= END:
            continue
        report, issue_hash = read_json_hashed(path)
        if (
            report.get("protocol") != "prospective-v1"
            or report.get("issue_date") != day.isoformat()
            or report.get("frozen_training") != frozen
            or report.get("interval_level") != 0.8
        ):
            raise ValueError(f"Unexpected pilot protocol in {path}")
        issue_hashes[path.stem] = issue_hash
        ledger.append(
            {
                **report,
                "issue_date": day,
                "last_target_date": date.fromisoformat(report["last_target_date"]),
            }
        )

    eligible = pl.col("date").is_between(max(START, certified_start), certified_end)
    daily = (
        pl.scan_parquet(OUTCOMES)
        .filter((pl.col("outcome") == "respiratory") & eligible)
        .group_by("date", REGION)
        .agg(pl.col("admissions").sum())
        .collect()
    )
    scores = score_ledger(ledger, daily, certified_start, certified_end, regions)
    payload = {
        "classification": "private",
        "validated": False,
        "generated_at": datetime.now(UTC).isoformat(),
        **contract,
        "sih_certified_through": certified_end.isoformat(),
        "sih_manifest_sha256": digest,
        "sih_sha256": sha256_file(OUTCOMES),
        "issue_sha256": issue_hashes,
        "attendance": issue_attendance(ledger, datetime.now(ZONE).date()),
        **scores,
    }
    atomic_write_text(
        ROOT / "evaluation.json", json.dumps(payload, indent=2, allow_nan=False) + "\n"
    )
    return payload


if __name__ == "__main__":
    report = run_scoring()
    if report["attendance"]["coverage_risk"] != "on_track":
        print(f"Pilot coverage: {report['attendance']['coverage_risk']}")
    print(
        f"{report['primary_status']}: {report['mature_issues']} mature, "
        f"{report['pending_issues']} pending"
    )
