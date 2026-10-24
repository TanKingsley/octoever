"""行级权限（RLS）策略存储与解析 —— `data/{tenant}/rls_policies.json`。

设计稿：`docs/archive/rls-design.md` §3 / §4 / §7。三条与既有 store 刻意不同的地方：

1. **不粘住缓存**：每次 `load()` 都 `stat()`，变了才重读。策略是安全边界，
   gunicorn 多 worker 下长期吃旧策略 = 管理员改了规则却不生效。
2. **解析失败 ≠ 未配置**：文件不存在 ⇒ `empty()`（升级前的存量状态，允许查询）；
   文件存在但坏 ⇒ `broken()`，查询一律拒绝。
3. **取值解析为空 ≠ 全量**：`on_missing="deny"`（默认）整单 403，
   因为「无权限」与「没有数据」必须可区分。
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..validator.rls_injector import RlsPredicate, get_table_refs, inject_rls, parse_for_rls

logger = logging.getLogger(__name__)

__all__ = [
    "RLS_MAX_VALUES",
    "ApplyResult",
    "RlsConfigError",
    "RlsPolicy",
    "RlsPolicyStore",
    "RlsRule",
    "apply_rls",
    "get_rls_store",
    "resolve",
]

RLS_MAX_VALUES = 500

VALID_OPS = ("=", "in", "like")
VALID_SOURCES = ("user", "role", "tenant", "user_attr", "literal")
VALID_ON_MISSING = ("deny", "empty")
SUPPORTED_VERSION = 1

# 错误码统一前缀，便于前端区分「业务无数据」与「被策略拒绝」（设计稿 §7）
ERR_BROKEN = "RLS_CONFIG_BROKEN"
ERR_PARSE = "RLS_PARSE_FAILED"
ERR_COVERAGE = "RLS_COVERAGE"
ERR_BYPASS = "RLS_BYPASS"


class RlsConfigError(ValueError):
    """策略文件形状不合规。加载时抛出 ⇒ 整个文件判为损坏。"""


def _as_str_list(value: Any, what: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise RlsConfigError(f"{what} 必须是数组")
    out: list[str] = []
    for v in value:
        if isinstance(v, bool) or not isinstance(v, (str, int, float)):
            raise RlsConfigError(f"{what} 只能是字符串/数字")
        out.append(str(v))
    return out


@dataclass
class RlsRule:
    id: str
    table: str
    column: str
    op: str
    source: str
    datasource: str = ""            # 🔴 必填（可 "*"）；缺省**不**回落 "*"
    db: str = ""                    # ""/"*" = 任意库
    key: str = ""
    values: list[str] = field(default_factory=list)
    on_missing: str = "deny"
    enabled: bool = True
    note: str = ""

    @classmethod
    def from_dict(cls, raw: Any) -> RlsRule:
        if not isinstance(raw, dict):
            raise RlsConfigError("rule 必须是对象")
        rid = str(raw.get("id") or "").strip()
        if not rid:
            raise RlsConfigError("rule 缺 id")
        table = str(raw.get("table") or "").strip()
        column = str(raw.get("column") or "").strip()
        if not table or not column:
            raise RlsConfigError(f"rule {rid}: table/column 不能为空")
        op = str(raw.get("op") or "=").lower()
        if op not in VALID_OPS:
            raise RlsConfigError(f"rule {rid}: op 不支持 {op!r}")
        source = str(raw.get("source") or "").lower()
        if source not in VALID_SOURCES:
            raise RlsConfigError(f"rule {rid}: source 不支持 {source!r}")
        # 🔴 缺省视为 "*" 会让规则串数据源 ⇒ 缺/空一律报错，绝不猜
        datasource = str(raw.get("datasource") or "").strip()
        if not datasource:
            raise RlsConfigError(f"rule {rid}: datasource 必填（跨数据源请显式写 \"*\"）")
        key = str(raw.get("key") or "").strip()
        if source == "user_attr" and not key:
            raise RlsConfigError(f"rule {rid}: source=user_attr 必须有 key")
        values = _as_str_list(raw.get("values"), f"rule {rid}.values")
        if source == "literal" and not values:
            raise RlsConfigError(f"rule {rid}: source=literal 必须有非空 values")
        if len(values) > RLS_MAX_VALUES:
            raise RlsConfigError(f"rule {rid}: values 超过 {RLS_MAX_VALUES} 条")
        on_missing = str(raw.get("on_missing") or "deny").lower()
        if on_missing not in VALID_ON_MISSING:
            raise RlsConfigError(f"rule {rid}: on_missing 只能是 deny/empty")
        enabled = raw.get("enabled", True)
        if not isinstance(enabled, bool):
            raise RlsConfigError(f"rule {rid}: enabled 必须是布尔")
        return cls(
            id=rid, table=table, column=column, op=op, source=source,
            datasource=datasource, db=str(raw.get("db") or "").strip(),
            key=key, values=values, on_missing=on_missing, enabled=enabled,
            note=str(raw.get("note") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "enabled": self.enabled, "datasource": self.datasource,
            "db": self.db, "table": self.table, "column": self.column,
            "op": self.op, "source": self.source, "key": self.key,
            "values": list(self.values), "on_missing": self.on_missing,
            "note": self.note,
        }


@dataclass
class RlsPolicy:
    version: int = SUPPORTED_VERSION
    enabled: bool = False
    updated_at: str = ""
    updated_by: str = ""
    admin_bypass_roles: list[str] = field(default_factory=lambda: ["super_admin"])
    user_attrs: dict[str, dict[str, Any]] = field(default_factory=dict)
    rules: list[RlsRule] = field(default_factory=list)
    broken_reason: str = ""

    @property
    def is_broken(self) -> bool:
        return bool(self.broken_reason)

    @property
    def active_rules(self) -> list[RlsRule]:
        return [r for r in self.rules if r.enabled]

    @classmethod
    def empty(cls) -> RlsPolicy:
        """文件不存在的存量状态：不过滤。"""
        return cls(enabled=False)

    @classmethod
    def broken(cls, reason: str) -> RlsPolicy:
        return cls(enabled=True, broken_reason=reason)

    @classmethod
    def from_dict(cls, raw: Any) -> RlsPolicy:
        if not isinstance(raw, dict):
            raise RlsConfigError("策略文件必须是 JSON 对象")
        version = raw.get("version", SUPPORTED_VERSION)
        if isinstance(version, bool) or not isinstance(version, int):
            raise RlsConfigError("version 必须是整数")
        if version != SUPPORTED_VERSION:
            raise RlsConfigError(f"不支持的 version={version}")
        enabled = raw.get("enabled", False)
        if not isinstance(enabled, bool):
            raise RlsConfigError("enabled 必须是布尔")
        roles = _as_str_list(raw.get("admin_bypass_roles") or ["super_admin"], "admin_bypass_roles")
        attrs_raw = raw.get("user_attrs") or {}
        if not isinstance(attrs_raw, dict):
            raise RlsConfigError("user_attrs 必须是对象")
        attrs: dict[str, dict[str, Any]] = {}
        for user, vals in attrs_raw.items():
            if not isinstance(vals, dict):
                raise RlsConfigError(f"user_attrs[{user}] 必须是对象")
            attrs[str(user)] = dict(vals)
        rules_raw = raw.get("rules") or []
        if not isinstance(rules_raw, list):
            raise RlsConfigError("rules 必须是数组")
        rules = [RlsRule.from_dict(r) for r in rules_raw]
        seen: set[str] = set()
        for r in rules:
            if r.id in seen:
                raise RlsConfigError(f"rule id 重复: {r.id}")
            seen.add(r.id)
        return cls(
            version=version, enabled=enabled,
            updated_at=str(raw.get("updated_at") or ""),
            updated_by=str(raw.get("updated_by") or ""),
            admin_bypass_roles=roles, user_attrs=attrs, rules=rules,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version, "enabled": self.enabled,
            "updated_at": self.updated_at, "updated_by": self.updated_by,
            "admin_bypass_roles": list(self.admin_bypass_roles),
            "user_attrs": {k: dict(v) for k, v in self.user_attrs.items()},
            "rules": [r.to_dict() for r in self.rules],
        }


class RlsPolicyStore:
    """按租户读写行级权限策略。🔴 形状异常一律 fail-closed。"""

    def __init__(self, tenant_id: str = "default", path: Path | None = None):
        if path is None:
            from ..config import settings
            path = settings.project_root / "data" / tenant_id / "rls_policies.json"
        self._path = Path(path)
        self._tenant_id = tenant_id
        self._lock = threading.Lock()
        self._policy: RlsPolicy | None = None
        # (mtime_ns, size, inode)：原子写每次 os.replace ⇒ inode 必变，
        # 补上「同一纳秒内同大小重写」这个 stat 分辨不了的窗口。
        self._stamp: tuple[int, int, int] | None = None
        # 「有具名数据源的规则因缺上下文被跳过」只吼一次（见 `apply_rls`）
        self._warned_no_ds = False

    @property
    def path(self) -> Path:
        return self._path

    def _stat_stamp(self) -> tuple[int, int, int] | None:
        try:
            st = self._path.stat()
        except FileNotFoundError:
            return None
        except OSError as e:
            logger.warning(f"RLS 策略文件 stat 失败: {self._path}, error={e}")
            raise
        return (st.st_mtime_ns, st.st_size, st.st_ino)

    def load(self) -> RlsPolicy:
        with self._lock:
            try:
                stamp = self._stat_stamp()
            except OSError as e:
                return RlsPolicy.broken(f"读策略文件失败: {e}")
            if stamp is not None and stamp == self._stamp and self._policy is not None:
                return self._policy
            policy = self._read(stamp)
            self._stamp = stamp
            self._policy = policy
            return policy

    def _read(self, stamp: tuple[int, int, int] | None) -> RlsPolicy:
        if stamp is None:
            # 文件不存在 ⇒ 从未配置，允许查询（升级兼容）。同时清掉旧缓存。
            return RlsPolicy.empty()
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeDecodeError) as e:
            logger.warning(f"⚠️ RLS 策略文件损坏: {self._path}, error={e}")
            return RlsPolicy.broken(f"策略文件损坏: {e}")
        try:
            return RlsPolicy.from_dict(raw)
        except RlsConfigError as e:
            logger.warning(f"⚠️ RLS 策略校验失败: {self._path}, error={e}")
            return RlsPolicy.broken(str(e))

    def save(self, policy: RlsPolicy, by: str = "") -> None:
        """校验 → 原子写 → 立刻重读。校验不过抛 `RlsConfigError` 且**不落盘**。"""
        # 落盘前先跑一遍完整校验（形状 + 逐规则），坏策略绝不写出去
        RlsPolicy.from_dict(policy.to_dict())
        # `astimezone()` 让 ruff 的 DTZ005 满意，同时把时区偏移写进字段（审计要能对齐）
        policy.updated_at = datetime.now().astimezone().isoformat(timespec="seconds")
        policy.updated_by = by or policy.updated_by
        from .atomic_write import atomic_write_json

        with self._lock:
            atomic_write_json(self._path, policy.to_dict())
            stamp = self._stat_stamp()
            self._stamp = stamp
            self._policy = policy

    def invalidate(self) -> None:
        """强制下次 `load()` 重读（测试与「保存后立即生效」用）。"""
        with self._lock:
            self._stamp = None
            self._policy = None


_stores: dict[str, RlsPolicyStore] = {}
_stores_lock = threading.Lock()


def get_rls_store(tenant_id: str = "default") -> RlsPolicyStore:
    with _stores_lock:
        if tenant_id not in _stores:
            _stores[tenant_id] = RlsPolicyStore(tenant_id=tenant_id)
        return _stores[tenant_id]


# ---------------------------------------------------------------- 解析与注入


@dataclass
class ApplyResult:
    sql: str = ""
    applied: int = 0
    blocked: str = ""               # 非空 = 拒绝原因（直接进 403 detail）
    code: str = ""                  # 错误码，见 ERR_*
    bypassed: bool = False
    rule_ids: list[str] = field(default_factory=list)
    # 落给前端/审计看「哪条规则作用在哪个表.列上」——`rule_ids` 只有 id，
    # 排障时还得回去翻策略文件
    rule_details: list[dict] = field(default_factory=list)
    # 🔴 仅 bypass 时有值：**若无权绕过的角色执行，本来会命中哪几条规则**。
    # 审计要答的问题不是「他绕过了」，而是「他绕过了什么」——空列表 = 放过也无所谓。
    would_rules: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.blocked


def _resolve_values(rule: RlsRule, username: str, role: str, tenant_id: str,
                    attrs: dict[str, dict[str, Any]]) -> tuple[str, ...]:
    """取值。空 = 无法确定数据范围（不是「全量」）。"""
    if rule.source == "user":
        return (username,) if username else ()
    if rule.source == "role":
        return (role,) if role else ()
    if rule.source == "tenant":
        return (tenant_id,) if tenant_id else ()
    if rule.source == "literal":
        return tuple(rule.values)
    # user_attr
    raw = (attrs.get(username) or {}).get(rule.key) if username else None
    if raw is None or raw == "":
        return ()
    if isinstance(raw, (str, int, float)) and not isinstance(raw, bool):
        return (str(raw),)
    if isinstance(raw, list):
        return tuple(str(v) for v in raw if not isinstance(v, bool) and str(v) != "")
    return ()


def _blocked(code: str, msg: str, sql: str) -> ApplyResult:
    return ApplyResult(sql=sql, blocked=f"{code}: {msg}", code=code)


def _matched_refs(rule: RlsRule, refs: list[tuple[str, str]],
                  db_name: str) -> list[tuple[str, str]]:
    """规则 × SQL 里的表引用 → 命中的引用。`resolve` 与 `_would_match` **共用这一份**，
    否则「绕过时本来会命中什么」的审计口径会与真实过滤漂移。"""
    out: list[tuple[str, str]] = []
    for ref_db, ref_name in refs:
        if ref_name.lower() != rule.table.lower():
            continue
        # 裸名引用用一个已知库名去比规则 db（请求只带一个库时才有意义）
        effective_db = ref_db or (db_name or "")
        if rule.db not in ("", "*") and rule.db.lower() != effective_db.lower():
            continue
        out.append((ref_db, ref_name))
    return out


def _would_match(policy: RlsPolicy, refs: list[tuple[str, str]],
                 datasource_id: str, db_name: str) -> list[str]:
    """不做取值解析：只答「这几条规则管的是不是本次 SQL 里的表」。"""
    ids: set[str] = set()
    for rule in policy.active_rules:
        if rule.datasource not in ("*", datasource_id or ""):
            continue
        if _matched_refs(rule, refs, db_name):
            ids.add(rule.id)
    return sorted(ids)


def _audit(username: str, detail: str, ip: str = "") -> None:
    """安全事件审计。⚠️ detail 里**只放规则 id / 表名**，绝不放用户属性值（辖区/单位）。"""
    from .audit_log import audit
    audit(username, "行级权限", detail, ip)


def resolve(policy: RlsPolicy, username: str, role: str, tenant_id: str,
            datasource_id: str = "", refs: list[tuple[str, str]] | None = None,
            db_name: str = "") -> list[RlsPredicate] | ApplyResult:
    """规则 × SQL 引用 → 谓词。返回值是 `ApplyResult` 表示已被拒绝。"""
    predicates: list[RlsPredicate] = []
    seen: set[tuple] = set()
    for rule in policy.active_rules:
        if rule.datasource not in ("*", datasource_id or ""):
            continue
        # 规则引用的表在 SQL 里出现了吗？没出现 ⇒ 不参与（也就不会因它拒绝）
        matched_refs = _matched_refs(rule, refs or [], db_name)
        if not matched_refs:
            continue

        values = _resolve_values(rule, username, role, tenant_id, policy.user_attrs)
        if values and len(values) > RLS_MAX_VALUES:
            return _blocked(ERR_BROKEN,
                            f"规则 {rule.id} 解析出 {len(values)} 个值，超过上限 {RLS_MAX_VALUES}", "")
        force_false = False
        if not values:
            if rule.on_missing == "empty":
                force_false = True
            else:
                msg = f"未配置数据范围（{rule.key or rule.source}），请联系管理员"
                return _blocked(f"RLS_MISSING_ATTR:{rule.key or rule.source}", msg, "")

        for ref_db, ref_name in matched_refs:
            key = (ref_db.lower(), ref_name.lower(), rule.column.lower(), rule.op,
                   tuple(values), force_false)
            if key in seen:
                continue
            seen.add(key)
            predicates.append(RlsPredicate(
                table=ref_name, column=rule.column, op=rule.op,
                values=tuple(values), force_false=force_false,
                rule_id=rule.id, db=ref_db,
            ))
    return predicates


def apply_rls(sql: str, tenant_id: str = "default", username: str = "", role: str = "",
              datasource_id: str = "", dialect: str | None = None,
              db_name: str = "", store: RlsPolicyStore | None = None,
              audit_ip: str = "", audit_enabled: bool = True) -> ApplyResult:
    """执行前的唯一接缝：策略 → 注入后的 SQL。失败一律 `blocked` 非空。

    审计也挂在这里（**唯一收口点**，任何新入口都不可能「接了过滤却忘了审计」）：
    拒绝 / 管理员绕过且本来会命中，各写一条。`audit_enabled=False` 给评估回放用
    （固定身份绕过是设计行为，写进去只会淹没真正的越权记录）。
    """
    policy_store = store or get_rls_store(tenant_id)
    policy = policy_store.load()

    if policy.is_broken:
        if audit_enabled:
            _audit(username, f'{{"blocked": "{ERR_BROKEN}"}}', audit_ip)
        return _blocked(ERR_BROKEN, "行级权限配置损坏，请联系管理员", sql)

    rules = [r for r in policy.active_rules
             if r.datasource in ("*", datasource_id or "")]
    # ⛔ 不能**静默**跳过「因缺数据源而没参与」的规则：`/execute-curated` 与
    # `datasource_id` 为空的调用点跑的是空间默认库，若该空间的规则全都绑在具名数据源上，
    # 用户会以为被保护了、其实一条都没生效。每进程每租户只吼一次（别刷日志）。
    if policy.enabled and not datasource_id:
        skipped_ds = sorted({r.datasource for r in policy.active_rules if r.datasource != "*"})
        if skipped_ds and not policy_store._warned_no_ds:
            policy_store._warned_no_ds = True
            logger.warning(
                f"⚠️ 行级权限：本次查询没有数据源上下文（tenant={tenant_id}），"
                f"下列数据源的规则**未参与**匹配: {skipped_ds}；"
                "若它们在默认库上也应生效，请把规则的 datasource 改成 \"*\"")
    if not policy.enabled or not rules:
        # 未配置 / 显式关闭 / 本数据源无规则 —— 不过滤（升级兼容，见 §7 首行）
        return ApplyResult(sql=sql)

    if role and role in policy.admin_bypass_roles:
        # 绕过只给白名单角色。审计要答「他绕过了什么」，所以仍要把命中的规则算出来（§11）。
        would: list[str] = []
        try:
            would = _would_match(policy, get_table_refs(sql, dialect), datasource_id, db_name)
        except Exception as e:  # noqa: BLE001 — 审计尽力而为，⛔ 不能反过来挡住管理员
            logger.warning(f"行级权限绕过审计取表引用失败: {e}")
        if would and audit_enabled:
            _audit(username, json.dumps({"bypass": True, "role": role, "rules": would},
                                        ensure_ascii=False), audit_ip)
        return ApplyResult(sql=sql, bypassed=True, code=ERR_BYPASS, would_rules=would)

    tree, err = parse_for_rls(sql, dialect)
    if tree is None:
        if audit_enabled:
            _audit(username, f'{{"blocked": "{ERR_PARSE}"}}', audit_ip)
        return _blocked(ERR_PARSE, f"SQL 无法解析，无法确认是否引用受保护表: {err}", sql)

    refs = get_table_refs(sql, dialect)
    predicates = resolve(policy, username=username, role=role, tenant_id=tenant_id,
                         datasource_id=datasource_id, refs=refs, db_name=db_name)
    if isinstance(predicates, ApplyResult):
        predicates.sql = sql
        if audit_enabled:
            _audit(username, json.dumps({"blocked": predicates.code,
                                         "rules": _would_match(policy, refs, datasource_id, db_name)},
                                        ensure_ascii=False), audit_ip)
        return predicates
    if not predicates:
        return ApplyResult(sql=sql)

    result = inject_rls(sql, predicates, dialect=dialect)
    if not result.ok:
        code = ERR_COVERAGE if result.error.startswith(ERR_COVERAGE) else ERR_PARSE
        if audit_enabled:
            _audit(username, json.dumps({"blocked": code,
                                         "rules": sorted({p.rule_id for p in predicates if p.rule_id})},
                                        ensure_ascii=False), audit_ip)
        return _blocked(code, result.error, sql)

    return ApplyResult(
        sql=result.sql, applied=result.predicates_applied,
        rule_ids=sorted({p.rule_id for p in predicates if p.rule_id}),
        rule_details=[{"rule_id": p.rule_id, "table": p.table, "column": p.column}
                      for p in predicates if p.rule_id],
    )
