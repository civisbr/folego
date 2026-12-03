"""Durable private pilot state for ephemeral GitHub Actions workers."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tarfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from ..ingest.common import atomic_write_text, sha256_file
from .admissions_pilot import OUTCOMES, ROOT, ZONE, run_pilot
from .admissions_pilot_refresh import run_refresh
from .admissions_pilot_scoring import run_scoring

BUCKET = "folego-admissions-pilot"
ENVIRONMENTAL_BUCKET = "folego-environmental-archive"
INDEX = "pilot-v1/index.json"
BUDGET = 3_000_000_000
MAX_OBJECT = 300_000_000
STAGING = Path("data/staging/sih/national")
FIRST_SCHEDULED = ROOT / "first-scheduled-issue.json"
SUPPORT = (
    Path("data/staging/municipalities.parquet"),
    Path("data/marts/ipca.parquet"),
    Path("data/marts/ipca.parquet.source.json"),
    Path("data/marts/validation/tabnet-national.json"),
)
PILOT_DOCUMENTS = (
    "protocol-v1.json",
    "evaluation-contract-v1.json",
    "evaluation.json",
    "sih-refresh.json",
    FIRST_SCHEDULED.name,
)
SHA = re.compile(r"[0-9a-f]{64}")
STAGE_FILE = re.compile(r"\d{4}/[A-Z]{2}/\d{6}(?:\.parquet|\.source\.json)")


def eligible_file(path: Path) -> bool:
    if path in (*SUPPORT, OUTCOMES, OUTCOMES.with_suffix(".parquet.source.json")):
        return True
    if path.parent == ROOT:
        return path.name in PILOT_DOCUMENTS
    if path.parent == ROOT / "issues":
        return re.fullmatch(r"\d{4}-\d{2}-\d{2}\.json", path.name) is not None
    return (
        path.parent == ROOT / "inputs"
        and re.fullmatch(
            r"[0-9a-f]{64}-(?:daily-admissions|calendar)\.parquet(?:\.source\.json)?"
            r"|[0-9a-f]{64}-regions\.geojson",
            path.name,
        )
        is not None
    )


class R2:
    def __init__(self, client: httpx.Client, account: str):
        if not re.fullmatch(r"[0-9a-f]{32}", account):
            raise ValueError("Invalid Cloudflare account")
        self.client = client
        self.base = f"/accounts/{account}/r2"
        self.bucket = f"{self.base}/buckets/{BUCKET}"

    @staticmethod
    def _checked(response: httpx.Response) -> dict:
        try:
            body = response.json()
        except ValueError:
            raise RuntimeError(f"Unexpected R2 response (HTTP {response.status_code})") from None
        if not response.is_success or body.get("success") is not True:
            codes = [error.get("code") for error in body.get("errors", [])]
            raise RuntimeError(f"R2 request failed (HTTP {response.status_code}, codes {codes})")
        return body

    def check_private(self) -> None:
        result = self._checked(self.client.get(self.bucket))["result"]
        if result["storage_class"] != "Standard":
            raise ValueError("The pilot requires R2 Standard storage")
        managed = self._checked(self.client.get(f"{self.bucket}/domains/managed"))["result"]
        custom = self._checked(self.client.get(f"{self.bucket}/domains/custom"))["result"]
        if managed["enabled"] or custom["domains"]:
            raise ValueError("The R2 pilot bucket must have public access disabled")

    def existing(self, *, bucket: str = BUCKET) -> dict[str, int]:
        params = {"per_page": 1000}
        objects = {}
        while True:
            request = self.client.get(f"{self.base}/buckets/{bucket}/objects", params=params)
            if request.status_code == 404 and bucket == ENVIRONMENTAL_BUCKET and not objects:
                return {}
            response = self._checked(request)
            objects.update({row["key"]: int(row["size"]) for row in response["result"]})
            page = response.get("result_info", {})
            if not page.get("is_truncated"):
                return objects
            params["cursor"] = page["cursor"]

    def usage(self, objects: dict[str, int]) -> int:
        metrics = self._checked(self.client.get(f"{self.base}/metrics"))["result"]
        reported = sum(
            state.get("payloadSize", 0) + state.get("metadataSize", 0)
            for storage_class in metrics.values()
            for state in storage_class.values()
        )
        environmental = self.existing(bucket=ENVIRONMENTAL_BUCKET)
        return max(reported, sum(objects.values()) + sum(environmental.values()))

    def download(self, key: str, destination: Path, sha: str | None = None) -> None:
        with self.client.stream("GET", f"{self.bucket}/objects/{key}") as response:
            if not response.is_success:
                raise RuntimeError(f"R2 download failed (HTTP {response.status_code})")
            with destination.open("wb") as handle:
                for chunk in response.iter_bytes():
                    handle.write(chunk)
        if sha is not None and sha256_file(destination) != sha:
            raise ValueError(f"R2 checksum mismatch for {key}")

    def upload(self, key: str, path: Path) -> None:
        size = path.stat().st_size
        if size > MAX_OBJECT:
            raise ValueError("R2 REST upload size limit exceeded")
        with path.open("rb") as handle:
            response = self.client.put(
                f"{self.bucket}/objects/{key}",
                content=handle,
                headers={
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(size),
                    "cf-r2-storage-class": "Standard",
                },
            )
        if int(self._checked(response)["result"]["size"]) != size:
            raise ValueError("R2 returned an unexpected upload size")


def _json(index: dict) -> str:
    return json.dumps(index, indent=2, sort_keys=True, allow_nan=False) + "\n"


def _key(sha: str) -> str:
    if SHA.fullmatch(sha) is None:
        raise ValueError("Invalid SHA-256 in pilot index")
    return f"pilot-v1/objects/{sha}"


def _crypt(source: Path, target: Path, *, decrypt=False) -> None:
    password = os.environ["FOLEGO_R2_CACHE_PASSPHRASE"]
    if len(password) < 32 or "\n" in password:
        raise ValueError("Invalid cache encryption passphrase")
    with TemporaryDirectory() as home:
        mode = ["--decrypt"] if decrypt else ["--symmetric", "--cipher-algo", "AES256"]
        subprocess.run(
            [
                "gpg",
                "--homedir",
                home,
                "--batch",
                "--no-tty",
                "--quiet",
                "--pinentry-mode",
                "loopback",
                "--no-symkey-cache",
                "--passphrase-fd",
                "0",
                "--output",
                str(target),
                *mode,
                str(source),
            ],
            input=(password + "\n").encode(),
            stdout=subprocess.DEVNULL,
            check=True,
        )


def _index(r2: R2, staging: Path) -> dict:
    path = staging / "index.json"
    r2.download(INDEX, path)
    index = json.loads(path.read_text())
    if index["version"] != 1 or not index["files"] or not index["sih"]:
        raise ValueError("R2 pilot index is missing required state")
    return index


def _restore(r2: R2, index: dict, scratch: Path, *, weekly: bool) -> None:
    def restore_file(task):
        name, sha = task
        path = Path(name)
        if not eligible_file(path):
            raise ValueError("Unexpected file in R2 pilot index")
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        cached = scratch / sha
        # Download separate temporary files for paths that share the same digest.
        with TemporaryDirectory(dir=scratch) as folder:
            temp = Path(folder) / cached.name
            r2.download(_key(sha), temp, sha)
            temp.replace(path)

    def restore_shard(shard):
        sha = shard["object"]
        with TemporaryDirectory(dir=scratch) as folder:
            encrypted, tar_path = Path(folder) / "shard.gpg", Path(folder) / "shard.tar"
            r2.download(_key(sha), encrypted, sha)
            _crypt(encrypted, tar_path, decrypt=True)
            with tarfile.open(tar_path, "r:") as tar:
                members = tar.getmembers()
                if not all(m.isfile() and STAGE_FILE.fullmatch(m.name) for m in members):
                    raise ValueError("Unexpected member in the encrypted SIH cache")
                tar.extractall(STAGING, members, filter="data")

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(restore_file, sorted(index["files"].items())))
        if weekly:
            list(pool.map(restore_shard, index["sih"].values()))


def _store(r2: R2, index: dict, scratch: Path, *, weekly: bool) -> int:
    files = [
        *SUPPORT,
        OUTCOMES,
        OUTCOMES.with_suffix(".parquet.source.json"),
        *(ROOT / name for name in PILOT_DOCUMENTS),
        *(ROOT / "issues").glob("*.json"),
        *(ROOT / "inputs").iterdir(),
    ]
    additions = {}
    for path in sorted(set(files)):
        if not eligible_file(path) or not path.is_file():
            continue
        sha = sha256_file(path)
        old_sha = index["files"].get(path.as_posix())
        if path.parent == ROOT / "issues" and old_sha is not None and old_sha != sha:
            raise ValueError("An archived issuance was modified")
        additions[_key(sha)] = path
        index["files"][path.as_posix()] = sha

    if weekly:
        groups = {}
        for path in sorted(STAGING.glob("*/*/*")):
            name = path.relative_to(STAGING).as_posix()
            if path.is_file() and STAGE_FILE.fullmatch(name):
                year = name[:4]
                group = year if year < "2026" else path.name[:6]
                groups.setdefault(group, []).append(path)
        for group, paths in groups.items():
            fingerprints = [f"{path.relative_to(STAGING)} {sha256_file(path)}" for path in paths]
            source = hashlib.sha256("\n".join(fingerprints).encode()).hexdigest()
            if index["sih"].get(group, {}).get("source") == source:
                continue
            raw, encrypted = scratch / f"{group}.tar", scratch / f"{group}.gpg"
            with tarfile.open(raw, "w") as tar:
                for path in paths:
                    tar.add(path, arcname=path.relative_to(STAGING).as_posix(), recursive=False)
            _crypt(raw, encrypted)
            raw.unlink()
            sha = sha256_file(encrypted)
            additions[_key(sha)] = encrypted
            index["sih"][group] = {"source": source, "object": sha}

    if not index["sih"]:
        raise ValueError("The pilot requires an encrypted SIH cache for weekly refresh")
    objects = r2.existing()
    pending = {}
    for key, path in additions.items():
        if key not in objects:
            pending[key] = path
        elif objects[key] != path.stat().st_size:
            raise ValueError(f"R2 size mismatch for {key}")
    pointer = scratch / "next-index.json"
    pointer.write_text(_json(index))
    growth = pointer.stat().st_size + sum(path.stat().st_size for path in pending.values())
    projected = r2.usage(objects) + growth
    if projected > BUDGET:
        raise ValueError(f"R2 upload stopped before the {BUDGET / 1_000_000_000:g} GB budget")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda item: r2.upload(*item), pending.items()))
    # Commit the index last. An interrupted upload leaves the previous index usable.
    r2.upload(INDEX, pointer)
    print(f"R2 state saved ({len(pending)} new objects, {growth} bytes written)", flush=True)
    return projected - objects.get(INDEX, 0)


def operational_summary(
    report: dict, *, last_issue: date | None, used_bytes: int, refresh: dict | None = None
) -> str:
    attendance = report["attendance"]
    risk = {
        "on_track": "dentro da margem",
        "limited_margin": "margem reduzida",
        "threshold_unreachable": "meta inalcançável",
    }[attendance["coverage_risk"]]
    remaining = int(attendance["remaining_days_allowed_without_nominal_history"])
    cutoff = date.fromisoformat(report["sih_certified_through"]).isoformat()
    storage = f"{used_bytes / 1_000_000_000:.2f}".replace(".", ",")
    lines = [
        "## Acompanhamento do piloto de internações",
        "",
        f"- Última emissão registrada: **{last_issue or 'nenhuma'}**",
        f"- Internações certificadas no SIH até: **{cutoff}**",
        f"- Dias encerrados sem emissão: **{int(attendance['missing_days'])}**",
        f"- Dias encerrados com histórico atrasado: **{int(attendance['older_history_days'])}**",
        f"- Margem para a meta de 90%: **{risk}** ({max(0, remaining)} dias adicionais)",
        f"- Armazenamento estimado no R2: **{storage} GB** de "
        f"**{BUDGET / 1_000_000_000:g} GB** de teto interno",
    ]
    if (shortfall := attendance["today_history_shortfall_days"]) is not None:
        lines.append(f"- Defasagem na emissão de hoje: **{int(shortfall)} dias**")
    if refresh is not None:
        outcome = {
            "advanced": "base certificada atualizada",
            "awaiting_partitions": "aguardando arquivos das UFs",
            "up_to_date": "competências encerradas já incorporadas",
        }[refresh["status"]]
        lines.append(f"- Verificação semanal do SIH: **{outcome}**")
    return "\n".join(lines) + "\n"


def _record_first_scheduled(issue: Path, files: dict[str, str]) -> bool:
    run_id = os.getenv("GITHUB_RUN_ID", "")
    if (
        os.getenv("GITHUB_EVENT_NAME") != "schedule"
        or re.fullmatch(r"[0-9]+", run_id) is None
        or issue.as_posix() in files
        or FIRST_SCHEDULED.exists()
    ):
        return False
    marker = {
        "issue_date": date.fromisoformat(issue.stem).isoformat(),
        "issue_sha256": sha256_file(issue),
        "run_id": run_id,
    }
    atomic_write_text(FIRST_SCHEDULED, _json(marker))
    return True


def _confirm_first_scheduled(r2: R2, files: dict[str, str], scratch: Path) -> str:
    heading = "## Primeira emissão inédita do agendamento na nuvem"
    if (marker_sha := files.get(FIRST_SCHEDULED.as_posix())) is None:
        return f"{heading}\n\nAinda não há uma emissão inédita do agendamento no R2.\n"

    marker_path = scratch / FIRST_SCHEDULED.name
    r2.download(_key(marker_sha), marker_path, marker_sha)
    marker = json.loads(marker_path.read_text())
    day = date.fromisoformat(marker["issue_date"]).isoformat()
    run_id = marker["run_id"]
    issue_sha = files.get((ROOT / "issues" / f"{day}.json").as_posix())
    if (
        issue_sha is None
        or issue_sha != marker["issue_sha256"]
        or re.fullmatch(r"[0-9]+", run_id) is None
    ):
        raise ValueError("The first scheduled issuance does not match the saved R2 state")
    r2.download(_key(issue_sha), scratch / "verified-issue.json", issue_sha)
    return (
        f"{heading}\n\nEmissão de **{day}** confirmada no R2. "
        f"[Execução de origem](https://github.com/civisbr/folego/actions/runs/{run_id}).\n"
    )


def _watch_daily_issuance(r2: R2, files: dict[str, str], scratch: Path, day: date) -> str:
    heading = "## Emissão diária do piloto"
    issue_sha = files.get((ROOT / "issues" / f"{day.isoformat()}.json").as_posix())
    if issue_sha is None:
        detail = f"Emissão de **{day}** ausente no R2."
        _job_summary(f"{heading}\n\n{detail}\n")
        raise SystemExit(detail.replace("**", ""))

    issue_path = scratch / "verified-daily-issue.json"
    r2.download(_key(issue_sha), issue_path, issue_sha)
    issue = json.loads(issue_path.read_text())
    if issue.get("issue_date") != day.isoformat() or issue.get("classification") != "private":
        raise ValueError("Daily issuance does not match the private R2 index")
    return f"{heading}\n\nEmissão de **{day}** verificada no R2.\n"


def _job_summary(text: str) -> None:
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(text)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "operation", choices=("seed", "daily", "weekly", "verify", "confirm", "watch")
    )
    action = parser.parse_args().operation
    os.umask(0o077)
    token = os.environ["FOLEGO_R2_API_TOKEN"]
    account = os.environ["FOLEGO_R2_ACCOUNT"]
    Path("data").mkdir(mode=0o700, exist_ok=True)
    with (
        TemporaryDirectory(dir="data") as folder,
        httpx.Client(
            base_url="https://api.cloudflare.com/client/v4",
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx.Timeout(180, connect=20),
        ) as client,
    ):
        scratch = Path(folder)
        r2 = R2(client, account)
        r2.check_private()
        if action == "seed":
            if INDEX in r2.existing():
                raise ValueError("R2 pilot already seeded")
            _store(r2, {"version": 1, "files": {}, "sih": {}}, scratch, weekly=True)
            return

        if ROOT.exists() or OUTCOMES.exists() or STAGING.exists():
            raise ValueError("Restore requires a fresh workspace")
        index = _index(r2, scratch)
        if action == "confirm":
            result = _confirm_first_scheduled(r2, index["files"], scratch)
            _job_summary(result)
            print(result, flush=True)
            return
        if action == "watch":
            result = _watch_daily_issuance(r2, index["files"], scratch, datetime.now(ZONE).date())
            _job_summary(result)
            print(result, flush=True)
            return

        weekly = action == "weekly"
        _restore(r2, index, scratch, weekly=weekly)
        if action == "verify":
            print("R2 pilot restored and verified", flush=True)
            return

        first_scheduled = False
        try:
            refresh = run_refresh() if weekly else None
            if not weekly:
                issue = run_pilot()
                first_scheduled = _record_first_scheduled(issue, index["files"])
            report = run_scoring()
        finally:
            used_bytes = _store(r2, index, scratch, weekly=weekly)

        if os.getenv("GITHUB_STEP_SUMMARY"):
            last_issue = max(
                (date.fromisoformat(path.stem) for path in (ROOT / "issues").glob("*.json")),
                default=None,
            )
            _job_summary(
                operational_summary(
                    report, last_issue=last_issue, used_bytes=used_bytes, refresh=refresh
                )
            )
            if first_scheduled:
                _job_summary("\nPrimeira emissão inédita do agendamento gravada no R2.\n")
            print("Resumo operacional gravado no GitHub Actions", flush=True)


if __name__ == "__main__":
    main()
