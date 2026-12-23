"""可解释决策卡：把一张工单的根因、证据、会诊、计划、审批、复测压成一页。"""

from __future__ import annotations

from app.repositories.store import Store


class DecisionCardService:
    def __init__(self, store: Store, council=None, alerts=None, oncall=None):
        self.store, self.council, self.alerts, self.oncall = store, council, alerts, oncall

    def build(self, incident_id: str) -> dict:
        view = self.store.view(incident_id)
        detail = view.get("detail") or {}
        records = view.get("records") or []
        diagnosis = detail.get("diagnosis") or {}
        plan = detail.get("plan") or {}
        verification = detail.get("verification") or {}
        council = self.council.latest(incident_id) if self.council is not None else None
        group = self.alerts.group_for_incident(incident_id) if self.alerts is not None else None
        assignment = self.oncall.summary(incident_id) if self.oncall is not None else None
        approvals = [
            {
                "plan_id": r["payload"].get("plan_id"),
                "decision": r["payload"].get("decision"),
                "comment": r["payload"].get("comment") or "",
                "acknowledge_dissent": bool(r["payload"].get("acknowledge_dissent")),
                "operator": r["payload"].get("operator"),
                "created_at": r["created_at"],
            }
            for r in records
            if r.get("kind") == "approval"
        ]
        evidence = []
        for record in records:
            if record.get("kind") != "evidence":
                continue
            payload = record.get("payload") or {}
            evidence.append(
                {
                    "id": payload.get("id"),
                    "source": payload.get("source"),
                    "kind": payload.get("kind"),
                    "captured_at": payload.get("captured_at"),
                    "observed": payload.get("raw"),
                }
            )
        rejected = any(a["decision"] == "reject" for a in approvals)
        return {
            "incident": {
                "id": view["id"],
                "scenario_key": view["scenario_key"],
                "mode": view["mode"],
                "status": view["status"],
                "created_at": view["created_at"],
                "finished_at": view.get("finished_at"),
            },
            "alert_group": group,
            "assignment": assignment,
            "diagnosis": diagnosis,
            "evidence": evidence,
            "council": council,
            "plan": plan,
            "approvals": approvals,
            "verification": verification,
            "verdict": verification.get("verdict"),
            "rejected": rejected,
            "residual_risks": [
                "单次复测通过只代表当前观测窗口；长期稳定性仍需观察。",
                "本卡只投影已保存记录，不重新探测或执行动作。",
            ],
            "what_would_change_mind": [
                "若同轮任一必需探针未 PASS，则不能判定恢复（FAIL 重新审批，UNKNOWN 收尾）。",
                "若专家会诊给出与诊断不一致的共识根因，审批人必须显式确认异议并写明理由。",
                "若出现与当前探针矛盾的新证据（如时间冲突的截图），先补查再判断。",
            ],
        }


def render_decision_card_markdown(card: dict) -> str:
    inc = card["incident"]
    lines = [
        f"# 可解释决策卡 · {inc['id']}",
        "",
        f"- 场景：{inc['scenario_key']}　模式：{inc['mode']}　状态：{inc['status']}",
        f"- 创建：{inc['created_at']}　结束：{inc.get('finished_at') or '未结束'}",
        "",
    ]
    group = card.get("alert_group")
    if group:
        lines += [
            "## 告警聚合",
            f"- 告警组 {group.get('id')}：{group.get('title')}；"
            f"{group.get('alert_count')} 条原始告警压缩为 1 组；"
            f"级别 {group.get('severity')}。",
            "",
        ]
    diag = card.get("diagnosis") or {}
    lines += [
        "## 根因与证据引用",
        f"- 根因：{diag.get('root_cause', '未形成诊断')}",
        f"- 摘要：{diag.get('summary', '—')}",
        f"- 置信度：{diag.get('confidence', '—')}；"
        f"证据充分：{diag.get('evidence_sufficient', '—')}",
        f"- 引用证据 ID：{', '.join(diag.get('evidence_ids') or []) or '—'}",
        "",
    ]
    council = card.get("council")
    if council and council.get("opinions"):
        lines += [
            "## 专家会诊",
            f"- 会话：{council.get('id')}；"
            f"provider：{council.get('provider')}；verdict：{council.get('verdict')}",
            f"- 总指挥：{(council.get('synthesis') or {}).get('summary', '—')}",
        ]
        for op in council["opinions"]:
            lines.append(
                f"- {op.get('role')}：{op.get('root_cause')}"
                f"（置信度 {op.get('confidence')}）— {op.get('summary')}"
            )
        lines.append("")
    plan = card.get("plan") or {}
    lines += [
        "## 处置计划",
        f"- 动作：{plan.get('action_id', '—')}；目标：{plan.get('target', '—')}；"
        f"风险：{plan.get('risk', '—')}",
        f"- 预期检查：{', '.join(plan.get('expected_checks') or []) or '—'}",
        f"- 理由：{plan.get('reason', '—')}",
        "",
    ]
    lines += ["## 审批记录"]
    for a in card.get("approvals") or []:
        extra = "；确认会诊异议" if a.get("acknowledge_dissent") else ""
        lines.append(
            f"- {a.get('created_at')} {a.get('decision')} plan={a.get('plan_id')}："
            f"{a.get('comment') or '无意见'}{extra}"
        )
    if not card.get("approvals"):
        lines.append("- 尚无审批")
    lines += ["", "## 复测判决", f"- 终判：{card.get('verdict') or '未复测'}"]
    verification = card.get("verification") or {}
    for i, sample in enumerate(verification.get("samples") or []):
        names = [f"{p.get('name')}={p.get('verdict')}" for p in sample if isinstance(p, dict)]
        lines.append(f"- 采样 {i + 1}：{', '.join(names) or '—'}")
    lines += ["", "## 残余风险", *[f"- {r}" for r in card.get("residual_risks", [])]]
    lines += [
        "",
        "## 什么证据会改变结论",
        *[f"- {r}" for r in card.get("what_would_change_mind", [])],
    ]
    return "\n".join(lines) + "\n"


__all__ = ["DecisionCardService", "render_decision_card_markdown"]
