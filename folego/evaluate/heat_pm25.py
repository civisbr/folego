"""Regional retrospective study of heat modification of PM2.5 associations."""

import argparse
import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import statsmodels.api as sm
from scipy.stats import norm
from statsmodels.tools.sm_exceptions import PerfectSeparationError

from ..ingest.common import read_json_hashed, sha256_file

BASELINE_DATES = ("2012-01-01", "2018-12-31")
ANALYSIS_DATES = ("2019-01-01", "2025-12-30")
REGION = "11004"
AGE_GROUP = "0-4"
OUTCOMES = ("respiratory", "negative_control")
DESIGNS = {"lag_0": "pm25", "lag_0_2": "pm25_lag_0_2"}
KEYS = ["health_region_code", "date", "age_group", "outcome"]
EXPOSURES = ["pm25", "temperature", "humidity", "holiday", "srag"]
COLUMNS = [*KEYS, *EXPOSURES, "admissions"]
HAC_BANDWIDTH = 14
MIN_REFERENCE_COVERAGE = 0.8
MIN_GROUP_DAYS = 30
MIN_GROUP_EVENT_DAYS = 20
MIN_PM_OVERLAP = 10.0


def prepare_days(panel: pd.DataFrame, region: str = REGION) -> tuple[pd.DataFrame, dict]:
    """Make a calendar-aligned table for one region and find the baseline heat threshold."""
    selected = panel.loc[
        panel["age_group"].eq(AGE_GROUP) & panel["outcome"].isin(OUTCOMES), COLUMNS
    ].copy()
    if set(selected["health_region_code"]) != {region}:
        raise ValueError(
            f"O recorte deve conter somente a região {region} e ter dados de 0–4 anos."
        )
    selected["date"] = pd.to_datetime(selected["date"])
    dates = selected["date"]
    if dates.isna().any() or not dates.eq(dates.dt.normalize()).all():
        raise ValueError("O painel deve registrar datas diárias válidas.")
    if selected.duplicated(KEYS).any():
        raise ValueError("Duplicação na chave região, data, idade e desfecho.")
    selected[[*EXPOSURES, "admissions"]] = selected[[*EXPOSURES, "admissions"]].astype(float)
    signals = selected[[*EXPOSURES, "admissions"]].to_numpy()
    if np.isinf(signals).any():
        raise ValueError("O painel contém valores infinitos.")
    admissions = selected["admissions"].dropna()
    if (admissions.lt(0) | admissions.mod(1).ne(0)).any():
        raise ValueError("Internações devem ser contagens inteiras e não negativas.")
    if not selected["holiday"].dropna().isin([0, 1]).all():
        raise ValueError("O feriado deve ser um indicador binário.")
    if (
        selected["pm25"].dropna().lt(0).any()
        or selected["srag"].dropna().lt(0).any()
        or not selected["humidity"].dropna().between(0, 100).all()
    ):
        raise ValueError("PM2,5, umidade ou SRAG fora do domínio esperado.")

    by_day = selected.groupby("date")[EXPOSURES]
    if by_day.nunique().gt(1).any(axis=None):
        raise ValueError("Os desfechos têm exposições incompatíveis na mesma data.")
    outcomes = selected.pivot(index="date", columns="outcome", values="admissions")
    calendar = pd.date_range(BASELINE_DATES[0], ANALYSIS_DATES[1], name="date")
    daily = by_day.first().join(outcomes.reindex(columns=OUTCOMES)).reindex(calendar)
    daily["observed"] = daily.index.isin(dates)
    baseline = daily.loc[slice(*BASELINE_DATES), "temperature"]
    n = int(baseline.notna().sum())
    reference = {
        "dates": BASELINE_DATES,
        "days": n,
        "calendar_days": len(baseline),
        "threshold_c": (
            float(baseline.quantile(0.9)) if n / len(baseline) >= MIN_REFERENCE_COVERAGE else None
        ),
    }
    daily["pm25_lag_0_2"] = daily["pm25"].rolling(window=3, min_periods=3).mean()
    daily["temperature_lag_1"] = daily["temperature"].shift(1)
    return daily, reference


