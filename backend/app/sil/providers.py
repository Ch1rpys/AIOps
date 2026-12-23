"""SIL 演示的本地规则基线：诊断、复核与规划均为确定性规则，不调用大模型。

它只用于「没有 Docker / 没有模型密钥」时的比赛兜底演示，输出的工单在库里是 mode=SIL，
页面上也会显示 SIL 横幅。REAL 模式仍然走 HolmesGPT + 独立 Planner，不受这里的规则影响。
"""

from __future__ import annotations

from app.config import CHECK_IDS, SERVICES, DomainError
from app.integrations.models import ModelTrace
from app.schemas.domain import (
    Diagnosis,
    DomainReview,
    Evidence,
    Plan,
    Probe,
    Scenario,
    Verdict,
    required_evidence_ids,
)

REQUIRED_BY_SERVICE = {
    "demo-mysql": {"mysql_select_1", "app_db_check"},
    "demo-redis": {"redis_roundtrip", "app_cache_check"},
    "demo-app": {"nginx_hello"},
    "demo-nginx": {"nginx_hello"},
}


def _parse(evidence_items) -> tuple[dict, list[Probe], list[Evidence]]:
    evidence = [
        item if isinstance(item, Evidence) else Evidence.model_validate(item)
        for item in (evidence_items or [])
    ]
    states = [item.raw for item in evidence if item.kind == "container_state"]
    probes = [Probe.model_validate(item.raw) for item in evidence if item.kind == "probe"]
    return (states[-1] if states else {}), probes, evidence


def _probe_map(probes: list[Probe]) -> dict[str, Probe]:
    return {probe.name: probe for probe in probes}


def infer_root_cause(snapshot: dict, probes: list[Probe]) -> tuple[str, str, bool]:
    """只依据观测推断根因，返回 (root_cause, summary, evidence_sufficient)。"""
    by_name = _probe_map(probes)
    failing = {name for name, probe in by_name.items() if probe.verdict == Verdict.FAIL}
    if not snapshot or not probes:
        return "INSUFFICIENT_EVIDENCE", "证据不足：缺少容器状态或探针观测。", False
    if any(probe.verdict == Verdict.UNKNOWN for probe in probes):
        return "INSUFFICIENT_EVIDENCE", "证据不足：存在未知状态的探针。", False

    def state(service: str) -> str:
        return snapshot.get(service, {}).get("state", "missing")

    mysql_down = state("demo-mysql") != "running" and REQUIRED_BY_SERVICE["demo-mysql"] <= failing
    redis_down = state("demo-redis") != "running" and REQUIRED_BY_SERVICE["demo-redis"] <= failing
    app_down = state("demo-app") != "running" and "nginx_hello" in failing

    if mysql_down and redis_down:
        return (
            "MYSQL_SERVICE_STOPPED",
            "SIL 规则基线：demo-mysql 与 demo-redis 均退出，先处理数据库服务停止（缓存故障仍在）。",
            True,
        )
    if mysql_down:
        return (
            "MYSQL_SERVICE_STOPPED",
            "SIL 规则基线：demo-mysql 退出，MySQL 与数据库探针失败。",
            True,
        )
    if redis_down:
        return (
            "REDIS_SERVICE_STOPPED",
            "SIL 规则基线：demo-redis 退出，Redis 与缓存探针失败。",
            True,
        )
    if app_down:
        return "UPSTREAM_APP_STOPPED", "SIL 规则基线：demo-app 退出，Nginx 代理返回 502。", True

    nginx = by_name.get("nginx_hello")
    all_running = all(state(service) == "running" for service in SERVICES)
    if all_running and nginx is not None and nginx.verdict == Verdict.FAIL:
        code = nginx.observed.get("status_code")
        if code == 502:
            return (
                "NGINX_UPSTREAM_MISCONFIGURED",
                "SIL 规则基线：四服务运行，Nginx 502 来自上游配置。",
                True,
            )
        if code == 500:
            return "OTHER", "SIL 规则基线：四服务运行，应用固定返回 500，不对应可执行根因。", True
    if not failing:
        return "OTHER", "SIL 规则基线：未观察到失败探针。", True
    return "OTHER", "SIL 规则基线：存在未归类的失败探针。", True


