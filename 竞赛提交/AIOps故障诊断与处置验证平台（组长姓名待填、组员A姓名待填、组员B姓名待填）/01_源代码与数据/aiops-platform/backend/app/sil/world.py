"""SIL 仿真世界：一个不带 Docker、不带外网的「四服务」状态机。

它同时扮演 DockerController 与 Probes 的角色（与测试夹具 TestWorld 的接口形状一致），
但语义是公开的软件在环仿真：状态由方法调用改变，探针由当前状态计算得到，
没有随机数、没有时间相关的漂移；同一个操作序列得到同一个观测。
"""

from __future__ import annotations

import time
from types import SimpleNamespace

from app.config import CHECK_IDS, SERVICES, DomainError, Settings
from app.integrations.probes import judge
from app.schemas.domain import Probe, Scenario, Verdict, Verification, now

SIL_PROJECT = "aiops-sil"
SIL_MODE = "SIL"
SIL_TAG = "SIL 软件在环仿真"

NGINX_PROFILES = {"healthy", "misdirected", "mysql", "blackhole", "timeout"}
LIFE_OPS = {"start", "stop", "kill", "pause", "unpause", "restart", "recreate"}
LOG_FOOTER = "（SIL 软件在环仿真日志，不代表真实容器输出）"


class SimulatedWorld:
    """进程内四服务拓扑。所有观测都带 mode=SIL，不能混入 REAL 统计。"""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.world = SimpleNamespace(
            name="sil",
            project=SIL_PROJECT,
            compose_file=None,
            mysql_port=0,
            redis_port=0,
            app_url="sil://demo-app",
            nginx_url="sil://demo-nginx",
            nginx_active=None,
            app_mode_file=None,
            network=f"{SIL_PROJECT}_default",
        )
        self.operations: list[dict] = []
        self._reset_state()

    # ---- 状态 -------------------------------------------------------------
    def _reset_state(self) -> None:
        self._state = {service: "running" for service in SERVICES}
        self._nginx_profile = "healthy"
        self._app_mode = "ok"
        self._mysql_mode = "ok"
        self._redis_mode = "ok"
        self._network = {service: True for service in SERVICES}
        self._resource_limited = {service: False for service in SERVICES}
        self._netem = {service: False for service in SERVICES}

    def _record(self, kind: str, **payload) -> dict:
        entry = {"mode": SIL_MODE, "simulated": True, "operation": kind, **payload}
        self.operations.append(entry)
        return {"exit_code": 0, **entry}

    def snapshot(self) -> dict:
        return {
            service: {
                "state": self._state[service],
                "health": "healthy" if self._state[service] == "running" else "unhealthy",
                "project": SIL_PROJECT,
            }
            for service in SERVICES
        }

    # ---- 控制器接口：故障注入、动作执行与重置 ---------------------------------
    def change(self, service: str, operation: str) -> dict:
        if service not in SERVICES:
            raise DomainError("INVALID_TARGET", f"SIL 中不存在服务 {service}", 409)
        if operation not in LIFE_OPS:
            raise DomainError("INVALID_OPERATION", f"SIL 不支持生命周期操作 {operation}", 409)
        if operation in {"stop", "kill", "recreate"}:
            self._state[service] = "exited"
        elif operation == "pause":
            self._state[service] = "paused"
        else:
            self._state[service] = "running"
        return self._record("lifecycle", service=service, verb=operation)

    def apply_nginx_upstream(self, profile: str) -> dict:
        if profile not in NGINX_PROFILES:
            raise DomainError("RECIPE_INVALID", f"SIL 不支持的上游配置 {profile}", 409)
        self._nginx_profile = profile
        return self._record("nginx_upstream", profile=profile)

    def apply_nginx_timeouts(self, connect: int, read: int, send: int) -> dict:
        self._nginx_profile = "timeout"
        return self._record("nginx_timeout", connect=connect, read=read, send=send)

    def apply_app_mode(self, mode: str) -> dict:
        valid = {"ok", "http_500", "slow", "empty", "wrong_json"}
        if mode not in valid:
            raise DomainError("RECIPE_INVALID", f"SIL 不支持的应用模式 {mode}", 409)
        self._app_mode = mode
        return self._record("app_mode", mode=mode)

    def apply_mysql_statement(self, statement_id: str) -> dict:
        return self._record("mysql_statement", statement_id=statement_id)

    def reset_demo_password(self) -> dict:
        self._mysql_mode = "ok"
        return self._record("mysql_password_reset")

    def scramble_demo_password(self) -> dict:
        self._mysql_mode = "password_scrambled"
        return self._record("mysql_password_scrambled")

    def apply_redis_operation(self, operation: str) -> dict:
        return self._record("redis_operation", redis_op=operation)

    def network(self, service: str, operation: str) -> dict:
        if service not in SERVICES or operation not in {"connect", "disconnect"}:
            raise DomainError("RECIPE_INVALID", "SIL 网络操作不合法", 409)
        self._network[service] = operation == "connect"
        return self._record("network", service=service, op=operation)

    def update_resources(
        self, service: str, cpus: str | None = None, memory: str | None = None
    ) -> dict:
        if service not in SERVICES:
            raise DomainError("INVALID_TARGET", f"SIL 中不存在服务 {service}", 409)
        limited = False
        for value in (cpus, memory):
            if value not in (None, "", "0", 0):
                limited = True
        self._resource_limited[service] = limited
        return self._record("resources", service=service, cpus=cpus, memory=memory)

    def apply_netem(
        self, service: str, delay_ms: int | None = None, loss_pct: int | None = None
    ) -> dict:
        if service not in SERVICES:
            raise DomainError("INVALID_TARGET", f"SIL 中不存在服务 {service}", 409)
        self._netem[service] = True
        return self._record("netem", service=service, delay_ms=delay_ms, loss_pct=loss_pct)

    def clear_netem(self, service: str) -> dict:
        if service in self._netem:
            self._netem[service] = False
        return self._record("clear_netem", service=service)

    def set_mysql_max_connections(self, max_connections: int) -> dict:
        tiny = int(max_connections) < 10
        self._mysql_mode = "max_connections_low" if tiny else "ok"
        return self._record("mysql_max_connections", max_connections=int(max_connections))

    def set_redis_config(self, key: str, value: str) -> dict:
        if key == "maxmemory":
            limited = str(value) not in {"0", ""}
            self._redis_mode = "maxmemory_limited" if limited else "ok"
        return self._record("redis_config", key=key, value=str(value))

    def logs(self, service: str) -> str:
        if service not in SERVICES:
            return f"{SIL_TAG}: 未登记服务 {service} {LOG_FOOTER}"
        state = self._state[service]
        if state != "running":
            text = {
                "demo-mysql": (
                    "mysqld: shutting down\n"
                    "ERROR 2003 (HY000): Can't connect to MySQL server on '127.0.0.1' (111)"
                ),
                "demo-redis": "redis-server is not running\nConnection refused",
                "demo-app": (
                    "uvicorn: worker exited with status 3\nConnection refused (demo-app:8000)"
                ),
                "demo-nginx": "nginx: [emerg] still could not bind() / upstream unavailable",
            }.get(service, f"{service} is {state}")
        elif service == "demo-nginx" and self._nginx_profile != "healthy":
            text = (
                "nginx: [error] connect() failed (111: Connection refused) "
                "while connecting to upstream\n"
                'GET /api/hello HTTP/1.1" 502'
            )
        elif service == "demo-app" and self._app_mode == "http_500":
            text = 'ERROR: 业务处理异常\nGET /api/hello HTTP/1.1" 500'
        elif service == "demo-app" and self._app_mode == "slow":
            text = 'WARNING: request timed out after 3000ms\nGET /api/hello HTTP/1.1" 504'
        elif service == "demo-mysql" and self._mysql_mode == "password_scrambled":
            text = "Access denied for user 'demo'@'%' (using password: YES)"
        elif service == "demo-redis" and self._redis_mode == "maxmemory_limited":
            text = "OOM command not allowed when used memory > 'maxmemory'"
        else:
            text = {
                "demo-mysql": "mysqld: ready for connections. Version: 8.4 (SIL)",
                "demo-redis": "Ready to accept connections tcp (SIL)",
                "demo-app": "Uvicorn running on http://0.0.0.0:8000 (SIL)",
                "demo-nginx": "nginx: worker process started (SIL)",
            }[service]
        return f"[{SIL_TAG}] {text}\n{LOG_FOOTER}"

    # ---- 探针接口 -----------------------------------------------------------
    def _probe(self, name: str) -> Probe:
        timestamp = now()
        observed: dict = {"mode": SIL_MODE, "simulated": True}

        def fail(**fields) -> Probe:
            observed.update(fields)
            return Probe(name=name, verdict=Verdict.FAIL, observed=observed, captured_at=timestamp)

        def passed(**fields) -> Probe:
            observed.update(fields)
            return Probe(name=name, verdict=Verdict.PASS, observed=observed, captured_at=timestamp)

        app_down = self._state["demo-app"] != "running"
        mysql_down = self._state["demo-mysql"] != "running"
        redis_down = self._state["demo-redis"] != "running"
        nginx_down = self._state["demo-nginx"] != "running"
        mysql_bad = mysql_down or self._mysql_mode != "ok" or not self._network["demo-mysql"]
        mysql_bad = mysql_bad or self._resource_limited["demo-mysql"]
        redis_bad = redis_down or self._redis_mode != "ok" or not self._network["demo-redis"]
        redis_bad = redis_bad or self._resource_limited["demo-redis"]
        app_limited = self._resource_limited["demo-app"]

        if name == "mysql_select_1":
            if mysql_down:
                return fail(error="connection_refused")
            if self._mysql_mode == "password_scrambled":
                return fail(mysql_error=1045)
            if self._mysql_mode == "max_connections_low":
                return fail(mysql_error=1040)
            return passed(query="SELECT 1", row=[1])

        if name == "app_db_check":
            if app_down:
                return fail(error="connection_refused")
            if mysql_bad:
                return fail(status_code=500)
            return passed(status="ok", value=1)

        if name == "redis_roundtrip":
            if redis_down:
                return fail(error="connection_refused")
            if self._redis_mode == "maxmemory_limited":
                return fail(error="oom_command_not_allowed")
            return passed(ping=True, value="probe")

        if name == "app_cache_check":
            if app_down:
                return fail(error="connection_refused")
            if redis_bad:
                return fail(status_code=500)
            return passed(status="ok", value="probe")

        if name == "nginx_hello":
            if nginx_down or not self._network["demo-nginx"]:
                return fail(error="connection_refused")
            if app_down or not self._network["demo-app"] or app_limited:
                return fail(status_code=502)
            if self._nginx_profile == "timeout":
                return fail(status_code=504)
            if self._nginx_profile != "healthy":
                return fail(status_code=502)
            if self._app_mode == "http_500":
                return fail(status_code=500)
            if self._app_mode == "slow":
                return fail(status_code=504)
            if self._app_mode == "empty":
                return fail(status_code=200, body={})
            if self._app_mode == "wrong_json":
                return fail(status_code=200, body={"message": "unexpected"})
            return passed(status_code=200, body={"message": "hello from demo-app"})

        if name == "app_health":
            if app_down:
                return fail(error="connection_refused")
            if self._app_mode in {"empty", "wrong_json"}:
                return fail(status="degraded")
            return passed(status="ok")

        raise ValueError(f"未注册的检查 ID：{name}")

    def by_name(self, name: str) -> Probe:
        return self._probe(name)

    def mysql(self) -> list[Probe]:
        return [self._probe("mysql_select_1"), self._probe("app_db_check")]

    def baseline(self) -> list[Probe]:
        return [self._probe(name) for name in CHECK_IDS]

    def for_scenario(self, scenario: Scenario) -> list[Probe]:
        if scenario == Scenario.MYSQL_DOWN:
            return self.mysql()
        if scenario == Scenario.REDIS_DOWN:
            return [self._probe("redis_roundtrip"), self._probe("app_cache_check")]
        if scenario == Scenario.DUAL_MYSQL_REDIS:
            return self.mysql() + [
                self._probe("redis_roundtrip"),
                self._probe("app_cache_check"),
            ]
        return [self._probe("nginx_hello")]

    def verify(self, on_sample, scenario: Scenario = Scenario.MYSQL_DOWN) -> Verification:
        """与真实探针一致的采样语义：首次 PASS 结束，失败采样保留。"""
        samples: list[list[Probe]] = []
        limit = self.settings.verification_attempts
        for index in range(limit):
            if index and self.settings.verification_interval:
                time.sleep(self.settings.verification_interval)
            sample = self.for_scenario(scenario)
            samples.append(sample)
            on_sample(sample)
            if judge(sample, scenario) == Verdict.PASS:
                break
        return Verification(verdict=judge(samples[-1], scenario), samples=samples)

    # ---- 视觉附件在 SIL 下不启用 ----------------------------------------------
    def configured(self) -> bool:
        return False

    def analyze(self, *args, **kwargs):
        raise DomainError("VISION_UNAVAILABLE", "SIL 演示模式不启用视觉模型", 503)


__all__ = ["SIL_MODE", "SIL_PROJECT", "SimulatedWorld"]
