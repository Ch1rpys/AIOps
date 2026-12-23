from types import SimpleNamespace

import pytest
from app.agents.evidence import EvidenceAgent
from app.config import COMPOSE_PROJECT, ROOT, SERVICES, Settings
from app.graph.workflow import Workflow
from app.main import create_app
from app.schemas.domain import (
    Diagnosis,
    DomainReview,
    Plan,
    Probe,
    Scenario,
    Verdict,
    Verification,
    VisionObservation,
)
from app.services.attachments import AttachmentService
from app.services.evaluation import EvaluationService
from app.services.executor import ActionExecutor
from app.services.platform import Platform
from app.worlds import PRIMARY_APP_MODE, PRIMARY_NGINX_ACTIVE
from fastapi.testclient import TestClient


class TestWorld:
    __test__ = False

    # 停止某个服务时，哪些探针会真的失败。
    FAILING_BY_SERVICE = {
        "demo-mysql": ("mysql_select_1", "app_db_check"),
        "demo-redis": ("redis_roundtrip", "app_cache_check"),
        "demo-app": ("nginx_hello", "app_db_check", "app_cache_check", "app_health"),
        "demo-nginx": ("nginx_hello",),
    }
    CHECKS_BY_SCENARIO = {
        Scenario.MYSQL_DOWN: ("mysql_select_1", "app_db_check"),
        Scenario.REDIS_DOWN: ("redis_roundtrip", "app_cache_check"),
        Scenario.NGINX_502: ("nginx_hello",),
        Scenario.NGINX_UPSTREAM: ("nginx_hello",),
        Scenario.APP_HTTP_500: ("nginx_hello",),
        Scenario.DUAL_MYSQL_REDIS: (
            "mysql_select_1",
            "app_db_check",
            "redis_roundtrip",
            "app_cache_check",
        ),
    }
    BASELINE_PROBES = (
        "mysql_select_1",
        "app_db_check",
        "redis_roundtrip",
        "app_cache_check",
        "nginx_hello",
        "app_health",
    )

    def __init__(self):
        self.stopped_service = None
        self.operations = []
        self.verdicts = [Verdict.PASS]
        self.action = "START_DEMO_MYSQL"
        self.actions: list[str] | None = None
        self.diagnosis_error = None
        self.missing_evidence = False
        self.diagnosis_contexts = []
        self.evidence_sufficient = True
        self.blind_contexts = []
        self.capability_checks = 0
        self.blind_error = None
        self.blind_review_error = None
        self.blind_root_cause = "MYSQL_SERVICE_STOPPED"
        self.review_verdict = "agree"
        self.review_root_cause = "MYSQL_SERVICE_STOPPED"
        self.requested_checks: list[list[dict]] = []
        self.candidates: list[dict] = []
        self.window_enabled = False
        self.window_instability = False
        # 停止操作不生效：用来模拟「注入了但故障没出现」。
        self.stop_has_no_effect = False
        self.nginx_profile = "healthy"
        self.app_mode = "ok"
        self.closed_root_cause = "MYSQL_SERVICE_STOPPED"
        self.planner_error = False
        self.vision_observation = VisionObservation()
        self.vision_error = None
        self.world = SimpleNamespace(
            name="primary",
            project=COMPOSE_PROJECT,
            compose_file=ROOT / "deploy/docker-compose.yml",
            mysql_port=13306,
            redis_port=16379,
            app_url="http://127.0.0.1:18000",
            nginx_url="http://127.0.0.1:18080",
            nginx_active=PRIMARY_NGINX_ACTIVE,
            app_mode_file=PRIMARY_APP_MODE,
            network="aiops-demo_default",
        )

    @property
    def stopped_service(self) -> str | None:
        if not self._stopped:
            return None
        if len(self._stopped) == 1:
            return next(iter(self._stopped))
        return "demo-mysql" if "demo-mysql" in self._stopped else next(iter(self._stopped))

    @stopped_service.setter
    def stopped_service(self, value: str | None) -> None:
        self._stopped = {value} if value else set()

    @property
    def stopped(self) -> bool:
        return bool(self._stopped)

    @stopped.setter
    def stopped(self, value: bool) -> None:
        # 兼容旧用例：布尔语义等价于「demo-mysql 是否停止」。
        self.stopped_service = "demo-mysql" if value else None

    def snapshot(self):
        return {
            s: {
                "state": "exited" if s in self._stopped else "running",
                "health": "healthy",
                "project": COMPOSE_PROJECT,
            }
            for s in SERVICES
        }

    def change(self, service, operation):
        self.operations.append((service, operation))
        if operation in {"stop", "kill", "pause"}:
            if not self.stop_has_no_effect:
                self._stopped.add(service)
        elif operation in {"start", "restart", "unpause", "recreate"}:
            self._stopped.discard(service)
        return {"exit_code": 0, "service": service, "operation": operation, "mode": "TEST/MOCK"}

    def apply_nginx_timeouts(self, connect, read, send):
        self.operations.append(("nginx-timeout", connect, read, send))
        return {"exit_code": 0, "operation": "nginx_timeout"}

    def apply_mysql_statement(self, statement_id):
        self.operations.append(("mysql", statement_id))
        return {"exit_code": 0, "operation": "mysql", "statement_id": statement_id}

    def apply_redis_operation(self, operation):
        self.operations.append(("redis", operation))
        return {"exit_code": 0, "operation": "redis", "redis_op": operation}

    def apply_nginx_upstream(self, profile):
        if profile not in {"healthy", "misdirected", "mysql", "blackhole"}:
            raise ValueError(profile)
        self.nginx_profile = profile
        self.operations.append(("nginx-upstream", profile))
        return {
            "exit_code": 0,
            "profile": profile,
            "operation": "nginx_upstream",
            "mode": "TEST/MOCK",
        }

    def apply_app_mode(self, mode):
        if mode not in {"ok", "http_500", "slow", "empty", "wrong_json"}:
            raise ValueError(mode)
        self.app_mode = mode
        self.operations.append(("app-mode", mode))
        return {"exit_code": 0, "mode": mode, "operation": "app_mode"}

    def logs(self, service):
        return f"TEST/MOCK {service} connection refused password=private"

    def probe_for(self, name):
        failing: set[str] = set()
        for service in self._stopped:
            failing.update(self.FAILING_BY_SERVICE.get(service, ()))
        verdict = (
            Verdict.UNKNOWN
            if self.missing_evidence
            else (Verdict.FAIL if name in failing else Verdict.PASS)
        )
        observed = {"mode": "TEST/MOCK"}
        if name == "nginx_hello" and "demo-app" in self._stopped:
            observed = {"status_code": 502, "mode": "TEST/MOCK"}
        if (
            name == "nginx_hello"
            and self.nginx_profile == "misdirected"
            and not self.stopped_service
        ):
            verdict = Verdict.FAIL
            observed = {"status_code": 502, "mode": "TEST/MOCK"}
        if name == "nginx_hello" and self.app_mode == "http_500" and not self.stopped_service:
            verdict = Verdict.FAIL
            observed = {"status_code": 500, "mode": "TEST/MOCK"}
        return Probe(name=name, verdict=verdict, observed=observed)

    def mysql(self):
        return [self.probe_for(name) for name in ("mysql_select_1", "app_db_check")]

    def by_name(self, name):
        return self.probe_for(name)

    def for_scenario(self, scenario):
        return [self.probe_for(name) for name in self.CHECKS_BY_SCENARIO[scenario]]

    def baseline(self):
        return [self.probe_for(name) for name in self.BASELINE_PROBES]

    def verify(self, on_sample, scenario=Scenario.MYSQL_DOWN):
        verdict = self.verdicts.pop(0) if len(self.verdicts) > 1 else self.verdicts[0]
        if verdict == Verdict.FAIL:
            self._stopped.add(self.stopped_service or "demo-mysql")
        elif len(self._stopped) <= 1:
            self._stopped.clear()
        probes = [
            Probe(name=name, verdict=verdict, observed={"mode": "TEST/MOCK"})
            for name in self.CHECKS_BY_SCENARIO.get(scenario, ("mysql_select_1", "app_db_check"))
        ]
        on_sample(probes)
        window = None
        if self.window_enabled:
            window = {
                "enabled": True,
                "required_passes": 1,
                "window_seconds": 0,
                "samples": 1,
                "failures": 1 if self.window_instability else 0,
                "consecutive_passes": 1,
                "instability": self.window_instability,
                "stable": not self.window_instability,
            }
        return Verification(verdict=verdict, samples=[probes], window=window)

    def diagnose(self, context, trace=None):
        self.diagnosis_contexts.append(context)
        if self.diagnosis_error:
            raise self.diagnosis_error
        requests = []
        if self.requested_checks:
            requests = list(self.requested_checks.pop(0))
        diagnosis = Diagnosis(
            root_cause=self.closed_root_cause,
            summary="TEST/MOCK 数据库已停止",
            evidence_ids=[e["id"] for e in context["evidence"]],
            confidence=0.9,
            evidence_sufficient=self.evidence_sufficient,
            candidates=list(self.candidates),
            requested_checks=requests,
        )
        if trace is not None:
            trace.raw = {"analysis": diagnosis.model_dump_json()}
            trace.usage = {"total_tokens": 0}
        return diagnosis

    def plan(self, context):
        if self.planner_error:
            from app.config import DomainError

            raise DomainError("AI_UNAVAILABLE", "TEST/MOCK 规划器不可用", 503)
        from app.scenarios import SCENARIOS

        try:
            scenario = Scenario(context.get("scenario_key", "MYSQL_DOWN"))
            definition = SCENARIOS[scenario]
        except ValueError:
            definition = SCENARIOS[Scenario.MYSQL_DOWN]
        action = self.actions.pop(0) if self.actions else self.action
        if action == "START_DEMO_MYSQL" and definition.action != action:
            action = definition.action
        targets = {
            "START_DEMO_MYSQL": "demo-mysql",
            "START_DEMO_REDIS": "demo-redis",
            "START_DEMO_APP": "demo-app",
            "RESTORE_NGINX_UPSTREAM": "demo-nginx",
            "RESTORE_APP_MODE": "demo-app",
            "NO_ACTION": "none",
        }
        return Plan(
            action_id=action,
            target=targets.get(action, definition.target),
            reason="TEST/MOCK 恢复数据库",
            risk="LOW",
            expected_checks=list(definition.checks),
        )

    def ensure_capabilities(self):
        self.capability_checks += 1

    def diagnose_domain(
        self, context, required_ids=None, timeout=None, trace=None, verify_capabilities=True
    ):
        if verify_capabilities:
            self.capability_checks += 1
        self.blind_contexts.append(context)
        if self.blind_error:
            raise self.blind_error
        diagnosis = Diagnosis(
            root_cause=self.blind_root_cause,
            summary="TEST/MOCK 盲诊结论",
            evidence_ids=[e["id"] for e in context["evidence"]],
            confidence=0.8,
            evidence_sufficient=self.evidence_sufficient,
        )
        if trace is not None:
            trace.raw = {"analysis": diagnosis.model_dump_json()}
            trace.latency_ms = 1
            trace.usage = None
        return diagnosis

    def review_domain(
        self, context, required_ids=None, timeout=None, trace=None, verify_capabilities=True
    ):
        if verify_capabilities:
            self.capability_checks += 1
        self.blind_contexts.append(context)
        if self.blind_review_error:
            raise self.blind_review_error
        if self.blind_error:
            raise self.blind_error
        review = DomainReview(
            verdict=self.review_verdict,
            root_cause=self.review_root_cause,
            reason="TEST/MOCK 复核理由",
            evidence_ids=[e["id"] for e in context["evidence"]],
            evidence_sufficient=True,
        )
        if trace is not None:
            trace.raw = {"analysis": review.model_dump_json()}
            trace.latency_ms = 1
            trace.usage = None
        return review

    def analyze(self, image_base64, mime, note=""):
        if self.vision_error:
            raise self.vision_error
        return self.vision_observation

    def configured(self):
        return True

    def factory(self, settings, store, saver, client):
        evidence = EvidenceAgent(settings, self, self)
        workflow = Workflow(
            store, evidence, self, self, ActionExecutor(store, self), self, saver, twin=None
        )
        attachments = AttachmentService(settings, self)
        platform = Platform(
            settings,
            store,
            self,
            self,
            evidence,
            workflow,
            client,
            mode="TEST/MOCK",
            attachments=attachments,
            twin=None,
        )
        evaluation = EvaluationService(
            settings, store, self, self, evidence, self, attachments=attachments, planner=self
        )
        return platform, evaluation


