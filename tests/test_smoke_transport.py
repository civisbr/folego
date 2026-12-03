import pandas as pd
import pytest

from folego.evaluate.smoke_transport import (
    analyze_transport,
    synthetic_inputs,
    validate_wind_request,
)


def test_synthetic_transport_recovers_wind_and_known_lagged_pm_effect():
    sources, fires, wind, pm25 = synthetic_inputs()
    days, report = analyze_transport(sources, fires, wind, pm25, "R")
    days = days.set_index("date")

    # The first source day has eastward winds. The western source is upwind.
    assert days.loc["2019-08-02", "aligned_frp"] == 10
    assert days.loc["2019-08-02", "reversed_frp"] == 25
    # On the second source day the winds reverse, and the eastern source is upwind.
    assert days.loc["2019-08-03", "aligned_frp"] == 32
    assert days.loc["2019-08-03", "reversed_frp"] == 13

    # Zero wind and a crosswind are valid measurements with no scored source.
    for day in ["2019-08-04", "2019-08-07"]:
        assert days.loc[day, ["aligned_frp", "reversed_frp"]].tolist() == [0, 0]
    # An outage and a gap in distinct prior-day inputs are missing, not zero.
    for day, status in [
        ("2019-08-05", "missing_fire"),
        ("2019-08-06", "missing_wind"),
        ("2019-08-08", "missing_fire"),
    ]:
        assert days.loc[day, "status"] == status
        assert pd.isna(days.loc[day, "aligned_frp"])
    assert report["association"]["status"] == "descriptive"
    assert report["association"]["aligned_log_frp"] == pytest.approx(3.0)
    assert report["association"]["reversed_log_frp"] == pytest.approx(0.0, abs=1e-10)
    assert report["association"]["previous_pm25"] == pytest.approx(0.25)


def test_exact_calendar_lag_and_no_future_exposure():
    sources, fires, wind, pm25 = synthetic_inputs()
    days, _ = analyze_transport(sources, fires, wind, pm25, "R")
    fire_day = pd.Timestamp("2019-08-02")
    fires.loc[(fires.date >= fire_day) & (fires.health_region_code == "W"), "frp"] = 9999
    changed_days, _ = analyze_transport(sources, fires, wind, pm25, "R")
    pd.testing.assert_series_equal(days.iloc[1], changed_days.iloc[1])

    pm25 = pm25.loc[pm25.date != pd.Timestamp("2019-08-02")]
    days, _ = analyze_transport(sources, fires, wind, pm25, "R")
    assert pd.isna(days.set_index("date").loc["2019-08-03", "previous_pm25"])


def test_unverified_wind_request_is_rejected():
    request = {
        "variable": ["2m_temperature", "2m_dewpoint_temperature"],
        "product_type": ["reanalysis"],
        "time": ["00:00", "06:00", "12:00", "18:00"],
    }
    with pytest.raises(ValueError, match="10 m"):
        validate_wind_request(request)


def test_positive_wind_that_cannot_cover_distance_scores_zero():
    sources, fires, wind, pm25 = synthetic_inputs()
    wind.loc[wind.date.eq("2019-08-01"), "u"] = 1
    days, _ = analyze_transport(sources, fires, wind, pm25, "R")
    row = days.set_index("date").loc["2019-08-02"]
    assert row[["aligned_frp", "reversed_frp", "calm_sources"]].tolist() == [0, 0, 0]


def test_local_wind_keeps_all_four_slots_including_midnight_of_next_utc_day():
    from folego.evaluate.smoke_transport import _local_wind

    timestamps = pd.date_range("2019-08-01", periods=8, freq="6h")
    samples = pd.DataFrame(
        {
            "valid_time": timestamps,
            "health_region_code": "W",
            "u": [99, 1, 2, 3, 4, 99, 99, 99],
            "v": 0,
        }
    )
    local = _local_wind(samples)
    assert local.date.tolist() == [pd.Timestamp("2019-08-01")]
    assert local.u.tolist() == [2.5]
    samples.loc[4, "v"] = None
    assert _local_wind(samples).empty


def test_real_inputs_missing_never_substitutes_synthetic_data(tmp_path):
    from folego.evaluate.smoke_transport import run_real_pilot

    days, report = run_real_pilot(
        fires=tmp_path / "fires.parquet",
        pm25=tmp_path / "pm25.parquet",
        era5=tmp_path / "wind.nc",
        request=tmp_path / "wind.request.json",
        regions=tmp_path / "regions.geojson",
    )
    assert days is None
    assert report["data"] == "real"
    assert report["status"] == "unavailable"
    assert len(report["missing_inputs"]) == 7
