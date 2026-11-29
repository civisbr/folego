"""Export the fixed 2025 holdout as countrywide rolling five-day totals."""

from datetime import date
from pathlib import Path

import polars as pl

from ..ingest.common import sha256_file

START = date(2025, 1, 1)
END = date(2025, 12, 31)
REGIONS = 439
SERIES = {
    "observed": "observed_total",
    "seasonal": "baseline_prediction",
    "model": "ml_prediction",
}


def historical_payload(test: pl.DataFrame, summary: dict) -> dict:
    if (
        summary["scope"] != "national"
        or summary["synthetic"] is not False
        or summary["results"]["regions"] != REGIONS
    ):
        raise ValueError("A série pública exige a avaliação nacional com dados reais")

    totals = (
        test.group_by("issue_date")
        .agg(
            pl.col("health_region_code").n_unique().alias("regions"),
            pl.len().alias("rows"),
            *(pl.col(column).sum().alias(key) for key, column in SERIES.items()),
        )
        .sort("issue_date")
    )
    if (
        totals["issue_date"].to_list() != pl.date_range(START, END, eager=True).to_list()
        or totals.filter(
            (pl.col("regions") != REGIONS) | (pl.col("rows") != REGIONS) | (pl.col("observed") < 5)
        ).height
    ):
        raise ValueError("Série nacional incompleta ou com contagem observada menor que cinco")
    results = summary["results"]
    return {
        "schema_version": "1.0",
        "kind": "admissions_history",
        "mode": "research",
        "validated": False,
        "regions": REGIONS,
        "horizon_days": 5,
        "source": {
            "inputs": {key: item["sha256"] for key, item in summary["inputs"].items()},
            "software": {
                **summary["software"]["source_sha256"],
                "folego/publish/admissions_history.py": sha256_file(Path(__file__)),
            },
        },
        "metrics_scope": "region_issue",
        "region_issue_pairs": results["issue_days"],
        "mape_positive_totals": results["ml"]["mape_positive_totals"],
        "mape_excluded_zero": results["ml"]["mape_excluded_zero"],
        "metrics": {
            key: {
                name: results[method][name]
                for name in ("mae", "mape", "coverage_80", "mean_interval_width_80")
            }
            for key, method in (("seasonal", "baseline"), ("model", "ml"))
        },
        "series": [
            {
                "date": day.isoformat(),
                "observed": observed,
                "seasonal": round(seasonal, 2),
                "model": round(model, 2),
            }
            for day, _, _, observed, seasonal, model in totals.iter_rows()
        ],
    }