@pytest.fixture
def world():
    return TestWorld()


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None,
        data_dir=tmp_path,
        admin_token="TEST-admin-token",
        demo_mysql_password="private",
        verification_interval=0,
        fault_confirmation_interval=0,
    )


@pytest.fixture
def client(settings, world):
    with TestClient(create_app(settings, world.factory)) as client:
        client.headers["X-Admin-Token"] = settings.admin_token.get_secret_value()
        yield client


@pytest.fixture
def twin_client(settings, world):
    from app.services.twin import TwinService

    def factory(settings, store, saver, client):
        evidence = EvidenceAgent(settings, world, world)
        twin = TwinService(settings, world, world, store)
        workflow = Workflow(
            store,
            evidence,
            world,
            world,
            ActionExecutor(store, world),
            world,
            saver,
            settings,
            twin=twin,
        )
        attachments = AttachmentService(settings, world)
        platform = Platform(
            settings,
            store,
            world,
            world,
            evidence,
            workflow,
            client,
            mode="TEST/MOCK",
            attachments=attachments,
            twin=twin,
        )
        evaluation = EvaluationService(
            settings,
            store,
            world,
            world,
            evidence,
            world,
            attachments=attachments,
            planner=world,
            twin=twin,
        )
        return platform, evaluation

    with TestClient(create_app(settings, factory)) as client:
        client.headers["X-Admin-Token"] = settings.admin_token.get_secret_value()
        yield client


