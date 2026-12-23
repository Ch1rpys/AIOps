"""指挥中枢只读状态与 SSE revision 流（只发 rowid，不泄漏证据内容）。"""

from conftest import sil_inject_wait


def test_command_state_empty_and_after_storm(sil_app):
    client, _factory, _settings = sil_app
    empty = client.get("/api/command/state")
    assert empty.status_code == 200, empty.text
    data = empty.json()
    assert data["incident"] is None
    assert data["alerts"]["total_alerts"] == 0
    assert data["environment"]["healthy"] is True
    assert data["environment"]["world"] == "sil"
    assert isinstance(data["revision"], int)

    sim = client.post(
        "/api/alerts/simulate",
        json={"pattern": "mysql_burst", "count": 120, "seed": 7, "auto_link": True},
        headers={"Idempotency-Key": "command-stream-sim-0001"},
    )
    assert sim.status_code == 200, sim.text
    incident_id = sim.json()["incident_id"]
    state = client.get("/api/command/state").json()
    assert state["incident"]["id"] == incident_id
    assert state["incident"]["status"] == "INJECTED"
    assert state["alerts"]["compression_ratio"] > 0.9
    assert state["assignment"]["current"]["assignee"] == "一线值班员"
    assert any(g["status"] == "LINKED" for g in state["alerts"]["groups"])
    assert state["revision"] >= data["revision"]


def test_sse_only_emits_revision_and_resumes_from_last_event_id(sil_app):
    client, _factory, _settings = sil_app
    store = client.app.state.platform.store

    with client.stream("GET", "/api/stream", headers={"Last-Event-ID": "0"}) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        lines = response.iter_lines()
        hello = []
        for line in lines:
            hello.append(line)
            if line == "":
                break
        assert any("event: hello" in line for line in hello)
        assert all("evidence" not in line and "token" not in line.lower() for line in hello)

        # 产生一条新审计：流应在下一轮（约 0.35s）送出一条 event: revision
        with store.session() as session, session.begin():
            store.audit(session, None, "stream.test", {"note": "no secret payload"})
        seen = []
        for _ in range(60):
            line = next(lines)
            seen.append(line)
            if line.startswith("data:"):
                break
        assert any(line.startswith("event: revision") for line in seen), seen
        data_line = next(line for line in seen if line.startswith("data:"))
        assert "audit_rowid" in data_line
        assert "evidence" not in data_line

    # since 参数从历史 revision 之后触发；连接可用后立即给出当前 rowid（hello）
    current = store.audit_max_rowid()
    with client.stream("GET", f"/api/stream?since={current}") as response:
        lines = response.iter_lines()
        first = []
        for line in lines:
            first.append(line)
            if line == "":
                break
        assert any("event: hello" in line for line in first)
        assert any(str(current) in line for line in first)


def test_command_state_is_a_summary_not_full_records(sil_app):
    client, _factory, _settings = sil_app
    incident_id = sil_inject_wait(client)
    state = client.get("/api/command/state").json()
    assert state["incident"]["id"] == incident_id
    assert "records" not in state["incident"] and "detail" not in state["incident"]
    assert state["incident"]["evidence_ids"]
    assert "plan" in state["incident"]
    # 告警快照只有摘要行，不带原始 raw_json 的大段内容
    for alert in state["alerts"]["alerts"]:
        assert "raw_json" not in alert
