"""值班席位、自动派单与 SLA（演示用业务元数据，不是安全身份边界）。"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from app.config import DomainError, Settings
from app.repositories.store import IncidentAssignment, OncallShift, Store
from app.schemas.domain import new_id, now


def _parse(stamp: str | None) -> datetime | None:
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(stamp)
    except ValueError:
        return None


class OncallService:
    def __init__(self, settings: Settings, store: Store):
        self.settings, self.store = settings, store

    def _sla_seconds(self, severity: str) -> int:
        return {
            "P1": self.settings.sla_p1_seconds,
            "P2": self.settings.sla_p2_seconds,
            "P3": self.settings.sla_p3_seconds,
        }.get(severity, self.settings.sla_p2_seconds)

    def roster(self) -> dict:
        with self.store.session() as session:
            rows = session.scalars(select(OncallShift).order_by(OncallShift.role)).all()
            stamp = now()
            return {
                "captured_at": stamp,
                "shifts": [
                    {
                        "id": row.id,
                        "role": row.role,
                        "display_name": row.display_name,
                        "starts_at": row.starts_at,
                        "ends_at": row.ends_at,
                        "active": row.starts_at <= stamp <= row.ends_at,
                    }
                    for row in rows
                ],
            }

    def active_shift(self, role: str = "primary", session=None) -> OncallShift | None:
        def query(s):
            rows = s.scalars(
                select(OncallShift).where(OncallShift.role == role).order_by(OncallShift.starts_at)
            ).all()
            stamp = now()
            active = [r for r in rows if r.starts_at <= stamp <= r.ends_at]
            return active[0] if active else None

        if session is not None:
            return query(session)
        with self.store.session() as session_:
            return query(session_)

    @staticmethod
    def _view(row: IncidentAssignment, stamp: str) -> dict:
        due = _parse(row.sla_due_at)
        current = _parse(stamp)
        remaining = None
        if due is not None and current is not None:
            remaining = int((due - current).total_seconds())
        return {
            "id": row.id,
            "incident_id": row.incident_id,
            "assignee": row.assignee,
            "role": row.role,
            "state": row.state,
            "assigned_at": row.assigned_at,
            "acked_at": row.acked_at,
            "escalated_at": row.escalated_at,
            "sla_due_at": row.sla_due_at,
            "sla_remaining_s": remaining,
            "overdue": bool(
                remaining is not None and remaining < 0 and row.state in {"ASSIGNED", "ACKED"}
            ),
            "note": row.note,
        }

    def assignments(self, incident_id: str, session=None) -> list[dict]:
        def query(s):
            rows = s.scalars(
                select(IncidentAssignment)
                .where(IncidentAssignment.incident_id == incident_id)
                .order_by(IncidentAssignment.assigned_at)
            ).all()
            stamp = now()
            return [self._view(row, stamp) for row in rows]

        if session is not None:
            return query(session)
        with self.store.session() as session_:
            return query(session_)

    def latest_owner(self, incident_id: str, session) -> IncidentAssignment | None:
        rows = session.scalars(
            select(IncidentAssignment)
            .where(
                IncidentAssignment.incident_id == incident_id, IncidentAssignment.role == "owner"
            )
            .order_by(IncidentAssignment.assigned_at)
        ).all()
        return rows[-1] if rows else None

    def _insert_assignment(
        self, session, incident_id: str, display_name: str, severity: str, note: str = ""
    ) -> IncidentAssignment:
        stamp = now()
        due = (
            datetime.fromisoformat(stamp) + timedelta(seconds=self._sla_seconds(severity))
        ).isoformat()
        row = IncidentAssignment(
            id=new_id("assign"),
            incident_id=incident_id,
            assignee=display_name,
            role="owner",
            state="ASSIGNED",
            assigned_at=stamp,
            sla_due_at=due,
            note=note,
        )
        session.add(row)
        session.flush()
        return row

    def assign_on_create(self, incident_id: str, severity: str = "P2") -> dict | None:
        """工单创建即派给当前一线值班；无班次时返回 None（不伪造派单）。"""
        with self.store.session() as session, session.begin():
            existing = self.latest_owner(incident_id, session)
            if existing is not None:
                return self._view(existing, now())
            shift = self.active_shift("primary", session)
            if shift is None:
                return None
            row = self._insert_assignment(session, incident_id, shift.display_name, severity)
            payload = self._view(row, now())
            self.store.audit(session, incident_id, "assignment", {**payload, "action": "auto"})
            return payload

    def manual_assign(
        self, incident_id: str, assignee: str | None = None, severity: str = "P2", note: str = ""
    ) -> dict:
        with self.store.session() as session, session.begin():
            self.store.require(session, incident_id)
            name = (assignee or "").strip()
            if not name:
                shift = self.active_shift("secondary", session) or self.active_shift(
                    "primary", session
                )
                if shift is None:
                    raise DomainError("NO_ACTIVE_SHIFT", "当前没有可用的值班席位", 409)
                name = shift.display_name
            row = self._insert_assignment(session, incident_id, name, severity, note)
            payload = self._view(row, now())
            self.store.audit(session, incident_id, "assignment", {**payload, "action": "manual"})
            return payload

    def ack(self, incident_id: str) -> dict:
        with self.store.session() as session, session.begin():
            self.store.require(session, incident_id)
            row = self.latest_owner(incident_id, session)
            if row is None:
                raise DomainError("NOT_ASSIGNED", "该工单尚未派单，无法接单", 409)
            if row.state == "ACKED":
                return {**self._view(row, now()), "reused": True}
            if row.state not in {"ASSIGNED"}:
                raise DomainError("INVALID_ASSIGNMENT_STATE", "当前指派状态不允许接单", 409)
            row.state = "ACKED"
            row.acked_at = now()
            payload = self._view(row, now())
            self.store.audit(session, incident_id, "assignment", {**payload, "action": "ack"})
            return payload

    def escalate(self, incident_id: str, note: str = "") -> dict:
        with self.store.session() as session, session.begin():
            self.store.require(session, incident_id)
            row = self.latest_owner(incident_id, session)
            if row is None:
                raise DomainError("NOT_ASSIGNED", "该工单尚未派单，无法升级", 409)
            if row.state in {"ESCALATED", "CLOSED"}:
                raise DomainError("INVALID_ASSIGNMENT_STATE", "当前指派已升级或关闭", 409)
            row.state = "ESCALATED"
            row.escalated_at = now()
            shift = self.active_shift("secondary", session)
            if shift is None:
                raise DomainError("NO_ACTIVE_SHIFT", "当前没有可用的二线值班席位", 409)
            new_row = self._insert_assignment(
                session,
                incident_id,
                shift.display_name,
                "P1",
                note or f"由 {row.assignee} 升级",
            )
            payload = {"previous": self._view(row, now()), "current": self._view(new_row, now())}
            self.store.audit(session, incident_id, "assignment", {"action": "escalate", **payload})
            return payload

    def summary(self, incident_id: str, severity: str = "P2") -> dict:
        rows = self.assignments(incident_id)
        current = None
        for row in reversed(rows):
            if row["role"] == "owner":
                current = row
                break
        return {"current": current, "history": rows, "severity": severity}


__all__ = ["OncallService"]
