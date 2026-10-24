# 版本存档 · v0.26

> 2026-10-24 由 1 份逐版本发布记录合并（按版本号顺排，正文逐字保留，标题降一级）。
> 阶段性的叙述版见上级目录 `docs/versions/0X-*.md`。


---

<!-- ⬇️ 原 docs/versions/archive/v0.26.0.md -->

## v0.26.0

发布日期：2026-08-15

本版本主线：**登录安全体系（邮箱密码重置 + 锁定阈值）、多租户业务库隔离、看板加载优化、Docker 一键部署、SMTP 邮件增强**。同时收尾 v0.25.9 遗留的全部 4 项安全债务（租户隔离 / 超管首登改密 / SET 作用域 / 硬编码凭证）。

### 登录安全与账号体系

#### 邮箱密码重置（忘记密码）

- 登录页新增「通过绑定邮箱重置密码」入口：账号被锁定（密码错满 `MAX_LOGIN_ATTEMPTS` 次）后入口出现。
- 流程：输入用户名 → 校验账号存在、非 admin、处于锁定态、已绑定邮箱 → 生成随机新密码（12 位强密码）**先发邮件、发送成功后才落库**（避免"改密但邮件没发出"把人锁死）→ 用新密码登录后强制首登改密。
- 安全约束：10 分钟冷却防连发骚扰；管理员账号不锁定也不走邮箱自助重置；账号未锁定返回"无需重置"。
- 失败时**暴露 SMTP 真实错误**（区分"缺 SMTP_HOST / 缺 SMTP_USERNAME / 认证失败 / 网络异常"），前端登录页成功提示用 SVG 对勾图标。

#### 登录锁定与账号加固

- 登录失败阈值 `MAX_LOGIN_ATTEMPTS` 默认 5 → **10 次**，锁定时长 `LOGIN_LOCKOUT_MINUTES` 15 分钟；admin / super_admin 不锁定。
- 登录成功直接跳主页，移除默认口令强制改密跳转（管理员首登仍强制改密）。
- admin 默认口令不再从 `--help` 泄漏；存量 admin 账号强制首登改密。
- 删除用户后其 JWT 立即失效（token_version 校验前先判用户存在）。
- test 种子账号强制首登改密（`must_change_password`）。
- 新建用户表单新增可选邮箱字段（重置密码的绑定邮箱来源）。

### 邮件系统（SMTP）

- **SMTP 配置三级回退**：设置页「定时邮件推送」填写的配置 > `.env` 环境变量（`SMTP_HOST/SMTP_PORT/SMTP_USERNAME/SMTP_PASSWORD/SMTP_FROM_ADDR`）> 禁用。定时日报 / 测试邮件 / 邀请 / 密码重置全部走此链路，设置页未配置时也能发信。
- 发件人规则：设置页 `smtp_user` > `SMTP_FROM_ADDR` > `SMTP_USERNAME`。
- 邮件配置接口 / 审计日志加 admin 门控；SMTP 密码 XOR 混淆脱敏；配置键白名单防任意字段注入。

### 看板加载优化

- **结果缓存三级**：会话缓存 → localStorage（TTL 600s，SQL 变更即失效）→ 后端 `board_card_results` 表（批量 `GET /boards/{bid}/results` 一次取回，`alembic` 迁移新增）→ 兜底直查。
- **静态资源长期缓存**：`.js/.css` 带 `?v=` 版本号 → `public, max-age=31536000, immutable`；`.html` 保持 no-store；echarts/vue 约 2MB 库不再每次导航重下。
- **加载进度遮罩**：打开看板显示 spinner + 已加载 i/N + 已用秒数；每卡独立 loading 态（`.chart-loading` 叠加层）。
- 卡片 SQL 改为 2 并发池（`_runPool`）执行，不再 `Promise.all` 打满 2 核；刷新按钮 `force=true` 绕过全部缓存。

### 多租户

