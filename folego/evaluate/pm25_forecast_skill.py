"""Descriptive PM2.5 forecast comparison against CAMS EAC4."""

from collections.abc import Sequence
from datetime import date
from pathlib import Path

import polars as pl

PARTITIONS = (
    ("development", date(2019, 1, 1), date(2024, 12, 31)),
    ("test", date(2025, 1, 1), date(2025, 12, 31)),
)
LEADS = tuple(range(5))
THRESHOLDS = (15.0, 35.0)
SCORE_GROUPS = ("partition", "health_region_code", "season", "lead_day")

FORECAST_COLUMNS = ("health_region_code", "issue_date", "date", "lead_day", "pm25_forecast")
EAC4_COLUMNS = ("health_region_code", "date", "pm25")


def _region_codes(regions: Sequence[str]) -> list[str]:
    if isinstance(regions, str) or not regions:
        raise ValueError("Informe uma sequência de códigos de região de saúde.")
    if any(not isinstance(region, str) or not region.strip() for region in regions):
        raise ValueError("Os códigos selecionados devem ser textos preenchidos.")
    if len(regions) != len(set(regions)):
        raise ValueError("Há códigos de região repetidos no recorte.")
    return list(regions)


def read_archived_inputs(
    directory: str | Path, *, regions: Sequence[str]
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Read only the required columns and selected regions of the two local marts."""
    codes = _region_codes(regions)
    directory = Path(directory)
    forecast_path = directory / "pm25-forecast-daily.parquet"
    eac4_path = directory / "pm25-daily.parquet"
    missing = [str(path) for path in (forecast_path, eac4_path) if not path.is_file()]
    if missing:
        raise FileNotFoundError("Parquets ambientais ausentes: " + ", ".join(missing))
    forecasts = _scan_regions(forecast_path, FORECAST_COLUMNS, codes)
    eac4 = _scan_regions(eac4_path, EAC4_COLUMNS, codes)
    for name, frame in (("CAMS previsão", forecasts), ("CAMS EAC4", eac4)):
        absent = sorted(set(codes) - set(frame["health_region_code"].unique()))
        if absent:
            raise ValueError(f"{name} sem registros para as regiões: {', '.join(absent)}")
    return forecasts, eac4


def _scan_regions(path: Path, columns: Sequence[str], regions: list[str]) -> pl.DataFrame:
    return (
        pl.scan_parquet(path)
        .filter(pl.col("health_region_code").is_in(regions))
        .select(columns)
        .collect()
    )


def _validate_input(
    frame: pl.DataFrame,
    *,
    columns: Sequence[str],
    keys: Sequence[str],
    concentration: str,
    label: str,
) -> None:
    missing = sorted(set(columns) - set(frame.columns))
    if missing:
        raise ValueError(f"{label} sem colunas obrigatórias: {', '.join(missing)}")
    if (
        frame.schema["health_region_code"] != pl.String
        or frame.filter(
            pl.col("health_region_code").str.strip_chars().eq("").fill_null(True)
        ).height
    ):
        raise ValueError(f"{label} requer códigos de região preenchidos como texto.")
    for column in ("date", "issue_date"):
        if column in columns and (frame.schema[column] != pl.Date or frame[column].null_count()):
            raise ValueError(f"{label} requer datas de calendário válidas em {column}.")
    if (
        not frame.schema[concentration].is_numeric()
        or frame.filter(~pl.col(concentration).is_finite().fill_null(False)).height
    ):
        raise ValueError(f"{label} requer concentrações finitas de PM2,5.")
    if frame.select(pl.struct(keys).is_duplicated().any()).item():
        raise ValueError(f"{label} contém chaves duplicadas.")


def build_evaluation(
    forecasts: pl.DataFrame,
    eac4: pl.DataFrame,
    *,
    regions: Sequence[str],
) -> pl.DataFrame:
    """Make a calendar for each issue day, region and lead, retaining coverage status.

    The reference baseline is the same region's D0 of the strict previous calendar day.
    The evaluation compares both products only where issuance and validity share a partition.
    """
    codes = _region_codes(regions)
    forecast_keys = ("health_region_code", "issue_date", "lead_day")
    eac4_keys = ("health_region_code", "date")
    _validate_input(
        forecasts,
        columns=FORECAST_COLUMNS,
        keys=forecast_keys,
        concentration="pm25_forecast",
        label="CAMS previsão",
    )
    _validate_input(
        eac4,
        columns=EAC4_COLUMNS,
        keys=eac4_keys,
        concentration="pm25",
        label="CAMS EAC4",
    )
    if (
        not forecasts.schema["lead_day"].is_integer()
        or forecasts.filter(~pl.col("lead_day").is_in(LEADS).fill_null(False)).height
    ):
        raise ValueError("A previsão requer antecedência inteira entre 0 e 4.")
    if forecasts.filter(
        pl.col("date") != pl.col("issue_date") + pl.duration(days=pl.col("lead_day"))
    ).height:
        raise ValueError("A data de validade deve ser igual à emissão mais a antecedência.")

    forecasts = forecasts.select(forecast_keys + ("pm25_forecast",)).cast(
        {"lead_day": pl.Int64, "pm25_forecast": pl.Float64}
    )
    baseline = forecasts.filter(pl.col("lead_day") == 0).select(
        "health_region_code",
        (pl.col("issue_date") + pl.duration(days=1)).alias("issue_date"),
        pl.col("pm25_forecast").alias("pm25_baseline"),
    )
    calendar = pl.concat(
        [
            pl.DataFrame({"issue_date": pl.date_range(start, end, "1d", eager=True)}).with_columns(
                pl.lit(partition).alias("partition"), pl.lit(end).alias("partition_end")
            )
            for partition, start, end in PARTITIONS
        ]
    )
    return (
        calendar.join(pl.DataFrame({"health_region_code": codes}), how="cross")
        .join(pl.DataFrame({"lead_day": LEADS}), how="cross")
        .with_columns((pl.col("issue_date") + pl.duration(days=pl.col("lead_day"))).alias("date"))
        .join(forecasts, on=forecast_keys, how="left", validate="m:1")
        .join(
            eac4.select(EAC4_COLUMNS).cast({"pm25": pl.Float64}),
            on=eac4_keys,
            how="left",
            validate="m:1",
        )
        .join(baseline, on=("health_region_code", "issue_date"), how="left", validate="m:1")
        .with_columns(
            _season(),
            pl.col("pm25_forecast").is_not_null().alias("forecast_available"),
            pl.when(pl.col("date") > pl.col("partition_end"))
            .then(pl.lit("cross_partition"))
            .when(pl.col("pm25_forecast").is_null())
            .then(pl.lit("missing_forecast"))
            .when(pl.col("pm25").is_null())
            .then(pl.lit("missing_eac4"))
            .otherwise(pl.lit("evaluated"))
            .alias("status"),
        )
        .drop("partition_end")
        .sort("health_region_code", "issue_date", "lead_day")
    )


def _season() -> pl.Expr:
    month = pl.col("date").dt.month()
    return (
        pl.when(month.is_in([12, 1, 2]))
        .then(pl.lit("DJF"))
        .when(month.is_in([3, 4, 5]))
        .then(pl.lit("MAM"))
        .when(month.is_in([6, 7, 8]))
        .then(pl.lit("JJA"))
        .otherwise(pl.lit("SON"))
        .alias("season")
    )


def _ratio(numerator: str, denominator: str) -> pl.Expr:
    return pl.when(pl.col(denominator) > 0).then(pl.col(numerator) / pl.col(denominator))


def summarize_scores(
    rows: pl.DataFrame, *, by: Sequence[str] = SCORE_GROUPS
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Return continuous scores and threshold confusion counts for each requested group."""
    groups = list(by)
    evaluated = pl.col("status") == "evaluated"
    paired = evaluated & pl.col("pm25_baseline").is_not_null()
    crossing = pl.col("status") == "cross_partition"
    forecast_error = pl.col("pm25_forecast") - pl.col("pm25")
    baseline_error = pl.col("pm25_baseline") - pl.col("pm25")
    scores = (
        rows.group_by(groups)
        .agg(
            pl.len().alias("n_calendar"),
            (~crossing).sum().alias("n_eligible"),
            crossing.sum().alias("n_cross_partition"),
            (crossing & pl.col("forecast_available"))
            .sum()
            .alias("n_cross_partition_with_forecast"),
            (pl.col("status") == "missing_forecast").sum().alias("n_missing_forecast"),
            (pl.col("status") == "missing_eac4").sum().alias("n_missing_eac4"),
            evaluated.sum().alias("n"),
            (evaluated & ~paired).sum().alias("n_without_baseline"),
            paired.sum().alias("n_paired"),
            forecast_error.filter(evaluated).mean().alias("bias"),
            forecast_error.filter(evaluated).abs().mean().alias("mae"),
            forecast_error.filter(evaluated).pow(2).mean().sqrt().alias("rmse"),
            pl.corr(pl.col("pm25_forecast").filter(evaluated), pl.col("pm25").filter(evaluated))
            .fill_nan(None)
            .alias("correlation"),
            forecast_error.filter(paired).abs().mean().alias("paired_forecast_mae"),
            baseline_error.filter(paired).abs().mean().alias("paired_baseline_mae"),
        )
        .with_columns((1 - _ratio("paired_forecast_mae", "paired_baseline_mae")).alias("mae_skill"))
        .sort(groups)
    )
    events = pl.concat([_threshold_scores(rows, groups, threshold) for threshold in THRESHOLDS])
    return scores, events.sort(groups + ["threshold"])


def _threshold_scores(rows: pl.DataFrame, groups: list[str], threshold: float) -> pl.DataFrame:
    evaluated = pl.col("status") == "evaluated"
    predicted = pl.col("pm25_forecast") >= threshold
    reference = pl.col("pm25") >= threshold
    return (
        rows.group_by(groups)
        .agg(
            evaluated.sum().alias("n"),
            (evaluated & predicted & reference).sum().alias("tp"),
            (evaluated & predicted & ~reference).sum().alias("fp"),
            (evaluated & ~predicted & reference).sum().alias("fn"),
            (evaluated & ~predicted & ~reference).sum().alias("tn"),
        )
        .with_columns(
            pl.lit(threshold).alias("threshold"),
            (pl.col("tp") + pl.col("fn")).alias("n_reference_positive"),
            (pl.col("tp") + pl.col("fp")).alias("n_forecast_positive"),
        )
        .with_columns(
            _ratio("tp", "n_reference_positive").alias("sensitivity"),
            _ratio("tp", "n_forecast_positive").alias("precision"),
            _ratio("fp", "n_forecast_positive").alias("false_alarm_ratio"),
        )
    )