def _build_diagnosis(context: dict) -> Diagnosis:
    snapshot, probes, evidence = _parse(context.get("evidence"))
    root_cause, summary, sufficient = infer_root_cause(snapshot, probes)
    ids = required_evidence_ids(evidence)
    if not ids:
        ids = [item.id for item in evidence[:1]]
    if not ids:
        raise DomainError("INSUFFICIENT_EVIDENCE", "SIL 规则基线没有收到证据", 409)
    failing = [probe.name for probe in probes if probe.verdict == Verdict.FAIL]
    affected = []
    for service in SERVICES:
        state = snapshot.get(service, {}).get("state")
        if state != "running" and state is not None:
            affected.append(service)
    if "nginx_hello" in failing and not affected:
        affected.append("demo-nginx")
    return Diagnosis(
        root_cause=root_cause,
        summary=summary,
        evidence_ids=ids,
        confidence=0.95 if sufficient else 0.3,
        evidence_sufficient=sufficient,
        affected_services=affected,
        failing_check_ids=failing,
    )


class RuleBaselineDiagnosis:
    """确定性诊断/复核提供者：接口与 HolmesDiagnosisProvider 对齐，供 SIL 专用。"""

    name = "sil-rule-baseline"

    def ensure_capabilities(self) -> None:
        return None

    def diagnose(self, context: dict, trace: ModelTrace | None = None) -> Diagnosis:
        result = _build_diagnosis(context)
        if trace is not None:
            trace.raw = {"analysis": result.model_dump_json(), "provider": self.name}
            trace.latency_ms = 0
            trace.usage = None
        return result

    def diagnose_domain(
        self,
        context: dict,
        required_ids: list[str] | None = None,
        timeout: int | None = None,
        trace: ModelTrace | None = None,
        verify_capabilities: bool = True,
    ) -> Diagnosis:
        del required_ids, timeout, verify_capabilities
        return self.diagnose(context, trace)

    def review_domain(
        self,
        context: dict,
        required_ids: list[str] | None = None,
        timeout: int | None = None,
        trace: ModelTrace | None = None,
        verify_capabilities: bool = True,
    ) -> DomainReview:
        del required_ids, timeout, verify_capabilities
        previous = (context or {}).get("previous_diagnosis") or {}
        own = _build_diagnosis(context)
        previous_root = previous.get("root_cause")
        verdict = "agree" if previous_root == own.root_cause else "disagree"
        reason = (
            "SIL 规则基线复核：同一份证据得出相同根因。"
            if verdict == "agree"
            else "SIL 规则基线复核：按同一份证据重新推断，根因与第一次结论不一致。"
        )
        review = DomainReview(
            verdict=verdict,
            root_cause=own.root_cause,
            reason=reason,
            evidence_ids=own.evidence_ids,
            evidence_sufficient=own.evidence_sufficient,
        )
        if trace is not None:
            trace.raw = {"analysis": review.model_dump_json(), "provider": self.name}
            trace.latency_ms = 0
            trace.usage = None
        return review


class RuleBaselinePlanner:
    """确定性规划：只根据证据挑一条白名单动作，绝不生成命令。"""

    name = "sil-rule-baseline"

    def plan(self, context: dict) -> Plan:
        snapshot, probes, _ = _parse(context.get("evidence"))
        by_name = _probe_map(probes)

        def state(service: str) -> str:
            return snapshot.get(service, {}).get("state", "running")

        def is_failing(name: str) -> bool:
            probe = by_name.get(name)
            return probe is not None and probe.verdict != Verdict.PASS

        if state("demo-mysql") != "running" and (
            is_failing("mysql_select_1") or is_failing("app_db_check") or not probes
        ):
            return Plan(
                action_id="START_DEMO_MYSQL",
                target="demo-mysql",
                reason="SIL 规则基线：先恢复已退出的 MySQL，再由独立探针复测。",
                risk="LOW",
                expected_checks=["mysql_select_1", "app_db_check"],
            )
        if state("demo-redis") != "running" and (
            is_failing("redis_roundtrip") or is_failing("app_cache_check") or not probes
        ):
            return Plan(
                action_id="START_DEMO_REDIS",
                target="demo-redis",
                reason="SIL 规则基线：先恢复已退出的 Redis，再由独立探针复测。",
                risk="LOW",
                expected_checks=["redis_roundtrip", "app_cache_check"],
            )
        if state("demo-app") != "running" and (is_failing("nginx_hello") or not probes):
            return Plan(
                action_id="START_DEMO_APP",
                target="demo-app",
                reason="SIL 规则基线：恢复已退出的应用，解除 Nginx 502。",
                risk="LOW",
                expected_checks=["nginx_hello"],
            )
        nginx = by_name.get("nginx_hello")
        if nginx is not None and nginx.verdict == Verdict.FAIL:
            code = nginx.observed.get("status_code")
            if code == 502:
                return Plan(
                    action_id="RESTORE_NGINX_UPSTREAM",
                    target="demo-nginx",
                    reason="SIL 规则基线：四服务运行但代理 502，恢复 Nginx 上游配置。",
                    risk="LOW",
                    expected_checks=["nginx_hello"],
                )
            if code == 500:
                return Plan(
                    action_id="RESTORE_APP_MODE",
                    target="demo-app",
                    reason="SIL 规则基线：应用固定返回 500，恢复应用模式。",
                    risk="LOW",
                    expected_checks=["nginx_hello"],
                )
        # 没有可识别的故障时回到白名单的 NO_ACTION；复测会如实给出非 PASS。
        return Plan(
            action_id="NO_ACTION",
            target="none",
            reason="SIL 规则基线：没有可识别的可恢复故障，不执行进一步操作。",
            risk="LOW",
            expected_checks=list(CHECK_IDS[:1]) or ["mysql_select_1"],
        )


