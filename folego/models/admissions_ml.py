"""Research benchmark for five-day respiratory admission totals by issue date."""

import json
from collections.abc import Collection
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl
from sklearn import __version__ as sklearn_version
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

from ..transform.national_outcomes import AGE_GROUPS

HORIZON_DAYS = 5
MATURITY_MONTHS = 6
SEASONAL_LAGS = (364, 728, 1092)
HISTORY_WINDOWS = (28, 84)
PARTITIONS = {
    "training": (date(2019, 1, 1), date(2023, 6, 26)),
    "calibration": (date(2024, 1, 1), date(2024, 6, 26)),
    "test": (date(2025, 1, 1), date(2025, 12, 31)),
}
MODEL_PARAMETERS = {
    "loss": "poisson",
    "early_stopping": False,
    "max_iter": 100,
    "learning_rate": 0.08,
    "max_leaf_nodes": 31,
    "min_samples_leaf": 40,
    "l2_regularization": 1.0,
    "max_bins": 127,
    "random_state": 42,
}
REGION = "health_region_code"
ISSUE = "issue_date"
TARGET = "observed_total"
BASELINE = "baseline_prediction"
SEASONAL_FEATURES = tuple(f"total_lag_{lag}" for lag in SEASONAL_LAGS)
HISTORY_FEATURES = tuple(f"daily_mean_{days}" for days in HISTORY_WINDOWS)
MODEL_FEATURES = (
    *SEASONAL_FEATURES,
    BASELINE,
    *HISTORY_FEATURES,
    "weekday",
    "year_sin",
    "year_cos",
    "holiday",
    "optional_holiday",
)


def load_daily_admissions(
    outcomes_path: Path, calendar_path: Path, *, regions: Collection[str] | None = None
) -> pl.DataFrame:
    """Sum only respiratory outcome rows and materialize the certified daily grid."""
    outcomes_path = Path(outcomes_path)
    manifest = json.loads(outcomes_path.with_suffix(".parquet.source.json").read_text())
    if manifest.get("sparse") is not True or manifest.get("maturity_months") != MATURITY_MONTHS:
        raise ValueError("Expected a sparse outcomes mart certified at six months of maturity")
    start, end = (date.fromisoformat(day) for day in manifest["admission_window"])
    if start > end:
        raise ValueError("Invalid certified admission window")
    calendar = pl.scan_parquet(calendar_path).select("date", REGION, "holiday", "optional_holiday")
    calendar_codes = set(calendar.select(pl.col(REGION).unique()).collect()[REGION])
    codes = calendar_codes if regions is None else set(regions)
    if not codes or codes - calendar_codes:
        raise ValueError(
            f"Expected known health regions; unknown: {sorted(codes - calendar_codes)}"
        )

    outcomes = pl.scan_parquet(outcomes_path)
    if not outcomes.collect_schema()["admissions"].is_integer():
        raise ValueError("Outcomes mart admissions must be integer counts")
    outcomes = outcomes.filter(pl.col("date").is_between(start, end))
    mart_codes = set(outcomes.select(pl.col(REGION).cast(pl.String).unique()).collect()[REGION])
    if missing := codes - mart_codes:
        raise ValueError(
            f"Health regions missing from the certified outcomes mart: {sorted(missing)}"
        )
    if regions is None and mart_codes - codes:
        raise ValueError("The outcomes mart contains health regions absent from the calendar")

    respiratory = outcomes.filter(
        (pl.col("outcome") == "respiratory") & pl.col(REGION).cast(pl.String).is_in(sorted(codes))
    ).select("date", pl.col(REGION).cast(pl.String), "age_group", "admissions")
    invalid = respiratory.select(
        (
            ~pl.col("age_group").is_in(AGE_GROUPS)
            | (pl.col("admissions") < 0)
            | pl.col("admissions").is_null()
        )
        .fill_null(True)
        .any()
        .alias("invalid"),
        pl.struct("date", REGION, "age_group").is_duplicated().any().alias("duplicate"),
    ).collect(engine="streaming")
    if any(invalid.row(0)):
        raise ValueError("Invalid or duplicate respiratory outcome cells in the certified mart")
    counts = respiratory.group_by("date", REGION).agg(pl.col("admissions").cast(pl.Int64).sum())
    grid = (
        pl.DataFrame({REGION: sorted(codes)})
        .lazy()
        .join(pl.DataFrame({"date": pl.date_range(start, end, eager=True)}).lazy(), how="cross")
    )
    return (
        grid.join(calendar, on=["date", REGION], how="left", validate="1:1")
        .join(counts, on=["date", REGION], how="left")
        .with_columns(pl.col("admissions").fill_null(0))
        .collect(engine="streaming")
    )


