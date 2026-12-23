"""SIL 比赛演示模式：零 Docker、零模型的完整闭环与隔离标识。"""

import time

import pytest
from app.config import Settings
from app.main import create_app
from app.sil.app import SIL_ADMIN_TOKEN, build_sil_factory
from fastapi.testclient import TestClient

SCENARIOS = (
    "MYSQL_DOWN",
    "REDIS_DOWN",
    "NGINX_502",
    "NGINX_UPSTREAM",
    "APP_HTTP_500",
    "DUAL_MYSQL_REDIS",
)


@pytest.fixture
def sil(tmp_path):
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        admin_token="SIL-test-token",
        verification_interval=0,
        fault_confirmation_interval=0,
    )
    factory = build_sil_factory()
    with TestClient(create_app(settings, factory)) as client:
        client.headers["X-Admin-Token"] = "SIL-test-token"
        yield client, factory


def _drive(client, incident_id: str) -> dict:
    """轮询工单：到 WAITING_APPROVAL 就批准当前 plan_id，直到终态。"""
    item = client.get(f"/api/incidents/{incident_id}").json()
    for _ in range(400):
        item = client.get(f"/api/incidents/{incident_id}").json()
        status = item["status"]
        if status in {"RESOLVED", "FAILED", "UNKNOWN", "ERROR", "BLOCKED", "CANCELLED"}:
            return item
        if status == "WAITING_APPROVAL":
            plan_id = item["detail"]["plan_id"]
            response = client.post(
                f"/api/incidents/{incident_id}/approval",
                json={"plan_id": plan_id, "decision": "approve", "comment": "SIL 演示批准"},
                headers={"Idempotency-Key": f"approve-{incident_id}-{plan_id}"},
            )
            assert response.status_code == 202, response.text
        time.sleep(0.02)
    raise AssertionError("SIL 工单未在轮询上限内到达终态")


def _run(client, scenario: str, index: int) -> dict:
    response = client.post(
        f"/api/scenarios/{scenario}/inject",
        json={"confirm": True},
        headers={"Idempotency-Key": f"sil-test-inject-{index}"},
    )
    assert response.status_code == 201, response.text
    incident_id = response.json()["incident_id"]
    response = client.post(f"/api/incidents/{incident_id}/diagnose")
    assert response.status_code == 202, response.text
    return _drive(client, incident_id)


def test_sil_health_is_isolated_and_honest(sil):
    client, factory = sil
    health = client.get("/api/health").json()
    assert health["mode"] == "SIL"
    assert health["lab"]["healthy"] is True
    assert health["lab"]["world"] == "sil"
    assert health["lab"]["compose_project"] == "aiops-sil"
    assert health["lab"]["services"]["demo-mysql"]["project"] == "aiops-sil"
    assert health["holmes"]["status"] == "UNKNOWN"
    assert health["planner"]["configured"] is False
    assert health["planner"]["status"] == "UNKNOWN"


def test_sil_full_closed_loop_marks_every_artifact(sil):
    client, factory = sil
    item = _run(client, "MYSQL_DOWN", 0)
    assert item["status"] == "RESOLVED"
    assert item["mode"] == "SIL"
    detail = item["detail"]
    assert detail["diagnosis_source"] == "model"
    assert detail["plan_source"] == "model"
    assert detail["holmes_model"] == "sil-rule-baseline"
    assert detail["planner_model"] == "sil-rule-baseline"
    assert detail["diagnosis"]["root_cause"] == "MYSQL_SERVICE_STOPPED"
    assert detail["plan"]["action_id"] == "START_DEMO_MYSQL"
    verification = detail["verification"]
    assert verification["verdict"] == "PASS"
    for sample in verification["samples"]:
        for probe in sample:
            assert probe["observed"]["mode"] == "SIL"
            assert probe["observed"]["simulated"] is True
    evidence = client.get(f"/api/incidents/{item['id']}/evidence").json()
    probes = [entry for entry in evidence if entry["payload"].get("kind") == "probe"]
    assert probes and all(entry["payload"]["raw"]["observed"]["mode"] == "SIL" for entry in probes)
    assert factory.sil.operations  # 控制器确实收到了仿真操作


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_sil_every_canonical_scenario_reaches_independent_pass(sil, scenario):
    client, _ = sil
    item = _run(client, scenario, 100)
    assert item["status"] == "RESOLVED", item["detail"].get("error")
    assert item["detail"]["verification"]["verdict"] == "PASS"
    assert item["mode"] == "SIL"
    # 收尾：重置回健康基线，供下一个场景使用（双故障需要两轮审批，此处仍应幂等）。
    reset = client.post(
        "/api/lab/reset",
        json={"confirm": True},
        headers={"Idempotency-Key": f"sil-reset-{scenario}"},
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["baseline"]["healthy"] is True


def test_sil_compiler_catalog_is_browsable(sil):
    client, factory = sil
    listing = client.get("/api/compiler/recipes", params={"limit": 2}).json()
    assert len(listing["recipes"]) == 2
    assert listing["total_rows"] == 6291
    assert listing["holdout_size"] == 27
    assert factory.seeded == 6291


def test_sil_token_constant_is_documented_for_launcher():
    assert SIL_ADMIN_TOKEN == "sil-demo-token"
