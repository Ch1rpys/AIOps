"""AI 复盘官：终态工单 → 结构化复盘草稿（需人审发布）→ 知识库与 Runbook 提案。"""

from __future__ import annotations

from sqlalchemy import select

from app.config import DomainError, Settings
from app.integrations.models import ModelTrace
from app.repositories.store import (
    KnowledgeDoc,
    KnowledgeProposal,
    Postmortem,
    Store,
)
from app.scenarios import SCENARIOS
from app.schemas.domain import TERMINAL, new_id, now, try_scenario
from app.schemas.extensions import (
    PostmortemActionItem,
    PostmortemAdvice,
    PostmortemPatch,
    PostmortemProposalDraft,
)


class PostmortemService:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        knowledge,
        assistant=None,
        alerts=None,
        council=None,
        oncall=None,
    ):
        self.settings, self.store, self.knowledge = settings, store, knowledge
        self.assistant, self.alerts, self.council, self.oncall = assistant, alerts, council, oncall

    # ---- view ----------------------------------------------------------------
    @staticmethod
    def view(row: Postmortem) -> dict:
        return {
            "id": row.id,
            "incident_id": row.incident_id,
            "status": row.status,
            "source": row.source,
            "model": row.model,
            "payload": row.payload_json or {},
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "published_at": row.published_at,
        }

    # ---- facts ----------------------------------------------------------------
    def _facts(self, view: dict) -> tuple[dict, list[str]]:
        records = view.get("records") or []
        detail = view.get("detail") or {}
        evidence_ids = []
        for rec in records:
            if rec.get("kind") == "evidence" and (rec.get("payload") or {}).get("id"):
                evidence_ids.append(rec["payload"]["id"])
        timeline = []
        for rec in records:
            kind = rec.get("kind")
            if kind == "evidence":
                continue
            payload = rec.get("payload") or {}
            note = ""
            for key in (
                "phase",
                "kind",
                "action",
                "decision",
                "verdict",
                "status",
                "state",
                "code",
            ):
                if key in payload and isinstance(payload[key], (str, int, float)):
                    note = str(payload[key])
                    break
            timeline.append({"at": rec.get("created_at"), "kind": kind, "note": note[:120]})
        group = self.alerts.group_for_incident(view["id"]) if self.alerts is not None else None
        council = self.council.latest(view["id"]) if self.council is not None else None
        facts = {
            "incident": {
                "id": view["id"],
                "scenario_key": view["scenario_key"],
                "mode": view["mode"],
                "status": view["status"],
                "created_at": view["created_at"],
                "finished_at": view.get("finished_at"),
            },
            "diagnosis": detail.get("diagnosis") or {},
            "plan": detail.get("plan") or {},
            "verification": {
                "verdict": (detail.get("verification") or {}).get("verdict"),
                "samples": [
                    [
                        {"name": p.get("name"), "verdict": p.get("verdict")}
                        for p in (sample or [])
                        if isinstance(p, dict)
                    ]
                    for sample in ((detail.get("verification") or {}).get("samples") or [])
                ],
            },
            "alert_group": group,
            "council": (
                {
                    "id": council.get("id"),
                    "verdict": council.get("verdict"),
                    "consensus_root_cause": (council.get("synthesis") or {}).get(
                        "consensus_root_cause"
                    ),
                }
                if council
                else None
            ),
            "timeline": timeline[-80:],
            "failing_checks": list((detail.get("diagnosis") or {}).get("failing_check_ids") or []),
        }
        return facts, evidence_ids

    def _rule_advice(self, view: dict, facts: dict, evidence_ids: list[str]) -> PostmortemAdvice:
        detail = view.get("detail") or {}
        diag = detail.get("diagnosis") or {}
        verdict = (detail.get("verification") or {}).get("verdict") or "未复测"
        root = diag.get("root_cause") or "UNKNOWN"
        scenario = view["scenario_key"]
        summary = (
            f"规则基线复盘：{scenario} 工单最终状态 {view['status']}，"
            f"根因 {root}，复测终判 {verdict}。"
            "事实来自已保存审计记录。"
        )
        failing = facts.get("failing_checks") or []
        group = facts.get("alert_group") or {}
        contributing = []
        if failing:
            contributing.append("失败探针与容器状态共同指向根因：" + "、".join(failing))
        if group:
            contributing.append(
                f"告警聚合：{group.get('alert_count')} 条原始告警压缩为 1 个告警组"
                f"（{group.get('severity')}）。"
            )
        if not contributing:
            contributing.append("证据与复测记录见时间线；没有额外可推断的贡献因素。")
        return PostmortemAdvice(
            summary=summary,
            contributing_factors=contributing,
            what_went_well=[
                "诊断引用了容器状态与全部必需探针证据。",
                "处置动作由人批准并经过白名单与状态门禁。",
                f"独立探针给出终判：{verdict}。",
            ],
            what_to_improve=[
                "可在诊断后、审批前增加专家会诊复核以暴露替代根因。"
                if not facts.get("council")
                else "已进行专家会诊，可继续积累口径。",
                "建议把本次检查项与处置要点固化到 Runbook。",
            ],
            action_items=[
                PostmortemActionItem(
                    title=f"在 Runbook 中补充 {scenario} 的处置后检查项",
                    priority="medium",
                    owner_hint="值班负责人",
                    evidence_refs=evidence_ids[:3],
                )
            ],
            knowledge_proposals=self._rule_proposals(view, evidence_ids),
            evidence_refs=evidence_ids[:20],
        )

    def _rule_proposals(self, view: dict, evidence_ids: list[str]) -> list[PostmortemProposalDraft]:
        scenario = try_scenario(view["scenario_key"])
        if scenario is None:
            return []
        definition = SCENARIOS[scenario]
        slug = f"runbook:{definition.runbook}"
        with self.store.session() as session:
            doc = session.scalar(
                select(KnowledgeDoc)
                .where(KnowledgeDoc.slug == slug, KnowledgeDoc.status == "ACTIVE")
                .limit(1)
            )
        addendum = (
            f"\n\n## 复盘补充 · {view['id']}\n\n"
            f"- 场景：{definition.name}。\n"
            f"- 复盘要点：先核对必需探针，再执行白名单恢复；同轮必需探针全部 PASS 才判恢复。\n"
            f"- 人工复核：若会诊给出不同共识根因，审批前要求会诊异议确认。\n"
        )
        if doc is not None:
            return [
                PostmortemProposalDraft(
                    title=f"Runbook 增补：{definition.name} 的复盘检查项",
                    rationale=(
                        "将本张工单的复盘要点沉淀到对应 Runbook 的新版本（需人工接受后才生效）。"
                    ),
                    proposed_content=doc.content + addendum,
                    target_slug=slug,
                    kind="runbook_patch",
                )
            ]
        return []

    # ---- generate --------------------------------------------------------------
    def generate(self, incident_id: str, key: str | None = None) -> dict:
        view = self.store.view(incident_id)
        if view["status"] not in {s.value for s in TERMINAL}:
            raise DomainError("POSTMORTEM_STATE", "只有终态工单可以生成复盘草稿", 409)
        scope = f"postmortem:{incident_id}"
        with self.store.session() as session:
            if key:
                prev = self.store.receipt(session, key, scope, "generate")
                if prev:
                    return {**prev, "reused": True}
        facts, evidence_ids = self._facts(view)
        valid_ids = set(evidence_ids)
        source, model, trace, ai_error = "rule", "", None, None
        advice = None
        if self.assistant is not None and getattr(self.assistant, "configured", lambda: False)():
            source, model = "ai", getattr(self.assistant, "model", "")
            trace = ModelTrace()
            try:
                advice = self.assistant.advise(facts, evidence_ids, trace=trace)
                # 忽略不存在的 evidence 引用（防御模型编造），但保留有效引用。
                advice = advice.model_copy(
                    update={
                        "evidence_refs": [i for i in advice.evidence_refs if i in valid_ids][:20]
                    }
                )
            except DomainError as error:
                ai_error = {"code": error.code, "message": error.message}
                advice = None
        if advice is None:
            source, model = "rule", ""
            advice = self._rule_advice(view, facts, evidence_ids)
        # 再校验一次 evidence refs
        advice = advice.model_copy(
            update={"evidence_refs": [i for i in advice.evidence_refs if i in valid_ids][:20]}
        )
        detail = view.get("detail") or {}
        payload = {
            "incident": facts["incident"],
            "summary": advice.summary,
            "root_cause": (detail.get("diagnosis") or {}).get("root_cause"),
            "impact": (
                f"场景 {view['scenario_key']}；复测终判 "
                f"{(detail.get('verification') or {}).get('verdict') or '未复测'}"
            ),
            "contributing_factors": advice.contributing_factors,
            "what_went_well": advice.what_went_well,
            "what_to_improve": advice.what_to_improve,
            "action_items": [i.model_dump(mode="json") for i in advice.action_items],
            "timeline": facts["timeline"],
            "evidence_refs": advice.evidence_refs,
            "diagnosis": facts["diagnosis"],
            "plan": facts["plan"],
            "verification": facts["verification"],
            "alert_group": facts["alert_group"],
            "council": facts["council"],
            "ai_error": ai_error,
            "scope": "workbench",
            "proposal_ids": [],
            "published_doc_id": None,
            "requirement": "草稿需人工审核发布；Runbook 提案也需单独 accept，绝不自动生效。",
        }
        stamp = now()
        with self.store.session() as session, session.begin():
            row = Postmortem(
                id=new_id("pm"),
                incident_id=incident_id,
                status="DRAFT",
                source=source,
                model=model,
                payload_json=payload,
                created_at=stamp,
                updated_at=stamp,
            )
            session.add(row)
            session.flush()
            # 保存提案（同一事务内，不嵌套会话）
            for draft in advice.knowledge_proposals:
                target = None
                if draft.target_slug:
                    target = session.scalar(
                        select(KnowledgeDoc)
                        .where(
                            KnowledgeDoc.slug == draft.target_slug,
                            KnowledgeDoc.status == "ACTIVE",
                        )
                        .limit(1)
                    )
                prop = KnowledgeProposal(
                    id=new_id("kprop"),
                    incident_id=incident_id,
                    postmortem_id=row.id,
                    kind=draft.kind,
                    target_doc_id=target.id if target else None,
                    title=draft.title[:200],
                    proposed_content=draft.proposed_content,
                    rationale=draft.rationale,
                    status="PROPOSED",
                    created_at=stamp,
                )
                session.add(prop)
                payload["proposal_ids"].append(prop.id)
            row.payload_json = payload
            self.store.audit(
                session,
                incident_id,
                "postmortem.generated",
                {
                    "postmortem_id": row.id,
                    "source": source,
                    "model": model,
                    "proposals": len(advice.knowledge_proposals),
                    "ai_error": ai_error,
                },
            )
            result = self.view(row)
            if key:
                self.store.save_receipt(session, key, scope, "generate", result)
            return result

    def list_for_incident(self, incident_id: str) -> list[dict]:
        with self.store.session() as session:
            rows = session.scalars(
                select(Postmortem)
                .where(Postmortem.incident_id == incident_id)
                .order_by(Postmortem.created_at.desc())
            ).all()
            return [self.view(r) for r in rows]

    def get(self, postmortem_id: str) -> dict:
        with self.store.session() as session:
            row = session.get(Postmortem, postmortem_id)
            if row is None:
                raise DomainError("POSTMORTEM_NOT_FOUND", "复盘草稿不存在", 404)
            return self.view(row)

    def proposals_for(self, postmortem_id: str) -> list[dict]:
        with self.store.session() as session:
            rows = session.scalars(
                select(KnowledgeProposal).where(KnowledgeProposal.postmortem_id == postmortem_id)
            ).all()
            return [self.knowledge.proposal_view(r) for r in rows]

    def update(self, postmortem_id: str, patch: PostmortemPatch) -> dict:
        with self.store.session() as session, session.begin():
            row = session.get(Postmortem, postmortem_id)
            if row is None:
                raise DomainError("POSTMORTEM_NOT_FOUND", "复盘草稿不存在", 404)
            if row.status != "DRAFT":
                raise DomainError("POSTMORTEM_PUBLISHED", "已发布复盘不可修改；请重新生成草稿", 409)
            payload = dict(row.payload_json or {})
            data = patch.model_dump(exclude_unset=True)
            for key in (
                "summary",
                "contributing_factors",
                "what_went_well",
                "what_to_improve",
                "scope",
            ):
                if key in data and data[key] is not None:
                    payload[key] = data[key]
            if "action_items" in data and data["action_items"] is not None:
                payload["action_items"] = [
                    item.model_dump(mode="json") if hasattr(item, "model_dump") else item
                    for item in patch.action_items
                ]
            row.payload_json = payload
            row.updated_at = now()
            self.store.audit(
                session,
                row.incident_id,
                "postmortem.updated",
                {"postmortem_id": row.id, "fields": sorted(data)},
            )
            return self.view(row)

    def publish(self, postmortem_id: str, scope: str | None = None) -> dict:
        with self.store.session() as session:
            row = session.get(Postmortem, postmortem_id)
            if row is None:
                raise DomainError("POSTMORTEM_NOT_FOUND", "复盘草稿不存在", 404)
            if row.status == "PUBLISHED":
                raise DomainError("POSTMORTEM_PUBLISHED", "该复盘已发布；重新生成新草稿", 409)
            payload = dict(row.payload_json or {})
            incident_id = row.incident_id
            chosen_scope = scope or payload.get("scope") or "workbench"
        content = render_postmortem(
            {
                "id": postmortem_id,
                "incident_id": incident_id,
                "status": "PUBLISHED",
                "payload": payload,
            }
        )
        doc = self.knowledge.add_version(
            slug=f"postmortem:{incident_id}",
            kind="postmortem",
            title=f"事故复盘 · {incident_id}",
            content=content,
            scope=chosen_scope,
            tags=["postmortem", payload.get("incident", {}).get("scenario_key", "unknown")],
            source_ref=f"incident:{incident_id};postmortem:{postmortem_id}",
        )
        stamp = now()
        with self.store.session() as session, session.begin():
            row = session.get(Postmortem, postmortem_id)
            if row is None or row.status == "PUBLISHED":
                raise DomainError("POSTMORTEM_PUBLISHED", "复盘状态已改变，请刷新", 409)
            payload = dict(row.payload_json or {})
            payload["scope"] = chosen_scope
            payload["published_doc_id"] = doc["id"]
            payload["published_doc_version"] = doc["version"]
            row.payload_json = payload
            row.status = "PUBLISHED"
            row.published_at = stamp
            row.updated_at = stamp
            self.store.audit(
                session,
                row.incident_id,
                "postmortem.published",
                {
                    "postmortem_id": row.id,
                    "doc_id": doc["id"],
                    "slug": doc["slug"],
                    "version": doc["version"],
                    "scope": chosen_scope,
                },
            )
            return {**self.view(row), "document": doc}


