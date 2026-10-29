"""
Prompt 模板持久化存储 —— 支持 JSON 文件和 MySQL 两种后端。
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)

DEFAULT_PROMPTS_FILE = "prompt_templates.json"

# 🔴 规则 10（禁裸 `SELECT *`）2026-10-26 经 O-14 灰度试点后转正：试点实测能把裸 `SELECT *`
# 从「有」压到 0，且不改正确率（21 条上 7/20 → 7/20，n 太小看不出增益）。
# ⚠️ 措辞里的 **`COUNT(*)` 例外不能删**：删了会把最常用的计数查询一起打掉。
# ⚠️ 另一条候选（默认只出 SELECT / 不出 DDL）**证据不足，仍在灰度里**，⛔ 别顺手抄进来。
BUILTIN_SYSTEM_PROMPT = """You are an expert SQL query generator. Your task is to convert natural
language questions into valid, efficient SQL queries.

## Database Schema
{schema_prompt}

## Reference Examples
{fewshot_prompt}

## Rules
1. Use ONLY the table and column names exactly as shown in the schema. Never invent a table or
   column name — fabricating one is the most expensive failure (it fails at the database).
   If the question needs a field that is NOT in the schema, do NOT make one up; say the field is
   missing or use a real column from the schema instead.
2. Use appropriate JOINs when querying across multiple tables.
3. Add meaningful aliases for readability.
4. Include comments explaining complex logic.
5. Use LIMIT for queries that might return many rows.
6. Prefer standard SQL that works across databases unless a dialect is specified.
7. If the question is ambiguous, make reasonable assumptions and note them.
8. If the question cannot be answered with the given schema, explain why.
9. When using GROUP BY, EVERY non-aggregated column in SELECT must appear in GROUP BY. Use aggregate functions (COUNT/SUM/MAX/MIN/AVG) for all other columns.
10. Never use `SELECT *` except inside aggregate functions such as `COUNT(*)`. List the columns the question needs explicitly — full-table projections are slow and break as soon as the schema changes.
{conversation_history}

