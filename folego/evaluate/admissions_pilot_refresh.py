"""Refresh the pilot's private certified SIH mart after filling national gaps."""

import fcntl
import json
import os
import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl

from ..ingest.common import atomic_write_text
from ..ingest.sih import STATES
from ..ingest.sih_national import extract_national, national_root
from ..models.admissions_ml import MATURITY_MONTHS
from ..transform.calendar import region_states
from ..transform.national_outcomes import build_national_outcomes, certified_window
from .admissions_pilot import OUTCOMES, ROOT, ZONE

DATA = Path("data")
LOOKUP = DATA / "staging/municipalities.parquet"
IPCA = DATA / "marts/ipca.parquet"
STATUS = ROOT / "sih-refresh.json"


def refresh_competences(last_complete: str, today: date) -> list[date]:
    year, month = map(int, last_complete.split("-"))
    last = year * 12 + month - 1
    closed = today.year * 12 + today.month - 2
    return [date(i // 12, i % 12 + 1, 1) for i in range(last + 1, closed + 1)]


def _manifest(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".source.json")


def _switch_link(link: Path, target: Path) -> None:
    with TemporaryDirectory(dir=link.parent) as temp:
        staged = Path(temp) / link.name
        staged.symlink_to(target)
        staged.replace(link)


def _activate(active: Path, candidate: Path) -> None:
    """Keep the stable filenames and switch both through one generation pointer."""
    parent = active.parent
    pointer = parent / "current"
    paths = (active, _manifest(active))
    if not pointer.is_symlink():
        previous = parent / "previous"
        previous.mkdir(mode=0o700, exist_ok=True)
        for path in paths:
            retained = previous / path.name
            if not retained.exists():
                retained.hardlink_to(path)
            elif not retained.samefile(path):
                raise ValueError("Existing retained mart differs from the live files")
        _switch_link(pointer, Path(previous.name))

    for path in paths:
        expected = Path("current") / path.name
        if path.is_symlink() and path.readlink() == expected:
            continue
        if not path.samefile(pointer / path.name):
            raise ValueError("The stable SIH paths were changed outside the refresh workflow")
        _switch_link(path, expected)

    manifests = (candidate / active.name, candidate / _manifest(active).name)
    if not all(path.is_file() for path in manifests):
        raise ValueError("Cannot activate a partial SIH generation")
    _switch_link(pointer, Path(candidate.name))


def _write_status(report: dict) -> None:
    atomic_write_text(STATUS, json.dumps(report, ensure_ascii=False, indent=2) + "\n")


def _refresh_locked(report: dict) -> None:
    before = json.loads(_manifest(OUTCOMES).read_text())
    first, old_end = map(date.fromisoformat, before["admission_window"])
    report["certified_through"] = old_end.isoformat()
    report["last_complete_competence"] = before["competences"][-1]
    candidates = refresh_competences(before["competences"][-1], datetime.now(ZONE).date())
    attempted = report["attempts"]
    reached = before["competences"][-1]
    for month in candidates:
        month_key = month.strftime("%Y-%m")
        result = extract_national(
            month, month, root=DATA, workers=3, progress=lambda msg: print(msg, flush=True)
        )
        attempt = {
            "competence": month_key,
            "partitions_extracted": result["partitions_extracted"],
            "unpublished": result["unpublished"],
            "failed": result["failed"],
        }
        attempted.append(attempt)
        _write_status(report)
        if result["partitions_extracted"] != len(STATES):
            break
        reached = month_key

    if reached == before["competences"][-1]:
        report["status"] = "awaiting_partitions" if attempted else "up_to_date"
        return

    with (national_root(DATA) / ".lock").open("a") as ingestion_lock:
        fcntl.flock(ingestion_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        window = certified_window(DATA, maturity_months=MATURITY_MONTHS)
        if (
            window["start"] != first
            or window["end"] <= old_end
            or window["competences"][-1] != reached
        ):
            raise ValueError("The certified window changed during the weekly refresh")
        last_month = date.fromisoformat(f"{reached}-01")
        if not IPCA.is_file() or pl.read_parquet(IPCA)["month"].max() < last_month:
            subprocess.run(
                [sys.executable, "-c", "from folego.cli import main; main()", "ipca", "--refresh"],
                check=True,
            )

        with TemporaryDirectory(prefix=".candidate-", dir=OUTCOMES.parent) as staging:
            staged = Path(staging)
            mart = staged / OUTCOMES.name
            counts = build_national_outcomes(
                DATA, LOOKUP, IPCA, mart, maturity_months=MATURITY_MONTHS
            )
            del counts
            candidate_manifest = json.loads(_manifest(mart).read_text())
            if candidate_manifest["admission_window"] != [
                first.isoformat(),
                window["end"].isoformat(),
            ]:
                raise ValueError("Unexpected admission dates in the rebuilt SIH mart")
            frozen = json.loads((ROOT / "protocol-v1.json").read_text())
            expected = region_states(ROOT / "inputs" / frozen["regions"]["filename"])
            observed = (
                pl.scan_parquet(mart)
                .filter(pl.col("outcome") == "respiratory")
                .select(pl.col("health_region_code").unique())
                .collect()["health_region_code"]
            )
            if set(observed) != expected.keys():
                raise ValueError(
                    "The rebuilt respiratory SIH mart differs from the pilot territory"
                )

            generation = OUTCOMES.parent / f"sih-{reached}-{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}"
            with (ROOT / ".lock").open("a") as pilot_lock:
                fcntl.flock(pilot_lock, fcntl.LOCK_EX)
                staged.rename(generation)
                _activate(OUTCOMES, generation)
        report["certified_through"] = window["end"].isoformat()
        report["last_complete_competence"] = reached
        report["status"] = "advanced"


def run_refresh() -> dict:
    if not ROOT.is_dir() or not ROOT.resolve().is_relative_to(DATA.absolute()):
        raise ValueError("Local private pilot directory is missing")
    with (ROOT / ".refresh.lock").open("a") as refresh_lock:
        fcntl.flock(refresh_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        report = {
            "classification": "private",
            "status": "running",
            "started_at": datetime.now(UTC).isoformat(),
            "attempts": [],
        }
        _write_status(report)
        try:
            _refresh_locked(report)
        except Exception as error:
            report["status"] = "failed"
            report["error"] = f"{type(error).__name__}: {error}"
            raise
        finally:
            report["finished_at"] = datetime.now(UTC).isoformat()
            _write_status(report)
    return report


if __name__ == "__main__":
    os.umask(0o077)
    print(json.dumps(run_refresh(), ensure_ascii=False))