- **业务库租户级隔离**：`database_url` 按租户解析（`TENANTS` 映射 / 默认 `DATABASE_URL`），查询引擎全链路接线，不同租户读不同业务库。

### 安全加固

- `/execute` 增加角色门控；`SET` 语句白名单加作用域限制（拦截 `SET GLOBAL` 等穿透）。
- DML 审批 `submit / pending / notifications` 接口加角色门控。
- `preview_dml` SQL 注入修复（AST 重写）+ analyst 门控。
- `require_permission` 门控接通到未授权端点。
- 后台配置 / 租户 DB 密码脱敏（`db_pass`、test-db URL、`database_url`）；提取模型测试日志不再明文输出 `authorization` 等敏感字段。
- SQLExecutor 方言映射 `postgresql→postgres` / `mssql→tsql`。
- 限流 / token 续签 / 脱敏 / 竞态等中低危加固一批。

### 用户中心 UI

- 角色图标 SVG 化 + 自定义角色下拉 + 全页 emoji 统一；角色图标按角色配色 + 悬停气泡解释角色区别；角色文字随图标配色。
- 修复 Vue3 下角色修改不生效。
- 用户操作列三按钮统一尺寸样式（解锁/改密/移除），仅颜色区分；移除改**二次点击确认**（首击填充红色，再次点击才删除，移出悬停自动撤销）——修复点击无反应（改密按钮消失导致布局左移触发 mouseleave 的竞态）。

### 部署与运维

- **Docker 一键部署**（内置 MySQL 容器 + 健康检查串联）+ 依赖锁定 + 业务库迁移脚本。
- Dockerfile 依赖层先行（改代码不重装 torch）；强制 CPU-only torch（避免拉取几 GB CUDA 依赖）。
- 内存调优：octoever 512M → 1G → 1.5G；OCR dpi 150 → 100 防扫描件 OOM。
- Docker 镜像补装 OpenCV 系统库（修复 RapidOCR 初始化失败）。
- 锁定 `posthog==3.0.1`，消除 chromadb 遥测 TypeError 刷屏。
- 新增 `backup_data.sh` 备份脚本 + 部署文档补备份章节。
- **HTTPS 部署**：Nginx 完整 HTTPS 版（80→443 跳转）、邀请链接改动态 Origin、uvicorn 开启 proxy-headers、http2 并入 listen 一行兼容旧版 Nginx。
- reranker 健康检查窗口放宽 + 文档补 data 目录写权限步骤。
- 头像上传超长修复：avatar 列改 `LONGTEXT` + 前端压缩。
- 停止跟踪运行时标记文件 `.chain_migration_done`；迁移前置检查（目录无旧数据直接跳过）。
- 文档区分 `create_all` 与 `alembic` 两种 schema 管理模式，避免误跑 alembic 撞已存在表。
- config 去硬编码凭证；`data/logs/` 加入 `.gitignore`；日志停止跟踪。

### 杂项

- favicon 统一为红色 octopus 形象（16/32 双尺寸）。
- 侧边栏标题统一中文（对话/表结构），emoji 图标改 SVG。
- 告警渠道测试后把结果写回记录并刷新列表；前端卡片状态灯随 connected 变化。
- 智能提取模型测试连接 + 告警渠道测试；模型弹窗测试连接统一用表单参数（编辑已有模型不再测旧配置）。
- 保存配置不再把密钥/API Key 热更新成 `'***'`。
- `dify_inputs` 解析规范化，兼容前端数组形式（修复"list object has no attribute 'items'"）。

### v0.25.9 遗留收尾

- ✅ 数据层零租户隔离 → 业务库租户级隔离（见多租户节）
- ✅ 默认超管未强制首登改密 → admin 存量强制改密
- ✅ `SET` 语句白名单无作用域限制 → 作用域 + 变量白名单
- ✅ 硬编码 MySQL 密码 / API key → config 去硬编码凭证 + `.gitignore`（git 历史中的凭证仍建议 `git filter-repo` 清理 + 轮换）
