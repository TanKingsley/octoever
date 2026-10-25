"""平台配置密钥的**盘点**与**换钥**（V4c）。

`platform_settings` 里的凭据是 `enc:<keyid8>:<token>` 形状，根钥在 `.env` 的
`PLATFORM_SECRET_KEY`。换钥不能只改 `.env`：旧密文会全部解不开。唯一安全的路径是
**先拿旧钥解密、再用新钥加密**，即本模块。

## 三条纪律

1. **全有或全无**：所有待换行在一个事务里更新；任一行解不开 / 是明文 / 由第三把钥匙
   加密 ⇒ 一行都不写。半换的库意味着"一部分密钥新钥能解、一部分只有旧钥能解"。
2. **⛔ 不打印明文**：输出只有字段名与 `keyid8`。备份文件里也只有**密文**。
3. **幂等**：已经是新钥加密的行直接跳过 —— 换一半崩掉之后可以原样重跑。

## 使用顺序（必须按这个顺序，否则会写坏）

1. 保持 `.env` 里的 `PLATFORM_SECRET_KEY` 仍是**旧钥**；
2. `PLATFORM_SECRET_KEY_NEW=新钥 python scripts/rekey_platform_secrets.py --apply`
3. 把 `.env` 的 `PLATFORM_SECRET_KEY` 换成新钥，**重启服务**；
4. 重启完成前不要在前端保存任何密钥（运行中的进程仍会用旧钥加密）。
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .. import settings_registry as registry
from ..config import Settings, settings
from . import secret_box

logger = logging.getLogger(__name__)

_PREFIX = "enc:"


class RekeyError(RuntimeError):
    """换钥被拒绝（有阻断行 / 新旧钥相同 / 行在盘点后被改过）。"""


@dataclass(frozen=True)
class RowState:
    name: str
    state: str                 # absent | empty | encrypted | plaintext | malformed
    key_id: str = ""
    detail: str = ""


@dataclass
class Report:
    states: list[RowState]
    pending: list[str] = field(default_factory=list)
    rekeyed: list[str] = field(default_factory=list)
    already: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    backup: str = ""

    def lines(self) -> list[str]:
        out: list[str] = []
        for s in self.states:
            if s.state == "absent":
                continue
            extra = f" [{s.key_id}]" if s.key_id else ""
            note = f" — {s.detail}" if s.detail else ""
            out.append(f"  {s.name}: {s.state}{extra}{note}")
        if self.rekeyed:
            out.append(f"已用新根钥重加密 {len(self.rekeyed)} 条：{', '.join(self.rekeyed)}")
        if self.already:
            out.append(f"已是新根钥（跳过）：{', '.join(self.already)}")
        if self.blocked:
            out.append(f"⛔ 阻断 {len(self.blocked)} 条：{', '.join(self.blocked)}")
        if self.backup:
            out.append(f"密文快照：{self.backup}（只有密文，没有明文）")
        return out


def secret_names() -> set[str]:
    """`Settings` 里标了 secret 的字段名（注册表口径，⛔ 不按名字猜）。"""
    specs = registry.build_registry(list(Settings.model_fields))
    return {name for name, spec in specs.items() if spec.secret}


def _load_rows(names: Iterable[str]) -> dict[str, str]:
    from ..models.base import get_meta_session
    from ..models.core import PlatformSetting

    wanted = list(names)
    session = get_meta_session()
    try:
        return {row.setting_key: row.value or ""
                for row in session.query(PlatformSetting).filter(
                    PlatformSetting.setting_key.in_(wanted)).all()}
    finally:
        session.close()


def load_states(names: Iterable[str] | None = None) -> list[RowState]:
    """当前库里 secret 字段的密文状态（值本身不出现在结果里）。

    `names` 只给测试用（把范围钉在已知字段上）；生产调用不传 = 注册表里全部 secret。
    """
    names = set(names) if names else secret_names()
    rows = _load_rows(names)
    states: list[RowState] = []
    for name in sorted(names):
        if name not in rows:
            states.append(RowState(name, "absent"))
            continue
        value = rows[name]
        if not value.strip():
            states.append(RowState(name, "empty", detail="空行（等同于未设置）"))
            continue
        if not value.startswith(_PREFIX):
            states.append(RowState(name, "plaintext", detail="明文存库，需在界面上重新保存"))
            continue
        rest = value[len(_PREFIX):]
        kid, sep, token = rest.partition(":")
        if not sep or not token:
            states.append(RowState(name, "malformed", detail="缺少 key id 或 token"))
            continue
        states.append(RowState(name, "encrypted", key_id=kid))
    return states


def _backup_path(directory: str | Path | None) -> Path:
    base = Path(directory) if directory else settings.project_root / "backup"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return base / f"platform-secrets-{stamp}.json"


def _write_backup(path: Path, rows: dict[str, str]) -> None:
    """只落**密文**（含 key id），⛔ 不含明文 —— 备份本身可以外带。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "_note": "platform_settings 密文快照（V4c 换钥前）。只有密文；用旧根钥才能解。",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "rows": {k: v for k, v in sorted(rows.items())},
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:  # Windows / 只读卷：内容本来就只有密文，不因权限位失败
        pass


