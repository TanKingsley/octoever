"""重点人员主索引（批 1）：只读业务库 → 派生人员/案件/标识/关系。

## 口径

- **按 `(tenant_id, datasource_id)` 隔离**；暂不跨数据源合并。
- 自动归并只认：身份证精确；身份证缺失时，嫌疑人 `姓名+出生+性别` 记为
  `candidate`（档案标“身份待核”），⛔ 不把它当已确认身份。
- 姓名相同但身份证不同 ⇒ 两个人（重名硬负例）。
- 手机/账户/设备只做标识索引，⛔ 仅凭共享标识合并人员（卡农/车手会共用）。
- 所有写入都在元库派生表；⛔ 回写客户业务库。
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import text

__all__ = [
    "all_person_briefs",
    "delete_override",
    "dismiss_candidate",
    "export_personnel_rows",
    "get_person",
    "list_candidates",
    "list_overrides",
    "list_persons",
    "merge_persons",
    "split_person_row",
    "set_victim_watch",
    "get_sync_state",
    "profile_data",
    "rebuild_person_index",
    "refresh_person_index",
    "reveal_identifiers",
    "set_watch",
]

logger = logging.getLogger(__name__)

SUSPECT_FIELDS = (
    "suspect_id", "case_id", "name", "alias", "id_card", "phone", "gender",
    "birth", "native_place", "current_address", "suspect_role",
    "arrest_status", "involve_money", "remark", "prior_record", "occupation",
    "industry", "work_status", "family_status",
)
VICTIM_FIELDS = (
    "victim_id", "case_id", "name", "id_card", "phone", "age", "gender",
    "address", "loss_money", "report_time", "occupation", "is_alone",
    "victim_desc",
)
CASE_FIELDS = (
    "case_id", "case_type", "case_name", "happen_time", "file_time",
    "total_loss_money", "police_unit", "crime_address", "district", "street",
    "case_status",
)
RELATION_LABELS = {
    1: "同乡", 2: "亲属", 3: "同案", 4: "上下线", 5: "同行", 6: "资金往来",
}
#: 业务库的文本列默认多为 `''`，`COUNT(col)` 会把空串算成已填 ⇒ 体检虚高。
_TEXT_FILL_COLS = {
    "name", "alias", "id_card", "phone", "native_place", "current_address",
    "occupation", "industry", "work_status", "family_status", "address",
    "case_name", "crime_address", "district", "street", "police_unit",
    "account_no", "register_phone", "imei", "mac_addr", "card_no",
    "bank_name", "source", "relation_type", "victim_desc",
}
#: 只属于 Q1（串并结构/案件次数）的信号。Q2 危害性只算本体信号，
#: ⛔ 这些键不再参与 Q2 定级（否则跨类型/跨区/多次涉案被双重计分）。
Q1_ONLY_SIGNAL_KEYS = {
    "multi_case", "cross_type", "cross_district",
    "identity_pending", "repeat_victim",
}

PROFILE_TABLES = {
    "case_info": ("case_id", "case_type", "happen_time", "file_time",
                  "police_unit", "crime_address", "total_loss_money",
                  "case_status", "district", "street"),
    "case_suspect": SUSPECT_FIELDS,
    "case_victim": VICTIM_FIELDS,
    "case_suspect_relation": ("relation_id", "case_id", "suspect_a_id",
                              "suspect_b_id", "relation_type", "confidence",
                              "source"),
    "case_account": ("account_id", "case_id", "suspect_id", "account_type",
                     "account_no", "register_phone", "risk_level"),
    "case_device": ("device_id", "case_id", "suspect_id", "device_type",
                    "imei", "mac_addr", "first_seen", "last_seen",
                    "is_control"),
    "case_bank_card": ("card_id", "case_id", "suspect_id", "card_no",
                       "bank_name", "risk_level"),
    "case_call_record": ("call_id", "case_id", "suspect_id", "caller_phone",
                         "callee_phone", "call_time", "duration_sec",
                         "call_type", "tower_location", "is_key_call"),
    "case_fund_flow": ("flow_id", "case_id", "suspect_id", "victim_id",
                       "transfer_money", "receive_account", "transfer_time"),
    "case_freeze_record": ("freeze_id", "case_id", "account_no",
                           "freeze_money", "freeze_time", "freeze_status"),
}


def _connector(tenant_id: str, datasource_id: str):
    from ..db import tenant_connector

    return tenant_connector.get_connector(
        tenant_id, datasource_id or None, None, None)


def _table_cols(engine, table: str) -> set[str]:
    from sqlalchemy import inspect
    from sqlalchemy.exc import SQLAlchemyError

    try:
        return {c["name"] for c in inspect(engine).get_columns(table)}
    except SQLAlchemyError:
        return set()


def _quote(engine, name: str) -> str:
    return engine.dialect.identifier_preparer.quote(str(name))


def _rows(engine, table: str, wanted: tuple[str, ...],
          required: tuple[str, ...] = ()) -> list[dict]:
    cols = _table_cols(engine, table)
    if not cols or any(name not in cols for name in required):
        return []
    picked = [name for name in wanted if name in cols]
    if not picked:
        return []
    select = ", ".join(_quote(engine, name) for name in picked)
    where = " WHERE delete_mark = 0" if "delete_mark" in cols else ""
    try:
        with engine.connect() as conn:
            return [dict(row) for row in conn.execute(
                text(f"SELECT {select} FROM {table}{where}")).mappings().all()]
    except Exception as e:  # noqa: BLE001 —— 单表读失败不阻断整批
        logger.warning("重点人员：读 %s 失败：%s", table, e)
        return []


def _norm_id_card(value) -> str:
    return "".join(str(value or "").split()).upper()


def _birth_from_id_card(value) -> str:
    """从身份证取出生日期；取不到返回空串。⛔ 不做性别/校验位推断。"""
    text = _norm_id_card(value)
    if len(text) == 18 and text[:17].isdigit():
        year, month, day = int(text[6:10]), int(text[10:12]), int(text[12:14])
        if (1900 <= year <= datetime.now().year  # noqa: DTZ005
                and 1 <= month <= 12 and 1 <= day <= 31):
            return f"{year:04d}-{month:02d}-{day:02d}"
    if len(text) == 15 and text.isdigit():
        year = 1900 + int(text[6:8])
        month, day = int(text[8:10]), int(text[10:12])
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{year:04d}-{month:02d}-{day:02d}"
    return ""


def _hash_value(tenant_id: str, kind: str, value: str) -> str:
    raw = f"{tenant_id}\x1f{kind}\x1f{value}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]


def _mask_id_card(value: str) -> str:
    text = _norm_id_card(value)
    if not text:
        return ""
    if len(text) <= 8:
        return text[:2] + "****"
    return text[:6] + "*" * max(4, len(text) - 10) + text[-4:]


def _mask_phone(value: str) -> str:
    text = str(value or "").strip()
    if len(text) <= 7:
        return "****"
    return text[:3] + "****" + text[-4:]


def _mask_secret(value: str, keep: int = 4) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) <= keep:
        return "****"
    return "****" + text[-keep:]


def _split_phones(value) -> list[str]:
    parts = str(value or "").replace("，", ",").split(",")
    return [p.strip() for p in parts if p.strip()]


def _dt(value):
    if isinstance(value, datetime):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00").split("+")[0])
    except ValueError:
        return None


def _num(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _case_district(case: dict) -> str:
    direct = str(case.get("district") or "").strip()
    if direct:
        return direct
    # 演示库/客户库不一定有 district 列；从中文地址里取“XX区/县/市”不可靠，
    # 这里只回空串，⛔ 猜。前端显示“—”。
    return ""


def _case_id(value) -> str:
    return str(value if value is not None else "").strip()


def profile_data(tenant_id: str, datasource_id: str) -> dict:
    """批 0：只读体检人员相关表的列、行数、非空率与跨案身份证数量。"""
    engine = _connector(tenant_id, datasource_id).engine
    tables = []
    warnings = []
    summary = {}
    for table, wanted in PROFILE_TABLES.items():
        cols = _table_cols(engine, table)
        if not cols:
            tables.append({"table": table, "available": False,
                           "rows": 0, "columns": [], "fields": {},
                           "missing": list(wanted)})
            warnings.append(f"{table} 不存在或不可见")
            continue
        try:
            with engine.connect() as conn:
                rows = int(conn.execute(
                    text(f"SELECT COUNT(*) FROM {table}")).scalar() or 0)
        except Exception as e:  # noqa: BLE001
            rows = 0
            warnings.append(f"{table} 行数读取失败：{e}")
        fields = {}
        for name in wanted:
            if name not in cols:
                continue
            col = _quote(engine, name)
            expr = (f"SUM(CASE WHEN {col} IS NOT NULL AND {col} <> '' "
                    f"THEN 1 ELSE 0 END)" if name in _TEXT_FILL_COLS
                    else f"COUNT({col})")
            try:
                with engine.connect() as conn:
                    filled = int(conn.execute(
                        text(f"SELECT {expr} FROM {table}")).scalar() or 0)
            except Exception:  # noqa: BLE001
                filled = 0
            fields[name] = {
                "filled": filled,
                "rate": round(filled / rows, 4) if rows else 0.0,
            }
        missing = [name for name in wanted if name not in cols]
        tables.append({"table": table, "available": True, "rows": rows,
                       "columns": sorted(cols), "fields": fields,
                       "missing": missing})
        summary[table] = rows
        if missing:
            warnings.append(f"{table} 缺列：{', '.join(missing)}")

    cross = {}
    for table, id_col in (("case_suspect", "id_card"),
                          ("case_victim", "id_card")):
        cols = _table_cols(engine, table)
        if not cols or id_col not in cols or "case_id" not in cols:
            continue
        delete_sql = " AND delete_mark = 0" if "delete_mark" in cols else ""
        try:
            with engine.connect() as conn:
                n = int(conn.execute(text(
                    f"SELECT COUNT(*) FROM ("
                    f"SELECT {_quote(engine, id_col)} FROM {table} "
                    f"WHERE {_quote(engine, id_col)} IS NOT NULL "
                    f"AND {_quote(engine, id_col)} <> ''{delete_sql} "
                    f"GROUP BY {_quote(engine, id_col)} "
                    f"HAVING COUNT(DISTINCT case_id) > 1) x"
                )).scalar() or 0)
            cross[table] = n
        except Exception as e:  # noqa: BLE001
            warnings.append(f"{table} 跨案身份证统计失败：{e}")
    return {
        "datasource_id": datasource_id,
        "summary": summary,
        "tables": tables,
        "cross_case_id_cards": cross,
        "warnings": warnings,
    }


def _load_cases(engine) -> dict[str, dict]:
    rows = _rows(engine, "case_info", CASE_FIELDS, required=("case_id",))
    return {_case_id(row.get("case_id")): row for row in rows}


def _load_people(engine) -> list[dict]:
    people: list[dict] = []
    for row in _rows(engine, "case_suspect", SUSPECT_FIELDS,
                     required=("suspect_id", "case_id")):
        row = dict(row)
        row["_table"] = "case_suspect"
        row["_source_id"] = _case_id(row.get("suspect_id"))
        row["_role"] = "suspect"
        row["_case_id"] = _case_id(row.get("case_id"))
        row["_name"] = str(row.get("name") or "").strip()
        row["_id_card"] = _norm_id_card(row.get("id_card"))
        row["_birth"] = (str(row.get("birth") or "")[:10]
                         or _birth_from_id_card(row.get("id_card")))
        row["_gender"] = int(row.get("gender") or 0)
        if row["_source_id"] and row["_case_id"]:
            people.append(row)
    for row in _rows(engine, "case_victim", VICTIM_FIELDS,
                     required=("victim_id", "case_id")):
        row = dict(row)
        row["_table"] = "case_victim"
        row["_source_id"] = _case_id(row.get("victim_id"))
        row["_role"] = "victim"
        row["_case_id"] = _case_id(row.get("case_id"))
        row["_name"] = str(row.get("name") or "").strip()
        row["_id_card"] = _norm_id_card(row.get("id_card"))
        # 受害人表常只有 age/身份证、没有 birth；能从身份证取就从身份证取。
        row["_birth"] = _birth_from_id_card(row.get("id_card"))
        row["_gender"] = int(row.get("gender") or 0)
        if row["_source_id"] and row["_case_id"]:
            people.append(row)
    return people


def _load_aux(engine) -> tuple[dict, dict, dict]:
    """按 suspect_id 汇总账户/设备/卡；表或列缺失就空。"""
    accounts: dict[str, list[dict]] = defaultdict(list)
    devices: dict[str, list[dict]] = defaultdict(list)
    cards: dict[str, list[dict]] = defaultdict(list)
    for row in _rows(engine, "case_account",
                     ("account_id", "suspect_id", "account_no",
                      "register_phone", "account_type", "risk_level"),
                     required=("suspect_id",)):
        sid = _case_id(row.get("suspect_id"))
        if sid:
            accounts[sid].append(row)
    for row in _rows(engine, "case_device",
                     ("device_id", "suspect_id", "imei", "mac_addr",
                      "device_type", "is_control"),
                     required=("suspect_id",)):
        sid = _case_id(row.get("suspect_id"))
        if sid:
            devices[sid].append(row)
    for row in _rows(engine, "case_bank_card",
                     ("card_id", "suspect_id", "card_no", "bank_name",
                      "risk_level"),
                     required=("suspect_id",)):
        sid = _case_id(row.get("suspect_id"))
        if sid:
            cards[sid].append(row)
    return accounts, devices, cards


def _pick(rows: list[dict], *names: str) -> str:
    for row in rows:
        for name in names:
            value = str(row.get(name) or "").strip()
            if value:
                return value
    return ""


def _prior(rows: list[dict]) -> int:
    values = []
    for row in rows:
        try:
            values.append(int(row.get("prior_record")))
        except (TypeError, ValueError):
            continue
    if 1 in values:
        return 1
    if 0 in values:
        return 0
    return 2


def _person_id(tenant_id: str, datasource_id: str,
               key: tuple[str, str]) -> str:
    """稳定 id：重建索引后人工确认/排除不会变成孤儿。"""
    raw = (f"{tenant_id}\x1f{datasource_id}\x1f{key[0]}\x1f{key[1]}"
           .encode("utf-8"))
    return hashlib.sha256(raw).hexdigest()[:16]


def _tag(key: str, label: str, severity: str, reason: str) -> dict:
    return {"key": key, "label": label, "severity": severity,
            "reason": reason}


def _risk_level(signals: list[dict]) -> str:
    levels = {str(x.get("severity") or "") for x in signals}
    if "high" in levels:
        return "high"
    if "medium" in levels:
        return "medium"
    if "low" in levels:
        return "low"
    return "none"


def _similarity_case_clusters(tenant_id: str) -> tuple[dict[str, list[dict]], str]:
    """把最近一次串并快照摊平成 `case_id -> [簇摘要]`；读不到返回空。

    🔴 空 = **没接入串并结果**，不等于「没有串并价值」；四问里 Q1 会如实
    标成“未接入”，⛔ 不把缺失当 C。第二个返回值是快照时间，供界面标
    「判定时间 / 数据截至」。
    """
    try:
        from .entity_graph_run_store import latest_similarity

        latest = latest_similarity(tenant_id)
        payload = latest.get("payload") if latest.get("evaluated") is True else None
        snapshot_at = str(latest.get("mined_at") or
                          (latest.get("run") or {}).get("created_at") or "")
    except Exception:  # noqa: BLE001
        return {}, ""
    index: dict[str, list[dict]] = defaultdict(list)
    for cluster in (payload or {}).get("clusters") or []:
        if not isinstance(cluster, dict):
            continue
        cid = str(cluster.get("id") or "")
        if not cid:
            continue
        center = str(cluster.get("center") or "")
        if not center:
            # 旧快照没有 center：用成员最高 edge_to_cluster 近似，⛔ 不当作“不是簇心”。
            scored = [m for m in (cluster.get("member_briefs") or [])
                      if isinstance(m, dict) and m.get("case_id") is not None]
            if scored:
                center = str(max(
                    scored, key=lambda m: float(m.get("score") or 0)
                ).get("case_id") or "")
        brief = {
            "id": cid,
            "size": int(cluster.get("size") or 0),
            "center": center,
            "case_types": list(cluster.get("case_types") or []),
            "districts": list(cluster.get("districts") or []),
            "title": str(cluster.get("title") or cluster.get("label") or ""),
        }
        for member in cluster.get("members") or []:
            case_id = str(member)
            if case_id:
                index[case_id].append(brief)
    return index, snapshot_at


def _apply_listing_judgement(persons, links, identifiers, relations,
                             case_clusters, now, snapshot_at: str = "",
                             open_hits=None) -> None:
    """四问列管判定：串并价值 / 危害性 / 可管控性 / 时效性。

    结果追加到 `risk_tags_json` 的 `listing` 条目；`_person_brief` 会把它
    从风险信号里剥离，单独输出 `listing`。⛔ 不写新表、不改客户库。
    `open_hits` = person_id -> 待处置命中数；命中处置结果回灌到 Q4。
    """
    person_by_id = {p.id: p for p in persons}
    cases_by_person: dict[str, set[str]] = defaultdict(set)
    types_by_person: dict[str, set[str]] = defaultdict(set)
    districts_by_person: dict[str, set[str]] = defaultdict(set)
    victim_cases: dict[str, list] = defaultdict(list)
    for link in links:
        cases_by_person[link.person_id].add(str(link.case_id))
        if str(link.case_type or "").strip():
            types_by_person[link.person_id].add(str(link.case_type).strip())
        if str(link.district or "").strip():
            districts_by_person[link.person_id].add(str(link.district).strip())
        if str(link.role or "") == "victim":
            victim_cases[link.person_id].append(link)
    kinds_by_person: dict[str, set[str]] = defaultdict(set)
    for item in identifiers:
        kinds_by_person[item.person_id].add(str(item.kind))
    adjacency: dict[str, set[str]] = defaultdict(set)
    for rel in relations:
        if rel.from_person_id != rel.to_person_id:
            adjacency[rel.from_person_id].add(rel.to_person_id)
            adjacency[rel.to_person_id].add(rel.from_person_id)

    for pid, person in person_by_id.items():
        try:
            base = json.loads(person.risk_tags_json or "[]")
        except (TypeError, ValueError):
            base = []
        if not isinstance(base, list):
            base = []
        base = [x for x in base if not (isinstance(x, dict)
                                        and x.get("key") in
                                        ("listing", "victim_listing"))]
        q2_signals = [
            x for x in base if isinstance(x, dict)
            and x.get("key") not in Q1_ONLY_SIGNAL_KEYS
        ]
        q2_level = _risk_level(q2_signals)
        q2_reasons = [
            str(x.get("label") or x.get("key") or "")
            for x in q2_signals
            if str(x.get("severity") or "") in ("high", "medium")
        ][:5] or ["无风险信号"]

        cases = cases_by_person.get(pid, set())
        seen_clusters: dict[str, dict] = {}
        for cid in cases:
            for cluster in case_clusters.get(str(cid), []):
                seen_clusters.setdefault(cluster["id"], cluster)
        cluster_list = list(seen_clusters.values())
        is_center = any(
            str(cid) == str(cluster.get("center") or "")
            for cid in cases for cluster in cluster_list
        )
        direct = len(adjacency.get(pid, set()))
        second = len({
            n2 for n1 in adjacency.get(pid, set())
            for n2 in adjacency.get(n1, set())
            if n2 != pid and n2 not in adjacency.get(pid, set())
        })
        q1_reasons = []
        if len(cluster_list) >= 2:
            q1_reasons.append(f"跨 {len(cluster_list)} 个串并簇")
        elif len(cluster_list) == 1:
            q1_reasons.append(
                "单簇 " + str(max(1, int(cluster_list[0].get("size") or 0))) +
                " 起（簇规模，非本人案件数）")
        else:
            q1_reasons.append("未接入串并结果（不等于无价值）")
        q1_reasons.append(
            "身份已解析" if str(person.identity_status or "") == "resolved"
            else "身份弱归并（待核）")
        if is_center:
            q1_reasons.append("簇心案件")
        types = types_by_person.get(pid, set())
        districts = districts_by_person.get(pid, set())
        if len(types) >= 2:
            q1_reasons.append(f"跨 {len(types)} 个案件类型")
        if len(districts) >= 2:
            q1_reasons.append(f"跨 {len(districts)} 个辖区")
        if direct:
            q1_reasons.append(f"直接同伙 {direct} 人")
        if second:
            q1_reasons.append(f"二度同伙 {second} 人")
        raw_a = (len(cluster_list) >= 2 or is_center or direct >= 3
                 or (len(types) >= 2 and len(districts) >= 2))
        weak_cross = (raw_a and len(cluster_list) >= 2
                      and str(person.identity_status or "") != "resolved")
        if weak_cross:
            q1_level = "B"
            q1_reasons.append("身份弱归并，跨簇降档")
        elif raw_a:
            q1_level = "A"
        elif ((cluster_list and len(cases) >= 2) or direct
              or len(types) >= 2 or len(districts) >= 2):
            q1_level = "B"
        else:
            q1_level = "C"
        worth = q1_level == "A" or q2_level == "high"
        q2_label = {"high": "高", "medium": "中", "low": "低"}.get(
            q2_level, "无")

        kinds = kinds_by_person.get(pid, set())
        identity_ok = bool(person.id_card_hash) or (
            bool(person.display_name) and bool(person.birth) and "phone" in kinds)
        address_ok = bool(person.native_place or person.current_address)
        track_kinds = kinds & {"phone", "account", "device", "card"}
        track_ok = bool(track_kinds)
        # 🔴 可管控性核心 = 能不能唯一定位到这个人；无落脚点不等于不可列管，
        # 只是从常规管控降为轨迹管控。无身份锚点才进「暂不具备条件」。
        manageable = identity_ok
        q3_level = ("conditional" if not identity_ok
                    else "regular" if address_ok and track_ok
                    else "tracking")
        q3_reasons = []
        q3_reasons.append(("✓ 身份证" if person.id_card_hash
                          else "✓ 姓名+出生+手机" if identity_ok
                          else "✗ 身份信息不全"))
        q3_reasons.append("✓ 有落脚点" if address_ok
                          else "✗ 无落脚点（轨迹管控）")
        q3_reasons.append(("✓ 可追踪：" + "、".join(sorted(track_kinds)))
                          if track_ok else "✗ 无可追踪标识（待补）")

        last = person.last_case_time
        days = max(0, (now - last).days) if last else None
        open_n = int((open_hits or {}).get(pid) or 0)
        wanted = any(isinstance(x, dict) and x.get("key") == "wanted"
                     for x in base)
        if open_n > 0:
            q4_level = "immediate"
            q4_reasons = [f"布控命中待处置 {open_n} 条"]
        elif wanted:
            q4_level, q4_reasons = "immediate", ["在逃"]
        elif days is not None and days <= 30:
            q4_level, q4_reasons = "immediate", [f"近 {days} 天有涉案"]
        elif days is not None and days <= 90:
            q4_level, q4_reasons = "watch", [f"近 {days} 天有涉案"]
        else:
            q4_level = "defer"
            q4_reasons = ([f"最近涉案 {days} 天前"] if days is not None
                          else ["无案件时间"])

        status = ("listed" if worth and manageable
                  else "conditional" if worth else "none")
        q3_label = {"regular": "可列管（常规管控）",
                    "tracking": "可列管（轨迹管控）",
                    "conditional": "暂不具备条件"}[q3_level]
        listing = {
            "status": status,
            "worth": bool(worth),
            "manageable": bool(manageable),
            "basis": "Q1 " + q1_level + " · Q2 " + q2_label +
                     " · Q3 " + q3_label + " · Q4 " +
                     {"immediate": "立即",
                      "watch": "观察",
                      "defer": "暂缓"}[q4_level],
            "q1": {"level": q1_level, "worth": q1_level == "A",
                   "reasons": q1_reasons},
            "q2": {"level": q2_level, "reasons": q2_reasons},
            "q3": {"level": q3_level, "manageable": manageable,
                   "identity": identity_ok, "address": address_ok,
                   "track": track_ok, "reasons": q3_reasons},
            "q4": {"level": q4_level, "reasons": q4_reasons,
                   "open_hits": open_n},
            "judged_at": now.isoformat(),
            "snapshot_at": str(snapshot_at or ""),
        }
        base.append({
            "key": "listing", "label": "列管判定", "severity": "info",
            "reason": listing["basis"], "listing": listing,
        })
        # 受害人保护是另一条轨：不看“危害性”，看重复受害、易感、
        # 可触达和时效；⛔ 不与嫌疑人列管混用同一状态。
        roles_now = {x for x in str(person.role_flags or "").split(",") if x}
        if "victim" in roles_now:
            vrows = victim_cases.get(pid, [])
            vids = {str(x.case_id) for x in vrows if x.case_id}
            vcount = len(vids)
            vtypes = {str(x.case_type).strip() for x in vrows
                      if str(x.case_type or "").strip()}
            vamount = sum(float(x.amount or 0) for x in vrows)
            vtimes = [x.case_time for x in vrows if x.case_time is not None]
            vlast = max(vtimes) if vtimes else None
            vdays = max(0, (now - vlast).days) if vlast else None
            age = None
            birth = str(person.birth or "")
            if len(birth) >= 4 and birth[:4].isdigit():
                age = max(0, now.year - int(birth[:4]))
            vulnerable = (
                (age is not None and age >= 60)
                or str(person.occupation or "") in ("退休", "学生", "无业")
                or str(person.work_status or "") in ("退休", "无业", "在读")
                or str(person.family_status or "") in ("丧偶", "离异")
            )
            v_reasons = []
            if vcount >= 3:
                v1_level = "high"
                v_reasons.append(f"重复受害 {vcount} 起")
            elif vcount == 2:
                v1_level = "medium"
                v_reasons.append("重复受害 2 起")
            elif vcount == 1:
                v1_level = "low"
                v_reasons.append("单次受害")
            else:
                v1_level = "none"
            if len(vtypes) >= 2:
                v_reasons.append(f"涉及 {len(vtypes)} 类案件")
            if vulnerable:
                v_reasons.append("高龄/学生/无业/家庭支持弱")
            reachable = ("phone" in kinds) or bool(
                person.current_address or person.native_place)
            can_intercept = bool(kinds & {"card", "account"})
            if not reachable:
                v_reasons.append("无可触达联系方式/地址")
            if can_intercept:
                v_reasons.append("有银行卡/账户可止付")
            if vdays is not None and vdays <= 30:
                v4_level = "immediate"
                v_reasons.append(f"近 {vdays} 天受害")
            elif vdays is not None and vdays <= 90:
                v4_level = "watch"
                v_reasons.append(f"近 {vdays} 天受害")
            else:
                v4_level = "defer"
                v_reasons.append(
                    f"最近受害 {vdays} 天前" if vdays is not None
                    else "无案件时间")
            if not reachable:
                v_status = "unreachable"
            elif vcount >= 3 or v4_level == "immediate":
                v_status = "urgent"
            elif vcount >= 2 or vulnerable:
                v_status = "watch"
            else:
                v_status = "routine"
            victim_listing = {
                "status": v_status,
                "basis": "V1 " + v1_level + " · V2 " +
                         ("易感" if vulnerable else "常态") + " · V3 " +
                         ("可触达" if reachable else "不可触达") +
                         " · V4 " + {"immediate": "立即",
                                     "watch": "关注",
                                     "defer": "暂缓"}[v4_level],
                "victim_case_count": vcount,
                "victim_amount": vamount,
                "last_victim_time": (vlast.isoformat() if vlast else ""),
                "age": age,
                "vulnerable": vulnerable,
                "reachable": reachable,
                "can_intercept": can_intercept,
                "reasons": v_reasons,
                "judged_at": now.isoformat(),
            }
            base.append({
                "key": "victim_listing", "label": "受害人保护建议",
                "severity": "info", "reason": victim_listing["basis"],
                "listing": victim_listing,
            })
        person.risk_tags_json = json.dumps(base, ensure_ascii=False)


def _group_key(row: dict) -> tuple[str, str]:
    if row.get("_id_card"):
        return ("id", _hash_value("", "id_card", row["_id_card"]))
    if (row["_role"] == "suspect" and row.get("_name")
            and row.get("_birth") and row.get("_gender") in (1, 2)):
        return ("nbg", row["_name"] + "|" + row["_birth"] + "|" +
                str(row["_gender"]))
    return ("row", row["_table"] + ":" + row["_source_id"])


def _load_overrides(tenant_id: str, datasource_id: str) -> tuple[dict, dict]:
    """人工 merge/split 覆盖：`{source_pid: target_pid}` / `{(table,id): new_pid}`。"""
    from ..models.base import get_meta_session
    from ..models.personnel import PersonnelOverride

    merge: dict[str, str] = {}
    split: dict[tuple[str, str], str] = {}
    session = get_meta_session()
    try:
        rows = (session.query(PersonnelOverride)
                .filter(PersonnelOverride.tenant_id == tenant_id,
                        PersonnelOverride.datasource_id == datasource_id)
                .all())
        for row in rows:
            if row.kind == "merge":
                merge[str(row.source_person_id)] = str(row.target_person_id)
            elif row.kind == "split":
                split[(str(row.source_table), str(row.source_id))] = str(
                    row.target_person_id)
    finally:
        session.close()
    return merge, split


def _resolve_merge(person_id: str, merge: dict[str, str]) -> str:
    """跟随 merge 链；环/自指截断，保证不会无限循环。"""
    seen = set()
    current = str(person_id or "")
    while current in merge and current not in seen:
        seen.add(current)
        target = str(merge.get(current) or "")
        if not target or target == current:
            break
        current = target
    return current


def _business_signature(engine) -> str:
    """客户库“有没有新案/改动”的轻量签名：行数 + MAX(update_at)。"""
    parts = []
    for table in ("case_info", "case_suspect", "case_victim",
                  "case_suspect_relation", "case_account", "case_device",
                  "case_bank_card"):
        cols = _table_cols(engine, table)
        if not cols:
            continue
        max_expr = ("MAX(update_at)" if "update_at" in cols else "NULL")
        try:
            with engine.connect() as conn:
                row = conn.execute(text(
                    f"SELECT COUNT(*), {max_expr} FROM {table}")).first()
            parts.append([table, int(row[0] or 0), str(row[1] or "")])
        except Exception as e:  # noqa: BLE001
            logger.warning("人员索引签名读取失败（%s）：%s", table, e)
            parts.append([table, -1, str(e)[:80]])
    return hashlib.sha256(
        json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()


def get_sync_state(tenant_id: str, datasource_id: str) -> dict:
    from ..models.base import get_meta_session
    from ..models.personnel import PersonnelSyncState

    session = get_meta_session()
    try:
        row = (session.query(PersonnelSyncState)
               .filter(PersonnelSyncState.tenant_id == tenant_id,
                       PersonnelSyncState.datasource_id == datasource_id).first())
        if row is None:
            return {"signature": "", "checked_at": "", "rebuilt_at": "",
                    "error": "", "counts": {}}
        return {
            "signature": row.signature or "",
            "checked_at": row.last_checked_at.isoformat()
            if row.last_checked_at else "",
            "rebuilt_at": row.last_rebuilt_at.isoformat()
            if row.last_rebuilt_at else "",
            "error": row.last_error or "",
            "counts": _json(row.last_counts_json, {}),
        }
    finally:
        session.close()


def refresh_person_index(tenant_id: str, datasource_id: str,
                         username: str = "", *, force: bool = False) -> dict:
    """客户库签名变化才重建人员索引；返回 changed / state。"""
    from ..models.base import get_meta_session
    from ..models.personnel import PersonnelSyncState

    engine = _connector(tenant_id, datasource_id).engine
    signature = _business_signature(engine)
    state = get_sync_state(tenant_id, datasource_id)
    if (not force and state.get("signature") == signature
            and not state.get("error")):
        return {"changed": False, "signature": signature,
                "state": state,
                "message": "客户库没有新变化，跳过重建"}
    now = datetime.now()  # noqa: DTZ005
    try:
        rebuilt = rebuild_person_index(tenant_id, datasource_id,
                                       username=username)
    except Exception as e:  # noqa: BLE001
        session = get_meta_session()
        try:
            row = (session.query(PersonnelSyncState)
                   .filter(PersonnelSyncState.tenant_id == tenant_id,
                           PersonnelSyncState.datasource_id == datasource_id)
                   .first())
            if row is None:
                row = PersonnelSyncState(
                    id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                    datasource_id=datasource_id)
                session.add(row)
            row.last_checked_at = now
            row.last_error = str(e)[:255]
            session.commit()
        except Exception:
            session.rollback()
        finally:
            session.close()
        raise
    session = get_meta_session()
    try:
        row = (session.query(PersonnelSyncState)
               .filter(PersonnelSyncState.tenant_id == tenant_id,
                       PersonnelSyncState.datasource_id == datasource_id)
               .first())
        if row is None:
            row = PersonnelSyncState(
                id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                datasource_id=datasource_id)
            session.add(row)
        row.signature = signature
        row.last_checked_at = now
        row.last_rebuilt_at = now
        row.last_error = ""
        row.last_counts_json = json.dumps(rebuilt, ensure_ascii=False)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    return {"changed": True, "signature": signature, **rebuilt,
            "state": get_sync_state(tenant_id, datasource_id)}


def rebuild_person_index(tenant_id: str, datasource_id: str,
                         username: str = "") -> dict:
    """全量重建一个数据源的人员主索引（派生表）。"""
    from ..models.base import get_meta_session
    from ..models.personnel import (
        PersonnelCaseLink, PersonnelIdentifier, PersonnelMaster,
        PersonnelRelation,
    )

    engine = _connector(tenant_id, datasource_id).engine
    cases = _load_cases(engine)
    people = _load_people(engine)
    if not people:
        return {"persons": 0, "links": 0, "identifiers": 0,
                "relations": 0, "message": "业务库没有 case_suspect/case_victim 可读数据"}
    accounts, devices, cards = _load_aux(engine)
    merge_map, split_map = _load_overrides(tenant_id, datasource_id)

    # 先按自然 key / 人工拆分分桶，再把 merge 覆盖合并到目标人员。
    partition: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in people:
        split_target = split_map.get((row["_table"], row["_source_id"]))
        if split_target:
            key = ("split", str(split_target))
        else:
            key = _group_key(row)
            # group key 里的 id hash 必须带 tenant，避免不同租户同号相撞。
            if key[0] == "id":
                key = ("id", _hash_value(tenant_id, "id_card", row["_id_card"]))
        partition[key].append(row)

    groups: dict[str, list[dict]] = defaultdict(list)
    group_type: dict[str, str] = {}
    for key, rows in partition.items():
        pid = (str(key[1]) if key[0] == "split"
               else _person_id(tenant_id, datasource_id, key))
        pid = _resolve_merge(pid, merge_map)
        groups[pid].extend(rows)
        # 合并后的身份类型取更可信的一档：有身份证 > 姓名+生日 > 未解析。
        if any(r.get("_id_card") for r in rows):
            group_type[pid] = "id"
        elif any((r["_role"] == "suspect" and r.get("_name")
                  and r.get("_birth") and r.get("_gender") in (1, 2))
                 for r in rows):
            group_type[pid] = "nbg"
        elif pid not in group_type:
            group_type[pid] = "row"

    now = datetime.now()  # noqa: DTZ005
    persons: list[PersonnelMaster] = []
    links: list[PersonnelCaseLink] = []
    identifiers: list[PersonnelIdentifier] = []
    suspect_person: dict[str, str] = {}

    for pid, rows in groups.items():
        identity_type = group_type.get(pid, "row")
        suspect_rows = [r for r in rows if r["_role"] == "suspect"]
        victim_rows = [r for r in rows if r["_role"] == "victim"]
        preferred = suspect_rows + victim_rows
        id_card = next((r["_id_card"] for r in rows if r.get("_id_card")), "")
        names = []
        aliases = []
        for row in rows:
            name = str(row.get("name") or "").strip()
            if name and name not in names:
                names.append(name)
            alias = str(row.get("alias") or "").strip()
            if alias and alias not in aliases:
                aliases.append(alias)
        role_flags = sorted({r["_role"] for r in rows})
        gender = 0
        for candidate in preferred:
            try:
                value = int(candidate.get("gender") or 0)
            except (TypeError, ValueError):
                value = 0
            if value in (1, 2):
                gender = value
                break
        case_ids = {r["_case_id"] for r in rows if r["_case_id"]}
        case_times = []
        for cid in case_ids:
            case = cases.get(cid) or {}
            dt = _dt(case.get("happen_time")) or _dt(case.get("file_time"))
            if dt:
                case_times.append(dt)
        first_time = min(case_times) if case_times else None
        last_time = max(case_times) if case_times else None

        # 风险信号：规则可解释，⛔ 黑盒分数。每条都带 reason/证据。
        signals: list[dict] = []
        if _prior(preferred) == 1:
            signals.append(_tag("prior_record", "前科", "high",
                                "嫌疑人前科字段=有（prior_record=1）"))
        wanted_rows = [r for r in suspect_rows
                       if _int(r.get("arrest_status"), -1) == 0]
        if wanted_rows:
            signals.append(_tag(
                "wanted", "在逃", "high",
                "抓捕状态=在逃（" + "、".join(
                    "案件 " + r["_case_id"] for r in wanted_rows[:3]) + "）"))
        roles = {_int(r.get("suspect_role")) for r in suspect_rows}
        if 1 in roles:
            signals.append(_tag("role_organizer", "团伙组织者", "high",
                                "团伙角色=组织者"))
        elif roles & {4, 5}:
            label = "卡农" if 4 in roles else "车手"
            signals.append(_tag("role_" + ("card" if 4 in roles else "driver"),
                                "团伙" + label, "medium",
                                "团伙角色=" + label))
        if len(case_ids) >= 3:
            signals.append(_tag("multi_case", "多次涉案", "high",
                                f"涉及 {len(case_ids)} 起案件"))
        elif len(case_ids) == 2:
            signals.append(_tag("multi_case", "多次涉案", "medium",
                                "涉及 2 起案件"))
        case_types = {str((cases.get(cid) or {}).get("case_type") or "").strip()
                      for cid in case_ids}
        case_types.discard("")
        if len(case_types) >= 2:
            signals.append(_tag("cross_type", "跨类型作案", "medium",
                                "涉及类型码：" + "、".join(sorted(case_types))))
        districts = {_case_district(cases.get(cid) or {}) for cid in case_ids}
        districts.discard("")
        if len(districts) >= 2:
            signals.append(_tag("cross_district", "跨区流窜", "medium",
                                "涉及辖区：" + "、".join(sorted(districts))))
        risky_accounts = [
            acc for r in suspect_rows
            for acc in accounts.get(r["_source_id"], [])
            if _int(acc.get("risk_level")) >= 3]
        if risky_accounts:
            signals.append(_tag("high_risk_account", "高危账户", "medium",
                                f"关联 {len(risky_accounts)} 个高危卡农账户"))
        crime_devices = [
            dev for r in suspect_rows
            for dev in devices.get(r["_source_id"], [])
            if _int(dev.get("is_control")) == 1]
        if crime_devices:
            signals.append(_tag("crime_device", "作案设备", "medium",
                                f"关联 {len(crime_devices)} 台作案设备"))
        identity_status = ("resolved" if identity_type == "id" else
                           "candidate" if identity_type == "nbg"
                           else "unresolved")
        if identity_status != "resolved":
            signals.append(_tag("identity_pending", "身份待核", "low",
                                "身份证缺失，按姓名+出生+性别候选归并"))
        if not suspect_rows and len(case_ids) >= 3:
            # 只做「待核」提示，⛔ 不自动列管：重复受害常是被同一团伙反复盯上。
            signals.append(_tag("repeat_victim", "重复受害（≥3 起）", "info",
                                f"受害人涉及 {len(case_ids)} 起案件，建议人工核实"))

        victim_ages = [_int(r.get("age")) for r in victim_rows
                       if 0 < _int(r.get("age")) <= 120]
        victim_age = max(victim_ages) if victim_ages else 0
        persons.append(PersonnelMaster(
            id=pid, tenant_id=tenant_id, datasource_id=datasource_id,
            display_name=names[0] if names else "",
            aliases_json=json.dumps(aliases, ensure_ascii=False),
            id_card_hash=(_hash_value(tenant_id, "id_card", id_card)
                          if id_card else ""),
            id_card_mask=_mask_id_card(id_card),
            birth=_pick(preferred, "birth"),
            victim_age=victim_age,
            gender=gender,
            native_place=_pick(preferred, "native_place"),
            current_address=(_pick(preferred, "current_address")
                             or _pick(victim_rows, "address")),
            occupation=_pick(preferred, "occupation"),
            industry=_pick(preferred, "industry"),
            work_status=_pick(preferred, "work_status"),
            family_status=_pick(preferred, "family_status"),
            prior_record=_prior(preferred),
            role_flags=",".join(role_flags),
            identity_status=identity_status,
            case_count=len(case_ids), source_count=len(rows),
            first_case_time=first_time, last_case_time=last_time,
            risk_tags_json=json.dumps(signals, ensure_ascii=False),
            created_at=now, updated_at=now,
        ))
        for row in rows:
            cid = row["_case_id"]
            case = cases.get(cid) or {}
            links.append(PersonnelCaseLink(
                id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                datasource_id=datasource_id, person_id=pid, case_id=cid,
                source_table=row["_table"], source_id=row["_source_id"],
                role=row["_role"],
                match_rule=("id_card" if identity_type == "id" else
                            "name_birth_gender" if identity_type == "nbg"
                            else "unresolved"),
                confidence=(0.99 if identity_type == "id" else
                            0.8 if identity_type == "nbg" else 0.3),
                case_type=str(case.get("case_type") or ""),
                case_name=str(case.get("case_name") or ""),
                case_time=(_dt(case.get("happen_time"))
                           or _dt(case.get("file_time"))),
                district=_case_district(case),
                amount=_num(row.get("involve_money") if row["_role"] == "suspect"
                            else row.get("loss_money")),
                arrest_status=int(row.get("arrest_status") or -1)
                if row["_role"] == "suspect" else -1,
                raw_name=row["_name"], created_at=now,
            ))
            if row["_role"] == "suspect":
                suspect_person[row["_source_id"]] = pid
            # 标识：身份证/手机号；账户/设备/卡按 suspect_id 补。
            if id_card:
                identifiers.append(PersonnelIdentifier(
                    id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                    datasource_id=datasource_id, person_id=pid,
                    kind="id_card",
                    value_hash=_hash_value(tenant_id, "id_card", id_card),
                    value_mask=_mask_id_card(id_card),
                    source_table=row["_table"], source_id=row["_source_id"],
                    created_at=now))
            for phone in _split_phones(row.get("phone")):
                identifiers.append(PersonnelIdentifier(
                    id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                    datasource_id=datasource_id, person_id=pid,
                    kind="phone",
                    value_hash=_hash_value(tenant_id, "phone", phone),
                    value_mask=_mask_phone(phone),
                    source_table=row["_table"], source_id=row["_source_id"],
                    created_at=now))
        for row in suspect_rows:
            sid = row["_source_id"]
            for acc in accounts.get(sid, []):
                for value, kind in ((acc.get("account_no"), "account"),
                                    (acc.get("register_phone"), "phone")):
                    text = str(value or "").strip()
                    if not text:
                        continue
                    identifiers.append(PersonnelIdentifier(
                        id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                        datasource_id=datasource_id, person_id=pid, kind=kind,
                        value_hash=_hash_value(tenant_id, kind, text),
                        value_mask=(_mask_phone(text) if kind == "phone"
                                    else _mask_secret(text)),
                        source_table="case_account",
                        source_id=str(acc.get("account_id") or ""),
                        created_at=now))
            for dev in devices.get(sid, []):
                for value, kind in ((dev.get("imei"), "device"),
                                    (dev.get("mac_addr"), "device")):
                    text = str(value or "").strip()
                    if not text:
                        continue
                    identifiers.append(PersonnelIdentifier(
                        id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                        datasource_id=datasource_id, person_id=pid, kind=kind,
                        value_hash=_hash_value(tenant_id, kind, text),
                        value_mask=_mask_secret(text, 6),
                        source_table="case_device",
                        source_id=str(dev.get("device_id") or ""),
                        created_at=now))
            for card in cards.get(sid, []):
                text = str(card.get("card_no") or "").strip()
                if not text:
                    continue
                identifiers.append(PersonnelIdentifier(
                    id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                    datasource_id=datasource_id, person_id=pid, kind="card",
                    value_hash=_hash_value(tenant_id, "card", text),
                    value_mask=_mask_secret(text), source_table="case_bank_card",
                    source_id=str(card.get("card_id") or ""), created_at=now))

    # 标识去重（同一人同一类型同一哈希只留一条）。
    dedup: dict[tuple[str, str, str], PersonnelIdentifier] = {}
    for item in identifiers:
        dedup.setdefault((item.person_id, item.kind, item.value_hash), item)
    identifiers = list(dedup.values())

    relations: list[PersonnelRelation] = []
    for rel in _rows(engine, "case_suspect_relation",
                     ("case_id", "suspect_a_id", "suspect_b_id",
                      "relation_type", "confidence", "source"),
                     required=("suspect_a_id", "suspect_b_id")):
        a = suspect_person.get(_case_id(rel.get("suspect_a_id")))
        b = suspect_person.get(_case_id(rel.get("suspect_b_id")))
        if not a or not b or a == b:
            continue
        try:
            rtype = int(rel.get("relation_type") or 0)
        except (TypeError, ValueError):
            rtype = 0
        relations.append(PersonnelRelation(
            id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
            datasource_id=datasource_id, from_person_id=a, to_person_id=b,
            relation_type=RELATION_LABELS.get(rtype, str(rtype)),
            confidence=_num(rel.get("confidence")),
            case_id=_case_id(rel.get("case_id")),
            source=str(rel.get("source") or ""), created_at=now))

    # 四问列管：串并价值从最近一次串并快照取，危害性复用已有风险信号，
    # 可管控性看身份/落脚点/可追踪标识，时效性看是否在逃与最近涉案时间。
    case_clusters, snapshot_at = _similarity_case_clusters(tenant_id)
    open_hits = _open_hit_counts(
        tenant_id, datasource_id, [p.id for p in persons])
    _apply_listing_judgement(
        persons, links, identifiers, relations, case_clusters, now,
        snapshot_at=snapshot_at, open_hits=open_hits)

    session = get_meta_session()
    try:
        for model in (PersonnelRelation, PersonnelIdentifier,
                      PersonnelCaseLink, PersonnelMaster):
            (session.query(model)
             .filter(model.tenant_id == tenant_id,
                     model.datasource_id == datasource_id)
             .delete(synchronize_session=False))
        session.add_all(persons)
        session.flush()
        session.add_all(links)
        session.add_all(identifiers)
        session.add_all(relations)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    return {"persons": len(persons), "links": len(links),
            "identifiers": len(identifiers), "relations": len(relations),
            "username": username}


def _person_brief(row, watch_status: str | None = None,
                  victim_watch_status: str | None = None) -> dict:
    try:
        raw = json.loads(row.risk_tags_json or "[]")
    except (TypeError, ValueError):
        raw = []
    signals = []
    listing = None
    victim_listing = None
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, str):
            signals.append(_tag(item, item, "info", ""))
        elif isinstance(item, dict):
            if item.get("key") == "listing" and isinstance(
                    item.get("listing"), dict):
                listing = item["listing"]
                continue
            if item.get("key") == "victim_listing" and isinstance(
                    item.get("listing"), dict):
                victim_listing = item["listing"]
                continue
            signals.append({
                "key": str(item.get("key") or item.get("label") or ""),
                "label": str(item.get("label") or item.get("key") or ""),
                "severity": str(item.get("severity") or "info"),
                "reason": str(item.get("reason") or ""),
            })
    roles = [x for x in str(row.role_flags or "").split(",") if x]
    # Q2 只留本体危害信号；串并结构/案件次数归 Q1，避免同一事实双重计分。
    risk_level = _risk_level([
        s for s in signals if s.get("key") not in Q1_ONLY_SIGNAL_KEYS
    ])
    if watch_status is None:
        if listing is not None:
            watch_status = ("candidate"
                            if listing.get("status") == "listed"
                            and "suspect" in roles else "none")
        else:
            watch_status = ("candidate"
                            if risk_level in ("high", "medium")
                            and "suspect" in roles else "none")
    return {
        "id": row.id,
        "name": row.display_name,
        "id_card_mask": row.id_card_mask,
        "role_flags": roles,
        "identity_status": row.identity_status,
        "case_count": int(row.case_count or 0),
        "prior_record": int(row.prior_record or 2),
        "birth": row.birth,
        "gender": int(row.gender or 0),
        "native_place": row.native_place,
        "current_address": row.current_address,
        "occupation": row.occupation,
        "risk_level": risk_level,
        "watch_status": watch_status,
        "listing": listing,
        "listing_status": (listing or {}).get("status") or "",
        "victim_listing": victim_listing,
        "victim_watch_status": victim_watch_status or "",
        "victim_protection_status": (
            victim_watch_status
            or (victim_listing or {}).get("status") or ""),
        "risk_tags": [x["label"] for x in signals],
        "risk_signals": signals,
        "first_case_time": row.first_case_time.isoformat()
        if row.first_case_time else "",
        "last_case_time": row.last_case_time.isoformat()
        if row.last_case_time else "",
    }


def dismiss_candidate(tenant_id: str, datasource_id: str,
                      person_id: str, candidate_person_id: str, *,
                      note: str = "", username: str = "") -> dict:
    """人工标记「不是同一人」；候选队列不再推荐这对组合。"""
    from ..models.base import get_meta_session
    from ..models.personnel import (
        PersonnelCandidateDismissal, PersonnelMaster,
    )

    person_id = str(person_id or "").strip()
    candidate_person_id = str(candidate_person_id or "").strip()
    if not person_id or not candidate_person_id:
        raise ValueError("person_id / candidate_person_id 不能为空")
    if person_id == candidate_person_id:
        raise ValueError("不能把自己标记为不是同一人")
    session = get_meta_session()
    try:
        ids = {r.id for r in session.query(PersonnelMaster).filter(
            PersonnelMaster.tenant_id == tenant_id,
            PersonnelMaster.datasource_id == datasource_id,
            PersonnelMaster.id.in_([person_id, candidate_person_id])).all()}
        if person_id not in ids or candidate_person_id not in ids:
            raise ValueError("人员不存在")
        row = (session.query(PersonnelCandidateDismissal)
               .filter(PersonnelCandidateDismissal.tenant_id == tenant_id,
                       PersonnelCandidateDismissal.datasource_id == datasource_id,
                       PersonnelCandidateDismissal.person_id == person_id,
                       PersonnelCandidateDismissal.candidate_person_id
                       == candidate_person_id).first())
        if row is None:
            row = PersonnelCandidateDismissal(
                id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                datasource_id=datasource_id, person_id=person_id,
                candidate_person_id=candidate_person_id,
                note=str(note or "")[:255], created_by=username,
                created_at=datetime.now())  # noqa: DTZ005
            session.add(row)
        else:
            row.note = str(note or "")[:255]
            row.created_by = username
        session.commit()
        return {"person_id": person_id,
                "candidate_person_id": candidate_person_id}
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def list_candidates(tenant_id: str, datasource_id: str) -> dict:
    """身份待核队列：candidate/unresolved 人员 + 可能的同一人建议。"""
    from ..models.base import get_meta_session
    from ..models.personnel import (
        PersonnelCandidateDismissal, PersonnelIdentifier, PersonnelMaster,
    )

    session = get_meta_session()
    try:
        dismissed = set()
        for item in (session.query(PersonnelCandidateDismissal)
                     .filter(PersonnelCandidateDismissal.tenant_id == tenant_id,
                             PersonnelCandidateDismissal.datasource_id
                             == datasource_id).all()):
            dismissed.add((item.person_id, item.candidate_person_id))
            dismissed.add((item.candidate_person_id, item.person_id))
        rows = (session.query(PersonnelMaster)
                .filter(PersonnelMaster.tenant_id == tenant_id,
                        PersonnelMaster.datasource_id == datasource_id,
                        PersonnelMaster.identity_status.in_(
                            ("candidate", "unresolved")))
                .order_by(PersonnelMaster.case_count.desc()).all())
        if not rows:
            return {"items": [], "total": 0}
        by_id = {row.id: row for row in rows}
        all_rows = (session.query(PersonnelMaster)
                    .filter(PersonnelMaster.tenant_id == tenant_id,
                            PersonnelMaster.datasource_id == datasource_id)
                    .all())
        all_by_id = {row.id: row for row in all_rows}
        idents = (session.query(PersonnelIdentifier)
                  .filter(PersonnelIdentifier.tenant_id == tenant_id,
                          PersonnelIdentifier.datasource_id == datasource_id)
                  .all())
        by_hash: dict[tuple[str, str], set[str]] = defaultdict(set)
        label: dict[tuple[str, str], str] = {}
        for item in idents:
            key = (item.kind, item.value_hash)
            by_hash[key].add(item.person_id)
            label.setdefault(key, item.value_mask)
        items = []
        for row in rows:
            suggestions: dict[str, dict] = {}
            # 同手机号/账户/设备/卡。
            for key, ids in by_hash.items():
                if row.id not in ids:
                    continue
                for other_id in ids:
                    if other_id == row.id or other_id not in all_by_id:
                        continue
                    other = all_by_id[other_id]
                    entry = suggestions.setdefault(other_id, {
                        "person_id": other_id,
                        "name": other.display_name,
                        "id_card_mask": other.id_card_mask,
                        "case_count": int(other.case_count or 0),
                        "reasons": [],
                    })
                    entry["reasons"].append(
                        {"kind": key[0], "mask": label.get(key, "")})
            # 同姓名 + 出生 + 性别。
            for other in all_rows:
                if (other.id == row.id or not row.birth or not row.display_name
                        or other.display_name != row.display_name
                        or other.birth != row.birth
                        or int(other.gender or 0) != int(row.gender or 0)):
                    continue
                entry = suggestions.setdefault(other.id, {
                    "person_id": other.id,
                    "name": other.display_name,
                    "id_card_mask": other.id_card_mask,
                    "case_count": int(other.case_count or 0),
                    "reasons": [],
                })
                if not any(x.get("kind") == "nbg" for x in entry["reasons"]):
                    entry["reasons"].append(
                        {"kind": "nbg", "mask": "姓名+出生+性别"})
            ranked = sorted(
                (x for x in suggestions.values()
                 if (row.id, x["person_id"]) not in dismissed),
                key=lambda x: (-len(x["reasons"]), -int(x["case_count"] or 0)))[:5]
            items.append({"person": _person_brief(row), "suggestions": ranked})
        return {"items": items, "total": len(items)}
    finally:
        session.close()


def list_overrides(tenant_id: str, datasource_id: str) -> dict:
    """列出当前数据源的人工 merge/split，供撤销。"""
    from ..models.base import get_meta_session
    from ..models.personnel import PersonnelMaster, PersonnelOverride

    session = get_meta_session()
    try:
        rows = (session.query(PersonnelOverride)
                .filter(PersonnelOverride.tenant_id == tenant_id,
                        PersonnelOverride.datasource_id == datasource_id)
                .order_by(PersonnelOverride.created_at.desc()).all())
        ids = {r.source_person_id for r in rows} | {r.target_person_id for r in rows}
        names = {m.id: m.display_name for m in
                 session.query(PersonnelMaster).filter(
                     PersonnelMaster.tenant_id == tenant_id,
                     PersonnelMaster.datasource_id == datasource_id,
                     PersonnelMaster.id.in_(ids or {""})).all()}
        return {"items": [{
            "id": r.id, "kind": r.kind,
            "source_person_id": r.source_person_id,
            "source_name": names.get(r.source_person_id, ""),
            "target_person_id": r.target_person_id,
            "target_name": names.get(r.target_person_id, ""),
            "source_table": r.source_table, "source_id": r.source_id,
            "note": r.note,
            "created_at": r.created_at.isoformat() if r.created_at else "",
        } for r in rows], "total": len(rows)}
    finally:
        session.close()


def delete_override(tenant_id: str, datasource_id: str, override_id: str,
                    *, username: str = "") -> dict:
    """撤销一条人工 merge/split 并重建。"""
    from ..models.base import get_meta_session
    from ..models.control import ControlHit
    from ..models.personnel import PersonnelOverride, PersonnelWatch

    session = get_meta_session()
    try:
        row = (session.query(PersonnelOverride)
               .filter(PersonnelOverride.tenant_id == tenant_id,
                       PersonnelOverride.datasource_id == datasource_id,
                       PersonnelOverride.id == override_id).first())
        if row is None:
            raise ValueError("人工覆盖不存在")
        kind = row.kind
        source_person_id = row.source_person_id
        target_person_id = row.target_person_id
        source_watch_status = str(row.source_watch_status or "")
        source_watch_note = str(row.source_watch_note or "")
        source_hits = _json(row.source_hits_json, [])
        session.delete(row)
        # 撤销拆分：新人员会消失，连带清掉它的人工关注态与命中，避免孤儿。
        if kind == "split":
            (session.query(PersonnelWatch)
             .filter(PersonnelWatch.tenant_id == tenant_id,
                     PersonnelWatch.datasource_id == datasource_id,
                     PersonnelWatch.person_id == target_person_id)
             .delete(synchronize_session=False))
            (session.query(ControlHit)
             .filter(ControlHit.tenant_id == tenant_id,
                     ControlHit.datasource_id == datasource_id,
                     ControlHit.person_id == target_person_id)
             .delete(synchronize_session=False))
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    rebuilt = rebuild_person_index(tenant_id, datasource_id, username=username)
    watch_restored = False
    # 撤销合并：来源人员重新出现；恢复它原先的人工关注态（若目标那条还在，
    # 说明用户合并后又改过，不强行覆盖）。
    if kind == "merge" and source_watch_status:
        from ..models.personnel import PersonnelMaster, PersonnelWatch

        session = get_meta_session()
        try:
            exists = (session.query(PersonnelMaster.id)
                      .filter(PersonnelMaster.tenant_id == tenant_id,
                              PersonnelMaster.datasource_id == datasource_id,
                              PersonnelMaster.id == source_person_id).first())
            already = (session.query(PersonnelWatch.id)
                       .filter(PersonnelWatch.tenant_id == tenant_id,
                               PersonnelWatch.datasource_id == datasource_id,
                               PersonnelWatch.person_id == source_person_id).first())
            if exists and not already:
                session.add(PersonnelWatch(
                    id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                    datasource_id=datasource_id, person_id=source_person_id,
                    status=source_watch_status, note=source_watch_note,
                    updated_by=username, updated_at=datetime.now()))  # noqa: DTZ005
                session.commit()
                watch_restored = True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
    hits_restored = 0
    if kind == "merge" and source_hits:
        from ..models.personnel import PersonnelMaster

        session = get_meta_session()
        try:
            source_row = (session.query(PersonnelMaster)
                          .filter(PersonnelMaster.tenant_id == tenant_id,
                                  PersonnelMaster.datasource_id == datasource_id,
                                  PersonnelMaster.id == source_person_id).first())
            if source_row is not None:
                for snap in source_hits:
                    if not isinstance(snap, dict):
                        continue
                    rule_id = str(snap.get("rule_id") or "")
                    if not rule_id:
                        continue
                    existing = (session.query(ControlHit)
                                .filter(ControlHit.tenant_id == tenant_id,
                                        ControlHit.datasource_id == datasource_id,
                                        ControlHit.rule_id == rule_id,
                                        ControlHit.person_id == source_person_id)
                                .first())
                    if existing is not None:
                        continue
                    moved = None
                    if not snap.get("deleted") and snap.get("hit_id"):
                        moved = (session.query(ControlHit)
                                 .filter(ControlHit.tenant_id == tenant_id,
                                         ControlHit.datasource_id == datasource_id,
                                         ControlHit.id == snap["hit_id"]).first())
                    if moved is not None and moved.person_id == target_person_id:
                        moved.person_id = source_person_id
                        moved.person_name = source_row.display_name or moved.person_name
                        moved.id_card_mask = (source_row.id_card_mask
                                              or moved.id_card_mask)
                        hits_restored += 1
                        continue
                    session.add(ControlHit(
                        id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                        datasource_id=datasource_id, rule_id=rule_id,
                        person_id=source_person_id,
                        person_name=source_row.display_name or "",
                        id_card_mask=source_row.id_card_mask or "",
                        status=str(snap.get("status") or "new"),
                        risk_level=str(snap.get("risk_level") or "none"),
                        watch_status=str(snap.get("watch_status") or "none"),
                        evidence_json=str(snap.get("evidence_json") or "{}"),
                        case_ids_json=str(snap.get("case_ids_json") or "[]"),
                        hit_count=int(snap.get("hit_count") or 1),
                        note=str(snap.get("note") or "")[:255],
                        assigned_to=str(snap.get("assigned_to") or "")[:64],
                        handled_by=str(snap.get("handled_by") or "")[:64],
                        created_at=_dt(snap.get("created_at")),
                        last_seen_at=_dt(snap.get("last_seen_at")),
                        updated_at=_dt(snap.get("updated_at")),
                    ))
                    hits_restored += 1
                session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
    return {"removed": True, "kind": kind, "watch_restored": watch_restored,
            "hits_restored": hits_restored, **rebuilt}


def merge_persons(tenant_id: str, datasource_id: str, source_person_id: str,
                  target_person_id: str, *, note: str = "",
                  username: str = "") -> dict:
    """人工合并：source 的来源行归到 target；写覆盖后立即重建。"""
    from ..models.base import get_meta_session
    from ..models.control import ControlHit
    from ..models.personnel import (
        PersonnelMaster, PersonnelOverride, PersonnelWatch,
    )

    source_person_id = str(source_person_id or "").strip()
    target_person_id = str(target_person_id or "").strip()
    if not source_person_id or not target_person_id:
        raise ValueError("source_person_id / target_person_id 不能为空")
    if source_person_id == target_person_id:
        raise ValueError("不能合并到同一个人")
    session = get_meta_session()
    try:
        masters = {row.id: row for row in session.query(PersonnelMaster).filter(
            PersonnelMaster.tenant_id == tenant_id,
            PersonnelMaster.datasource_id == datasource_id,
            PersonnelMaster.id.in_([source_person_id, target_person_id])).all()}
        if source_person_id not in masters or target_person_id not in masters:
            raise ValueError("人员不存在（先重建人员索引）")
        target_row = masters[target_person_id]
        merge_map, _split = _load_overrides(tenant_id, datasource_id)
        if _resolve_merge(target_person_id, merge_map) == source_person_id:
            raise ValueError("合并会形成环，请先把目标人员从旧合并链里拆出来")
        dedupe = "merge:" + source_person_id
        row = (session.query(PersonnelOverride)
               .filter(PersonnelOverride.tenant_id == tenant_id,
                       PersonnelOverride.datasource_id == datasource_id,
                       PersonnelOverride.dedupe_key == dedupe).first())
        if row is None:
            row = PersonnelOverride(
                id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                datasource_id=datasource_id, kind="merge",
                dedupe_key=dedupe, source_person_id=source_person_id,
                target_person_id=target_person_id, note=str(note or "")[:255],
                created_by=username, created_at=datetime.now())  # noqa: DTZ005
            session.add(row)
        else:
            row.target_person_id = target_person_id
            row.note = str(note or "")[:255]
            row.created_by = username
        # 人工关注态与已有布控命中跟着人员走，避免 source 消失后变孤儿。
        source_watch = (session.query(PersonnelWatch)
                        .filter(PersonnelWatch.tenant_id == tenant_id,
                                PersonnelWatch.datasource_id == datasource_id,
                                PersonnelWatch.person_id == source_person_id)
                        .first())
        target_watch = (session.query(PersonnelWatch)
                        .filter(PersonnelWatch.tenant_id == tenant_id,
                                PersonnelWatch.datasource_id == datasource_id,
                                PersonnelWatch.person_id == target_person_id)
                        .first())
        # 快照来源关注态；撤销合并时恢复。
        row.source_watch_status = str(source_watch.status or "") if source_watch else ""
        row.source_watch_note = str(source_watch.note or "") if source_watch else ""
        if source_watch is not None:
            if target_watch is not None:
                session.delete(source_watch)
            else:
                source_watch.person_id = target_person_id
        target_rules = {
            h.rule_id for h in session.query(ControlHit).filter(
                ControlHit.tenant_id == tenant_id,
                ControlHit.datasource_id == datasource_id,
                ControlHit.person_id == target_person_id).all()
        }
        hit_snapshots = []
        for hit in session.query(ControlHit).filter(
                ControlHit.tenant_id == tenant_id,
                ControlHit.datasource_id == datasource_id,
                ControlHit.person_id == source_person_id).all():
            snapshot = {
                "hit_id": hit.id, "rule_id": hit.rule_id,
                "person_id": source_person_id, "status": hit.status,
                "risk_level": hit.risk_level,
                "watch_status": hit.watch_status,
                "evidence_json": hit.evidence_json,
                "case_ids_json": hit.case_ids_json,
                "hit_count": int(hit.hit_count or 0),
                "note": hit.note, "assigned_to": hit.assigned_to,
                "handled_by": hit.handled_by,
                "created_at": hit.created_at.isoformat() if hit.created_at else "",
                "last_seen_at": hit.last_seen_at.isoformat()
                if hit.last_seen_at else "",
                "updated_at": hit.updated_at.isoformat() if hit.updated_at else "",
                # 目标已有同规则命中 ⇒ 来源这条被删除；撤销时要恢复快照。
                "deleted": hit.rule_id in target_rules,
            }
            hit_snapshots.append(snapshot)
            if hit.rule_id in target_rules:
                session.delete(hit)   # 同规则已有一条，保留目标那条
            else:
                hit.person_id = target_person_id
                hit.person_name = target_row.display_name or hit.person_name
                hit.id_card_mask = target_row.id_card_mask or hit.id_card_mask
        row.source_hits_json = json.dumps(hit_snapshots, ensure_ascii=False)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    rebuilt = rebuild_person_index(tenant_id, datasource_id, username=username)
    return {"source_person_id": source_person_id,
            "target_person_id": target_person_id, **rebuilt}


def split_person_row(tenant_id: str, datasource_id: str, person_id: str,
                     source_table: str, source_id: str, *,
                     note: str = "", username: str = "") -> dict:
    """人工拆分：把一条来源行从原人员拆成新人员；写覆盖后立即重建。"""
    from ..models.base import get_meta_session
    from ..models.personnel import PersonnelCaseLink, PersonnelOverride

    source_table = str(source_table or "").strip()
    source_id = str(source_id or "").strip()
    if source_table not in ("case_suspect", "case_victim") or not source_id:
        raise ValueError("source_table/source_id 不合法")
    session = get_meta_session()
    try:
        link = (session.query(PersonnelCaseLink)
                .filter(PersonnelCaseLink.tenant_id == tenant_id,
                        PersonnelCaseLink.datasource_id == datasource_id,
                        PersonnelCaseLink.person_id == person_id,
                        PersonnelCaseLink.source_table == source_table,
                        PersonnelCaseLink.source_id == source_id).first())
        if link is None:
            raise ValueError("这条来源行不属于该人员")
        new_person_id = uuid.uuid4().hex[:16]
        dedupe = "split:" + source_table + ":" + source_id
        row = (session.query(PersonnelOverride)
               .filter(PersonnelOverride.tenant_id == tenant_id,
                       PersonnelOverride.datasource_id == datasource_id,
                       PersonnelOverride.dedupe_key == dedupe).first())
        if row is None:
            row = PersonnelOverride(
                id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                datasource_id=datasource_id, kind="split",
                dedupe_key=dedupe, source_person_id=person_id,
                target_person_id=new_person_id, source_table=source_table,
                source_id=source_id, note=str(note or "")[:255],
                created_by=username, created_at=datetime.now())  # noqa: DTZ005
            session.add(row)
        else:
            new_person_id = row.target_person_id
            row.source_person_id = person_id
            row.note = str(note or "")[:255]
            row.created_by = username
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    rebuilt = rebuild_person_index(tenant_id, datasource_id, username=username)
    return {"source_person_id": person_id, "new_person_id": new_person_id,
            "source_table": source_table, "source_id": source_id, **rebuilt}


def _watch_rows(session, tenant_id: str, datasource_id: str,
                person_ids=None) -> dict:
    from ..models.personnel import PersonnelWatch

    q = session.query(PersonnelWatch).filter(
        PersonnelWatch.tenant_id == tenant_id,
        PersonnelWatch.datasource_id == datasource_id)
    if person_ids is not None:
        ids = list(person_ids)
        if not ids:
            return {}
        q = q.filter(PersonnelWatch.person_id.in_(ids))
    return {row.person_id: row for row in q.all()
            if row.status in ("confirmed", "excluded", "suspended")}


def _watch_expiry(row, now: datetime) -> tuple[str, int, bool]:
    """返回 (期限 iso, 剩余天数, 是否到期)。⛔ 不改状态，到期仍算列管。"""
    if row is None or row.status != "confirmed" or row.valid_until is None:
        return "", 0, False
    left = (row.valid_until - now).days
    return row.valid_until.isoformat(), max(0, left), left < 0


def _open_hit_counts(tenant_id: str, datasource_id: str,
                     person_ids) -> dict[str, int]:
    """待处置命中数（new/acknowledged），供 Q4 回灌。失败 ⇒ 空，不影响列管。"""
    ids = [str(x) for x in (person_ids or []) if x]
    if not ids:
        return {}
    from ..models.base import get_meta_session
    from ..models.control import ControlHit

    session = get_meta_session()
    try:
        rows = (session.query(ControlHit)
                .filter(ControlHit.tenant_id == tenant_id,
                        ControlHit.datasource_id == datasource_id,
                        ControlHit.person_id.in_(ids),
                        ControlHit.status.in_(
                            ("new", "acknowledged"))).all())
        out: dict[str, int] = defaultdict(int)
        for row in rows:
            out[row.person_id] += int(row.hit_count or 0)
        return dict(out)
    except Exception:  # noqa: BLE001
        return {}
    finally:
        session.close()


def _victim_watch_rows(session, tenant_id: str, datasource_id: str,
                       person_ids=None) -> dict:
    from ..models.personnel import PersonnelVictimWatch

    q = session.query(PersonnelVictimWatch).filter(
        PersonnelVictimWatch.tenant_id == tenant_id,
        PersonnelVictimWatch.datasource_id == datasource_id)
    if person_ids is not None:
        ids = list(person_ids)
        if not ids:
            return {}
        q = q.filter(PersonnelVictimWatch.person_id.in_(ids))
    return {row.person_id: row for row in q.all()
            if row.status in ("pending", "contacted", "educated", "excluded")}


# 回访周期：保护动作不是一次性的，超过 SLA 没有新记录 ⇒ 回访超期。
# urgent/pending 3 天；contacted/educated/watch 14 天；routine 90 天。
_VICTIM_FOLLOW_UP_SLA = {
    "pending": 3, "urgent": 3, "contacted": 14, "educated": 14,
    "watch": 14, "routine": 90,
}


def _victim_follow_up(item: dict, row, now: datetime) -> tuple[int, int, bool]:
    """返回 (距上次保护动作天数, 周期, 是否超期)。"""
    listing = item.get("victim_listing") or {}
    status = (row.status if row is not None
              else str(listing.get("status") or ""))
    if status in ("", "none", "excluded", "unreachable"):
        return 0, 0, False
    sla = int(_VICTIM_FOLLOW_UP_SLA.get(status, 30))
    last = None
    if row is not None and row.updated_at is not None:
        last = row.updated_at
    else:
        last = _dt(listing.get("last_victim_time"))
    if last is None:
        return 0, sla, False
    days = max(0, (now - last).days)
    return days, sla, days > sla


def list_persons(tenant_id: str, datasource_id: str, *,
                 query: str = "", role: str = "", watch: str = "",
                 listing: str = "", risk: str = "", state: str = "",
                 q1: str = "", q2: str = "", recent_days: int = 0,
                 hit: str = "", limit: int = 100, offset: int = 0) -> dict:
    from sqlalchemy import or_

    from ..models.base import get_meta_session
    from ..models.control import ControlHit
    from ..models.personnel import PersonnelMaster

    limit = max(1, min(500, int(limit or 100)))
    offset = max(0, int(offset or 0))
    session = get_meta_session()
    try:
        base = session.query(PersonnelMaster).filter(
            PersonnelMaster.tenant_id == tenant_id,
            PersonnelMaster.datasource_id == datasource_id)
        text = str(query or "").strip()
        if text:
            like = "%" + text + "%"
            base = base.filter(or_(
                PersonnelMaster.display_name.like(like),
                PersonnelMaster.aliases_json.like(like),
                PersonnelMaster.id_card_mask.like(like)))
        if role in ("suspect", "victim"):
            base = base.filter(PersonnelMaster.role_flags.like("%" + role + "%"))
        # 人员规模在批 2 仍是“数据源内全量”；排序/关注态筛选先在内存做，
        # 避免为 watch 表再拼一层 join 把 SQL 复杂度拉起来。
        rows = base.order_by(PersonnelMaster.case_count.desc(),
                             PersonnelMaster.last_case_time.desc(),
                             PersonnelMaster.display_name.asc()).all()
        ids = [row.id for row in rows]
        watches = _watch_rows(session, tenant_id, datasource_id, ids)
        victim_watches = _victim_watch_rows(
            session, tenant_id, datasource_id, ids)
        hits_by = defaultdict(list)
        try:
            for h in (session.query(ControlHit)
                      .filter(ControlHit.tenant_id == tenant_id,
                              ControlHit.datasource_id == datasource_id,
                              ControlHit.person_id.in_(ids)).all()):
                hits_by[h.person_id].append(h)
        except Exception:  # noqa: BLE001
            # 布控表缺失/未初始化时 personnel 列表仍要能开；⛔ 别让筛选把页打 502。
            hits_by = defaultdict(list)
        now = datetime.now()  # noqa: DTZ005
        items = []
        for row in rows:
            w = watches.get(row.id)
            vw = victim_watches.get(row.id)
            item = _person_brief(
                row, w.status if w else None, vw.status if vw else None)
            person_hits = hits_by.get(row.id, [])
            item["hit_count"] = sum(int(h.hit_count or 0)
                                    for h in person_hits)
            item["hit_open_count"] = sum(
                int(h.hit_count or 0) for h in person_hits
                if h.status in ("new", "acknowledged"))
            item["hit_statuses"] = sorted({h.status for h in person_hits
                                           if h.status})
            if person_hits:
                latest = max(
                    person_hits,
                    key=lambda h: (h.updated_at or h.last_seen_at
                                   or h.created_at or datetime.min))
                item["hit_latest_status"] = latest.status
                item["hit_latest_at"] = (
                    (latest.updated_at or latest.last_seen_at
                     or latest.created_at).isoformat()
                    if (latest.updated_at or latest.last_seen_at
                        or latest.created_at) else "")
            else:
                item["hit_latest_status"] = ""
                item["hit_latest_at"] = ""
            valid_until, days_left, expired = _watch_expiry(w, now)
            item["watch_valid_until"] = valid_until
            item["watch_days_left"] = days_left
            item["watch_expired"] = expired
            days, sla, due = _victim_follow_up(item, vw, now)
            item["victim_follow_up_days"] = days
            item["victim_follow_up_sla"] = sla
            item["victim_follow_up_due"] = due
            item["victim_watch_updated_at"] = (
                vw.updated_at.isoformat() if vw and vw.updated_at else "")
            items.append(item)
        if watch in ("confirmed", "candidate", "excluded", "suspended",
                     "none"):
            items = [item for item in items if item["watch_status"] == watch]
        if listing in ("listed", "conditional", "none"):
            items = [item for item in items
                     if item.get("listing_status") == listing]
        if risk in ("high", "medium", "low", "none"):
            items = [item for item in items if item.get("risk_level") == risk]
        if q1 in ("A", "B", "C"):
            items = [item for item in items
                     if ((item.get("listing") or {}).get("q1") or {})
                     .get("level") == q1]
        if q2 in ("high", "medium", "low", "none"):
            items = [item for item in items
                     if ((item.get("listing") or {}).get("q2") or {})
                     .get("level") == q2]
        days = max(0, min(3650, int(recent_days or 0)))
        if days:
            cutoff = now - timedelta(days=days)
            items = [item for item in items
                     if _dt(item.get("last_case_time")) is not None
                     and _dt(item.get("last_case_time")) >= cutoff]
        if hit in ("any", "open", "new", "acknowledged", "handled",
                   "dismissed"):
            if hit == "any":
                items = [item for item in items if item.get("hit_count")]
            elif hit == "open":
                items = [item for item in items
                         if item.get("hit_open_count")]
            else:
                items = [item for item in items
                         if hit in (item.get("hit_statuses") or [])]
        # 单一口径筛选：人工关注态 + 自动 conditional 合在一组，避免前端
        # 同时摆「关注态」和「列管」两排几乎重复的药丸。
        if state in ("confirmed", "candidate", "suspended", "excluded"):
            items = [item for item in items if item["watch_status"] == state]
        elif state == "expired":
            items = [item for item in items if item.get("watch_expired")]
        elif state == "conditional":
            items = [item for item in items
                     if item["watch_status"] == "none"
                     and item.get("listing_status") == "conditional"]
        elif state == "none":
            items = [item for item in items
                     if item["watch_status"] == "none"
                     and item.get("listing_status") != "conditional"]
        elif state == "v_due":
            items = [item for item in items
                     if item.get("victim_follow_up_due")]
        elif state == "v_pending":
            items = [item for item in items
                     if item.get("victim_watch_status") == "pending"
                     or (not item.get("victim_watch_status")
                         and (item.get("victim_listing") or {}).get("status")
                         in ("urgent", "watch"))]
        elif state in ("v_contacted", "v_educated", "v_excluded"):
            wanted = state[2:]
            items = [item for item in items
                     if item.get("victim_watch_status") == wanted]
        elif state == "repeat_victim":
            items = [item for item in items
                     if int(((item.get("victim_listing") or {})
                             .get("victim_case_count") or 0)) >= 2]
        summary = {
            "total": len(items),
            "resolved": sum(1 for x in items
                            if x["identity_status"] == "resolved"),
            "candidate": sum(1 for x in items
                             if x["identity_status"] == "candidate"),
            "unresolved": sum(1 for x in items
                              if x["identity_status"] == "unresolved"),
            "suspect": sum(1 for x in items if "suspect" in x["role_flags"]),
            "victim": sum(1 for x in items if "victim" in x["role_flags"]),
            "prior": sum(1 for x in items if x["prior_record"] == 1),
            "multi_case": sum(1 for x in items if x["case_count"] >= 2),
            "watch_confirmed": sum(1 for x in items
                                   if x["watch_status"] == "confirmed"),
            "watch_candidate": sum(1 for x in items
                                   if x["watch_status"] == "candidate"),
            "watch_excluded": sum(1 for x in items
                                  if x["watch_status"] == "excluded"),
            "watch_suspended": sum(1 for x in items
                                   if x["watch_status"] == "suspended"),
            "watch_expired": sum(1 for x in items
                                 if x.get("watch_expired")),
            "high_risk": sum(1 for x in items if x["risk_level"] == "high"),
            "q1a": sum(1 for x in items
                       if ((x.get("listing") or {}).get("q1") or {})
                       .get("level") == "A"),
            "listed": sum(1 for x in items
                          if x.get("listing_status") == "listed"),
            "conditional": sum(1 for x in items
                               if x.get("listing_status") == "conditional"),
            "deferred": sum(
                1 for x in items
                if ((x.get("listing") or {}).get("q4") or {}).get("level")
                == "defer"),
            # 挂起 = 人工挂起 ∪ 四问 conditional，同一人只算一次。
            "held": sum(
                1 for x in items
                if x.get("watch_status") == "suspended"
                or x.get("listing_status") == "conditional"),
            "victim_pending": sum(
                1 for x in items
                if x.get("victim_watch_status") == "pending"),
            "victim_contacted": sum(
                1 for x in items
                if x.get("victim_watch_status") == "contacted"),
            "victim_educated": sum(
                1 for x in items
                if x.get("victim_watch_status") == "educated"),
            "repeat_victims": sum(
                1 for x in items
                if int(((x.get("victim_listing") or {})
                        .get("victim_case_count") or 0)) >= 2),
            "victim_due": sum(1 for x in items
                              if x.get("victim_follow_up_due")),
            "hit_people": sum(1 for x in items if x.get("hit_count")),
            "hit_open_people": sum(1 for x in items
                                   if x.get("hit_open_count")),
        }
        return {"items": items[offset:offset + limit],
                "total": len(items), "summary": summary}
    finally:
        session.close()


def reveal_identifiers(tenant_id: str, datasource_id: str,
                       person_id: str) -> dict:
    """现取明文标识（身份证/手机/账户/设备/卡），⛔ 不落元库、⛔ 回列表。

    调用方必须先做角色门 + 审计；这里只负责按 `person_case_links` 回客户库取原值。
    """
    from ..models.base import get_meta_session
    from ..models.personnel import PersonnelCaseLink, PersonnelMaster

    session = get_meta_session()
    try:
        person = (session.query(PersonnelMaster)
                  .filter(PersonnelMaster.tenant_id == tenant_id,
                          PersonnelMaster.datasource_id == datasource_id,
                          PersonnelMaster.id == person_id).first())
        if person is None:
            raise ValueError("人员不存在")
        links = (session.query(PersonnelCaseLink)
                 .filter(PersonnelCaseLink.tenant_id == tenant_id,
                         PersonnelCaseLink.datasource_id == datasource_id,
                         PersonnelCaseLink.person_id == person_id).all())
        sources = [(x.source_table, x.source_id) for x in links]
    finally:
        session.close()

    engine = _connector(tenant_id, datasource_id).engine
    found: dict[tuple[str, str], dict] = {}

    def add(kind: str, value, source: str) -> None:
        text = str(value or "").strip()
        if not text:
            return
        for item in (text.replace("，", ",").split(",")
                     if kind == "phone" else [text]):
            item = item.strip()
            if item:
                found.setdefault((kind, item), {
                    "kind": kind, "value": item, "source": source})

    table_pk = {"case_suspect": ("suspect_id", "id_card", "phone"),
                "case_victim": ("victim_id", "id_card", "phone")}
    for table, source_id in sources:
        if table not in table_pk or not source_id:
            continue
        cols = _table_cols(engine, table)
        pk, id_col, phone_col = table_pk[table]
        if pk not in cols or not source_id:
            continue
        wanted = [c for c in (id_col, phone_col) if c in cols]
        if not wanted:
            continue
        try:
            with engine.connect() as conn:
                row = conn.execute(
                    text(f"SELECT {', '.join(_quote(engine, c) for c in wanted)} "
                         f"FROM {table} WHERE {_quote(engine, pk)}=:sid LIMIT 1"),
                    {"sid": source_id}).mappings().first()
        except Exception as e:  # noqa: BLE001
            logger.warning("重点人员明文取数失败（%s/%s）：%s",
                           table, source_id, e)
            continue
        if not row:
            continue
        for col in wanted:
            kind = "id_card" if col == id_col else "phone"
            add(kind, row.get(col), table)
        if table == "case_suspect":
            # 账户 / 设备 / 银行卡按 suspect_id 取。
            for aux_table, wanted_cols, kind_of in (
                    ("case_account", ("account_no", "register_phone"),
                     {"account_no": "account", "register_phone": "phone"}),
                    ("case_device", ("imei", "mac_addr"),
                     {"imei": "device", "mac_addr": "device"}),
                    ("case_bank_card", ("card_no",),
                     {"card_no": "card"})):
                aux_cols = _table_cols(engine, aux_table)
                if "suspect_id" not in aux_cols:
                    continue
                picked = [c for c in wanted_cols if c in aux_cols]
                if not picked:
                    continue
                try:
                    with engine.connect() as conn:
                        for aux in conn.execute(
                                text(f"SELECT {', '.join(_quote(engine, c) for c in picked)} "
                                     f"FROM {aux_table} "
                                     f"WHERE {_quote(engine, 'suspect_id')}=:sid"),
                                {"sid": source_id}).mappings().all():
                            for col in picked:
                                add(kind_of[col], aux.get(col), aux_table)
                except Exception as e:  # noqa: BLE001
                    logger.warning("重点人员辅助标识取数失败（%s）：%s",
                                   aux_table, e)
    ordered = sorted(found.values(),
                     key=lambda x: ({"id_card": 0, "phone": 1, "account": 2,
                                     "device": 3, "card": 4}.get(x["kind"], 9),
                                    x["value"]))
    return {"person_id": person_id, "items": ordered}


def all_person_briefs(tenant_id: str, datasource_id: str) -> list[dict]:
    """布控评估用：全部人员 + 人工关注态，⛔ 分页截断。"""
    from ..models.base import get_meta_session
    from ..models.personnel import PersonnelMaster

    session = get_meta_session()
    try:
        rows = (session.query(PersonnelMaster)
                .filter(PersonnelMaster.tenant_id == tenant_id,
                        PersonnelMaster.datasource_id == datasource_id)
                .order_by(PersonnelMaster.case_count.desc()).all())
        ids = [row.id for row in rows]
        watches = _watch_rows(session, tenant_id, datasource_id, ids)
        victim_watches = _victim_watch_rows(
            session, tenant_id, datasource_id, ids)
        return [_person_brief(
            row, watches[row.id].status if row.id in watches else None,
            victim_watches[row.id].status if row.id in victim_watches
            else None) for row in rows]
    finally:
        session.close()


def _dimension_rows(counter: dict, threshold: int,
                    applied: bool) -> tuple[list[dict], int]:
    """维度分布：小样本启用时把 <threshold 的组并成「其他（小样本）」。"""
    rows = [{"label": k, "count": v} for k, v in counter.items()]
    merged = 0
    if applied:
        big = [x for x in rows if int(x["count"] or 0) >= threshold]
        small = [x for x in rows if 0 < int(x["count"] or 0) < threshold]
        if small:
            big.append({
                "label": "其他（小样本）",
                "count": sum(int(x["count"] or 0) for x in small),
                "merged": len(small),
            })
            merged = len(small)
        rows = big
    rows.sort(key=lambda x: (-int(x["count"] or 0), str(x["label"])))
    return rows[:12], merged


def victim_analysis(tenant_id: str, datasource_id: str, *,
                    days: int = 90, scope: str = "all",
                    can_detail: bool = True) -> dict:
    """受害人手法 × 人群分析（只读派生表，⛔ 不碰客户库）。

    `scope` = all / repeat / pending / due；后三者先在受害人集合上收敛，
    再做手法/年龄/辖区聚合，避免“切换范围但数字没变”。
    """
    from ..models.base import get_meta_session
    from ..models.personnel import PersonnelCaseLink, PersonnelMaster
    from ..models.utilities import CaseTypeGovernance

    days = max(7, min(365, int(days or 90)))
    scope = str(scope or "all").strip().lower()
    if scope not in ("all", "repeat", "pending", "due"):
        scope = "all"
    session = get_meta_session()
    try:
        links = (session.query(PersonnelCaseLink)
                 .filter(PersonnelCaseLink.tenant_id == tenant_id,
                         PersonnelCaseLink.datasource_id == datasource_id,
                         PersonnelCaseLink.role == "victim").all())
        if not links:
            return {"victims": 0, "age_missing": 0, "cases": 0,
                    "repeat_victims": 0,
                    "amount": 0.0, "methods": [], "method_profiles": [], "bands": [],
                    "matrix": [], "districts": [], "occupations": [],
                    "trend": [], "repeat_list": [],
                    "suppression": {"applied": False, "threshold": 5,
                                    "cells": 0, "groups": 0},
                    "scope": scope, "can_detail": bool(can_detail),
                    "anchor": "", "window_days": days}
        person_ids = {link.person_id for link in links}
        people = {
            p.id: p for p in (session.query(PersonnelMaster)
                              .filter(PersonnelMaster.tenant_id == tenant_id,
                                      PersonnelMaster.datasource_id
                                      == datasource_id,
                                      PersonnelMaster.id.in_(list(person_ids)))
                              .all())}
        if scope != "all":
            case_sets: dict[str, set[str]] = defaultdict(set)
            for link in links:
                case_sets[link.person_id].add(str(link.case_id))
            watch_rows = _victim_watch_rows(
                session, tenant_id, datasource_id, list(person_ids))
            now_scope = datetime.now()  # noqa: DTZ005
            allowed: set[str] = set()
            for pid in person_ids:
                vw = watch_rows.get(pid)
                auto = {}
                person = people.get(pid)
                if person is not None:
                    try:
                        items = json.loads(person.risk_tags_json or "[]")
                    except (TypeError, ValueError):
                        items = []
                    for item in items if isinstance(items, list) else []:
                        if (isinstance(item, dict)
                                and item.get("key") == "victim_listing"):
                            auto = item.get("listing") or {}
                            break
                if scope == "repeat":
                    if len(case_sets.get(pid, set())) >= 2:
                        allowed.add(pid)
                elif scope == "pending":
                    status = vw.status if vw is not None else ""
                    if status == "pending" or (
                            not status
                            and str(auto.get("status") or "")
                            in ("urgent", "watch")):
                        allowed.add(pid)
                elif scope == "due":
                    _d, _s, due = _victim_follow_up(
                        {"victim_listing": auto}, vw, now_scope)
                    if due:
                        allowed.add(pid)
            links = [link for link in links if link.person_id in allowed]
            person_ids = {link.person_id for link in links}
            people = {pid: p for pid, p in people.items() if pid in person_ids}
            if not links:
                return {"victims": 0, "age_missing": 0, "cases": 0,
                        "repeat_victims": 0,
                        "amount": 0.0, "methods": [],
                        "method_profiles": [], "bands": [],
                        "matrix": [], "districts": [], "occupations": [],
                        "trend": [], "repeat_list": [],
                        "suppression": {"applied": False, "threshold": 5,
                                        "cells": 0, "groups": 0},
                        "scope": scope,
                        "can_detail": bool(can_detail),
                        "anchor": "", "window_days": days}
        codes = {str(link.case_type or "").strip() for link in links}
        codes.discard("")
        labels = {}
        if codes:
            try:
                for row in (session.query(CaseTypeGovernance)
                            .filter(CaseTypeGovernance.tenant_id == tenant_id,
                                    CaseTypeGovernance.datasource_id
                                    == datasource_id,
                                    CaseTypeGovernance.raw_code.in_(codes))
                            .all()):
                    labels[str(row.raw_code)] = (
                        str(row.canonical_label or "").strip()
                        or str(row.raw_name or "").strip()
                        or str(row.raw_code))
            except Exception:  # noqa: BLE001
                # 治理表是可选增强：缺表/字段漂移时退回原始类型码，⛔ 让分析页 500。
                labels = {}
        times = [link.case_time for link in links if link.case_time]
        anchor = max(times) if times else datetime.now()  # noqa: DTZ005
        anchor_day = anchor.date()
        start = anchor - timedelta(days=days)
        bands = ["<18", "18-30", "31-45", "46-60", "60+", "未知"]
        band_of = {}
        age_missing = 0
        # 🔴 按 person_ids 遍历，⛔ 不能只遍历 people：链接指向的人若不在
        # 主索引（孤儿/未重建）会被静默漏掉，六个年龄段合计小于受害人数。
        for pid in person_ids:
            p = people.get(pid)
            vage = int(getattr(p, "victim_age", 0) or 0)
            birth = str(getattr(p, "birth", "") or "")
            if 1 <= vage <= 120:
                age = vage
            elif len(birth) >= 4 and birth[:4].isdigit():
                age = max(0, anchor.year - int(birth[:4]))
            else:
                age = None
            if age is None:
                band_of[pid] = "未知"
                age_missing += 1
            else:
                band_of[pid] = ("<18" if age < 18 else "18-30" if age <= 30
                                else "31-45" if age <= 45
                                else "46-60" if age <= 60 else "60+")
        methods = {}
        districts = {}
        occupations = {}
        repeat = {}
        all_cases = set()
        trend_index = {}
        week_start = anchor_day - timedelta(days=anchor_day.weekday())
        trend = []
        for i in range(11, -1, -1):
            day = week_start - timedelta(days=7 * i)
            key = day.isoformat()
            trend_index[key] = len(trend)
            trend.append({"date": key[:10], "count": 0})
        total_amount = 0.0
        for link in links:
            p = people.get(link.person_id)
            if p is None:
                continue
            code = str(link.case_type or "").strip()
            method = labels.get(code) or code or "类型未登记"
            band = band_of.get(link.person_id, "未知")
            amount = float(link.amount or 0)
            total_amount += amount
            all_cases.add(str(link.case_id))
            m = methods.setdefault(method, {
                "label": method, "cases": set(), "victims": set(),
                "amount": 0.0, "bands": {b: 0 for b in bands},
                "occupations": defaultdict(int),
                "districts": defaultdict(int),
                "genders": defaultdict(int)})
            m["cases"].add(str(link.case_id))
            m["victims"].add(link.person_id)
            m["amount"] += amount
            m["bands"][band] += 1
            district = link.district or "辖区未知"
            m["districts"][district] += 1
            districts[district] = districts.get(district, 0) + 1
            occ = str(p.occupation or "").strip() or "职业未登记"
            m["occupations"][occ] += 1
            m["genders"][int(p.gender or 0)] += 1
            occupations[occ] = occupations.get(occ, 0) + 1
            r = repeat.setdefault(link.person_id, {
                "person_id": link.person_id, "name": p.display_name,
                "id_card_mask": p.id_card_mask, "cases": set(),
                "amount": 0.0, "last": link.case_time})
            r["cases"].add(str(link.case_id))
            r["amount"] += amount
            if link.case_time and (r["last"] is None
                                   or link.case_time > r["last"]):
                r["last"] = link.case_time
            if link.case_time and link.case_time >= start:
                d = link.case_time.date()
                ws = d - timedelta(days=d.weekday())
                idx = trend_index.get(ws.isoformat())
                if idx is not None:
                    trend[idx]["count"] += 1
        method_rows = sorted(methods.values(),
                             key=lambda x: (-len(x["cases"]),
                                            -x["amount"], x["label"]))
        repeat_all = [x for x in repeat.values() if len(x["cases"]) >= 2]
        repeat_count = len(repeat_all)

        def _top(counter) -> str:
            if not isinstance(counter, dict):
                return ""
            best = [(str(k), int(v or 0)) for k, v in counter.items()
                    if int(v or 0) > 0]
            return max(best, key=lambda kv: (kv[1], kv[0]))[0] if best else ""

        def _money(value: float) -> str:
            return (f"{value / 10000:.1f} 万" if value >= 10000
                    else f"{value:.0f} 元")

        method_profiles = []
        for m in method_rows[:8]:
            top_age = _top(m["bands"]) or "未知"
            top_occ = _top(m["occupations"]) or "职业未登记"
            top_dist = _top(m["districts"]) or "辖区未知"
            victims_n = len(m["victims"])
            repeat_n = sum(
                1 for pid in m["victims"]
                if len((repeat.get(pid) or {}).get("cases") or ()) >= 2)
            amount = float(m["amount"] or 0)
            genders = m["genders"]
            male = int(genders.get(1) or 0)
            female = int(genders.get(2) or 0)
            age_text = "年龄未知" if top_age == "未知" else top_age + " 岁"
            profile = ("「" + m["label"] + "」以 " + age_text + "、" +
                       top_occ + "、" + top_dist + " 为主；")
            profile += ("重复受害 " + str(repeat_n) + " 人" +
                        ("（占 " + str(round(repeat_n / victims_n * 100))
                         + "%）" if victims_n else "") + "；")
            profile += ("人均损失 " + _money(amount / victims_n)
                        if victims_n else "人均损失未知") + "。"
            method_profiles.append({
                "label": m["label"],
                "cases": len(m["cases"]),
                "victims": victims_n,
                "amount": round(amount, 2),
                "avg_amount": round(amount / victims_n, 2)
                if victims_n else 0.0,
                "top_age": top_age, "top_occupation": top_occ,
                "top_district": top_dist,
                "repeat_victims": repeat_n,
                "repeat_share": round(repeat_n / victims_n * 100)
                if victims_n else 0,
                "male": male, "female": female,
                "profile": profile,
            })
        for m in method_rows:
            m["case_count"] = len(m["cases"])
            m["victim_count"] = len(m["victims"])
            m.pop("cases", None)
            m.pop("victims", None)
        repeat_list = sorted(
            repeat_all, key=lambda x: (-len(x["cases"]), -x["amount"]))[:20]
        for x in repeat_list:
            x["case_count"] = len(x["cases"])
            x.pop("cases", None)
            x["last"] = x["last"].isoformat() if x["last"] else ""
            if not can_detail:
                # 只读角色：聚合可看，个人姓名/证件/最近时间不下发。
                x["name"] = "—"
                x["id_card_mask"] = ""
                x["last"] = ""
                x.pop("person_id", None)
        matrix = [{
            "label": m["label"],
            "total": m["case_count"],
            "bands": m["bands"],
        } for m in method_rows[:8]]
        # 小样本抑制：手法 × 年龄的交叉格最容易反推到个人。样本过小时
        # 抑制没有统计意义（全部是 1~2 人），只在大样本下启用。
        threshold = 5
        applied = len(person_ids) >= 20
        suppressed_cells = 0
        if applied:
            for row in matrix:
                for band in bands:
                    n = int(row["bands"].get(band) or 0)
                    if 0 < n < threshold:
                        row["bands"][band] = None
                        suppressed_cells += 1
        district_rows, district_merged = _dimension_rows(
            districts, threshold, applied)
        occupation_rows, occupation_merged = _dimension_rows(
            occupations, threshold, applied)
        return {
            "victims": len(person_ids),
            "age_missing": age_missing,
            "cases": len(all_cases),
            "repeat_victims": repeat_count,
            "amount": round(total_amount, 2),
            "methods": [{
                "label": m["label"], "cases": m["case_count"],
                "victims": m["victim_count"],
                "amount": round(m["amount"], 2),
            } for m in method_rows[:12]],
            "method_profiles": method_profiles,
            "bands": [{
                "label": b,
                "count": sum(1 for pid in person_ids
                             if band_of.get(pid) == b),
            } for b in bands],
            "matrix": matrix,
            "districts": district_rows,
            "occupations": occupation_rows,
            "trend": trend,
            "repeat_list": repeat_list,
            "suppression": {"applied": applied, "threshold": threshold,
                            "cells": suppressed_cells,
                            "groups": district_merged + occupation_merged},
            "scope": scope,
            "can_detail": bool(can_detail),
            "anchor": anchor.isoformat(),
            "window_days": days,
        }
    finally:
        session.close()


def export_victim_analysis_rows(tenant_id: str, datasource_id: str, *,
                                days: int = 90, scope: str = "all",
                                can_detail: bool = True) -> dict:
    """受害人群分析 CSV 行（聚合口径；只带脱敏证件，⛔ 不取明文）。"""
    d = victim_analysis(tenant_id, datasource_id, days=days, scope=scope,
                        can_detail=can_detail)
    bands = ["<18", "18-30", "31-45", "46-60", "60+", "未知"]
    rows: list[list] = []
    rows.append(["分析范围", d.get("scope") or scope])
    rows.append(["窗口天数", int(d.get("window_days") or days or 0)])
    rows.append(["数据截至", d.get("anchor") or ""])
    rows.append([])
    rows.append(["指标", "值"])
    rows.append(["受害人", d.get("victims") or 0])
    rows.append(["受害案件", d.get("cases") or 0])
    rows.append(["重复受害人", d.get("repeat_victims") or 0])
    rows.append(["涉案金额", d.get("amount") or 0])
    sup = d.get("suppression") or {}
    rows.append(["小样本抑制", "启用" if sup.get("applied") else "未启用"])
    rows.append([])
    rows.append(["高频手法", "案件数", "受害人数", "涉案金额"])
    for x in d.get("methods") or []:
        rows.append([x.get("label") or "", x.get("cases") or 0,
                     x.get("victims") or 0, x.get("amount") or 0])
    rows.append([])
    rows.append(["年龄段", "人数"])
    for x in d.get("bands") or []:
        rows.append([x.get("label") or "", x.get("count") or 0])
    rows.append([])
    rows.append(["手法", "合计"] + bands)
    for m in d.get("matrix") or []:
        cells = []
        for b in bands:
            v = (m.get("bands") or {}).get(b)
            cells.append("" if v is None else v)
        rows.append([m.get("label") or "", m.get("total") or 0] + cells)
    rows.append([])
    rows.append(["辖区", "受害记录"])
    for x in d.get("districts") or []:
        rows.append([x.get("label") or "", x.get("count") or 0])
    rows.append([])
    rows.append(["职业", "受害记录"])
    for x in d.get("occupations") or []:
        rows.append([x.get("label") or "", x.get("count") or 0])
    rows.append([])
    rows.append(["重复受害人", "脱敏证件", "案件数", "金额", "最近受害"])
    for x in d.get("repeat_list") or []:
        rows.append([x.get("name") or "", x.get("id_card_mask") or "",
                     x.get("case_count") or 0, x.get("amount") or 0,
                     x.get("last") or ""])
    return {"rows": rows, "scope": d.get("scope") or scope,
            "window_days": d.get("window_days") or days}


def export_personnel_rows(tenant_id: str, datasource_id: str,
                          *, raw: bool = False, limit: int = 1000,
                          victim_raw: bool = True) -> dict:
    """人员导出数据。`raw=True` 才现取明文；调用方负责角色门/审计。

    `victim_raw=False` 时，纯受害人只回脱敏证件，手机/账户/设备/卡留空；
    既是嫌疑人又是受害人的按嫌疑人放行（同一身份，服务于嫌疑人研判）。
    """
    people = all_person_briefs(tenant_id, datasource_id)[:max(1, min(2000, limit))]
    headers = ["人员ID", "姓名", "脱敏证件", "角色", "关注态", "列管状态",
               "列管依据", "风险等级", "风险标签", "案件数", "最近涉案",
               "籍贯", "职业", "前科"]
    if raw:
        headers += ["身份证", "手机号", "账户", "设备", "银行卡"]
    rows = []
    watch_text = {"confirmed": "已列管", "candidate": "待确认",
                  "excluded": "已排除", "suspended": "挂起", "none": "普通"}
    listing_text = {"listed": "可列管", "conditional": "暂不具备条件",
                    "none": "不列管"}
    for person in people:
        listing = person.get("listing") or {}
        row = [
            person["id"], person.get("name") or "", person.get("id_card_mask") or "",
            "/".join(person.get("role_flags") or []),
            watch_text.get(person.get("watch_status"), "普通"),
            listing_text.get(listing.get("status"), ""),
            listing.get("basis") or "",
            person.get("risk_level") or "none",
            "/".join(person.get("risk_tags") or []),
            person.get("case_count") or 0, person.get("last_case_time") or "",
            person.get("native_place") or "", person.get("occupation") or "",
            {1: "有", 0: "无"}.get(person.get("prior_record"), "未知"),
        ]
        if raw:
            roles = set(person.get("role_flags") or [])
            hide_victim = (not victim_raw and "victim" in roles
                           and "suspect" not in roles)
            values = {"id_card": [], "phone": [], "account": [],
                      "device": [], "card": []}
            if hide_victim:
                values["id_card"] = [person.get("id_card_mask") or ""]
            else:
                try:
                    revealed = reveal_identifiers(tenant_id, datasource_id,
                                                  person["id"])
                    for item in revealed.get("items") or []:
                        values.setdefault(item["kind"], []).append(
                            item["value"])
                except Exception as e:  # noqa: BLE001 —— 单行失败不阻断整张表
                    logger.warning("人员导出明文失败（%s）：%s",
                                   person["id"], e)
            row += [";".join(values[k]) for k in
                    ("id_card", "phone", "account", "device", "card")]
        rows.append(row)
    return {"headers": headers, "rows": rows, "raw": raw,
            "count": len(rows)}


def _record_watch_log(session, tenant_id: str, datasource_id: str,
                      person_id: str, from_status: str, to_status: str,
                      note: str, username: str, now: datetime) -> None:
    from ..models.personnel import PersonnelWatchLog

    session.add(PersonnelWatchLog(
        id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
        datasource_id=datasource_id, person_id=person_id,
        from_status=str(from_status or "none")[:16],
        to_status=str(to_status or "none")[:16],
        note=str(note or "")[:255], changed_by=username, created_at=now))


def _record_victim_watch_log(session, tenant_id: str, datasource_id: str,
                             person_id: str, from_status: str,
                             to_status: str, note: str, username: str,
                             now: datetime) -> None:
    from ..models.personnel import PersonnelVictimWatchLog

    session.add(PersonnelVictimWatchLog(
        id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
        datasource_id=datasource_id, person_id=person_id,
        from_status=str(from_status or "none")[:16],
        to_status=str(to_status or "none")[:16],
        note=str(note or "")[:255], changed_by=username, created_at=now))


def set_watch(tenant_id: str, datasource_id: str, person_id: str, *,
              status: str, note: str = "", username: str = "",
              days: int = 90) -> dict:
    """人工确认/排除重点人员；`status=clear` 删除人工态，回到规则候选。

    🔴 每次显式变更都追加 `person_watch_logs`；`person_watches` 只留最新态。
    """
    from ..models.base import get_meta_session
    from ..models.personnel import PersonnelMaster, PersonnelWatch

    state = str(status or "").strip()
    if state not in ("confirmed", "excluded", "suspended", "clear"):
        raise ValueError("status 必须是 confirmed / excluded / suspended / clear")
    session = get_meta_session()
    try:
        row = (session.query(PersonnelMaster)
               .filter(PersonnelMaster.tenant_id == tenant_id,
                       PersonnelMaster.datasource_id == datasource_id,
                       PersonnelMaster.id == person_id).first())
        if row is None:
            raise ValueError(f"人员不存在：{person_id}")
        watch = (session.query(PersonnelWatch)
                 .filter(PersonnelWatch.tenant_id == tenant_id,
                         PersonnelWatch.datasource_id == datasource_id,
                         PersonnelWatch.person_id == person_id).first())
        old_state = watch.status if watch else "none"
        now = datetime.now()  # noqa: DTZ005
        if state == "clear":
            if watch is not None:
                _record_watch_log(session, tenant_id, datasource_id, person_id,
                                  old_state, "none", note, username, now)
                session.delete(watch)
            session.commit()
            return {"person_id": person_id,
                    "watch_status": _person_brief(row)["watch_status"]}
        if watch is None:
            watch = PersonnelWatch(
                id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                datasource_id=datasource_id, person_id=person_id)
            session.add(watch)
        watch.status = state
        watch.note = str(note or "")[:255]
        watch.updated_by = username
        watch.updated_at = now
        # 列管期限只对 confirmed 生效；挂起/排除不保留旧期限，恢复列管时重算。
        term = max(1, min(3650, int(days or 90))) if state == "confirmed" else 0
        watch.valid_until = now + timedelta(days=term) if term else None
        _record_watch_log(session, tenant_id, datasource_id, person_id,
                          old_state, state, note, username, now)
        session.commit()
        return {"person_id": person_id, "watch_status": state,
                "watch_valid_until": (watch.valid_until.isoformat()
                                      if watch.valid_until else "")}
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def set_victim_watch(tenant_id: str, datasource_id: str, person_id: str, *,
                     status: str, note: str = "", username: str = "") -> dict:
    """受害人保护态；与嫌疑人 watch 分开存，`clear` 回到自动建议。

    🔴 每次显式变更追加 `person_victim_watch_logs`，最新态只在
    `person_victim_watches`；回访历史不能靠 `updated_at` 倒推。
    """
    from ..models.base import get_meta_session
    from ..models.personnel import PersonnelMaster, PersonnelVictimWatch

    state = str(status or "").strip()
    if state not in ("pending", "contacted", "educated", "excluded", "clear"):
        raise ValueError(
            "status 必须是 pending / contacted / educated / excluded / clear")
    session = get_meta_session()
    try:
        row = (session.query(PersonnelMaster)
               .filter(PersonnelMaster.tenant_id == tenant_id,
                       PersonnelMaster.datasource_id == datasource_id,
                       PersonnelMaster.id == person_id).first())
        if row is None:
            raise ValueError(f"人员不存在：{person_id}")
        watch = (session.query(PersonnelVictimWatch)
                 .filter(PersonnelVictimWatch.tenant_id == tenant_id,
                         PersonnelVictimWatch.datasource_id == datasource_id,
                         PersonnelVictimWatch.person_id == person_id).first())
        old_state = watch.status if watch else "none"
        now = datetime.now()  # noqa: DTZ005
        if state == "clear":
            if watch is not None:
                _record_victim_watch_log(
                    session, tenant_id, datasource_id, person_id,
                    old_state, "none", note, username, now)
                session.delete(watch)
            session.commit()
            brief = _person_brief(row)
            return {"person_id": person_id,
                    "victim_protection_status":
                    brief.get("victim_protection_status") or ""}
        if watch is None:
            watch = PersonnelVictimWatch(
                id=uuid.uuid4().hex[:16], tenant_id=tenant_id,
                datasource_id=datasource_id, person_id=person_id)
            session.add(watch)
        watch.status = state
        watch.note = str(note or "")[:255]
        watch.updated_by = username
        watch.updated_at = now
        _record_victim_watch_log(session, tenant_id, datasource_id, person_id,
                                 old_state, state, note, username, now)
        session.commit()
        return {"person_id": person_id, "victim_protection_status": state}
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def person_role_flags(tenant_id: str, datasource_id: str,
                      person_id: str) -> list[str]:
    """轻量取角色；明文权限判定用，⛔ 不拉整份一人一档。"""
    from ..models.base import get_meta_session
    from ..models.personnel import PersonnelMaster

    session = get_meta_session()
    try:
        row = (session.query(PersonnelMaster.role_flags)
               .filter(PersonnelMaster.tenant_id == tenant_id,
                       PersonnelMaster.datasource_id == datasource_id,
                       PersonnelMaster.id == person_id).first())
        if row is None:
            return []
        return [x for x in str(row[0] or "").split(",") if x]
    finally:
        session.close()


def rejudge_person(tenant_id: str, datasource_id: str, person_id: str, *,
                   username: str = "") -> dict:
    """只重算一个人的四问列管，⛔ 不重建全量索引。

    事实（links/identifiers/relations）already 在元库；串并簇仍取最近快照。
    用于新案/新关系进来后的单点刷新，避免全量重建把人工合并顺序打乱。
    """
    from sqlalchemy import or_

    from ..models.base import get_meta_session
    from ..models.personnel import (
        PersonnelCaseLink, PersonnelIdentifier, PersonnelMaster,
        PersonnelRelation,
    )

    session = get_meta_session()
    try:
        person = (session.query(PersonnelMaster)
                  .filter(PersonnelMaster.tenant_id == tenant_id,
                          PersonnelMaster.datasource_id == datasource_id,
                          PersonnelMaster.id == person_id).first())
        if person is None:
            raise ValueError(f"人员不存在：{person_id}")
        links = (session.query(PersonnelCaseLink)
                 .filter(PersonnelCaseLink.tenant_id == tenant_id,
                         PersonnelCaseLink.datasource_id == datasource_id,
                         PersonnelCaseLink.person_id == person_id).all())
        identifiers = (session.query(PersonnelIdentifier)
                       .filter(PersonnelIdentifier.tenant_id == tenant_id,
                               PersonnelIdentifier.datasource_id
                               == datasource_id,
                               PersonnelIdentifier.person_id == person_id)
                       .all())
        relations = (session.query(PersonnelRelation)
                     .filter(PersonnelRelation.tenant_id == tenant_id,
                             PersonnelRelation.datasource_id == datasource_id,
                             or_(
                                 PersonnelRelation.from_person_id == person_id,
                                 PersonnelRelation.to_person_id == person_id))
                     .all())
        case_clusters, snapshot_at = _similarity_case_clusters(tenant_id)
        now = datetime.now()  # noqa: DTZ005
        open_hits = _open_hit_counts(tenant_id, datasource_id, [person_id])
        _apply_listing_judgement(
            [person], links, identifiers, relations, case_clusters, now,
            snapshot_at=snapshot_at, open_hits=open_hits)
        session.commit()
        brief = _person_brief(person)
        return {
            "person_id": person_id,
            "username": username,
            "listing": brief.get("listing"),
            "listing_status": brief.get("listing_status") or "",
            "victim_listing": brief.get("victim_listing"),
            "judged_at": now.isoformat(),
        }
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _listing_status_of(person) -> str:
    try:
        items = json.loads(person.risk_tags_json or "[]")
    except (TypeError, ValueError):
        return ""
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and item.get("key") == "listing":
            return str((item.get("listing") or {}).get("status") or "")
    return ""


def rejudge_conditional(tenant_id: str, datasource_id: str, *,
                        username: str = "") -> dict:
    """新串并快照/新关系进来后，只重判「暂不具备条件」的人。

    ⛔ 不重判全部人员：人工已列管/已排除的状态不能被自动重算覆盖。
    事实全部从元库批量取，避免逐人 N+1。
    """
    from collections import defaultdict

    from sqlalchemy import or_

    from ..models.base import get_meta_session
    from ..models.personnel import (
        PersonnelCaseLink, PersonnelIdentifier, PersonnelMaster,
        PersonnelRelation,
    )

    session = get_meta_session()
    try:
        persons = (session.query(PersonnelMaster)
                   .filter(PersonnelMaster.tenant_id == tenant_id,
                           PersonnelMaster.datasource_id == datasource_id)
                   .all())
        targets = [p for p in persons
                   if _listing_status_of(p) == "conditional"]
        if not targets:
            return {"scanned": len(persons), "rejudged": 0,
                    "listed": 0, "conditional": 0, "username": username}
        ids = [p.id for p in targets]
        links_by: dict[str, list] = defaultdict(list)
        for row in (session.query(PersonnelCaseLink)
                    .filter(PersonnelCaseLink.tenant_id == tenant_id,
                            PersonnelCaseLink.datasource_id == datasource_id,
                            PersonnelCaseLink.person_id.in_(ids)).all()):
            links_by[row.person_id].append(row)
        ids_by: dict[str, list] = defaultdict(list)
        for row in (session.query(PersonnelIdentifier)
                    .filter(PersonnelIdentifier.tenant_id == tenant_id,
                            PersonnelIdentifier.datasource_id == datasource_id,
                            PersonnelIdentifier.person_id.in_(ids)).all()):
            ids_by[row.person_id].append(row)
        rels_by: dict[str, list] = defaultdict(list)
        for row in (session.query(PersonnelRelation)
                    .filter(PersonnelRelation.tenant_id == tenant_id,
                            PersonnelRelation.datasource_id == datasource_id,
                            or_(PersonnelRelation.from_person_id.in_(ids),
                                PersonnelRelation.to_person_id.in_(ids)))
                    .all()):
            rels_by[row.from_person_id].append(row)
            if row.to_person_id != row.from_person_id:
                rels_by[row.to_person_id].append(row)
        case_clusters, snapshot_at = _similarity_case_clusters(tenant_id)
        open_hits = _open_hit_counts(tenant_id, datasource_id, ids)
        now = datetime.now()  # noqa: DTZ005
        for person in targets:
            _apply_listing_judgement(
                [person], links_by.get(person.id, []),
                ids_by.get(person.id, []), rels_by.get(person.id, []),
                case_clusters, now, snapshot_at=snapshot_at,
                open_hits=open_hits)
        session.commit()
        listed = sum(1 for p in targets
                     if _listing_status_of(p) == "listed")
        conditional = sum(1 for p in targets
                          if _listing_status_of(p) == "conditional")
        return {"scanned": len(persons), "rejudged": len(targets),
                "listed": listed, "conditional": conditional,
                "username": username}
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def rejudge_for_cases(tenant_id: str, datasource_id: str, case_ids,
                      *, username: str = "") -> dict:
    """只重判这些案件上的人（快照补簇心后的增量重算）。"""
    from ..models.base import get_meta_session
    from ..models.personnel import PersonnelCaseLink

    ids = sorted({str(x) for x in (case_ids or []) if str(x)})
    if not ids:
        return {"persons": 0, "rejudged": 0, "username": username}
    session = get_meta_session()
    try:
        person_ids = sorted({
            row[0] for row in (
                session.query(PersonnelCaseLink.person_id)
                .filter(PersonnelCaseLink.tenant_id == tenant_id,
                        PersonnelCaseLink.datasource_id == datasource_id,
                        PersonnelCaseLink.case_id.in_(ids)).all())})
    finally:
        session.close()
    done = 0
    for pid in person_ids:
        try:
            rejudge_person(tenant_id, datasource_id, pid, username=username)
            done += 1
        except ValueError:
            continue
    return {"persons": len(person_ids), "rejudged": done,
            "username": username}


#: 新快照自动重判的安全上限：超过就跳过，避免大库在挖掘后台任务里卡死。
AUTO_REJUDGE_MAX_CONDITIONAL = 2000


def rejudge_all_conditional(tenant_id: str, *, username: str = "",
                            max_conditional: int = 0) -> dict:
    """新快照落库后：按数据源逐个重判「暂不具备条件」名单。

    `max_conditional` >0 且待重判人数超过上限 ⇒ 整体跳过并如实返回
    `skipped/reason`，避免挖掘任务被大库重判拖死。
    """
    from ..models.base import get_meta_session
    from ..models.personnel import PersonnelMaster

    session = get_meta_session()
    try:
        rows = (session.query(PersonnelMaster)
                .filter(PersonnelMaster.tenant_id == tenant_id).all())
        datasets = sorted({str(r.datasource_id) for r in rows
                           if r.datasource_id is not None})
        pending = sum(1 for r in rows
                      if _listing_status_of(r) == "conditional")
        scanned = len(rows)
    finally:
        session.close()
    if max_conditional and pending > max_conditional:
        logger.warning(
            "快照更新后自动重判跳过：待重判 %s 人超过上限 %s（tenant=%s）",
            pending, max_conditional, tenant_id)
        return {"scanned": scanned, "rejudged": 0, "listed": 0,
                "conditional": pending, "datasources": len(datasets),
                "skipped": True, "reason": "too_many",
                "limit": max_conditional, "username": username}
    total = {"scanned": 0, "rejudged": 0, "listed": 0,
             "conditional": 0, "datasources": len(datasets),
             "skipped": False}
    for ds in datasets:
        try:
            one = rejudge_conditional(tenant_id, ds, username=username)
        except Exception as e:  # noqa: BLE001 —— 单个库失败不拖累其它库
            logger.warning("快照更新后重判失败（tenant=%s ds=%s）：%s",
                           tenant_id, ds, e)
            continue
        for key in ("scanned", "rejudged", "listed", "conditional"):
            total[key] += int(one.get(key) or 0)
    return total


def get_person(tenant_id: str, datasource_id: str, person_id: str) -> dict | None:
    from sqlalchemy import or_

    from ..models.base import get_meta_session
    from ..models.personnel import (
        PersonnelCaseLink, PersonnelIdentifier, PersonnelMaster,
        PersonnelRelation, PersonnelVictimWatch, PersonnelVictimWatchLog,
        PersonnelWatch, PersonnelWatchLog,
    )

    session = get_meta_session()
    try:
        row = (session.query(PersonnelMaster)
               .filter(PersonnelMaster.tenant_id == tenant_id,
                       PersonnelMaster.datasource_id == datasource_id,
                       PersonnelMaster.id == person_id).first())
        if row is None:
            return None
        watch = (session.query(PersonnelWatch)
                 .filter(PersonnelWatch.tenant_id == tenant_id,
                         PersonnelWatch.datasource_id == datasource_id,
                         PersonnelWatch.person_id == person_id).first())
        victim_watch = (session.query(PersonnelVictimWatch)
                        .filter(PersonnelVictimWatch.tenant_id == tenant_id,
                                PersonnelVictimWatch.datasource_id == datasource_id,
                                PersonnelVictimWatch.person_id == person_id)
                        .first())
        person = _person_brief(
            row, watch.status if watch else None,
            victim_watch.status if victim_watch else None)
        now = datetime.now()  # noqa: DTZ005
        follow_days, follow_sla, follow_due = _victim_follow_up(
            person, victim_watch, now)
        valid_until, days_left, expired = _watch_expiry(watch, now)
        person.update({
            "watch_valid_until": valid_until,
            "watch_days_left": days_left,
            "watch_expired": expired,
            "victim_follow_up_days": follow_days,
            "victim_follow_up_sla": follow_sla,
            "victim_follow_up_due": follow_due,
            "aliases": json.loads(row.aliases_json or "[]")
            if row.aliases_json else [],
            "industry": row.industry,
            "work_status": row.work_status,
            "family_status": row.family_status,
            "source_count": int(row.source_count or 0),
            "watch_note": watch.note if watch else "",
            "watch_updated_by": watch.updated_by if watch else "",
            "watch_updated_at": (watch.updated_at.isoformat()
                                 if watch and watch.updated_at else ""),
            "victim_watch_note": victim_watch.note if victim_watch else "",
            "victim_watch_updated_by": (
                victim_watch.updated_by if victim_watch else ""),
            "victim_watch_updated_at": (
                victim_watch.updated_at.isoformat()
                if victim_watch and victim_watch.updated_at else ""),
        })
        cases = (session.query(PersonnelCaseLink)
                 .filter(PersonnelCaseLink.person_id == person_id)
                 .order_by(PersonnelCaseLink.case_time.desc()).limit(200).all())
        identifiers = (session.query(PersonnelIdentifier)
                       .filter(PersonnelIdentifier.person_id == person_id)
                       .order_by(PersonnelIdentifier.kind,
                                 PersonnelIdentifier.value_mask).all())
        rels = (session.query(PersonnelRelation).filter(
            PersonnelRelation.tenant_id == tenant_id,
            PersonnelRelation.datasource_id == datasource_id,
            or_(PersonnelRelation.from_person_id == person_id,
                PersonnelRelation.to_person_id == person_id))
            .order_by(PersonnelRelation.confidence.desc()).limit(100).all())
        other_ids = set()
        for rel in rels:
            other_ids.add(rel.to_person_id if rel.from_person_id == person_id
                          else rel.from_person_id)
        others = {}
        if other_ids:
            for other in (session.query(PersonnelMaster)
                          .filter(PersonnelMaster.id.in_(other_ids)).all()):
                others[other.id] = other
        # 一人一档要能看到“这个人和布控发生过什么”，而不只是命中页里的当前状态。
        # 只读元库：规则被删也保留命中，规则名缺失时回落 rule_id。
        from ..models.control import ControlHit, ControlRule

        hits = (session.query(ControlHit)
                .filter(ControlHit.tenant_id == tenant_id,
                        ControlHit.datasource_id == datasource_id,
                        ControlHit.person_id == person_id)
                .order_by(ControlHit.last_seen_at.desc(),
                          ControlHit.created_at.desc())
                .limit(50).all())
        rule_names = {
            r.id: r.name for r in session.query(ControlRule).filter(
                ControlRule.tenant_id == tenant_id,
                ControlRule.datasource_id == datasource_id).all()}
        watch_logs = (session.query(PersonnelWatchLog)
                      .filter(PersonnelWatchLog.tenant_id == tenant_id,
                              PersonnelWatchLog.datasource_id == datasource_id,
                              PersonnelWatchLog.person_id == person_id)
                      .order_by(PersonnelWatchLog.created_at.desc())
                      .limit(50).all())
        victim_logs = (session.query(PersonnelVictimWatchLog)
                       .filter(
                           PersonnelVictimWatchLog.tenant_id == tenant_id,
                           PersonnelVictimWatchLog.datasource_id
                           == datasource_id,
                           PersonnelVictimWatchLog.person_id == person_id)
                       .order_by(PersonnelVictimWatchLog.created_at.desc())
                       .limit(50).all())
        return {
            "person": person,
            "cases": [{
                "case_id": c.case_id, "case_name": c.case_name,
                "case_type": c.case_type, "role": c.role,
                "case_time": c.case_time.isoformat() if c.case_time else "",
                "district": c.district, "amount": float(c.amount or 0),
                "arrest_status": int(c.arrest_status or -1),
                "source_table": c.source_table,
                "source_id": c.source_id,
            } for c in cases],
            "identifiers": [{
                "kind": i.kind, "mask": i.value_mask,
                "source_table": i.source_table,
            } for i in identifiers],
            "relations": [{
                "person_id": (rel.to_person_id if rel.from_person_id == person_id
                              else rel.from_person_id),
                "name": (others.get(
                    rel.to_person_id if rel.from_person_id == person_id
                    else rel.from_person_id).display_name
                    if others.get(rel.to_person_id if rel.from_person_id == person_id
                                  else rel.from_person_id) else ""),
                "relation_type": rel.relation_type,
                "confidence": float(rel.confidence or 0),
                "case_id": rel.case_id,
            } for rel in rels],
            "control_hits": [{
                "id": h.id,
                "rule_id": h.rule_id,
                "rule_name": rule_names.get(h.rule_id, h.rule_id),
                "status": h.status,
                "risk_level": h.risk_level,
                "watch_status": h.watch_status,
                "hit_count": int(h.hit_count or 0),
                "note": h.note,
                "assigned_to": h.assigned_to,
                "handled_by": h.handled_by,
                "created_at": h.created_at.isoformat() if h.created_at else "",
                "last_seen_at": (h.last_seen_at.isoformat()
                                 if h.last_seen_at else ""),
                "updated_at": h.updated_at.isoformat() if h.updated_at else "",
            } for h in hits],
            "watch_history": [{
                "id": w.id,
                "from_status": w.from_status,
                "to_status": w.to_status,
                "note": w.note,
                "changed_by": w.changed_by,
                "created_at": w.created_at.isoformat() if w.created_at else "",
            } for w in watch_logs],
            "victim_watch_history": [{
                "id": w.id,
                "from_status": w.from_status,
                "to_status": w.to_status,
                "note": w.note,
                "changed_by": w.changed_by,
                "created_at": w.created_at.isoformat() if w.created_at else "",
            } for w in victim_logs],
        }
    finally:
        session.close()
