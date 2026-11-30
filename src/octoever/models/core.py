"""Global tables — no tenant_id column."""

from datetime import datetime

from sqlalchemy import (Boolean, DateTime, Index, Integer, JSON, String, Text)
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class User(Base):
    __tablename__ = "users"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    username: Mapped[str] = mapped_column(String(64), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(64), default="default")
    tenant_ids: Mapped[list] = mapped_column(JSON, default=list)
    role: Mapped[str] = mapped_column(String(32), default="user")
    nickname: Mapped[str] = mapped_column(String(64), default="")
    email: Mapped[str] = mapped_column(String(128), default="")
    avatar: Mapped[str] = mapped_column(Text().with_variant(LONGTEXT, "mysql"), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    token_version: Mapped[int] = mapped_column(Integer, default=1)
    totp_secret: Mapped[str] = mapped_column(String(128), default="")
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)      # SSO：IdP 的 sub（open_id）
    identity_provider: Mapped[str | None] = mapped_column(String(32), nullable=True) # SSO：身份源（"oidc"）


class UserSpaceMembership(Base):
    """用户 × 空间成员关系（2026-11-30）：**角色与部门按空间**。

    🔴 这是权限角色的**权威来源**（平台级 `super_admin` 除外）：
    同一用户可在 A 空间是 analyst、B 空间是 editor；JWT 里的 `role` 是
    **当前活动空间**的角色，`switch-tenant` 必须重新按本表签发。
    🔴 `User.role / User.tenant_ids` 只保留为兼容/回填来源，新代码⛔再拿它判空间权限。
    """
    __tablename__ = "user_space_memberships"
    __table_args__ = (
        Index("ix_usm_tenant", "tenant_id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"},
    )

    username: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    #: admin / analyst / editor / viewer；super_admin 是平台级，不写成员表。
    role: Mapped[str] = mapped_column(String(32), default="viewer")
    department: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class Tenant(Base):
    __tablename__ = "tenants"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    description: Mapped[str] = mapped_column(String(512), default="")
    database_url: Mapped[str] = mapped_column(String(512), default="")
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    # 按租户能力开关（商业分层）。**缺键 = 开**，见 utils/tenant_features.py。
    # 与 config 分列：config 是各模块自己的配置杂项，features 是授权面，
    # 两者的「缺省语义」正好相反（features 缺 = 开），塞一起迟早写错。
    features: Mapped[dict] = mapped_column(JSON, default=dict)
    # 已安装的技能包记录：{pack_id: {version, installed_at, installed_by}}（④ 技能包）。
    # 🔴 **缺键 = 未安装**（空集）—— 与上面 features 的「缺键 = 开」**方向相反**，见
    # utils/tenant_packs.py::packs_of。两者绝不能合并成一个 dict：写反任何一个的后果不对称，
    # features 写反 = 升级即所有模块全关（立刻被发现）；skill_packs 写反 = 升级即给所有租户
    # 灌入全部行业术语（静默污染语义层，可能几周后才被发现）。
    # 本列只存「装了什么 + 什么版本」，**不存清单内容** —— 内容行在语义层各表里。
    skill_packs: Mapped[dict] = mapped_column(JSON, default=dict)
    # 「外部工具」（外部 MCP 客户端 P0b/⑥）：`{"enabled": bool, "disabled_skills": [...]}`。
    # 🔴 **两个子键的缺省方向相反**：
    #   · `enabled` 缺键 = **关**（未开通）—— 与 skill_packs 同向、与 features **反向**。
    #     这是三者里唯一「默认给全就会变成安全事故」的一个：它的语义是
    #     **允不允许把本租户的数据发给平台外的第三方**。features 写反 = 多给几个模块（可见），
    #     本键写反 = 给所有存量空间静默开通一个第三方工具面，**没有任何人点过同意**。
    #   · `disabled_skills` 缺键 = **全开**（空停用表）—— 这一半是**运营裁剪**不是授权，
    #     前提（同意）已由 `enabled` 给过。
    # 见 utils/tenant_mcp_ext.py。它属于授权面，所以与 features/skill_packs 同表同批，
    # ⛔ 绝不塞进 config（那是各模块的配置杂项，且每写一次就整行加锁）。
    mcp_ext: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)


