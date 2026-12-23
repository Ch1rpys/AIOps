"""AI 复盘官（SIL 规则草稿）→ 人审编辑 → 发布到知识库 → 提案接受生成新版本。"""

from conftest import sil_drive_terminal, sil_inject_wait


def _resolve(client, scenario="MYSQL_DOWN", inject_key="pm-inject-0001"):
    incident_id = sil_inject_wait(client, scenario=scenario, key=inject_key)
    return incident_id, sil_drive_terminal(client, incident_id)


def test_postmortem_requires_terminal_and_generates_rule_draft(sil_app):
    client, _factory, _settings = sil_app
    incident_id = sil_inject_wait(client)
    too_early = client.post(
        f"/api/incidents/{incident_id}/postmortem", headers={"Idempotency-Key": "pm-early-0001"}
    )
    assert too_early.status_code == 409
    assert too_early.json()["error"]["code"] == "POSTMORTEM_STATE"

    final = sil_drive_terminal(client, incident_id)
    assert final["status"] == "RESOLVED"
    evidence_ids = {r["payload"]["id"] for r in final["records"] if r["kind"] == "evidence"}
    response = client.post(
        f"/api/incidents/{incident_id}/postmortem", headers={"Idempotency-Key": "pm-gen-0001"}
    )
    assert response.status_code == 201, response.text
    pm = response.json()
    assert pm["status"] == "DRAFT"
    assert pm["source"] == "rule"  # SIL 诚实标注：不是大模型复盘
    assert pm["model"] == ""
    payload = pm["payload"]
    assert "规则基线复盘" in payload["summary"]
    assert payload["root_cause"] == "MYSQL_SERVICE_STOPPED"
    assert payload["timeline"] and all("at" in ev for ev in payload["timeline"])
    assert payload["evidence_refs"] and set(payload["evidence_refs"]) <= evidence_ids
    assert payload["contributing_factors"] and payload["what_went_well"]
    assert payload["action_items"] and payload["action_items"][0]["title"]
    assert len(payload["proposal_ids"]) == 1

    # 幂等重放同一 key，不生成第二份草稿
    replay = client.post(
        f"/api/incidents/{incident_id}/postmortem", headers={"Idempotency-Key": "pm-gen-0001"}
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == pm["id"]
    assert replay.json().get("reused") is True
    assert len(client.get(f"/api/incidents/{incident_id}/postmortem").json()) == 1

    proposals = client.get(f"/api/postmortems/{pm['id']}/proposals").json()
    assert len(proposals) == 1
    prop = proposals[0]
    assert prop["status"] == "PROPOSED"
    assert prop["target_doc_id"]
    assert prop["proposed_content"]

    patched = client.patch(
        f"/api/postmortems/{pm['id']}",
        json={"summary": "人工修订后的复盘摘要", "what_to_improve": ["把复盘结论写进值班手册"]},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["payload"]["summary"] == "人工修订后的复盘摘要"
    assert patched.json()["payload"]["what_to_improve"] == ["把复盘结论写进值班手册"]
    # 证据引用与确定性事实未被 PATCH 改写
    assert patched.json()["payload"]["root_cause"] == "MYSQL_SERVICE_STOPPED"
    assert patched.json()["payload"]["evidence_refs"] == pm["payload"]["evidence_refs"]


def test_publish_postmortem_then_accept_proposal_creates_new_runbook_version(sil_app):
    client, _factory, _settings = sil_app
    incident_id, final = _resolve(client)
    assert final["status"] == "RESOLVED"
    pm = client.post(
        f"/api/incidents/{incident_id}/postmortem", headers={"Idempotency-Key": "pm-pub-0001"}
    ).json()
    prop = client.get(f"/api/postmortems/{pm['id']}/proposals").json()[0]
    docs_before = client.get("/api/knowledge/docs", params={"include_archived": "true"}).json()
    target_before = next(d for d in docs_before if d["id"] == prop["target_doc_id"])
    old_version = target_before["version"]
    old_slug = target_before["slug"]
    old_doc_id = target_before["id"]

    published = client.post(
        f"/api/postmortems/{pm['id']}/publish", headers={"Idempotency-Key": "pm-publish-0001"}
    )
    assert published.status_code == 200, published.text
    pbody = published.json()
    assert pbody["status"] == "PUBLISHED"
    assert pbody["published_at"]
    doc = pbody["document"]
    assert doc["kind"] == "postmortem"
    assert doc["version"] == 1
    assert doc["slug"] == f"postmortem:{incident_id}"
    assert doc["status"] == "ACTIVE"
    assert doc["content"].startswith("# 事故复盘")
    assert "规则基线复盘" in doc["content"]
    again = client.post(
        f"/api/postmortems/{pm['id']}/publish", headers={"Idempotency-Key": "pm-publish-0002"}
    )
    assert again.status_code == 409

    # 搜索命中已发布复盘（FTS 或 LIKE 回退均可）
    search = client.get("/api/knowledge/search", params={"q": "规则基线复盘"}).json()
    assert any(item["doc_id"] == doc["id"] for item in search["items"]), search

    # 提案未接受前不会改变 Runbook
    docs_mid = client.get("/api/knowledge/docs", params={"include_archived": "true"}).json()
    assert next(d for d in docs_mid if d["id"] == old_doc_id)["status"] == "ACTIVE"

    accepted = client.post(
        f"/api/knowledge/proposals/{prop['id']}/decision",
        json={"decision": "accept", "comment": "同意增补"},
        headers={"Idempotency-Key": "pm-proposal-accept-0001"},
    )
    assert accepted.status_code == 200, accepted.text
    abody = accepted.json()
    assert abody["proposal"]["status"] == "ACCEPTED"
    new_doc = abody["document"]
    assert new_doc["slug"] == old_slug
    assert new_doc["version"] == old_version + 1
    assert new_doc["status"] == "ACTIVE"
    assert "复盘补充" in new_doc["content"]

    docs_after = client.get("/api/knowledge/docs", params={"include_archived": "true"}).json()
    old_after = next(d for d in docs_after if d["id"] == old_doc_id)
    assert old_after["status"] == "ARCHIVED"
    active_same_slug = [d for d in docs_after if d["slug"] == old_slug and d["status"] == "ACTIVE"]
    assert [d["version"] for d in active_same_slug] == [old_version + 1]
    # 旧内容不参与检索：新的 active 版本才可检索
    search2 = client.get("/api/knowledge/search", params={"q": "复盘补充"}).json()
    assert any(item["doc_id"] == new_doc["id"] for item in search2["items"])

    decided_again = client.post(
        f"/api/knowledge/proposals/{prop['id']}/decision",
        json={"decision": "reject"},
        headers={"Idempotency-Key": "pm-proposal-accept-0002"},
    )
    assert decided_again.status_code == 409


def test_reject_proposal_does_not_change_runbook(sil_app):
    client, _factory, _settings = sil_app
    incident_id, _final = _resolve(client, inject_key="pm-reject-inject-0001")
    pm = client.post(
        f"/api/incidents/{incident_id}/postmortem",
        headers={"Idempotency-Key": "pm-reject-gen-0001"},
    ).json()
    prop = client.get(f"/api/postmortems/{pm['id']}/proposals").json()[0]
    docs_before = client.get("/api/knowledge/docs").json()
    rejected = client.post(
        f"/api/knowledge/proposals/{prop['id']}/decision",
        json={"decision": "reject"},
        headers={"Idempotency-Key": "pm-proposal-reject-0001"},
    )
    assert rejected.status_code == 200 and rejected.json()["document"] is None
    assert rejected.json()["proposal"]["status"] == "REJECTED"
    docs_after = client.get("/api/knowledge/docs").json()
    assert len(docs_after) == len(docs_before)
    assert client.get("/api/knowledge/proposals").json()[0]["status"] == "REJECTED"