__all__ = [
    "RuleBaselineDiagnosis",
    "RuleBaselinePlanner",
    "Scenario",
    "infer_root_cause",
]


# ---- 2.0 专家会诊（SIL 规则基线，不调用大模型）--------------------------------
COUNCIL_SPECIALIST_ROLES = (
    "database_specialist",
    "cache_specialist",
    "gateway_specialist",
    "evidence_auditor",
    "red_team",
)


class RuleBaselineCouncil:
    """SIL 的确定性“专家会诊”：每个角色得到同一份证据，输出带引用意见。

    它绝不冒充大模型：会话 provider/model 永远写 sil-rule-baseline，页面上也标 SIL。
    """

    name = "sil-rule-baseline"
    model = "sil-rule-baseline"

    @staticmethod
    def configured() -> bool:
        return True

    def run_role(self, role: str, context: dict, trace=None):
        from app.schemas.domain import CouncilOpinion

        snapshot, probes, evidence = _parse(context.get("evidence"))
        root_cause, _summary, sufficient = infer_root_cause(snapshot, probes)
        ids = required_evidence_ids(evidence)
        if not ids:
            ids = [item.id for item in evidence[:1]]
        if role == "red_team":
            alternative = (
                "最强反方：若存在另一个独立故障，当前证据不足以锁定唯一根因；"
                "需要额外采证排除。按现有探针与容器状态，规则基线仍给出同一根因。"
            )
        elif role == "evidence_auditor":
            alternative = (
                "证据审计：必需证据已覆盖；缺失或未知的探针会直接转为 INSUFFICIENT_EVIDENCE。"
            )
        else:
            alternative = "未发现能与当前证据竞争的替代根因。"
        opinion = CouncilOpinion(
            role=role,
            root_cause=root_cause,
            confidence=0.9 if sufficient else 0.3,
            summary=f"SIL 规则基线（{role}）：依据同一份证据得出 {root_cause}。",
            evidence_ids=ids,
            decisive_evidence_ids=ids[:3],
            alternative_explanation=alternative,
        )
        if trace is not None:
            trace.raw = {"analysis": opinion.model_dump_json(), "provider": self.name}
            trace.latency_ms = 0
            trace.usage = None
        return opinion

    def synthesize(self, context: dict, opinions: list[dict], trace=None):
        from app.schemas.domain import CouncilSynthesis

        snapshot, probes, evidence = _parse(context.get("evidence"))
        root_cause, _summary, _sufficient = infer_root_cause(snapshot, probes)
        ids = required_evidence_ids(evidence) or [item.id for item in evidence[:1]]
        prior = (context.get("prior_diagnosis") or {}).get("root_cause")
        verdict = "agree" if not prior or prior == root_cause else "disagree"
        dissent = []
        if verdict == "disagree":
            dissent = ["red_team"]
        synthesis = CouncilSynthesis(
            verdict=verdict,
            consensus_root_cause=root_cause,
            summary=(
                f"SIL 规则基线总指挥：{len(opinions)} 份专家意见合成根因为 {root_cause}"
                + (
                    "，与初步诊断一致。"
                    if verdict == "agree"
                    else "，与初步诊断不一致，需审批人明确确认异议。"
                )
            ),
            dissent_roles=dissent,
            evidence_gaps=[] if ids else ["缺少必需证据"],
            evidence_ids=ids,
        )
        if trace is not None:
            trace.raw = {"analysis": synthesis.model_dump_json(), "provider": self.name}
            trace.latency_ms = 0
            trace.usage = None
        return synthesis


__all__ = __all__ + ["COUNCIL_SPECIALIST_ROLES", "RuleBaselineCouncil"]