def rekey(old_key: str, new_key: str, *, apply: bool = False,
          backup_dir: str | Path | bool | None = None,
          names: Iterable[str] | None = None) -> Report:
    """把 secret 行从旧钥重加密到新钥。`apply=False` 只盘点（dry-run）。

    阻断条件（任意一条 ⇒ `RekeyError`，**什么都不写**）：
    - 新旧根钥相同；
    - 存在明文 / 格式坏 / 空值的 secret 行；
    - 存在由**第三把**钥匙加密的行（不是旧钥也不是新钥）；
    - 盘点之后行被改过（TOCTOU）。
    """
    old_key = (old_key or "").strip()
    new_key = (new_key or "").strip()
    if not old_key:
        raise RekeyError("缺少旧根钥（请把旧钥留在 .env，或用 PLATFORM_SECRET_KEY_OLD 传入）")
    if not new_key:
        raise RekeyError("缺少新根钥")
    if secret_box.key_id_for(old_key) == secret_box.key_id_for(new_key):
        raise RekeyError("新旧根钥相同，无需换钥")

    old_kid = secret_box.key_id_for(old_key)
    new_kid = secret_box.key_id_for(new_key)
    wanted = set(names) if names else secret_names()
    rows = _load_rows(wanted)
    states = load_states(wanted)
    report = Report(states=states)

    pending: dict[str, str] = {}
    for s in states:
        if s.state == "absent" or s.state == "empty":
            continue
        if s.state != "encrypted":
            report.blocked.append(s.name)
            continue
        if s.key_id == new_kid:
            report.already.append(s.name)
        elif s.key_id == old_kid:
            pending[s.name] = rows[s.name]
        else:
            report.blocked.append(s.name)

    report.pending = sorted(pending)
    if report.blocked:
        raise RekeyError(
            "存在无法重加密的行，已中止（未写入任何值）：" + "、".join(report.blocked)
            + "。明文行请在界面上重新保存一次；第三把钥匙加密的行需先用对应旧钥迁移")
    if not apply:
        return report
    if not pending:
        return report

    # 解密 + 加密全部算完再落库；中途任何一条失败都不 commit。
    updated: dict[str, str] = {}
    for name, stored in pending.items():
        plain = secret_box.decrypt_with(stored, old_key)
        updated[name] = secret_box.encrypt_with(plain, new_key)

    if backup_dir is not False:  # `--no-backup` 传 False
        path = _backup_path(backup_dir)
        _write_backup(path, rows)
        report.backup = str(path)

    from ..models.base import get_meta_session
    from ..models.core import PlatformSetting

    session = get_meta_session()
    try:
        db_rows = {r.setting_key: r for r in session.query(PlatformSetting).filter(
            PlatformSetting.setting_key.in_(list(pending))).all()}
        # TOCTOU：盘点与写之间有人在界面上改过 ⇒ 不能用旧的明文覆盖新值。
        for name, stored in pending.items():
            row = db_rows.get(name)
            if row is None or (row.value or "") != stored:
                raise RekeyError(
                    f"{name} 在盘点之后被修改过，请重跑（本次未写入任何值）")
        now = datetime.now()
        for name, value in updated.items():
            db_rows[name].value = value
            db_rows[name].updated_at = now
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

    report.rekeyed = sorted(updated)
    logger.info("平台配置换钥完成：%s（新 key id=%s）", ", ".join(report.rekeyed), new_kid)
    return report