def calendar_score_covariance(
    dates: pd.DatetimeIndex, scores: np.ndarray, bandwidth: int
) -> np.ndarray:
    """HAC score cross-products with Bartlett weights on calendar lags."""
    calendar = pd.date_range(dates.min(), dates.max())
    ordered = pd.DataFrame(scores, index=dates).reindex(calendar, fill_value=0).to_numpy()
    covariance = ordered.T @ ordered
    for lag in range(1, min(bandwidth + 1, len(calendar))):
        cross = ordered[lag:].T @ ordered[:-lag]
        covariance += (1 - lag / (bandwidth + 1)) * (cross + cross.T)
    return covariance


def rate_ratios(coefficients: np.ndarray, covariance: np.ndarray) -> dict:
    """Poisson mean-count ratios for +10 µg/m³ and their interaction contrast."""
    ratios = {}
    for label, contrast in {"reference": [1, 0], "hot": [1, 1], "interaction": [0, 1]}.items():
        value = contrast @ coefficients
        variance = contrast @ covariance @ contrast
        error = norm.ppf(0.975) * np.sqrt(max(0, variance))
        with np.errstate(over="raise", invalid="raise"):
            estimate, lower, upper = np.exp([value, value - error, value + error])
        ratios[label] = {"estimate": float(estimate), "lower": float(lower), "upper": float(upper)}
    return ratios


def _fit_model(data: pd.DataFrame, outcome: str, pm_column: str, threshold: float) -> dict:
    hot = data["temperature"].ge(threshold)
    groups, pm_ranges, events = {}, {}, {}
    for label, mask in (("reference", ~hot), ("hot", hot)):
        group = data.loc[mask]
        events[label] = int(group[outcome].gt(0).sum())
        admissions = int(group[outcome].sum())
        groups[label] = {"days": len(group), "admissions": admissions if admissions >= 5 else None}
        pm = group[pm_column]
        pm_ranges[label] = (
            {
                "min": float(pm.min()),
                "p05": float(pm.quantile(0.05)),
                "p95": float(pm.quantile(0.95)),
                "max": float(pm.max()),
            }
            if len(pm)
            else None
        )
    result = {"groups": groups, "pm25_ug_m3": pm_ranges}
    if min(group["days"] for group in groups.values()) < MIN_GROUP_DAYS:
        return {**result, "status": "regime_insuficiente"}
    overlap = max(
        0.0,
        min(interval["p95"] for interval in pm_ranges.values())
        - max(interval["p05"] for interval in pm_ranges.values()),
    )
    result["pm25_overlap_ug_m3"] = overlap
    if overlap < MIN_PM_OVERLAP:
        return {**result, "status": "sobreposicao_pm25_insuficiente"}
    if min(events.values()) < MIN_GROUP_EVENT_DAYS:
        return {**result, "status": "eventos_insuficientes"}

    temperature = (data["temperature"] - threshold) / 5
    pm = data[pm_column] / 10
    primary = pd.DataFrame({"pm": pm, "pm_hot": pm * hot, "hot": hot}, index=data.index)
    adjustment = pd.DataFrame(
        {
            "temperature": temperature,
            "temperature_squared": temperature**2,
            "prior_temperature": (data["temperature_lag_1"] - threshold) / 5,
            "humidity": (data["humidity"] - 70) / 10,
            "holiday": data["holiday"],
            "srag": data["srag"],
        },
        index=data.index,
    )
    dates = data.index
    calendar = pd.get_dummies(
        pd.DataFrame(
            {"month_year": dates.strftime("%Y-%m"), "weekday": dates.day_name()}, index=dates
        ),
        drop_first=True,
        dtype=float,
    )
    adjustment = adjustment.loc[:, adjustment.nunique().gt(1)]
    design = sm.add_constant(pd.concat([primary, adjustment, calendar], axis=1)).to_numpy(
        dtype=float
    )
    if len(design) <= design.shape[1] or np.linalg.matrix_rank(design) < design.shape[1]:
        return {**result, "status": "posto_insuficiente"}

    observed = data[outcome].to_numpy()
    try:
        fit = sm.GLM(observed, design, family=sm.families.Poisson()).fit(maxiter=100)
        if not fit.converged or not np.isfinite(fit.params).all():
            return {**result, "status": "ajuste_sem_convergencia"}
        expected = fit.fittedvalues
        if not np.isfinite(expected).all() or np.any(expected <= 0):
            return {**result, "status": "ajuste_instavel"}
        residuals = observed - expected
        scores = design * residuals[:, None]
        # The first column is the intercept, then the PM and PM × heat coefficients.
        selectors = np.eye(design.shape[1], dtype=float)[:, 1:3]
        information = design.T @ (design * expected[:, None])
        projected_scores = scores @ np.linalg.solve(information, selectors)
        covariance = calendar_score_covariance(dates, projected_scores, HAC_BANDWIDTH)
        if not np.isfinite(covariance).all():
            return {**result, "status": "ajuste_instavel"}
        ratios = rate_ratios(fit.params[1:3], covariance)
        dispersion = float(np.sum(residuals**2 / expected) / fit.df_resid)
    except (FloatingPointError, ValueError, np.linalg.LinAlgError, PerfectSeparationError):
        return {**result, "status": "ajuste_instavel"}
    if not np.isfinite(dispersion) or not all(
        np.isfinite(value) for interval in ratios.values() for value in interval.values()
    ):
        return {**result, "status": "ajuste_instavel"}
    return {
        **result,
        "status": "estimated",
        "rr": ratios,
        "pearson_dispersion": dispersion,
        "model_parameters": int(design.shape[1]),
    }


