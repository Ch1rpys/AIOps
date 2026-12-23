"""把 2.0 扩展服务装进 app.state，并给现有 Platform/Workflow 接上钩子。

REAL 用 OpenAI-compatible 会诊/复盘适配器；SIL 用确定性规则基线；
TEST/MOCK 不播种、不启动演练线程、不接知识证据，保持旧测试行为一致。
"""

from __future__ import annotations

import logging

from app.integrations.council import CouncilNotConfigured, OpenAICouncilProvider
from app.integrations.postmortem import OpenAIPostmortemAssistant
from app.services.alerts import AlertService
from app.services.council import CouncilService
from app.services.decision_card import DecisionCardService
from app.services.drills import DrillService
from app.services.knowledge import KnowledgeService
from app.services.oncall import OncallService
from app.services.passport import PassportService
from app.services.postmortem import PostmortemService
from app.services.seeding import seed_all
from app.sil.providers import RuleBaselineCouncil

logger = logging.getLogger("aiops.wiring")


def install_extensions(app, service, evaluation_service) -> None:
    settings, store = service.settings, service.store
    mode = getattr(service, "mode", "REAL")
    is_sil = mode == "SIL"
    is_mock = mode == "TEST/MOCK"

    seeded = {}
    if not is_mock:
        try:
            seeded = seed_all(store)
        except Exception as error:  # pragma: no cover - 种子失败不阻断旧闭环
            logger.error("seed_extensions_failed type=%s", type(error).__name__)

    knowledge = KnowledgeService(settings, store)
    if not is_mock:
        try:
            knowledge.reindex()
        except Exception:
            pass
    oncall = OncallService(settings, store)
    alerts = AlertService(settings, store, oncall=oncall, platform=service)

    if is_sil:
        council_provider = RuleBaselineCouncil()
    elif is_mock:
        council_provider = CouncilNotConfigured()
    else:
        try:
            candidate = OpenAICouncilProvider(settings, service.client)
            council_provider = candidate if candidate.configured() else CouncilNotConfigured()
        except Exception:
            council_provider = CouncilNotConfigured()
    council = CouncilService(settings, store, council_provider)

    assistant = None
    if not is_sil and not is_mock:
        assistant = OpenAIPostmortemAssistant(settings, service.client)
    postmortem = PostmortemService(
        settings,
        store,
        knowledge,
        assistant=assistant,
        alerts=alerts,
        council=council,
        oncall=oncall,
    )
    decision = DecisionCardService(store, council=council, alerts=alerts, oncall=oncall)
    passports = PassportService(
        settings, store, council=council, postmortem=postmortem, alerts=alerts, oncall=oncall
    )
    drills = DrillService(settings, store, service, alerts=alerts)

    app.state.knowledge = knowledge
    app.state.oncall = oncall
    app.state.alerts = alerts
    app.state.council = council
    app.state.postmortem = postmortem
    app.state.decision_card = decision
    app.state.passports = passports
    app.state.drills = drills
    app.state.seeded = seeded

    # 所有新建工单自动派给一线值班（没有班次时不伪造；TEST/MOCK 跳过，旧测试不变）。
    if not is_mock:
        service.incident_created_hook = oncall.assign_on_create

    # 工作台（REAL/SIL）的诊断采证可以附带知识证据；盲诊/评测不接。
    if not is_mock:
        try:
            service.evidence.knowledge = knowledge
            service.workflow.knowledge = knowledge
        except Exception:
            pass
        try:
            evaluation_service.council_service = council
        except Exception:
            pass
        drills.start()


__all__ = ["install_extensions"]
