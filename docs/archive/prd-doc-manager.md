# PRD：业务文档管理器 v2.0

> 合并版 | 日期：2026-07-11 | 状态：~~开发中~~ → ✅ **已上线（2026-09-24 订正）**
>
> ⚠️ **本 PRD「本期范围」的绝大多数已实现并已上线**，原文的「开发中」与 §八 状态列里成片的「待开发」
> **都已过期**。落地判据（现查）：`api/routes_docs.py`（`router = APIRouter(prefix="/docs")`，`:14`）
> 含 §五 列的端点 —— `POST /upload`（`:46`）· `GET ""`（`:70`）· `POST /{doc_id}/process`（`:81`）·
> `GET /{doc_id}`（`:93`）· `/content`（`:104`）· `/chunks`（`:113`）· `POST /test-retrieve`（`:119`）·
> `DELETE /{doc_id}`（`:130`）· `POST /batch-delete`（`:141`）· `PUT /{doc_id}/chunks/{i}`（`:193`）·
> `POST /{doc_id}/reprocess`（`:209`），另有 PRD 未列的 `GET /{doc_id}/table`（`:156`）。
> 实现体量：`utils/doc_store.py` **1361 行** · `doc_chunker.py` · `doc_parser.py`；
> 前端 = `static/docs.html` + `static/js/docs-page.js`（页内注释自记「由原业务文档管理页重构而来」）。
>
> ✅ **唯一仍然成立的是分块策略那一处的裁剪**：`doc_chunker.py:15-16` 只给 `recursive` 建了映射，
> **Semantic 策略未落地**（`:125` 注释「分隔符分块无结果 → 降级为 recursive」）——
> 与 §三 / §八 把 Semantic 标为 P2 延后是一致的，**别把它当漏做**。

## 一、背景与目标

LLM 只能看到表名+字段名+类型，完全不知道业务含义。文档管理器支持上传业务文档，自动分块向量化后注入查询 Prompt。

### 核心指标
- 上传后 **30 秒内**可检索生效
- 支持 **7 种文件格式**（PDF/DOCX/TXT/MD/HTML/CSV/XLSX）
- 分块策略可配置 **3 种**（Recursive/Semantic/Fixed）
- 单文件 **50MB**，批量 **10 个**

## 二、用户角色

| 角色 | 权限 |
|------|------|
| admin | 上传、删除、配置、预览、检索测试 |
| analyst | 上传、删除、预览、检索测试 |
| viewer | 仅查看列表 |

## 三、功能模块

### 3.1 文档上传

**入口**：左侧导航栏 📄 → 全屏弹窗（max-width: 900px）

**格式支持**：

| 格式 | 解析方式 | 特殊处理 |
|------|----------|----------|
| PDF | 文本提取 | 扫描件 OCR（可选），加密提示解除密码 |
| DOCX | 段落+表格提取 | 保留标题层级、表格结构 |
| TXT | 直接读取 | 自动检测编码（UTF-8/GBK） |
| MD | Markdown 解析 | 保留标题层级、代码块、列表 |
| HTML | 标签清理 | 过滤 script/style，提取正文 |
| CSV | 按行解析 | 首行作为表头元数据 |
| XLSX | Sheet 遍历 | 多 Sheet 独立分块，合并单元格展开，公式取值 |

**上传交互**：
- 拖拽区域 + 点击选择
- 前端校验扩展名，后端校验 MIME
- 单文件 50MB 限制，批量最多 10 个

**异步入库**：

```
上传 → 创建任务(Job ID) → 存储原始文件 → 异步处理
                              ↓
                    解析 → 分块 → 向量化 → ChromaDB → ✅ 完成
                              ↓
                            失败 → 重试 2 次 → ❌ 标记 failed
```

**状态轮询**：前端每 3 秒轮询 `/api/v1/docs/jobs/{id}`，完成后停止。

**状态**：uploading → parsing → chunking → embedding → completed / failed

### 3.2 文档列表

| 字段 | 说明 |
|------|------|
| 文档名称 | 原始文件名，点击预览 |
| 格式 | PDF/DOCX/TXT/MD/HTML/CSV/XLSX |
| 大小 | 自动换算 KB/MB |
| 状态 | uploading/parsing/chunking/embedding/completed/failed |
| 分块数 | Excel 显示 Sheet 数+总行数 |
| 创建时间 | YYYY-MM-DD HH:mm |
| 操作 | 预览 / 删除 / 重新处理 |

支持勾选多行 → 批量删除（需二次确认）。

### 3.3 分块配置

**3 种策略**：

