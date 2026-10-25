#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""平台配置密钥盘点 / 换钥 CLI（V4c）。

用法：
  python scripts/rekey_platform_secrets.py                 # 只盘点（不改任何值）
  python scripts/rekey_platform_secrets.py --apply         # 旧钥 → 新钥重加密

新根钥来源（按优先级）：`PLATFORM_SECRET_KEY_NEW` 环境变量 → 交互式无回显输入。
旧根钥来源：`PLATFORM_SECRET_KEY_OLD` 环境变量（可选）→ `.env` 的
`PLATFORM_SECRET_KEY`。

🔴 **顺序不能错**（否则会写坏库）：
  1. `.env` 里保持**旧** `PLATFORM_SECRET_KEY`；
  2. `PLATFORM_SECRET_KEY_NEW=新钥 python scripts/rekey_platform_secrets.py --apply`
  3. 把 `.env` 的 `PLATFORM_SECRET_KEY` 换成新钥并**重启服务**；
  4. 重启完成前不要在前端保存任何密钥（运行中的进程仍用旧钥加密）。

⚠️ `--apply` 会先往 `backup/` 写一份**密文快照**（只有密文，没有明文），
需要时可用 `--backup-dir` 指定目录、`--no-backup` 关闭。
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from octoever.config import settings  # noqa: E402
from octoever.utils.secret_box import key_id_for  # noqa: E402
from octoever.utils.secret_rekey import (  # noqa: E402
    RekeyError, load_states, rekey,
)


def _new_key() -> str:
    value = (os.environ.get("PLATFORM_SECRET_KEY_NEW") or "").strip()
    if value:
        return value
    if not sys.stdin.isatty():
        raise RekeyError(
            "未提供新根钥：请设置 PLATFORM_SECRET_KEY_NEW，或在交互终端里运行")
    first = getpass.getpass("新根钥（不回显）: ")
    second = getpass.getpass("再输一次: ")
    if first != second:
        raise RekeyError("两次输入不一致")
    return first.strip()


def _old_key() -> str:
    override = (os.environ.get("PLATFORM_SECRET_KEY_OLD") or "").strip()
    current = (settings.platform_secret_key or "").strip()
    if override:
        return override
    if not current:
        raise RekeyError(
            "缺少旧根钥：.env 里的 PLATFORM_SECRET_KEY 为空，"
            "请用 PLATFORM_SECRET_KEY_OLD 传入旧钥")
    return current


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="平台配置密钥盘点 / 换钥（V4c）")
    parser.add_argument("--apply", action="store_true",
                        help="真正重加密（默认只盘点，不改任何值）")
    parser.add_argument("--backup-dir", default=None,
                        help="密文快照目录（默认 <project_root>/backup）")
    parser.add_argument("--no-backup", action="store_true",
                        help="不写密文快照")
    args = parser.parse_args(argv)

    states = load_states()
    configured = [s for s in states if s.state != "absent"]
    current = (settings.platform_secret_key or "").strip()
    print(f"secret 字段共 {len(states)} 个，库里有值 {len(configured)} 个：")
    print(f"当前 .env 根钥 key id = {key_id_for(current) if current else '（未配置）'}")
    for s in configured:
        kid = f" [{s.key_id}]" if s.key_id else ""
        detail = f" — {s.detail}" if s.detail else ""
        print(f"  {s.name}: {s.state}{kid}{detail}")
    if not args.apply:
        print("\n（dry-run：未改任何值。加 --apply 执行换钥）")
        return 1 if any(s.state in ("plaintext", "malformed") for s in states) else 0

    try:
        new_key = _new_key()
        report = rekey(
            _old_key(), new_key, apply=True,
            backup_dir=False if args.no_backup else args.backup_dir,
        )
    except RekeyError as e:
        print(f"⛔ {e}", file=sys.stderr)
        return 1

    for line in report.lines():
        print(line)
    if report.rekeyed:
        print(f"\n新根钥 key id = {key_id_for(new_key)}")
        print("✅ 已重加密。接下来：把 .env 的 PLATFORM_SECRET_KEY 换成新钥并重启服务；"
              "重启完成前不要在前端保存任何密钥。")
    elif report.already:
        print("\n所有行都已由新根钥加密（幂等跳过），无需再操作。")
    else:
        print("\n没有需要换钥的行。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