def study(panel: pd.DataFrame, region: str = REGION) -> dict:
    """Fit two prespecified exposure windows to the same eligible days per outcome."""
    daily, reference = prepare_days(panel, region)
    active = daily.loc[slice(*ANALYSIS_DATES)]
    threshold = reference["threshold_c"]
    summary = {
        "region": region,
        "age_group": AGE_GROUP,
        "reference": reference,
        "analysis_dates": ANALYSIS_DATES,
        "calendar_days": len(active),
        "hac_calendar_days": HAC_BANDWIDTH,
        "models": {},
    }
    if threshold is None:
        return {**summary, "status": "referencia_insuficiente"}
    for label, exposure in DESIGNS.items():
        observed = active.loc[active["observed"]]
        current = observed.dropna(subset=EXPOSURES)
        with_lags = current.dropna(subset=[exposure, "temperature_lag_1"])
        complete = with_lags.dropna(subset=OUTCOMES)
        exclusions = {
            "absent_days": len(active) - len(observed),
            "current_exposures_unavailable": len(observed) - len(current),
            "lag_unavailable": len(current) - len(with_lags),
            "admissions_unavailable": len(with_lags) - len(complete),
        }
        summary["models"][label] = {
            outcome: {
                "days": len(complete),
                "exclusions": exclusions,
                **_fit_model(complete, outcome, exposure, threshold),
            }
            for outcome in OUTCOMES
        }
    return {**summary, "status": "processed"}


