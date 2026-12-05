"""布控规则/命中（批 3）。

🔴 站内研判提醒：只读派生人员索引，写 `control_rules / control_hits`；
⛔ 下发警综/卡口，⛔ 自动改变人员状态，所有命中必须人工签收/处置。
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timedelta

__all__ = [
    "RULE_TEMPLATES",
    "control_stats",
    "create_rule",
    "delete_rule",
    "evaluate_rules",
    "export_hits",
    "list_hits",
    "list_rules",
    "preview_rule",
    "list_rule_revisions",
    "rollback_rule",
    "update_hit",
    "update_hits_bulk",
    "update_rule",
]

logger = logging.getLogger(__name__)

RULE_TEMPLATES: tuple[dict, ...] = (
    {"key": "wanted", "name": "在逃人员", "rule_type": "person",
     "config": {"signals": ["wanted"], "risk_levels": ["high"]},
     "note": "命中风险信号「在逃」"},
    {"key": "prior_repeat", "name": "前科人员再次涉案",
     "rule_type": "person",
     "config": {"signals": ["prior_record"], "min_case_count": 2},
     "note": "有前科且至少涉及 2 起案件"},
    {"key": "multi_case", "name": "多次涉案", "rule_type": "person",
     "config": {"min_case_count": 3},
     "note": "涉及 3 起及以上案件"},
    {"key": "cross_district", "name": "跨区流窜", "rule_type": "person",
     "config": {"signals": ["cross_district"]},
     "note": "命中风险信号「跨区流窜」"},
    {"key": "gang_core", "name": "团伙核心", "rule_type": "person",
     "config": {"signals": ["role_organizer", "role_card", "role_driver"]},
     "note": "团伙组织者/卡农/车手"},
    {"key": "high_risk", "name": "高风险人员", "rule_type": "person",
     "config": {"risk_levels": ["high"]},
     "note": "规则风险等级=高"},
    {"key": "confirmed", "name": "已确认重点人员", "rule_type": "watch",
     "config": {"watch_statuses": ["confirmed"]},
     "note": "人工确认为重点人员"},
)
_TEMPLATE_BY_KEY = {item["key"]: item for item in RULE_TEMPLATES}
HIT_STATUSES = ("new", "acknowledged", "handled", "dismissed")
SIGNAL_CATALOG = (
    {"key": "prior_record", "label": "前科"},
    {"key": "wanted", "label": "在逃"},
    {"key": "role_organizer", "label": "团伙组织者"},
    {"key": "role_card", "label": "卡农"},
    {"key": "role_driver", "label": "车手"},
    {"key": "multi_case", "label": "多次涉案"},
    {"key": "cross_type", "label": "跨类型作案"},
    {"key": "cross_district", "label": "跨区流窜"},
    {"key": "high_risk_account", "label": "高危账户"},
    {"key": "crime_device", "label": "作案设备"},
    {"key": "identity_pending", "label": "身份待核"},
    {"key": "repeat_victim", "label": "重复受害"},
)
_SIGNAL_KEYS = {item["key"] for item in SIGNAL_CATALOG}


def _session():
    from ..models.base import get_meta_session

    return get_meta_session()


def _json(value, default):
    try:
        return json.loads(value or "")
    except (TypeError, ValueError):
        return default


def _rule_dict(row) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "rule_type": row.rule_type,
        "config": _json(row.config_json, {}),
        "enabled": bool(row.enabled),
        "priority": int(row.priority or 0),
        "cooldown_hours": int(row.cooldown_hours or 24),
        "note": row.note,
        "updated_by": row.updated_by,
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


def list_rules(tenant_id: str, datasource_id: str) -> dict:
    from sqlalchemy import func

    from ..models.control import ControlHit, ControlRule

    session = _session()
    try:
        rows = (session.query(ControlRule)
                .filter(ControlRule.tenant_id == tenant_id,
                        ControlRule.datasource_id == datasource_id)
                .order_by(ControlRule.priority.desc(),
                          ControlRule.created_at.asc()).all())
        counts = dict(
            session.query(ControlHit.rule_id, func.count(ControlHit.id))
            .filter(ControlHit.tenant_id == tenant_id,
                    ControlHit.datasource_id == datasource_id)
            .group_by(ControlHit.rule_id).all())
        status_counts: dict[str, dict[str, int]] = {}
        for rule_id, state, n in (
                session.query(ControlHit.rule_id, ControlHit.status,
                              func.count(ControlHit.id))
                .filter(ControlHit.tenant_id == tenant_id,
                        ControlHit.datasource_id == datasource_id)
                .group_by(ControlHit.rule_id, ControlHit.status).all()):
            status_counts.setdefault(rule_id, {})[state] = int(n)
        items = []
        for row in rows:
            item = _rule_dict(row)
            item["hit_count"] = int(counts.get(row.id, 0))
            item["hit_status_counts"] = status_counts.get(row.id, {})
            items.append(item)
        return {"items": items, "templates": list(RULE_TEMPLATES),
                "signal_options": list(SIGNAL_CATALOG),
                "risk_levels": ["high", "medium", "low"],
                "watch_statuses": ["confirmed", "candidate", "excluded", "none"],
                "roles": ["suspect", "victim"]}
    finally:
        session.close()


def control_stats(tenant_id: str, datasource_id: str, *,
                  days: int = 14) -> dict:
    """布控概览：状态分布、近 N 天新增、规则命中排行、最久待处置。"""
    from ..models.control import ControlHit, ControlRule

    days = max(1, min(90, int(days or 14)))
    now = datetime.now()  # noqa: DTZ005
    since = (now - timedelta(days=days - 1)).date()
    session = _session()
    try:
        rows = (session.query(ControlHit)
                .filter(ControlHit.tenant_id == tenant_id,
                        ControlHit.datasource_id == datasource_id).all())
        summary = {state: 0 for state in HIT_STATUSES}
        daily = {}
        oldest_pending = None
        per_rule = {}
        for h in rows:
            state = h.status if h.status in HIT_STATUSES else "new"
            summary[state] = summary.get(state, 0) + 1
            created = h.created_at
            if created is not None:
                day = created.date()
                if day >= since:
                    key = day.isoformat()
                    daily[key] = daily.get(key, 0) + 1
            if state in ("new", "acknowledged") and created is not None:
                if oldest_pending is None or created < oldest_pending:
                    oldest_pending = created
            bucket = per_rule.setdefault(h.rule_id, {"hit_count": 0,
                                                     "open_count": 0,
                                                     "handled_count": 0})
            bucket["hit_count"] += 1
            if state in ("new", "acknowledged"):
                bucket["open_count"] += 1
            elif state == "handled":
                bucket["handled_count"] += 1
        rules = (session.query(ControlRule)
                 .filter(ControlRule.tenant_id == tenant_id,
                         ControlRule.datasource_id == datasource_id)
                 .order_by(ControlRule.created_at.asc()).all())
        rule_items = []
        for r in rules:
            b = per_rule.get(r.id) or {}
            rule_items.append({
                "id": r.id, "name": r.name, "enabled": bool(r.enabled),
                "hit_count": int(b.get("hit_count", 0)),
                "open_count": int(b.get("open_count", 0)),
                "handled_count": int(b.get("handled_count", 0)),
            })
        rule_items.sort(key=lambda x: (-x["hit_count"], x["name"] or x["id"]))
        trend = []
        for i in range(days - 1, -1, -1):
            day = (now - timedelta(days=i)).date()
            trend.append({"date": day.isoformat(),
                          "count": daily.get(day.isoformat(), 0)})
        oldest_hours = 0
        if oldest_pending is not None:
            oldest_hours = max(
                0, int((now - oldest_pending).total_seconds() // 3600))
        return {
            "summary": summary,
            "total": len(rows),
            "trend": trend,
            "rules": rule_items,
            "pending_oldest_hours": oldest_hours,
            "window_days": days,
        }
    finally:
        session.close()


def _record_revision(session, tenant_id: str, datasource_id: str,
                     rule_id: str, action: str, before: dict, after: dict,
                     username: str, now: datetime) -> None:
    from ..models.control import ControlRuleRevision

    session.add(ControlRuleRevision(
        id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
        datasource_id=datasource_id, rule_id=rule_id, action=action,
        before_json=json.dumps(before or {}, ensure_ascii=False),
        after_json=json.dumps(after or {}, ensure_ascii=False),
        changed_by=username, created_at=now))


def list_rule_revisions(tenant_id: str, datasource_id: str,
                        rule_id: str, limit: int = 50) -> dict:
    from ..models.control import ControlRuleRevision

    limit = max(1, min(200, int(limit or 50)))
    session = _session()
    try:
        rows = (session.query(ControlRuleRevision)
                .filter(ControlRuleRevision.tenant_id == tenant_id,
                        ControlRuleRevision.datasource_id == datasource_id,
                        ControlRuleRevision.rule_id == rule_id)
                .order_by(ControlRuleRevision.created_at.desc())
                .limit(limit).all())
        return {"items": [{
            "id": row.id, "action": row.action,
            "before": _json(row.before_json, {}),
            "after": _json(row.after_json, {}),
            "changed_by": row.changed_by,
            "created_at": row.created_at.isoformat() if row.created_at else "",
        } for row in rows]}
    finally:
        session.close()


def rollback_rule(tenant_id: str, datasource_id: str, rule_id: str,
                  revision_id: str, *, username: str = "") -> dict:
    """把规则恢复到某条历史记录的状态；删除记录用删除前快照重建。"""
    from ..models.control import ControlRule, ControlRuleRevision

    session = _session()
    try:
        rev = (session.query(ControlRuleRevision)
               .filter(ControlRuleRevision.tenant_id == tenant_id,
                       ControlRuleRevision.datasource_id == datasource_id,
                       ControlRuleRevision.rule_id == rule_id,
                       ControlRuleRevision.id == revision_id).first())
        if rev is None:
            raise ValueError("规则历史记录不存在")
        target = _json(rev.after_json, {})
        if not target:
            target = _json(rev.before_json, {})
        if not target or not target.get("name") or not target.get("rule_type"):
            raise ValueError("这条历史没有可恢复的规则状态")
        row = (session.query(ControlRule)
               .filter(ControlRule.tenant_id == tenant_id,
                       ControlRule.datasource_id == datasource_id,
                       ControlRule.id == rule_id).first())
        before = _rule_dict(row) if row is not None else {}
        if row is None:
            row = ControlRule(
                id=rule_id, tenant_id=tenant_id, datasource_id=datasource_id,
                created_by=username, created_at=datetime.now())  # noqa: DTZ005
            session.add(row)
        row.name = str(target.get("name") or row.name or "")[:128]
        row.rule_type = str(target.get("rule_type") or row.rule_type or "person")
        row.config_json = json.dumps(target.get("config") or {},
                                     ensure_ascii=False)
        row.enabled = bool(target.get("enabled", True))
        row.priority = max(0, min(9999, int(target.get("priority") or 0)))
        row.cooldown_hours = max(0, min(24 * 30,
                                        int(target.get("cooldown_hours") or 0)))
        row.note = str(target.get("note") or row.note or "")[:255]
        row.updated_by = username
        now = datetime.now()  # noqa: DTZ005
        row.updated_at = now
        _record_revision(session, tenant_id, datasource_id, rule_id,
                         "rollback", before, _rule_dict(row), username, now)
        session.commit()
        return _rule_dict(row)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def create_rule(tenant_id: str, datasource_id: str, *,
                template: str, name: str = "", cooldown_hours: int = 24,
                priority: int = 0, username: str = "") -> dict:
    from ..models.control import ControlRule

    tpl = _TEMPLATE_BY_KEY.get(str(template or ""))
    if tpl is None:
        raise ValueError("未知布控模板")
    now = datetime.now()  # noqa: DTZ005
    session = _session()
    try:
        row = ControlRule(
            id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
            datasource_id=datasource_id,
            name=str(name or tpl["name"]).strip()[:128] or tpl["name"],
            rule_type=tpl["rule_type"],
            config_json=json.dumps(tpl["config"], ensure_ascii=False),
            enabled=True, priority=max(0, min(9999, int(priority or 0))),
            cooldown_hours=max(0, min(24 * 30, int(cooldown_hours or 24))),
            note=str(tpl.get("note") or "")[:255],
            created_by=username, updated_by=username,
            created_at=now, updated_at=now)
        session.add(row)
        _record_revision(session, tenant_id, datasource_id, row.id,
                         "create", {}, _rule_dict(row), username, now)
        session.commit()
        return _rule_dict(row)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def update_rule(tenant_id: str, datasource_id: str, rule_id: str, *,
                name: str | None = None, enabled: bool | None = None,
                cooldown_hours: int | None = None, note: str | None = None,
                signals: list[str] | None = None,
                risk_levels: list[str] | None = None,
                watch_statuses: list[str] | None = None,
                roles: list[str] | None = None,
                min_case_count: int | None = None,
                priority: int | None = None,
                exclusive: bool | None = None,
                username: str = "") -> dict:
    from ..models.control import ControlRule

    session = _session()
    try:
        row = (session.query(ControlRule)
               .filter(ControlRule.tenant_id == tenant_id,
                       ControlRule.datasource_id == datasource_id,
                       ControlRule.id == rule_id).first())
        if row is None:
            raise ValueError("布控规则不存在")
        before = _rule_dict(row)
        if name is not None:
            row.name = str(name).strip()[:128] or row.name
        if enabled is not None:
            row.enabled = bool(enabled)
        if cooldown_hours is not None:
            row.cooldown_hours = max(0, min(24 * 30, int(cooldown_hours)))
        if priority is not None:
            row.priority = max(0, min(9999, int(priority)))
        if note is not None:
            row.note = str(note)[:255]
        config = _json(row.config_json, {})
        if signals is not None:
            picked = [str(x) for x in signals if str(x) in _SIGNAL_KEYS]
            config["signals"] = picked
        if risk_levels is not None:
            config["risk_levels"] = [
                x for x in risk_levels if x in ("high", "medium", "low")]
        if watch_statuses is not None:
            config["watch_statuses"] = [
                x for x in watch_statuses
                if x in ("confirmed", "candidate", "excluded", "none")]
        if roles is not None:
            config["roles"] = [x for x in roles if x in ("suspect", "victim")]
        if min_case_count is not None:
            value = max(0, min(9999, int(min_case_count)))
            if value:
                config["min_case_count"] = value
            else:
                config.pop("min_case_count", None)
        if exclusive is not None:
            if exclusive:
                config["exclusive"] = True
            else:
                config.pop("exclusive", None)
        row.config_json = json.dumps(config, ensure_ascii=False)
        row.updated_by = username
        now = datetime.now()  # noqa: DTZ005
        row.updated_at = now
        _record_revision(session, tenant_id, datasource_id, rule_id,
                         "update", before, _rule_dict(row), username, now)
        session.commit()
        return _rule_dict(row)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def delete_rule(tenant_id: str, datasource_id: str, rule_id: str,
                *, username: str = "") -> bool:
    from ..models.control import ControlHit, ControlRule

    session = _session()
    try:
        row = (session.query(ControlRule)
               .filter(ControlRule.tenant_id == tenant_id,
                       ControlRule.datasource_id == datasource_id,
                       ControlRule.id == rule_id).first())
        if row is None:
            return False
        now = datetime.now()  # noqa: DTZ005
        _record_revision(session, tenant_id, datasource_id, rule_id,
                         "delete", _rule_dict(row), {}, username, now)
        # 规则删除，命中保留为历史；页面按规则名找不到时显示 rule_id。
        session.delete(row)
        session.commit()
        return True
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _exclusive(rule) -> bool:
    return bool(_json(rule.config_json, {}).get("exclusive"))


def _match(rule, person: dict) -> bool:
    config = _json(rule.config_json, {})
    if rule.rule_type == "watch":
        statuses = set(config.get("watch_statuses") or ["confirmed"])
        return person.get("watch_status") in statuses
    signals = set(config.get("signals") or [])
    if signals:
        hit_keys = {s.get("key") for s in person.get("risk_signals") or []}
        if not (signals & hit_keys):
            return False
    levels = set(config.get("risk_levels") or [])
    if levels and person.get("risk_level") not in levels:
        return False
    statuses = set(config.get("watch_statuses") or [])
    if statuses and person.get("watch_status") not in statuses:
        return False
    roles = set(config.get("roles") or [])
    if roles and not (roles & set(person.get("role_flags") or [])):
        return False
    min_cases = int(config.get("min_case_count") or 0)
    if min_cases and int(person.get("case_count") or 0) < min_cases:
        return False
    return True


def _send_hit_notice(tenant_id: str, *, rule_name: str, owner: str,
                     hit_id: str, person_name: str, case_ids: list[str],
                     hit_count: int, risk_level: str) -> None:
    """站内铃铛通知；失败只记日志，⛔ 不影响命中落库。"""
    if not owner:
        return
    from ..alerts.inbox import InboxItem, NotificationInbox

    key_body = ",".join(sorted(case_ids))
    dedupe = "control:" + hit_id + ":" + hashlib.sha1(
        (key_body + "|" + str(hit_count)).encode("utf-8")).hexdigest()[:12]
    item = InboxItem(
        tenant_id=tenant_id, owner=owner, kind="control_hit",
        task_id="", ref_id=hit_id,
        title="布控命中：" + (rule_name or "规则"),
        body=(person_name or "未具名") + " · 风险 " + (risk_level or "none") +
             " · 命中 " + str(len(case_ids)) + " 起案件；请到「重点人员与布控」处置。",
        dedupe_key=dedupe)
    try:
        NotificationInbox(tenant_id, owner).add(item)
    except Exception as e:  # noqa: BLE001
        logger.warning("布控命中通知写入失败（%s）：%s", hit_id, e)


def evaluate_rules(tenant_id: str, datasource_id: str,
                   username: str = "") -> dict:
    from ..models.control import ControlHit, ControlRule
    from ..models.personnel import PersonnelCaseLink

    from .personnel_store import all_person_briefs

    people = [
        p for p in all_person_briefs(tenant_id, datasource_id)
        if p.get("watch_status") in ("confirmed", "candidate")
    ]
    now = datetime.now()  # noqa: DTZ005
    session = _session()
    try:
        rules = (session.query(ControlRule)
                 .filter(ControlRule.tenant_id == tenant_id,
                         ControlRule.datasource_id == datasource_id,
                         ControlRule.enabled.is_(True))
                 .order_by(ControlRule.priority.desc(),
                           ControlRule.created_at.asc()).all())
        if not rules or not people:
            return {"evaluated": len(people), "rules": len(rules),
                    "new": 0, "updated": 0, "skipped": 0}
        person_ids = [p["id"] for p in people]
        cases: dict[str, list[str]] = {}
        for link in (session.query(PersonnelCaseLink)
                     .filter(PersonnelCaseLink.person_id.in_(person_ids))
                     .all()):
            cases.setdefault(link.person_id, []).append(link.case_id)
        existing = {(h.rule_id, h.person_id): h
                    for h in session.query(ControlHit)
                    .filter(ControlHit.tenant_id == tenant_id,
                            ControlHit.datasource_id == datasource_id).all()}
        # 互斥规则：同一人员命中多条时，只保留优先级最高的互斥规则；
        # 没有互斥命中时仍保留全部普通命中。
        allowed: dict[str, set[str]] = {}
        exclusive_winner: dict[str, str] = {}
        for person in people:
            matched = [rule for rule in rules if _match(rule, person)]
            exclusive = [rule for rule in matched if _exclusive(rule)]
            if exclusive:
                winner = max(exclusive, key=lambda r: int(r.priority or 0))
                matched = [winner]
                exclusive_winner[person["id"]] = winner.id
            allowed[person["id"]] = {rule.id for rule in matched}
        # 规则改成互斥后，旧的无主 active 命中不再保留（已处理/已排除留历史）。
        # 同时：人员已不在列管池（撤管/暂不具备条件）⇒ 收回未处置命中，
        # 避免布控面继续对非列管人员报警；已处理/已排除保留历史。
        pool_ids = {p["id"] for p in people}
        for (rule_id, person_id), hit in list(existing.items()):
            if person_id not in pool_ids and hit.status in (
                    "new", "acknowledged"):
                session.delete(hit)
                existing.pop((rule_id, person_id), None)
                continue
            if (person_id in exclusive_winner
                    and rule_id != exclusive_winner[person_id]
                    and hit.status in ("new", "acknowledged")):
                session.delete(hit)
                existing.pop((rule_id, person_id), None)
        created = updated = skipped = 0
        notices: list[dict] = []
        for rule in rules:
            cooldown = timedelta(hours=max(0, int(rule.cooldown_hours or 0)))
            for person in people:
                if rule.id not in allowed.get(person["id"], set()):
                    continue
                key = (rule.id, person["id"])
                hit = existing.get(key)
                case_ids = sorted(set(cases.get(person["id"], [])))
                notify = False
                if hit is not None and hit.status in ("handled", "dismissed"):
                    last = hit.updated_at or hit.created_at
                    if last and now - last < cooldown:
                        skipped += 1
                        continue
                    old_cases = set(_json(hit.case_ids_json, []))
                    if not (set(case_ids) - old_cases):
                        skipped += 1
                        continue
                    notify = True
                evidence = {
                    "risk_level": person.get("risk_level"),
                    "watch_status": person.get("watch_status"),
                    "case_count": person.get("case_count"),
                    "last_case_time": person.get("last_case_time"),
                    "signals": person.get("risk_signals") or [],
                }
                if hit is None:
                    hit = ControlHit(
                        id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                        datasource_id=datasource_id, rule_id=rule.id,
                        person_id=person["id"], status="new",
                        created_at=now)
                    session.add(hit)
                    existing[key] = hit
                    created += 1
                    notify = True
                else:
                    updated += 1
                    if hit.status in ("handled", "dismissed"):
                        hit.status = "new"
                        hit.note = ""
                        hit.handled_by = ""
                hit.person_name = person.get("name") or ""
                hit.id_card_mask = person.get("id_card_mask") or ""
                hit.risk_level = person.get("risk_level") or "none"
                hit.watch_status = person.get("watch_status") or "none"
                hit.evidence_json = json.dumps(evidence, ensure_ascii=False)
                hit.case_ids_json = json.dumps(case_ids, ensure_ascii=False)
                hit.hit_count = int(hit.hit_count or 0) + 1
                hit.last_seen_at = now
                hit.updated_at = now
                if notify:
                    notices.append({
                        "owner": str(rule.created_by or username or ""),
                        "rule_name": rule.name,
                        "hit_id": hit.id,
                        "person_name": hit.person_name,
                        "case_ids": case_ids,
                        "hit_count": hit.hit_count,
                        "risk_level": hit.risk_level,
                    })
        session.commit()
        # 通知在命中提交后发；单条失败不阻断评估。
        for notice in notices:
            _send_hit_notice(tenant_id, **notice)
        return {"evaluated": len(people), "rules": len(rules),
                "new": created, "updated": updated, "skipped": skipped,
                "notified": len(notices)}
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def preview_rule(tenant_id: str, datasource_id: str, *,
                 signals: list[str] | None = None,
                 risk_levels: list[str] | None = None,
                 watch_statuses: list[str] | None = None,
                 roles: list[str] | None = None,
                 min_case_count: int = 0,
                 limit: int = 20) -> dict:
    """保存前试跑：只读人员索引，返回预计命中人数与样例；⛔ 不写命中。"""
    from types import SimpleNamespace

    from .personnel_store import all_person_briefs

    config = {}
    if signals is not None:
        config["signals"] = [x for x in signals if x in _SIGNAL_KEYS]
    if risk_levels is not None:
        config["risk_levels"] = [
            x for x in risk_levels if x in ("high", "medium", "low")]
    if watch_statuses is not None:
        config["watch_statuses"] = [
            x for x in watch_statuses
            if x in ("confirmed", "candidate", "excluded", "none")]
    if roles is not None:
        config["roles"] = [x for x in roles if x in ("suspect", "victim")]
    if int(min_case_count or 0) > 0:
        config["min_case_count"] = int(min_case_count)
    rule = SimpleNamespace(rule_type="person",
                           config_json=json.dumps(config, ensure_ascii=False))
    people = [
        p for p in all_person_briefs(tenant_id, datasource_id)
        if p.get("watch_status") in ("confirmed", "candidate")
    ]
    matched = [p for p in people if _match(rule, p)]
    return {
        "matched": len(matched),
        "total": len(people),
        "sample": [{
            "id": p["id"], "name": p.get("name") or "",
            "id_card_mask": p.get("id_card_mask") or "",
            "case_count": p.get("case_count") or 0,
            "risk_level": p.get("risk_level") or "none",
        } for p in matched[:max(1, min(100, int(limit or 20)))]],
    }


def list_hits(tenant_id: str, datasource_id: str, *,
              status: str = "", rule_id: str = "", query: str = "",
              limit: int = 200) -> dict:
    from sqlalchemy import or_

    from ..models.control import ControlHit, ControlRule
    from ..models.personnel import PersonnelCaseLink

    limit = max(1, min(5000, int(limit or 200)))
    session = _session()
    try:
        q = (session.query(ControlHit)
             .filter(ControlHit.tenant_id == tenant_id,
                     ControlHit.datasource_id == datasource_id))
        if status in HIT_STATUSES:
            q = q.filter(ControlHit.status == status)
        rule_id = str(rule_id or "").strip()
        if rule_id:
            q = q.filter(ControlHit.rule_id == rule_id)
        text = str(query or "").strip()
        if text:
            like = "%" + text + "%"
            q = q.filter(or_(ControlHit.person_name.like(like),
                             ControlHit.id_card_mask.like(like),
                             ControlHit.note.like(like)))
        total = q.count()
        rows = (q.order_by(ControlHit.updated_at.desc())
                .limit(limit).all())
        rule_rows = (session.query(ControlRule)
                     .filter(ControlRule.tenant_id == tenant_id,
                             ControlRule.datasource_id == datasource_id)
                     .all())
        rules = {r.id: r.name for r in rule_rows}
        # 命中详情要能看到“为什么命中”对应的案件；只回脱敏后的案件摘要字段。
        person_ids = [h.person_id for h in rows]
        cases_by_person: dict[str, list[dict]] = {}
        if person_ids:
            for link in (session.query(PersonnelCaseLink)
                         .filter(PersonnelCaseLink.person_id.in_(person_ids))
                         .order_by(PersonnelCaseLink.case_time.desc())
                         .all()):
                cases_by_person.setdefault(link.person_id, []).append({
                    "case_id": link.case_id,
                    "case_name": link.case_name,
                    "case_type": link.case_type,
                    "role": link.role,
                    "case_time": (link.case_time.isoformat()
                                  if link.case_time else ""),
                    "district": link.district,
                    "amount": float(link.amount or 0),
                    "arrest_status": int(link.arrest_status or -1),
                })
        summary = {}
        for state in HIT_STATUSES:
            summary[state] = (session.query(ControlHit)
                              .filter(ControlHit.tenant_id == tenant_id,
                                      ControlHit.datasource_id == datasource_id,
                                      ControlHit.status == state).count())
        return {
            "items": [{
                "id": h.id, "rule_id": h.rule_id,
                "rule_name": rules.get(h.rule_id, h.rule_id),
                "person_id": h.person_id, "person_name": h.person_name,
                "id_card_mask": h.id_card_mask, "status": h.status,
                "risk_level": h.risk_level, "watch_status": h.watch_status,
                "evidence": _json(h.evidence_json, {}),
                "case_ids": _json(h.case_ids_json, []),
                "cases": cases_by_person.get(h.person_id, [])[:20],
                "hit_count": int(h.hit_count or 0), "note": h.note,
                "assigned_to": h.assigned_to,
                "handled_by": h.handled_by,
                "created_at": h.created_at.isoformat() if h.created_at else "",
                "last_seen_at": h.last_seen_at.isoformat() if h.last_seen_at else "",
            } for h in rows],
            "summary": summary,
            "total": total,
            "rules": [{"id": r.id, "name": r.name}
                      for r in sorted(rule_rows, key=lambda x: x.name or "")],
        }
    finally:
        session.close()


def export_hits(tenant_id: str, datasource_id: str, *,
                status: str = "", rule_id: str = "",
                query: str = "", limit: int = 5000) -> dict:
    """处置台账 CSV 数据；复用 list_hits 的筛选与序列化，避免两套口径。"""
    labels = {"new": "新命中", "acknowledged": "已签收",
              "handled": "已处理", "dismissed": "已排除"}
    risks = {"high": "高风险", "medium": "中风险", "low": "低风险",
             "none": "无风险信号"}
    watches = {"confirmed": "重点人员", "candidate": "规则候选",
               "excluded": "已排除", "none": "普通"}
    out = list_hits(tenant_id, datasource_id, status=status,
                    rule_id=rule_id, query=query, limit=limit)
    headers = ["人员姓名", "证件号（脱敏）", "布控规则", "命中状态",
               "风险等级", "关注态", "命中次数", "命中案件", "指派处理人",
               "处置人", "最近命中时间", "创建时间", "处理备注"]
    rows = []
    for h in out["items"]:
        case_names = " | ".join(
            str(c.get("case_name") or c.get("case_id") or "")
            for c in (h.get("cases") or [])[:10])
        rows.append([
            h.get("person_name", ""), h.get("id_card_mask", ""),
            h.get("rule_name", ""),
            labels.get(h.get("status"), h.get("status", "")),
            risks.get(h.get("risk_level"), h.get("risk_level", "")),
            watches.get(h.get("watch_status"), h.get("watch_status", "")),
            h.get("hit_count", 0), case_names,
            h.get("assigned_to", ""), h.get("handled_by", ""),
            h.get("last_seen_at", ""), h.get("created_at", ""),
            h.get("note", ""),
        ])
    return {"headers": headers, "rows": rows, "count": len(rows),
            "total": out["total"],
            "truncated": max(0, int(out["total"]) - len(rows))}


def _rejudge_hit_persons(tenant_id: str, datasource_id: str,
                         person_ids, username: str) -> None:
    """命中处置结果回灌：重算这些人的四问（Q4 看未处置命中数）。

    🔴 只重算 listing 快照，⛔ 不改 `person_watches` 人工关注态。
    失败 fail-soft：命中状态已经落库，不能因为重判失败回滚处置动作。
    """
    try:
        from .personnel_store import rejudge_person
    except Exception as e:  # noqa: BLE001
        logger.warning("命中处置后重判不可用：%s", e)
        return

    for pid in {str(x) for x in (person_ids or []) if x}:
        try:
            rejudge_person(tenant_id, datasource_id, pid, username=username)
        except Exception as e:  # noqa: BLE001
            logger.warning("命中处置后重判人员失败（%s）：%s", pid, e)


def update_hits_bulk(tenant_id: str, datasource_id: str, hit_ids: list[str], *,
                     status: str, note: str = "",
                     username: str = "") -> dict:
    """批量处置命中；仍逐行写处理人/备注，返回实际更新数。"""
    from ..models.control import ControlHit

    state = str(status or "").strip()
    if state not in HIT_STATUSES:
        raise ValueError("命中状态必须是 new/acknowledged/handled/dismissed")
    ids = [str(x).strip() for x in (hit_ids or []) if str(x).strip()][:500]
    if not ids:
        return {"updated": 0, "ids": []}
    session = _session()
    try:
        rows = (session.query(ControlHit)
                .filter(ControlHit.tenant_id == tenant_id,
                        ControlHit.datasource_id == datasource_id,
                        ControlHit.id.in_(ids)).all())
        now = datetime.now()  # noqa: DTZ005
        for row in rows:
            row.status = state
            row.note = str(note or "")[:255]
            row.handled_by = username
            row.updated_at = now
        person_ids = {row.person_id for row in rows}
        hit_row_ids = [row.id for row in rows]
        session.commit()
        _rejudge_hit_persons(tenant_id, datasource_id, person_ids, username)
        return {"updated": len(rows), "ids": hit_row_ids}
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def update_hit(tenant_id: str, datasource_id: str, hit_id: str, *,
               status: str, note: str = "", assigned_to: str | None = None,
               username: str = "") -> dict:
    from ..models.control import ControlHit

    state = str(status or "").strip()
    if state not in HIT_STATUSES:
        raise ValueError("命中状态必须是 new/acknowledged/handled/dismissed")
    session = _session()
    try:
        row = (session.query(ControlHit)
               .filter(ControlHit.tenant_id == tenant_id,
                       ControlHit.datasource_id == datasource_id,
                       ControlHit.id == hit_id).first())
        if row is None:
            raise ValueError("布控命中不存在")
        row.status = state
        row.note = str(note or "")[:255]
        if assigned_to is not None:
            row.assigned_to = str(assigned_to or "").strip()[:64]
        row.handled_by = username
        row.updated_at = datetime.now()  # noqa: DTZ005
        person_id = row.person_id
        session.commit()
        _rejudge_hit_persons(tenant_id, datasource_id, [person_id], username)
        return {"id": row.id, "status": row.status, "note": row.note,
                "assigned_to": row.assigned_to}
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
