"""混沌演练日（GameDay）：白名单步骤编排 + 透明记分牌。永远不替人批准。"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime

from sqlalchemy import select

from app.config import DomainError, Settings
from app.repositories.store import DrillRun, DrillTemplate, Store
from app.schemas.domain import TERMINAL, Scenario, Status, new_id, now

logger = logging.getLogger("aiops.drills")
ACTIVE = {"RUNNING", "PAUSED", "WAITING_APPROVAL"}
ALLOWED_STEPS = {"inject", "alert_burst", "wait_terminal", "delay"}


def _parse(stamp: str | None):
    try:
        return datetime.fromisoformat(stamp) if stamp else None
    except ValueError:
        return None


def _delta(a: str | None, b: str | None):
    pa, pb = _parse(a), _parse(b)
    if pa is None or pb is None:
        return None
    return round((pb - pa).total_seconds(), 1)


class DrillService:
    def __init__(self, settings: Settings, store: Store, platform, alerts=None):
        self.settings, self.store, self.platform, self.alerts = settings, store, platform, alerts
        self.lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._delay_due: dict[str, float] = {}
        self._step_start: dict[tuple[str, int], float] = {}

    # ---- 生命周期 -----------------------------------------------------------
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="drill-runner", daemon=True)
        self._thread.start()
        self._recover_runs()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception as error:  # pragma: no cover - 不让后台线程把服务带崩
                logger.error("drill_tick_error type=%s", type(error).__name__)
            self._wake.wait(self.settings.drill_poll_seconds)
            self._wake.clear()

    def _recover_runs(self) -> None:
        with self.store.session() as session, session.begin():
            rows = session.scalars(select(DrillRun).where(DrillRun.status.in_(list(ACTIVE)))).all()
            for row in rows:
                row.status = "INTERRUPTED"
                row.finished_at = now()
                row.error_json = {
                    "code": "PROCESS_INTERRUPTED",
                    "message": "进程重启，演练不自动续跑；请到演练页重新开始",
                }
                self.store.audit(
                    session,
                    None,
                    "drill.interrupted",
                    {"drill_id": row.id, "step": row.current_step},
                )

    # ---- view --------------------------------------------------------------
    @staticmethod
    def view(row: DrillRun, store: Store | None = None) -> dict:
        result = {
            "id": row.id,
            "template_id": row.template_id,
            "name": row.name,
            "steps": row.steps_json or [],
            "status": row.status,
            "current_step": row.current_step,
            "incident_ids": row.incident_ids_json or [],
            "started_at": row.started_at,
            "finished_at": row.finished_at,
            "score": row.score_json,
            "error": row.error_json,
            "created_at": row.created_at,
        }
        if store is not None and row.incident_ids_json:
            last_id = row.incident_ids_json[-1]
            try:
                view_ = store.view(last_id)
                result["latest_incident"] = {
                    "id": last_id,
                    "status": view_["status"],
                    "scenario_key": view_["scenario_key"],
                }
            except Exception:
                result["latest_incident"] = None
        return result

    def templates(self) -> list[dict]:
        with self.store.session() as session:
            rows = session.scalars(select(DrillTemplate).order_by(DrillTemplate.created_at)).all()
            return [
                {
                    "id": r.id,
                    "name": r.name,
                    "description": r.description,
                    "steps": r.steps_json or [],
                    "builtin": bool(r.builtin),
                }
                for r in rows
            ]

    def list_runs(self, limit: int = 30) -> list[dict]:
        with self.store.session() as session:
            rows = session.scalars(
                select(DrillRun).order_by(DrillRun.created_at.desc()).limit(limit)
            ).all()
            return [self.view(r, self.store) for r in rows]

    def get(self, run_id: str) -> dict:
        with self.store.session() as session:
            row = session.get(DrillRun, run_id)
            if row is None:
                raise DomainError("DRILL_NOT_FOUND", "演练不存在", 404)
            return self.view(row, self.store)

    # ---- 启动/控制 ----------------------------------------------------------
    @staticmethod
    def _validate_steps(steps) -> list[dict]:
        if not isinstance(steps, list) or not steps or len(steps) > 30:
            raise DomainError("DRILL_STEPS_INVALID", "演练步骤必须是 1–30 条白名单步骤", 422)
        clean = []
        for step in steps:
            if not isinstance(step, dict) or step.get("kind") not in ALLOWED_STEPS:
                raise DomainError("DRILL_STEPS_INVALID", "演练步骤不在白名单 DSL 中", 422)
            kind = step["kind"]
            if kind == "inject":
                try:
                    Scenario(step.get("scenario"))
                except Exception as error:
                    raise DomainError("DRILL_STEPS_INVALID", "演练注入场景不存在", 422) from error
            elif kind == "alert_burst":
                pat = step.get("pattern")
                from app.services.alerts import PATTERNS

                if pat not in PATTERNS:
                    raise DomainError("DRILL_STEPS_INVALID", "告警风暴模式不存在", 422)
            elif kind == "delay":
                sec = float(step.get("seconds", 1))
                if not (0 <= sec <= 3600):
                    raise DomainError("DRILL_STEPS_INVALID", "delay 必须在 0–3600 秒", 422)
            elif kind == "wait_terminal":
                t = float(step.get("timeout_s", 600))
                if not (1 <= t <= 7200):
                    raise DomainError("DRILL_STEPS_INVALID", "timeout_s 必须在 1–7200 秒", 422)
            clean.append(dict(step))
        return clean

    def start_run(
        self,
        template_id: str | None = None,
        name: str | None = None,
        steps: list[dict] | None = None,
    ) -> dict:
        with self.lock:
            with self.store.session() as session, session.begin():
                active = session.scalar(
                    select(DrillRun).where(DrillRun.status.in_(list(ACTIVE))).limit(1)
                )
                if active is not None:
                    raise DomainError(
                        "DRILL_BUSY", "已有演练正在进行或等待审批，请先完成或中止", 409
                    )
                template = session.get(DrillTemplate, template_id) if template_id else None
                if template_id and template is None:
                    raise DomainError("DRILL_TEMPLATE_NOT_FOUND", "演练模板不存在", 404)
                step_list = (
                    steps if steps is not None else (template.steps_json if template else None)
                )
                clean = self._validate_steps(step_list)
                run_name = name or (template.name if template else f"演练 {now()[:16]}")
                row = DrillRun(
                    id=new_id("drill"),
                    template_id=template_id,
                    name=run_name[:120],
                    steps_json=clean,
                    status="RUNNING",
                    current_step=0,
                    incident_ids_json=[],
                    created_at=now(),
                    started_at=now(),
                )
                session.add(row)
                session.flush()
                self.store.audit(
                    session,
                    None,
                    "drill.started",
                    {"drill_id": row.id, "name": row.name, "steps": len(clean)},
                )
                result = self.view(row, self.store)
            self._wake.set()
            return result

    def pause(self, run_id: str) -> dict:
        with self.lock, self.store.session() as session, session.begin():
            row = session.get(DrillRun, run_id)
            if row is None:
                raise DomainError("DRILL_NOT_FOUND", "演练不存在", 404)
            if row.status not in {"RUNNING", "WAITING_APPROVAL"}:
                raise DomainError("DRILL_STATE", "只有运行中或等待审批的演练可以暂停", 409)
            row.status = "PAUSED"
            self.store.audit(session, None, "drill.paused", {"drill_id": row.id})
            return self.view(row, self.store)

    def resume(self, run_id: str) -> dict:
        with self.lock, self.store.session() as session, session.begin():
            row = session.get(DrillRun, run_id)
            if row is None:
                raise DomainError("DRILL_NOT_FOUND", "演练不存在", 404)
            if row.status != "PAUSED":
                raise DomainError("DRILL_STATE", "只有已暂停的演练可以恢复", 409)
            row.status = "RUNNING"
            self.store.audit(session, None, "drill.resumed", {"drill_id": row.id})
            result = self.view(row, self.store)
        self._wake.set()
        return result

    def abort(self, run_id: str, reason: str = "操作员中止") -> dict:
        with self.lock, self.store.session() as session, session.begin():
            row = session.get(DrillRun, run_id)
            if row is None:
                raise DomainError("DRILL_NOT_FOUND", "演练不存在", 404)
            if row.status not in {"RUNNING", "PAUSED", "WAITING_APPROVAL"}:
                raise DomainError("DRILL_STATE", "该演练已经结束", 409)
            row.status = "ABORTED"
            row.finished_at = now()
            row.error_json = {"code": "DRILL_ABORTED", "message": reason}
            row.score_json = self._score(row.incident_ids_json or [])
            self.store.audit(session, None, "drill.aborted", {"drill_id": row.id, "reason": reason})
            return self.view(row, self.store)

    # ---- 执行 --------------------------------------------------------------
    def tick(self) -> None:
        with self.lock:
            with self.store.session() as session:
                row = session.scalar(
                    select(DrillRun)
                    .where(DrillRun.status.in_(["RUNNING", "WAITING_APPROVAL"]))
                    .order_by(DrillRun.created_at)
                    .limit(1)
                )
                if row is None:
                    return
                run_id = row.id
            while True:
                if self._stop.is_set():
                    return
                with self.store.session() as session:
                    row = session.get(DrillRun, run_id)
                    if row is None or row.status not in {"RUNNING", "WAITING_APPROVAL"}:
                        return
                    steps = list(row.steps_json or [])
                    idx = row.current_step
                    incident_ids = list(row.incident_ids_json or [])
                    status = row.status
                if idx >= len(steps):
                    self._finish_complete(run_id)
                    return
                step = steps[idx]
                kind = step.get("kind")
                if kind == "delay":
                    key = f"{run_id}:{idx}"
                    due = self._delay_due.get(key)
                    if due is None:
                        self._delay_due[key] = time.time() + float(step.get("seconds", 1))
                        return
                    if time.time() < due:
                        return
                    self._delay_due.pop(key, None)
                    self._advance(run_id, idx)
                    continue
                if kind == "inject":
                    try:
                        response = self.platform.inject(
                            Scenario(step["scenario"]), key=f"drill-{run_id}-{idx}"
                        )
                    except DomainError as error:
                        if error.code in {"LAB_BUSY", "EVALUATION_BUSY"}:
                            return
                        self._abort_run(run_id, {"code": error.code, "message": error.message})
                        return
                    self._record_incident(run_id, idx, response["incident_id"], "inject")
                    continue
                if kind == "alert_burst":
                    if self.alerts is None:
                        self._abort_run(
                            run_id, {"code": "ALERTS_UNAVAILABLE", "message": "告警服务不可用"}
                        )
                        return
                    try:
                        response = self.alerts.simulate(
                            str(step.get("pattern")),
                            count=int(step.get("count", 120)),
                            seed=int(step.get("seed", 7)),
                            auto_link=True,
                            key=f"drill-{run_id}-{idx}",
                        )
                    except DomainError as error:
                        if error.code in {"LAB_BUSY", "EVALUATION_BUSY"}:
                            return
                        self._abort_run(run_id, {"code": error.code, "message": error.message})
                        return
                    if not response.get("incident_id"):
                        self._abort_run(
                            run_id, {"code": "ALERT_NOT_LINKED", "message": "告警组没有生成工单"}
                        )
                        return
                    self._record_incident(run_id, idx, response["incident_id"], "alert_burst")
                    continue
                if kind == "wait_terminal":
                    if not incident_ids:
                        self._abort_run(
                            run_id,
                            {"code": "NO_INCIDENT", "message": "wait_terminal 前没有注入工单"},
                        )
                        return
                    incident_id = incident_ids[-1]
                    try:
                        view = self.store.view(incident_id)
                    except Exception:
                        return
                    inc_status = view["status"]
                    if inc_status in {s.value for s in TERMINAL}:
                        if inc_status == Status.RESOLVED.value:
                            self._advance(run_id, idx)
                            continue
                        self._abort_run(
                            run_id,
                            {
                                "code": "STEP_NOT_RESOLVED",
                                "message": f"工单 {incident_id} 终态为 {inc_status}，演练中止",
                            },
                        )
                        return
                    key = (run_id, idx)
                    if key not in self._step_start:
                        self._step_start[key] = time.time()
                    if inc_status == Status.WAITING_APPROVAL.value:
                        with self.store.session() as session, session.begin():
                            row = session.get(DrillRun, run_id)
                            if row and row.status == "RUNNING":
                                row.status = "WAITING_APPROVAL"
                                self.store.audit(
                                    session,
                                    None,
                                    "drill.waiting_approval",
                                    {"drill_id": run_id, "incident_id": incident_id, "step": idx},
                                )
                        return
                    if inc_status != "WAITING_APPROVAL" and status == "WAITING_APPROVAL":
                        with self.store.session() as session, session.begin():
                            row = session.get(DrillRun, run_id)
                            if row and row.status == "WAITING_APPROVAL":
                                row.status = "RUNNING"
                    timeout = float(step.get("timeout_s", 600))
                    if time.time() - self._step_start[key] > timeout:
                        self._abort_run(
                            run_id,
                            {"code": "STEP_TIMEOUT", "message": f"等待工单 {incident_id} 超时"},
                        )
                    return
                self._abort_run(
                    run_id, {"code": "DRILL_STEPS_INVALID", "message": f"未知步骤 {kind}"}
                )
                return

    def _advance(self, run_id: str, idx: int) -> None:
        with self.store.session() as session, session.begin():
            row = session.get(DrillRun, run_id)
            if row is None or row.current_step != idx:
                return
            row.current_step = idx + 1
            row.status = "RUNNING"
            self.store.audit(
                session, None, "drill.step_completed", {"drill_id": run_id, "step": idx}
            )

    def _record_incident(self, run_id: str, idx: int, incident_id: str, kind: str) -> None:
        with self.store.session() as session, session.begin():
            row = session.get(DrillRun, run_id)
            if row is None:
                return
            ids = list(row.incident_ids_json or [])
            if incident_id not in ids:
                ids.append(incident_id)
            row.incident_ids_json = ids
            row.current_step = idx + 1
            row.status = "RUNNING"
            # 清除上一步的计时，下一步重新开始计时
            for key in [k for k in self._step_start if k[0] == run_id]:
                self._step_start.pop(key, None)
            self.store.audit(
                session,
                None,
                "drill.step_injected",
                {"drill_id": run_id, "step": idx, "kind": kind, "incident_id": incident_id},
            )

    def _abort_run(self, run_id: str, error: dict) -> None:
        with self.store.session() as session, session.begin():
            row = session.get(DrillRun, run_id)
            if row is None or row.status not in ACTIVE:
                return
            row.status = "ABORTED"
            row.finished_at = now()
            row.error_json = error
            row.score_json = self._score(row.incident_ids_json or [])
            self.store.audit(session, None, "drill.aborted", {"drill_id": run_id, **error})

    def _finish_complete(self, run_id: str) -> None:
        with self.store.session() as session, session.begin():
            row = session.get(DrillRun, run_id)
            if row is None or row.status not in {"RUNNING", "WAITING_APPROVAL"}:
                return
            row.status = "COMPLETED"
            row.finished_at = now()
            row.current_step = len(row.steps_json or [])
            row.score_json = self._score(row.incident_ids_json or [])
            self.store.audit(
                session,
                None,
                "drill.completed",
                {
                    "drill_id": run_id,
                    "incidents": len(row.incident_ids_json or []),
                    "score": row.score_json,
                },
            )

    def _score(self, incident_ids: list[str]) -> dict:
        """仅从审计与工单已保存字段计算；不造综合分。"""
        per = []
        for incident_id in incident_ids:
            try:
                view = self.store.view(incident_id)
            except Exception:
                continue
            records = view.get("records") or []
            approvals = [r for r in records if r.get("kind") == "approval"]
            approve_first = next(
                (r for r in approvals if (r.get("payload") or {}).get("decision") == "approve"),
                None,
            )
            verification = (view.get("detail") or {}).get("verification") or {}
            per.append(
                {
                    "incident_id": incident_id,
                    "scenario": view["scenario_key"],
                    "status": view["status"],
                    "resolved": view["status"] == Status.RESOLVED.value,
                    "rounds": sum(1 for r in records if r.get("kind") == "verification"),
                    "time_to_approval_s": _delta(view["created_at"], approve_first["created_at"])
                    if approve_first
                    else None,
                    "time_to_resolve_s": _delta(view["created_at"], view.get("finished_at")),
                    "verification_verdict": verification.get("verdict"),
                    "approval_required": True,
                }
            )
        resolved = sum(1 for p in per if p["resolved"])
        ttap = [p["time_to_approval_s"] for p in per if p["time_to_approval_s"] is not None]
        ttr = [p["time_to_resolve_s"] for p in per if p["time_to_resolve_s"] is not None]
        return {
            "total": len(per),
            "resolved": resolved,
            "pass_rate": round(resolved / len(per), 4) if per else None,
            "avg_time_to_approval_s": round(sum(ttap) / len(ttap), 1) if ttap else None,
            "avg_time_to_resolve_s": round(sum(ttr) / len(ttr), 1) if ttr else None,
            "total_rounds": sum(p["rounds"] for p in per),
            "note": "透明记分牌：仅展示通过率、审批等待与恢复耗时、轮次；不计算黑箱综合分。",
            "per_incident": per,
        }

    def report_markdown(self, run_id: str) -> str:
        run = self.get(run_id)
        score = run.get("score") or self._score(run.get("incident_ids") or [])
        lines = [
            f"# 混沌演练报告 · {run['name']}",
            "",
            f"- 演练 ID：{run['id']}　状态：{run['status']}　"
            f"步骤：{run['current_step']}/{len(run['steps'])}",
            f"- 开始：{run.get('started_at')}　结束：{run.get('finished_at')}",
            "- 告警：任何步骤都不自动批准；所有处置由人批准。",
            "",
            "## 记分牌（透明口径）",
            f"- 工单数：{score.get('total')}　已恢复：{score.get('resolved')}　"
            f"通过率：{score.get('pass_rate')}",
            f"- 平均审批等待：{score.get('avg_time_to_approval_s')} 秒　"
            f"平均恢复耗时：{score.get('avg_time_to_resolve_s')} 秒　"
            f"总轮次：{score.get('total_rounds')}",
            "",
            "| 工单 | 场景 | 状态 | 轮次 | 审批等待秒 | 复测终判 |",
            "| --- | --- | --- | ---: | ---: | --- |",
        ]
        for p in score.get("per_incident", []):
            lines.append(
                f"| {p['incident_id']} | {p['scenario']} | {p['status']} | {p['rounds']} | "
                f"{p['time_to_approval_s']} | {p['verification_verdict']} |"
            )
        if run.get("error"):
            lines += [
                "",
                f"## 中止原因\n- {run['error'].get('code')} · {run['error'].get('message')}",
            ]
        return "\n".join(lines) + "\n"


__all__ = ["DrillService"]