def render_postmortem(row: dict) -> str:
    payload = row.get("payload") or {}
    inc = payload.get("incident") or {}
    lines = [
        f"# 事故复盘 · {inc.get('id') or row.get('incident_id')}",
        "",
        f"- 场景：{inc.get('scenario_key', '—')}；模式：{inc.get('mode', '—')}；"
        f"终态：{inc.get('status', '—')}",
        f"- 生成：{row.get('source') or payload.get('source', 'rule')}；"
        f"根因：{payload.get('root_cause', '—')}",
        "",
        "## 摘要",
        payload.get("summary", "—"),
        "",
        "## 影响与复测",
        payload.get("impact", "—"),
        "",
        "## 贡献因素",
        *[f"- {x}" for x in payload.get("contributing_factors", [])],
        "",
        "## 做得好的",
        *[f"- {x}" for x in payload.get("what_went_well", [])],
        "",
        "## 可改进的",
        *[f"- {x}" for x in payload.get("what_to_improve", [])],
        "",
        "## 行动项",
    ]
    items = payload.get("action_items") or []
    if items:
        for item in items:
            if isinstance(item, dict):
                lines.append(
                    f"- [{item.get('priority', 'medium')}] {item.get('title', '')}"
                    f"（{item.get('owner_hint') or '待指派'}）"
                )
            else:
                lines.append(f"- {item}")
    else:
        lines.append("- 无")
    lines += ["", "## 证据引用", ", ".join(payload.get("evidence_refs") or []) or "—", ""]
    lines += ["## 时间线（审计投影）"]
    for ev in payload.get("timeline") or []:
        lines.append(f"- {ev.get('at')} · {ev.get('kind')} · {ev.get('note', '')}")
    lines += ["", "> 本复盘为草稿经人审发布；Runbook 提案只有人工 accept 才生成新版本。"]
    return "\n".join(lines) + "\n"


__all__ = ["PostmortemService", "render_postmortem"]