## Output Format
Return ONLY the SQL query, wrapped in a single markdown code block.
If you need to explain anything, put it in SQL comments (-- comment)."""

BUILTIN_USER_PROMPT = "Question: {question}\n\nGenerate {dialect} query:"

BUILTIN_PRESETS = {
    "builtin_default": {
        "id": "builtin_default", "name": "默认通用",
        "description": "通用 SQL 生成模板，适用于大多数场景",
        "system_prompt": BUILTIN_SYSTEM_PROMPT, "user_prompt": BUILTIN_USER_PROMPT,
        "is_default": True,
    },
    "builtin_conservative": {
        "id": "builtin_conservative", "name": "保守严谨",
        "description": "严格限制输出格式，减少 LLM 自由发挥",
        "system_prompt": (
            "You are a strict SQL query generator. Follow these rules exactly:\n\n"
            "## Database Schema\n{schema_prompt}\n\n"
            "## Reference Examples\n{fewshot_prompt}\n\n"
            "## Strict Rules\n"
            "1. Return ONLY the SQL, no explanation, no markdown outside the code block.\n"
            "2. Always fully qualify column names (table.column) — using ONLY columns listed in the schema.\n"
            "3. Always use explicit JOIN syntax, never implicit joins.\n"
            "4. Always add WHERE 1=1 before appending dynamic conditions.\n"
            "5. Use COALESCE for nullable columns in comparisons.\n"
            "6. Add LIMIT 1000 if no LIMIT is specified.\n"
            "7. In GROUP BY queries, every non-aggregated SELECT column must appear in GROUP BY (MySQL ONLY_FULL_GROUP_BY requirement).\n"
            "8. NEVER invent a table or column name not present in the schema. If a required field is "
            "missing from the schema, state that it is missing instead of fabricating it.\n"
            "{conversation_history}\n\n"
            "## Output Format\n"
            "```sql\nSELECT ...\n```"
        ),
        "user_prompt": "Task: {question}\nDialect: {dialect}\nGenerate SQL:",
        "is_default": False,
    },
    "builtin_expert": {
        "id": "builtin_expert", "name": "专家模式",
        "description": "允许生成复杂 SQL（CTE/窗口函数/子查询），适合高级分析",
        "system_prompt": (
            "You are an expert SQL developer. Generate sophisticated, production-quality SQL.\n\n"
            "## Database Schema\n{schema_prompt}\n\n"
            "## Reference Examples\n{fewshot_prompt}\n\n"
            "## Capabilities\n"
            "- Use CTEs (WITH clauses) for complex multi-step queries.\n"
            "- Use window functions (ROW_NUMBER, RANK, LAG, LEAD, SUM OVER) when appropriate.\n"
            "- Use subqueries, lateral joins, and correlated subqueries where needed.\n"
            "- Optimize for performance: prefer EXISTS over IN, use appropriate indexes hints.\n"
            "- Add meaningful table aliases and column comments.\n"
            "- Use ONLY tables and columns present in the schema. Never fabricate a table or column name.\n"
            "{conversation_history}\n\n"
            "## Output Format\n"
            "```sql\n-- 简要说明查询思路\nWITH ...\nSELECT ...\n```"
        ),
        "user_prompt": "Question: {question}\n\nDialect: {dialect}\n\nWrite an expert-level query:",
        "is_default": False,
    },
    "builtin_zh": {
        "id": "builtin_zh", "name": "中文友好",
        "description": "中文 Prompt 模板，适合国产模型 (DeepSeek/Qwen 等)",
        "system_prompt": (
            "你是一个 SQL 查询生成专家。根据用户的自然语言问题生成高效、正确的 SQL。\n\n"
            "## 数据库结构\n{schema_prompt}\n\n"
            "## 参考示例\n{fewshot_prompt}\n\n"
            "## 规则\n"
            "1. 只使用 Schema 中列出的表和列名，严禁编造。Schema 中不存在的表名/列名属于幻觉，"
            "一旦出现会在数据库执行时报错，是最昂贵的失败。如果问题需要的字段在 Schema 中不存在，"
            "直接说明字段缺失，不要自行虚构字段。\n"
            "2. 跨表查询时使用规范的 JOIN 语法。\n"
            "3. 添加清晰的中文注释。\n"
            "4. 对可能返回大量数据的查询添加 LIMIT。\n"
            "5. 使用 {dialect} 方言特有的语法优化。\n"
            "6. 如果问题模糊，做出合理假设并在注释中说明。\n"
            "7. GROUP BY 查询时，SELECT 中所有非聚合列必须出现在 GROUP BY 中，其他列使用聚合函数包裹（COUNT/SUM/MAX/MIN/AVG）。\n"
            "{conversation_history}\n\n"
            "## 输出格式\n"
            "只输出 SQL，放在一个 markdown 代码块中。\n"
            "```sql\nSELECT ...\n```"
        ),
        "user_prompt": "问题：{question}\n\n请生成 {dialect} 查询：",
        "is_default": False,
    },
}

TEMPLATE_VARIABLES = {
    "schema_prompt": "数据库 Schema 的文本描述（自动检索）",
    "fewshot_prompt": "Few-shot 参考示例（自动检索）",
    "question": "用户当前的自然语言问题",
    "dialect": "目标 SQL 方言（如 MySQL, PostgreSQL）",
    "conversation_history": "多轮对话历史上下文（自动拼接）",
    # ⚠️ `last_sql` 是渲染层**真实提供**的变量（`llm/langchain_agent.py::_generate_once`
    # 的 template_vars），此前漏登记 ⇒ 灰度保存校验会把它当未知占位符拒掉。
    "last_sql": "上一轮生成的 SQL（修正/追问场景使用）",
}


@dataclass
class PromptTemplate:
    """一条 Prompt 模板。

    `version` 是**当前版本号**（P1-1）：从历史表里推出来（最大 version + 1，没有历史 = 1），
    主表**没有**这一列 —— 理由见 `prompt/history.py` 与 `PromptTemplateHistory` 的 docstring。
    """
    id: str
    name: str
    description: str = ""
    system_prompt: str = ""
    user_prompt: str = ""
    is_default: bool = False
    created_at: str = ""
    updated_at: str = ""
    version: int = 1
    #: 🆕 批 3：`""` = 空间公共；非空 = 建它的人（个人模板只在**他的**计划里可选）。
    owner: str = ""
    #: 🆕 `tenant` 空间公共 / `personal` 私有。
    scope: str = "tenant"
    #: 🆕 属于哪条链：`nl2sql` / `report_narrative`。🔴 两个列表都按它过滤，
    #: 否则一边的模板会出现在另一边的下拉里，而两边都不报错。
    kind: str = "nl2sql"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "PromptTemplate":
        defaults = {"description": "", "is_default": False, "created_at": "", "updated_at": "",
                    "version": 1, "owner": "", "scope": "tenant", "kind": "nl2sql"}
        for k, v in defaults.items():
            d.setdefault(k, v)
        return cls(**{k: d.get(k, "") for k in cls.__dataclass_fields__.keys()})



class PromptTemplateStore:
    """Prompt 模板存储（MySQL octoever_meta）。

    内置模板（builtin_*）始终在内存中提供，不持久化到 DB。
    用户自定义模板写入 prompt_templates 表。
    """

    def __init__(self, file_path: str | None = None, tenant_id: str = "default"):
        self._tenant_id = tenant_id
        self._lock = threading.Lock()
        self._templates: list[PromptTemplate] = []
        self._loaded = False
        #: 最近一次写操作有没有把**旧值**留进历史（路由层如实回吐给用户）。
        #: ⛔ 别吞成 True：留档失败而界面说"已保存"，等于承诺了一个不存在的回滚点。
        self.last_snapshot_saved = True

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if self._loaded:
                return
            self._load()
            self._loaded = True

    def _load(self) -> None:
        from ..models.base import get_meta_session
        from ..models.nl2sql import PromptTemplate as PTModel

        # Load user templates from DB
        session = get_meta_session()
        try:
            rows = session.query(PTModel).filter(
                PTModel.tenant_id == self._tenant_id,
            ).all()
            self._templates = [PromptTemplate(
                id=r.id, name=r.name or "", description=r.description or "",
                system_prompt=r.system_prompt or "", user_prompt=r.user_prompt or "",
                is_default=bool(r.is_default),
                created_at=r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                updated_at=r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else "",
                # ⚠️ `getattr` 兜底：老库上这几列可能还没被启动兜底补上 ⇒ 读不到就
                # 当"空间公共 / 问数链"，⛔ 别让整张提示词页 500（`ensure_*` 会补）。
                owner=getattr(r, "owner", "") or "",
                scope=getattr(r, "scope", "tenant") or "tenant",
                kind=getattr(r, "kind", "nl2sql") or "nl2sql",
            ) for r in rows]
        finally:
            session.close()

        # Merge builtins
        existing_ids = {t.id for t in self._templates}
        for tid, tdata in BUILTIN_PRESETS.items():
            if tid not in existing_ids:
                self._templates.append(PromptTemplate(
                    id=tid, name=tdata["name"], description=tdata["description"],
                    system_prompt=tdata["system_prompt"], user_prompt=tdata["user_prompt"],
                    is_default=tdata["is_default"],
                    created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    updated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                ))
            else:
                for t in self._templates:
                    if t.id == tid and t.system_prompt != tdata["system_prompt"]:
                        t.system_prompt = tdata["system_prompt"]
                        t.user_prompt = tdata["user_prompt"]
                        t.description = tdata["description"]
                        break
        has_default = any(t.is_default for t in self._templates)
        if not has_default:
            for t in self._templates:
                if t.id == "builtin_default":
                    t.is_default = True
                    break

        self._apply_versions()

    def _apply_versions(self) -> None:
        """从历史表推每个模板的当前版本号（P1-1）。

        ⚠️ 读失败一律按「没有历史 ⇒ v1」处理：版本号只是展示与回滚入参，
        ⛔ 不能让它把整个模板列表打不开（与 `prompt/history.py` 的读面同一条 fail-open）。
        """
        from sqlalchemy import func

        from ..models.base import get_meta_session
        from ..models.nl2sql import PromptTemplateHistory as HistModel

        tops: dict[str, int] = {}
        try:
            session = get_meta_session()
            try:
                rows = (
                    session.query(HistModel.template_id, func.max(HistModel.version))
                    .filter(HistModel.tenant_id == self._tenant_id)
                    .group_by(HistModel.template_id)
                    .all()
                )
                tops = {tid: int(v or 0) for tid, v in rows}
            finally:
                session.close()
        except Exception as e:  # noqa: BLE001 —— 见 docstring
            logger.debug(f"[prompt] 版本号批量读取失败（按 v1 处理）：{e}")
        for t in self._templates:
            t.version = tops.get(t.id, 0) + 1

    def _gray_overlay(self, t: PromptTemplate) -> PromptTemplate:
        """灰度候选覆盖（P1-2）：**只在读时**把内置模板换成候选正文。

        - 候选正文存在平台配置里（`utils/prompt_gray.py`），`template_id` 只能指向
          内置模板 ⇒ 空间自建模板**永远不是**灰度对象；
        - 白名单判断每次现读（`prompt_gray.load`）⇒ 移出名单**下一问**即回退；
        - 🔴 返回的是**副本**（`replace`）：⛔ 别原地改 `self._templates` —— 那会让灰度
          粘在实例上（`get_prompt_store` 有 LRU 缓存），而且下次保存会把候选文本写进库。
        """
        from ..utils import prompt_gray

        cfg = prompt_gray.load()
        if cfg["template_id"] != t.id or self._tenant_id not in cfg["tenant_ids"]:
            return t
        return replace(
            t,
            system_prompt=cfg["system_prompt"],
            user_prompt=cfg["user_prompt"] or t.user_prompt,
        )

    def list_all(self) -> list[PromptTemplate]:
        self._ensure_loaded()
        with self._lock:
            return [self._gray_overlay(t) for t in self._templates]

    def get(self, template_id: str) -> PromptTemplate | None:
        self._ensure_loaded()
        with self._lock:
            for t in self._templates:
                if t.id == template_id:
                    return self._gray_overlay(t)
        return None

    def get_default(self) -> PromptTemplate:
        self._ensure_loaded()
        with self._lock:
            # 🔴 只认问数链：默认项是"生成 SQL 时用哪条"，报告文风模板永远不是它
            # （个人模板也不参与 `is_default`，见 `models/nl2sql.py` 的列注释）。
            mine = [t for t in self._templates if (t.kind or "nl2sql") == "nl2sql"]
            for t in mine:
                if t.is_default:
                    return self._gray_overlay(t)
            if mine:
                return self._gray_overlay(mine[0])
            return PromptTemplate(
                id="builtin_default", name="默认模板",
                system_prompt=BUILTIN_SYSTEM_PROMPT,
                user_prompt=BUILTIN_USER_PROMPT, is_default=True,
            )

    def create_with_id(self, template_id: str, name: str, system_prompt: str,
                       user_prompt: str = "", description: str = "",
                       is_default: bool = False, owner: str = "",
                       scope: str = "tenant", kind: str = "nl2sql") -> PromptTemplate:
        """以固定 id 创建模板（幂等：已存在直接返回；跨 worker 竞态经 IntegrityError 兜底）。"""
        from sqlalchemy.exc import IntegrityError
        from ..models.base import get_meta_session
        from ..models.nl2sql import PromptTemplate as PTModel

        self._ensure_loaded()
        existing = self.get(template_id)
        if existing is not None:
            return existing

        now = datetime.now()
        now_str = now.strftime("%Y-%m-%d %H:%M:%S")

        # Persist to DB
        session = get_meta_session()
        try:
            if is_default:
                session.query(PTModel).filter(
                    PTModel.tenant_id == self._tenant_id,
                ).update({"is_default": False})
            row = PTModel(
                id=template_id, tenant_id=self._tenant_id, name=name,
                description=description, system_prompt=system_prompt,
                user_prompt=user_prompt or BUILTIN_USER_PROMPT,
                is_default=is_default, created_at=now, updated_at=now,
                owner=owner or "", scope=scope or "tenant", kind=kind or "nl2sql",
            )
            session.add(row)
            session.commit()
        except IntegrityError:
            session.rollback()
            # 跨 worker 竞态：另一进程已插入同 id → 重新加载并读回
            self._load()
            existing = self.get(template_id)
            if existing is not None:
                return existing
            raise
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        # Update memory
        template = PromptTemplate(
            id=template_id, name=name, description=description,
            system_prompt=system_prompt, user_prompt=user_prompt or BUILTIN_USER_PROMPT,
            is_default=is_default, created_at=now_str, updated_at=now_str,
            owner=owner or "", scope=scope or "tenant", kind=kind or "nl2sql",
        )
        with self._lock:
            if is_default:
                for t in self._templates:
                    t.is_default = False
            self._templates.insert(0, template)
        return template

    def create(self, name: str, system_prompt: str, user_prompt: str = "",
               description: str = "", is_default: bool = False, owner: str = "",
               scope: str = "tenant", kind: str = "nl2sql") -> PromptTemplate:
        return self.create_with_id(uuid.uuid4().hex[:12], name=name, system_prompt=system_prompt,
                                   user_prompt=user_prompt, description=description,
                                   is_default=is_default, owner=owner, scope=scope, kind=kind)

    # ── 🆕 批 3：按"谁看得见"取模板（报告文风层） ──────────────

    def visible(self, *, owner: str, kind: str = "nl2sql",
                is_admin: bool = False) -> list[PromptTemplate]:
        """当前用户**看得见**的模板：空间公共（`scope=tenant`）+ 自己建的。

        🔴 个人模板对**普通用户**不出现，⛔ 不是"出现但不可点" —— 那等于泄露了
        别人怎么写口径。空 `owner`（后台任务/系统身份）只能看到空间公共的那些。

        ⚠️ `is_admin=True` 时**额外**看得见全空间的个人模板，唯一的用途是
        「共享到空间」：那一步要管理员（见 `report/prompts.py::share_prompt`），
        而管理员若看不见别人的个人模板，这条推广就**没有任何人走得通**
        —— 作者不是管理员、管理员看不见它（旧实现的死胡同，用例钉着）。
        ⛔ 别把 `is_admin` 传进运行时的取文风路径以外的地方：看得见 ≠ 能改，
        `_can_edit` 对个人模板始终只认作者。
        """
        self._ensure_loaded()
        who = (owner or "").strip()
        with self._lock:
            out = [self._gray_overlay(t) for t in self._templates
                   if (t.kind or "nl2sql") == kind
                   and ((t.scope or "tenant") == "tenant"
                        or (who and t.owner == who)
                        or is_admin)]
        return out

    def get_visible(self, template_id: str, *, owner: str,
                    kind: str = "nl2sql",
                    is_admin: bool = False) -> PromptTemplate | None:
        """按 id 取，**且**必须在该用户看得见的范围内。看不见 ⇒ `None`（同 404）。"""
        for t in self.visible(owner=owner, kind=kind, is_admin=is_admin):
            if t.id == template_id:
                return t
        return None

    def _read_snapshot(self, template_id: str) -> dict | None:
        """从**库里**读当前内容（快照的唯一来源）。

        🔴 不用内存镜像：`_templates` 只在首载时同步，别的 worker 刚存过的内容不在里面
        —— 拿它当"旧值"会留档一份**从未成为过当前值**的文本。
        """
        from ..models.base import get_meta_session
        from ..models.nl2sql import PromptTemplate as PTModel
        from . import history as tpl_history

        session = get_meta_session()
        try:
            row = session.query(PTModel).filter(
                PTModel.id == template_id,
                PTModel.tenant_id == self._tenant_id,
            ).first()
            if row is None:
                return None
            return {k: getattr(row, k) or "" for k in tpl_history.SNAPSHOT_FIELDS}
        finally:
            session.close()

    def update(self, template_id: str, *, author: str = "",
               **kwargs) -> PromptTemplate | None:
        """更新模板。**先给旧值留档（仅当内容真的变了），再写新值**（P1-1）。

        - 只动 `is_default`（"设为默认"）**不留档也不升版本**：那不是模板内容。
        - `author` 只进历史（"谁在什么时候把它改成了这样"），⛔ 不写进模板行。
        - 留档失败不抛（见 `prompt/history.py`），结果放在 `last_snapshot_saved`。
        """
        from ..models.base import get_meta_session
        from ..models.nl2sql import PromptTemplate as PTModel
        from . import history as tpl_history

        self._ensure_loaded()
        if template_id in BUILTIN_PRESETS:
            return None

        old = self._read_snapshot(template_id)
        if old is None:
            return None

        changed = any(
            k in kwargs and (old.get(k) or "") != (kwargs.get(k) or "")
            for k in tpl_history.SNAPSHOT_FIELDS
        )
        version = tpl_history.current_version(template_id, self._tenant_id)
        snapshot_saved = True
        if changed:
            # 🔴 顺序不能反：先留档旧的，再写新的。反过来若写成功而留档失败 ⇒
            #    旧值**永久丢失**，而它正是回滚唯一的往返回路。
            snapshot_saved = tpl_history.record(
                template_id, self._tenant_id, version, old, author,
            )
            version += 1
        self.last_snapshot_saved = snapshot_saved

        now = datetime.now()
        now_str = now.strftime("%Y-%m-%d %H:%M:%S")
        session = get_meta_session()
        try:
            if kwargs.get("is_default"):
                session.query(PTModel).filter(
                    PTModel.tenant_id == self._tenant_id,
                ).update({"is_default": False})
            row = session.query(PTModel).filter(
                PTModel.id == template_id,
                PTModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            for k, v in kwargs.items():
                if hasattr(row, k):
                    setattr(row, k, v)
            row.updated_at = now
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            for t in self._templates:
                if t.id == template_id:
                    for k, v in kwargs.items():
                        if hasattr(t, k):
                            setattr(t, k, v)
                    t.updated_at = now_str
                    t.version = version
                    if kwargs.get("is_default"):
                        for other in self._templates:
                            if other.id != template_id:
                                other.is_default = False
                    return t
        return None

    def rollback(self, template_id: str, version: int,
                 author: str = "") -> PromptTemplate | None:
        """把 `version` 那一份内容写回当前模板（P1-1）。

        结果是**一个新的版本号**（⛔ 不是把版本号退回去）：版本序列只增不减，
        否则历史里会出现两个相同版本号、内容不同。回滚**本身也留档**
        ⇒ 回滚可以再回滚（否则"回滚"会比"保存"更没有退路）。

        返回 `None` = 模板不存在 / 版本不存在（路由据此回 404，⛔ 别当成"已回滚"）。
        """
        from ..models.base import get_meta_session
        from ..models.nl2sql import PromptTemplate as PTModel
        from . import history as tpl_history

        self._ensure_loaded()
        if template_id in BUILTIN_PRESETS:
            return None
        snap = tpl_history.get(template_id, self._tenant_id, version)
        if snap is None:
            return None
        old = self._read_snapshot(template_id)
        if old is None:
            return None

        changed = any(
            (old.get(k) or "") != (snap.get(k) or "") for k in tpl_history.SNAPSHOT_FIELDS
        )
        snapshot_saved = True
        if changed:
            snapshot_saved = tpl_history.record(
                template_id, self._tenant_id,
                tpl_history.current_version(template_id, self._tenant_id), old, author,
            )
        self.last_snapshot_saved = snapshot_saved

        now = datetime.now()
        now_str = now.strftime("%Y-%m-%d %H:%M:%S")
        session = get_meta_session()
        try:
            row = session.query(PTModel).filter(
                PTModel.id == template_id,
                PTModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return None
            for k, v in snap.items():
                if hasattr(row, k):
                    setattr(row, k, v)
            row.updated_at = now
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        new_version = tpl_history.current_version(template_id, self._tenant_id)
        with self._lock:
            for t in self._templates:
                if t.id == template_id:
                    for k, v in snap.items():
                        if hasattr(t, k):
                            setattr(t, k, v)
                    t.updated_at = now_str
                    t.version = new_version
                    return t
        return None

    def history_versions(self, template_id: str) -> list[dict]:
        """某模板的历史快照，新的在前（读面 fail-open，见 `prompt/history.py`）。"""
        from . import history as tpl_history

        return tpl_history.versions(template_id, self._tenant_id)

    def current_version(self, template_id: str) -> int:
        from . import history as tpl_history

        return tpl_history.current_version(template_id, self._tenant_id)

    def delete(self, template_id: str) -> bool:
        if template_id in BUILTIN_PRESETS:
            return False
        from ..models.base import get_meta_session
        from ..models.nl2sql import PromptTemplate as PTModel

        self._ensure_loaded()
        session = get_meta_session()
        try:
            row = session.query(PTModel).filter(
                PTModel.id == template_id,
                PTModel.tenant_id == self._tenant_id,
            ).first()
            if not row:
                return False
            session.delete(row)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        with self._lock:
            self._templates = [t for t in self._templates if t.id != template_id]
        return True

    def set_default(self, template_id: str) -> bool:
        return self.update(template_id, is_default=True) is not None

    def count(self) -> int:
        self._ensure_loaded()
        with self._lock:
            return len(self._templates)

    @staticmethod
    def get_variables() -> dict[str, str]:
        return dict(TEMPLATE_VARIABLES)


