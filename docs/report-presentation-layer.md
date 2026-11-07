# 报告呈现层：三条出口各选什么（2026-11-07）

> 用户原话（2026-11-06）：「文件样式优化，就是目前导出报告时，发现输出的文字样式、布局很差。
> 没有结构，混乱。但是图表倒是挺好看的」「最后报告的呈现，不能只是说封面与页码。还是需要加
> 一些报告渲染的 skill 或者说是专业的报告呈现，看看是否有开源可用的。像是那种有各种颜色，
> 然后一张大图的」。
>
> 本文只解决**第二条**（如何把报告画好看）。第一条（docx 的文字层级）已在同批落到
> `utils/doc_export.py` 的 `_TYPO` 量表里，见 §2。

---

## 1. 结论先行

**三条出口，⛔ 不要合并成一个选型**：

| 出口 | 产物 | 谁在读 | 本仓选型 | 理由 |
|---|---|---|---|---|
| **正式件** | `.docx` | 报送对象 / 收件人邮箱 | **继续 python-docx**，短期不换 docxtpl | 邮件链路只挂 docx（`report/delivery.py`）；换引擎=重做全部版式判据 |
| **展示件** | `.pdf` | 打印 / 贴群 / 汇报 | **Chromium（已有）HTML+CSS → PDF**，需要目录/页眉页脚再加 Paged.js | 复用已装的 chromium；PyMuPDF `Story` 的 CSS 子集撑不起"专业报告" |
| **长图** | `.png` | 群里转发 | ECharts 多图拼一张（`chart_render` 已有单图能力） | 见 §5 第 3 步 |

一句话：**docx 的问题不是缺库，是缺层级**（已修）；**PDF 的问题才是缺渲染引擎**。

> 🆕 2026-11-07 第二批（F-3）：docx 侧又补了**目录域 / 章节分页 / KPI 色块**
> （标题 ≥ 3 条才有目录；色块只吃单值指标行，缺口行⛔ 不变卡片）。
> 这三样**只在 docx 成立**，PDF 侧仍然走本文的选择 —— 它的"颜色"要靠 CSS，
> 不是靠 Word 的样式表。
>
> ✅ **2026-11-07 落地（F-4 三条，用户「都做」）**：
> ① **PDF** = `_write_pdf_browser()`（chromium `@page` A4 + 真页号页脚），
>    没有 chromium 时才回落 PyMuPDF `Story` —— 回落按**部署能力**判，不是"失败了再试"；
>    镜像在 `ENABLE_PLAYWRIGHT=1` 分支装 `fonts-noto-cjk`；
> ② **长图 `format=png`** = 浏览器排版后**整页截屏**（不是 ECharts 拼图 —— 标题/表格/
>    正文也要在里面，拼图等于重写一套排版）；
> ③ **邮件带 PDF** = 定时且计划有收件人时多存一份 PDF，`send_single` 支持多附件，
>    正文如实写「另附 PDF 版」/「没生成：原因」。
> ⚠️ 未验证 = 真机出一次文件并目视、以及镜像里中文字体是否真的生效（#423）。

---

## 2. 现状体检（改之前实测，⛔ 别照旧印象写）

### 2.1 docx：结构信息其实是**丢**的，不是缺

2026-11-07 用 `export(..., layout='brief'|'official')` 实测：

| 段落 | 改前 | 改后 |
|---|---|---|
| 标题 | 22pt / 宋体 / 粗 | 同 + 段后 12pt |
| H1 | **16pt，不加粗**，段前段后 **0** | 16pt（公文三号不变）+ 粗 + 段前 24 / 段后 12 |
| H2 | 16pt，不加粗，段前段后 0 | 16pt + 粗 + 段前 12 / 段后 6 |
| H3 | 16pt 加粗，段前段后 0 | 同 + 段前 12 / 段后 6 |
| `brief` 的 H1/H2/H3 | **全部 16pt**（三级一样大） | 20 / 16 / 14 |

