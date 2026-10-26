"""字段标注（P0-4）—— `data/{tenant}/column_annotations.json`。

存三样东西，都是**人写给模型看的**：

- `description`：这一列的业务含义（比数据库 comment 更贴业务口径）；
- `enum_values`：已知取值（`status ∈ {paid, refunded, …}`）；
- `range`：值域（`min` / `max`，**字符串**：日期、金额、编号都可能，⛔ 不转数字）。

三条纪律：

1. 🔴 **与分级、脱敏分文件**（`data_levels.json` / `masking.json`）。分级只在配置屏读，
   脱敏在查询出口热路径上；标注要进**提示词**（每问都读）⇒ 三种读法三种文件，混存会互相拖累。
2. 🔴 **值域只提示、不强校验**：它进提示词帮模型写对 WHERE，⛔ 不参与 SQL 校验、
   ⛔ 不进脱敏/分级。
3. 🔴 **枚举进提示词要限量**（见 `MAX_ENUM_IN_PROMPT`），整个文件本身不截断 ——
   截断是提示词那一侧的事（`prompt_block()`），因为配置屏要能看到全部。
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import UTC, datetime

from ..config import settings

logger = logging.getLogger(__name__)

#: 单个字段最多接受多少个枚举值（落盘上限，防误粘贴）。
MAX_ENUM_VALUES = 500
#: 进提示词时单个字段最多列几个值（「>50 截断并提示」）。⚠️ 只是提示词侧的上限。
MAX_ENUM_IN_PROMPT = 50
#: 单个字段允许的配置总字符数（description + 枚举 + 值域），防把整张字典粘进来。
MAX_FIELD_TEXT = 4000

_FIELD_KEYS = ("description", "enum_values", "range", "role")

#: 列的**角色**（O-9）。缺键 = 「自动」——由表结构（类型 / 主键 / 外键）推断，见
#: `validator/column_roles.py`。这里存的只是**人工覆盖**：
#: 自动推断把 `delete_mark`(int) 当度量，管理员标成 dimension 才拦得住。
ROLE_VALUES = ("measure", "dimension", "time", "key")

#: 进提示词的角色提示。⚠️ 只有**人工标记过**的列才会带上这一句 ——
#: 没标的列提示词逐字节不变（P0-4 的硬纪律：全平台改一个字 ⇒ 所有空间缓存一起失效）。
ROLE_HINTS = {
    "measure": "可度量（可 SUM / AVG）",
    "dimension": "维度，不可求和",
    "time": "时间列，不可求和",
    "key": "主键 / 外键，不可求和",
}


def _clean_text(value, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def normalize_enum_values(values) -> list[str]:
    """去空白、丢空串、保序去重，并截到 `MAX_ENUM_VALUES`。"""
    if not isinstance(values, (list, tuple)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for v in values:
        s = _clean_text(str(v) if not isinstance(v, str) else v, 100)
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
        if len(out) >= MAX_ENUM_VALUES:
            break
    return out


def normalize_range(raw) -> dict[str, str]:
    """`{min, max}`（字符串）。⛔ **不做数值校验** —— 值域只提示，不是约束。"""
    if not isinstance(raw, dict):
        return {}
    lo = _clean_text(raw.get("min"), 200)
    hi = _clean_text(raw.get("max"), 200)
    out: dict[str, str] = {}
    if lo:
        out["min"] = lo
    if hi:
        out["max"] = hi
    return out


def normalize_record(raw) -> dict:
    """把任意输入收成规范形状；空记录返回 `{}`（调用方据此删除）。"""
    if not isinstance(raw, dict):
        return {}
    rec: dict = {}
    desc = _clean_text(raw.get("description"), 500)
    if desc:
        rec["description"] = desc
    enums = normalize_enum_values(raw.get("enum_values"))
    if enums:
        rec["enum_values"] = enums
    rng = normalize_range(raw.get("range"))
    if rng:
        rec["range"] = rng
    # 角色：只认白名单里的值，其余一律当「自动」（缺键）—— ⛔ 别把拼错的值也存进去，
    # 那会让"标了却和没标一样"，而界面上又显示已标。
    role = _clean_text(raw.get("role"), 20).lower()
    if role in ROLE_VALUES:
        rec["role"] = role
    total = len(rec.get("description", "")) + sum(len(v) for v in rec.get("enum_values", []))
    if total > MAX_FIELD_TEXT:
        logger.warning("字段标注过长（%s 字符），已丢弃", total)
        return {}
    return rec


class ColumnAnnotationStore:
    """按租户读写列级标注。形状：`{table: {column: {description, enum_values, range, updated_at, by}}}`。"""

    def __init__(self, tenant_id: str = "default"):
        base = settings.project_root / "data" / tenant_id
        base.mkdir(parents=True, exist_ok=True)
        self._path = base / "column_annotations.json"
        self._lock = threading.Lock()
        self._config: dict[str, dict[str, dict]] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            if self._path.exists():
                try:
                    data = json.loads(self._path.read_text(encoding="utf-8"))
                    self._config = data if isinstance(data, dict) else {}
                except (json.JSONDecodeError, OSError) as e:
                    # 解析失败按「没有标注」处理：⛔ 分析不了就不要假装有内容进提示词
                    logger.warning(f"⚠️ 字段标注文件解析失败: {self._path}, error={e}")
                    self._config = {}
            self._loaded = True

    def _save(self) -> None:
        from .atomic_write import atomic_write_json

        atomic_write_json(self._path, self._config)

    def get_all(self) -> dict[str, dict[str, dict]]:
        """完整标注（配置屏用）。只返回有内容的记录。"""
        self._ensure_loaded()
        with self._lock:
            return json.loads(json.dumps(self._config)) if self._config else {}

    def role_map(self) -> dict[str, dict[str, dict]]:
        """只取 `role`（O-9 聚合闸门用）。

        ⛔ 别在请求路径上用 `get_all()` —— 它把整份备注 / 取值 / 值域深拷贝一遍，
        而这里每秒可能要跑好几次。这个只挑有 role 的那些列。
        """
        self._ensure_loaded()
        with self._lock:
            out: dict[str, dict[str, dict]] = {}
            for table, cols in (self._config or {}).items():
                if not isinstance(cols, dict):
                    continue
                for column, rec in cols.items():
                    role = rec.get("role") if isinstance(rec, dict) else None
                    if role:
                        out.setdefault(table, {})[column] = {"role": role}
            return out

    def get_table(self, table: str) -> dict[str, dict]:
        self._ensure_loaded()
        with self._lock:
            cols = self._config.get(table)
            return dict(cols) if isinstance(cols, dict) else {}

    def get_column(self, table: str, column: str) -> dict:
        return dict(self.get_table(table).get(column) or {})

    def set_column(self, table: str, column: str, record, by: str = "") -> dict:
        """写入/清除一列的标注。规范化后为空 ⇒ **删除该列**（回到「没有标注」）。

        返回落盘后的记录（已删除 ⇒ `{}`）。
        """
        if not table or not column:
            raise ValueError("table 和 column 不能为空")
        rec = normalize_record(record)
        self._ensure_loaded()
        with self._lock:
            cols = self._config.setdefault(table, {})
            if not isinstance(cols, dict):
                cols = {}
                self._config[table] = cols
            if not rec:
                cols.pop(column, None)
                if not cols:
                    self._config.pop(table, None)
            else:
                rec = dict(rec)
                rec["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
                rec["by"] = by or ""
                cols[column] = rec
            self._save()
            return dict(rec)

    # ---- 导入 / 导出 / 体检 ----

    def export_csv(self) -> str:
        return export_csv_text(self.get_all())

    def lint(self) -> list[dict]:
        return lint_annotations(self.get_all())

    def import_rows(self, rows: list[dict], by: str = "") -> dict:
        """批量写入（**一次落盘**，⛔ 逐行 `set_column` 会写 N 次文件）。

        空记录 = 清除该列（与 `set_column` 同一语义）；本来就没有的算 `skipped`
        —— 「导入了一份没有标注的文件」不该报成「删了 N 列」。
        """
        added = updated = cleared = skipped = 0
        errors: list[str] = []
        self._ensure_loaded()
        with self._lock:
            for row in rows:
                table = str(row.get("table") or "").strip()
                column = str(row.get("column") or "").strip()
                if not table or not column:
                    errors.append("table / column 不能为空")
                    continue
                rec = normalize_record(row.get("record"))
                cols = self._config.get(table)
                if not isinstance(cols, dict):
                    cols = {}
                existed = bool(cols.get(column))
                if not rec:
                    if not existed:
                        skipped += 1
                        continue
                    cols.pop(column, None)
                    if cols:
                        self._config[table] = cols
                    else:
                        self._config.pop(table, None)
                    cleared += 1
                    continue
                rec = dict(rec)
                rec["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
                rec["by"] = by or ""
                cols[column] = rec
                self._config[table] = cols
                if existed:
                    updated += 1
                else:
                    added += 1
            if added or updated or cleared:
                self._save()
        return {"added": added, "updated": updated, "cleared": cleared,
                "skipped": skipped, "errors": errors}

    # ---- 提示词侧 ----

    def prompt_block(self, tables: list[str] | None = None,
                     max_lines: int = 200) -> str:
        """拼成一段可直接塞进 schema 的文本；没有标注 ⇒ 空串（调用方零成本）。

        形态（每列一行）：
            字段备注（业务口径，优先于数据库注释）：
              orders.status — 订单状态；取值: paid / refunded / …（共 87 个，仅列前 50）
              orders.amount — 订单金额；范围: 0 ~ 999999.99
            🔴 值域**只是提示**，不是校验规则。
        """
        self._ensure_loaded()
        with self._lock:
            snapshot = json.loads(json.dumps(self._config)) if self._config else {}
        wanted = set(tables) if tables else None
        lines: list[str] = []
        for table in sorted(snapshot):
            if wanted is not None and table not in wanted:
                continue
            cols = snapshot.get(table)
            if not isinstance(cols, dict):
                continue
            for column in sorted(cols):
                rec = cols[column]
                if not isinstance(rec, dict):
                    continue
                bits: list[str] = []
                if rec.get("description"):
                    bits.append(str(rec["description"]))
                enums = rec.get("enum_values") or []
                if enums:
                    shown = enums[:MAX_ENUM_IN_PROMPT]
                    note = ""
                    if len(enums) > MAX_ENUM_IN_PROMPT:
                        note = f"（共 {len(enums)} 个，仅列前 {MAX_ENUM_IN_PROMPT}）"
                    bits.append("取值: " + " / ".join(shown) + note)
                rng = rec.get("range") or {}
                if rng.get("min") or rng.get("max"):
                    bits.append(f"范围: {rng.get('min') or '—'} ~ {rng.get('max') or '—'}")
                hint = ROLE_HINTS.get(rec.get("role") or "")
                if hint:
                    bits.append(hint)
                if bits:
                    lines.append(f"  {table}.{column} — " + "；".join(bits))
        if not lines:
            return ""
        extra = ""
        if len(lines) > max_lines:
            extra = f"\n  …（另有 {len(lines) - max_lines} 条标注，见数据地图）"
            lines = lines[:max_lines]
        return ("字段备注（业务口径，优先于数据库注释；值域只是提示，不是约束）：\n"
                + "\n".join(lines) + extra)


# ---- 导入 / 导出 / 体检（D 段） -------------------------------------------
#
# 形状是一条 CSV（Excel 可编辑）：
#   table,column,description,enum_values,range_min,range_max
# 枚举那一格是 **JSON 数组**（`["paid","refunded"]`）：CSV 引号规则由 `csv` 模块处理，
# 值里带逗号/引号都不会丢。人手工填时也接受 `paid|refunded` 这种竖线写法。
# 🔴 往返不丢是验收口径 ⇒ 导出 → 导入必须逐字段相等（见 `test_column_annotations.py`）。

#: ⚠️ `role` **加在最后**：老文件少这一列时 `cell_of` 返回空 ⇒ 当「自动」，
#: 所以老 CSV 仍可原样导入（⛔ 别插在中间，列位一挪老文件整片错位）。
CSV_HEADERS = ("table", "column", "description", "enum_values", "range_min", "range_max",
               "role")

#: 进提示词用 `" / "` 连接取值，且一条标注一行 ⇒ 值里带这些字符会把格式切开。
ENUM_BREAKING_CHARS = ("/", "\n", "\r")


def export_csv_text(config: dict) -> str:
    """把整份标注导成 CSV 文本（含表头；无标注也返回表头）。"""
    import csv
    import io

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(CSV_HEADERS)
    for table in sorted(config or {}):
        cols = config[table]
        if not isinstance(cols, dict):
            continue
        for column in sorted(cols):
            rec = cols[column] if isinstance(cols[column], dict) else {}
            rng = rec.get("range") or {}
            writer.writerow([
                table, column, rec.get("description", ""),
                json.dumps(rec.get("enum_values") or [], ensure_ascii=False),
                rng.get("min", "") if isinstance(rng, dict) else "",
                rng.get("max", "") if isinstance(rng, dict) else "",
                rec.get("role", ""),
            ])
    # BOM 是给 Excel 的（不带它中文表头会乱码）；导入侧会先剥掉
    return "﻿" + buf.getvalue()


def _parse_enum_cell(cell: str) -> list[str]:
    cell = (cell or "").strip()
    if not cell:
        return []
    if cell.startswith("["):
        try:
            data = json.loads(cell)
        except json.JSONDecodeError as e:
            raise ValueError(f"枚举值不是合法 JSON：{e}") from e
        if not isinstance(data, list):
            raise ValueError("枚举值必须是数组")
        return [str(v) for v in data]
    # 手工写法：竖线分隔（⛔ 不认逗号 —— CSV 里逗号已经被拆成列了）
    return [p.strip() for p in cell.split("|") if p.strip()]


def parse_import_csv(text: str) -> tuple[list[dict], list[dict]]:
    """解析导入 CSV ⇒ `(rows, errors)`。

    rows 里每项是 `{table, column, record}`（record 已规范化）；errors 带**行号**，
    行号从 2 起（1 是表头）—— 报错不给行号，用户没法在 Excel 里找到那一行。
    """
    import csv
    import io

    rows: list[dict] = []
    errors: list[dict] = []
    reader = csv.reader(io.StringIO((text or "").lstrip("﻿")))
    try:
        header = next(reader)
    except StopIteration:
        return [], [{"line": 0, "error": "文件是空的"}]
    header = [h.strip().lower() for h in header]
    need = ("table", "column")
    missing = [h for h in need if h not in header]
    if missing:
        return [], [{"line": 1, "error": f"缺少表头列：{', '.join(missing)}（需要 {', '.join(CSV_HEADERS)}）"}]

    def cell_of(raw: list[str], name: str) -> str:
        i = header.index(name) if name in header else -1
        return raw[i].strip() if 0 <= i < len(raw) else ""

    for line_no, raw in enumerate(reader, start=2):
        if not any(str(c).strip() for c in raw):
            continue  # 空行跳过（Excel 存盘常带尾巴空行）
        table, column = cell_of(raw, "table"), cell_of(raw, "column")
        if not table or not column:
            errors.append({"line": line_no, "error": "table / column 不能为空"})
            continue
        try:
            record = {"description": cell_of(raw, "description"),
                      "enum_values": _parse_enum_cell(cell_of(raw, "enum_values")),
                      "range": {"min": cell_of(raw, "range_min"),
                                "max": cell_of(raw, "range_max")},
                      "role": cell_of(raw, "role")}
        except ValueError as e:
            errors.append({"line": line_no, "error": str(e)})
            continue
        rows.append({"table": table, "column": column, "record": record})
    return rows, errors


def lint_annotations(config: dict) -> list[dict]:
    """标注体检（只报告，⛔ 不阻断保存）。

    三条规则都对应**会静默改变提示词**的形状：

    1. `enum_breaking_char`：取值里带 `/` 或换行 —— 提示词用 `" / "` 连接、一行一列，
       带这两种字符的值会把相邻取值糊成一项（模型读到的是错的候选集）；
    2. `enum_over_prompt_limit`：单字段 >50 个 —— 不报错，但要知道**进提示词会截断**；
    3. `range_inverted`：min/max 都是数字且 min>max —— 只提示，值域本身不参与校验。
    """
    issues: list[dict] = []
    for table in sorted(config or {}):
        cols = config[table]
        if not isinstance(cols, dict):
            continue
        for column in sorted(cols):
            rec = cols[column] if isinstance(cols[column], dict) else {}
            enums = [str(v) for v in (rec.get("enum_values") or [])]
            for v in enums:
                bad = [c for c in ENUM_BREAKING_CHARS if c in v]
                if bad:
                    issues.append({
                        "table": table, "column": column, "code": "enum_breaking_char",
                        "level": "warn",
                        "message": f"取值 {v!r} 含分隔符（/ 或换行），进提示词后会与相邻取值混淆",
                    })
                    break
            if len(enums) > MAX_ENUM_IN_PROMPT:
                issues.append({
                    "table": table, "column": column, "code": "enum_over_prompt_limit",
                    "level": "info",
                    "message": f"取值共 {len(enums)} 个；进提示词只列前 {MAX_ENUM_IN_PROMPT} 个",
                })
            rng = rec.get("range") or {}
            if isinstance(rng, dict):
                try:
                    lo, hi = float(rng.get("min")), float(rng.get("max"))
                except (TypeError, ValueError):
                    continue  # 非数字（日期/编号）不判 —— 值域不校验
                if lo > hi:
                    issues.append({
                        "table": table, "column": column, "code": "range_inverted",
                        "level": "warn",
                        "message": f"值域最小值 {rng.get('min')} 大于最大值 {rng.get('max')}",
                    })
    return issues


def _tenant_store(tenant_id: str) -> ColumnAnnotationStore:
    return ColumnAnnotationStore(tenant_id)


_STORES: dict[str, ColumnAnnotationStore] = {}
_STORES_LOCK = threading.Lock()


def get_annotations_store(tenant_id: str = "default") -> ColumnAnnotationStore:
    with _STORES_LOCK:
        store = _STORES.get(tenant_id)
        if store is None:
            store = _tenant_store(tenant_id)
            _STORES[tenant_id] = store
        return store
