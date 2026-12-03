"""Historical regional PM2.5 episodes, agreement and exposure proxies."""

import argparse
import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import polars as pl

REGION = "health_region_code"
KEY = [REGION, "date"]
SOURCES = {
    "cams": ("pm25-daily.parquet", "pm25"),
    "merra2": (
        "pm25-merra2-daily.parquet",
        "pm25_merra2",
    ),
}
POPULATION_TOLERANCE = 0.001  # WorldPop inhabitants; permits rounding across grids.
DEMO_REGIONS = ("11004", "12001", "35016")
DEMO_START = date(2019, 1, 1)
DEMO_END = date(2025, 12, 31)
COUNT_COLUMNS = (
    "calendar_days",
    "cams_observed_days",
    "merra2_observed_days",
    "paired_days",
    "cams_only_observed_days",
    "merra2_only_observed_days",
    "neither_observed_days",
    "both_days",
    "cams_only_days",
    "merra2_only_days",
    "neither_days",
    "cams_episodes_started",
    "merra2_episodes_started",
    "cams_exceedance_days",
    "merra2_exceedance_days",
    "cams_episode_days",
    "merra2_episode_days",
    "cams_episode_people_days",
    "merra2_episode_people_days",
    "paired_people_days",
)


@dataclass(frozen=True)
class Atlas:
    daily: pl.DataFrame
    episodes: pl.DataFrame
    annual: pl.DataFrame


