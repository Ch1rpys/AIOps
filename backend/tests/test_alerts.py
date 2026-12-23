"""告警风暴 → 聚合 → 转工单 → 自动派单 / SLA (SIL)。"""

from conftest import sil_inject_wait


def _sim(
    client, pattern="mysql_burst", count=120, seed=7, auto_link=True, key="alerts-sim-key-0001"
):
    return client.post(
        "/api/alerts/simulate",
        json={"pattern": pattern, "count": count, "seed": seed, "auto_link": auto_link},
        headers={"Idempotency-Key": key},
    )


def test_seeded_rules_roster_and_noise_isolation(sil_app):
    client, _factory, _settings = sil_app
    roster = client.get("/api/oncall/roster").json()
    assert len(roster["shifts"]) == 4
    assert all(s["active"] for s in roster["shifts"])
    rules = client.get("/api/alert-rules").json()["rules"]
    scene_rules = [r for r in rules if r["suggested_scene"]]
    noise = [r for r in rules if not r["suggested_scene"]]
    assert {r["suggested_scene"] for r in scene_rules} >= {
        "MYSQL_DOWN",
        "REDIS_DOWN",
        "NGINX_502",
        "NGINX_UPSTREAM",
        "APP_HTTP_500",
        "DUAL_MYSQL_REDIS",
    }
    assert noise and all(r["source"] == "noise" for r in noise)

    response = _sim(client, auto_link=False, key="alerts-noise-sim-0001")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["simulated_raw_count"] == 120
    assert data["group_count"] == 2  # 1 个场景组 + 1 个噪声组
    assert data["group"]["alert_count"] == 108
    assert data["group"]["severity"] == "P1"
    assert data["compression_ratio"] >= 0.98
    overview = client.get("/api/alerts").json()
    noise_groups = [g for g in overview["groups"] if g["status"] == "NOISE"]
    assert noise_groups and noise_groups[0]["suggested_scene"] is None
    # 噪声组不能被转工单（不是“低置信度”而是门禁拒绝）
    blocked = client.post(
        f"/api/alert-groups/{noise_groups[0]['id']}/to-incident",
        headers={"Idempotency-Key": "alerts-noise-convert-0001"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "ALERT_GROUP_NOT_CONVERTIBLE"


def test_simulate_auto_links_passes_gate_and_assigns_owner(sil_app):
    client, _factory, _settings = sil_app
    response = _sim(client, auto_link=True, key="alerts-auto-sim-0001")
    assert response.status_code == 200, response.text
    data = response.json()
    incident_id = data["incident_id"]
    assert incident_id
    assert data["group"]["status"] == "LINKED"
    assert data["group"]["incident_id"] == incident_id
    incident = client.get(f"/api/incidents/{incident_id}").json()
    assert incident["status"] == "INJECTED"
    assert incident["mode"] == "SIL"

    assignment = client.get(f"/api/incidents/{incident_id}/assignment").json()
    assert assignment["current"]["assignee"] == "一线值班员"
    assert assignment["current"]["state"] == "ASSIGNED"
    assert assignment["current"]["sla_due_at"]
    assert assignment["current"]["sla_remaining_s"] is not None

    # 已转工单的组重复转单是幂等读取，不会新注入第二张工单
    again = client.post(
        f"/api/alert-groups/{data['group']['id']}/to-incident",
        headers={"Idempotency-Key": "alerts-auto-convert-again-0001"},
    )
    assert again.status_code == 200
    assert again.json()["incident_id"] == incident_id
    assert again.json()["already_linked"] is True

    # 上一步的注入占着实验环境：先重置才能开始下一张真实工单（说明告警不能绕过 LAB_BUSY）
    reset = client.post(
        "/api/lab/reset",
        json={"confirm": True},
        headers={"Idempotency-Key": "alerts-auto-reset-0001"},
    )
    assert reset.status_code == 200, reset.text
    # 正确性保护：场景组转工单之前是 OPEN，可直接转
    another = _sim(
        client, pattern="redis_burst", auto_link=False, key="alerts-auto-sim-0002"
    ).json()
    direct = client.post(
        f"/api/alert-groups/{another['group']['id']}/to-incident",
        headers={"Idempotency-Key": "alerts-direct-convert-0001"},
    )
    assert direct.status_code == 200, direct.text
    assert direct.json()["incident_id"] != incident_id
    new_incident = client.get(f"/api/incidents/{direct.json()['incident_id']}").json()
    assert new_incident["scenario_key"] == "REDIS_DOWN"


def test_simulate_is_idempotent_and_fingerprint_only_accumulates(sil_app):
    client, _factory, _settings = sil_app
    first = _sim(client, auto_link=False, key="alerts-idem-sim-0001")
    before = client.get("/api/alerts").json()
    second = _sim(client, auto_link=False, key="alerts-idem-sim-0001")
    after = client.get("/api/alerts").json()
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert before["total_alerts"] == after["total_alerts"]

    # 同一指纹重复 ingest 只累加 count，不新增 fingerprint
    payload = {
        "alerts": [
            {
                "fingerprint": "fp-dedup-1",
                "rule_id": "rule_mysql_down_probe",
                "source": "probe",
                "service": "demo-mysql",
                "title": "MySQL probe fail",
                "severity": "P1",
                "count": 1,
            },
            {
                "fingerprint": "fp-dedup-1",
                "rule_id": "rule_mysql_down_probe",
                "source": "probe",
                "service": "demo-mysql",
                "title": "MySQL probe fail",
                "severity": "P1",
                "count": 1,
            },
            {
                "fingerprint": "fp-dedup-2",
                "rule_id": "rule_mysql_down_log",
                "source": "log",
                "service": "demo-app",
                "title": "error burst",
                "severity": "P2",
                "count": 1,
            },
        ]
    }
    ingested = client.post(
        "/api/alerts/ingest", json=payload, headers={"Idempotency-Key": "alerts-ingest-0001"}
    )
    assert ingested.status_code == 200, ingested.text
    rows = [a for a in ingested.json()["alerts"] if a["fingerprint"] == "fp-dedup-1"]
    assert len(rows) == 1 and rows[0]["count"] == 2
    # 重复同 key 返回同样的快照，不再次累加
    replay = client.post(
        "/api/alerts/ingest", json=payload, headers={"Idempotency-Key": "alerts-ingest-0001"}
    )
    assert replay.status_code == 200
    assert replay.json() == ingested.json()


def test_ack_escalate_and_auto_assign_for_direct_injection(sil_app):
    client, _factory, _settings = sil_app
    incident_id = sil_inject_wait(client)
    summary = client.get(f"/api/incidents/{incident_id}/assignment").json()
    assert summary["current"]["assignee"] == "一线值班员"
    ack = client.post(
        f"/api/incidents/{incident_id}/ack", headers={"Idempotency-Key": "alerts-ack-0001"}
    )
    assert ack.status_code == 200, ack.text
    assert ack.json()["state"] == "ACKED"
    assert ack.json()["acked_at"]
    esc = client.post(
        f"/api/incidents/{incident_id}/escalate",
        json={"note": "SLA 即将超时"},
        headers={"Idempotency-Key": "alerts-escalate-0001"},
    )
    assert esc.status_code == 200, esc.text
    assert esc.json()["previous"]["state"] == "ESCALATED"
    assert esc.json()["current"]["assignee"] == "二线值班员"
    assert esc.json()["current"]["state"] == "ASSIGNED"
    history = client.get(f"/api/incidents/{incident_id}/assignment").json()["history"]
    assert [h["state"] for h in history] == ["ESCALATED", "ASSIGNED"]
    assert history[0]["acked_at"] is not None


def test_alert_input_validation(sil_app):
    client, _factory, _settings = sil_app
    empty = client.post(
        "/api/alerts/ingest",
        json={"alerts": []},
        headers={"Idempotency-Key": "alerts-bad-empty-0001"},
    )
    assert empty.status_code == 422
    unknown = _sim(client, pattern="not_a_pattern", key="alerts-bad-pattern-0001")
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "UNKNOWN_PATTERN"
