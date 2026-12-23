"""组织记忆：知识库版本、全文检索与运行手册提案的版本演进。"""

from __future__ import annotations

import hashlib
import re

from sqlalchemy import func, select, text

from app.config import DomainError, Settings
from app.repositories.store import (
    KnowledgeDoc,
    KnowledgeProposal,
    Store,
)
from app.schemas.domain import new_id, now


def _sha(text_content: str) -> str:
    return hashlib.sha256(text_content.encode("utf-8")).hexdigest()


class KnowledgeService:
    def __init__(self, settings: Settings, store: Store):
        self.settings, self.store = settings, store

    # ---- 索引 --------------------------------------------------------------
    def reindex(self) -> dict:
        with self.store.session() as session, session.begin():
            docs = session.scalars(
                select(KnowledgeDoc).where(KnowledgeDoc.status == "ACTIVE")
            ).all()
            indexed = 0
            try:
                session.execute(text("DELETE FROM knowledge_fts"))
                for doc in docs:
                    session.execute(
                        text("INSERT INTO knowledge_fts (doc_id, title, body) VALUES (:d, :t, :b)"),
                        {"d": doc.id, "t": doc.title, "b": doc.content},
                    )
                    indexed += 1
            except Exception:
                indexed = 0
            return {"indexed": indexed, "fts": indexed > 0, "documents": len(docs)}

    @staticmethod
    def _reindex_doc(session, doc: KnowledgeDoc) -> None:
        try:
            session.execute(text("DELETE FROM knowledge_fts WHERE doc_id = :d"), {"d": doc.id})
            if doc.status == "ACTIVE":
                session.execute(
                    text("INSERT INTO knowledge_fts (doc_id, title, body) VALUES (:d, :t, :b)"),
                    {"d": doc.id, "t": doc.title, "b": doc.content},
                )
        except Exception:
            pass

    # ---- 读 ----------------------------------------------------------------
    @staticmethod
    def doc_view(row: KnowledgeDoc) -> dict:
        return {
            "id": row.id,
            "slug": row.slug,
            "kind": row.kind,
            "title": row.title,
            "version": row.version,
            "status": row.status,
            "scope": row.scope,
            "tags": row.tags_json or [],
            "source_ref": row.source_ref,
            "sha256": row.sha256,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "content": row.content,
        }

    def list_docs(self, scope: str | None = None, include_archived: bool = False) -> list[dict]:
        with self.store.session() as session:
            query = select(KnowledgeDoc).order_by(KnowledgeDoc.updated_at.desc())
            if scope:
                query = query.where(KnowledgeDoc.scope == scope)
            if not include_archived:
                query = query.where(KnowledgeDoc.status == "ACTIVE")
            return [self.doc_view(r) for r in session.scalars(query).all()]

    def get_doc(self, doc_id: str) -> dict:
        with self.store.session() as session:
            row = session.get(KnowledgeDoc, doc_id)
            if row is None:
                raise DomainError("KNOWLEDGE_NOT_FOUND", "知识文档不存在", 404)
            return self.doc_view(row)

    @staticmethod
    def _snippet(content: str, terms: list[str], width: int = 120) -> str:
        low = content.lower()
        positions = [low.find(t) for t in terms if t and low.find(t) >= 0]
        idx = min(positions) if positions else 0
        start = max(0, idx - 40)
        return re.sub(r"\s+", " ", content[start : start + width]).strip()

    def _score_search(self, session, query: str, scope: str | None, limit: int) -> list[dict]:
        terms = [t for t in re.findall(r"[A-Za-z0-9_:-]+|[\u4e00-\u9fff]+", query.lower()) if t]
        if not terms:
            terms = [query.lower()]
        docs = session.scalars(select(KnowledgeDoc).where(KnowledgeDoc.status == "ACTIVE")).all()
        hits = []
        for doc in docs:
            if scope and doc.scope != scope:
                continue
            title = doc.title.lower()
            body = doc.content.lower()
            score = 0.0
            for term in terms:
                score += title.count(term) * 3 + body.count(term)
                # 2 字中文直接子串已计入；英文词再做词边界宽松匹配已由 count 覆盖。
            if score <= 0:
                continue
            hits.append(
                {
                    "doc_id": doc.id,
                    "slug": doc.slug,
                    "kind": doc.kind,
                    "title": doc.title,
                    "version": doc.version,
                    "scope": doc.scope,
                    "source_ref": doc.source_ref,
                    "sha256": doc.sha256,
                    "score": round(score, 3),
                    "snippet": self._snippet(doc.content, terms),
                    "tags": doc.tags_json or [],
                }
            )
        hits.sort(key=lambda x: (-x["score"], x["title"]))
        return hits[:limit]

    def search(self, query: str, scope: str | None = None, limit: int | None = None) -> dict:
        query = (query or "").strip()
        limit = limit or self.settings.knowledge_top_k or 3
        if not query:
            return {"query": query, "items": [], "fts": False}
        with self.store.session() as session:
            # 先尝试 FTS5 trigram（仅当查询像普通词句时）；失败/零命中回落可解释打分。
            fts_hits: list[dict] = []
            try:
                safe = re.sub(r"[\"']", " ", query).strip()
                if len(safe) >= 3:
                    rows = (
                        session.execute(
                            text(
                                "SELECT doc_id, bm25(knowledge_fts) AS rank FROM knowledge_fts "
                                "WHERE knowledge_fts MATCH :q LIMIT :n"
                            ),
                            {"q": safe, "n": limit * 2},
                        )
                        .mappings()
                        .all()
                    )
                    ids = [r["doc_id"] for r in rows]
                    if ids:
                        docs = {
                            d.id: d
                            for d in session.scalars(
                                select(KnowledgeDoc).where(
                                    KnowledgeDoc.id.in_(ids), KnowledgeDoc.status == "ACTIVE"
                                )
                            ).all()
                        }
                        for r in rows:
                            d = docs.get(r["doc_id"])
                            if not d or (scope and d.scope != scope):
                                continue
                            fts_hits.append(
                                {
                                    "doc_id": d.id,
                                    "slug": d.slug,
                                    "kind": d.kind,
                                    "title": d.title,
                                    "version": d.version,
                                    "scope": d.scope,
                                    "source_ref": d.source_ref,
                                    "sha256": d.sha256,
                                    "score": round(-float(r["rank"]), 3),
                                    "snippet": self._snippet(d.content, [query.lower()[:60]]),
                                    "tags": d.tags_json or [],
                                }
                            )
            except Exception:
                fts_hits = []
            if fts_hits:
                return {"query": query, "items": fts_hits[:limit], "fts": True}
            return {
                "query": query,
                "items": self._score_search(session, query, scope, limit),
                "fts": False,
            }

    def retrieve_for_evidence(self, query: str, limit: int | None = None) -> list[dict]:
        return self.search(query, limit=limit or 2)["items"]

    # ---- 写：版本 ------------------------------------------------------------
    def latest_version(self, slug: str) -> int:
        with self.store.session() as session:
            value = session.scalar(
                select(func.max(KnowledgeDoc.version)).where(KnowledgeDoc.slug == slug)
            )
            return int(value or 0)

    def add_version(
        self,
        *,
        slug: str,
        kind: str,
        title: str,
        content: str,
        scope: str = "workbench",
        tags: list[str] | None = None,
        source_ref: str = "",
    ) -> dict:
        """追加一个版本：把同 slug 的 ACTIVE 旧版归档，再插入新 ACTIVE 版本。"""
        with self.store.session() as session, session.begin():
            previous = session.scalars(
                select(KnowledgeDoc).where(
                    KnowledgeDoc.slug == slug, KnowledgeDoc.status == "ACTIVE"
                )
            ).all()
            version = max([d.version for d in previous] + [0]) + 1
            for doc in previous:
                doc.status = "ARCHIVED"
                session.flush()
            stamp = now()
            row = KnowledgeDoc(
                id=new_id("kdoc"),
                slug=slug,
                kind=kind,
                title=title,
                content=content,
                version=version,
                status="ACTIVE",
                scope=scope,
                tags_json=tags or [],
                source_ref=source_ref,
                sha256=_sha(content),
                created_at=stamp,
                updated_at=stamp,
            )
            session.add(row)
            session.flush()
            # 旧版本从索引里移除（若有），新版本加入
            for doc in previous:
                self._reindex_doc(session, doc)
            self._reindex_doc(session, row)
            return self.doc_view(row)

    # ---- 写：Runbook 提案 -----------------------------------------------------
    @staticmethod
    def proposal_view(row: KnowledgeProposal) -> dict:
        return {
            "id": row.id,
            "incident_id": row.incident_id,
            "postmortem_id": row.postmortem_id,
            "kind": row.kind,
            "target_doc_id": row.target_doc_id,
            "title": row.title,
            "proposed_content": row.proposed_content,
            "rationale": row.rationale,
            "status": row.status,
            "created_at": row.created_at,
            "decided_at": row.decided_at,
            "decided_by": row.decided_by,
        }

    def add_proposal(
        self,
        *,
        incident_id: str,
        postmortem_id: str,
        title: str,
        proposed_content: str,
        rationale: str = "",
        target_doc_id: str | None = None,
        kind: str = "runbook_patch",
    ) -> dict:
        with self.store.session() as session, session.begin():
            row = KnowledgeProposal(
                id=new_id("kprop"),
                incident_id=incident_id,
                postmortem_id=postmortem_id,
                kind=kind,
                target_doc_id=target_doc_id,
                title=title,
                proposed_content=proposed_content,
                rationale=rationale,
                status="PROPOSED",
                created_at=now(),
            )
            session.add(row)
            session.flush()
            return self.proposal_view(row)

    def list_proposals(self, status: str | None = None) -> list[dict]:
        with self.store.session() as session:
            query = select(KnowledgeProposal).order_by(KnowledgeProposal.created_at.desc())
            if status:
                query = query.where(KnowledgeProposal.status == status)
            return [self.proposal_view(r) for r in session.scalars(query).all()]

    def decide_proposal(self, proposal_id: str, decision: str, actor: str = "local-admin") -> dict:
        if decision not in {"accept", "reject"}:
            raise DomainError("INVALID_DECISION", "提案只能 accept 或 reject", 422)
        with self.store.session() as session:
            row = session.get(KnowledgeProposal, proposal_id)
            if row is None:
                raise DomainError("PROPOSAL_NOT_FOUND", "知识提案不存在", 404)
            if row.status != "PROPOSED":
                raise DomainError("PROPOSAL_DECIDED", "该提案已有结论，不重复处理", 409)
            target = session.get(KnowledgeDoc, row.target_doc_id) if row.target_doc_id else None
            snapshot = {
                "id": row.id,
                "incident_id": row.incident_id,
                "title": row.title,
                "proposed_content": row.proposed_content,
                "target_doc_id": row.target_doc_id,
                "target_slug": target.slug if target else None,
                "target_kind": target.kind if target else None,
                "target_title": target.title if target else None,
                "target_scope": target.scope if target else None,
                "target_content": target.content if target else None,
                "target_tags": list(target.tags_json or []) if target else ["incident"],
            }
        result = None
        if decision == "accept":
            slug = snapshot["target_slug"] or f"runbook:incident-{snapshot['incident_id']}"
            result = self.add_version(
                slug=slug,
                kind=snapshot["target_kind"] or "runbook",
                title=snapshot["target_title"] or snapshot["title"],
                content=snapshot["proposed_content"]
                or snapshot["target_content"]
                or snapshot["title"],
                scope=snapshot["target_scope"] or "workbench",
                tags=(snapshot["target_tags"] or []) + ["accepted"],
                source_ref=f"proposal:{snapshot['id']};incident:{snapshot['incident_id']}",
            )
        with self.store.session() as session, session.begin():
            row = session.get(KnowledgeProposal, proposal_id)
            if row is None:
                raise DomainError("PROPOSAL_NOT_FOUND", "知识提案不存在", 404)
            if row.status != "PROPOSED":
                raise DomainError("PROPOSAL_DECIDED", "该提案已有结论，不重复处理", 409)
            row.status = "ACCEPTED" if decision == "accept" else "REJECTED"
            row.decided_at = now()
            row.decided_by = actor
            payload = {"proposal_id": row.id, "decision": row.status, "title": row.title}
            if result:
                payload["doc"] = {
                    "id": result["id"],
                    "slug": result["slug"],
                    "version": result["version"],
                }
            self.store.audit(session, row.incident_id, "knowledge_proposal.decided", payload)
            return {"proposal": self.proposal_view(row), "document": result}


__all__ = ["KnowledgeService"]