另外补了两条 Word 级约束：**标题/表题 `keep_with_next`**（标题不再孤零零留在页脚）、
**表格首行 `tblHeader` + 每行 `cantSplit`**（长表翻到第二页仍有表头、单行不被切两半）。

⇒ 用户说的"没有结构、混乱"，根因就是**段前后全是 0 + 三级同字号**，不是缺颜色。

### 2.2 PDF：PyMuPDF `Story` 是硬上限

`utils/doc_export.py::_write_pdf` 用 `Story` + 一份很小的 user_css（`doc_theme.theme_css`）。
它只认 HTML/CSS 的**子集**：没有 `@page` 规则、没有分页控制、没有目录、没有页眉页脚、
不做孤行寡行控制。代价已经付了：中文靠 PyMuPDF **自带**的 CJK 回退字体整份嵌进 PDF，
**单份约 3.5MB**（实测 `subset_fonts()` 反而更大，⛔ 别加）。

⇒ 想要"有颜色、有目录、像杂志"的那种 PDF，`Story` 这条路**走不到**，必须换渲染器。

### 2.3 已有的可复用资产

| 资产 | 位置 | 说明 |
|---|---|---|
| Chromium | `utils/mermaid_render.py` | 进程内**单例**浏览器（`get_browser()`），`chart_render` 已复用它 ⇒ **⛔ 别另起第二个** |
| 图片渲染 | `utils/chart_render.py` | ECharts option → PNG，走同一个浏览器 |
| 视觉主题 | `utils/doc_theme.py` | 颜色/色板一份数据四个出口共用，PDF 的 CSS 由它生成 |
| 装帧 | `doc_export._add_cover` / `_add_header_footer` | 封面 + 「第 X 页 / 共 Y 页」（docx 域代码） |

---

## 3. 候选方案对比（只列真跑得动的）

| 方案 | 许可 | 装得进来吗（2C4G、Debian slim） | 能做出什么 | 判词 |
|---|---|---|---|---|
| **docxtpl**（python-docx-template） | LGPL-3 | ✅ 纯 Python，`pip install` 即可 | **母版由设计师在 Word 里排**，代码只填 Jinja 变量；客户能继续编辑 | **将来做"客户可编辑母版"时才值得**；今天就换 = 把已有判据全部作废 |
| **Chromium + CSS `@page`** | 浏览器自带 | ✅ 复用已装的 chromium（⚠️ 镜像开关默认关，见 §4） | 分页、页边距、页眉页脚（`display_header_footer`）、彩色大图铺满整页 | **推荐作为展示件 v1**，改动最小 |
| **Paged.js** | MIT | ✅ 纯前端 JS，随 HTML 一起加载 | 在上一行基础上再加：**自动目录 + 页码交叉引用 + running header + 脚注** | **v2**，等"目录"真成需求再上 |
| **Typst** | Apache-2.0 | ❌ 要额外二进制 + 自己塞中文字体 | 排版质量最好、编译毫秒级 | 2C4G 上再加一个二进制不划算；中文还得管字体 |
| **Vivliostyle** | **AGPL-3.0** | ⚠️ Node 侧 | 质量接近 Paged.js | 🔴 **商用前必须过法务**（AGPL 传染性），本仓暂不考虑 |
| **WeasyPrint** | BSD-3 | ⚠️ 要 pango/cairo 系统库 | CSS 分页支持不错 | 与 chromium 功能重叠，却多一套系统依赖 ⇒ 不选 |
| 继续用 PyMuPDF `Story` | AGPL（PyMuPDF 本体） | ✅ 已装 | 够用但很平 | 保持现状只作兜底 |

---

## 4. 本仓的硬约束（选型时必须先看这四条）

1. 🔴 **chromium 是可选依赖**：`Dockerfile` 的 `ARG ENABLE_PLAYWRIGHT=0` 默认**不装**。
   任何"用 chromium 出 PDF"的路线都必须**降级到现有 `Story` 那条路**，并在回执里如实说，
   ⛔ 不能报成功。判据已有先例：`mermaid_render.available()` 的粗判 + 渲染期真实失败。
