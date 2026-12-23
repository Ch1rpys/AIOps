"""2.0 扩展的 API 请求/响应与结构化契约。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, StrictBool

from app.schemas.domain import StrictModel


class AlertIngestRequest(StrictModel):
    alerts: list[dict] = Field(min_length=1, max_length=500)


class AlertSimulateRequest(StrictModel):
    pattern: str = Field(min_length=2, max_length=60)
    count: int = Field(default=120, ge=10, le=1000)
    seed: int = Field(default=7, ge=0, le=100000)
    auto_link: StrictBool = False


class AssignmentRequest(StrictModel):
    assignee: str | None = Field(default=None, max_length=80)
    note: str = Field(default="", max_length=500)
    severity: Literal["P1", "P2", "P3"] = "P2"


class NoteRequest(StrictModel):
    note: str = Field(default="", max_length=500)


class ProposalDecisionRequest(StrictModel):
    decision: Literal["accept", "reject"]
    comment: str = Field(default="", max_length=500)


class PostmortemActionItem(StrictModel):
    title: str = Field(min_length=1, max_length=300)
    priority: Literal["high", "medium", "low"] = "medium"
    owner_hint: str = Field(default="", max_length=80)
    evidence_refs: list[str] = Field(default_factory=list, max_length=10)


class PostmortemProposalDraft(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    rationale: str = Field(default="", max_length=1000)
    proposed_content: str = Field(default="", max_length=12000)
    target_slug: str | None = Field(default=None, max_length=120)
    kind: Literal["runbook_patch", "new_doc"] = "runbook_patch"


class PostmortemAdvice(StrictModel):
    summary: str = Field(min_length=1, max_length=2000)
    contributing_factors: list[str] = Field(default_factory=list, max_length=8)
    what_went_well: list[str] = Field(default_factory=list, max_length=8)
    what_to_improve: list[str] = Field(default_factory=list, max_length=8)
    action_items: list[PostmortemActionItem] = Field(default_factory=list, max_length=8)
    knowledge_proposals: list[PostmortemProposalDraft] = Field(default_factory=list, max_length=4)
    evidence_refs: list[str] = Field(default_factory=list, max_length=20)


class PostmortemPatch(StrictModel):
    summary: str | None = Field(default=None, max_length=2000)
    contributing_factors: list[str] | None = Field(default=None, max_length=8)
    what_went_well: list[str] | None = Field(default=None, max_length=8)
    what_to_improve: list[str] | None = Field(default=None, max_length=8)
    action_items: list[PostmortemActionItem] | None = Field(default=None, max_length=8)
    scope: Literal["general", "workbench"] | None = None


class DrillRunRequest(StrictModel):
    template_id: str | None = Field(default=None, max_length=80)
    name: str | None = Field(default=None, max_length=120)
    steps: list[dict] | None = None
