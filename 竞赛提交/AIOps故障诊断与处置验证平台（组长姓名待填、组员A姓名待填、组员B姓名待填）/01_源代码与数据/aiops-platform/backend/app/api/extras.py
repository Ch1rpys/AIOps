"""2.0 全链路扩展 API：告警/指挥、专家会诊/决策卡、复盘/知识、演练、护照、实时流。"""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Request
from fastapi.responses import PlainTextResponse, Response, StreamingResponse

from app.api.routes import Key, admin, platform
from app.config import DomainError
from app.schemas.domain import TERMINAL
from app.schemas.extensions import (
    AlertIngestRequest,
    AlertSimulateRequest,
    AssignmentRequest,
    DrillRunRequest,
    NoteRequest,
    PostmortemPatch,
    ProposalDecisionRequest,
)

router = APIRouter(prefix="/api")


def _alerts(request: Request):
    return request.app.state.alerts


def _oncall(request: Request):
    return request.app.state.oncall


def _council(request: Request):
    return request.app.state.council


def _postmortem(request: Request):
    return request.app.state.postmortem


def _knowledge(request: Request):
    return request.app.state.knowledge


def _drills(request: Request):
    return request.app.state.drills


def _passports(request: Request):
    return request.app.state.passports


def _decision(request: Request):
    return request.app.state.decision_card


# ---------------------------------------------------------------------------
# 1) 告警 / 值班 / 指挥中枢
# ---------------------------------------------------------------------------
@router.get("/alerts")
def alerts_overview(request: Request):
    return _alerts(request).overview()


@router.get("/alert-rules")
def alert_rules(request: Request):
    return {"rules": _alerts(request).rules()}


@router.get("/alert-groups")
def alert_groups(request: Request, status: str | None = None, limit: int = Query(50, ge=1, le=200)):
    return _alerts(request).list_groups(status=status, limit=limit)


@router.get("/alert-groups/{group_id}")
def alert_group_detail(group_id: str, request: Request):
    service = _alerts(request)
    groups = [g for g in service.list_groups(limit=500) if g["id"] == group_id]
    if not groups:
        raise DomainError("ALERT_GROUP_NOT_FOUND", "告警组不存在", 404)
    return {"group": groups[0], "alerts": service.list_alerts(group_id=group_id, limit=200)}


@router.post("/alerts/ingest", dependencies=admin)
def alerts_ingest(body: AlertIngestRequest, key: Key, request: Request):
    return _alerts(request).ingest(body.alerts, key)


@router.post("/alerts/simulate", dependencies=admin)
def alerts_simulate(body: AlertSimulateRequest, key: Key, request: Request):
    return _alerts(request).simulate(
        pattern=body.pattern,
        count=body.count,
        seed=body.seed,
        auto_link=bool(body.auto_link),
        key=key,
    )


@router.post("/alert-groups/{group_id}/to-incident", dependencies=admin)
def alert_group_convert(group_id: str, key: Key, request: Request):
    return _alerts(request).convert_to_incident(group_id, key)


@router.get("/oncall/roster")
def oncall_roster(request: Request):
    return _oncall(request).roster()


@router.get("/incidents/{incident_id}/assignment")
def incident_assignment(incident_id: str, request: Request, service=Depends(platform)):
    service.store.view(incident_id)  # 404 if missing
    return _oncall(request).summary(incident_id)


@router.post("/incidents/{incident_id}/assignment", dependencies=admin)
def incident_assign(incident_id: str, body: AssignmentRequest, key: Key, request: Request):
    return _oncall(request).manual_assign(
        incident_id, assignee=body.assignee, severity=body.severity, note=body.note
    )


@router.post("/incidents/{incident_id}/ack", dependencies=admin)
def incident_ack(incident_id: str, key: Key, request: Request):
    return _oncall(request).ack(incident_id)


@router.post("/incidents/{incident_id}/escalate", dependencies=admin)
def incident_escalate(
    incident_id: str, key: Key, request: Request, body: NoteRequest | None = None
):
    return _oncall(request).escalate(incident_id, note=(body.note if body else ""))


def _incident_summary(view: dict) -> dict:
    detail = view.get("detail") or {}
    diag = detail.get("diagnosis") or {}
    plan = detail.get("plan") or {}
    verification = detail.get("verification") or {}
    return {
        "id": view["id"],
        "scenario_key": view["scenario_key"],
        "mode": view["mode"],
        "status": view["status"],
        "created_at": view["created_at"],
        "updated_at": view["updated_at"],
        "finished_at": view.get("finished_at"),
        "root_cause": diag.get("root_cause"),
        "summary": diag.get("summary"),
        "confidence": diag.get("confidence"),
        "evidence_sufficient": diag.get("evidence_sufficient"),
        "evidence_ids": diag.get("evidence_ids") or [],
        "plan": plan,
        "plan_id": detail.get("plan_id"),
        "verification_verdict": verification.get("verdict"),
        "error": detail.get("error"),
    }