2. 🔴 **镜像里没有中文字体**（`Dockerfile` 全仓 `grep font` 无命中）。
   playwright 的 `--with-deps` 会带 `fonts-unifont` —— 它**有** CJK 覆盖，但是**点阵**，
   放大就糊。⇒ 走 chromium 出 PDF 之前，**必须**先装 `fonts-noto-cjk`（~50MB）
   并用 `fc-list :lang=zh` 验一条。这是**第一步，不是最后一步**。
3. **2C4G**：chromium 冷启动 ~1s、单页 PDF ~0.5s，可接受；但**并发两单**就要排队
   （与 `chart_render` 共用同一个浏览器，已有信号量/单例纪律，照抄）。
4. **邮件只挂 docx**（`report/delivery.py`）⇒ PDF 再好也进不了邮件附件；要做就得同批改投递。

---

## 5. 推荐路线（三步，每步自带判据）

### 第 1 步（本批已做）· docx 的层级
见 §2.1。判据：`tests/test_report_layout.py` 5 条 + 变异 L2~L6（逐条如期红）。

### 第 2 步 · 展示件 PDF 走 Chromium（不引 Paged.js）
- 新增 `utils/pdf_html.py`：Markdown 子集 → **带 `@page` 的 HTML**（复用 `_blocks`），
  `page.pdf(format='A4', print_background=True, display_header_footer=True,
  header_template=…, footer_template=…)` 拿页码。
- 视觉全部来自 `doc_theme`（⛔ 不许在模板里写死 hex）。
- 🔴 **降级**：chromium 不可用 ⇒ 回落 `_write_pdf`（现有 Story），回执里写一句
  「PDF 由简化渲染器生成（图片与表格完整，版式较简）」。
- 判据：① `@page` 与页眉页脚模板出现在生成的 HTML 里；② 不可用时不抛异常且 `degraded=True`；
  ③ PDF 里能抽出中文（`page.get_text()` 含标题）。
- 前置：装 `fonts-noto-cjk` + `fc-list` 断言（§4.2）。

### 第 3 步 · 目录 / 交叉引用 / 长图
- 目录 ⇒ 上 **Paged.js**（MIT，一个 JS 文件，`page.pdf` 之前 `waitForSelector('.pagedjs_page')`）。
- 「一张大图」⇒ 新的 `format=png`：把封面 + 章节标题 + 各图用**一套版式**拼成一张长图
  （ECharts 已能出单图，这里只做拼版，⛔ 不是再写一套渲染）。

---

## 6. ⛔ 明确不做

| 事项 | 理由 |
|---|---|
| 让模型现写 HTML/CSS 当报告模板 | 不可控、不可复现；模板必须是**代码资产**（同「⛔ 前端不许建 option」那条纪律） |
| 让模型写「见图1」「第 3 页」 | 它不知道前面有几张图。编号一律渲染层发（docx 侧已如此） |
| 把 docx 与 PDF 合成一个引擎 | 正式件要**可编辑**、展示件要**排版自由**，合起来两头都差 |
| 用 AGPL 方案（Vivliostyle；以及 PyMuPDF 的 AGPL/商业双授权 —— 现有 `Story` 这条路就在其中） | 商用授权未决；换渲染器时顺手把这条一起定下来 |

---

## 7. 待你拍板

> ✅ **2026-11-07 已拍板「都做」** —— 下面三条不再待定，落地情况见 §1 那段说明。

1. **展示件 PDF 是否值得做**（第 2 步约 3~4 人日 + 镜像 +50MB 中文字体）？
   若"报告只发 docx"，这步可以先不做。
2. **要不要"一张大图"出口**（第 3 步）？它在群里转发最好用，但只对「图表多的报告」有意义。
3. **邮件附件要不要支持 PDF**（要动 `report/delivery.py` 与收件人预期）。