def injected(client, scenario="MYSQL_DOWN", key="TEST-inject-0001"):
    response = client.post(
        f"/api/scenarios/{scenario}/inject",
        json={"confirm": True},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()["incident_id"]


def waiting(client):
    incident_id = injected(client)
    response = client.post(f"/api/incidents/{incident_id}/diagnose")
    assert response.status_code == 202, response.text
    item = client.get(f"/api/incidents/{incident_id}").json()
    assert item["status"] == "WAITING_APPROVAL", item
    return incident_id, item["detail"]["plan_id"]


def approve(client, incident_id, plan_id, decision="approve", key="TEST-approve-0001"):
    return client.post(
        f"/api/incidents/{incident_id}/approval",
        json={"plan_id": plan_id, "decision": decision, "comment": "TEST/MOCK"},
        headers={"Idempotency-Key": key},
    )


# ---- 2.0 全链路扩展测试：SIL 环境（进程内仿真、零外部依赖） -------------------
@pytest.fixture
def sil_app(tmp_path):
    from app.sil.app import build_sil_factory

    settings = Settings(
        _env_file=None,
        data_dir=tmp_path / "sil2-data",
        admin_token="SIL-test-token",
        verification_interval=0,
        fault_confirmation_interval=0,
        drill_poll_seconds=0.05,
    )
    factory = build_sil_factory()
    with TestClient(create_app(settings, factory)) as client:
        client.headers["X-Admin-Token"] = "SIL-test-token"
        yield client, factory, settings


def sil_wait_for(client, incident_id: str, statuses: set[str], tries: int = 600) -> dict:
    import time

    item = None
    for _ in range(tries):
        item = client.get(f"/api/incidents/{incident_id}").json()
        if item.get("status") in statuses:
            return item
        time.sleep(0.02)
    raise AssertionError(
        f"incident {incident_id} never reached {statuses}: {item and item.get('status')}"
    )


def sil_inject_wait(client, scenario: str = "MYSQL_DOWN", key: str = "sil2-inject-key") -> str:
    response = client.post(
        f"/api/scenarios/{scenario}/inject",
        json={"confirm": True},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    incident_id = response.json()["incident_id"]
    response = client.post(f"/api/incidents/{incident_id}/diagnose")
    assert response.status_code == 202, response.text
    sil_wait_for(client, incident_id, {"WAITING_APPROVAL"})
    return incident_id


def sil_drive_terminal(client, incident_id: str) -> dict:
    import time

    for i in range(800):
        item = client.get(f"/api/incidents/{incident_id}").json()
        if item["status"] in {"RESOLVED", "FAILED", "UNKNOWN", "ERROR", "BLOCKED", "CANCELLED"}:
            return item
        if item["status"] == "WAITING_APPROVAL":
            plan_id = item["detail"]["plan_id"]
            response = client.post(
                f"/api/incidents/{incident_id}/approval",
                json={"plan_id": plan_id, "decision": "approve", "comment": "SIL 2.0 测试批准"},
                headers={"Idempotency-Key": f"sil2-approve-{incident_id}-{i}"},
            )
            assert response.status_code == 202, response.text
        time.sleep(0.02)
    raise AssertionError("incident did not reach terminal state")
