"""专家会诊室、决策卡、异议门禁与盲诊 M 臂。"""

import time

from app.repositories.store import CouncilSession
from app.schemas.domain import CouncilOpinion
from conftest import sil_drive_terminal, sil_inject_wait
from sqlalchemy import delete


def _start_council(client, incident_id, key="council-test-0001"):
    response = client.post(
        f"/api/incidents/{incident_id}/council", headers={"Idempotency-Key": key}
    )
    return response


def test_council_convenes_on_frozen_evidence_with_citations(sil_app):
    client, _factory, _settings = sil_app
    incident_id = sil_inject_wait(client)
    before = client.get(f"/api/incidents/{incident_id}").json()
    evidence_ids = {r["payload"]["id"] for r in before["records"] if r["kind"] == "evidence"}

    response = _start_council(client, incident_id)
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "RUNNING"
    session_id = body["session_id"]

    for _ in range(200):
        sessions = client.get(f"/api/incidents/{incident_id}/council").json()
        if sessions and sessions[0]["status"] in {"COMPLETED", "PARTIAL", "FAILED"}:
            break
        time.sleep(0.02)
    session = sessions[0]
    assert session["id"] == session_id
    assert session["status"] == "COMPLETED", session
    assert session["provider"] == "sil-rule-baseline"
    assert session["verdict"] == "agree"
    assert len(session["opinions"]) == 5
    assert {o["role"] for o in session["opinions"]} == {
        "database_specialist",
        "cache_specialist",
        "gateway_specialist",
        "evidence_auditor",
        "red_team",
    }
    for opinion in session["opinions"]:
        assert len(opinion["evidence_ids"]) >= 2
        assert set(opinion["evidence_ids"]) <= evidence_ids
        assert set(opinion["decisive_evidence_ids"]) <= set(opinion["evidence_ids"])
    synthesis = session["synthesis"]
    assert synthesis["verdict"] == "agree"
    assert synthesis["consensus_root_cause"] == before["detail"]["diagnosis"]["root_cause"]
    assert set(synthesis["evidence_ids"]) <= evidence_ids
    assert session["model_calls"] == 6  # 5 专科/红队 + 1 总指挥；SIL 规则基线也计数

    detail = client.get(f"/api/council/{session_id}").json()
    assert detail["opinions"] == session["opinions"]

    # 再次相同幂等键不新开会话
    replay = _start_council(client, incident_id)
    assert replay.status_code == 202
    assert replay.json().get("reused") is True
    assert len(client.get(f"/api/incidents/{incident_id}/council").json()) == 1

    # 决策卡包含诊断、证据、会诊、计划与门禁说明
    card = client.get(f"/api/incidents/{incident_id}/decision-card").json()
    assert card["incident"]["id"] == incident_id
    assert card["diagnosis"]["root_cause"] == before["detail"]["diagnosis"]["root_cause"]
    assert card["council"]["verdict"] == "agree"
    assert card["plan"]["action_id"] == before["detail"]["plan"]["action_id"]
    assert card["what_would_change_mind"]
    md = client.get(f"/api/incidents/{incident_id}/decision-card.md")
    assert md.status_code == 200
    assert md.text.startswith("# 可解释决策卡")
    assert "专家会诊" in md.text

    # 同意 verdict 不要求确认异议，正常批准可走通
    gate = client.get(f"/api/incidents/{incident_id}/dissent").json()
    assert gate["required"] is False
    final = sil_drive_terminal(client, incident_id)
    assert final["status"] == "RESOLVED"


def test_council_state_guard_and_citation_validation(sil_app):
    client, _factory, settings = sil_app
    # 刚注入尚未诊断 → 409
    inj = client.post(
        "/api/scenarios/MYSQL_DOWN/inject",
        json={"confirm": True},
        headers={"Idempotency-Key": "council-state-inject-0001"},
    )
    assert inj.status_code == 201
    incident_id = inj.json()["incident_id"]
    early = client.post(
        f"/api/incidents/{incident_id}/council",
        headers={"Idempotency-Key": "council-state-early-0001"},
    )
    assert early.status_code == 409
    assert early.json()["error"]["code"] == "COUNCIL_STATE"

    from app.services.council import CouncilService

    service = CouncilService(settings, client.app.state.platform.store, provider=None)
    bad = CouncilOpinion(
        role="database_specialist",
        root_cause="MYSQL_SERVICE_STOPPED",
        confidence=0.5,
        summary="引用不存在的证据",
        evidence_ids=["ev_fake_1", "ev_fake_2"],
        decisive_evidence_ids=["ev_fake_1"],
    )
    assert service._validate_opinion(bad, {"ev_real_1", "ev_real_2"}, ["ev_real_1"]) is not None
    good = CouncilOpinion(
        role="database_specialist",
        root_cause="MYSQL_SERVICE_STOPPED",
        confidence=0.8,
        summary="引用真实证据",
        evidence_ids=["ev_real_1", "ev_real_2"],
        decisive_evidence_ids=["ev_real_1"],
    )
    assert service._validate_opinion(good, {"ev_real_1", "ev_real_2"}, ["ev_real_1"]) is None
    # 少于两条引用 → 不通过
    thin = good.model_copy(update={"evidence_ids": ["ev_real_1"], "decisive_evidence_ids": []})
    assert service._validate_opinion(thin, {"ev_real_1", "ev_real_2"}, ["ev_real_1"]) is not None


