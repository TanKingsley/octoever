"""列级权限（角色化列可见性）—— 批 1-6 批 A。

📐 设计稿：`docs/archive/column-acl-design.md`。落地时最容易错死的六条：

1. 🔴🔴 **列 ACL ≠ 脱敏**。脱敏 = 值变形、列还在；列 ACL = **列消失**。
   两者顺序固定「先裁列 → 再脱敏」，⛔ 不共用 `masking.json`。
2. 🔴🔴 **绝不原地改 `TableInfo`**。连接器是空间级单例（`api/deps.py`），
   原地删 `columns` 会把 A 角色的裁剪结果喂给 B —— 与批 1-5 `_sample_cache`
   同一形态。`filter_table_info()` 返回**新对象**；不需要裁时返回原对象（零拷贝）。
3. 🔴 **裁在提示词之前**，不是出口才裁：模型看得见的列就是它能写的列。
   出口没有表名 ⇒ 按**同名列并集**判，方向取**严**（宁多少一列）。
4. 🔴 **失败方向**：缺文件/缺键 = 不变；配置损坏 = **fail-closed**
   （`ColumnAclError` 是 503 HTTPException，任何层都吞不掉成 200）。
   role 没传 = **最严**（漏接调用点表现为「少一列」而非「多一列」）。
5. 🔴 **`allow_roles=[]` = 谁都不给**。与 `Metric.visible_roles` 空=所有人
   **方向相反** —— 指标越权可见只是多看一眼口径，列权限空则必须关死。
6. 🔴 **语义缓存命中要复验**：缓存键只含问题、跨角色共享；命中 SQL 引用隐藏列
   ⇒ 当未命中重新生成（⛔ 不改缓存键，理由同 `rls-design`）。

⚠️ 本模块**只做可见性判定与文本/行裁剪**，不执行 SQL、不碰连接器。
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from fastapi import HTTPException

logger = logging.getLogger(__name__)

#: 默认对这些角色不生效（它们本身就能改策略）。配置里写 `admin_bypass_roles: []`
#: 可让管理员也被裁剪 —— 合规场景常需要这样。
_DEFAULT_BYPASS: tuple[str, ...] = ("super_admin", "admin")


def default_bypass_roles() -> list[str]:
    """出厂旁路角色清单。

    管理面要能把旁路**恢复**成默认值（关掉再打开的管理员约束开关），
    ⛔ 前端不复刻这份名单 —— 两处各写一份，改了一处就会静默不同步。
    """
    return list(_DEFAULT_BYPASS)

#: 从 SQL / 表达式里抠标识符。⛔ 不追求 SQL 语法正确，只用于「这段文本有没有提到某列」。
#: 🔴 **必须收汉字**：指标表达式/缓存 SQL 里的中文列名（`发生时间`/`辖区`）是常态，
#: 只认 ASCII 时 `identifiers_in()` 一个都抠不出来 ⇒ `references_hidden()` 永远 False ⇒
#: ① 缓存复验（`pipeline.py` Step 3）把别的角色生成的、引用隐藏列的 SQL **直接复用并执行**；
#: ② 指标/术语/关联/语料里引用隐藏列的通通放行。这是**数据面**的漏，不是提示词层面的漏。
#: 方向仍是保守的：多抠出来的词只会让更多文本被判为"提到隐藏列"（宁可误判）。
_IDENT_RE = re.compile(r"[A-Za-z_一-鿿][A-Za-z0-9_$一-鿿]*")
#: 单引号字符串字面量（先摘掉再抠标识符，否则 `WHERE s='paid'` 会把 paid 当列）。
_STRING_LITERAL_RE = re.compile(r"'(?:''|[^'])*'")
#: 反引号 / 双引号包裹的标识符：保留内部名字，去掉包裹符。
_QUOTED_IDENT_RE = re.compile(r"[`\"]([^`\"]+)[`\"]")


class ColumnAclError(HTTPException):
    """列级权限配置不可判定 ⇒ fail-closed。

    刻意继承 `HTTPException`：端点层直接 raise 就是 503，不需要每个调用点
    再写一遍翻译；非 HTTP 上下文（agent 工具）里的 broad `except` 会把它
    变成「工具不可用」，同样不会放行数据。
    """

    def __init__(self, detail: str):
        super().__init__(status_code=503, detail=f"列级权限配置异常，已拒绝：{detail}")


@dataclass
class AclRule:
    """一条规则 = 「(数据源, 库, 表, 列) 只允许这些角色看」。"""

    id: str = ""
    datasource: str = ""
    db: str = ""
    table: str = ""
    column: str = ""
    allow_roles: list[str] = field(default_factory=list)
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "datasource": self.datasource,
            "db": self.db,
            "table": self.table,
            "column": self.column,
            "allow_roles": list(self.allow_roles),
            "note": self.note,
        }


@dataclass
class AclPolicy:
    enabled: bool = True
    admin_bypass_roles: list[str] = field(default_factory=lambda: list(_DEFAULT_BYPASS))
    rules: list[AclRule] = field(default_factory=list)
    updated_at: str = ""
    updated_by: str = ""
    broken_reason: str = ""

    @property
    def is_broken(self) -> bool:
        return bool(self.broken_reason)

    @classmethod
    def empty(cls) -> "AclPolicy":
        return cls()

    @classmethod
    def broken(cls, reason: str) -> "AclPolicy":
        return cls(broken_reason=reason or "配置不可用")

    def to_dict(self) -> dict:
        return {
            "version": 1,
            "enabled": bool(self.enabled),
            "admin_bypass_roles": list(self.admin_bypass_roles),
            "updated_at": self.updated_at,
            "updated_by": self.updated_by,
            "rules": [r.to_dict() for r in self.rules],
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "AclPolicy":
        """严格校验。⛔ 任何形状异常都抛 `ValueError` ⇒ 上层转成 broken / 拒绝落盘。"""
        if not isinstance(raw, dict):
            raise ValueError("配置根必须是对象")
        enabled = raw.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError("enabled 必须是布尔值")
        bypass = raw.get("admin_bypass_roles", list(_DEFAULT_BYPASS))
        if not isinstance(bypass, list) or any(not isinstance(r, str) for r in bypass):
            raise ValueError("admin_bypass_roles 必须是字符串数组")
        rules_raw = raw.get("rules", [])
        if not isinstance(rules_raw, list):
            raise ValueError("rules 必须是数组")
        rules: list[AclRule] = []
        seen: set[str] = set()
        for i, item in enumerate(rules_raw):
            if not isinstance(item, dict):
                raise ValueError(f"第 {i + 1} 条规则必须是对象")
            table = str(item.get("table") or "").strip()
            column = str(item.get("column") or "").strip()
            if not table or not column:
                raise ValueError(f"第 {i + 1} 条规则缺 table / column")
            allow = item.get("allow_roles")
            if not isinstance(allow, list) or any(not isinstance(r, str) for r in allow):
                raise ValueError(f"第 {i + 1} 条规则的 allow_roles 必须是字符串数组")
            rid = str(item.get("id") or "").strip()
            if not rid:
                # id 只用于排错/审计，缺了不致命；但重复会让「哪条规则生效」说不清
                rid = f"r{i + 1}"
            if rid in seen:
                raise ValueError(f"规则 id 重复: {rid}")
            seen.add(rid)
            rules.append(AclRule(
                id=rid,
                datasource=str(item.get("datasource") or "").strip(),
                db=str(item.get("db") or "").strip(),
                table=table,
                column=column,
                allow_roles=[r.strip() for r in allow if r.strip()],
                note=str(item.get("note") or ""),
            ))
        return cls(
            enabled=enabled,
            admin_bypass_roles=[r.strip() for r in bypass if r.strip()],
            rules=rules,
            updated_at=str(raw.get("updated_at") or ""),
            updated_by=str(raw.get("updated_by") or ""),
        )


_CLASS_STORES: dict[str, "ColumnAclStore"] = {}
_CLASS_STORES_LOCK = threading.Lock()


def get_acl_store(tenant_id: str = "default", path: Path | None = None) -> "ColumnAclStore":
    """按租户取进程内单例（与 RLS/脱敏同形）。

    缓存的是**store 实例**，策略本身按 `(mtime_ns, size, inode)` 失效 —— 多进程
    部署时 A 进程改了策略，B 进程下一次请求就能看见，⛔ 没有「重启才生效」的窗口。
    """
    key = tenant_id or "default"
    # 显式传 path（测试 / 运维脚本）时把路径并进键：否则同一租户的第二个路径
    # 会拿到第一个 store，读的还是老文件 —— 测试之间尤其容易串。
    cache_key = key if path is None else f"{key}\0{path}"
    with _CLASS_STORES_LOCK:
        store = _CLASS_STORES.get(cache_key)
        if store is None:
            store = ColumnAclStore(key, path=path)
            _CLASS_STORES[cache_key] = store
        return store


class ColumnAclStore:
    """按租户读写列级权限策略。🔴 形状异常一律 fail-closed（读时抛 `ColumnAclError`）。"""

    def __init__(self, tenant_id: str = "default", path: Path | None = None):
        if path is None:
            from ..config import settings
            path = settings.project_root / "data" / tenant_id / "column_acl.json"
        self._path = Path(path)
        self._tenant_id = tenant_id
        self._lock = threading.Lock()
        self._policy: AclPolicy | None = None
        self._stamp: tuple[int, int, int] | None = None

    @property
    def path(self) -> Path:
        return self._path

    def _stat_stamp(self) -> tuple[int, int, int] | None:
        try:
            st = self._path.stat()
        except FileNotFoundError:
            return None
        return (st.st_mtime_ns, st.st_size, st.st_ino)

    def load(self) -> AclPolicy:
        with self._lock:
            try:
                stamp = self._stat_stamp()
            except OSError as e:
                return AclPolicy.broken(f"读策略文件失败: {e}")
            if stamp is not None and stamp == self._stamp and self._policy is not None:
                return self._policy
            policy = self._read(stamp)
            self._stamp = stamp
            self._policy = policy
            return policy

    def _read(self, stamp: tuple[int, int, int] | None) -> AclPolicy:
        if stamp is None:
            # 文件不存在 ⇒ 从未配置，逐字节不变（升级兼容）。
            return AclPolicy.empty()
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeDecodeError) as e:
            logger.warning("⚠️ 列级权限文件损坏: %s, error=%s", self._path, e)
            return AclPolicy.broken(f"策略文件损坏: {e}")
        try:
            return AclPolicy.from_dict(raw)
        except ValueError as e:
            logger.warning("⚠️ 列级权限校验失败: %s, error=%s", self._path, e)
            return AclPolicy.broken(str(e))

    def save(self, policy: AclPolicy, by: str = "") -> None:
        """校验 → 原子写 → 立刻重读。校验不过抛 `ValueError` 且**不落盘**。"""
        from datetime import datetime

        AclPolicy.from_dict(policy.to_dict())
        policy.updated_at = datetime.now().astimezone().isoformat(timespec="seconds")
        policy.updated_by = by or policy.updated_by
        from .atomic_write import atomic_write_json

        with self._lock:
            atomic_write_json(self._path, policy.to_dict())
            self._stamp = self._stat_stamp()
            self._policy = policy


def load_policy(tenant_id: str) -> AclPolicy:
    """读策略；损坏 ⇒ `ColumnAclError`（503）。"""
    policy = get_acl_store(tenant_id).load()
    if policy.is_broken:
        raise ColumnAclError(policy.broken_reason)
    return policy


# ---------------------------------------------------------------- 匹配


def _role_bypass(policy: AclPolicy, role: str) -> bool:
    # 注意：role 为空串时**绝不算 bypass**（最严），哪怕配置里误写了 ""。
    return bool(role) and role in policy.admin_bypass_roles


def _rule_matches_context(rule: AclRule, *, datasource_id: str, db_name: str) -> bool:
    ds = (rule.datasource or "").strip()
    if ds and ds != "*":
        # 具名数据源的规则在缺上下文时**不匹配**（与 `apply_rls` 同口径）：
        # 不知道是哪个库，就不能声称它生效，也不能声称它不生效。
        if not datasource_id or ds != datasource_id:
            return False
    rdb = (rule.db or "").strip()
    # 🔴 只有**已知且不同**的库才排除。库未知（多库出口 / 单库模式没传库名）时
    # 必须按「可能命中」处理 —— 否则带 db 的规则在出口静默失效 = 值泄露。
    if rdb and rdb != "*" and db_name and rdb.lower() != db_name.lower():
        return False
    return True


def _table_matches(rule_table: str, table: str) -> bool:
    """`table` 可以是裸名或 `db.table` 限定名；规则同理（大小写不敏感）。"""
    a = (rule_table or "").strip().lower()
    b = (table or "").strip().lower()
    if not a or not b:
        return False
    return a == b or a.split(".")[-1] == b.split(".")[-1] or a == b.split(".")[-1]


def _rules_for(policy: AclPolicy, *, datasource_id: str, db_name: str, table: str) -> list[AclRule]:
    return [
        r for r in policy.rules
        if _rule_matches_context(r, datasource_id=datasource_id, db_name=db_name)
        and _table_matches(r.table, table)
    ]


def _hidden_from_rules(rules: Sequence[AclRule], *, role: str, columns: Iterable[str]) -> set[str]:
    """按「同名列取并集、可见性取宽」判隐藏列。

    同一列被多条规则点名：只要有一条允许该角色 ⇒ 可见（宽）。
    没被任何规则点名的列 ⇒ 可见（缺键=不变）。
    `allow_roles=[]` ⇒ 谁都不给（严）。
    """
    by_col: dict[str, list[AclRule]] = {}
    for r in rules:
        by_col.setdefault(r.column.lower(), []).append(r)
    hidden: set[str] = set()
    for col in columns:
        hits = by_col.get((col or "").lower())
        if not hits:
            continue
        if not any(role and role in r.allow_roles for r in hits):
            hidden.add((col or "").lower())
    return hidden


def hidden_columns(
    tenant_id: str,
    *,
    role: str,
    datasource_id: str = "",
    db_name: str = "",
    table: str = "",
    columns: Iterable[str],
) -> set[str]:
    """某张表里，该角色**看不见**的列（小写集合）。空集 = 不裁剪。"""
    policy = load_policy(tenant_id)
    return _hidden_with_policy(
        policy, role=role, datasource_id=datasource_id,
        db_name=db_name, table=table, columns=columns)


def _hidden_with_policy(policy: AclPolicy, *, role: str, datasource_id: str,
                        db_name: str, table: str, columns: Iterable[str]) -> set[str]:
    if not policy.enabled or not policy.rules or _role_bypass(policy, role):
        return set()
    rules = _rules_for(policy, datasource_id=datasource_id, db_name=db_name, table=table)
    if not rules:
        return set()
    return _hidden_from_rules(rules, role=role, columns=columns)


def hidden_columns_any_table(
    tenant_id: str,
    *,
    role: str,
    datasource_id: str = "",
    db_name: str = "",
) -> set[str]:
    """**出口**用：不知道结果来自哪张表时，按同名列并集取严（任一规则不给 ⇒ 隐藏）。"""
    policy = load_policy(tenant_id)
    if not policy.enabled or not policy.rules or _role_bypass(policy, role):
        return set()
    hidden: set[str] = set()
    for r in policy.rules:
        if not _rule_matches_context(r, datasource_id=datasource_id, db_name=db_name):
            continue
        if not (role and role in r.allow_roles):
            hidden.add((r.column or "").strip().lower())
    hidden.discard("")
    return hidden


def identifiers_in(text: str) -> set[str]:
    """文本里出现的标识符（小写）。先摘字符串字面量，避免把 `'paid'` 当列名。"""
    if not text:
        return set()
    stripped = _STRING_LITERAL_RE.sub(" ", text)
    stripped = _QUOTED_IDENT_RE.sub(lambda m: f" {m.group(1)} ", stripped)
    return {tok.lower() for tok in _IDENT_RE.findall(stripped)}


def references_hidden(text: str, hidden: set[str]) -> bool:
    """文本（SQL / 指标表达式 / few-shot 示例）是否提到隐藏列。

    宁可误判（多拒绝一条缓存/示例），不可漏判。
    """
    return bool(hidden) and bool(identifiers_in(text) & hidden)


def text_allowed(
    tenant_id: str,
    *,
    role: str,
    text: str,
    datasource_id: str = "",
    db_name: str = "",
    table: str = "",
) -> bool:
    """一段 SQL / 指标表达式 / 术语片段是否**可以被该角色看到**。

    有表名 ⇒ 按该表判；没有表名 ⇒ 按同名列并集取严（⛔ 不要「猜一个表」）。
    """
    if table:
        hidden = hidden_columns(
            tenant_id, role=role, datasource_id=datasource_id, db_name=db_name,
            table=table, columns=identifiers_in(text))
    else:
        hidden = hidden_columns_any_table(
            tenant_id, role=role, datasource_id=datasource_id, db_name=db_name)
    return not references_hidden(text, hidden)


# ---------------------------------------------------------------- 裁剪


def trim_columns(columns: Sequence[str], hidden: set[str]) -> tuple[list[str], list[int]]:
    """返回 (保留列名, 保留下标)。`keep_indices` 用于**同时**裁样例行。"""
    if not hidden:
        return list(columns), list(range(len(columns)))
    keep: list[int] = []
    kept: list[str] = []
    for i, c in enumerate(columns):
        if (c or "").lower() in hidden:
            continue
        keep.append(i)
        kept.append(c)
    return kept, keep


def trim_rows(rows: Iterable[Sequence[Any]], keep_indices: Sequence[int]) -> list[list]:
    """按列下标裁行。⚠️ 位置对齐：`to_prompt_text` 用 `columns[i] ↔ row[i]`。"""
    if len(keep_indices) == 0:
        return []
    return [[row[i] if i < len(row) else None for i in keep_indices] for row in rows]


def trim_samples(
    sample_rows: list[list] | None, keep_indices: Sequence[int]
) -> list[list] | None:
    if sample_rows is None:
        return None
    return trim_rows(sample_rows, keep_indices)


def filter_table_info(
    table_info: Any,
    *,
    tenant_id: str,
    role: str,
    datasource_id: str = "",
    db_name: str = "",
) -> tuple[Any | None, list[int]]:
    """按角色裁一列 `TableInfo`。

    - 不需要裁 ⇒ 返回**原对象** + 全下标（零拷贝，调用方逐字节不变）；
    - 裁了 ⇒ 返回**新对象**（绝不改传进来的那份 —— 它是空间级单例的一部分）；
    - 全裁光 ⇒ `(None, [])`（整表对该角色不存在）。
    """
    policy = load_policy(tenant_id)
    return filter_table_info_with_policy(
        table_info, policy=policy, role=role,
        datasource_id=datasource_id, db_name=db_name)


def filter_table_info_with_policy(
    table_info: Any,
    *,
    policy: AclPolicy,
    role: str,
    datasource_id: str = "",
    db_name: str = "",
) -> tuple[Any | None, list[int]]:
    cols = list(getattr(table_info, "columns", []) or [])
    names = [str(c.get("name") or "") for c in cols]
    eff_db = db_name or getattr(table_info, "db_name", "") or ""
    table_name = getattr(table_info, "qualified_name", None) or getattr(table_info, "name", "")
    hidden = _hidden_with_policy(
        policy, role=role, datasource_id=datasource_id,
        db_name=eff_db, table=str(table_name), columns=names)
    if not hidden:
        return table_info, list(range(len(names)))

    kept, keep = trim_columns(names, hidden)
    if not kept:
        return None, []

    # 外键也会泄露列名：本端列被裁就丢；被引用列在对方表里被裁也丢。
    fks: list[dict] = []
    for fk in (getattr(table_info, "foreign_keys", []) or []):
        if str(fk.get("column") or "").lower() in hidden:
            continue
        ref_table = str(fk.get("referred_table") or "")
        ref_col = str(fk.get("referred_column") or "")
        if ref_table and ref_col and _hidden_with_policy(
            policy, role=role, datasource_id=datasource_id,
            db_name=eff_db, table=ref_table, columns=[ref_col],
        ):
            continue
        fks.append(dict(fk))

    from ..db.connector import TableInfo

    new_info = TableInfo(
        name=getattr(table_info, "name", ""),
        columns=[dict(cols[i]) for i in keep],
        foreign_keys=fks,
        comment=getattr(table_info, "comment", "") or "",
        db_name=getattr(table_info, "db_name", "") or "",
        is_view=bool(getattr(table_info, "is_view", False)),
    )
    return new_info, keep


def filter_tables(
    tables: Iterable[Any],
    *,
    tenant_id: str,
    role: str,
    datasource_id: str = "",
    db_name: str = "",
) -> list[tuple[Any, list[int]]]:
    """批量裁剪：整表不可见的直接丢弃，返回 `(表, 保留列下标)`。"""
    policy = load_policy(tenant_id)
    out: list[tuple[Any, list[int]]] = []
    for t in tables:
        _db = db_name or getattr(t, "db_name", "") or ""
        info, keep = filter_table_info_with_policy(
            t, policy=policy, role=role,
            datasource_id=datasource_id, db_name=_db)
        if info is not None:
            out.append((info, keep))
    return out
