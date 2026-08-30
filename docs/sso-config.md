# SSO / OIDC 单点登录配置指南

> 最后更新：2026-08-30 | 适用版本：双受众路线第 4 项（commit `223476f`）

业务（viewer）用户不用单独建号，走公司身份认证登录。支持两种身份源：

| 模式 | `SSO_PROVIDER` | 说明 |
|------|----------------|------|
| **飞书 / Lark** | `feishu` / `lark` | 飞书式 OAuth2：授权码 → userinfo 拉身份，无标准 discovery/JWKS |
| **标准 OIDC** | `generic` | Azure AD / Keycloak / Okta 等：discovery + id_token（JWKS）验签 |

登录页流程：点「企业 SSO 登录」→ 跳转 IdP 授权 → 回跳本系统签发**一次性 ticket** →
前端换正式 JWT（**JWT 不进 URL**，防浏览器历史/代理日志/Referer 泄漏）。

---

## 一、两种配置方式

### 方式 A：`.env` 文件（重启生效）

推荐。改动后需**重启服务**。

### 方式 B：超管配置接口（热生效）

SSO 字段已接入管理后台白名单，超管可在线修改，立即生效、重启不丢：

```bash
curl -X PUT http://<host>:8000/api/v1/admin/config \
  -H "Authorization: Bearer <超管token>" \
  -H "Content-Type: application/json" \
  -d '{"sso_enabled": true, "sso_provider": "feishu",
       "sso_client_id": "<App ID>", "sso_client_secret": "<App Secret>"}'
```

注意：`sso_client_secret` 返回时打码、仅超管可改；`sso_oidc_issuer`/`sso_client_id` 同样仅超管可改。

---

## 二、通用必填项

```bash
# ---- SSO/OIDC 单点登录 ----
SSO_ENABLED=true
SSO_PROVIDER=feishu            # feishu | lark | generic
SSO_CLIENT_ID=<App ID / client_id>
SSO_CLIENT_SECRET=<App Secret / client_secret>
#SSO_REDIRECT_URI=https://bi.company.com/api/v1/auth/sso/callback  # 建议显式填
```

### 回调地址（关键）

**回调地址必须在 IdP 侧登记**，且两跳完全一致：

```
https://<你的域名>/api/v1/auth/sso/callback
```

- `SSO_REDIRECT_URI` **留空**时按当前访问地址自动推导（反代/多域名部署下可能推导不准 → 建议显式填写）。
- 回调地址包含 `state` 参数防 CSRF，全流程是 302 跳转，**没有 JWT 进 URL**。

### 可选增强项

```bash
SSO_AUTO_CREATE_USER=true       # 首登且账号不存在时自动建号（默认开）
SSO_DEFAULT_ROLE=viewer         # 自动建号默认角色
SSO_DEFAULT_TENANT=default      # 自动建号默认租户
#SSO_EMAIL_DOMAIN=@company.com   # 可选白名单：邮箱不匹配该域 → 拒绝自动建号
#SSO_LABEL=企业 SSO              # 登录页按钮文案
```

---

## 三、飞书 / Lark 分步配置

无需 `SSO_OIDC_ISSUER`（飞书没有标准 discovery/JWKS，走显式端点 + userinfo 信封）。

1. **飞书开放平台** → 创建「企业自建应用」。
2. 应用凭证页获取 **App ID**、**App Secret** → 填 `SSO_CLIENT_ID` / `SSO_CLIENT_SECRET`。
3. **安全设置 → 重定向 URL**：填 `https://<你的域名>/api/v1/auth/sso/callback`。
4. **权限管理**：开通用户身份权限（`authen:userinfo`，或 `contact:user.base:readonly` 等），
   然后**发布版本**（未发布的权限不生效）。
5. 保存 `.env` → 重启 → 登录页出现「企业 SSO 登录」按钮。

身份映射：`open_id` → 本地 `external_id`；`name` → 昵称；`email` 非空时按邮箱关联本地账号。

> Lark 国际版把域名换成 `larksuite.com`，`SSO_PROVIDER=lark` 即可。

---

## 四、标准 OIDC 分步配置（Azure AD / Keycloak / Okta）

```bash
SSO_PROVIDER=generic
SSO_OIDC_ISSUER=https://login.microsoftonline.com/<tenant-id>/v2.0
SSO_CLIENT_ID=<client_id>
SSO_CLIENT_SECRET=<client_secret>
SSO_SCOPE=openid profile email
```