def _observations(
    frame: pl.DataFrame,
    source: str,
    start: date,
    end: date,
    region_codes: Sequence[str] | None,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    _, concentration = SOURCES[source]
    if frame.schema.get("date") != pl.Date or frame.schema.get(REGION) != pl.String:
        raise ValueError(f"{source}: a chave exige código textual e data de calendário")
    if frame.select(pl.any_horizontal(pl.col(KEY).is_null()).any()).item():
        raise ValueError(f"{source}: chaves nulas")
    frame = frame.filter(pl.col("date").is_between(start, end))
    if region_codes is not None:
        frame = frame.filter(pl.col(REGION).is_in(region_codes))
    population = pl.col("population")
    pm25 = pl.col(concentration)
    if frame.select(
        ((population <= 0) | ~population.is_finite()).fill_null(True).any()
        | ((pm25 < 0) | ~pm25.is_finite()).fill_null(False).any()
    ).item():
        raise ValueError(f"{source}: população ou PM2,5 inválido")
    if frame.select(pl.struct(KEY).is_duplicated().any()).item():
        raise ValueError(f"{source}: chaves duplicadas na janela do estudo")
    minimum, maximum = f"{source}_population_min", f"{source}_population_max"
    weights = frame.group_by(REGION).agg(
        population.min().alias(minimum), population.max().alias(maximum)
    )
    if weights.select(((pl.col(maximum) - pl.col(minimum)) > POPULATION_TOLERANCE).any()).item():
        raise ValueError(f"{source}: a população varia na mesma região")
    return frame.select(*KEY, pm25.alias(source)), weights


def _episode_days(source: str, threshold: float, min_days: int) -> pl.Expr:
    reading = pl.col(source)
    eligible = (reading >= threshold).fill_null(False)
    run = eligible.rle_id().over(REGION)
    return (
        pl.when(reading.is_not_null())
        .then(eligible & (pl.len().over(REGION, run) >= min_days))
        .alias(f"{source}_episode")
    )


def _episodes(daily: pl.DataFrame, source: str) -> pl.DataFrame:
    episode = pl.col(f"{source}_episode")
    other_source = "merra2" if source == "cams" else "cams"
    other_episode = pl.col(f"{other_source}_episode")
    return (
        daily.with_columns(
            episode.fill_null(False).rle_id().over(REGION).alias("run"),
            pl.col(source).shift(1).over(REGION).is_null().alias("previous_missing"),
            pl.col(source).shift(-1).over(REGION).is_null().alias("next_missing"),
        )
        .filter(episode)
        .group_by(REGION, "run")
        .agg(
            pl.col("date").first().alias("start"),
            pl.col("date").last().alias("end"),
            pl.len().alias("days"),
            pl.col(source).max().alias("peak"),
            other_episode.is_not_null().sum().alias("paired_days"),
            other_episode.sum().alias("overlap_days"),
            pl.col("previous_missing").first().alias("start_uncertain"),
            pl.col("next_missing").last().alias("end_uncertain"),
        )
        .drop("run")
        .with_columns(
            pl.lit(source).alias("source"),
            pl.col("start").dt.year().alias("start_year"),
        )
    )


def _agreement(frame: pl.DataFrame) -> pl.DataFrame:
    event_union = pl.sum_horizontal("both_days", "cams_only_days", "merra2_only_days")
    return frame.with_columns(
        pl.when(event_union > 0).then(pl.col("both_days") / event_union).alias("jaccard"),
        (pl.col("cams_paired_mean") - pl.col("merra2_paired_mean")).alias("paired_mean_difference"),
    )


def _annual(daily: pl.DataFrame, episodes: pl.DataFrame, threshold: float) -> pl.DataFrame:
    cams, merra2 = (pl.col(f"{source}_episode") for source in SOURCES)
    cams_observed, merra2_observed = cams.is_not_null(), merra2.is_not_null()
    paired = cams_observed & merra2_observed
    population = pl.col("population")
    yearly = daily.group_by(REGION, "year").agg(
        population.first(),
        pl.len().alias("calendar_days"),
        cams_observed.sum().alias("cams_observed_days"),
        merra2_observed.sum().alias("merra2_observed_days"),
        paired.sum().alias("paired_days"),
        (cams_observed & ~merra2_observed).sum().alias("cams_only_observed_days"),
        (merra2_observed & ~cams_observed).sum().alias("merra2_only_observed_days"),
        (~cams_observed & ~merra2_observed).sum().alias("neither_observed_days"),
        (paired & cams & merra2).sum().alias("both_days"),
        (paired & cams & ~merra2).sum().alias("cams_only_days"),
        (paired & ~cams & merra2).sum().alias("merra2_only_days"),
        (paired & ~cams & ~merra2).sum().alias("neither_days"),
        population.filter(paired).sum().alias("paired_people_days"),
        *(
            expression
            for source in SOURCES
            for expression in (
                pl.col(source).filter(paired).mean().alias(f"{source}_paired_mean"),
                (pl.col(source) >= threshold).sum().alias(f"{source}_exceedance_days"),
                pl.col(f"{source}_episode").sum().alias(f"{source}_episode_days"),
                population.filter(pl.col(f"{source}_episode"))
                .sum()
                .alias(f"{source}_episode_people_days"),
            )
        ),
    )
    starts = episodes.group_by(REGION, pl.col("start_year").alias("year")).agg(
        *(
            (pl.col("source") == source).sum().alias(f"{source}_episodes_started")
            for source in SOURCES
        )
    )
    return _agreement(
        yearly.join(starts, on=[REGION, "year"], how="left").with_columns(
            *(pl.col(f"{source}_episodes_started").fill_null(0) for source in SOURCES)
        )
    ).sort(REGION, "year")


def build_atlas(
    cams: pl.DataFrame,
    merra2: pl.DataFrame,
    *,
    start: date,
    end: date,
    region_codes: Sequence[str] | None = None,
    threshold: float = 35.0,
    min_days: int = 2,
) -> Atlas:
    """Classify episodes over one inclusive window before annual aggregation."""
    if end < start:
        raise ValueError("a janela final antecede a inicial")
    if not math.isfinite(threshold) or threshold <= 0 or type(min_days) is not int or min_days < 1:
        raise ValueError("o limiar deve ser finito e positivo e a duração um inteiro positivo")
    if region_codes is not None:
        if not region_codes or any(not isinstance(code, str) or not code for code in region_codes):
            raise ValueError("informe códigos regionais textuais e não vazios")
        if len(set(region_codes)) != len(region_codes):
            raise ValueError("códigos regionais duplicados")
    cams, cams_population = _observations(cams, "cams", start, end, region_codes)
    merra2, merra2_population = _observations(merra2, "merra2", start, end, region_codes)
    weights = cams_population.join(merra2_population, on=REGION, how="full", coalesce=True)
    minimum = pl.min_horizontal("cams_population_min", "merra2_population_min")
    maximum = pl.max_horizontal("cams_population_max", "merra2_population_max")
    if weights.select(((maximum - minimum) > POPULATION_TOLERANCE).any()).item():
        raise ValueError("as populações divergem entre CAMS e MERRA-2")
    weights = weights.select(
        REGION, pl.coalesce("cams_population_min", "merra2_population_min").alias("population")
    )
    if region_codes is not None:
        weights = pl.DataFrame({REGION: region_codes}).join(weights, on=REGION, how="left")
    elif weights.is_empty():
        raise ValueError("nenhuma região disponível na janela do estudo")
    calendar = pl.DataFrame({"date": pl.date_range(start, end, eager=True)})
    daily = (
        weights.join(calendar, how="cross")
        .join(cams, on=KEY, how="left")
        .join(merra2, on=KEY, how="left")
        .sort(KEY)
        .with_columns(
            pl.col("date").dt.year().alias("year"),
            *(_episode_days(source, threshold, min_days) for source in SOURCES),
        )
    )
    episodes = pl.concat([_episodes(daily, source) for source in SOURCES]).sort(
        REGION, "source", "start"
    )
    return Atlas(daily=daily, episodes=episodes, annual=_annual(daily, episodes, threshold))


def summarize_atlas(annual: pl.DataFrame) -> pl.DataFrame:
    """Combine selected regions by year, weighting paired means by people-days."""
    paired_weight = pl.col("paired_people_days")
    return _agreement(
        annual.group_by("year").agg(
            pl.col(REGION).n_unique().alias("regions"),
            pl.col(COUNT_COLUMNS).sum(),
            *(
                pl.when(paired_weight.sum() > 0)
                .then((pl.col(f"{source}_paired_mean") * paired_weight).sum() / paired_weight.sum())
                .alias(f"{source}_paired_mean")
                for source in SOURCES
            ),
        )
    ).sort("year")


def load_real_sources(
    data_dir: Path,
    regions_path: Path,
    *,
    start: date,
    end: date,
    region_codes: Sequence[str] | None = None,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Read the matching regional marts without materializing unused rows or columns."""
    files = [data_dir / filename for filename, _ in SOURCES.values()]
    manifests = [path.with_suffix(".parquet.source.json") for path in files]
    missing = [str(path) for path in (*files, *manifests, regions_path) if not path.is_file()]
    if missing:
        raise FileNotFoundError("Modo real indisponível. Arquivos ausentes: " + ", ".join(missing))

    geometry = regions_path.read_bytes()
    region_features = json.loads(geometry)["features"]
    known_codes = {feature["properties"]["code"] for feature in region_features}
    if region_codes is not None and (unknown := set(region_codes) - known_codes):
        raise ValueError(f"regiões ausentes na malha: {', '.join(sorted(unknown))}")
    geometry_sha256 = hashlib.sha256(geometry).hexdigest()
    population_hashes = []
    for manifest in manifests:
        inputs = json.loads(manifest.read_text(encoding="utf-8"))["inputs"]
        population = inputs["population"]
        if (
            len(population) != 1
            or population[0]["path"] != "data/raw/worldpop/bra_ppp_2020_1km.tif"
            or not population[0].get("sha256")
        ):
            raise ValueError(f"{manifest.name}: WorldPop 2020 sem procedência compatível")
        population_hashes.append(population[0]["sha256"])
        if [item["sha256"] for item in inputs["regions"]] != [geometry_sha256]:
            raise ValueError(f"{manifest.name}: malha regional diferente da registrada")
    if len(set(population_hashes)) != 1:
        raise ValueError("os manifestos registram rasters WorldPop diferentes")

    sources = []
    for path, (_, concentration) in zip(files, SOURCES.values(), strict=True):
        query = pl.scan_parquet(path).select(*KEY, "population", concentration)
        query = query.filter(pl.col("date").is_null() | pl.col("date").is_between(start, end))
        if region_codes is not None:
            query = query.filter(pl.col(REGION).is_null() | pl.col(REGION).is_in(region_codes))
        frame = query.collect()
        if unknown := set(frame[REGION].drop_nulls().unique()) - known_codes:
            raise ValueError(f"{path.name}: códigos fora da malha: {', '.join(sorted(unknown))}")
        sources.append(frame)
    return sources[0], sources[1]


def synthetic_sources() -> tuple[pl.DataFrame, pl.DataFrame]:
    """A fixed, calculable example with fictional concentrations and populations."""
    days = pl.date_range(date(2024, 12, 30), date(2025, 1, 5), eager=True)
    example = {
        "11004": (100, [35, 38, 40, None, 42, 45, 8], [35, 8, 8, 44, 46, 8, 8]),
        "12001": (400, [8, 45, 8, 45, 8, 45, 8], [20, 20, 20, 20, 20, 20, 20]),
    }
    frames = []
    for index, (_, concentration) in enumerate(SOURCES.values(), start=1):
        frames.append(
            pl.DataFrame(
                [
                    (day, code, values[0], pm25)
                    for code, values in example.items()
                    for day, pm25 in zip(days, values[index], strict=True)
                    if pm25 is not None
                ],
                schema={
                    "date": pl.Date,
                    REGION: pl.String,
                    "population": pl.Float64,
                    concentration: pl.Float64,
                },
                orient="row",
            )
        )
    return frames[0], frames[1]


def main() -> None:
    parser = argparse.ArgumentParser(description="Atlas histórico regional de PM2,5")
    parser.add_argument(
        "--data-dir", type=Path, required=True, help="diretório dos marts restaurados"
    )
    parser.add_argument("--malha", type=Path, default=Path("web/public/data/regions.geojson"))
    parser.add_argument("--inicio", type=date.fromisoformat, default=DEMO_START)
    parser.add_argument("--fim", type=date.fromisoformat, default=DEMO_END)
    parser.add_argument(
        "--regiao", action="append", help="código textual. Repita para cada região."
    )
    parser.add_argument("--limiar", type=float, default=35.0, help="limiar diário em µg/m³")
    options = parser.parse_args()
    regions = options.regiao or DEMO_REGIONS
    try:
        sources = load_real_sources(
            options.data_dir,
            options.malha,
            start=options.inicio,
            end=options.fim,
            region_codes=regions,
        )
        atlas = build_atlas(
            *sources,
            start=options.inicio,
            end=options.fim,
            region_codes=regions,
            threshold=options.limiar,
        )
    except (FileNotFoundError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(
        json.dumps(
            {
                "tipo": "comparação histórica real preliminar",
                "inicio": options.inicio.isoformat(),
                "fim": options.fim.isoformat(),
                "regioes": regions,
                "limiar_ug_m3": options.limiar,
                "duracao_minima_dias": 2,
                "atlas_regional": atlas.annual.to_dicts(),
                "resumo_anual": summarize_atlas(atlas.annual).to_dicts(),
            },
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
