"""证据护照：哈希链、zip 离线验证与篡改必 FAIL。"""

import json
import subprocess
import sys
import zipfile
from pathlib import Path

from app.config import ROOT
from app.services.passport import PassportService
from conftest import sil_drive_terminal, sil_inject_wait
from pydantic import SecretStr
from sqlalchemy import text

VERIFY = ROOT / "scripts" / "verify_passport.py"


def _verify(target: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(VERIFY), str(target), *extra],
        capture_output=True,
        text=True,
        check=False,
    )


def _resolved(client):
    incident_id = sil_inject_wait(client)
    final = sil_drive_terminal(client, incident_id)
    assert final["status"] == "RESOLVED"
    return incident_id, final


def test_passport_hash_chain_and_offline_verify(sil_app, tmp_path):
    client, _factory, _settings = sil_app
    incident_id, final = _resolved(client)
    assert client.get(f"/api/incidents/{incident_id}/passport").json() == {"exists": False}

    created = client.post(
        f"/api/incidents/{incident_id}/passport",
        headers={"Idempotency-Key": "passport-create-0001"},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    manifest = body["manifest"]
    assert body["record_count"] == len(final["records"]) == manifest["record_count"]
    assert len(manifest["records"]) == manifest["record_count"]
    assert manifest["schema"] == "aiops-evidence-passport-v1"
    assert manifest["root_hash"] == manifest["records"][-1]["hash"]
    assert manifest["records"][0]["prev_hash"] == "0" * 64
    for i in range(1, len(manifest["records"])):
        assert manifest["records"][i]["prev_hash"] == manifest["records"][i - 1]["hash"]

    zipped = client.get(f"/api/incidents/{incident_id}/passport.zip")
    assert zipped.status_code == 200
    assert zipped.headers["content-type"].startswith("application/zip")
    path = tmp_path / "passport.zip"
    path.write_bytes(zipped.content)
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        assert {
            "manifest.json",
            "timeline.jsonl",
            "incident.json",
            "evidence.json",
            "approvals.json",
            "verification.json",
            "council.json",
            "postmortem.json",
            "README.md",
            "verify_passport.py",
        } <= names
        manifest_file = json.loads(archive.read("manifest.json"))
        assert manifest_file["manifest_sha256"] == body["manifest_sha256"]
        assert (
            len(archive.read("timeline.jsonl").decode().strip().splitlines())
            == manifest["record_count"]
        )

    ok = _verify(path)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "PASS" in ok.stdout

    # 解压目录直接验证也通过（verify 脚本接受目录）
    out_dir = tmp_path / "extracted"
    with zipfile.ZipFile(path) as archive:
        archive.extractall(out_dir)
    assert _verify(out_dir).returncode == 0


def test_tampering_with_timeline_or_snapshot_fails_verification(sil_app, tmp_path):
    client, _factory, _settings = sil_app
    incident_id, _final = _resolved(client)
    client.post(
        f"/api/incidents/{incident_id}/passport",
        headers={"Idempotency-Key": "passport-tamper-create-0001"},
    )
    zipped = client.get(f"/api/incidents/{incident_id}/passport.zip").content
    root = tmp_path / "tamper"
    root.mkdir()
    (root / "passport.zip").write_bytes(zipped)
    with zipfile.ZipFile(root / "passport.zip") as archive:
        archive.extractall(root)

    # 1) 改一条审计 payload → 链断
    timeline = (root / "timeline.jsonl").read_text().splitlines()
    record = json.loads(timeline[-1])
    record["payload"] = {**record.get("payload", {}), "tampered": True}
    timeline[-1] = json.dumps(record, ensure_ascii=False, sort_keys=True)
    (root / "timeline.jsonl").write_text("\n".join(timeline) + "\n")
    bad = _verify(root)
    assert bad.returncode == 1, bad.stdout
    assert "FAIL" in bad.stdout

    # 2) 还原 timeline，改 incident.json 快照 → snapshot hash 失败
    with zipfile.ZipFile(root / "passport.zip") as archive:
        original_timeline = archive.read("timeline.jsonl").decode()
    (root / "timeline.jsonl").write_text(original_timeline)
    incident = json.loads((root / "incident.json").read_text())
    incident["status"] = "FAILED"
    (root / "incident.json").write_text(json.dumps(incident, ensure_ascii=False))
    bad2 = _verify(root)
    assert bad2.returncode == 1
    assert "incident_snapshot_sha256" in bad2.stdout

    # 3) 改 manifest 的 root_hash → manifest_sha256 不匹配
    manifest = json.loads((root / "manifest.json").read_text())
    manifest["root_hash"] = "f" * 64
    (root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False))
    bad3 = _verify(root)
    assert bad3.returncode == 1
    assert "manifest_sha256" in bad3.stdout


def test_database_tampering_after_passport_makes_zip_fail(sil_app, tmp_path):
    client, _factory, _settings = sil_app
    incident_id, _final = _resolved(client)
    client.post(
        f"/api/incidents/{incident_id}/passport",
        headers={"Idempotency-Key": "passport-db-tamper-create-0001"},
    )
    store = client.app.state.platform.store
    with store.engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE audit_records SET payload = json_set(payload, '$.tampered', 1) "
                "WHERE incident_id = :incident_id AND kind = 'approval'"
            ),
            {"incident_id": incident_id},
        )
    zipped = client.get(f"/api/incidents/{incident_id}/passport.zip").content
    path = tmp_path / "tampered-db.zip"
    path.write_bytes(zipped)
    result = _verify(path)
    assert result.returncode == 1, result.stdout
    assert "FAIL" in result.stdout


def test_optional_hmac_signature_verification(sil_app, tmp_path):
    client, _factory, settings = sil_app
    incident_id, _final = _resolved(client)
    service = PassportService(
        settings.model_copy(update={"passport_hmac_key": SecretStr("unit-test-key")}),
        client.app.state.platform.store,
    )
    created = service.create(incident_id)
    assert created["manifest"].get("hmac_sha256")
    content, _ = service.zip_bytes(incident_id)
    path = tmp_path / "hmac.zip"
    path.write_bytes(content)
    good = _verify(path, "--hmac-key", "unit-test-key")
    assert good.returncode == 0, good.stdout + good.stderr
    bad = _verify(path, "--hmac-key", "wrong-key")
    assert bad.returncode == 1
    no_key = _verify(path)
    assert no_key.returncode == 0  # 无 key 时仅提示，仍验证哈希链