def study_file(path: Path, region: str = REGION, expected_sha256: str | None = None) -> dict:
    """Verify source metadata and read two strata and one region by Parquet predicate."""
    path = Path(path)
    sidecar = path.with_suffix(path.suffix + ".source.json")
    for source in (path, sidecar):
        if not source.is_file():
            raise FileNotFoundError(f"Insumo local indisponível: {source}")
    metadata, sidecar_sha256 = read_json_hashed(sidecar)
    admission_first, admission_last = metadata["admission_window"]
    if not admission_first <= ANALYSIS_DATES[0] <= ANALYSIS_DATES[1] <= admission_last:
        raise ValueError("A janela de análise excede a cobertura certificada das internações.")
    if metadata.get("pm25_source_column") != "pm25":
        raise ValueError("O manifesto deve declarar PM2,5 do CAMS como exposição principal.")
    panel_sha256 = sha256_file(path)
    if expected_sha256 is not None and panel_sha256 != expected_sha256:
        raise ValueError("O SHA-256 do painel difere do valor informado.")
    panel = pq.read_table(
        path,
        columns=COLUMNS,
        use_threads=False,
        pre_buffer=False,
        filters=[
            ("health_region_code", "=", region),
            ("age_group", "=", AGE_GROUP),
            ("outcome", "in", OUTCOMES),
            ("date", ">=", date.fromisoformat(BASELINE_DATES[0])),
            ("date", "<=", date.fromisoformat(ANALYSIS_DATES[1])),
        ],
    ).to_pandas(use_threads=False)
    return {
        "mode": "pesquisa_historica",
        "source": {
            "panel": path.name,
            "panel_bytes": path.stat().st_size,
            "panel_sha256": panel_sha256,
            "manifest_sha256": sidecar_sha256,
            "panel_dates": metadata["dates"],
            "admission_window": metadata["admission_window"],
            "projected_rows": len(panel),
        },
        **study(panel, region),
    }


def synthetic_panel(seed: int = 8602) -> pd.DataFrame:
    """Make fictional counts with log RR×heat of 0.16 (respiratory) and 0 (injuries)."""
    dates = pd.date_range(BASELINE_DATES[0], ANALYSIS_DATES[1])
    rng = np.random.default_rng(seed)
    season = np.sin(dates.day_of_year.to_numpy() * (2 * np.pi / 365.25))
    temperature = 27 + 1.8 * season + rng.normal(0, 1.4, len(dates))
    pm25 = 8 + rng.gamma(3, 6, len(dates))
    humidity = 72 + 4 * season + rng.normal(0, 3, len(dates))
    holiday = rng.binomial(1, 0.045, len(dates))
    srag = np.log1p(rng.poisson(3 + 1.5 * season))
    baseline = dates <= BASELINE_DATES[1]
    threshold = np.quantile(temperature[baseline], 0.9)
    hot = temperature >= threshold
    adjustment = (
        0.04 * (temperature - 27)
        - 0.005 * (temperature - 27) ** 2
        + 0.01 * (np.r_[temperature[0], temperature[:-1]] - 27)
        - 0.01 * (humidity - 72)
        - 0.12 * holiday
        + 0.04 * srag
        + 0.08 * (dates.day_of_week.to_numpy() < 5)
    )
    exposures = pd.DataFrame(
        {
            "date": dates,
            "health_region_code": REGION,
            "age_group": AGE_GROUP,
            "temperature": temperature,
            "pm25": pm25,
            "humidity": humidity,
            "holiday": holiday,
            "srag": srag,
        }
    )
    records = []
    for outcome, intercept, modifier in zip(OUTCOMES, np.log([24, 13]), [0.16, 0.0], strict=True):
        mean = np.exp(intercept + (0.06 + modifier * hot) * pm25 / 10 + 0.07 * hot + adjustment)
        records.append(exposures.assign(outcome=outcome, admissions=rng.poisson(mean)))
    return pd.concat(records, ignore_index=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Interação de calor e PM2,5 nas internações.")
    parser.add_argument("--panel", type=Path, help="Painel local privado para o modo histórico.")
    parser.add_argument("--expected-sha256", help="SHA-256 do painel para conferência opcional.")
    args = parser.parse_args()
    if args.expected_sha256 and args.panel is None:
        parser.error("--expected-sha256 requer --panel.")
    try:
        report = (
            {"mode": "sintetico", **study(synthetic_panel())}
            if args.panel is None
            else study_file(args.panel, expected_sha256=args.expected_sha256)
        )
    except (KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(2, f"Estudo indisponível. {exc}\n")
    print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