@router.get("/command/state")
def command_state(request: Request, service=Depends(platform)):
    store = service.store
    listing = store.listing(None, 8, 0)
    chosen = next((i for i in listing if i["status"] not in {s.value for s in TERMINAL}), None)
    if chosen is None and listing:
        chosen = listing[0]
    active = None
    if chosen:
        try:
            active = _incident_summary(store.view(chosen["id"]))
        except Exception:
            active = None
    environment = {}
    try:
        environment = service.environment()
    except Exception:
        environment = {"healthy": False, "services": {}, "probes": []}
    alerts_service = _alerts(request)
    overview = alerts_service.overview()
    council = _council(request)
    latest_council = None
    if chosen:
        c = council.latest(chosen["id"])
        if c:
            latest_council = {
                "id": c["id"],
                "status": c["status"],
                "verdict": c["verdict"],
                "provider": c["provider"],
                "model": c["model"],
                "opinions": [
                    {
                        "role": o.get("role"),
                        "root_cause": o.get("root_cause"),
                        "confidence": o.get("confidence"),
                        "summary": o.get("summary"),
                        "evidence_ids": o.get("evidence_ids") or [],
                    }
                    for o in (c.get("opinions") or [])
                ],
                "synthesis": c.get("synthesis"),
            }
    assignment = _oncall(request).summary(chosen["id"]) if chosen else None
    drill_runs = _drills(request).list_runs(limit=1)
    return {
        "revision": store.audit_max_rowid(),
        "generated_at": active["created_at"] if active else None,
        "incident": active,
        "latest_incidents": listing[:6],
        "environment": {
            "healthy": environment.get("healthy"),
            "world": environment.get("world"),
            "compose_project": environment.get("compose_project"),
            "services": environment.get("services") or {},
            "probes": environment.get("probes") or [],
        },
        "alerts": {
            "total_alerts": overview.get("total_alerts"),
            "fingerprints": overview.get("fingerprints"),
            "group_count": overview.get("group_count"),
            "compression_ratio": overview.get("compression_ratio"),
            "groups": overview.get("groups", [])[:5],
            "alerts": overview.get("alerts", [])[:8],
        },
        "assignment": assignment,
        "council": latest_council,
        "drill": drill_runs[0] if drill_runs else None,
    }


@router.get("/stream")
async def stream(
    request: Request,
    since: int = Query(0, ge=0),
    last_event_id: str | None = Header(None, alias="Last-Event-ID"),
):
    """SSE revision 流：只发 audit_records 最大 rowid 的变化，不含证据/令牌内容。"""
    store = request.app.state.platform.store
    if last_event_id and last_event_id.isdigit():
        since = max(since, int(last_event_id))
    latest = max(since, store.audit_max_rowid())

    async def generator():
        nonlocal latest
        yield f"event: hello\ndata: {json.dumps({'audit_rowid': latest})}\n\n"
        idle = 0
        while True:
            if await request.is_disconnected():
                break
            try:
                current = store.audit_max_rowid()
            except Exception:
                current = latest
            if current > latest:
                latest = current
                idle = 0
                yield (
                    f"id: {current}\nevent: revision\n"
                    f"data: {json.dumps({'audit_rowid': current})}\n\n"
                )
            else:
                idle += 1
                if idle % 34 == 0:
                    yield ": ping\n\n"
            await asyncio.sleep(0.35)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


# ---------------------------------------------------------------------------
# 2) 专家会诊 / 决策卡
# ---------------------------------------------------------------------------
@router.post("/incidents/{incident_id}/council", dependencies=admin, status_code=202)
def start_council(incident_id: str, key: Key, tasks: BackgroundTasks, request: Request):
    service = _council(request)
    response = service.convene(incident_id, key=key)
    if not response.get("reused"):
        tasks.add_task(service.run, response["session_id"])
    return response


@router.get("/incidents/{incident_id}/council")
def list_council(incident_id: str, request: Request, service=Depends(platform)):
    service.store.view(incident_id)
    return _council(request).list_sessions(incident_id)


@router.get("/council/{session_id}")
def get_council(session_id: str, request: Request):
    return _council(request).get(session_id)


@router.get("/incidents/{incident_id}/dissent")
def council_dissent(incident_id: str, request: Request, service=Depends(platform)):
    service.store.view(incident_id)
    return _council(request).dissent_required(incident_id)


@router.get("/incidents/{incident_id}/decision-card")
def decision_card(incident_id: str, request: Request):
    return _decision(request).build(incident_id)


@router.get("/incidents/{incident_id}/decision-card.md", response_class=PlainTextResponse)
def decision_card_md(incident_id: str, request: Request):
    from app.services.decision_card import render_decision_card_markdown

    card = _decision(request).build(incident_id)
    return PlainTextResponse(
        render_decision_card_markdown(card),
        headers={"Content-Disposition": f'attachment; filename="{incident_id}-decision-card.md"'},
    )