| IdP | issuer 示例 |
|-----|-------------|
| Azure AD | `https://login.microsoftonline.com/<tenant-id>/v2.0` |
| Keycloak | `https://auth.example.com/realms/<realm-name>` |
| Okta | `https://<org>.okta.com` |

IdP 侧把 `https://<你的域名>/api/v1/auth/sso/callback` 登记为授权回调 URI，
并确认能通过 discovery 拉到 `authorization_endpoint` / `token_endpoint` / `jwks_uri`。

验签安全约束（已内置）：只接受 `RS/ES/PS*` 非对称签名，拒绝 `alg=none`/`HS*`/`kty=oct`；
校验 `aud`、`iss`、`exp`、`nbf`、`iat`、`nonce`；多 audience 时校验 `azp`。

---

## 五、账号供给规则（canonical）

SSO 登录成功后的账号解析顺序：

1. **(provider, sub) 权威命中** → 直接用现有账号。
2. **按邮箱关联**：邮箱已存在且 `email_verified != false` 的本地账号
   → 绑定身份（**保留其角色/租户/密码**）；若该邮箱已被**别的** sub 占用 → 拒绝（identity_conflict）。
3. **自动建号**（`SSO_AUTO_CREATE_USER=true`，默认）：
   - 用户名取 `preferred_username`，否则邮箱前缀，冲突时加 `_` + sub 哈希 4 位后缀（确定性）；
   - 角色 = `SSO_DEFAULT_ROLE`，租户 = `SSO_DEFAULT_TENANT`（不存在则落 default）；
   - SSO 用户密码为随机不可用 hash → 密码登录返回「密码错误」而非崩溃；天然跳过锁定/TOTP。
4. **否则拒绝**（`not_provisioned`）：未开通账号，联系管理员。

安全：`SSO_EMAIL_DOMAIN` 不匹配 → 拒绝自动建号；邮箱被别 sub 占用 → 拒绝（防账号劫持）。

---

## 六、验证与排查

| 症状 | 检查点 |
|------|--------|
| 登录页没有 SSO 按钮 | `GET /api/v1/auth/sso/status` 返回 `{"enabled": false}` → 检查 `SSO_ENABLED`、`SSO_CLIENT_ID`、issuer 是否齐全（缺任一即视为未启用） |
| 点击按钮 404 | `SSO_ENABLED=false` 或配置不完整（start 端点返回 404） |
| IdP 报 redirect_uri 不匹配 | 回调地址与 IdP 登记值不一致；`SSO_REDIRECT_URI` 建议显式填 |
| 回跳后提示「登录已过期」 | 一次性 state/ticket 已被使用或超过 600s 有效期，重新发起即可 |
| 自动建号失败 / 账号未开通 | `SSO_AUTO_CREATE_USER=false`；或邮箱不在 `SSO_EMAIL_DOMAIN` 白名单 |
| 验签失败 | 确认 IdP 的 JWKS 可访问、client_id/issuer 正确 |

服务端日志会打 `SSO 流程启动 / SSO 登录成功 / SSO callback 失败(code=...)` 辅助定位；
`code` 会原样带进前端 `?sso_error=`，前端已有中文提示映射。

**联调提醒**：本地 localhost 通常无法完成 IdP 回调（IdP 要求回调地址公网可达），
真实联调需部署到有域名的环境。协议逻辑（验签拒绝分支 / ticket 单次兑换 / 飞书信封解析 /
供给规则）已由 `tests/test_sso_oidc.py` 33 个用例覆盖。

---

## 附：全部 SSO 配置项

| 环境变量 | 默认 | 说明 |
|----------|------|------|
| `SSO_ENABLED` | `false` | 总开关 |
| `SSO_PROVIDER` | `generic` | `generic` / `feishu` / `lark` |
| `SSO_OIDC_ISSUER` | `""` | generic 模式必填；feishu/lark 忽略 |
| `SSO_CLIENT_ID` | `""` | 必填 |
| `SSO_CLIENT_SECRET` | `""` | 必填（敏感字段，打码/超管专属） |
| `SSO_REDIRECT_URI` | `""` | 空 = 按访问地址自动推导 |
| `SSO_SCOPE` | `openid profile email` | generic 模式的授权 scope |
| `SSO_AUTO_CREATE_USER` | `true` | 首登自动建号 |
| `SSO_DEFAULT_ROLE` | `viewer` | 自动建号角色 |
| `SSO_DEFAULT_TENANT` | `default` | 自动建号租户 |
| `SSO_EMAIL_DOMAIN` | `""` | 邮箱域白名单（可选） |
| `SSO_LABEL` | `企业 SSO` | 登录页按钮文案 |
