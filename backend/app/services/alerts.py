"""告警接入、模拟告警风暴、指纹去重与聚合（指挥中枢的数据入口）。

告警只是“怀疑”：alert group 不能直接宣称故障，转工单一律调用现有
Platform.inject（基线健康 + 故障实测确认门禁）。没有任何新的执行权限。
"""

from __future__ import annotations

import hashlib
import json
import threading

from sqlalchemy import select

from app.config import DomainError, Settings
from app.repositories.store import AlertGroup, AlertRow, AlertRule, Store
from app.schemas.domain import Scenario, new_id, now

SEVERITY_RANK = {"P1": 1, "P2": 2, "P3": 3}
PATTERNS = {
    "mysql_burst": "MYSQL_DOWN",
    "redis_burst": "REDIS_DOWN",
    "nginx_502_burst": "NGINX_502",
    "nginx_upstream_burst": "NGINX_UPSTREAM",
    "app_500_burst": "APP_HTTP_500",
    "dual_burst": "DUAL_MYSQL_REDIS",
}


def _worst_severity(values: list[str]) -> str:
    if not values:
        return "P3"
    return min(values, key=lambda s: SEVERITY_RANK.get(s, 9))


class AlertService:
    def __init__(self, settings: Settings, store: Store, oncall=None, platform=None):
        self.settings, self.store = settings, store
        self.oncall, self.platform = oncall, platform
        self.lock = threading.RLock()

    # ---- 序列化 ------------------------------------------------------------
    @staticmethod
    def alert_view(row: AlertRow) -> dict:
        return {
            "id": row.id,
            "fingerprint": row.fingerprint,
            "rule_id": row.rule_id,
            "source": row.source,
            "service": row.service,
            "title": row.title,
            "summary": row.summary,
            "severity": row.severity,
            "status": row.status,
            "count": row.count,
            "first_seen_at": row.first_seen_at,
            "last_seen_at": row.last_seen_at,
            "resolved_at": row.resolved_at,
            "group_id": row.group_id,
            "labels": row.labels_json or {},
        }

    @staticmethod
    def group_view(row: AlertGroup) -> dict:
        return {
            "id": row.id,
            "group_key": row.group_key,
            "title": row.title,
            "service": row.service,
            "severity": row.severity,
            "status": row.status,
            "alert_count": row.alert_count,
            "rule_count": row.rule_count,
            "first_seen_at": row.first_seen_at,
            "last_seen_at": row.last_seen_at,
            "suggested_scene": row.suggested_scene,
            "incident_id": row.incident_id,
            "summary": row.summary,
        }

    # ---- 规则与分组 ---------------------------------------------------------
    @staticmethod
    def _base_key(rule: AlertRule | None, alert: AlertRow) -> tuple[str, bool, str | None]:
        """返回 (group_key, is_noise, suggested_scene)。"""
        if rule is None:
            return f"svc:{alert.service or 'unknown'}:{alert.severity}", False, None
        if rule.source == "noise" or rule.signal == "noise":
            return f"noise:{rule.id}", True, None
        if rule.suggested_scene:
            return f"scene:{rule.suggested_scene}", False, rule.suggested_scene
        return f"svc:{rule.service or alert.service or 'unknown'}:{rule.severity}", False, None

    def _aggregate(self, session) -> None:
        """把当前 FIRING 的告警归组并回写组统计。

        分组键是稳定的：场景强规则 → scene:<场景>，噪声 → noise:<规则>，
        其余 → svc:<服务>:<级别>。同键只有 OPEN/NOISE 组会被复用；
        已 LINKED/CLOSED 的组绝不被改写。
        """
        rules = {row.id: row for row in session.scalars(select(AlertRule)).all()}
        active_groups = {
            row.id: row
            for row in session.scalars(
                select(AlertGroup).where(AlertGroup.status.in_(["OPEN", "NOISE"]))
            ).all()
        }
        by_key: dict[str, AlertGroup] = {}
        for row in sorted(active_groups.values(), key=lambda g: g.id):
            by_key.setdefault(row.group_key, row)
        alerts = session.scalars(
            select(AlertRow).where(AlertRow.status == "FIRING").order_by(AlertRow.first_seen_at)
        ).all()
        for alert in alerts:
            if alert.group_id and alert.group_id in active_groups:
                continue
            rule = rules.get(alert.rule_id) if alert.rule_id else None
            key, noise, _scene = self._base_key(rule, alert)
            group = by_key.get(key)
            if group is None:
                title = rule.name if rule else f"{alert.service or '未知'} 异常"
                group = AlertGroup(
                    id=new_id("agrp"),
                    group_key=key,
                    title=title,
                    service=(rule.service if rule else alert.service),
                    severity=(rule.severity if rule else alert.severity),
                    status="NOISE" if noise else "OPEN",
                    alert_count=0,
                    rule_count=0,
                    first_seen_at=alert.first_seen_at,
                    last_seen_at=alert.last_seen_at,
                    suggested_scene=None,
                    summary="",
                )
                session.add(group)
                session.flush()
                by_key[key] = group
                active_groups[group.id] = group
            alert.group_id = group.id
        # 回写所有 OPEN / NOISE 组的统计（数量是原始事件计数之和）
        for group in list(active_groups.values()):
            members = session.scalars(
                select(AlertRow)
                .where(AlertRow.group_id == group.id)
                .order_by(AlertRow.first_seen_at)
            ).all()
            if not members:
                continue
            member_rules = [rules.get(i.rule_id) for i in members if i.rule_id in rules]
            group.alert_count = sum(i.count for i in members)
            group.rule_count = len({i.rule_id or i.source for i in members})
            group.first_seen_at = min(i.first_seen_at for i in members)
            group.last_seen_at = max(i.last_seen_at for i in members)
            group.severity = _worst_severity(
                [i.severity for i in members] + [r.severity for r in member_rules if r is not None]
            )
            scenes = [
                r.suggested_scene for r in member_rules if r is not None and r.suggested_scene
            ]
            if scenes:
                group.suggested_scene = scenes[0]
            all_noise = all(
                (r is not None and (r.source == "noise" or r.signal == "noise"))
                for r in member_rules
            ) and len(member_rules) == len(members)
            group.status = "NOISE" if all_noise else "OPEN"
            group.service = group.service or next((i.service for i in members if i.service), None)
            if scenes and not group.title:
                group.title = f"{scenes[0]} 相关告警"
            group.summary = (
                f"{len(members)} 个指纹 / {group.alert_count} 条原始告警 / "
                f"{group.rule_count} 条规则 → 1 个告警组；级别 {group.severity}"
            )

    def _upsert_alert(
        self,
        session,
        *,
        fingerprint: str,
        rule: AlertRule | None,
        source: str,
        service: str | None,
        title: str,
        summary: str,
        severity: str,
        count: int,
        labels: dict,
        raw: dict | None = None,
    ) -> AlertRow:
        stamp = now()
        row = session.scalar(select(AlertRow).where(AlertRow.fingerprint == fingerprint))
        if row is None:
            row = AlertRow(
                id=new_id("alert"),
                fingerprint=fingerprint,
                rule_id=rule.id if rule else None,
                source=source,
                service=service,
                title=title,
                summary=summary,
                severity=severity,
                status="FIRING",
                count=count,
                first_seen_at=stamp,
                last_seen_at=stamp,
                labels_json=labels,
                raw_json=raw or {},
            )
            session.add(row)
        else:
            row.count += count
            row.last_seen_at = stamp
            row.status = "FIRING"
            row.resolved_at = None
            row.summary = summary or row.summary
        session.flush()
        return row

    # ---- 外部接入（批量）-----------------------------------------------------
    def ingest(self, batch: list[dict], key: str | None = None) -> dict:
        if not batch:
            raise DomainError("EMPTY_BATCH", "告警批次不能为空", 422)
        if len(batch) > 500:
            raise DomainError("BATCH_TOO_LARGE", "一次最多接入 500 条告警", 422)
        fingerprint = hashlib.sha256(
            json.dumps(batch, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        with self.lock, self.store.session() as session:
            if key:
                prev = self.store.receipt(session, key, "alerts:ingest", fingerprint)
                if prev:
                    return prev
        with self.lock, self.store.session() as session, session.begin():
            rules = {row.id: row for row in session.scalars(select(AlertRule)).all()}
            for raw in batch:
                source = str(raw.get("source") or "api")
                service = raw.get("service")
                rule_id = raw.get("rule_id")
                rule = rules.get(rule_id) if rule_id else None
                fp = str(
                    raw.get("fingerprint")
                    or hashlib.sha1(
                        json.dumps(
                            [source, service, raw.get("title"), raw.get("labels") or {}],
                            ensure_ascii=False,
                            sort_keys=True,
                        ).encode("utf-8")
                    ).hexdigest()
                )
                self._upsert_alert(
                    session,
                    fingerprint=fp,
                    rule=rule,
                    source=source,
                    service=service,
                    title=str(raw.get("title") or (rule.name if rule else "未命名告警"))[:240],
                    summary=str(raw.get("summary") or "")[:1000],
                    severity=str(raw.get("severity") or (rule.severity if rule else "P2")),
                    count=max(1, int(raw.get("count") or 1)),
                    labels=raw.get("labels") or {},
                    raw=raw.get("raw") or raw,
                )
            self._aggregate(session)
            response = self.overview(session)
            if key:
                self.store.save_receipt(session, key, "alerts:ingest", fingerprint, response)
            return response

    def simulate(
        self,
        pattern: str,
        count: int = 120,
        seed: int = 7,
        auto_link: bool = False,
        key: str | None = None,
    ) -> dict:
        """确定性合成告警风暴。

        - 70% 强规则、20% 辅助规则、10% 噪声；同一 fingerprint 重复只累加 count。
        - auto_link=True 时对场景组调用现有 Platform.inject（必须过基线/实测门禁）。
        """
        scenario_key = PATTERNS.get(pattern)
        if scenario_key is None:
            raise DomainError("UNKNOWN_PATTERN", f"未登记的告警风暴模式：{pattern}", 422)
        count = max(10, min(1000, int(count)))
        fp = f"simulate:{pattern}:{count}:{seed}"
        with self.lock, self.store.session() as session:
            if key:
                prev = self.store.receipt(session, key, "alerts:simulate", fp)
                if prev:
                    return prev
        with self.lock, self.store.session() as session, session.begin():
            rules = session.scalars(select(AlertRule)).all()
            scene_rules = [r for r in rules if r.suggested_scene == scenario_key]
            if not scene_rules:
                raise DomainError("ALERT_RULES_MISSING", "告警规则尚未播种", 503)
            scene_rules.sort(key=lambda r: (SEVERITY_RANK.get(r.severity, 9), r.id))
            primary = scene_rules[0]
            secondary = scene_rules[1] if len(scene_rules) > 1 else None
            noise_rules = [r for r in rules if r.source == "noise"]
            noise_count = max(2, round(count * 0.1))
            secondary_count = max(0, round(count * 0.2)) if secondary is not None else 0
            primary_count = max(1, count - noise_count - secondary_count)
            seed_labels = {"simulated": True, "pattern": pattern, "seed": seed}
            self._upsert_alert(
                session,
                fingerprint=f"sim:{pattern}:{primary.id}",
                rule=primary,
                source=primary.source,
                service=primary.service,
                title=primary.name,
                summary=f"{scenario_key} 强规则合成命中",
                severity=primary.severity,
                count=primary_count,
                labels=seed_labels,
            )
            if secondary is not None:
                self._upsert_alert(
                    session,
                    fingerprint=f"sim:{pattern}:{secondary.id}",
                    rule=secondary,
                    source=secondary.source,
                    service=secondary.service,
                    title=secondary.name,
                    summary="辅助症状（合成告警）",
                    severity=secondary.severity,
                    count=secondary_count,
                    labels=seed_labels,
                )
            # 噪声：按 seed 选一个噪声规则
            if noise_rules:
                chosen = noise_rules[seed % len(noise_rules)]
                self._upsert_alert(
                    session,
                    fingerprint=f"sim:{pattern}:noise:{chosen.id}",
                    rule=chosen,
                    source="noise",
                    service=chosen.service,
                    title=chosen.name,
                    summary="与主故障无关的噪声（应被隔离，不自动成单）",
                    severity=chosen.severity,
                    count=noise_count,
                    labels={**seed_labels, "noise": True},
                )
            self._aggregate(session)
            groups = session.scalars(
                select(AlertGroup).where(AlertGroup.status.in_(["OPEN", "NOISE"]))
            ).all()
            group = next(
                (g for g in groups if g.suggested_scene == scenario_key and g.status == "OPEN"),
                None,
            )
            if group is None:
                raise DomainError("ALERT_GROUP_MISSING", "告警聚合失败：找不到场景组", 500)
            raw_total = primary_count + secondary_count + noise_count
            response = {
                "pattern": pattern,
                "scenario": scenario_key,
                "seed": seed,
                "requested_count": count,
                "simulated_raw_count": raw_total,
                "group": self.group_view(group),
                "group_count": len(groups),
                "compression_ratio": round(1 - len(groups) / max(1, raw_total), 4),
                "incident_id": None,
            }
        if auto_link:
            # 幂等键在 request_receipts 里是全库主键：
            # 内部注入必须用派生键，避免与 simulate 自身冲突。
            link_key = (f"{key}-link" if key else f"auto-{new_id('k')}")[:120]
            converted = self.convert_to_incident(response["group"]["id"], key=link_key)
            response["incident_id"] = converted["incident_id"]
            response["group"] = converted.get("group", response["group"])
        with self.lock, self.store.session() as session, session.begin():
            if key:
                self.store.save_receipt(session, key, "alerts:simulate", fp, response)
        return response

    def convert_to_incident(self, group_id: str, key: str) -> dict:
        with self.lock:
            with self.store.session() as session:
                group = session.get(AlertGroup, group_id)
                if group is None:
                    raise DomainError("ALERT_GROUP_NOT_FOUND", "告警组不存在", 404)
                if group.incident_id:
                    return {
                        "group": self.group_view(group),
                        "incident_id": group.incident_id,
                        "already_linked": True,
                    }
                if group.status != "OPEN" or not group.suggested_scene:
                    raise DomainError(
                        "ALERT_GROUP_NOT_CONVERTIBLE",
                        "只有带可处置场景的 OPEN 告警组才能转工单；噪声或不支持的症状不能成单",
                        409,
                    )
                scenario = Scenario(group.suggested_scene)
            response = self.platform.inject(scenario, key)
            with self.store.session() as session, session.begin():
                group = session.get(AlertGroup, group_id)
                group.status = "LINKED"
                group.incident_id = response["incident_id"]
                payload = {
                    "action": "linked",
                    "group_id": group.id,
                    "incident_id": group.incident_id,
                    "scenario": group.suggested_scene,
                }
                self.store.audit(session, group.incident_id, "alert_group.linked", payload)
            if self.oncall is not None:
                try:
                    self.oncall.assign_on_create(response["incident_id"], group.severity)
                except Exception:
                    pass
            with self.store.session() as session:
                group = session.get(AlertGroup, group_id)
                out = {"group": self.group_view(group), "incident_id": response["incident_id"]}
            return out

    # ---- 查询 --------------------------------------------------------------
    def overview(self, session=None) -> dict:
        def read(s):
            groups = s.scalars(
                select(AlertGroup).order_by(AlertGroup.last_seen_at.desc()).limit(30)
            ).all()
            alerts = s.scalars(
                select(AlertRow).order_by(AlertRow.last_seen_at.desc()).limit(80)
            ).all()
            # 全局原始条数 = 全部告警 count 之和（包括已并组/已转工单）
            all_alerts = s.scalars(select(AlertRow)).all()
            total_events = sum(a.count for a in all_alerts)
            all_groups = s.scalars(select(AlertGroup)).all()
            return {
                "captured_at": now(),
                "total_alerts": total_events,
                "fingerprints": len(all_alerts),
                "group_count": len(all_groups),
                "compression_ratio": round(
                    1 - len([g for g in all_groups if g.alert_count]) / max(1, total_events), 4
                )
                if total_events
                else 0,
                "groups": [self.group_view(g) for g in groups],
                "alerts": [self.alert_view(a) for a in alerts],
            }

        if session is not None:
            return read(session)
        with self.store.session() as session_:
            return read(session_)

    def list_groups(self, status: str | None = None, limit: int = 50) -> list[dict]:
        with self.store.session() as session:
            query = select(AlertGroup).order_by(AlertGroup.last_seen_at.desc()).limit(limit)
            if status:
                query = query.where(AlertGroup.status == status)
            return [self.group_view(row) for row in session.scalars(query).all()]

    def list_alerts(self, group_id: str | None = None, limit: int = 200) -> list[dict]:
        with self.store.session() as session:
            query = select(AlertRow).order_by(AlertRow.last_seen_at.desc()).limit(limit)
            if group_id:
                query = query.where(AlertRow.group_id == group_id)
            return [self.alert_view(row) for row in session.scalars(query).all()]

    def group_for_incident(self, incident_id: str) -> dict | None:
        with self.store.session() as session:
            row = session.scalar(
                select(AlertGroup).where(AlertGroup.incident_id == incident_id).limit(1)
            )
            return self.group_view(row) if row else None

    def rules(self) -> list[dict]:
        with self.store.session() as session:
            rows = session.scalars(select(AlertRule).order_by(AlertRule.id)).all()
            return [
                {
                    "id": r.id,
                    "name": r.name,
                    "source": r.source,
                    "service": r.service,
                    "signal": r.signal,
                    "threshold": r.threshold,
                    "window_s": r.window_s,
                    "severity": r.severity,
                    "suggested_scene": r.suggested_scene,
                    "enabled": bool(r.enabled),
                }
                for r in rows
            ]


__all__ = ["AlertService", "PATTERNS", "SEVERITY_RANK"]
