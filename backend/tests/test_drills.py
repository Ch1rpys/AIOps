"""GameDay 演练引擎：白名单步骤、等待人工批准、暂停/恢复/中止与透明记分牌。"""

import time

from app.repositories.store import DrillRun
from app.schemas.domain import now


def _drive_drill(client, run_id: str, timeout_s: float = 25):
    """只替人做“诊断/批准”动作；演练引擎自己永不自动批准。"""
    diagnosed: set[str] = set()
    approved: set[str] = set()
    deadline = time.time() + timeout_s
    run = None
    while time.time() < deadline:
        response = client.get(f"/api/drills/runs/{run_id}")
        assert response.status_code == 200, response.text
        run = response.json()
        li = run.get("latest_incident")
        if li:
            iid = li["id"]
            item = client.get(f"/api/incidents/{iid}").json()
            if item["status"] == "INJECTED" and iid not in diagnosed:
                diagnosed.add(iid)
                r = client.post(f"/api/incidents/{iid}/diagnose")
                assert r.status_code == 202, r.text
            if item["status"] == "WAITING_APPROVAL" and iid not in approved:
                approved.add(iid)
                plan_id = item["detail"]["plan_id"]
                r = client.post(
                    f"/api/incidents/{iid}/approval",
                    json={"plan_id": plan_id, "decision": "approve", "comment": "演练测试人工批准"},
                    headers={"Idempotency-Key": f"drill-test-approve-{iid}-{plan_id}"},
                )
                assert r.status_code == 202, r.text
        if run["status"] in {"COMPLETED", "ABORTED", "INTERRUPTED", "FAILED"}:
            return run
        time.sleep(0.05)
    raise AssertionError(f"drill {run_id} did not finish: {run and run.get('status')}")


def test_double_relay_drill_completes_two_rounds_with_human_approval(sil_app):
    client, _factory, _settings = sil_app
    templates = client.get("/api/drills/templates").json()
    assert {t["id"] for t in templates} >= {"tpl_double_relay", "tpl_alert_storm"}
    assert all(t["builtin"] for t in templates)
    created = client.post(
        "/api/drills/runs",
        json={"template_id": "tpl_double_relay"},
        headers={"Idempotency-Key": "drill-double-start-0001"},
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]
    run = _drive_drill(client, run_id)
    assert run["status"] == "COMPLETED", run
    assert run["current_step"] == len(run["steps"]) == 5
    assert len(run["incident_ids"]) == 2
    assert [p["scenario"] for p in run["score"]["per_incident"]] == ["REDIS_DOWN", "MYSQL_DOWN"]
    score = run["score"]
    assert score["total"] == 2 and score["resolved"] == 2 and score["pass_rate"] == 1.0
    assert score["total_rounds"] == 2
    assert score["avg_time_to_approval_s"] is not None
    assert score["avg_time_to_resolve_s"] is not None
    assert "透明记分牌" in score["note"]
    # 两个工单均为 SIL RESOLVED，且分别经历了审批（不是自动批准）
    for iid in run["incident_ids"]:
        item = client.get(f"/api/incidents/{iid}").json()
        assert item["status"] == "RESOLVED" and item["mode"] == "SIL"
        assert [r for r in item["records"] if r["kind"] == "approval"]
    report = client.get(f"/api/drills/runs/{run_id}/report.md")
    assert report.status_code == 200
    assert "混沌演练报告" in report.text and "记分牌（透明口径）" in report.text
    assert "MYSQL_DOWN" in report.text


