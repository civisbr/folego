from pathlib import Path

from folego.evaluate.admissions_pilot_r2 import ROOT, _crypt, eligible_file


def test_pilot_cloud_file_allowlist():
    assert eligible_file(ROOT / "issues/2026-11-29.json")
    assert eligible_file(ROOT / "protocol-v1.json")
    assert not eligible_file(ROOT / ".lock")
    assert not eligible_file(Path("data/raw/sih/2026/RDAC2608.dbc"))
    assert not eligible_file(Path("data/staging/sih/national/2026/AC/202608.parquet"))
    assert not eligible_file(Path("web/public/data/admissions-history.json"))


def test_staging_encryption_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLEGO_R2_CACHE_PASSPHRASE", "c" * 64)
    original, ciphertext, restored = (tmp_path / name for name in ("in", "encrypted", "out"))
    original.write_bytes(b"synthetic private fixture\0" * 10)
    _crypt(original, ciphertext)
    assert b"synthetic private fixture" not in ciphertext.read_bytes()
    _crypt(ciphertext, restored, decrypt=True)
    assert original.read_bytes() == restored.read_bytes()


def test_usage_includes_archive_even_when_account_metrics_lag():
    import httpx

    from folego.evaluate.admissions_pilot_r2 import ENVIRONMENTAL_BUCKET, R2

    def handle(request):
        if request.url.path.endswith("/metrics"):
            result = {"standard": {"published": {"payloadSize": 0, "metadataSize": 0}}}
        else:
            assert request.url.path.endswith(f"/buckets/{ENVIRONMENTAL_BUCKET}/objects")
            result = [{"key": "data/raw/cams/file.nc", "size": 950}]
        return httpx.Response(200, json={"success": True, "result": result})

    with httpx.Client(
        base_url="https://test.invalid", transport=httpx.MockTransport(handle)
    ) as client:
        assert R2(client, "a" * 32).usage({"pilot-v1/index.json": 90}) == 1040


def test_actions_summary_uses_only_operational_fields():
    from datetime import date

    from folego.evaluate.admissions_pilot_r2 import operational_summary

    report = {
        "sih_certified_through": "2026-01-31",
        "attendance": {
            "coverage_risk": "limited_margin",
            "remaining_days_allowed_without_nominal_history": 9,
            "missing_days": 3,
            "older_history_days": 24,
            "today_history_shortfall_days": 89,
        },
        "predictions": "private predictions",
        "regional": "private regional metrics",
    }
    summary = operational_summary(
        report,
        last_issue=date(2026, 11, 29),
        used_bytes=1_879_499_734,
        refresh={"status": "awaiting_partitions", "error": "private error"},
    )
    assert "2026-11-29" in summary
    assert "2026-01-31" in summary
    assert "margem reduzida" in summary
    assert "1,88 GB" in summary
    assert "aguardando arquivos das UFs" in summary
    assert "private" not in summary


def test_marker_only_identifies_a_new_scheduled_issue(tmp_path, monkeypatch):
    import json

    from folego.evaluate import admissions_pilot_r2 as pilot

    marker = tmp_path / "first-scheduled-issue.json"
    monkeypatch.setattr(pilot, "FIRST_SCHEDULED", marker)
    issue = tmp_path / "2026-11-30.json"
    issue.write_bytes(b"private issue")
    monkeypatch.setenv("GITHUB_RUN_ID", "123")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    assert not pilot._record_first_scheduled(issue, {})

    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    assert not pilot._record_first_scheduled(issue, {issue.as_posix(): "already stored"})
    assert not marker.exists()
    assert pilot._record_first_scheduled(issue, {})
    assert json.loads(marker.read_text())["issue_date"] == "2026-11-30"

    later = tmp_path / "2026-12-01.json"
    assert not pilot._record_first_scheduled(later, {})
    assert json.loads(marker.read_text())["run_id"] == "123"


def test_confirmation_rechecks_saved_issue_without_showing_forecasts(tmp_path):
    import json

    from folego.evaluate import admissions_pilot_r2 as pilot

    marker_sha = "a" * 64
    issue_sha = "b" * 64
    reads = []

    class FakeR2:
        def download(self, key, path, sha):
            reads.append((key, sha))
            if sha == marker_sha:
                path.write_text(
                    json.dumps(
                        {"issue_date": "2026-11-30", "issue_sha256": issue_sha, "run_id": "123"}
                    )
                )
            else:
                path.write_text("private issue")

    r2 = FakeR2()
    assert "Ainda não há" in pilot._confirm_first_scheduled(r2, {}, tmp_path)
    assert reads == []
    files = {
        pilot.FIRST_SCHEDULED.as_posix(): marker_sha,
        (pilot.ROOT / "issues/2026-11-30.json").as_posix(): issue_sha,
    }
    text = pilot._confirm_first_scheduled(r2, files, tmp_path)
    assert reads == [(pilot._key(marker_sha), marker_sha), (pilot._key(issue_sha), issue_sha)]
    assert "2026-11-30" in text
    assert "actions/runs/123" in text
    assert "private issue" not in text
