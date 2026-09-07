# OctoEver 功能模块全览

> ⚠️ **时效性说明（2026-09-07，当前主线 v0.41.x）**：本文覆盖范围仅 **NL2SQL 主工作台 + 业务看板**（即 v0.24.10 时代），**不含**爬虫采集前台（`/crawl`，[frontend-crawl/](../frontend-crawl/)）、智能提取前台（`/extraction`，[frontend-extraction/](../frontend-extraction/)）、资源大盘、审批管理等独立板块。全平台板块地图见 [onboarding.md](onboarding.md)。
>
> 下文「页面入口 5 个」实为主工作台侧页面；平台整体页面另有 `/crawl`、`/extraction`、`/user`、`/spaces` 等（见 [architecture.md](architecture.md) §2）。

**原版本标记：** v0.24.10 | 最后更新 2026-08-30（覆盖面已滞后，见上）

---

## 页面入口（5 个，主工作台/NL2SQL 侧）

| 页面 | 说明 |
|---|---|
| `index.html` | 主工作台，NL→SQL 查询 + 对话 + Schema 浏览 |
| `login.html` | JWT 登录认证 |
| `dashboard.html` | 监控大盘，查询量/缓存命中率/错误率/趋势图 |
| `board.html` | 业务看板(业务前门):策展内容(owner/可见范围/发布状态)+ 卡片拖拽 + ECharts;viewer 登录落地此页 |
| `share.html` | 匿名查看分享的查询结果 |

---

## 主工作台核心组件（30 个）

### 布局结构

| 组件 | 说明 |
|---|---|
| `status-bar` | 顶部状态栏：品牌、DB/LLM/Cache/Embed 健康灯、看板入口、主题切换、退出 |
| `left-nav-bar` | 最左侧图标导航：设置、快捷键、用户管理、布局配置 |
| `schema-panel` | 左侧面板：对话列表 + Schema 表树（搜索/展开列/FK）+ 拖拽分割线 |
| `history-panel` | 右侧面板：查询历史、收藏夹（分组管理）、标注列表 |
| `query-controls` | 查询控制栏：执行开关、方言选择、行数限制、解释/脱敏开关、模板选择 |
| `welcome-view` | 欢迎页：动态示例查询 chips |

### 聊天消息

| 组件 | 说明 |
|---|---|
| `msg-question` | 用户问题气泡，双击编辑、收藏 |
| `msg-loading` | AI 加载动画，显示当前阶段 |
| `msg-error` | 错误提示框 |
| `msg-chat` | 闲聊回复展示 |
| `result-card` | 查询结果卡片：SQL 代码 + 表格/洞察/图表 Tab 切换 |
| `sql-block` | SQL 代码块，CodeMirror 语法高亮 |
| `result-table` | 数据表格：排序/筛选/分页/CSV/Excel 导出 |
| `chart-view` | ECharts 图表：柱状/折线/饼图/漏斗/散点/仪表盘 |
| `insight-card` | 数据洞察：文字模式 / 卡片模式（JSON→4色卡片）+ 追问推荐 |

### 弹窗系统（15 个）

| 弹窗 | 说明 |
|---|---|
| `settings-modal` | 系统配置：LLM（Provider/Key/BaseURL/模型）、数据库连接、Embedding、缓存 |
| `tpl-modal` | Prompt 模板编辑器：System/User Prompt + 变量插入 + 内置保护 |
| `insight-tpl-modal` | 洞察模板：JSON 开关 + 自定义卡片模板 + 静默保存 |
| `semantic-modal` | 语义层：术语/指标/表关联 CRUD + 分组管理 + 6 行业预设导入 |
| `layout-config-modal` | 前端布局配置：文字输出 / 卡片输出格式切换 |
| `mask-config-modal` | 数据脱敏：自动检测（手机/身份证/邮箱/银行卡/姓名/地址）+ 手动规则 |
| `email-schedule-modal` | 定时邮件推送：SMTP 配置 + 测试发送 + 465 SSL 支持 |
| `user-manage-modal` | 用户管理：创建/删除用户（仅 admin） |
| `audit-log-modal` | 审计日志：按操作类型查看登录/查询/配置/用户操作记录 |
| `share-list-modal` | 分享链接：创建/查看分享的查询结果 |
| `shortcuts-modal` | 快捷键帮助：Ctrl+Enter/K/B/H |
| `profile-modal` | 修改密码 |
| `param-templates` | 查询参数模板：保存常用查询模板 |
| `er-modal` | ER 关系图谱：ECharts 力导向图展示表关联 |
| `toast-container` | 底部 Toast 通知：成功/失败消息 |