def _insert_dissenting_session(client, incident_id: str, evidence_ids: list[str]) -> None:
    store = client.app.state.platform.store
    with store.session() as session, session.begin():
        session.execute(delete(CouncilSession).where(CouncilSession.incident_id == incident_id))
        session.add(
            CouncilSession(
                id="council_fake_dissent",
                incident_id=incident_id,
                snapshot_hash="fake-hash",
                snapshot_json={},
                status="COMPLETED",
                provider="test-provider",
                model="test-model",
                roles_json=[{"role": "commander", "status": "OK"}],
                opinions_json=[],
                synthesis_json={
                    "verdict": "disagree",
                    "consensus_root_cause": "REDIS_SERVICE_STOPPED",
                    "summary": "测试：共识根因与诊断不一致",
                    "dissent_roles": ["red_team"],
                    "evidence_gaps": [],
                    "evidence_ids": evidence_ids,
                },
                verdict="disagree",
                model_calls=1,
                latency_ms=1,
                token_usage_json=None,
                created_at="9999-01-01T00:00:00+00:00",
                finished_at="9999-01-01T00:00:01+00:00",
            )
        )


def test_disagree_verdict_requires_explicit_dissent_acknowledgement(sil_app):
    client, _factory, _settings = sil_app
    incident_id = sil_inject_wait(client)
    item = client.get(f"/api/incidents/{incident_id}").json()
    plan_id = item["detail"]["plan_id"]
    evidence_ids = item["detail"]["diagnosis"]["evidence_ids"]
    _insert_dissenting_session(client, incident_id, evidence_ids)

    gate = client.get(f"/api/incidents/{incident_id}/dissent").json()
    assert gate["required"] is True
    assert gate["consensus_root_cause"] == "REDIS_SERVICE_STOPPED"
    assert gate["diagnosis_root_cause"] == "MYSQL_SERVICE_STOPPED"

    def attempt(body, key):
        return client.post(
            f"/api/incidents/{incident_id}/approval",
            json=body,
            headers={"Idempotency-Key": key},
        )

    # 1) 不确认异议 → 409；2) 勾了但没写意见 → 409
    blocked = attempt(
        {"plan_id": plan_id, "decision": "approve", "comment": "同意"}, "dissent-gate-block-0001"
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "COUNCIL_DISSENT_UNACKNOWLEDGED"
    blocked2 = attempt(
        {"plan_id": plan_id, "decision": "approve", "comment": "", "acknowledge_dissent": True},
        "dissent-gate-block-0002",
    )
    assert blocked2.status_code == 409
    assert blocked2.json()["error"]["code"] == "COUNCIL_DISSENT_UNACKNOWLEDGED"
    # 未产生审批记录
    records = client.get(f"/api/incidents/{incident_id}").json()["records"]
    assert not any(r["kind"] == "approval" for r in records)

    # 3) 明确确认 + 非空理由 → 202，且审批记录保留 acknowledge_dissent
    accepted = attempt(
        {
            "plan_id": plan_id,
            "decision": "approve",
            "comment": "已知悉会诊异议，按当前诊断继续并留观",
            "acknowledge_dissent": True,
        },
        "dissent-gate-accept-0001",
    )
    assert accepted.status_code == 202, accepted.text
    final = sil_drive_terminal(client, incident_id)
    assert final["status"] == "RESOLVED"
    approvals = [r for r in final["records"] if r["kind"] == "approval"]
    assert approvals and approvals[-1]["payload"]["acknowledge_dissent"] is True
    assert "异议" in approvals[-1]["payload"]["comment"]


def test_m_arm_blind_council_through_evaluation_api(sil_app):
    client, _factory, _settings = sil_app
    response = client.post(
        "/api/evaluation/runs",
        json={"scenario": "MYSQL_DOWN", "arms": ["A", "M"], "cohort": "standard", "confirm": True},
        headers={"Idempotency-Key": "council-m-arm-eval-0001"},
    )
    assert response.status_code == 202, response.text
    rows = []
    for _ in range(400):
        payload = client.get("/api/evaluation/runs", params={"view": "evaluation", "limit": 20})
        assert payload.status_code == 200, payload.text
        rows = payload.json()
        if any(r["arm"] == "M" for r in rows) and any(r["arm"] == "A" for r in rows):
            break
        time.sleep(0.05)
    m_row = next(r for r in rows if r["arm"] == "M")
    a_row = next(r for r in rows if r["arm"] == "A")
    assert m_row["status"] == "COMPLETED"
    assert m_row["root_cause"] == "MYSQL_SERVICE_STOPPED"
    assert m_row["evidence_sufficient"] is True
    assert m_row["model_calls"] == 6
    assert a_row["root_cause"] == m_row["root_cause"]
    assert m_row["snapshot_hash"] == a_row["snapshot_hash"]  # 同一份冻结快照对照
    # M 臂评测不创建普通工单
    assert client.get("/api/incidents").json() == []
