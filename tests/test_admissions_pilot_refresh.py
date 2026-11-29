from datetime import date
from pathlib import Path

from folego.evaluate.admissions_pilot_refresh import _activate, refresh_competences


def test_competences_retry_from_first_gap_to_last_closed_month():
    assert refresh_competences("2026-07", date(2026, 11, 29)) == [
        date(2026, 8, 1),
        date(2026, 9, 1),
        date(2026, 10, 1),
    ]
    assert refresh_competences("2026-12", date(2027, 1, 1)) == []


def test_bundle_activation_keeps_current_paths_and_previous_pair(tmp_path):
    mart = tmp_path / "daily.parquet"
    manifest = mart.with_suffix(".parquet.source.json")
    mart.write_text("old mart")
    manifest.write_text("old manifest")
    generation = tmp_path / "2026-08"
    generation.mkdir()
    (generation / mart.name).write_text("new mart")
    (generation / manifest.name).write_text("new manifest")

    _activate(mart, generation)
    assert mart.read_text() == "new mart"
    assert manifest.read_text() == "new manifest"
    retained = tmp_path / "previous"
    assert (retained / mart.name).read_text() == "old mart"
    assert (retained / manifest.name).read_text() == "old manifest"
    assert Path(mart.resolve()).parent == generation


def test_partial_competence_keeps_current_mart(tmp_path, monkeypatch):
    import json

    from folego.evaluate import admissions_pilot_refresh as refresh

    active = tmp_path / "daily.parquet"
    active.write_bytes(b"current")
    active.with_suffix(".parquet.source.json").write_text(
        json.dumps({"admission_window": ["2012-01-01", "2026-01-31"], "competences": ["2026-07"]})
    )
    checked = []

    def extract(start, end, **_):
        checked.append((start, end))
        return {"partitions_extracted": 26, "unpublished": ["AC 2026-08"], "failed": []}

    monkeypatch.setattr(refresh, "OUTCOMES", active)
    monkeypatch.setattr(refresh, "STATUS", tmp_path / "refresh.json")
    monkeypatch.setattr(
        refresh, "refresh_competences", lambda *_: [date(2026, 8, 1), date(2026, 9, 1)]
    )
    monkeypatch.setattr(refresh, "extract_national", extract)
    report = {"attempts": []}
    refresh._refresh_locked(report)
    assert checked == [(date(2026, 8, 1), date(2026, 8, 1))]
    assert report["status"] == "awaiting_partitions"
    assert report["certified_through"] == "2026-01-31"
    assert active.read_bytes() == b"current"
