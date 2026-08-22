#!/usr/bin/env python3
"""
One-shot: 修复默认 Prompt 模板被占位符覆盖导致的零 schema 注入问题。

背景：DB 的 prompt_templates 表被 UI 测试残留的占位模板污染（system_prompt 为
"test prompt"/"prompt"/"a"/"b" 等），且其中一个被误标为 is_default=True →
非 edit 生成路径的系统提示词变成 "test prompt"，LLM 拿不到 schema，频繁幻觉表/列。

修复动作：
1. 备份全部用户模板到 data/backups/prompt_templates_*.json（可回滚）。
2. 取消所有用户模板的 is_default。
3. 确保 builtin_zh（中文友好，含 {schema_prompt} 注入）以 is_default=True 持久化，
   使 get_default() 稳定返回内置中文模板（不依赖 in-memory merge 的偶然行为）。
4. （可选 --clean-junk）删除明显为测试占位的模板：system_prompt ∈
   {test prompt, new prompt, prompt, p, a, b}。

用法：
    python scripts/repair_prompt_templates.py [tenant_id]
    python scripts/repair_prompt_templates.py --dry-run      # 只打印不动数据
    python scripts/repair_prompt_templates.py --clean-junk   # 顺带清理占位模板
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from octoever.models.base import get_meta_session
from octoever.models.nl2sql import PromptTemplate as PTModel
from octoever.prompt.store import BUILTIN_PRESETS

JUNK_PROMPTS = {"test prompt", "new prompt", "prompt", "p", "a", "b"}


def _is_junk(row) -> bool:
    sp = (row.system_prompt or "").strip().lower()
    return sp in JUNK_PROMPTS


def main() -> int:
    parser = argparse.ArgumentParser(description="修复默认 Prompt 模板为 builtin_zh")
    parser.add_argument("tenant_id", nargs="?", default="default")
    parser.add_argument("--dry-run", action="store_true", help="只打印不修改")
    parser.add_argument("--clean-junk", action="store_true", help="清理占位测试模板")
    args = parser.parse_args()

    tid = args.tenant_id
    backup_dir = Path(__file__).resolve().parent.parent / "data" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)

    session = get_meta_session()
    try:
        rows = session.query(PTModel).filter(PTModel.tenant_id == tid).all()
        print(f"[templates] 当前 {len(rows)} 个用户模板 (tenant={tid})")

        if not rows:
            print("[templates] 没有用户模板，跳过数据修复")
            return 0

        # 1. 备份（含 is_default 现状，可回滚）
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = backup_dir / f"prompt_templates_{tid}_{stamp}.json"
        payload = [{
            "id": r.id, "name": r.name, "description": r.description,
            "system_prompt": r.system_prompt, "user_prompt": r.user_prompt,
            "is_default": bool(r.is_default),
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        } for r in rows]
        if not args.dry_run:
            backup_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
        print(f"[backup] 已备份 {len(payload)} 个模板 → {backup_path}")

        # 2. 取消所有 is_default
        n_default = sum(1 for r in rows if r.is_default)
        if n_default:
            if not args.dry_run:
                session.query(PTModel).filter(PTModel.tenant_id == tid).update(
                    {"is_default": False})
            print(f"[default] 取消 {n_default} 个模板的 is_default")

        # 3. 确保 builtin_zh 持久化为默认
        zh = BUILTIN_PRESETS["builtin_zh"]
        existing = session.query(PTModel).filter(
            PTModel.id == "builtin_zh", PTModel.tenant_id == tid).first()
        if existing:
            changed = False
            if not existing.is_default:
                if not args.dry_run:
                    existing.is_default = True
                changed = True
            if existing.system_prompt != zh["system_prompt"]:
                if not args.dry_run:
                    existing.system_prompt = zh["system_prompt"]
                    existing.user_prompt = zh["user_prompt"]
                    existing.name = zh["name"]
                changed = True
            print(f"[default] builtin_zh 已存在，{'补齐 is_default/内容' if changed else '已是默认'}")
        else:
            from datetime import datetime as _dt
            if not args.dry_run:
                now = _dt.now()
                row = PTModel(
                    id="builtin_zh", tenant_id=tid, name=zh["name"],
                    description=zh["description"],
                    system_prompt=zh["system_prompt"],
                    user_prompt=zh["user_prompt"], is_default=True,
                    created_at=now, updated_at=now,
                )
                session.add(row)
            print("[default] 新建 builtin_zh 并设为默认")

        # 4. 清理占位模板（可选）
        junk = [r for r in rows if _is_junk(r)] if args.clean_junk else []
        if args.clean_junk:
            # 保留刚设的 builtin_zh（内容为内置，非占位）
            junk = [r for r in junk if r.id != "builtin_zh"]
            print(f"[clean] 将删除 {len(junk)} 个占位模板: "
                  + ", ".join(f"{r.id}({r.name or r.system_prompt[:12]!r})" for r in junk[:12])
                  + ("…" if len(junk) > 12 else ""))
            if not args.dry_run:
                for r in junk:
                    session.delete(r)
        else:
            junk_count = sum(1 for r in rows if _is_junk(r))
            if junk_count:
                print(f"[clean] 检测到 {junk_count} 个占位模板（未删除，加 --clean-junk 清理）")

        if not args.dry_run:
            session.commit()
        else:
            print("[dry-run] 只打印未修改，本次不动数据")

    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    # 校验 get_default 现在返回什么
    from octoever.prompt.store import PromptTemplateStore
    store = PromptTemplateStore(tenant_id=tid)
    d = store.get_default()
    print(f"\n[verify] get_default() → name={d.name!r} "
          f"sys_prompt含schema={'{schema_prompt}' in (d.system_prompt or '')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