| 策略 | 原理 | 适用场景 |
|------|------|----------|
| Recursive | 按段落→句子→单词递归拆分，保留语义边界 | 通用文档，默认 |
| Semantic | 按语义相似度聚类 | FAQ、对话、多主题混合 |
| Fixed | 固定字符数切割 | 日志、代码 |

**表格类特殊处理**：

| 策略 | CSV/XLSX |
|------|----------|
| Recursive | 每行 + 表头上下文作为一个 chunk |
| Semantic | 按 Sheet 主题聚类，相似行合并 |
| Fixed | 按行数分组（如每 10 行一个 chunk） |

**可调参数**：

| 参数 | 默认值 | 范围 | 说明 |
|------|--------|------|------|
| 块大小 | 500 | 100-2000 | 每块最大字符数 |
| 重叠大小 | 50 | 0-500 | 相邻块重叠字符数 |
| 检索 Top-K | 3 | 1-10 | 单次检索返回数 |

### 3.4 预览与调试

- **原始文本预览**：分左右栏，左原文右分块列表
- **分块列表**：序号 + 内容截断 + 字符数 + 元数据（来源页码、Sheet 名、行号）
- **检索测试**：输入框 + 匹配块内容 + 相似度分数 + Rerank 对比开关

### 3.5 删除管理

- 单条删除 → 二次确认 → 级联清理（原始文件 + JSON + ChromaDB 向量）
- 批量删除 → 批量级联清理
- 重新处理 → 保留原始文件，重走全流程

## 四、存储架构

```
data/{tenant_id}/
├── docs.json              # 元数据（轻量）
├── docs/                   # 原始文件
│   └── {doc_id}.{ext}
└── chroma/                 # ChromaDB 向量索引
```

| 存储介质 | 内容 | 作用 |
|----------|------|------|
| JSON | 元数据 | 列表展示 |
| 文件系统 | 原始文件 | 预览/重新处理 |
| ChromaDB | 向量 | 检索注入 |

## 五、API 设计

```
# 知识库文档管理：上传/配置走 /kb，文档操作走 /docs/{id}
POST   /api/v1/kb/{kb_id}/upload     → 上传文档到知识库（异步后台解析）
PUT    /api/v1/kb/{kb_id}/config     → 更新知识库配置（含解析方式）
GET    /api/v1/kb/{kb_id}/docs       → 知识库文档列表
GET    /api/v1/docs                  → 文档列表
POST   /api/v1/docs/upload           → 上传文档（智能提取模块使用，仅入库返回 doc id）
GET    /api/v1/docs/{id}             → 文档详情
GET    /api/v1/docs/{id}/content     → 原始文本预览
GET    /api/v1/docs/{id}/chunks      → 分块列表
POST   /api/v1/docs/{id}/process     → 确认入库（后台解析）
POST   /api/v1/docs/test-retrieve    → 检索测试
DELETE /api/v1/docs/{id}             → 删除文档
POST   /api/v1/docs/batch-delete     → 批量删除
POST   /api/v1/docs/{id}/reprocess   → 重新处理

# 已删除（v0.12 前废弃接口）：/docs/config（读/写）
```

## 六、异常处理

| 场景 | 处理 |
|------|------|
| 格式不支持 | 前端拦截，Toast 提示 |
| 超 50MB | 前端拦截 |
| Excel 加密 | 提示解除密码 |
| Excel 空 Sheet | 跳过并提示 |
| PDF 扫描件 | OCR，失败提示上传文本版 |
| 向量化超时 | 重试 2 次，仍失败标 failed |
| 检索无结果 | 提示调整参数 |

## 七、UI 设计

- **容器**：全屏宽度弹窗（max-width: 900px），居中
- **布局**：左导航（上传/列表/配置/测试）+ 右内容区
- **上传区**：虚线拖拽区 + 多文件 + 进度条 + 格式图标

## 八、技术实现（本期范围）

| 功能 | 优先级 | 状态 |
|------|--------|------|
| 文件上传 + 异步处理 + 状态轮询 | P0 | 待开发 |
| 文档列表 + 状态展示 | P0 | 待开发 |
| 分块配置（Recursive/Fixed） | P0 | 待开发 |
| 预览（原始文本 + 分块列表） | P1 | 待开发 |
| 检索测试 | P1 | 待开发 |
| OCR / BM25 / Rerank | P2 | 延后 |
| Semantic 策略 | P2 | 延后 |

## 九、改动量

| 文件 | 改动 | 代码量 |
|------|------|--------|
| `utils/doc_store.py` | 重写 | ~200 行 |
| `api/routes_docs.py` | 重写 | ~150 行 |
| `static/js/app.js` | docs-panel 重写 | ~250 行 |
| `static/css/app.css` | 拖拽区样式 | ~30 行 |
| **合计** | | **~630 行** |
