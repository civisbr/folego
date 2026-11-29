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