def build_admissions_ml_features(daily: pl.DataFrame) -> pl.DataFrame:
    """Create one row per region/issue using mature volume and known calendar values."""
    if not daily.schema["admissions"].is_integer():
        raise ValueError("Daily admissions must be integer counts")
    issue_day = pl.any_horizontal(pl.col("date").is_between(*p) for p in PARTITIONS.values())
    invalid = daily.select(
        pl.any_horizontal(pl.col("date", REGION, "admissions").is_null()).any().alias("missing"),
        (pl.col("admissions") < 0).any().alias("negative"),
        (
            issue_day
            & ~(
                pl.col("holiday").is_in([0, 1]) & pl.col("optional_holiday").is_in([0, 1])
            ).fill_null(False)
        )
        .any()
        .alias("invalid_holiday"),
        pl.struct("date", REGION).is_duplicated().any().alias("duplicate"),
    )
    if daily.is_empty() or any(invalid.row(0)):
        raise ValueError("Invalid, missing or duplicate daily admissions or calendar rows")
    spans = daily.group_by(REGION).agg(
        pl.col("date").min().alias("first"), pl.col("date").max().alias("last"), pl.len()
    )
    if spans.filter((pl.col("last") - pl.col("first")).dt.total_days() + 1 != pl.col("len")).height:
        raise ValueError("Daily admissions have gaps within a health region")

    ordered = daily.lazy().sort(REGION, "date")
    totals = ordered.with_columns(
        pl.col("admissions")
        .rolling_sum(HORIZON_DAYS)
        .shift(1 - HORIZON_DAYS)
        .over(REGION)
        .alias(TARGET)
    )
    recent = ordered.select(
        REGION,
        pl.col("date").alias("history_end"),
        *[
            pl.col("admissions").rolling_mean(days).over(REGION).alias(name)
            for days, name in zip(HISTORY_WINDOWS, HISTORY_FEATURES, strict=True)
        ],
    )
    days = pl.col("date")
    # Date-based maturity, independent of the issue's position within its month.
    history_end = days.dt.month_start().dt.offset_by(f"-{MATURITY_MONTHS}mo").dt.offset_by("-1d")
    phase = (days.dt.ordinal_day() - 1) * (2 * np.pi / 365.2425)
    return (
        totals.with_columns(
            *[
                pl.col(TARGET).shift(lag).over(REGION).alias(name)
                for lag, name in zip(SEASONAL_LAGS, SEASONAL_FEATURES, strict=True)
            ]
        )
        .filter(issue_day)
        .with_columns(
            history_end.alias("history_end"),
            (days.dt.weekday() - 1).alias("weekday"),
            phase.sin().alias("year_sin"),
            phase.cos().alias("year_cos"),
            pl.mean_horizontal(SEASONAL_FEATURES, ignore_nulls=False).alias(BASELINE),
        )
        .join(recent, on=[REGION, "history_end"], how="left")
        .select(REGION, days.alias(ISSUE), TARGET, *MODEL_FEATURES)
        .sort(REGION, ISSUE)
        .collect()
    )


def predict_admissions_ml(
    features: pl.DataFrame, *, issuance: pl.DataFrame | None = None
) -> tuple[pl.DataFrame, pl.DataFrame, dict]:
    """Fit the fixed protocol and predict its holdout or a separate future issuance."""
    partitions = {}
    metadata_partitions = {}
    region_count = features[REGION].n_unique()
    if (
        features.is_empty()
        or features.select(pl.struct(REGION, ISSUE).is_duplicated().any()).item()
    ):
        raise ValueError("Missing or duplicate region/issue rows")
    for name, (start, end) in PARTITIONS.items():
        frame = features.filter(pl.col(ISSUE).is_between(start, end))
        expected = region_count * ((end - start).days + 1)
        if (
            frame.height != expected
            or frame.select(
                pl.any_horizontal(
                    ~pl.col(TARGET, *MODEL_FEATURES).is_finite().fill_null(False)
                ).any()
            ).item()
        ):
            raise ValueError(f"Incomplete target or features for the {name} period")
        partitions[name] = frame
        metadata_partitions[name] = {
            "issue_start": start.isoformat(),
            "issue_end": end.isoformat(),
            "last_target_date": (end + timedelta(days=HORIZON_DAYS - 1)).isoformat(),
            "region_issue_rows": frame.height,
        }

    train = partitions["training"]
    prediction_frames = [partitions["calibration"]]
    if issuance is None:
        prediction_frames.append(partitions["test"])
    else:
        prediction_frames.append(issuance)
    thresholds = train.group_by(REGION).agg(
        pl.col(TARGET).quantile(0.9, interpolation="linear").alias("peak_threshold")
    )
    model = HistGradientBoostingRegressor(**MODEL_PARAMETERS)
    predictions = []
    # Bound native threads so large national runs don't oversubscribe the host.
    with threadpool_limits(limits=4, user_api="openmp"):
        model.fit(train.select(MODEL_FEATURES).to_numpy(), train[TARGET].to_numpy())
        for frame in prediction_frames:
            predicted = model.predict(frame.select(MODEL_FEATURES).to_numpy())
            predictions.append(
                frame.select(
                    REGION,
                    ISSUE,
                    pl.col(TARGET) if TARGET in frame.columns else pl.lit(None).alias(TARGET),
                    BASELINE,
                )
                .with_columns(pl.Series("ml_prediction", predicted))
                .join(thresholds, on=REGION, how="left", maintain_order="left")
            )
    metadata = {
        "outcome": "respiratory",
        "horizon_days": HORIZON_DAYS,
        "maturity_months": MATURITY_MONTHS,
        "regions": region_count,
        "partitions": metadata_partitions,
        "baseline": {"method": "mean_of_seasonal_totals", "lags_days": list(SEASONAL_LAGS)},
        "history_windows_days": list(HISTORY_WINDOWS),
        "ml": {
            "estimator": type(model).__name__,
            "scikit_learn_version": sklearn_version,
            "parameters": MODEL_PARAMETERS.copy(),
            "features": list(MODEL_FEATURES),
        },
    }
    return predictions[0], predictions[1], metadata