---

## 后台功能

### LLM 管线

| 功能 | 文件 | 说明 |
|---|---|---|
| NL→SQL 8 步管线 | `api/routes.py` | 语义解析→Schema检索→FewShot→缓存→LLM生成→校验修复→执行→洞察 |
| SSE 流式查询 | `api/routes.py` | 实时推送每步进度事件 |
| SQL 安全执行 | `db/executor.py` | sqlglot AST 校验 + 只读约束 + 超时 + 行数限制 |
| SQL 格式化 | `validator/sql_validator.py` | sqlglot 美化输出 |
| 意图分类 | `api/routes.py` | 闲聊识别，走 LLM 对话模式 |

### 缓存 & 检索

| 功能 | 说明 |
|---|---|
| 三层语义缓存 | L1 精确匹配 / L2 变量替换 / L3 LLM 填充 |
| Schema 向量检索 | ChromaDB 嵌入 → Top-K 表结构 |
| Few-shot 检索 | 相似问题-SQL 示例对匹配 |

### 数据管理

| 功能 | 说明 |
|---|---|
| 查询历史 | 最近 500 条，搜索/收藏/重新查询 |
| 多轮对话 | 上下文指代理解，最多 100 轮/对话（可配置），LLM 感知最近 5 轮 |
| 收藏夹 | 分组管理，跨对话复用 |
| 标注平台 | 人工标注 SQL，导出训练数据 |
| 导出 | CSV / Excel / HTML 报告 |

### 安全 & 运维

| 功能 | 说明 |
|---|---|
| JWT 多租户 | HS256 签名，24h 过期，tenant 目录隔离 |
| 速率限制 | 滑动窗口 IP 限流 |
| 密码强度 | 8 位 + 含字母数字 |
| 数据脱敏 | 手机/身份证/邮箱/银行卡/姓名/地址 自动检测 + 打码 |
| 审计日志 | 登录/查询/配置/用户操作记录，500 条环形覆盖 |
| 备份恢复 | ZIP 打包 data + .env，含 ZipSlip 路径穿越防护 |
| Prometheus | `/metrics` 端点 |

### 配置

| 功能 | 说明 |
|---|---|
| pydantic-settings | `.env` 驱动 + API 热更新 |
| 管理后台 | 配置读写 + DB/LLM 连接测试 |
| JSON 日志 | `LOG_FORMAT=json` 切换结构化输出 |

---

## 前端设计系统

| 功能 | 说明 |
|---|---|
| Dodger Blue 主题 | `#1E90FF` 主色 + 暗色完整适配 |
| CSS Token 体系 | 间距(7级)/字体(8级)/圆角(4级)/阴影(3级) |
| SVG 图标库 | 40+ 自定义图标（品牌/导航/按钮） |
| md2html 渲染 | Markdown→HTML（粗体/标题/列表/代码/引用/换行） |
| 卡片颜色调色板 | 10 色调色板 + 关键词匹配 + 同批次不重复 |
| 响应式 | 1024px / 768px / 720px 三断点适配 |

---

## 键盘快捷键

| 快捷键 | 功能 |
|---|---|
| `Ctrl+Enter` | 执行查询 |
| `Ctrl+K` | 切换暗/亮主题 |
| `Ctrl+B` | 切换左侧 Schema 面板 |
| `Ctrl+H` | 切换右侧面板 |
| `Esc` | 关闭当前弹窗 |
