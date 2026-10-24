# ⚠️ 历史文档归档（已过时 / 已被取代，仅供考古）

> 这里的每一节**都已被现行文档取代**，请勿据此开工或运维。
> 保留它们只为回答「当初为什么长这样」「某个旧报错是怎么解的」。
> 现行文档入口见 [README.md](README.md)。


---

<!-- ⬇️ 合并自 `docs/features.md`（2026-10-24 文档梳理；正文逐字保留，标题降一级） -->

## OctoEver 功能模块全览

> ⚠️ **时效性说明（2026-09-07，当前主线 v0.41.x）**：本文覆盖范围仅 **NL2SQL 主工作台 + 业务看板**（即 v0.24.10 时代），**不含**爬虫采集前台（`/crawl`，[frontend-crawl/](../frontend-crawl/)）、智能提取前台（`/extraction`，[frontend-extraction/](../frontend-extraction/)）、资源大盘、审批管理等独立板块。全平台板块地图见 [onboarding.md](onboarding.md)。
>
> 下文「页面入口 5 个」实为主工作台侧页面；平台整体页面另有 `/crawl`、`/extraction`、`/user`、`/spaces` 等（见 [architecture.md](architecture.md) §2）。

**原版本标记：** v0.24.10 | 最后更新 2026-08-30（覆盖面已滞后，见上）

---

### 页面入口（5 个，主工作台/NL2SQL 侧）

| 页面 | 说明 |
|---|---|
| `index.html` | 主工作台，NL→SQL 查询 + 对话 + Schema 浏览 |
| `login.html` | JWT 登录认证 |
| `dashboard.html` | 监控大盘，查询量/缓存命中率/错误率/趋势图 |
| `board.html` | 业务看板(业务前门):策展内容(owner/可见范围/发布状态)+ 卡片拖拽 + ECharts;viewer 登录落地此页 |
| `share.html` | 匿名查看分享的查询结果 |

---

### 主工作台核心组件（30 个）

#### 布局结构

| 组件 | 说明 |
|---|---|
| `status-bar` | 顶部状态栏：品牌、DB/LLM/Cache/Embed 健康灯、看板入口、主题切换、退出 |
| `left-nav-bar` | 最左侧图标导航：设置、快捷键、用户管理、布局配置 |
| `schema-panel` | 左侧面板：对话列表 + Schema 表树（搜索/展开列/FK）+ 拖拽分割线 |
| `history-panel` | 右侧面板：查询历史、收藏夹（分组管理）、标注列表 |
| `query-controls` | 查询控制栏：执行开关、方言选择、行数限制、解释/脱敏开关、模板选择 |
| `welcome-view` | 欢迎页：动态示例查询 chips |

#### 聊天消息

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

#### 弹窗系统（15 个）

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

### 后台功能

#### LLM 管线

| 功能 | 文件 | 说明 |
|---|---|---|
| NL→SQL 8 步管线 | `api/routes.py` | 语义解析→Schema检索→FewShot→缓存→LLM生成→校验修复→执行→洞察 |
| SSE 流式查询 | `api/routes.py` | 实时推送每步进度事件 |
| SQL 安全执行 | `db/executor.py` | sqlglot AST 校验 + 只读约束 + 超时 + 行数限制 |
| SQL 格式化 | `validator/sql_validator.py` | sqlglot 美化输出 |
| 意图分类 | `api/routes.py` | 闲聊识别，走 LLM 对话模式 |

#### 缓存 & 检索

| 功能 | 说明 |
|---|---|
| 三层语义缓存 | L1 精确匹配 / L2 变量替换 / L3 LLM 填充 |
| Schema 向量检索 | ChromaDB 嵌入 → Top-K 表结构 |
| Few-shot 检索 | 相似问题-SQL 示例对匹配 |

#### 数据管理

| 功能 | 说明 |
|---|---|
| 查询历史 | 最近 500 条，搜索/收藏/重新查询 |
| 多轮对话 | 上下文指代理解，最多 100 轮/对话（可配置），LLM 感知最近 5 轮 |
| 收藏夹 | 分组管理，跨对话复用 |
| 标注平台 | 人工标注 SQL，导出训练数据 |
| 导出 | CSV / Excel / HTML 报告 |

#### 安全 & 运维

| 功能 | 说明 |
|---|---|
| JWT 多租户 | HS256 签名，24h 过期，tenant 目录隔离 |
| 速率限制 | 滑动窗口 IP 限流 |
| 密码强度 | 8 位 + 含字母数字 |
| 数据脱敏 | 手机/身份证/邮箱/银行卡/姓名/地址 自动检测 + 打码 |
| 审计日志 | 登录/查询/配置/用户操作记录，500 条环形覆盖 |
| 备份恢复 | ZIP 打包 data + .env，含 ZipSlip 路径穿越防护 |
| Prometheus | `/metrics` 端点 |

#### 配置

| 功能 | 说明 |
|---|---|
| pydantic-settings | `.env` 驱动 + API 热更新 |
| 管理后台 | 配置读写 + DB/LLM 连接测试 |
| JSON 日志 | `LOG_FORMAT=json` 切换结构化输出 |

---

### 前端设计系统

| 功能 | 说明 |
|---|---|
| Dodger Blue 主题 | `#1E90FF` 主色 + 暗色完整适配 |
| CSS Token 体系 | 间距(7级)/字体(8级)/圆角(4级)/阴影(3级) |
| SVG 图标库 | 40+ 自定义图标（品牌/导航/按钮） |
| md2html 渲染 | Markdown→HTML（粗体/标题/列表/代码/引用/换行） |
| 卡片颜色调色板 | 10 色调色板 + 关键词匹配 + 同批次不重复 |
| 响应式 | 1024px / 768px / 720px 三断点适配 |

---

### 键盘快捷键

| 快捷键 | 功能 |
|---|---|
| `Ctrl+Enter` | 执行查询 |
| `Ctrl+K` | 切换暗/亮主题 |
| `Ctrl+B` | 切换左侧 Schema 面板 |
| `Ctrl+H` | 切换右侧面板 |
| `Esc` | 关闭当前弹窗 |

---

<!-- ⬇️ 合并自 `docs/frontend-architecture.md`（2026-10-24 文档梳理；正文逐字保留，标题降一级） -->

## OctoEver 前端架构文档

> ⚠️ **时效性说明（2026-09-07 代码核实，当前主线 v0.41.x）**：本文基于 **v0.24.10（2026-08-30）** 编写，覆盖面已落后。当前前端是 **三套并存**：
>
> 1. **主工作台（NL2SQL）**：仍是无构建的 CDN 应用，但目录已从文中写的 `src/nl2sql/static/` 迁至 **`src/octoever/static/`**（`index.html`/`dashboard.html`/`board.html`/`user.html`/`spaces.html`/`share.html` 等）。
> 2. **智能提取前台**：`frontend-extraction/`（Vue 3 + Vite）→ 构建产物提交到 `src/octoever/static/extraction-dist/`，页面在 `/extraction`。
> 3. **爬虫采集前台**：`frontend-crawl/`（Vue 3 + Vite + Pinia，零依赖 hash 路由）→ 构建产物提交到 `src/octoever/static/crawl-dist/`，页面在 `/crawl`。**本文完全未覆盖此工程**。
>
> 主工作台持久化也已全部迁往 MySQL 元库（`data/*.json` 仅历史遗留），见 [onboarding.md](onboarding.md) 前端概览。下文 §1 起为旧版主工作台细节，作历史参考。
>
> 🆕 **交互纪律以 [crawler-code-map.md](archive/crawler-code-map.md) 的「toast 纪律」「确认纪律」两段为唯一口径**，别照本文写第二份：全仓**零**原生 `confirm`/`alert`/`prompt`；**删除按钮 = 两击武装**（首击变红 + 文字「确认删除」，二击才删），**非删除类确认直接执行**、把原确认独有的信息就地写进界面。§7 那张表里的 `Modals.vue`「弹窗统一管理」属于**已回退**的统一迁移方案 —— `frontend/`（含 `src/components/Modals.vue`）**源码还在仓里但没接线**：无 `frontend/dist`、`src/` 里零引用、CI 也没有对应 job ⇒ ⛔ 不要照它加应用内确认框。纪律由两条闸门钉住：`frontend-extraction/src/__tests__/no-native-dialogs.test.js`（AST 扫四个根）与 `tests/test_portal_templates_compile.py`（门户 39 个模板串真编 + 全部模板／7 个手写页的表达式里**不许有裸的 `_`/`$` 开头标识符** —— 运行时编译的 `with(_ctx)` 看不见它们，2026-09-27 因此出过一次「✎ 点了打不开」，机理见 `crawler-code-map.md` 的确认纪律）。

**原版本标记：** v0.24.10 | 最后更新 2026-08-30（已滞后，见上）

本文档梳理前端完整的文件结构、模块映射、组件树、数据流和设计决策。

---

### 1. 文件全貌

```
src/nl2sql/static/
├── index.html                  ← 主工作台（SPA 入口）
├── login.html                  ← 登录页
├── dashboard.html              ← 监控大盘
├── board.html                  ← 业务看板
├── share.html                  ← 分享结果查看
│
├── img/                        ← 品牌资源 (OctoEver Logo + 欢迎视频)
│
├── js/
│   ├── app.js                  ← 主应用，15 个组件内联定义 (~1419行)
│   ├── icons.js                ← SVG 图标库，40+ 自定义图标 (~49行)
│   └── stores/
│       ├── app-store.js        ← 全局状态 (~85行)
│       ├── query-store.js      ← 查询核心状态 (~1028行)
│       ├── query-history.js    ← 历史列表状态 (~104行)
│       └── query-schema.js     ← Schema 面板状态 (~35行)
│
├── css/
│   └── app.css                 ← 设计系统，CSS 变量 + 亮暗主题 (~574行)
│
└── js/lib/
    ├── vue/                    ← Vue 3 CDN (vue.global.prod.js)
    ├── echarts/                ← ECharts 5 (图表 CDN)
    └── codemirror/             ← CodeMirror (SQL 编辑器)
```