# ---------------------------------------------------------------------------
# 3) 复盘官 / 知识库 / 提案
# ---------------------------------------------------------------------------
@router.post("/incidents/{incident_id}/postmortem", dependencies=admin, status_code=201)
def postmortem_generate(incident_id: str, key: Key, request: Request):
    return _postmortem(request).generate(incident_id, key)


@router.get("/incidents/{incident_id}/postmortem")
def postmortem_list(incident_id: str, request: Request, service=Depends(platform)):
    service.store.view(incident_id)
    return _postmortem(request).list_for_incident(incident_id)


@router.get("/postmortems/{postmortem_id}")
def postmortem_get(postmortem_id: str, request: Request):
    return _postmortem(request).get(postmortem_id)


@router.patch("/postmortems/{postmortem_id}", dependencies=admin)
def postmortem_patch(postmortem_id: str, body: PostmortemPatch, request: Request):
    return _postmortem(request).update(postmortem_id, body)


@router.get("/postmortems/{postmortem_id}/proposals")
def postmortem_proposals(postmortem_id: str, request: Request):
    return _postmortem(request).proposals_for(postmortem_id)


@router.post("/postmortems/{postmortem_id}/publish", dependencies=admin)
def postmortem_publish(
    postmortem_id: str,
    key: Key,
    request: Request,
    scope: str | None = Query(None, pattern="^(general|workbench)$"),
):
    return _postmortem(request).publish(postmortem_id, scope=scope)


@router.get("/knowledge/docs")
def knowledge_docs(request: Request, scope: str | None = None, include_archived: bool = False):
    return _knowledge(request).list_docs(scope=scope, include_archived=include_archived)


@router.get("/knowledge/docs/{doc_id}")
def knowledge_doc(doc_id: str, request: Request):
    return _knowledge(request).get_doc(doc_id)


@router.get("/knowledge/search")
def knowledge_search(
    request: Request, q: str = Query("", max_length=300), scope: str | None = None
):
    return _knowledge(request).search(q, scope=scope)


@router.post("/knowledge/reindex", dependencies=admin)
def knowledge_reindex(request: Request):
    return _knowledge(request).reindex()


@router.get("/knowledge/proposals")
def knowledge_proposals(request: Request, status: str | None = None):
    return _knowledge(request).list_proposals(status=status)


@router.post("/knowledge/proposals/{proposal_id}/decision", dependencies=admin)
def knowledge_decide(proposal_id: str, body: ProposalDecisionRequest, key: Key, request: Request):
    # key 仅为写操作契约（幂等由提案状态自身兜底：已决提案返回 409，不重复建版本）。
    del key
    return _knowledge(request).decide_proposal(proposal_id, body.decision)


# ---------------------------------------------------------------------------
# 4) 混沌演练日
# ---------------------------------------------------------------------------
@router.get("/drills/templates")
def drill_templates(request: Request):
    return _drills(request).templates()


@router.post("/drills/runs", dependencies=admin, status_code=201)
def drill_start(body: DrillRunRequest, key: Key, request: Request):
    del key
    return _drills(request).start_run(
        template_id=body.template_id, name=body.name, steps=body.steps
    )


@router.get("/drills/runs")
def drill_runs(request: Request, limit: int = Query(30, ge=1, le=100)):
    return _drills(request).list_runs(limit)


@router.get("/drills/runs/{run_id}")
def drill_run(run_id: str, request: Request):
    return _drills(request).get(run_id)


@router.post("/drills/runs/{run_id}/pause", dependencies=admin)
def drill_pause(run_id: str, key: Key, request: Request):
    del key
    return _drills(request).pause(run_id)


@router.post("/drills/runs/{run_id}/resume", dependencies=admin)
def drill_resume(run_id: str, key: Key, request: Request):
    del key
    return _drills(request).resume(run_id)


@router.post("/drills/runs/{run_id}/abort", dependencies=admin)
def drill_abort(run_id: str, key: Key, request: Request, body: NoteRequest | None = None):
    return _drills(request).abort(
        run_id, reason=(body.note if body else "操作员中止") or "操作员中止"
    )


@router.get("/drills/runs/{run_id}/report.md", response_class=PlainTextResponse)
def drill_report(run_id: str, request: Request):
    return PlainTextResponse(
        _drills(request).report_markdown(run_id),
        headers={"Content-Disposition": f'attachment; filename="{run_id}-drill-report.md"'},
    )


# ---------------------------------------------------------------------------
# 5) 证据护照
# ---------------------------------------------------------------------------
@router.post("/incidents/{incident_id}/passport", dependencies=admin, status_code=201)
def passport_create(incident_id: str, key: Key, request: Request):
    del key
    return _passports(request).create(incident_id)


@router.get("/incidents/{incident_id}/passport")
def passport_latest(incident_id: str, request: Request):
    latest = _passports(request).latest(incident_id)
    return latest or {"exists": False}


@router.get("/incidents/{incident_id}/passport.zip")
def passport_zip(incident_id: str, request: Request):
    content, filename = _passports(request).zip_bytes(incident_id)
    return Response(
        content=content,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