class SsoFlow(Base):
    """SSO 授权流程状态（无租户列，全局）——state 防 CSRF + 一次性 ticket 换 JWT。

    生命周期：start 插 (state, nonce, redirect_uri) → callback claim (ticket, username)
    → exchange redeem（原子置 used）。state 重放 / ticket 重用都拒绝。TTL 600s 懒清理。
    """

    __tablename__ = "sso_flows"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    state: Mapped[str] = mapped_column(String(64), primary_key=True)
    nonce: Mapped[str] = mapped_column(String(64), default="")
    provider: Mapped[str] = mapped_column(String(32), default="oidc")
    ticket: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True, unique=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    redirect_uri: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class ApiKey(Base):
    """对外集成凭据（API Key）—— 外部 agent / 自动化脚本的身份。

    一条 key 必须能推导出 `(tenant_id, username, role)` 三元组，且 `username`
    对着一个**真实存在的 User 行**（角色每次请求现读，改角色即时生效）。

    🔴 **与密码/`token_version` 解耦**：改密码（`token_version += 1`）不会连坐吊销
    key（D6，用户 2026-09-22 拍板）。要一次踢掉某人的全部 key，走显式且可审计的
    `POST /api/v1/admin/api-keys/revoke-all`。

    🔴 **`last_used_at` 绝不放进 `Tenant.config`**：那个 store 每写一次就对整行
    `SELECT ... FOR UPDATE`，每请求都写的字段放进去会把该租户的所有 config 写串行化。

    存 `sha256` 而非 bcrypt：明文是 32 字节 CSPRNG（无字典可猜），而它**每个请求**
    都要校验一次，bcrypt 的慢在这里是纯开销。
    """

    __tablename__ = "api_keys"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    id: Mapped[str] = mapped_column(String(12), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # 明文只出现一次（签发响应），库里只有它的 sha256。
    key_hash: Mapped[str] = mapped_column(String(128), nullable=False, unique=True, index=True)
    key_prefix: Mapped[str] = mapped_column(String(16), default="")   # 明文前 12 字符，供列表页辨认
    name: Mapped[str] = mapped_column(String(64), default="")
    scopes: Mapped[list | None] = mapped_column(JSON, nullable=True)  # 预留（D3），P0 恒 null
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_by: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ApiKeyUsage(Base):
    """API Key 的**按天**调用计数 —— 管理页「近 7 天调用 / 失败」列的数据源。

    🔴 **为什么单开一张表，而不是给 `api_keys` 加列**：
    ① 用户部署是 **create_all 模式**（没有 `alembic_version`）—— `create_all` 只建缺失的
       **表**，不会给已有表补列；加列在这条升级路径上会静默缺列，而症状是「查询一次
       500」，跟建表时机看起来毫无关系（同 `catalog.py` 的那条教训）。
    ② 计数是**按天滚动**的，与 key 行是 1:N —— 塞进 key 行就等于每天把昨天的数覆盖掉。

    ⚠️ **口径只有指标服务**：`api/routes_metrics.py::_count()` 是唯一的写入口，它统计的
    是 `/api/v1/metrics/*` 的调用，**不是「这把 key 的全部请求」**。界面上必须照这个
    口径写列头（见 `static/user.html`），否则是把一个窄口径冒充成总用量。
    """

    __tablename__ = "api_key_usage"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    key_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    #: `YYYYMMDD`。字符串排序 = 时间排序，跨库（SQLite / MySQL）不必依赖日期类型。
    day: Mapped[str] = mapped_column(String(8), primary_key=True)
    calls: Mapped[int] = mapped_column(Integer, default=0)
    failures: Mapped[int] = mapped_column(Integer, default=0)
    last_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PlatformSetting(Base):
    """平台级键值设置（meta 库）—— 运行时可通过 API 覆盖/持久化的开关等。

    与 env 配置的关系：`get_override(key)` 返回 None 表示未覆盖 → 调用方回退 env 默认值；
    写入后即为持久化覆盖，重启不丢（区别于 .env 需重启生效）。
    列名用 setting_key 避免 MySQL 保留字 `key`。
    """

    __tablename__ = "platform_settings"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}

    setting_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=None)
