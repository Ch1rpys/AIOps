"""证据护照：逐条审计 hash chain + 可离线验证的 zip 包。

威胁模型：防静默篡改、可交接复核；不是外部可信时间戳/公证。可选 HMAC
（PASSPORT_HMAC_KEY）只用于识别持有同一密钥者的签名，不公开为可信公钥。
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import zipfile

from sqlalchemy import select

from app.config import ROOT, Settings
from app.repositories.store import EvidencePassport, Store
from app.schemas.domain import new_id, now

GENESIS = "0" * 64
PASSPORT_SCHEMA = "aiops-evidence-passport-v1"
VERIFY_SCRIPT = ROOT / "scripts" / "verify_passport.py"


def canonical(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _snapshot(view: dict) -> dict:
    return {
        "id": view.get("id"),
        "scenario_key": view.get("scenario_key"),
        "mode": view.get("mode"),
        "status": view.get("status"),
        "created_at": view.get("created_at"),
        "updated_at": view.get("updated_at"),
        "finished_at": view.get("finished_at"),
        "detail": view.get("detail"),
    }


class PassportService:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        council=None,
        postmortem=None,
        alerts=None,
        oncall=None,
    ):
        self.settings, self.store, self.council = settings, store, council
        self.postmortem, self.alerts, self.oncall = postmortem, alerts, oncall

    @staticmethod
    def _key() -> str:
        return ""

    def _hmac(self, digest: str) -> str | None:
        key = self.settings.passport_hmac_key.get_secret_value()
        if not key:
            return None
        return hmac.new(key.encode("utf-8"), digest.encode("ascii"), hashlib.sha256).hexdigest()

    def _build(self, view: dict) -> dict:
        records = view.get("records") or []
        prev = GENESIS
        chain_meta = []
        for seq, rec in enumerate(records):
            data = {
                "seq": seq,
                "id": rec.get("id"),
                "kind": rec.get("kind"),
                "created_at": rec.get("created_at"),
                "payload": rec.get("payload"),
            }
            entry_hash = sha(prev.encode("ascii") + b"\n" + canonical(data))
            chain_meta.append(
                {
                    "seq": seq,
                    "id": rec.get("id"),
                    "kind": rec.get("kind"),
                    "created_at": rec.get("created_at"),
                    "prev_hash": prev,
                    "hash": entry_hash,
                }
            )
            prev = entry_hash
        manifest = {
            "schema": PASSPORT_SCHEMA,
            "generator": "aiops-evidence-passport/1.0",
            "generated_at": now(),
            "incident_id": view["id"],
            "record_count": len(records),
            "root_hash": prev,
            "incident_snapshot_sha256": sha(canonical(_snapshot(view))),
            "records": chain_meta,
        }
        manifest_sha = sha(canonical(manifest))
        manifest["manifest_sha256"] = manifest_sha
        sig = self._hmac(manifest_sha)
        if sig:
            manifest["hmac_sha256"] = sig
        return manifest

    @staticmethod
    def _view(row: EvidencePassport) -> dict:
        return {
            "id": row.id,
            "incident_id": row.incident_id,
            "record_count": row.record_count,
            "root_hash": row.root_hash,
            "manifest_sha256": row.manifest_sha256,
            "created_at": row.created_at,
            "manifest": row.manifest_json,
        }

    def create(self, incident_id: str) -> dict:
        view = self.store.view(incident_id)
        manifest = self._build(view)
        with self.store.session() as session, session.begin():
            row = EvidencePassport(
                id=new_id("pass"),
                incident_id=incident_id,
                record_count=manifest["record_count"],
                root_hash=manifest["root_hash"],
                manifest_sha256=manifest["manifest_sha256"],
                manifest_json=manifest,
                created_at=now(),
            )
            session.add(row)
            session.flush()
            return self._view(row)

    def latest(self, incident_id: str) -> dict | None:
        with self.store.session() as session:
            row = session.scalar(
                select(EvidencePassport)
                .where(EvidencePassport.incident_id == incident_id)
                .order_by(EvidencePassport.created_at.desc())
                .limit(1)
            )
            return self._view(row) if row else None

    def zip_bytes(self, incident_id: str) -> tuple[bytes, str]:
        latest = self.latest(incident_id)
        if latest is None:
            latest = self.create(incident_id)
        manifest = latest["manifest"]
        view = self.store.view(incident_id)
        records = view.get("records") or []
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
            lines = []
            for seq, rec in enumerate(records):
                lines.append(
                    json.dumps(
                        {
                            "seq": seq,
                            "id": rec.get("id"),
                            "kind": rec.get("kind"),
                            "created_at": rec.get("created_at"),
                            "payload": rec.get("payload"),
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    )
                )
            archive.writestr("timeline.jsonl", "\n".join(lines) + ("\n" if lines else ""))
            archive.writestr("incident.json", json.dumps(view, ensure_ascii=False, indent=1))
            archive.writestr(
                "evidence.json",
                json.dumps(
                    [r for r in records if r.get("kind") == "evidence"],
                    ensure_ascii=False,
                    indent=1,
                ),
            )
            archive.writestr(
                "approvals.json",
                json.dumps(
                    [r for r in records if r.get("kind") == "approval"],
                    ensure_ascii=False,
                    indent=1,
                ),
            )
            archive.writestr(
                "verification.json",
                json.dumps(
                    (view.get("detail") or {}).get("verification") or {},
                    ensure_ascii=False,
                    indent=1,
                ),
            )
            council = self.council.latest(incident_id) if self.council is not None else None
            archive.writestr(
                "council.json", json.dumps(council or {}, ensure_ascii=False, indent=1)
            )
            pm = None
            if self.postmortem is not None:
                drafts = self.postmortem.list_for_incident(incident_id)
                pm = drafts[0] if drafts else None
            archive.writestr("postmortem.json", json.dumps(pm or {}, ensure_ascii=False, indent=1))
            archive.writestr(
                "README.md",
                (
                    "# AIOps 证据护照\n\n"
                    "- `manifest.json`：生成信息、逐条哈希元数据与根哈希（含可选 HMAC）。\n"
                    "- `timeline.jsonl`：按 rowid 顺序的只追加审计记录（seq 从 0 起）。\n"
                    "- `incident.json`：工单快照（用于快照哈希校验）。\n"
                    "- `evidence.json` / `approvals.json` / `verification.json` / "
                    "`council.json` / `postmortem.json`：可读副本。\n\n"
                    "验证：`python verify_passport.py <这个zip>` 或解压后对目录执行；"
                    "若有 HMAC，加 `--hmac-key KEY`。退出码 0 = PASS，1 = FAIL。\n\n"
                    "威胁模型：防静默篡改与交接复核，不是外部可信时间戳或公证。\n"
                ),
            )
            try:
                archive.writestr("verify_passport.py", VERIFY_SCRIPT.read_text(encoding="utf-8"))
            except OSError:
                pass
        return buffer.getvalue(), f"{incident_id}-passport.zip"


__all__ = ["PassportService", "canonical", "sha", "GENESIS"]