def test_waiting_approval_pauses_and_never_auto_approves(sil_app):
    client, _factory, _settings = sil_app
    created = client.post(
        "/api/drills/runs",
        json={"template_id": "tpl_alert_storm"},
        headers={"Idempotency-Key": "drill-storm-start-0001"},
    )
    assert created.status_code == 201, created.text
    run_id = created.json()["id"]

    # 告警风暴自动成单后，演练应停在 WAITING_APPROVAL 等人；只能推进诊断（人触发）
    deadline = time.time() + 10
    run = None
    diagnosed = False
    while time.time() < deadline:
        run = client.get(f"/api/drills/runs/{run_id}").json()
        li = run.get("latest_incident")
        if li and not diagnosed:
            item = client.get(f"/api/incidents/{li['id']}").json()
            if item["status"] == "INJECTED":
                diagnosed = True
                client.post(f"/api/incidents/{li['id']}/diagnose")
        if run["status"] == "WAITING_APPROVAL":
            break
        time.sleep(0.05)
    assert run and run["status"] == "WAITING_APPROVAL", run
    incident_id = run["latest_incident"]["id"]
    item = client.get(f"/api/incidents/{incident_id}").json()
    assert item["status"] == "WAITING_APPROVAL"
    assert not [r for r in item["records"] if r["kind"] == "approval"]  # 引擎没有替人批准

    busy = client.post(
        "/api/drills/runs",
        json={"template_id": "tpl_double_relay"},
        headers={"Idempotency-Key": "drill-storm-busy-0001"},
    )
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "DRILL_BUSY"

    paused = client.post(
        f"/api/drills/runs/{run_id}/pause", headers={"Idempotency-Key": "drill-storm-pause-0001"}
    )
    assert paused.status_code == 200 and paused.json()["status"] == "PAUSED"
    time.sleep(0.3)
    assert client.get(f"/api/drills/runs/{run_id}").json()["status"] == "PAUSED"
    resumed = client.post(
        f"/api/drills/runs/{run_id}/resume", headers={"Idempotency-Key": "drill-storm-resume-0001"}
    )
    assert resumed.status_code == 200 and resumed.json()["status"] == "RUNNING"
    deadline = time.time() + 5
    while time.time() < deadline:
        if client.get(f"/api/drills/runs/{run_id}").json()["status"] == "WAITING_APPROVAL":
            break
        time.sleep(0.05)
    assert client.get(f"/api/drills/runs/{run_id}").json()["status"] == "WAITING_APPROVAL"

    aborted = client.post(
        f"/api/drills/runs/{run_id}/abort",
        json={"note": "测试中止"},
        headers={"Idempotency-Key": "drill-storm-abort-0001"},
    )
    assert aborted.status_code == 200, aborted.text
    body = aborted.json()
    assert body["status"] == "ABORTED" and body["error"]["code"] == "DRILL_ABORTED"
    assert body["finished_at"] and body["score"]["total"] == 1 and body["score"]["resolved"] == 0
    # 中止不会改变工单，也不自动批准
    after = client.get(f"/api/incidents/{incident_id}").json()
    assert after["status"] == "WAITING_APPROVAL"
    assert not [r for r in after["records"] if r["kind"] == "approval"]
    cannot_pause = client.post(
        f"/api/drills/runs/{run_id}/pause", headers={"Idempotency-Key": "drill-storm-pause-0002"}
    )
    assert cannot_pause.status_code == 409


def test_drill_dsl_rejects_non_whitelisted_steps_and_recovers_on_startup(sil_app):
    client, _factory, _settings = sil_app
    bad = client.post(
        "/api/drills/runs",
        json={"name": "偷偷批准", "steps": [{"kind": "approve", "plan_id": "plan_x"}]},
        headers={"Idempotency-Key": "drill-dsl-bad-0001"},
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "DRILL_STEPS_INVALID"
    # 不存在的模板
    missing = client.post(
        "/api/drills/runs",
        json={"template_id": "tpl_nope"},
        headers={"Idempotency-Key": "drill-dsl-missing-0001"},
    )
    assert missing.status_code == 404

    store = client.app.state.platform.store
    with store.session() as session, session.begin():
        session.add(
            DrillRun(
                id="drill_orphan_recover",
                template_id=None,
                name="进程重启遗留",
                steps_json=[{"kind": "delay", "seconds": 1}],
                status="RUNNING",
                current_step=0,
                incident_ids_json=[],
                created_at=now(),
                started_at=now(),
            )
        )
    client.app.state.drills._recover_runs()
    orphan = client.get("/api/drills/runs/drill_orphan_recover").json()
    assert orphan["status"] == "INTERRUPTED"
    assert orphan["error"]["code"] == "PROCESS_INTERRUPTED"
    assert orphan["finished_at"]
