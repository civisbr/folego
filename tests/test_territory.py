import copy
import json
from pathlib import Path

import polars as pl
import pytest
from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from folego.transform.codes import municipality_code


def public_validator():
    schema = json.loads(Path("web/public/data/schema.json").read_text())
    checker = FormatChecker()
    assert "date-time" in checker.checkers
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=checker)


def test_frozen_national_lookup_covers_every_official_municipality():
    directory = Path("web/public/data")
    rows = json.loads((directory / "municipalities.json").read_text())
    report = json.loads((directory / "territory-coverage.json").read_text())
    assert len(rows) == report["ibge_municipalities"] == report["matched"] == 5571
    assert report["coverage"] == 1 and not report["unmapped"]
    assert len({r["municipality_code"] for r in rows}) == len(rows)
    for row in rows:
        assert municipality_code(row["ibge_code"]) == row["municipality_code"]
        assert row["health_region_code"] and row["health_region"]
    geography = json.loads((directory / "regions.geojson").read_text())
    assert {f["properties"]["code"] for f in geography["features"]} == {
        r["health_region_code"] for r in rows
    }
    correction = next(r for r in rows if r["municipality_code"] == "510183")
    assert correction["health_region_code"] == "51014"
    assert correction["population_2022"] is None  # never fabricate population for a new city


def test_demo_is_explicit_and_every_region_has_all_age_day_cells(tmp_path):
    from folego.publish.demo import build_demo

    assert build_demo.__defaults__[1] == Path("data/marts/demo")
    build_demo(output=tmp_path)
    payload = json.loads((tmp_path / "forecast.json").read_text())
    assert payload["mode"] == "demonstration"
    data = pl.DataFrame(payload["rows"])
    assert data.height == 439 * 4 * 5
    assert not data.select("health_region_code", "age_group", "day").is_duplicated().any()
    assert ((data["lower"] <= data["excess"]) & (data["excess"] <= data["upper"])).all()


def test_public_assets_contain_only_real_research_and_territory():
    root = Path("web/public/data")
    assert {path.name for path in root.iterdir()} == {
        "pm25-forecast.json",
        "pm25-performance.json",
        "study.json",
        "backtest.json",
        "admissions-history.json",
        "schema.json",
        "manifest.json",
        "municipalities.json",
        "municipalities.csv",
        "municipalities.parquet",
        "regions.geojson",
        "territory-coverage.json",
    }
    manifest = json.loads((root / "manifest.json").read_text())
    assert manifest["mode"] == "research" and manifest["validated"] is False
    validator = public_validator()
    for filename, definition in [
        ("pm25-forecast.json", "pm25Forecast"),
        ("pm25-performance.json", "pm25Performance"),
        ("study.json", "study"),
        ("backtest.json", "admissionsBacktest"),
        ("admissions-history.json", "admissionsHistory"),
    ]:
        payload = json.loads((root / filename).read_text())
        assert payload["mode"] == "research" and payload["validated"] is False
        assert manifest["datasets"][filename]["schema"] == f"schema.json#/$defs/{definition}"
        validator.validate(payload)


@pytest.mark.parametrize("invalid", ["knots", "commits", "i2", "pm25", "timestamp"])
def test_public_schema_rejects_missing_render_fields_and_invalid_values(invalid):
    root = Path("web/public/data")
    payload = copy.deepcopy(
        json.loads(
            (root / ("pm25-forecast.json" if invalid == "pm25" else "study.json")).read_text()
        )
    )
    if invalid == "knots":
        del payload["knots_ug_m3"]
    elif invalid == "commits":
        payload["sources"][0]["region_commits"] = 42
    elif invalid == "i2":
        del next(row["main"] for row in payload["strata"] if row.get("main"))["i2"]
    elif invalid == "timestamp":
        payload["generated_at"] = "invalido"
    else:
        payload["regions"][0]["pm25"][0] = 1001
    with pytest.raises(ValidationError):
        public_validator().validate(payload)


def test_public_schema_accepts_study_export_with_abbreviated_commits(tmp_path):
    from test_publish import _write_pooled

    from folego.publish.export_web import export_study

    paths = _write_pooled(tmp_path)
    payload = export_study(paths["era5"], tmp_path / "study.json")
    public_validator().validate(payload)


@pytest.mark.parametrize(
    "timestamp", ["20261128T12:00:00Z", "2026-W48-6T12:00:00Z", "2026-11-28T12:00:00"]
)
def test_public_schema_requires_rfc3339_timestamps(timestamp):
    payload = json.loads(Path("web/public/data/study.json").read_text())
    payload["generated_at"] = timestamp
    with pytest.raises(ValidationError):
        public_validator().validate(payload)