> 重构源码（14 个 Vue SFC 组件）位于 `frontend/src/components/`，详见 [第 7 节](#7-组件化重构源码)。

---

### 2. 页面总览

#### 2.1 index.html — 主工作台

**入口**：`GET /`

**功能**：
- NL → SQL 查询：输入自然语言 → 8 步管线 → 结果展示
- Schema 浏览：左侧面板展示数据库表结构，支持搜索/展开列/FK 查看
- 多轮对话：右侧面板管理对话会话，上下文指代理解
- 查询历史：右侧面板历史记录，支持搜索/收藏/重新查询
- 收藏管理：右侧面板收藏夹，支持分组
- Prompt 模板编辑：弹窗编辑 System/User Prompt
- 语义层配置：弹窗管理业务术语/指标/表关联
- 洞察模板：弹窗编辑结果洞察和追问 Prompt
- 系统设置：弹窗配置 LLM/数据库/Embedding/缓存（仅 admin）
- 数据脱敏：弹窗配置脱敏规则
- 邮件推送：弹窗配置定时邮件报告
- 用户管理：弹窗管理用户（仅 admin）
- 审计日志：弹窗查看操作日志
- 备份恢复：下载/上传 ZIP 备份

**技术栈**：Vue 3 CDN + CodeMirror + 全组件内联

#### 2.2 login.html — 登录页

**入口**：`GET /login`

**功能**：用户名 + 密码 → JWT Token → 跳转首页

**技术栈**：Vue 3 CDN，~65 行独立脚本

#### 2.3 dashboard.html — 监控大盘

**入口**：`GET /dashboard`

**功能**：
- 核心指标卡片（今日查询量、缓存命中率、错误率）
- 30 天查询量趋势图（ECharts 折线图）
- 热门表 Top N（ECharts 柱状图）
- 方言分布（ECharts 饼图）
- 标注数据统计

**技术栈**：Vue 3 CDN + ECharts，~200 行独立脚本

#### 2.4 board.html — 业务看板

**入口**：`GET /board`

**功能**：
- 多看板管理（创建/删除/切换）
- 卡片拖拽排序
- 卡片内容：问题 + SQL + ECharts 图表
- 图表类型：柱状/折线/饼图

**技术栈**：Vue 3 CDN + ECharts + SortableJS，~200 行独立脚本

#### 2.5 share.html — 分享查看

**入口**：`GET /share?id=xxx`

**功能**：展示分享的查询结果（表格 + 洞察），无需登录

**技术栈**：Vue 3 CDN，~74 行独立脚本

---

### 3. 主工作台组件树

```
index.html
└── app.js (createApp)
    ├── left-nav-bar           ← 左侧导航栏
    │   ├── 左侧面板开关
    │   ├── 右侧面板 / Tab 切换
    │   ├── Prompt 模板弹窗触发
    │   ├── 语义层弹窗触发
    │   ├── 洞察模板弹窗触发
    │   ├── 看板/监控跳转
    │   ├── 主题切换
    │   ├── 快捷键帮助
    │   └── 系统设置 (admin only)
    │
    ├── status-bar             ← 底部状态栏
    │   ├── DB 连接状态灯
    │   ├── Cache 状态灯
    │   ├── LLM 配置状态灯
    │   ├── 用户信息
    │   └── 退出登录
    │
    ├── schema-panel           ← 左侧表结构面板
    │   ├── 搜索框
    │   ├── 表名列表 (可展开)
    │   ├── 列名 + 类型
    │   ├── 外键展示
    │   └── ER 图弹窗触发
    │
    ├── 聊天区 (inline)
    │   ├── welcome-view       ← 欢迎页 + 示例查询
    │   ├── msg-question       ← 用户问题气泡 (可双击编辑)
    │   ├── msg-loading        ← 加载中动画
    │   ├── msg-error          ← 错误提示
    │   ├── msg-chat           ← 闲聊回复
    │   ├── result-card        ← 查询结果卡片
    │   │   ├── sql-block      ← SQL 代码块 + CodeMirror
    │   │   ├── insight-card   ← 洞察文本 + 追问推荐
    │   │   └── result-table   ← 结果表格 (排序/筛选/分页)
    │   └── query-controls     ← 查询控制栏
    │       ├── 执行开关
    │       ├── 方言选择
    │       ├── 最大行数
    │       ├── 解释开关
    │       ├── 脱敏开关
    │       ├── Prompt 模板选择
    │       ├── 洞察模板选择
    │       └── 清屏按钮
    │
    ├── 右侧面板 (inline)
    │   ├── 历史 Tab
    │   │   ├── 搜索框
    │   │   ├── 历史列表 (含收藏星标)
    │   │   └── 清空按钮
    │   └── 收藏 Tab
    │       ├── 分组筛选
    │       ├── 收藏列表
    │       └── 分组管理
    │
    └── 弹窗组 (v-if 控制)
        ├── settings-modal     ← 系统配置 (LLM/DB/高级)
        ├── semantic-modal     ← 语义层编辑器
        ├── tpl-modal          ← Prompt 模板编辑器
        ├── insight-tpl-modal  ← 洞察模板编辑器
        ├── param-modal        ← 查询参数模板
        ├── profile-modal      ← 用户资料
        ├── shortcuts-modal    ← 快捷键帮助
        ├── er-modal           ← ER 关系图谱
        └── mask-config/email-schedule/... 子弹窗
```

---

### 4. 数据流

```
                    ┌─────────────┐
                    │  app-store  │  ← 全局状态: 认证/主题/健康/UI开关/权限
                    └──────┬──────┘
                           │ reactive()
                    ┌──────┴──────┐
                    │ query-store │  ← 查询状态: 问题/对话/Schema/历史/收藏/模板
                    └──────┬──────┘
                           │
        ┌──────────────────┼──────────────────┐
        ▼                  ▼                  ▼
   LeftNav             ChatArea           RightPanel
   (开关控制)          (主交互)           (历史/收藏)
        │                  │                  │
        ▼                  ▼                  ▼
   App.settingsOpen   Q.question       Q.history[]
   App.semanticOpen   Q.doQuery()      Q.favorites[]
   ...                ...              ...
```

**状态管理方案**：Vue 3 `reactive()`，非 Pinia/Vuex。4 个 store 挂 `window` 全局可用（app-store / query-store / query-history / query-schema）。

**持久化**：
| 数据 | 存储位置 |
|---|---|
| Token / 用户 / 主题 | `localStorage` |
| 查询历史 | 后端 `data/default/history.json` |
| 对话 | 后端 `data/default/conversations.json` |
| 语义层 | 后端 `data/default/semantic.json` |
| Prompt 模板 | 后端 `data/default/prompts.json` |
| 收藏 | 后端 `data/default/favorites.json` |
| 看板 | 后端 `data/default/boards.json` |

**API 通信**：
```
fetch() → JWT 拦截器 (自动附 Bearer Token)
        → 后端 /api/v1/*
        → 401 自动跳转 /login
```

---

### 5. CSS 设计系统

#### 5.1 CSS 变量

```css
:root, [data-theme="light"] {
  --bg: #f8fafc;
  --surface: #ffffff;
  --text: #1e293b;
  --text-muted: #64748b;
  --text-dim: #94a3b8;
  --border: #e2e8f0;
  --primary: #4f46e5;
  --primary-light: #eef2ff;
  --success: #16a34a;
  --warning: #d97706;
  --danger: #dc2626;
  --mono: "SF Mono", "Monaco", "Menlo", monospace;
  --transition: 0.15s ease;
}

[data-theme="dark"] {
  --bg: #0f172a;
  --surface: #1e293b;
  --text: #e2e8f0;
  /* ... */
}
```

#### 5.2 工具类（部分）

```css
.text-muted { color: var(--text-muted); }
.flex { display: flex; }
.flex-1 { flex: 1; }
.gap-sm { gap: 6px; }
.mt-sm { margin-top: 6px; }
.text-sm { font-size: 10px; color: var(--text-muted); }
.input-base { width: 100%; padding: 7px 10px; border: 1px solid var(--border); ... }
.input-sm { width: 100%; padding: 5px; border: 1px solid var(--border); ... }
.grid-2-col { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.section-title { font-weight: 600; margin-bottom: 6px; }
```

#### 5.3 常用组件样式

```css
.btn { padding: 6px 14px; border-radius: 6px; cursor: pointer; ... }
.btn-primary { background: var(--primary); color: white; ... }
.btn-ghost { background: transparent; border: 1px solid var(--border); ... }
.btn-sm { font-size: 11px; padding: 4px 10px; }
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.4); ... }
.modal-box { background: var(--surface); border-radius: 12px; ... }
.chat-q { background: var(--primary-light); border-radius: 12px 12px 2px 12px; ... }
.chat-a { max-width: 100%; margin: 8px 0; }
.result-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.spinner { display: inline-block; width: 14px; height: 14px; border: 2px solid ...; animation: spin 0.6s linear infinite; }
.dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; }
.dot.ok { background: var(--success); }
.dot.down { background: var(--danger); }
```

---

### 6. 键盘快捷键

| 快捷键 | 作用 | 作用域 |
|---|---|---|
| `Ctrl + Enter` | 执行查询 | 全局 |
| `Ctrl + K` | 切换暗/亮主题 | 全局 |
| `Ctrl + B` | 切换左侧 Schema 面板 | 全局 |
| `Ctrl + H` | 切换右侧面板 | 全局 |
| `Esc` | 关闭当前弹窗 | 全局 |

---

### 7. 组件化重构源码

> 以下 Vue SFC 组件位于 `frontend/src/components/`，**不参与运行时**。运行仍使用 CDN 模式。
> 构建命令：`cd frontend && npm install && ./node_modules/.bin/vite build`
> 产出：`static/dist/`（gitignore，需手动构建）

| 组件 | 对应的旧实现 | 说明 |
|---|---|---|
| `App.vue` | `index.html` + `app.js` 根实例 | 根布局 |
| `StatusBar.vue` | `app.js:34` `status-bar` | 状态栏 |
| `LeftNav.vue` | `app.js:24` `left-nav-bar` | 导航栏 |
| `SchemaPanel.vue` | `app.js:53` `schema-panel` | 表结构面板 |
| `ChatArea.vue` | `app.js:89-339` | 聊天区 |
| `ResultCard.vue` | `app.js:215` `result-card` | 结果卡片 |
| `RightPanel.vue` | `app.js` 右侧面板 | 历史/收藏 |
| `TplModal.vue` | `app.js:390` `tpl-modal` | Prompt 模板 |
| `InsightTplModal.vue` | `app.js:409` `insight-tpl-modal` | 洞察模板 |
| `SemanticModal.vue` | `app.js:425` `semantic-modal` | 语义层 |
| `SettingsModal.vue` | `app.js:1005` `settings-modal` | 系统配置 |
| `ParamModal.vue` | `app.js:365` `param-modal` | 参数模板 |
| `ShortcutsModal.vue` | `app.js:377` `shortcuts-modal` | 快捷键 |
| `Modals.vue` | 弹窗容器 | 统一管理 |

---

### 8. 待优化项

| 优先级 | 项 | 说明 |
|---|---|---|
| 🟢 | `query-store.js` 拆分 | 1028 行，已拆出 query-history.js (104行) + query-schema.js (35行)，可继续拆 |
| 🟡 | `board.html` JS 外置 | 内联脚本 ~200 行，可抽到独立文件 |
| 🟡 | `dashboard.html` JS 外置 | 同上 |
| 🟢 | CDN → Vite 生产构建 | `frontend/` 源码已就绪，需多页构建配置 |
| 🟢 | ECharts 按需加载 | 当前全量 CDN（~800KB），可按图表类型按需引入 |

---

<!-- ⬇️ 合并自 `docs/query-flow.md`（2026-10-24 文档梳理；正文逐字保留，标题降一级） -->

## OctoEver 查询数据流

> ⚠️ **时效性说明（2026-09-07，当前主线 v0.41.x）**：本文描述早期 CDN 主工作台（`static/js/app.js` 内 `doQuery()`）→ 后端的交互细节，未标注版本、部分函数名/文件已随重构漂移。概念链路仍成立：主工作台 → `POST /api/v1/query/stream`（SSE）→ [api/pipeline.py](../src/octoever/api/pipeline.py) `run_pipeline()`。新手上手入口见 [onboarding.md](onboarding.md)。

### 一、完整链路

```
用户输入
  → 前端 doQuery()
  → POST /api/v1/query/stream (SSE)
  → 后端 _run_query_pipeline()
  → 返回 response (含 history_id)
  → 前端存入 Q.messages[i].data
  → 收藏/历史面板消费
```

---

### 二、前端 doQuery() 流程

#### 消息发送

```
1. 用户输入 "统计本月用户增长"，回车
2. fullQ = _contextTable ? "[表:case_account] 统计本月用户增长" : "统计本月用户增长"
3. addMessage({ type:'q', text:q, id: Date.now()+Math.random() })
    → Q.messages[0] = { type:'q', text:'统计本月用户增长', id: 1719744000.123 }
4. addMessage({ type:'loading', stage:'schema', text:'正在检索相关表...', id: ... })
5. POST /api/v1/query/stream { question: fullQ, dialect, execute, ... }
```

#### SSE 流式接收

```
6. 逐条接收 stage 事件：schema → fewshot → cache → llm → validation → execution → insight
7. 最终收到 stage:'done' 事件 → finalData（包含全部 19 个字段）
8. 移除 loading 消息
9. addMessage({ type:'result', data: finalData, id: ... })
    → Q.messages[1] = { type:'result', data: finalData, id: 1719744000.991 }
```

#### 消息列表最终结构

```
Q.messages = [
  {
    type: 'q',
    text: '统计本月用户增长',
    id: 1719744000.123,       ← 前端临时 msg id（时间戳+随机数）
    index: 0                   ← 在数组中的位置
  },
  {
    type: 'result',
    data: {
      question: "[表:case_account] 统计本月用户增长",
      sql: "SELECT COUNT(*) FROM ...",
      insight: "**核心结论**\n本月新增3421人...",
      followup_questions: ["按日拆分趋势"],
      analysis_type: "trend",
      history_id: "a3b7c2e1f456",  ← 后端持久化 ID
      ...
    },
    id: 1719744000.991          ← 前端临时 msg id
  }
]
```

---

### 三、后端 _run_query_pipeline() 流程

#### 管道步骤

```
Step 1: Schema 检索   → schema_prompt
Step 2: Few-shot 检索 → fewshot_prompt
Step 3: 缓存查询      → 命中则跳过 LLM
Step 4: 对话上下文    → conversation_history
Step 5: LLM 生成 SQL  → gen_result.sql
Step 6: SQL 校验      → validation_errors
Step 7a: SQL 执行     → columns, rows, row_count
Step 7b: 结果解读     → insight, followup_questions, analysis_type
Step 8: 记录历史      → history_id
```

#### Step 8 关键代码

```python
# history/store.py add()
history_entry = _get_history_store().add(
    question=req.question,
    sql=gen_result.sql,
    dialect=req.dialect,
    row_count=row_count if executed else 0,
    from_cache=from_cache,
    insight=_insight_to_text(insight),    # JSON → markdown 转换
    followup_questions=followup_questions,
    analysis_type=analysis_type,
)
history_id = history_entry.id   # uuid.uuid4().hex[:12]
```

#### 返回给前端

```python
return dict(
    question=req.question,
    sql=gen_result.sql,
    explanation=explanation,
    executed=executed,
    columns=columns,
    rows=rows_data,
    row_count=row_count,
    truncated=truncated,
    execution_error=exec_err,
    validation_errors=validation_errors,
    retry_count=retry_count,
    from_cache=from_cache,
    conversation_id=conv_id_out,
    insight=insight,
    followup_questions=followup_questions,
    analysis_type=analysis_type,
    total_elapsed_ms=total_ms,
    history_id=history_id,          ← 前端用此 ID 调历史 API
)
```

---

### 四、两种 ID 的区别

| | 消息 ID (`msg.id`) | 历史 ID (`data.history_id`) |
|---|---|---|
| 谁生成 | 前端 `Date.now() + Math.random()` | 后端 `uuid.uuid4().hex[:12]` |
| 示例值 | `1719744000.123` | `a3b7c2e1f456` |
| 存储位置 | `Q.messages[i].id` | `Q.messages[i].data.history_id` |
| 生命周期 | 页面刷新即消失 | 持久化在 `data/<tenant>/query_history.json` |
| 用途 | Vue `v-for :key` 渲染 | API 定位（收藏标记、删除等） |
| q 消息有吗 | ✅ | ❌ |
| result 消息有吗 | ✅ | ✅ |

---

### 五、收藏/取消收藏流程

#### 三处触发点

| 位置 | 方法 | 如何获取 history_id |
|---|---|---|
| 消息气泡 hover → ☆ | `msg-question.saveFav()` | 从相邻 `Q.messages[index+1].data.history_id` 取 |
| 历史条目右侧 ☆ | `Q.toggleFav(h)` | `h` 是完整历史条目，自带 `h.id` |
| 右侧面板收藏卡片 | `Q.toggleFav(f)` | `f` 是收藏对象，通过 `data._executeSavedFav` 执行 |

#### Q.toggleFav(h) 逻辑

```
h = { id, question, sql, favorite, insight, followup_questions, analysis_type }

if h.favorite == false (添加收藏):
  → POST /api/v1/favorites       { name, question, sql, group, insight, followup_questions, analysis_type }
  → POST /api/v1/history/:id/favorite

if h.favorite == true (取消收藏):
  → 按 question 匹配，DELETE /api/v1/favorites/:fav_id 逐个删除
  → POST /api/v1/history/:id/favorite

finally:
  → loadFavorites()  刷新收藏列表
  → loadHistory()    刷新历史列表
```

#### 消息气泡 saveFav() 特殊处理

```js
// 不从历史 API 查找，直接从 Q.messages 中相邻 result 消息取 history_id
const resultMsg = Q.messages[this.index + 1];
const data = resultMsg?.data;
const h = {
  question: this.text,
  sql: data?.sql,
  id: data?.history_id,           // ← 精确定位
  insight: data?.insight,
  followup_questions: data?.followup_questions,
  analysis_type: data?.analysis_type,
};
await Q.toggleFav(h);
```

---

### 六、HistroyEntry vs Favorite 字段对比

| 字段 | HistoryEntry | Favorite |
|---|---|---|
| id | ✅ uuid(12) | ✅ uuid(12) |
| question | ✅ | ✅ |
| sql | ✅ | ✅ |
| created_at | ✅ | ✅ |
| favorite | ✅ | ❌（历史特有标记位） |
| dialect | ✅ | ❌ |
| row_count | ✅ | ❌ |
| from_cache | ✅ | ❌ |
| insight | ✅ (markdown) | ✅ (markdown) |
| followup_questions | ✅ | ✅ |
| analysis_type | ✅ | ✅ |
| group | ❌ | ✅ "默认" |
| name | ❌ | ✅ 收藏展示名 |

#### 去重逻辑 (FavoritesStore.add)

```python
# 按 (question, sql) 唯一去重
for existing in self._items:
    if existing.question == question and existing.sql == sql:
        # 已存在：补齐 insight 后直接返回
        if insight and not existing.insight:
            existing.insight = insight
            existing.followup_questions = followup_questions or []
            existing.analysis_type = analysis_type or ""
            self._save()
        return existing
# 不存在：新建
```

---

### 七、涉及接口总览

```
GET  /api/v1/history?limit=100          ← 查询历史列表
GET  /api/v1/history/hot?limit=8        ← 热门查询
POST /api/v1/history/:id/favorite       ← 切换收藏标记（改 history.json）
DELETE /api/v1/history/:id              ← 删除单条历史
DELETE /api/v1/history                  ← 清空历史

GET  /api/v1/favorites?group=xxx        ← 获取收藏列表
POST /api/v1/favorites                  ← 新建收藏
PUT  /api/v1/favorites/:id              ← 更新收藏（改名/改分组）
DELETE /api/v1/favorites/:id            ← 删除收藏
POST /api/v1/favorites/groups           ← 新建收藏分组
PUT  /api/v1/favorites/groups/:name     ← 重命名分组
DELETE /api/v1/favorites/groups/:name   ← 删除分组

POST /api/v1/query                      ← 查询（非流式）
POST /api/v1/query/stream               ← 查询（SSE 流式）
POST /api/v1/execute                    ← 直接执行 SQL
```

---

### 八、Insight 存储格式

LLM 返回的 insight 可能是 JSON cards 或 markdown，后端存入历史前通过 `_insight_to_text()` 统一转为 markdown：

```
LLM 返回:
  {"cards":[{"title":"趋势","body":"环比增长12%"},{"title":"结论","body":"..."}]}

存储结果:
  **趋势**
  环比增长12%

  **结论**
  ...
```

前端历史/收藏展开态用 CSS `max-height + overflow-y:auto` 展示，SQL 棕色左边条、Insight 紫色左边条。

---

<!-- ⬇️ 合并自 `docs/resource-requirements.md`（2026-10-24 文档梳理；正文逐字保留，标题降一级） -->

## OctoEver 资源要求

> ⚠️ **本文档已过时，仅作历史参考。** 内容基于 v0.10.4（2026-06-28），其中包名 `nl2sql` 已改为 `octoever`、默认账号已变更、架构已引入 MySQL 元数据库与独立 Reranker 服务。最新部署与资源信息请参考：[deploy.md](deploy.md) 与 [architecture.md](architecture.md)。

> 版本：v0.10.4 | 最后更新：2026-06-28

本文档详尽说明 OctoEver 项目的运行环境要求、资源占用和优化建议。

---

### 1. 硬件要求

#### 最低配置

| 资源 | 要求 | 说明 |
|---|---|---|
| CPU | 2 核 | 1 核可勉强运行，Embedding 编码会明显变慢 |
| 内存 | 1 GB | Python 进程约 200-400MB，需留余量给 OS |
| 磁盘 | 5 GB | 含 Python 依赖（~700MB）+ Embedding 模型（~80MB）+ 运行数据 |
| 网络 | 出站 HTTPS | 调用 LLM API（DeepSeek / OpenAI / Anthropic） |

#### 推荐配置

| 资源 | 要求 | 说明 |
|---|---|---|
| CPU | 4 核 | Embedding 编码可并行，查询响应更快 |
| 内存 | 2 GB | 为 ChromaDB 缓存和并发请求留余量 |
| 磁盘 | 10 GB | 含 HuggingFace 缓存和 ChromaDB 数据增长 |
| 网络 | 低延迟 | LLM 调用延迟直接影响用户体验 |

---

### 2. 磁盘占用明细

#### 2.1 源代码（~3 MB）

```
src/nl2sql/        2.8 MB    Python 源码 + 静态文件
  static/          1.6 MB    JS/CSS/HTML
  api/             0.2 MB    REST API
  其余模块         1.0 MB    DB/LLM/Semantic/Utils...
```

#### 2.2 Python 依赖（~700 MB）

```
torch              441 MB    PyTorch（SentenceTransformer 的运行时）
transformers       104 MB    HuggingFace Transformers
numpy               36 MB    数值计算
sqlalchemy          19 MB    数据库连接
sqlglot              7 MB    SQL 解析器
chromadb             7 MB    向量数据库
sentence-transformers 5 MB  Embedding 封装
pydantic             4 MB    数据校验
fastapi              2 MB    Web 框架
langchain            1 MB    LLM 编排
bcrypt               1 MB    密码哈希
uvicorn            724 KB    ASGI 服务器
httpx              732 KB    HTTP 客户端
其他                ~70 MB   (onnxruntime, tokenizers, scipy, huggingface-hub...)
```

> **说明**：torch 和 transformers 是 SentenceTransformer 的运行时依赖。如果使用 OpenAI Embedding（`embedding_provider=openai`），可以移除这两个包，节省约 550MB。

#### 2.3 Embedding 模型（~80 MB）

```
~/.cache/huggingface/hub/
  models--BAAI--bge-small-zh-v1.5/
    model.safetensors      ~45 MB    模型权重
    tokenizer.json          ~1 MB    分词器
    其他文件                ~34 MB    配置/词表/onnx
```

首次启动时自动从 HuggingFace 下载。设置 `HF_HUB_OFFLINE=1` 可使用本地缓存，避免重复下载。

#### 2.4 运行时数据（初始 ~5 MB，持续增长）

```
data/
  chroma/            4.8 MB    ChromaDB 向量索引（SQLite + 段文件）
  default/           208 KB    JSON 配置（语义层、用户、历史等）
```

增长预期：

| 数据 | 增长速度 | 说明 |
|---|---|---|
| chroma/ | 每表 ~50KB | 表结构向量索引，表数量越多越大 |
| default/history.json | 每 1000 条 ~300KB | 最多 500 条 |
| default/annotations.json | 按标注量 | 手动标注的数据积累 |
| default/semantic.json | 每术语 ~1KB | 业务语义层配置 |

#### 2.5 前端构建（可选，~80 MB）

```
frontend/
  node_modules/      78 MB     Vite + Vue 3 + 工具链
  src/               20 KB     14 个 SFC 组件源码
```

仅开发需要。运行时不需要 Node.js。

---

### 3. 运行时内存占用

#### 3.1 Python 进程（~200-400 MB）

```
组件                      内存        说明
──────────────────────────────────────────
SentenceTransformer     ~100-200MB   加载 BAAI/bge-small-zh-v1.5 到内存
  - 模型权重              ~45MB       FP32 原始大小
  - PyTorch 运行时         ~50MB      计算图 + 梯度缓存
  - Tokenizer 缓存         ~10MB      词表 + 特殊 token
──────────────────────────────────────────
ChromaDB               ~50-100MB    嵌入式 SQLite 模式
  - 向量索引缓存           ~30MB      HNSW 图结构
  - SQLite 缓存            ~10MB      WAL 日志 + 页面缓存
  - 段缓存                 ~20MB      集合段文件
──────────────────────────────────────────
FastAPI + Uvicorn       ~30-50MB     ASGI 服务器
SQLAlchemy              ~5-10MB      DB 连接池
LangChain               ~10-20MB     LLM Agent 实例
Python 基础             ~20-30MB     解释器 + 标准库
──────────────────────────────────────────
总计                    ~200-400MB
```

#### 3.2 峰值内存场景

| 场景 | 额外内存 | 说明 |
|---|---|---|
| Schema 索引初始化 | +50MB | 批量向量化表结构 |
| 大结果集返回 | +10-50MB | 取决于 `max_result_rows` |
| 并发请求 | +30MB/请求 | 主要来自 ChromaDB 并发读 |
| LLM 流式响应 | +5MB | SSE 缓冲区 |

**最坏情况**：冷启动 + Schema 索引 + 1 个并发查询 ≈ 500MB。

#### 3.3 浏览器端（< 2 MB）

```
Vue 3 CDN          ~70KB   gzip
CodeMirror          ~50KB   SQL 编辑器
ECharts             ~800KB  图表（按需加载，看板/监控页）
app.js (旧版)       ~40KB   主应用
query-store.js      ~30KB   查询状态
app.css             ~10KB   样式
──────────────────────────
总计 (gzip)         ~1 MB
```

---

### 4. 网络要求

#### 4.1 出站请求

| 目标 | 频率 | 大小 |
|---|---|---|
| LLM API (DeepSeek/OpenAI/Anthropic) | 每查询 1-3 次 | 请求 ~2KB，响应 ~1KB |
| HuggingFace Hub (首次) | 一次性 | 下载 ~80MB Embedding 模型 |
| OpenAI Embedding API (可选) | 每索引/检索 | 请求 ~5KB，响应 ~2KB |

#### 4.2 入站请求

| 来源 | 端口 | 说明 |
|---|---|---|
| 浏览器 | 8000 | 工作台 + API 调用 |
| Prometheus (可选) | 8000 | `/metrics` 端点 |

---

### 5. 优化建议

#### 5.1 降低内存

| 方案 | 节省 | 代价 |
|---|---|---|
| 使用 OpenAI Embedding | ~200MB | 需联网，每次检索调用 API（约 $0.0001/次） |
| ChromaDB 独立部署 | ~50MB | 需 Docker 或独立进程 |
| 减小 Embedding 维度 | ~20-50MB | 检索精度下降 |
| 限制历史/对话条数 | ~10-20MB | 多轮对话上下文减少 |

**推荐**：开发环境用本地 Embedding，生产环境可切换到 OpenAI Embedding 以降低内存压力。

#### 5.2 降低磁盘

| 方案 | 节省 | 代价 |
|---|---|---|
| `pip install --no-cache-dir` | ~500MB | 每次重装需重新下载 |
| 移除 torch + transformers | ~550MB | 必须用 OpenAI Embedding |
| 定期清理 ChromaDB | ~5-50MB | 需重建索引 |

#### 5.3 加速启动

| 方案 | 效果 | 代价 |
|---|---|---|
| `HF_HUB_OFFLINE=1` | 跳过网络检查 | 模型需已下载 |
| 预加载 Embedding 模型 | 首次查询快 3-5s | 启动慢 2-3s（默认已启用） |
| Docker 预构建镜像 | 秒级启动 | 需维护镜像 |

#### 5.4 Docker 资源

```
docker-compose.yml:
  nl2sql:     ~500MB (Python + torch + 模型)
  chromadb:   ~200MB (独立 ChromaDB 服务)
  ────────────────────────────
  总计:       ~700MB
```

Docker 模式下 ChromaDB 独立运行，Python 进程内存降低约 50-100MB。

---

### 6. 环境兼容性

#### 6.1 已验证环境

| OS | Python | Node.js | 状态 |
|---|---|---|---|
| macOS 14 (Apple Silicon) | 3.11 | 18 | ✅ 开发主力 |
| Linux (Docker) | 3.11-slim | — | ✅ 生产 |
| Windows | — | — | ⚠️ 未测试 |

#### 6.2 Python 版本

| 版本 | 状态 |
|---|---|
| 3.11 | ✅ 推荐 |
| 3.12 | ✅ 可用 |
| 3.10 | ⚠️ 部分类型注解不兼容 |
| <3.10 | ❌ 不支持 |

#### 6.3 数据库兼容

| 数据库 | 连接方式 | 状态 |
|---|---|---|
| SQLite | 本地文件 | ✅ 开发默认 |
| MySQL 5.7+ | pymysql | ✅ |
| PostgreSQL 13+ | psycopg2 | ✅ |
| Oracle 19c+ | oracledb | ⚠️ 需额外驱动 |
| MSSQL 2019+ | pyodbc | ⚠️ 需 ODBC 驱动 |

---

### 7. 性能基准

测试环境：macOS 14, Apple M2, 16GB RAM, Python 3.11

| 操作 | 耗时 | 说明 |
|---|---|---|
| 冷启动 | 8-15s | 含 Embedding 模型加载 |
| 热重启 | 2-3s | 模型已缓存 |
| 简单查询 (缓存命中) | 0.5-1s | 跳过 LLM 调用 |
| 简单查询 (LLM SQL 生成) | 2-5s | 含 API 往返 + 校验 |
| 复杂多表查询 | 5-10s | 含 DB 执行 |
| Schema 索引 (10 表) | 1-3s | 向量化 |
| Schema 检索 | 50-200ms | ChromaDB 查询 |
| 健康检查 | 10-50ms | `/api/v1/health` |

---

<!-- ⬇️ 合并自 `docs/deploy-troubleshoot.md`（2026-10-24 文档梳理；正文逐字保留，标题降一级） -->

## OctoEver 部署踩坑全记录

> ⚠️ **本文档已过时，仅作历史参考。** 内容基于 v0.11.12（2026-07-08），其中部分信息已不适用：包名已从 `nl2sql` 改为 `octoever`、默认账号不再是 `admin/admin123`、元数据库已从 JSON 文件迁移到 MySQL（需配置 `META_DATABASE_URL`）、ChromaDB 版本已固定。**请以最新部署指南为准：[deploy.md](deploy.md)。**

> 版本：v0.11.12 | 日期：2026-07-08 | 服务器：Ubuntu 22.04, Docker Compose

本文档记录从零开始在腾讯云服务器上部署 OctoEver 遇到的所有问题及解决方案，按时间顺序排列。

---

### 一、构建阶段：Dockerfile 踩坑（5 个问题）

#### 1.1 pip install . 安装失败被静默吞掉

**现象**：Docker 镜像构建成功，启动容器报 `ModuleNotFoundError: No module named 'octoever'`。

**根因**：Dockerfile 中以下写法有 shell 陷阱：

```dockerfile
RUN pip install torch && \
    pip install . && \              # ← 如果这里失败（返回非0）
    python -c "..." || echo "skip"   # ← shell 左结合: 整个链失败时 || 执行，返回 0，构建继续
```

`cmd1 && cmd2 && cmd3 || echo` 等价于 `((cmd1 && cmd2) && cmd3) || echo`。如果 `cmd2` 失败 → `cmd3` 跳过 → `|| echo` 执行 → 整体返回成功 → 构建通过但 `pip install .` 根本没装上。

**解决**：拆成独立 RUN，失败要让构建报错：

```dockerfile
RUN pip install torch && pip install .
RUN python -c "..." || echo "skip"   # 模型下载单独一行，允许失败
```

**相关 commit**：`d11a0d4`

---

#### 1.2 `--index-url` 覆盖清华源导致依赖下载超时

**现象**：构建到 800 秒 `sympy-6.3MB` 下载超时，速度仅 4.9 kB/s。

**根因**：

```dockerfile
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch && \
    pip install -i https://pypi.tuna.tsinghua.edu.cn/simple .
```

`--index-url` 让 torch 的**所有依赖**（sympy、networkx、fsspec 等）也从 pytorch.org 下载。pytorch.org CDN 在国内极慢（几 kB/s）。

**解决**：清华源为主，pytorch CPU 源为辅：

```dockerfile
RUN pip install \
        -i https://pypi.tuna.tsinghua.edu.cn/simple \
        --extra-index-url https://download.pytorch.org/whl/cpu \
        --trusted-host pypi.tuna.tsinghua.edu.cn \
        --trusted-host download.pytorch.org \
        torch && \
    pip install \
        -i https://pypi.tuna.tsinghua.edu.cn/simple \
        --extra-index-url https://download.pytorch.org/whl/cpu \
        --trusted-host pypi.tuna.tsinghua.edu.cn \
        --trusted-host download.pytorch.org \
        .
```

**相关 commit**：`5fdf739`, `397d42b`

---

#### 1.3 `--extra-index-url` 可能拉 CUDA 版 torch

**现象**：用 `--extra-index-url` 时 pip 可能从清华源选 CUDA 版 torch（2.5GB），而不是 CPU 版（192MB）。

**解决**：确认 Dockerfile 最终用 `-i tsinghua --extra-index-url pytorch-cpu` 的组合。因为清华源有 CUDA torch（版本号带 `+cu121`），pytorch CPU 源有 CPU torch（版本号带 `+cpu`），pip 会按版本号解析。实际上清华源镜像的是标准 pypi（torch 不带 CUDA 后缀），`+cpu` 版本只在 pytorch.org/cpu 有，所以 pip 会正确选择。

---

#### 1.4 python-multipart 放在 dev 依赖导致运行时缺失

**现象**：容器启动失败，FastAPI 报错 `RuntimeError: Form data requires "python-multipart" to be installed`。

**根因**：`pyproject.toml` 中 `python-multipart` 在 `[project.optional-dependencies] dev` 中。`pip install .` 默认不装 dev 依赖。但代码中有 `UploadFile = File(...)` 端点需要这个包。

**解决**：移到主依赖 `dependencies` 中。

```toml
# 主依赖
"python-multipart>=0.0.9",  # UploadFile 文件上传必需
```

**相关 commit**：`7aedb12`

---

#### 1.5 httpx 同样放在 dev 依赖

**现象**：后续排查发现 `httpx` 也在 dev 中，但 `langchain_agent.py` 和 `admin/routes.py` 运行时用到。

**解决**：同样移到主依赖。

```toml
"httpx>=0.27.0",  # LLM 客户端 + admin 调试接口运行时依赖
```

**相关 commit**：`0a12ac5`

---

### 二、启动阶段：docker-compose.yml 踩坑（4 个问题）

#### 2.1 ChromaDB：`chroma run` 命令错误

**现象**：ChromaDB 容器无限重启，日志 `error: unrecognized subcommand 'chroma'`。

**根因**：ChromaDB 镜像的 entrypoint 已经是 `chroma`，但 docker-compose.yml 写了：

```yaml
command: chroma run --path /chroma/chroma --host 0.0.0.0 --port 8000
```

实际执行的是 `chroma chroma run ...`。

**解决**：

```yaml
command: run --path /chroma/chroma --host 0.0.0.0 --port 8000
```

**相关 commit**：`1518031`（同一次修了健康检查）

---

#### 2.2 ChromaDB 健康检查：curl/wget 都不存在

**现象**：ChromaDB 容器状态一直 `unhealthy`，日志 `exec: "curl": executable file not found in $PATH`。

**尝试过程**：
| 方案 | 结果 |
|------|------|
| `curl` | 镜像没有 curl |
| `wget` | 镜像也没有 wget |
| `bash -c "echo >/dev/tcp/localhost/8000"` | ✅ bash 内置 TCP，不需要外部工具 |

**最终方案**：

```yaml
healthcheck:
  test: ["CMD", "bash", "-c", "echo >/dev/tcp/localhost/8000 || exit 1"]
  interval: 10s
  timeout: 5s
  retries: 5
  start_period: 10s
```

**相关 commit**：`1518031`, `8321b22`

---

#### 2.3 docker-compose.yml version 字段废弃警告

**现象**：每次 `docker compose` 命令输出 `WARN: the attribute "version" is obsolete`。

**解决**：删除 `version: "3.8"` 行。

---

#### 2.4 ChromaDB 代码只支持本地模式

**现象**：ChromaDB Server 容器在跑，但 OctoEver 仍用 `PersistentClient` 访问本地文件，报 `Permission denied`。

**根因**：`chroma.py` 中只实现了 `PersistentClient`（本地文件模式），docker-compose.yml 设置的 `CHROMA_SERVER_HOST` 环境变量从未被读取。

**解决**：修改 `chroma.py` 支持双模式：

```python
if settings.chroma_server_host:
    _client = chromadb.HttpClient(host=host, port=port, ...)
else:
    _client = chromadb.PersistentClient(path=target_dir, ...)
```

同时在 `config.py` 添加：

```python
chroma_server_host: str = ""     # 为空则用本地 PersistentClient
chroma_server_port: int = 8000
```

**相关 commit**：`179e76e`

---

### 三、运行时踩坑（4 个问题）

#### 3.1 MySQL 主机名解析失败

**现象**：日志 `Can't connect to MySQL server on 'mysql-test' ([Errno -3] Temporary failure in name resolution)`。

**根因**：`.env` 中 `DATABASE_URL` 主机名写的是 `mysql-test`，这个域名不存在。

**解决**：如果 MySQL 在宿主机上，用 docker0 网桥 IP 替代 `127.0.0.1`（容器内 `127.0.0.1` 指向容器自己）：

```bash
ip addr show docker0 | grep 'inet '
# 172.17.0.1
```

然后 `.env`：

```
DATABASE_URL=mysql+pymysql://root:密码@172.17.0.1:3306/库名
```

> **为什么不用 `127.0.0.1`？** Docker 容器有独立网络栈，容器内的 `127.0.0.1` 是容器自己，不是宿主机。`docker0` 网桥地址（通常是 `172.17.0.1`）才是容器访问宿主机的地址。

---

#### 3.2 HuggingFace 模型下载失败

**现象**：日志 `We couldn't connect to 'https://huggingface.co' to load the files`。

**根因**：Docker 容器无法直接访问 huggingface.co；Dockerfile 中的模型预下载因网络问题失败，被 `|| echo "embedding skip"` 兜底跳过。

**解决**：在宿主机通过国内镜像下载，利用 `./data` 卷挂载共享给容器。

1. 设置环境变量使用国内镜像（docker-compose.yml）：

```yaml
environment:
  - HF_ENDPOINT=https://hf-mirror.com
  - HF_HOME=/app/data/huggingface
```

2. 宿主机下载模型：

```bash
pip3 install sentence-transformers -q
HF_ENDPOINT=https://hf-mirror.com python3 -c "
from sentence_transformers import SentenceTransformer
model = SentenceTransformer('BAAI/bge-small-zh-v1.5', cache_folder='/opt/octoever/data/huggingface')
print('done')
"
```

3. 修正缓存目录层级（sentence-transformers 期望 `hub/` 子目录）：

```bash
mkdir -p /opt/octoever/data/huggingface/hub
mv /opt/octoever/data/huggingface/models--* /opt/octoever/data/huggingface/hub/
```

**相关 commit**：`31b4538`

---

#### 3.3 data 目录权限问题

**现象**：日志 `邮件调度异常: [Errno 13] Permission denied: '/app/data/default'`。

**根因**：容器以 `octoever` 用户运行，但宿主机 `./data` 目录由 root 创建，权限为 `755`。

**解决**：

```bash
chmod -R 777 /opt/octoever/data
```

---

#### 3.4 git stash 冲突

**现象**：服务器上手动改过 `docker-compose.yml` 后 `git pull` 报冲突。

**解决**：

```bash
git stash                    # 暂存本地改动
git pull origin main         # 拉最新代码
git stash pop                # 恢复本地改动，自动合并
# 如有冲突标记，手动删除 <<<<<< ====== >>>>>> 行即可
sed -i '1,4d' docker-compose.yml  # 删除冲突标记
git add docker-compose.yml
```

---

#### 3.5 🔴 功能看不见了 / 接口报 403：**排障第一步先查模块开关**

> 这一节是 2026-09-22 那套「按空间开通模块」能力闸门（见
> [tenant-capability-design.md](archive/tenant-capability-design.md)）上线后的**通用排障第一步**。
> 在怀疑代码、怀疑部署之前，先做这一步 —— 它解释了**大多数**“功能没了”的报告。

**现象**（任一即可）：

- 左侧导航栏某个入口**不见了**；
- 直接敲地址进去，看到的是一张「未开通」的说明页（**不是**白屏、**不是** 404）；
- 某个**接口**返回 403（`detail` 里带模块名）。

**先查这三处，而不是先看日志**：

1. **空间管理**（`/user?tab=spaces`，超级管理员）—— 该空间的模块勾选。
2. **数据库**：`select features from tenants where id = '<租户>'`。
3. **是否刚发布过新模块**（见下方「新模块默认开」）。

##### 🔴 三条最常被搞反的判据

| 判据 | 事实 |
|---|---|
| 「`features` 里**没有** `nl2sql` 这个键 ⇒ 是关的？」 | ❌ **反了。缺键 = 开。** 这是刻意的设计（R7）：升级后新增模块键不能让存量空间**把已有模块丢掉**。所以「没配过」和「配成开」是同一个结果 |
| 「这个空间是超级管理员在用 ⇒ 应该能豁免吧？」 | ❌ **不豁免。** 开通是**按空间**生效的，不因角色而变。超管自己所在空间没开，一样是 403 |
| 「模块关了 ⇒ 所有接口都该 403」 | ❌ **不全是。** 有意放行的有三类：**读**以外的生命周期动作（重试 / 恢复 / 出队）、`GET /tasks/{id}/progress`、以及平台路径（`/api/v1/health`、`/system`、`/docs`）。逐条见设计稿 §6.4 的 D2 例外 |

##### 🔴 新模块默认开（发布时最容易当成 bug 的一条）

`DEFAULT_FEATURES` 由 **`MODULE_TYPES`** 派生 ⇒ **登记一个新模块的那一刻，
所有存量空间就自动开通了它**。

> 🔴 **2026-10-06 收窄**：原本派生自 `RECORD_TYPES`。长期记忆批次给 `RECORD_TYPES`
> 加了 `agent_memory`（**计费口径**）之后，这条"红利"当场变成负债 ——
> 它顺带长出一个**没有任何消费点**的假开关（详见
> [tenant-capability-design.md](archive/tenant-capability-design.md) §4.4 那段引文）。
> ⇒ **登记时要分清是哪一种**：有屏、有用户动作的**业务模块**才进 `MODULE_TYPES`；
> 只是"这笔钱算谁头上"的**辅助性花销**只进 `RECORD_TYPES`。
> ⚠️ 下面这条"存量空间未经同意就获得了"只对**写进 `MODULE_TYPES` 的**成立。

目前体现为：

- **智能调度（agent）**（2026-09-23 上线）—— 一个会调模型、**产生 token 花销**的新入口，
  存量空间**未经同意就获得了**（这是已知且已拍板接受的取舍）。
  取舍的理由与后果写在 [agent-design.md](archive/agent-design.md) §4.1。

⇒ 客户报「账单里多了一项不认识的东西」时，**答案通常不是 bug，而是这一条**。
发布说明里必须点名（写在 [agent-design.md](archive/agent-design.md) §15.1）。
**要关**：空间管理里取消勾选该模块即可，**不用回滚代码**。

##### 🔴 智能调度的**特例**：关掉别的模块，它自己没坏

智能调度是系统里**第一个「模块依赖模块」的模块** —— 它的可用能力按本空间**已开通的模块**
动态装配。所以：

| 现象 | 是不是故障 |
|---|---|
| 关掉「数据问答」⇒ `/agent` 里说「当前空间未开通数据问答，没有可调度的能力」 | ✅ **正常**（页面会明说原因，**不是**每个面板报错） |
| 关掉「数据问答」⇒ `/agent` 仍能对话，但**从不调用任何工具** | ✅ **正常**（退化成普通 LLM 对话） |
| 关掉「智能调度」⇒ 左栏入口消失、`/api/v1/agent/*` 403、直连 `/agent` 见空态页 | ✅ **正常** |
| `/agent` **白屏** | ❌ **故障** —— 多半是 `static/agent-dist/` 的构建产物没入库，或 `middleware/tenant.py` 的 `/agent-dist/` 前缀白名单漏了（js/css 全 401） |

---

### 四、优化：避免反复重建镜像

**问题**：调试期间每次改一行代码都需要 `docker compose build --no-cache`（~10 分钟），极大拖慢效率。

**解决**：源码挂载为 volume + PYTHONPATH，依赖留在镜像里，代码从宿主机实时读取：

```yaml
environment:
  - PYTHONPATH=/app/src
volumes:
  - ./src:/app/src:ro        # 源码挂载（只读）
```

效果：

| 改动类型 | 之前 | 之后 |
|----------|------|------|
| `src/` 代码 | rebuild 10 分钟 | `git pull` + `restart` 2 秒 |
| `pyproject.toml` 依赖 | rebuild 10 分钟 | rebuild 10 分钟（不变） |
| `docker-compose.yml` | `up -d` 5 秒 | `up -d` 5 秒（不变） |

> 只有改依赖或 Dockerfile 时才需要重建镜像。

**相关 commit**：`b05a4a9`

---

### 五、部署步骤速查

#### 首次部署

```bash
# 1. 安装 Docker
curl -fsSL https://get.docker.com | bash
sudo usermod -aG docker $USER
exit  # 重新登录

# 2. 克隆代码
cd /opt && git clone https://github.com/TanKingsley/octoever.git
cd octoever

# 3. 配置 .env
cp .env.example .env
nano .env
# 必填：DATABASE_URL, OPENAI_API_KEY, JWT_SECRET

# 4. 构建 + 启动
chmod -R 777 data/
docker compose build octoever
docker compose up -d

# 5. 下载 Embedding 模型（宿主机）
pip3 install sentence-transformers -q
HF_ENDPOINT=https://hf-mirror.com python3 -c "
from sentence_transformers import SentenceTransformer
SentenceTransformer('BAAI/bge-small-zh-v1.5', cache_folder='/opt/octoever/data/huggingface')
"
mkdir -p data/huggingface/hub
mv data/huggingface/models--* data/huggingface/hub/
docker compose restart octoever
```

#### 日常更新代码

```bash
cd /opt/octoever
git pull origin main
docker compose restart octoever   # 2 秒
```

#### 日常更新依赖

```bash
cd /opt/octoever
git pull origin main
docker compose build octoever      # ~10 分钟，仅 pyproject.toml 变更时需要
docker compose up -d octoever
```

#### 查看日志

```bash
docker compose logs -f octoever        # 实时
docker compose logs octoever --tail 50 # 最近 50 行
```

---

### 六、最终 docker-compose.yml

```yaml
services:
  octoever:
    build: .
    image: octoever:latest
    container_name: octoever
    ports:
      - "8000:8000"
    env_file:
      - .env
    environment:
      - CHROMA_SERVER_HOST=chromadb
      - CHROMA_SERVER_PORT=8000
      - PYTHONPATH=/app/src
      - HF_ENDPOINT=https://hf-mirror.com
      - HF_HOME=/app/data/huggingface
    volumes:
      - ./data:/app/data
      - ./src:/app/src:ro
    restart: unless-stopped
    depends_on:
      chromadb:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-sf", "--max-time", "5", "http://localhost:8000/api/v1/health"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 45s

  chromadb:
    image: chromadb/chroma:latest
    container_name: octoever-chromadb
    command: run --path /chroma/chroma --host 0.0.0.0 --port 8000
    volumes:
      - ./data/chroma_server:/chroma/chroma
    environment:
      - IS_PERSISTENT=TRUE
      - ANONYMIZED_TELEMETRY=FALSE
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "bash", "-c", "echo >/dev/tcp/localhost/8000 || exit 1"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 10s
```

---

### 七、最终 Dockerfile

```dockerfile
FROM python:3.11-slim-bookworm

WORKDIR /app

RUN sed -i 's/deb.debian.org/mirrors.aliyun.com/g' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && apt-get upgrade -y && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*

COPY . .

# 清华源为主，pytorch CPU 为辅
RUN pip install --no-cache-dir --default-timeout=120 --retries 5 \
        -i https://pypi.tuna.tsinghua.edu.cn/simple \
        --extra-index-url https://download.pytorch.org/whl/cpu \
        --trusted-host pypi.tuna.tsinghua.edu.cn \
        --trusted-host download.pytorch.org \
        torch && \
    pip install --no-cache-dir --default-timeout=120 --retries 5 \
        -i https://pypi.tuna.tsinghua.edu.cn/simple \
        --extra-index-url https://download.pytorch.org/whl/cpu \
        --trusted-host pypi.tuna.tsinghua.edu.cn \
        --trusted-host download.pytorch.org \
        .

# 预下载嵌入模型（失败不阻塞构建）
RUN HF_ENDPOINT=https://hf-mirror.com python -c \
    "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-zh-v1.5')" \
    || echo "embedding skip (will download on first run)"

RUN useradd octoever && chown -R octoever:octoever /app
USER octoever

EXPOSE 8000
CMD ["python", "-m", "octoever.main"]
```

---

### 八、Git 工作流：本地 → GitHub → 服务器

#### 8.1 完整同步流程

```
本地 Mac                    GitHub                    服务器 Ubuntu
─────────                  ────────                   ─────────────
git add                     git push                  git pull
git commit    ──────────►   origin/main   ──────────►  /opt/octoever
git push                                         docker compose restart
```

每轮调试的标准操作：

```bash
# === 本地 (Mac) ===
git add <files>
git commit -m "fix: 修复xxx"
git push origin main

# === 服务器 (Ubuntu) ===
cd /opt/octoever
git pull origin main
docker compose restart octoever   # 源码挂载后 2 秒重启
```

#### 8.2 服务器首次克隆

```bash
cd /opt
git clone https://github.com/TanKingsley/octoever.git
cd octoever
```

> 如果是私有仓库，需要先配置 GitHub SSH Key 或 Personal Access Token。

#### 8.3 服务器上 git stash 处理冲突

服务器上 `docker-compose.yml` 曾手动修改过，`git pull` 时冲突：

```bash
# 暂存本地修改 → 拉最新 → 恢复本地修改
git stash
git pull origin main
git stash pop

# 如有冲突标记 <<<<<< ====== >>>>>>，手动删除后再
git add docker-compose.yml
```

#### 8.4 部署期间全部提交记录

以下为 2026-07-06 至 2026-07-08 部署相关的全部 commit，按时间倒序：

| 日期 | Commit | 说明 |
|------|--------|------|
| 07-08 | `55f098d` | docs: 部署踩坑全记录——17个问题及解决方案 |
| 07-07 | `31b4538` | feat: 添加 HF_ENDPOINT 国内镜像 + HF_HOME 缓存持久化 |
| 07-07 | `179e76e` | feat: ChromaDB 支持 Server(HttpClient) 模式 |
| 07-07 | `1518031` | fix: ChromaDB 健康检查改用 bash /dev/tcp |
| 07-07 | `8321b22` | fix: ChromaDB 健康检查 curl → wget（镜像不含 curl） |
| 07-07 | `b05a4a9` | feat: 源码挂载为 volume + PYTHONPATH，免重建 |
| 07-07 | `0a12ac5` | fix: httpx 从 dev 移到主依赖 |
| 07-07 | `7aedb12` | fix: python-multipart 从 dev 移到主依赖 |
| 07-07 | `5fdf739` | fix: pip install 清华源为主 + pytorch CPU 为辅 |
| 07-07 | `397d42b` | fix: pip 增加超时/重试/trusted-host 配置 |
| 07-07 | `d11a0d4` | fix: 拆分 RUN 命令，防止 \|\| echo 掩盖失败 |
| 07-07 | `6493da9` | fix: Dockerfile torch 强制 CPU 源 |
| 07-07 | `697dcfa` | perf: CPU版 torch，减少构建内存和体积 |
| 07-07 | `a86c73e` | refactor: Dockerfile 单阶段 + 国内镜像 |
| 07-07 | `9af73b8` | fix: Dockerfile Stage 2 添加 pyproject.toml |
| 07-07 | `3c2ab46` | fix: Dockerfile 添加 PYTHONPATH=/app/src |
| 07-07 | `27a66f2` | fix: Dockerfile 源码未复制导致 octoever 找不到 |
| 07-06 | `f4de5c1` | docs: 13步手把手部署手册 |
| 07-06 | `fb3e1f1` | feat: CORS可配置 + 速率限制 + 部署文档 |
| 07-06 | `1102c84` | feat: v0.11.12 管线拆分 + 会话优化 + 安全加固 |
| 07-06 | `8bcab2c` | chore: 版本号统一为 0.11.11 |
| 07-06 | `81b3ec9` | refactor: v0.11.11 路由拆分 + QueryStore 模块化 |
| 07-06 | `10b6613` | feat: v0.11.11 操作审计 + 运行时日志 + 布局优化 |

#### 8.5 涉及的代码文件

部署期间修改的核心文件：

| 文件 | 改动次数 | 主要改动 |
|------|----------|----------|
| `Dockerfile` | ~10 次 | 单阶段、清华源、CPU torch、RUN 拆分、超时重试 |
| `docker-compose.yml` | ~5 次 | ChromaDB 命令/健康检查、源码挂载、HF 镜像 |
| `pyproject.toml` | 2 次 | python-multipart + httpx 移到主依赖 |
| `src/octoever/config.py` | 1 次 | 添加 chroma_server_host/port 配置 |
| `src/octoever/chroma.py` | 1 次 | 支持 HttpClient 远程模式 |
| `.env` | 服务器手动 | DATABASE_URL 主机名、CORS_ORIGINS |
| `.env.example` | 1 次 | CORS_ORIGINS 和 JWT 说明 |
| `docs/deploy.md` | 1 次 | 13步部署手册 |
| `docs/legacy-notes.md` | 1 次 | 本文档 |

---

<!-- ⬇️ 合并自 `docs/agent-skill-card-delivery-design.md`（2026-10-24 文档梳理；正文逐字保留，标题降一级） -->

## 技能名片化投递设计稿 —— 内置方案按需展开 · 流程只留顺序

> 🔴🔴 **2026-10-05 当天即被取代 —— ⛔ 不要按本稿开工。**
> 本稿主张「**保留**内置方案与流程，给方案加名片投递」。用户当天改判：
> **方案 + 流程整套拆除，只留上传技能（名片）** ⇒ 见
> `docs/archive/agent-skills-removal-plan.md`。
> **本稿保留作否决记录**：它记下了"为什么不走'给内置方案加名片'这条路"
> —— 内容是代码声明的、`load_skill` 打不到内置、扩它会动准入边界、
> 而真要"内容可编辑"零代码就能做到（搬去上传）。这三条结论**仍然成立**，
> 只是结论指向了"删"而不是"改"。
>
> 2026-10-05。**本稿只产文档，⛔ 不动任何代码。**
> 起因：讨论「流程是不是等于按板块切提示词」时发现，那句话描述的是本仓**没有的第四档**
> （运行期按任务性质路由）。顺着追下去，真正该走的是**名片路线**。
> 承接：`docs/archive/agent-skill-unification-design.md`（一个实体 · 两种驱动模式）·
> `docs/archive/agent-flows-design.md`（流程本体）。
> **本文的落点**：把「上传技能」那套**名片 + 按需展开**的投递方式接到**内置方案**上，
> 并交代**流程**在这条路线下的处置。
>
> ⚠️ 锚点写法：首次出现写全路径，之后写 `模块.py:行号`。行号取自 2026-10-05 的 `HEAD`。

---

### §0 一句话结论

1. **名片路线的真实工作量只有一句话**：把 `load_skill` 从"只认上传"扩成"认本次挂上名片的
   **任意一条**"，再让**内置方案可选**走名片投递。其余都是连带面。
2. **统一注册表早就能取内置技能**（`src/octoever/agent/skills/registry.py:113-125` 的
   `get_skill()`），只是**没有任何调用者拿它做 L2 展开**。
3. **流程不名片化**。缩掉"提供知识"之后它只剩一条腿 —— **平台持有进度**；而这条腿
   唯一无可替代的场景是**会中断的长任务**，本仓的采集（需人审 / 需等待唤醒）正好是。

---

### §1 现状：五条对着代码核过的事实

本文所有判断的地基，逐条可复核。

| # | 事实 | 锚点 |
|---|---|---|
| 1 | 三档投递**拼在同一条** SystemMessage 里：`sys_prompt + tool_catalog + scenario_text + flow_text + skill_card_text + ROUND_NARRATION` | `loop.py:3226-3231` |
| 2 | 🔴 `load_skill` **打不到内置技能** | `tools.py:2230`（`_load_skill`）、`tools.py:2266-2288` |
| 3 | ✅ 但 `get_skill()` 能取内置（先查 `SCENARIOS`、再 `FLOWS`、最后落磁盘） | `registry.py:113-125` |
| 4 | 上传技能的名片段落是**一节**（标题 `## 本空间启用的技能`），每条 = `### 名称（版本）` + 一行描述 + 带 id 的调用提示 | `card.py:116-146` |
| 5 | 🔴 上下文预算的省略判据是"**最老的那条 `ToolMessage`**"，**没有任何工具豁免** | `loop.py:345-352` |

**事实 2 展开**（它决定这活的大小）：`_load_skill` 是一条直线 —— 读 `uploaded_block` →
`uploaded.scan().skills` → `spec = skills[sid]`，准入判据是 `card.mounted_ids(...)`，
也就是**上传技能**的名片清单。内置方案**不在**这条路上，哪怕它已经在 `get_skill()` 里。

---

### §2 目标与非目标

#### 2.1 目标

让**代码里声明的方案**也能以「名片 + 按需展开」投递 ⇒ **"现在在做哪个板块"由模型自己判断**。

> 为什么不让平台判：平台手上只有两样东西 —— **工具名**（那就是流程那套，且单向），
> 或**结果内容**（需要语义判定，正是 `staged.py:554-555` 说"是批 10 的事"的那种）。

做完之后，"内部定义 vs 上传"这个差别**只剩"谁写的、怎么改"**，投递方式归内容。

#### 2.2 非目标

- ⛔ 不给流程做名片化（理由见 §6）
- ⛔ 不做"平台侧按任务性质自动切换"（第四档，要语义判定）
- ⛔ 不动 `MAX_SCENARIO_IDS`（"名片化 ⇒ 可以多装"是**后续**收益）
- ⛔ 不合并挂载路径（`registry.py:16-21` 那条纪律逐字仍然成立）

---

### §3 三个岔路口

| 岔路 | 选项 | 推荐 | 理由 |
|---|---|---|---|
| **谁决定某条方案走名片** | ① 代码里声明（类属性）② 管理员在界面上逐条选 ③ 全部统一 | **①** | 零存储改动、零迁移；②是后续一批；③会失去"规则"能力 |
| **名片段拼在哪** | ① 并进现有 `card.mount_block` ② 新开一段 | **①** | 名片段是**一节**（事实 4）。新开会出现两节，模型分不清该照哪个 `### 标题` 去取 id |
| **配额动不动** | ① 不变 ② 名片化的不计数 | **①** | 保守；放开是独立的一批 |

---

### §4 改哪里

#### 4.1 `skills/prompt.py` —— 加一个投递维度

**① `ScenarioSpec` 加无注解类属性 `delivery`**（照 `drive_mode` 的先例，
`prompt.py:164-165`；⚠️ 那是**类属性**不是 dataclass 字段）：

```python
#: 读取口只有 `delivery_of(spec)`（同 `drive_mode_of` 的纪律，`spec.py:99`），
#: ⛔ 别直接摸这个属性 —— 直摸的后果见那两处注释。
delivery = DELIVERY_INLINE
```

值域**封闭两档**：`inline`（今天的行为，逐字节不变）/ `card`（只挂名片，正文按需展开）。

**② `_validate_registry()`（`prompt.py:353`，import 时跑）加一条**：值域外的值**当场炸** ——
这类错全是静态的，本仓纪律是绝不留到运行期一行 warning（同 `registry._assert_disjoint`）。

**③ `mount_block()`（`prompt.py:477`）分流**：`_resolve()` 之后按 `delivery` 切两批 ——
`inline` 那批**照旧渲染正文**；`card` 那批**不渲染正文**。

⚠️ 它现在返回**一个字符串**，要回吐"哪几条走了名片"，得改成二元组 ——
**先例就在旁边**：`mounted_marks()`（`prompt.py:515`）已经是"段落 + 挂上了哪几条一次取出"
的窄版。⛔ 别新造形状，照它。

**④ `catalog()`（`prompt.py:662`）每条回吐 `delivery`** —— 界面要用（§4.5）。

#### 4.2 `skills/card.py` —— 多接一批条目

`mount_block()`（`card.py:116`）与 `mounted_ids()`（`card.py:148`）加一个入参：
内置那批的 `(id, name, description, version)`，**排在现有上传条目前面**，
渲染格式**逐字一致**（`### 名称（版本）` + `description` + `需要正文时调用 load_skill("id")。`）。

🔴 **⛔ 不要去改它的 `_resolve()`（`card.py:91`）与 `catalog_items()`（`card.py:218`）** ——
它们绑死 `UploadedSkill`。这里加的是"**外面递进来的一批条目**"，
不是"让它认识第二种类型"。`registry.py:16-21` 写着"注入路径刻意保持两条，
⛔ 不给统一的挂载/渲染" —— **尊重它**：加的是参数，不是合并。

#### 4.3 `agent/tools.py::_load_skill` —— 本活的核心

`tools.py:2230` 三处要动：

1. **准入**：`mounted` 从 `card.mounted_ids(...)` 扩成"**本次真挂上名片的全部**"
   （内置 `delivery="card"` 的方案 + 上传）
2. **取正文**：按 id 二分 —— 内置走 `registry.get_skill(sid)` 取 `spec.instruction`；
   上传照旧取 `spec.body`
3. **🔴 四个静默出口要逐条覆盖两边**：现有四档是「读配置炸」/「没启用」/「平台没有这条」/
   「正文是空的」（`tools.py:2270-2294`）。扩来源之后最容易出的错是：
   **内置方案取不到时被说成"平台上没有这条技能"** —— 那是把"读失败"说成"不存在"，
   正是那份 docstring 花了大篇幅挡的事。

顺带：`LOAD_SKILL` 的 `description`（`tools.py:2316-2326`）里几处"上传技能"的字样要跟着松口
（它是**给模型看**的，写窄了模型就不敢对内置方案调它）。

#### 4.4 `loop.py` —— 接线与归因

- `_scenario_mount()`（`loop.py:851`）回吐里带上"走了名片的那几条 id"
- 那段 id 要**并进名片段**（不是留在 `scenario_text` 里）—— 否则 system 里出现一条方案的
  名字，正文却不在任何地方
- `_skill_card_mount()`（`loop.py:1029`）现在**只吃 `tenant_id`**、自己去读配置 ⇒
  它拿不到方案侧的结果，**要加一个入参**把内置那批递进去
- 🔴 **归因列别漏**：`agent_turns.scenario_ids` 是 `scenario_ids + skill_card_ids` 两处合并
  （`loop.py:3210-3225`，含三态取"与"的规则）。名片化的方案**必须选一条路并写清楚**
  （留在 `scenario_marks` 里，或并进 `skill_card_ids`）—— **两条都能通**，选错的表现是
  那一列**静默漏记一条**

#### 4.5 前端（唯一需要的改动，而且是为了**如实**）

- `catalog()` 回吐的 `delivery` 在方案行上渲染一个**角标**：「按需展开」
- 落点：`frontend-agent/src/components/AgentConfigPanel.vue:505` 那批 `promptSkills` 的行
- 🔴 **分组判据不动**：同文件 `:594` 写着"⚠️ 判据是 `source`…⛔ 别按 `drive_mode` 归批" ——
  名片化不改变一条方案归哪一批，只改它行上的角标
- ⛔ 不加新分组、不动配额文案（`maxIds` 那句留原样）

**不做这个角标的话**，管理员会以为勾了就每轮都在 —— 那是**谎报**，比不做还糟。

---

### §5 代价（四条，一条都不能省）

| # | 代价 | 出处 |
|---|---|---|
| 1 | **可能不被取** ⇒ 静默失效，**无红灯** | 名片机制固有 |
| 2 | **取回来可能被裁** —— 省略判据是"最老的那条 `ToolMessage`"，**没有任何工具豁免** | `loop.py:345-352` |
| 3 | **每次展开吃掉一轮** `max_iters` | 默认 8 轮 |
| 4 | **规则类内容不该走这条路**（不知道的规则，就不会去查） | — |

⇒ **正确用法是给"手册型"方案用；"规则型"留 `inline`。**
这句话必须写进 `delivery` 那个类属性的注释里 —— 否则半年后会有人给一条
"金额单位一律用万元"的方案挂上 `card`。

---

### §6 流程的处置

#### 6.1 先立一条分工

> **技能层管「知道什么」，流程层管「先做什么、什么时候停」。**

三档投递包办了"模型知道什么"之后，流程**不该再承担"提供知识"** ——
那会和技能层造出**第二份知识源**，改一次口径要发一次版，而且可能与方案里的口径
**打架且无红灯**。

#### 6.2 于是流程每一步应当越写越短

现在 `data_qa_steps` 每步正文是 3～5 行的**知识**（"先 `schema_describe` 拿列名，
⛔ 不要凭空猜"）—— 那种句子正是**技能层的内容**。

改成：步子只说 **"现在做哪件事 + 判据是什么"**，真知识交给那个模块的卡。
（本仓已有单步正文上限 `MAX_STEP_CHARS = 400`，`staged.py:99`。）

⚠️ **但步骤本身的正文不要也做成名片** —— 那会让每一步多一次往返，而"平台推送"的意义
恰恰在于**不用模型去取**。步骤正文留 inline，只是**写短**。

#### 6.3 缩完之后只剩一条腿

| 原来的三条腿 | 缩完之后 |
|---|---|
| ① 进度在上下文之外 | ✅ **留下** —— 名片是无状态的，"模型忘了自己走到第几步"没有东西能兜 |
| ② 失败判定不看模型自述 | 大部分被技能层覆盖（粒度本来就只有二值，`staged.py:554-555`） |
| ③ 分次投递 | 大部分被名片路线覆盖 |

⇒ **流程剩下的就是"平台持有进度"。** 它值不值得一整套机制（模块 + 快照键 + 每轮驱动点 +
UI + 检查链），取决于一个问题：**你有没有真的会中断的长任务？**

#### 6.4 本仓恰好有，而且是现成的

采集工具 `crawl_run` 是 `needs_approval=True` 且会挂起等唤醒的（第六态 `waiting_event`）。
⇒ 一条 **「采集 → 分析 → 出报告」** 的流程，**中途必然断一次**。这时候：

- 模型的上下文被中断切碎，还可能被批 9 的预算裁过
- 而 `flow["step"]` 在快照里，恢复时接得回来（`loop.py:3167`）
- 用户还能在 TracePanel 上看到「第 N / M 步」

**这才是流程真正无可替代的形态。**

反过来看 `data_qa_steps` 为什么该撤 —— 它是**纯问答**，`nl2sql` 那套**永远不会中断**，
所以它连"跨中断保进度"这条腿都**用不上**，只剩"分步排版"。
它不是流程的差例子，**它根本不是流程该管的事**。

#### 6.5 准入（写进 `staged.py` 头注释，不靠记性）

一条流程要值得存在，必须**至少**中一条：

1. **会中断**（含需人审 / 需等待的动作）⇒ 进度必须跨中断保持 ← **最强的一条**
2. **步数多到一次给完会被稀释**（大致 > 3 步的实质动作）
3. **失败必须导致"停下并如实收尾"**，而模型天然倾向把没做成的说成做成了

三条都不中的，**就该做成方案或上传技能**，别占流程这个位置。

#### 6.6 一位必须付、但**不在本批**的账

"静默停摆"那个洞：模型不碰本步声明的工具 ⇒ `verdict` 恒 `pending` ⇒
原地不动、**无提示、不报错**（`staged.py:570-571`），一直到触顶。

**在第一条真流程落地之前必须补上** —— 否则"平台持有进度"这条腿是虚的：
平台拿着一份**谁都不看的账**。补法的最小形状 = "本步连续 K 轮没动 ⇒ 按 `failed` 处理"，
需要新增一个跨轮计数器进 flow 态 ⇒ **快照形状变化 + 检查与变异同步**。单开一批。

---

### §7 分批

| 批 | 内容 | 验证 |
|---|---|---|
| **P1 后端闭环** | §4.1~§4.4 全部 + 用例 | 用例：名片化的一条能被展开 / 没挂上名片的 id 取不到 / **四个出口逐条** |
| **P2 界面如实** | §4.5：`delivery` 回吐 + 角标 | 结构检查 + **各自配红色变异**（本仓红线） |
| **P3 内容归位** | 把 `data_qa` 改成 `card`；撤掉 `data_qa_steps` | 内容决定，独立一批 |

**P3 的连带面**：撤掉 `data_qa_steps` 后 `FLOWS` 空表 ⇒ 前端「流程」小节因
`v-if="stagedSkills.length"`（`AgentConfigPanel.vue:535`）**自动消失，前端零改动**。

**P1 工时**：1～2 人日（含用例与变异）；**P2**：半天。

---

### §8 待拍板

1. §3 三个岔路口的推荐认不认
2. P1 的范围要不要缩（比如把 §4.3 的"四出口"拆出去单独一批）
3. P3 的处置（`data_qa` 转名片 + `data_qa_steps` 撤）要不要**绑在这一批**里做

---

### §9 验证与装置（本仓纪律，逐条适用）

- 🔴 **每条新判据必须配自己的红色变异** —— 打不红的要清掉
- 🔴 计数**多处手抄同步**：`frontend-agent/checks/run_all.js` 的 `EXPECTED`（权威，
  对不上当场红）· `checks/README.md` · `.github/workflows/ci.yml:97`；
  ⚠️ **先实测再写，⛔ 别在旧串上加 delta**；改 `README.md` 那张表**必须逐行点名**
- 🔴 结构检查**必须在 build 之前**（`ci.yml:117`）；`npm run build` 后**产物必须入库**
- 受影响的既有检查：`checks/step2b_struct_check.js`、`checks/agentconfig_render_smoke_check.js`
  （两者都钉着「技能」组的结构）

---

### §10 明确不做

- ⛔ 流程名片化（§6）
- ⛔ 平台侧按任务性质自动切换（第四档）
- ⛔ 放开 `MAX_SCENARIO_IDS`
- ⛔ 合并 `prompt` / `card` / `staged` 三条挂载路径
- ⛔ 改 `MAX_UPLOADED_IDS` 与上传面（zip / 配额 / 审计）

---

### §11 与既有文档的关系

| 文档 | 关系 |
|---|---|
| `docs/archive/agent-skill-unification-design.md` | 本稿是它的**延续**：那份定了"一个实体、两种驱动模式、`source` 分内置/上传"，本稿定的是**投递方式**这一维。⚠️ 两份有一处**显式分歧**：那份在「L1 名片仍跟在 S5′」一节写着"今天两种模式的正文都是**整段注入**的，名片此时**没有独立意义**；只有 `uploaded` 才真正需要按需展开" —— 那是**时点理由**（"今天"），本稿要改的正是这个前提。⛔ 落地时把那句**一并订正**，别让两份文档各说一套 |
| `docs/archive/agent-flows-design.md` | 流程本体，**不改**。本稿只加 §6.5 那条准入 |
| `docs/archive/agent-context-budget-design.md` | §5 第 2 条代价的出处 |

---

### §12 一条顺手的事实订正

`docs/archive/agent-skill-unification-design.md` 里"`MAX_FLOW_STEPS` 与 `max_iters` 的装配期闸门
**仍未做**（`flows.py:82-88`）"那条**已经落地了** —— `staged.py:412-413` 的
`BLOCKED_BUDGET_TOO_SMALL`（步数 > 轮数预算 ⇒ 整条不挂）。
那份文档比现状旧，⛔ **别按它当待办**。
