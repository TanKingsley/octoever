"""平台配置密钥落库加密（V4a）。

## 为什么要有独立根钥

`platform_settings` 是**元库里的表**，会随备份走。密钥类字段如果明文落库，等于每个
备份点都存了一份凭据。加密本身不难，难的是**钥匙放哪**：

- 不能用 `jwt_secret` 派生：换 JWT 密钥本来只是让全员掉线，派生会让它**连带毁掉**
  所有已落库密钥（旧密文解不开）。
- 更不能用 `email_encryption_key` / `crawl_content_encryption_key`：它们各有各的用途，
  一旦耦合，任何一把轮换都变成跨模块故障。
- 也不能让 `platform_secret_key` 自己落库 —— 那就是"把钥匙锁进它要保护的箱子里"。

⇒ 独立 `platform_secret_key`（`.env`），**缺键时只有密钥写面不可用**，其余配置照常。

## 密文形状

`enc:<keyid8>:<fernet token>`，`keyid8` = `sha256(盐 + 根钥)` 前 8 个十六进制字符。

带 key id 的唯一理由是**报错要能看懂**：换过钥之后，界面上应该出现
「密文由 a1b2c3d4 加密，当前根钥是 e5f6a7b8」，而不是一句 `InvalidToken`
（后者会被当成"密文损坏"，实际是钥匙不匹配）。

## 三条纪律

1. **⛔ 不静默接受明文**：库里出现不带 `enc:` 前缀的 secret 值 ⇒ 抛 `PlaintextStored`，
   由调用方标成 `invalid`。接受它等于给"明文落库"背书。
2. **缺键/错钥一律 fail-closed**：不应用、不改内存、**不删行**（删了管理员就看不到
   自己错在哪）。行留在库里，界面用红字说明原因。
3. **换钥需要重加密**（V4c）：旧钥一旦没了，旧密文就永远解不开 —— 这不是本模块能补救的，
   所以只能靠"先解密再加密"的离线流程。
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

_PREFIX = "enc:"
#: 域分隔盐：同一把字符串在别的用途上派生出的密钥不该等于这里的密钥。
_SALT = b"octoever:platform-secrets:v1:"


class SecretBoxError(RuntimeError):
    """基类：密文/根钥相关的失败（调用方应转成 InvalidValue / invalid 原因）。"""


class MissingKey(SecretBoxError):
    """`platform_secret_key` 未配置。"""


class KeyMismatch(SecretBoxError):
    """密文由另一把根钥加密。"""


class PlaintextStored(SecretBoxError):
    """库里存的是明文（不是本模块写的形状）。"""


def material() -> str:
    """当前根钥原文。⚠️ 只在本模块内用，⛔ 别拿它去打日志。"""
    from ..config import settings

    return (settings.platform_secret_key or "").strip()


def has_key() -> bool:
    return bool(material())


def _key_id(material_text: str) -> str:
    return hashlib.sha256(_SALT + material_text.encode()).hexdigest()[:8]


def key_id() -> str:
    """当前根钥的短标识（给报错/排查用，本身不是秘密）。"""
    return _key_id(material())


def key_id_for(material_text: str) -> str:
    """任意根钥的短标识（V4c 换钥 CLI 用：它要同时认旧钥与新钥）。"""
    return _key_id(material_text)


def _fernet(material_text: str) -> Fernet:
    # 与 crawl/content_crypt.py 同口径：任意字符串 → 32 字节，⛔ 不要求 Fernet 原生格式。
    digest = hashlib.sha256(_SALT + material_text.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_with(plain: str, material_text: str) -> str:
    """用**显式传入**的根钥加密（换钥 CLI 用；普通写路径走 `encrypt()`）。"""
    if not material_text:
        raise MissingKey("未提供根钥，无法加密")
    token = _fernet(material_text).encrypt(plain.encode()).decode()
    return f"{_PREFIX}{_key_id(material_text)}:{token}"


def decrypt_with(stored: str, material_text: str) -> str:
    """用**显式传入**的根钥解密（换钥 CLI 用）。⛔ 明文/格式错/钥匙不符都不兜底。"""
    if not stored.startswith(_PREFIX):
        raise PlaintextStored("该配置以明文存库（未加密）")
    rest = stored[len(_PREFIX):]
    kid, sep, token = rest.partition(":")
    if not sep or not token:
        raise SecretBoxError(f"密文格式不合法（缺少 key id 或 token）：{rest[:16]}…")
    if not material_text:
        raise MissingKey(f"未提供根钥（这段密文由 {kid} 加密）")
    expected = _key_id(material_text)
    if expected != kid:
        raise KeyMismatch(f"根钥不匹配：密文由 {kid} 加密，提供的根钥是 {expected}")
    try:
        return _fernet(material_text).decrypt(token.encode()).decode()
    except InvalidToken as e:
        raise SecretBoxError(f"密文无法解密（key id={kid}，内容可能已损坏）") from e


def encrypt(plain: str) -> str:
    """把明文加密成落库形状。缺根钥 ⇒ `MissingKey`（调用方转 400）。"""
    material_text = material()
    if not material_text:
        raise MissingKey(
            "未配置 PLATFORM_SECRET_KEY，密钥类配置不可写（其余配置不受影响）。"
            "请在 .env 设置该键并重启服务")
    return encrypt_with(plain, material_text)


def decrypt(stored: str) -> str:
    """把落库值解回明文。任何失败都抛 `SecretBoxError` 子类，⛔ 不返回空串兜底。"""
    material_text = material()
    if not stored.startswith(_PREFIX):
        raise PlaintextStored("该配置以明文存库（未加密），请在界面上重新保存一次")
    if not material_text:
        rest = stored[len(_PREFIX):]
        kid = rest.partition(":")[0]
        raise MissingKey(
            f"未配置 PLATFORM_SECRET_KEY（这段密文由 {kid} 加密），无法解密")
    return decrypt_with(stored, material_text)
