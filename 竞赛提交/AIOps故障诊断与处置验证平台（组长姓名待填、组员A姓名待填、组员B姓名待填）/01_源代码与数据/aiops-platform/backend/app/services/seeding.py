"""2.0 扩展的确定性种子：告警规则、值班席位、知识库初始文档、演练模板。

只在对应表为空时写入；不写任何审计记录，不影响旧工作的数据与既有测试断言。
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.config import ROOT
from app.repositories.store import (
    AlertRule,
    DrillTemplate,
    KnowledgeDoc,
    OncallShift,
    Store,
)
from app.schemas.domain import Scenario, now

NOISE_RULES = (
    ("rule_noise_cpu", "CPU 使用率瞬时抖动", "cpu_pct", 85.0, "P3", "demo-app"),
    ("rule_noise_deploy", "发布窗口内实例重启", "restart_count", 2.0, "P3", "demo-nginx"),
)


def _iso_shift(hours: float) -> str:
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat()


def seed_alert_rules(store: Store) -> int:
    with store.session() as session, session.begin():
        if session.scalar(select(func.count()).select_from(AlertRule)):
            return 0
        rows = []
        for scenario in Scenario:
            key = scenario.value.lower()
            target = {
                "MYSQL_DOWN": "demo-mysql",
                "REDIS_DOWN": "demo-redis",
                "NGINX_502": "demo-app",
                "NGINX_UPSTREAM": "demo-nginx",
                "APP_HTTP_500": "demo-app",
                "DUAL_MYSQL_REDIS": "demo-mysql",
            }[scenario.value]
            rows.append(
                AlertRule(
                    id=f"rule_{key}_probe",
                    name=f"{scenario.value} 探针异常",
                    source="probe",
                    service=target,
                    signal="probe_fail",
                    threshold=1.0,
                    window_s=30,
                    severity="P1",
                    suggested_scene=scenario.value,
                    enabled=1,
                    config_json={"note": "强信号规则；聚合后可转工单"},
                )
            )
            rows.append(
                AlertRule(
                    id=f"rule_{key}_log",
                    name=f"{scenario.value} 日志/延迟异常",
                    source="log"
                    if scenario.value not in {"APP_HTTP_500", "DUAL_MYSQL_REDIS"}
                    else "apm",
                    service="demo-app" if target != "demo-app" else "demo-nginx",
                    signal="error_burst",
                    threshold=5.0,
                    window_s=60,
                    severity="P2",
                    suggested_scene=scenario.value,
                    enabled=1,
                    config_json={"note": "辅助信号，单独不足以确故障"},
                )
            )
        for rule_id, name, signal, threshold, severity, service in NOISE_RULES:
            rows.append(
                AlertRule(
                    id=rule_id,
                    name=name,
                    source="noise",
                    service=service,
                    signal=signal,
                    threshold=threshold,
                    window_s=60,
                    severity=severity,
                    suggested_scene=None,
                    enabled=1,
                    config_json={"note": "噪声规则：不自动成单"},
                )
            )
        session.add_all(rows)
        return len(rows)


def seed_oncall_shifts(store: Store) -> int:
    with store.session() as session, session.begin():
        if session.scalar(select(func.count()).select_from(OncallShift)):
            return 0
        starts, ends = _iso_shift(-1), _iso_shift(23)
        rows = [
            OncallShift(
                id="shift_primary",
                role="primary",
                display_name="一线值班员",
                starts_at=starts,
                ends_at=ends,
            ),
            OncallShift(
                id="shift_secondary",
                role="secondary",
                display_name="二线值班员",
                starts_at=starts,
                ends_at=ends,
            ),
            OncallShift(
                id="shift_approver",
                role="approver",
                display_name="值班负责人",
                starts_at=starts,
                ends_at=ends,
            ),
            OncallShift(
                id="shift_commander",
                role="commander",
                display_name="值班长",
                starts_at=starts,
                ends_at=ends,
            ),
        ]
        session.add_all(rows)
        return len(rows)


def _seed_doc(
    store: Store,
    *,
    slug: str,
    kind: str,
    title: str,
    content: str,
    scope: str,
    tags: list[str],
    source_ref: str,
) -> KnowledgeDoc:
    stamp = now()
    return KnowledgeDoc(
        id=f"kdoc_{hashlib.sha1(slug.encode()).hexdigest()[:12]}",
        slug=slug,
        kind=kind,
        title=title,
        content=content,
        version=1,
        status="ACTIVE",
        scope=scope,
        tags_json=tags,
        source_ref=source_ref,
        sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        created_at=stamp,
        updated_at=stamp,
    )


def seed_knowledge_docs(store: Store) -> int:
    with store.session() as session, session.begin():
        if session.scalar(select(func.count()).select_from(KnowledgeDoc)):
            return 0
        rows: list[KnowledgeDoc] = []
        runbooks = ROOT / "knowledge" / "runbooks"
        if runbooks.is_dir():
            for path in sorted(runbooks.glob("*.md")):
                content = path.read_text(encoding="utf-8")
                stem = path.stem
                first = next(
                    (line.strip("# ").strip() for line in content.splitlines() if line.strip()),
                    f"Runbook · {stem}",
                )
                rows.append(
                    _seed_doc(
                        store,
                        slug=f"runbook:{stem}",
                        kind="runbook",
                        title=first[:120],
                        content=content,
                        scope="general" if stem == "general" else "workbench",
                        tags=[stem] if stem != "general" else ["general"],
                        source_ref=str(path.relative_to(ROOT)),
                    )
                )
        topology = ROOT / "knowledge" / "topology.yaml"
        if topology.is_file():
            content = topology.read_text(encoding="utf-8")
            rows.append(
                _seed_doc(
                    store,
                    slug="topology:overview",
                    kind="policy",
                    title="业务拓扑与配置依赖（摘要）",
                    content=content,
                    scope="workbench",
                    tags=["topology"],
                    source_ref=str(topology.relative_to(ROOT)),
                )
            )
        # 固定一篇入职手册，保证知识库永远有可检索内容（SIL 演示也稳定）。
        handbook = (
            "# 值班处置手册\n\n"
            "1. 先核对四个服务的容器状态与全部必需探针，再决定下一步。\n"
            "2. 诊断必须引用真实 evidence ID；证据不足就补采，不猜。\n"
            "3. 任何恢复动作都必须在白名单目录内，并由人对当前 plan_id 批准。\n"
            "4. 恢复由同轮必需探针全 PASS 判定；FAIL 重新审批，UNKNOWN 直接收尾。\n"
            "5. 终态后做复盘：时间线、根因、贡献因素、行动项、Runbook 改进建议。\n"
        )
        rows.append(
            _seed_doc(
                store,
                slug="handbook:duty",
                kind="policy",
                title="值班处置手册",
                content=handbook,
                scope="general",
                tags=["handbook", "duty"],
                source_ref="competition 2.0 seed",
            )
        )
        session.add_all(rows)
        return len(rows)


def _builtin_templates() -> list[DrillTemplate]:
    stamp = now()
    return [
        DrillTemplate(
            id="tpl_double_relay",
            name="双故障接力（SIL 推荐）",
            description=(
                "先 Redis 停止并复测恢复，再 MySQL 停止，检验两轮独立闭环。每轮都要人工批准。"
            ),
            steps_json=[
                {"kind": "inject", "scenario": "REDIS_DOWN", "note": "第一棒：缓存停止"},
                {"kind": "wait_terminal", "timeout_s": 600},
                {"kind": "delay", "seconds": 3},
                {"kind": "inject", "scenario": "MYSQL_DOWN", "note": "第二棒：数据库停止"},
                {"kind": "wait_terminal", "timeout_s": 600},
            ],
            builtin=1,
            created_at=stamp,
        ),
        DrillTemplate(
            id="tpl_alert_storm",
            name="告警风暴接力（SIL 推荐）",
            description="120 条多源合成告警 → 聚合降噪 → 自动生成工单 → 诊断 → 人工批准 → 复测。",
            steps_json=[
                {
                    "kind": "alert_burst",
                    "pattern": "mysql_burst",
                    "count": 120,
                    "note": "告警风暴：合成告警，非真实监控",
                },
                {"kind": "wait_terminal", "timeout_s": 600},
            ],
            builtin=1,
            created_at=stamp,
        ),
    ]


def seed_drill_templates(store: Store) -> int:
    with store.session() as session, session.begin():
        if session.scalar(select(func.count()).select_from(DrillTemplate)):
            return 0
        rows = _builtin_templates()
        session.add_all(rows)
        return len(rows)


def seed_all(store: Store) -> dict[str, int]:
    """调用方按需捕获异常；此处只做幂等播种。"""
    return {
        "alert_rules": seed_alert_rules(store),
        "oncall": seed_oncall_shifts(store),
        "knowledge_docs": seed_knowledge_docs(store),
        "drill_templates": seed_drill_templates(store),
    }


__all__ = [
    "seed_all",
    "seed_alert_rules",
    "seed_oncall_shifts",
    "seed_knowledge_docs",
    "seed_drill_templates",
]
