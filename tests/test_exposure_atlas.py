import hashlib
import json
from datetime import date, timedelta

import polars as pl
import pytest

from folego.evaluate.exposure_atlas import build_atlas, load_real_sources, summarize_atlas

FIRST_DAY = date(2024, 12, 30)
LAST_DAY = date(2025, 1, 7)


def observations(values, concentration):
    return pl.DataFrame(
        [
            (FIRST_DAY + timedelta(days=offset), code, people, pm25)
            for code, people, readings in values
            for offset, pm25 in enumerate(readings)
            if pm25 is not None
        ],
        schema={
            "date": pl.Date,
            "health_region_code": pl.String,
            "population": pl.Float64,
            concentration: pl.Float64,
        },
        orient="row",
    )


@pytest.fixture
def sources():
    return (
        observations(
            [
                ("01", 100, [35, 38, 40, None, 42, 45, 8, 49, 8]),
                ("02", 400, [8, 45, 8, None, None, None, None, 8, 45]),
                ("03", 300, [8, None, None, None, None, None, None, None, None]),
            ],
            "pm25",
        ),
        observations(
            [
                ("01", 100, [35, 8, 8, 44, 46, 8, 8, 50, 51]),
                ("02", 400, [20, 20, 20, 20, 20, 20, 20, 20, 20]),
                ("03", 300, [None, 8, None, None, None, None, None, None, None]),
            ],
            "pm25_merra2",
        ),
    )


def test_episodes_respect_region_calendar_inclusive_threshold_and_minimum_days(sources):
    result = build_atlas(*sources, start=FIRST_DAY, end=LAST_DAY)
    episodes = result.episodes.select(
        "health_region_code",
        "source",
        "start",
        "end",
        "days",
        "peak",
        "paired_days",
        "overlap_days",
        "start_uncertain",
        "end_uncertain",
    )
    assert episodes.rows() == [
        ("01", "cams", date(2024, 12, 30), date(2025, 1, 1), 3, 40.0, 3, 0, True, True),
        ("01", "cams", date(2025, 1, 3), date(2025, 1, 4), 2, 45.0, 2, 1, True, False),
        ("01", "merra2", date(2025, 1, 2), date(2025, 1, 3), 2, 46.0, 1, 1, False, False),
        ("01", "merra2", date(2025, 1, 6), date(2025, 1, 7), 2, 51.0, 2, 0, False, True),
    ]
    rows = {(row["health_region_code"], row["year"]): row for row in result.annual.to_dicts()}
    assert rows["01", 2024]["cams_episodes_started"] == 1
    assert rows["01", 2024]["cams_episode_people_days"] == 200
    assert rows["01", 2025]["cams_episodes_started"] == 1
    assert rows["01", 2025]["cams_episode_people_days"] == 300
    assert rows["01", 2025]["merra2_episode_people_days"] == 400
    assert rows["02", 2025]["cams_episode_people_days"] == 0


def test_agreement_support_and_weighted_paired_means(sources):
    atlas = build_atlas(*sources, start=FIRST_DAY, end=LAST_DAY)
    annual = atlas.annual.filter(pl.col("year") == 2025)
    row = annual.filter(pl.col("health_region_code") == "01").row(0, named=True)
    assert (
        row["paired_days"],
        row["cams_only_observed_days"],
        row["merra2_only_observed_days"],
        row["neither_observed_days"],
    ) == (6, 0, 1, 0)
    assert (
        row["both_days"],
        row["cams_only_days"],
        row["merra2_only_days"],
        row["neither_days"],
    ) == (
        1,
        2,
        2,
        1,
    )
    assert row["jaccard"] == pytest.approx(1 / 5)
    assert annual.filter(pl.col("health_region_code") == "02")["jaccard"].item() is None
    row = annual.filter(pl.col("health_region_code") == "03").row(0, named=True)
    assert row["paired_days"] == 0
    assert row["neither_observed_days"] == 7
    assert row["jaccard"] is None
    assert row["cams_paired_mean"] is None

    weighted = summarize_atlas(annual).row(0, named=True)
    assert weighted["paired_people_days"] == 6 * 100 + 3 * 400
    assert weighted["cams_paired_mean"] == pytest.approx(
        ((40 + 42 + 45 + 8 + 49 + 8) * 100 + (8 + 8 + 45) * 400) / 1800
    )
    assert weighted["merra2_paired_mean"] == pytest.approx(
        ((8 + 46 + 8 + 8 + 50 + 51) * 100 + (20 + 20 + 20) * 400) / 1800
    )


