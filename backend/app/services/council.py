"""专家会诊室：冻结证据快照上的 advisory 多智能体会议。

不调用 Planner、不拿执行器、不改计划；所有意见必须引用真实 evidence ID。
总指挥给出 agree / disagree / split；只有 disagree 且共识根因与诊断不一致时，
审批接口才要求显式 acknowledge_dissent + 非空理由。
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select

from app.config import DomainError, Settings
from app.integrations.models import ModelTrace
from app.repositories.store import CouncilSession, Store
from app.schemas.domain import (
    TERMINAL,
    CouncilOpinion,
    CouncilSynthesis,
    Evidence,
    Status,
    new_id,
    now,
    required_evidence_ids,
)

logger = logging.getLogger("aiops.council")
SPECIALIST_ROLES = (
    "database_specialist",
    "cache_specialist",
    "gateway_specialist",
    "evidence_auditor",
    "red_team",
)
ALL_ROLES = SPECIALIST_ROLES + ("commander",)


def _token_total(usage: dict | None) -> int:
    if not isinstance(usage, dict):
        return 0
    if isinstance(usage.get("total_tokens"), int):
        return usage["total_tokens"]
    return sum(
        v
        for k, v in usage.items()
        if isinstance(v, int)
        and k in {"prompt_tokens", "completion_tokens", "input_tokens", "output_tokens"}
    )


class CouncilService:
    def __init__(self, settings: Settings, store: Store, provider):
        self.settings, self.store, self.provider = settings, store, provider

    # ---- 快照 --------------------------------------------------------------
    @staticmethod
    def _evidence_of(view: dict) -> list[Evidence]:
        items = []
        for record in view.get("records", []):
            if record.get("kind") != "evidence":
                continue
            try:
                items.append(Evidence.model_validate(record["payload"]))
            except Exception:
                continue
        return items

    def _context(self, view: dict) -> tuple[dict, list[str]]:
        evidence = self._evidence_of(view)
        required = required_evidence_ids(evidence)
        diagnosis = (view.get("detail") or {}).get("diagnosis") or {}
        context = {
            "evidence": [e.model_dump(mode="json") for e in evidence],
            "prior_diagnosis": {
                "root_cause": diagnosis.get("root_cause"),
                "summary": diagnosis.get("summary"),
                "confidence": diagnosis.get("confidence"),
                "evidence_ids": diagnosis.get("evidence_ids") or [],
            },
            "question": "在同一份冻结证据上，各位专家是否支持该初步诊断？最强替代解释是什么？",
        }
        return context, required

    @staticmethod
    def _snapshot_hash(context: dict) -> str:
        payload = json.dumps(context, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    # ---- 视图 --------------------------------------------------------------
    @staticmethod
    def view(row: CouncilSession) -> dict:
        return {
            "id": row.id,
            "incident_id": row.incident_id,
            "snapshot_hash": row.snapshot_hash,
            "status": row.status,
            "provider": row.provider,
            "model": row.model,
            "roles": row.roles_json or [],
            "opinions": row.opinions_json or [],
            "synthesis": row.synthesis_json,
            "verdict": row.verdict,
            "model_calls": row.model_calls,
            "latency_ms": row.latency_ms,
            "token_usage": row.token_usage_json,
            "created_at": row.created_at,
            "finished_at": row.finished_at,
        }

    # ---- 启动与运行 ---------------------------------------------------------
    def _provider_ok(self) -> bool:
        try:
            return bool(self.provider is not None and self.provider.configured())
        except Exception:
            return False

    def convene(self, incident_id: str, key: str | None = None) -> dict:
        scope = f"council:{incident_id}"
        fingerprint = "convene"
        with self.store.session() as session:
            if key:
                prev = self.store.receipt(session, key, scope, fingerprint)
                if prev:
                    return {**prev, "reused": True}
        view = self.store.view(incident_id)
        allowed = {Status.WAITING_APPROVAL.value, *[s.value for s in TERMINAL]}
        if view["status"] not in allowed:
            raise DomainError("COUNCIL_STATE", "只有等待审批或已终态的工单可以召开专家会诊", 409)
        if not self._provider_ok():
            raise DomainError(
                "COUNCIL_UNAVAILABLE",
                "专家会诊模型未配置（需要 PLANNER_URL / KEY / MODEL；SIL 模式由规则基线提供）",
                503,
            )
        context, _required = self._context(view)
        snapshot_hash = self._snapshot_hash(context)
        with self.store.session() as session, session.begin():
            previous = session.scalars(
                select(CouncilSession)
                .where(CouncilSession.incident_id == incident_id)
                .order_by(CouncilSession.created_at.desc())
            ).all()
            if previous and previous[0].status == "RUNNING":
                raise DomainError("COUNCIL_RUNNING", "该工单已有一场会诊正在进行", 409)
            row = CouncilSession(
                id=new_id("council"),
                incident_id=incident_id,
                snapshot_hash=snapshot_hash,
                snapshot_json=context,
                status="RUNNING",
                provider=str(getattr(self.provider, "name", "unknown")),
                model=str(getattr(self.provider, "model", "") or ""),
                roles_json=[{"role": r, "status": "PENDING"} for r in ALL_ROLES],
                opinions_json=[],
                created_at=now(),
            )
            session.add(row)
            session.flush()
            self.store.audit(
                session,
                incident_id,
                "council.started",
                {
                    "session_id": row.id,
                    "provider": row.provider,
                    "model": row.model,
                    "snapshot_hash": snapshot_hash,
                },
            )
            response = {
                "session_id": row.id,
                "incident_id": incident_id,
                "status": "RUNNING",
                "provider": row.provider,
            }
            if key:
                self.store.save_receipt(session, key, scope, fingerprint, response)
            return response

    def _validate_opinion(
        self, opinion: CouncilOpinion, valid_ids: set[str], required: list[str]
    ) -> str | None:
        ids = set(opinion.evidence_ids)
        if not ids <= valid_ids:
            return "引用了不存在的 evidence id"
        if len(ids) < 2:
            return "至少引用两条证据"
        if not set(opinion.decisive_evidence_ids) <= ids:
            return "关键证据必须是已引用证据的子集"
        if opinion.role == "commander" and not set(required) <= ids:
            return "总指挥必须引用全部必需证据"
        return None

    def _call_role(self, role: str, context: dict) -> tuple[dict, dict | None]:
        trace = ModelTrace()
        for attempt in (1, 2):
            try:
                opinion = self.provider.run_role(role, context, trace=trace)
                if isinstance(opinion, dict):
                    opinion = CouncilOpinion.model_validate(opinion)
                return (
                    {
                        "role": role,
                        "status": "OK",
                        "attempts": attempt,
                        "opinion": opinion.model_dump(mode="json"),
                        "latency_ms": trace.latency_ms,
                    },
                    trace.usage,
                )
            except DomainError as error:
                last = {"code": error.code, "message": error.message}
            except Exception as error:  # noqa: BLE001 - 记录真实异常类型，不吞掉
                last = {"code": type(error).__name__, "message": str(error)[:300]}
        return (
            {
                "role": role,
                "status": "ERROR",
                "attempts": 2,
                "error": last,
                "latency_ms": trace.latency_ms,
            },
            trace.usage,
        )

    def run(self, session_id: str) -> None:
        """后台执行一场会诊；任何失败都写回 session 并追加审计，不抛给 HTTP。"""
        started = time.monotonic()
        with self.store.session() as session:
            row = session.get(CouncilSession, session_id)
            if row is None or row.status != "RUNNING":
                return
            context = row.snapshot_json or {}
            incident_id = row.incident_id
        valid_ids = {
            e["id"] for e in context.get("evidence", []) if isinstance(e, dict) and e.get("id")
        }
        evidence_models = []
        for item in context.get("evidence", []):
            try:
                evidence_models.append(Evidence.model_validate(item))
            except Exception:
                pass
        required = required_evidence_ids(evidence_models)
        max_calls = self.settings.council_max_calls
        roles = list(SPECIALIST_ROLES)
        if max_calls < 6:
            roles = roles[: max(0, max_calls - 1)]
        results: list[dict] = []
        usages: list[dict] = []
        total_calls = 0
        try:
            with ThreadPoolExecutor(max_workers=min(5, max(1, len(roles)))) as pool:
                futures = [pool.submit(self._call_role, role, context) for role in roles]
                for index, future in enumerate(futures):
                    result, usage = future.result()
                    total_calls += 1 if result.get("status") == "OK" else 2
                    if usage:
                        usages.append(usage)
                    if result.get("status") == "OK":
                        opinion = CouncilOpinion.model_validate(result["opinion"])
                        reason = self._validate_opinion(opinion, valid_ids, required)
                        if reason:
                            # 引用不实时给该专家一次重试机会；仍不实就记 INVALID，不进入合成。
                            retry_result, retry_usage = self._call_role(roles[index], context)
                            total_calls += int(retry_result.get("attempts") or 1)
                            if retry_usage:
                                usages.append(retry_usage)
                            if retry_result.get("status") == "OK":
                                retry_opinion = CouncilOpinion.model_validate(
                                    retry_result["opinion"]
                                )
                                retry_reason = self._validate_opinion(
                                    retry_opinion, valid_ids, required
                                )
                                if retry_reason:
                                    retry_result = {
                                        **retry_result,
                                        "status": "INVALID",
                                        "reason": retry_reason,
                                    }
                                    retry_result.pop("opinion", None)
                            result = retry_result
                    results.append(result)
            valid_opinions = [r["opinion"] for r in results if r.get("status") == "OK"]
            synthesis = None
            synth_status = "SKIPPED"
            synth_error = None
            if valid_opinions:
                total_calls += 1
                trace = ModelTrace()
                try:
                    raw_synth = self.provider.synthesize(context, valid_opinions, trace=trace)
                    if isinstance(raw_synth, dict):
                        raw_synth = CouncilSynthesis.model_validate(raw_synth)
                    synth_ids = set(raw_synth.evidence_ids)
                    if not synth_ids <= valid_ids:
                        raise DomainError("EVIDENCE_CONFLICT", "总指挥引用了不存在的证据")
                    if not set(required) <= synth_ids:
                        raise DomainError("EVIDENCE_CONFLICT", "总指挥必须引用全部必需证据")
                    synthesis = raw_synth.model_dump(mode="json")
                    synth_status = "OK"
                except Exception as error:  # noqa: BLE001
                    synth_status = "ERROR"
                    synth_error = (
                        error.message if isinstance(error, DomainError) else str(error)[:300]
                    )
                if trace.usage:
                    usages.append(trace.usage)
            # 总指挥意见也进 opinions（如果 OK）
            commander_state = {"role": "commander", "status": synth_status}
            if synth_error:
                commander_state["error"] = synth_error
            results.append(commander_state)
            if synthesis is not None:
                verdict = synthesis["verdict"]
                if synth_status == "OK":
                    status = "COMPLETED"
                else:
                    status = "PARTIAL"
            else:
                verdict = None
                status = "FAILED" if not valid_opinions else "PARTIAL"
            if synth_status == "OK":
                # 把 commander 的 synthesis 也作为一条可读意见保留在 opinions 之外。
                pass
            token_usage = None
            if usages:
                token_usage = {
                    "total_tokens": sum(_token_total(u) for u in usages),
                    "samples": usages,
                }
        except Exception as error:  # noqa: BLE001 - 兜底：写回 FAILED，不抛
            logger.error("council_run_error session=%s type=%s", session_id, type(error).__name__)
            results.append(
                {
                    "role": "system",
                    "status": "ERROR",
                    "error": {"code": type(error).__name__, "message": str(error)[:300]},
                }
            )
            valid_opinions = []
            synthesis = None
            verdict = None
            status = "FAILED"
            total_calls = 0
            token_usage = None
        elapsed_ms = round((time.monotonic() - started) * 1000)
        with self.store.session() as session, session.begin():
            row = session.get(CouncilSession, session_id)
            if row is None:
                return
            row.status = status
            row.roles_json = results
            row.opinions_json = valid_opinions
            row.synthesis_json = synthesis
            row.verdict = verdict
            row.model_calls = total_calls
            row.latency_ms = elapsed_ms
            row.token_usage_json = token_usage
            row.finished_at = now()
            payload = {
                "session_id": session_id,
                "status": status,
                "verdict": verdict,
                "provider": row.provider,
                "model": row.model,
                "consensus_root_cause": (synthesis or {}).get("consensus_root_cause"),
                "opinions": len(valid_opinions),
                "model_calls": total_calls,
                "latency_ms": elapsed_ms,
            }
            self.store.audit(
                session,
                incident_id,
                "council.completed" if status == "COMPLETED" else "council.finished",
                payload,
            )

    # ---- 查询与门禁 ---------------------------------------------------------
    def list_sessions(self, incident_id: str) -> list[dict]:
        with self.store.session() as session:
            rows = session.scalars(
                select(CouncilSession)
                .where(CouncilSession.incident_id == incident_id)
                .order_by(CouncilSession.created_at.desc())
            ).all()
            return [self.view(r) for r in rows]

    def latest(self, incident_id: str) -> dict | None:
        rows = self.list_sessions(incident_id)
        return rows[0] if rows else None

    def get(self, session_id: str) -> dict:
        with self.store.session() as session:
            row = session.get(CouncilSession, session_id)
            if row is None:
                raise DomainError("COUNCIL_NOT_FOUND", "会诊会话不存在", 404)
            return self.view(row)

    def dissent_required(self, incident_id: str) -> dict:
        """最新 completion 是否要求审批人显式确认异议。"""
        view = self.store.view(incident_id)
        latest = None
        for item in self.list_sessions(incident_id):
            if item["status"] == "COMPLETED":
                latest = item
                break
        if not latest or latest.get("verdict") != "disagree":
            return {"required": False, "session_id": latest["id"] if latest else None}
        consensus = (latest.get("synthesis") or {}).get("consensus_root_cause")
        prior = ((view.get("detail") or {}).get("diagnosis") or {}).get("root_cause")
        return {
            "required": bool(consensus and prior and consensus != prior),
            "session_id": latest["id"],
            "consensus_root_cause": consensus,
            "diagnosis_root_cause": prior,
            "verdict": "disagree",
        }


__all__ = ["CouncilService", "SPECIALIST_ROLES", "ALL_ROLES"]
