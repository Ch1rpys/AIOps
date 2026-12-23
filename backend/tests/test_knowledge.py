"""组织记忆：初始种子、检索、重索引与版本文档归档规则。"""

from app.services.knowledge import KnowledgeService


def test_seeded_docs_cover_runbooks_topology_and_handbook(sil_app):
    client, _factory, _settings = sil_app
    docs = client.get("/api/knowledge/docs").json()
    slugs = {d["slug"] for d in docs}
    assert {
        "runbook:general",
        "runbook:mysql",
        "runbook:redis",
        "runbook:nginx",
        "runbook:nginx-upstream",
        "topology:overview",
        "handbook:duty",
    } <= slugs
    assert all(d["status"] == "ACTIVE" and d["sha256"] for d in docs)
    general = client.get("/api/knowledge/docs", params={"scope": "general"}).json()
    assert {d["slug"] for d in general} == {"runbook:general", "handbook:duty"}
    handbook = next(d for d in docs if d["slug"] == "handbook:duty")
    detail = client.get(f"/api/knowledge/docs/{handbook['id']}").json()
    assert "值班处置手册" in detail["content"]
    archived = client.get("/api/knowledge/docs", params={"include_archived": "true"}).json()
    assert len(archived) >= len(docs)


def test_search_mysql_chinese_and_reindex(sil_app):
    client, _factory, _settings = sil_app
    result = client.get("/api/knowledge/search", params={"q": "MySQL"}).json()
    assert result["items"], result
    assert any(item["slug"] == "runbook:mysql" for item in result["items"])
    assert all(result["query"] == "MySQL" for _ in [0])
    # 中文 2 字词不能走 trigram FTS，必须走可解释 LIKE 打分回退
    chinese = client.get("/api/knowledge/search", params={"q": "探针"}).json()
    assert chinese["items"]
    assert all(item["snippet"] for item in chinese["items"])

    reindexed = client.post("/api/knowledge/reindex")
    assert reindexed.status_code == 200, reindexed.text
    body = reindexed.json()
    assert body["documents"] == len(client.get("/api/knowledge/docs").json())
    # 环境支持 FTS5 时应完成索引；不支持则明确报 0 并继续用打分回退，不伪装
    assert body["indexed"] == body["documents"] if body["fts"] else body["indexed"] == 0
    after = client.get("/api/knowledge/search", params={"q": "MySQL"}).json()
    assert any(item["slug"] == "runbook:mysql" for item in after["items"])


def test_new_version_archives_old_and_search_sees_only_active(sil_app):
    client, _factory, settings = sil_app
    service = KnowledgeService(settings, client.app.state.platform.store)
    v1 = service.add_version(
        slug="runbook:version-test",
        kind="runbook",
        title="版本测试手册",
        content="第一版内容 ALPHAUNIQUE-991",
        scope="workbench",
        tags=["test"],
        source_ref="unit-test",
    )
    v2 = service.add_version(
        slug="runbook:version-test",
        kind="runbook",
        title="版本测试手册",
        content="第二版内容 BETUNIQUE-992",
        scope="workbench",
        tags=["test"],
        source_ref="unit-test",
    )
    assert v1["version"] == 1 and v2["version"] == 2
    rows = service.list_docs(include_archived=True)
    versions = {d["version"]: d for d in rows if d["slug"] == "runbook:version-test"}
    assert versions[1]["status"] == "ARCHIVED"
    assert versions[2]["status"] == "ACTIVE"
    # 检索只命中 active 的新版，旧版归档后不再参与
    hit_new = service.search("BETUNIQUE-992")["items"]
    assert hit_new and hit_new[0]["doc_id"] == v2["id"]
    hit_old = service.search("ALPHAUNIQUE-991")["items"]
    assert all(item["doc_id"] != v1["id"] for item in hit_old)
    # 默认列表不含归档
    active = service.list_docs()
    assert v2["id"] in {d["id"] for d in active}
    assert v1["id"] not in {d["id"] for d in active}


def test_empty_search_and_unknown_doc(sil_app):
    client, _factory, _settings = sil_app
    empty = client.get("/api/knowledge/search", params={"q": "   "}).json()
    assert empty["items"] == [] and empty["fts"] is False
    missing = client.get("/api/knowledge/docs/kdoc_does_not_exist")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "KNOWLEDGE_NOT_FOUND"