def test_sensitivity_reclassifies_episodes(sources):
    result = build_atlas(*sources, start=FIRST_DAY, end=LAST_DAY, threshold=15)
    row = result.annual.filter(pl.col("health_region_code") == "02").row(1, named=True)
    assert row["merra2_episodes_started"] == 0
    assert row["merra2_episode_days"] == 7


def test_duplicate_keys_population_change_and_population_difference_are_rejected(sources):
    cams, merra2 = sources
    with pytest.raises(ValueError, match="chaves duplicadas"):
        build_atlas(pl.concat([cams, cams.head(1)]), merra2, start=FIRST_DAY, end=LAST_DAY)
    changed_population = cams.with_columns(
        pl.when(pl.col("date") == FIRST_DAY)
        .then(pl.col("population") + 1)
        .otherwise(pl.col("population"))
        .alias("population")
    )
    with pytest.raises(ValueError, match="população varia"):
        build_atlas(changed_population, merra2, start=FIRST_DAY, end=LAST_DAY)
    wrong_population = cams.with_columns((pl.col("population") + 1).alias("population"))
    with pytest.raises(ValueError, match="populações divergem"):
        build_atlas(wrong_population, merra2, start=FIRST_DAY, end=LAST_DAY)

    boundary_population = merra2.with_columns(
        pl.when(pl.col("date") == FIRST_DAY)
        .then(pl.col("population") + 0.0012)
        .otherwise(pl.col("population") + 0.0007)
        .alias("population")
    )
    with pytest.raises(ValueError, match="populações divergem"):
        build_atlas(cams, boundary_population, start=FIRST_DAY, end=LAST_DAY)


def test_explicit_region_with_no_records_appears_as_missing(sources):
    result = build_atlas(*sources, start=FIRST_DAY, end=LAST_DAY, region_codes=["04"])
    assert result.annual["neither_observed_days"].to_list() == [2, 7]
    assert result.annual["population"].null_count() == 2
    assert result.episodes.is_empty()


def test_real_reader_projects_and_checks_inputs(tmp_path, sources):
    regions_path = tmp_path / "regions.geojson"
    regions_path.write_text(
        json.dumps({"features": [{"properties": {"code": code}} for code in ("01", "02", "03")]}),
        encoding="utf-8",
    )
    inputs = {
        "population": [{"path": "data/raw/worldpop/bra_ppp_2020_1km.tif", "sha256": "a" * 64}],
        "regions": [{"sha256": hashlib.sha256(regions_path.read_bytes()).hexdigest()}],
    }
    for filename, frame in zip(("pm25-daily", "pm25-merra2-daily"), sources, strict=True):
        frame.with_columns(pl.lit("unused").alias("metadata")).write_parquet(
            tmp_path / f"{filename}.parquet"
        )
        (tmp_path / f"{filename}.parquet.source.json").write_text(
            json.dumps({"inputs": inputs}), encoding="utf-8"
        )

    subset = load_real_sources(
        tmp_path, regions_path, start=FIRST_DAY, end=FIRST_DAY, region_codes=["02"]
    )
    assert subset[0].rows() == [("02", date(2024, 12, 30), 400.0, 8.0)]
    assert subset[1].rows() == [("02", date(2024, 12, 30), 400.0, 20.0)]

    sidecar = tmp_path / "pm25-daily.parquet.source.json"
    inputs["population"][0]["sha256"] = "b" * 64
    sidecar.write_text(json.dumps({"inputs": inputs}), encoding="utf-8")
    with pytest.raises(ValueError, match="rasters WorldPop diferentes"):
        load_real_sources(tmp_path, regions_path, start=FIRST_DAY, end=LAST_DAY)

    sidecar.unlink()
    with pytest.raises(FileNotFoundError, match="Modo real indisponível.*pm25-daily"):
        load_real_sources(tmp_path, regions_path, start=FIRST_DAY, end=LAST_DAY)


@pytest.mark.parametrize("invalid_pm25", [float("nan"), float("inf"), -1])
def test_invalid_concentrations_are_rejected(sources, invalid_pm25):
    cams, merra2 = sources
    invalid = cams.with_columns(pl.lit(invalid_pm25).cast(pl.Float64).alias("pm25"))
    with pytest.raises(ValueError, match="PM2,5 inválido"):
        build_atlas(invalid, merra2, start=FIRST_DAY, end=LAST_DAY)
