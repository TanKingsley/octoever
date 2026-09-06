"""采集正文「压缩 + AES-256-GCM 加密」落库（content_crypt，每源开关默认关）。

正文（`content` + 声明 text 的自定义字段）字符多：落库明文既占库又怕库/备份被拖走即全文泄露。
开启后落库前 **zlib 压缩 → AES-256-GCM 加密**，带 `oc1:` 前缀的 base64 存回**原 TEXT 列**
（信封为纯 ASCII 1 字节/字；中文明文 utf8mb4 ≈3 字节/字 → 压缩加密反而扩了 MySQL TEXT 有效容量）。
结构化字段（varchar/int/date…）不碰，仍可被 SQL 过滤/排序；正文按产品约定不再可 SQL 检索。

密钥 = 独立环境变量 `CRAWL_CONTENT_ENCRYPTION_KEY`（config.crawl_content_encryption_key）。
留空回退「目的盐 + jwt_secret」sha256 派生（mirror email_scheduler._encryption_key_bytes），
开箱即用；生产应显式设置独立随机密钥与 jwt_secret 解耦（换钥=旧正文解不开，需锁钥不轮换）。

读侧容错：**只有以 `oc1:` 开头的值才尝试解密**——legacy 明文 / 开关中途打开 / 混合来源的值
原样直通，天然无需源配置。解密失败（换钥等）WARN 并返回原密文串——不静默置空，正文不无声消失。

注：本模块只做「值级」压缩/加密；落在哪个列、何时变换由 persist 接缝决定（见 persist.py）。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import logging
import os
import zlib

from ..config import settings

logger = logging.getLogger(__name__)

# 自标识前缀：解密端以此区分「新密文」与「存量明文」，换格式升 v 前缀版本号即可共存
PREFIX = "oc1:"
# 域分隔目的盐：同一份 jwt 派生只在 crawl 正文域内有效，与 email/其它域不串钥
_PURPOSE_SALT = b"octoever:crawl:v1:"
_NONCE_LEN = 12  # AES-GCM 标准 nonce
# MySQL TEXT 上限 65,535 字节；信封纯 ASCII 字符数≈字节数，留余量防边缘溢出（SQLite 无上限）
_MAX_STORED_ENVELOPE_CHARS = 60000


def _key_bytes() -> bytes:
    """32 字节 AES-256 key：配置键原文，或空回退「盐 + jwt_secret」派生。

    每次现算不缓存——测试可 monkeypatch settings 字段（同 email_scheduler 惯例）；
    派生只走 sha256 原文，不 base64（email 那层 base64 是给 Fernet 的，AESGCM 要裸字节）。
    """
    cfg = getattr(settings, "crawl_content_encryption_key", "") or ""
    material = cfg.encode("utf-8") if cfg else _PURPOSE_SALT + (settings.jwt_secret or "").encode("utf-8")
    return hashlib.sha256(material).digest()


def encrypt_text(value):
    """压缩 + 加密单个值 → `oc1:` 信封串。非 str / 空 / None 原样返回（空正文不产出信封）。

    异常上抛（安全特性宁可出声，persist 分支 try/except 接住记 result.error），绝不静默存明文。
    """
    if not isinstance(value, str) or not value:
        return value
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # lazy：本模块冷路径

    payload = zlib.compress(value.encode("utf-8"))
    nonce = os.urandom(_NONCE_LEN)
    ct = AESGCM(_key_bytes()).encrypt(nonce, payload, None)
    return PREFIX + base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def decrypt_text(value):
    """解密单个 `oc1:` 值 → 原文。非 str / 非 `oc1:` 前缀 → 原样（legacy 明文直通）。

    解不开（换钥/损坏）→ WARN + 返回原密文串：宁可让用户看到「这是密文」也不静默置空丢正文。
    """
    if not isinstance(value, str) or not value.startswith(PREFIX):
        return value
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    try:
        raw = base64.urlsafe_b64decode(value[len(PREFIX):].encode("ascii"))
        nonce, ct = raw[:_NONCE_LEN], raw[_NONCE_LEN:]
        plain = AESGCM(_key_bytes()).decrypt(nonce, ct, None)
        return zlib.decompress(plain).decode("utf-8")
    except (InvalidTag, ValueError, binascii.Error, zlib.error, UnicodeDecodeError) as e:
        logger.warning("正文解密失败（原密文返回，勿静默丢正文; 换钥则旧行需重加密）: %s: %s",
                       type(e).__name__, str(e)[:120])
        return value
    except Exception as e:  # noqa: BLE001 —— 防御到底：任何异常都不让正文「消失」
        logger.warning("正文解密异常（原密文返回）: %s: %s", type(e).__name__, str(e)[:120])
        return value


def transform_rows_for_storage(rows: list[dict], cols: frozenset[str]) -> list[dict]:
    """把行集里 `cols` 指定列（content + text 型自定义字段）压密成信封 → 新行列表。

    浅拷不改原 rows（persist 里明文 rows 仍供文件产物渲染 / 日志）。信封超 TEXT 守卫 →
    该格回退原文并 WARN（压缩后几乎不可能，防不可压内容 base64 撑破列上限）。
    """
    out: list[dict] = []
    for row in rows or []:
        r = dict(row)
        for k in cols:
            v = r.get(k)
            if not isinstance(v, str) or not v:
                continue
            enc = encrypt_text(v)
            if len(enc) > _MAX_STORED_ENVELOPE_CHARS:
                logger.warning("正文压缩加密信封超 TEXT 上限守卫（%d>%d），该格回退明文存储: 列=%s",
                               len(enc), _MAX_STORED_ENVELOPE_CHARS, k)
                continue
            r[k] = enc
        out.append(r)
    return out


def decrypt_rows_human(rows: list[dict]) -> list[dict]:
    """读侧统一解密：把行集**每个 str 叶子**过 decrypt_text（版本详情给读者前用）。

    只解 `oc1:` 前缀值 → content/text 密文变明文，legacy 明文/数值/日期原样直通，无需列元数据。
    """
    if not rows:
        return rows
    out: list[dict] = []
    for row in rows:
        out.append({k: decrypt_text(v) for k, v in row.items()})
    return out
