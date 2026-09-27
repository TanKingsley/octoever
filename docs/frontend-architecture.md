# OctoEver 前端架构文档

> ⚠️ **时效性说明（2026-09-07 代码核实，当前主线 v0.41.x）**：本文基于 **v0.24.10（2026-08-30）** 编写，覆盖面已落后。当前前端是 **三套并存**：
>
> 1. **主工作台（NL2SQL）**：仍是无构建的 CDN 应用，但目录已从文中写的 `src/nl2sql/static/` 迁至 **`src/octoever/static/`**（`index.html`/`dashboard.html`/`board.html`/`user.html`/`spaces.html`/`share.html` 等）。
> 2. **智能提取前台**：`frontend-extraction/`（Vue 3 + Vite）→ 构建产物提交到 `src/octoever/static/extraction-dist/`，页面在 `/extraction`。
> 3. **爬虫采集前台**：`frontend-crawl/`（Vue 3 + Vite + Pinia，零依赖 hash 路由）→ 构建产物提交到 `src/octoever/static/crawl-dist/`，页面在 `/crawl`。**本文完全未覆盖此工程**。
>
> 主工作台持久化也已全部迁往 MySQL 元库（`data/*.json` 仅历史遗留），见 [onboarding.md](onboarding.md) 前端概览。下文 §1 起为旧版主工作台细节，作历史参考。
>
> 🆕 **交互纪律以 [crawler-code-map.md](crawler-code-map.md) 的「toast 纪律」「确认纪律」两段为唯一口径**，别照本文写第二份：全仓**零**原生 `confirm`/`alert`/`prompt`；**删除按钮 = 两击武装**（首击变红 + 文字「确认删除」，二击才删），**非删除类确认直接执行**、把原确认独有的信息就地写进界面。§7 那张表里的 `Modals.vue`「弹窗统一管理」属于**已回退**的统一迁移方案 —— `frontend/`（含 `src/components/Modals.vue`）**源码还在仓里但没接线**：无 `frontend/dist`、`src/` 里零引用、CI 也没有对应 job ⇒ ⛔ 不要照它加应用内确认框。纪律由两条闸门钉住：`frontend-extraction/src/__tests__/no-native-dialogs.test.js`（AST 扫四个根）与 `tests/test_portal_templates_compile.py`（门户 39 个模板串真编 + 全部模板／7 个手写页的表达式里**不许有裸的 `_`/`$` 开头标识符** —— 运行时编译的 `with(_ctx)` 看不见它们，2026-09-27 因此出过一次「✎ 点了打不开」，机理见 `crawler-code-map.md` 的确认纪律）。

**原版本标记：** v0.24.10 | 最后更新 2026-08-30（已滞后，见上）

本文档梳理前端完整的文件结构、模块映射、组件树、数据流和设计决策。

---

## 1. 文件全貌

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

## 2. 页面总览

### 2.1 index.html — 主工作台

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

### 2.2 login.html — 登录页

**入口**：`GET /login`

**功能**：用户名 + 密码 → JWT Token → 跳转首页

**技术栈**：Vue 3 CDN，~65 行独立脚本

### 2.3 dashboard.html — 监控大盘

**入口**：`GET /dashboard`

**功能**：
- 核心指标卡片（今日查询量、缓存命中率、错误率）
- 30 天查询量趋势图（ECharts 折线图）
- 热门表 Top N（ECharts 柱状图）
- 方言分布（ECharts 饼图）
- 标注数据统计

**技术栈**：Vue 3 CDN + ECharts，~200 行独立脚本

### 2.4 board.html — 业务看板

**入口**：`GET /board`

**功能**：
- 多看板管理（创建/删除/切换）
- 卡片拖拽排序
- 卡片内容：问题 + SQL + ECharts 图表
- 图表类型：柱状/折线/饼图

**技术栈**：Vue 3 CDN + ECharts + SortableJS，~200 行独立脚本

### 2.5 share.html — 分享查看

**入口**：`GET /share?id=xxx`

**功能**：展示分享的查询结果（表格 + 洞察），无需登录

**技术栈**：Vue 3 CDN，~74 行独立脚本

---

## 3. 主工作台组件树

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

## 4. 数据流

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

## 5. CSS 设计系统

### 5.1 CSS 变量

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

### 5.2 工具类（部分）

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

### 5.3 常用组件样式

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

## 6. 键盘快捷键

| 快捷键 | 作用 | 作用域 |
|---|---|---|
| `Ctrl + Enter` | 执行查询 | 全局 |
| `Ctrl + K` | 切换暗/亮主题 | 全局 |
| `Ctrl + B` | 切换左侧 Schema 面板 | 全局 |
| `Ctrl + H` | 切换右侧面板 | 全局 |
| `Esc` | 关闭当前弹窗 | 全局 |

---

## 7. 组件化重构源码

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

## 8. 待优化项

| 优先级 | 项 | 说明 |
|---|---|---|
| 🟢 | `query-store.js` 拆分 | 1028 行，已拆出 query-history.js (104行) + query-schema.js (35行)，可继续拆 |
| 🟡 | `board.html` JS 外置 | 内联脚本 ~200 行，可抽到独立文件 |
| 🟡 | `dashboard.html` JS 外置 | 同上 |
| 🟢 | CDN → Vite 生产构建 | `frontend/` 源码已就绪，需多页构建配置 |
| 🟢 | ECharts 按需加载 | 当前全量 CDN（~800KB），可按图表类型按需引入 |
