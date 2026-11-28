import json
from datetime import date

import pytest

pytest.importorskip("xarray")
pytest.importorskip("rasterio")

from test_cams_forecast import _forecast_zip, _inputs  # noqa: E402


def _publish(tmp_path, monkeypatch, issues=("2026-11-28",), **zip_options):
    from folego.publish import pm25_forecast

    archive = _forecast_zip(tmp_path / "f.zip", list(issues), **zip_options)
    requests = []

    def fake_retrieve(dataset, request):
        requests.append((dataset, request))
        return archive

    monkeypatch.setattr(pm25_forecast, "retrieve_cams", fake_retrieve)
    output = tmp_path / "site" / "pm25-forecast.json"
    payload = pm25_forecast.publish_pm25_forecast(
        date(2026, 11, 28), *_inputs(tmp_path), output, attribution=("WorldPop",)
    )
    return payload, output, requests


def test_daily_run_is_published_per_region_and_day(tmp_path, monkeypatch):
    payload, output, requests = _publish(tmp_path, monkeypatch)
    ((dataset, request),) = requests
    assert dataset == "cams-global-atmospheric-composition-forecasts"
    assert request["date"] == ["2026-11-28/2026-11-28"] and request["time"] == ["00:00"]
    assert request["leadtime_hour"][0] == "3" and request["leadtime_hour"][-1] == "120"
    assert payload["mode"] == "research" and payload["validated"] is False
    assert payload["issued_on"] == "2026-11-28"
    assert payload["dates"] == [
        "2026-11-28",
        "2026-11-29",
        "2026-11-30",
        "2026-12-01",
        "2026-12-02",
    ]
    a = next(r for r in payload["regions"] if r["code"] == "A")
    assert a["pm25"] == [10.0, 20.0, 30.0, 40.0, 50.0]
    assert [r["code"] for r in payload["regions"]] == ["A", "B"]
    assert len(payload["source"]["sha256"]) == 64
    assert "2026" in payload["attribution"][0] and payload["attribution"][1] == "WorldPop"
    assert json.loads(output.read_text()) == payload
    assert output.stat().st_mode & 0o777 == 0o644


def test_incomplete_run_is_refused(tmp_path, monkeypatch):
    # Without the last steps lead day 4 is dropped, so a region would miss a day.
    with pytest.raises(ValueError, match="one value per region"):
        _publish(tmp_path, monkeypatch, steps=range(3, 118, 3))
    assert not (tmp_path / "site" / "pm25-forecast.json").exists()


def test_other_run_dates_are_refused(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="only the 2026-11-28 run"):
        _publish(tmp_path, monkeypatch, issues=("2026-11-27",))


def test_missing_region_is_refused(tmp_path):
    import polars as pl

    from folego.publish.pm25_forecast import export_pm25_forecast

    series = pl.DataFrame(
        {
            "issue_date": [date(2026, 11, 28)] * 5,
            "date": [date(2026, 11, 28 + k) if k < 3 else date(2026, 12, k - 2) for k in range(5)],
            "lead_day": list(range(5)),
            "health_region_code": ["A"] * 5,
            "pm25_forecast": [1.0] * 5,
        }
    )
    with pytest.raises(ValueError, match="regions differ"):
        export_pm25_forecast(series, date(2026, 11, 28), {"A", "B"}, tmp_path / "o.json", source={})
    bad = series.with_columns(pl.lit(float("nan")).alias("pm25_forecast"))
    with pytest.raises(ValueError, match="finite"):
        export_pm25_forecast(bad, date(2026, 11, 28), {"A"}, tmp_path / "o.json", source={})


def test_implausible_values_are_refused(tmp_path, monkeypatch):
    from folego.transform import cams_forecast

    # kg/m³ read as µg/m³ would multiply every value by a billion.
    monkeypatch.setattr(cams_forecast, "pm25_to_micrograms", lambda values, unit: values * 1e12)
    with pytest.raises(ValueError, match="within 0-1000"):
        _publish(tmp_path, monkeypatch)
