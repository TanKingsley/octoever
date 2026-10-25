# 「文件」屏 Excel / Word 预览 —— 设计稿与落地记录（SheetJS + 自绘表格 / docx-preview）

> **用户原话**：Excel / Word「目前预览只能看到文字，没有格式、位置等信息。如果改动量大，
> 我们再去权衡」—— 拍板先做 **Excel 这一半**，出设计稿再动代码；Excel 落地后
> **Word 选「按原样渲染（docx-preview）」**（§10）。
>
> 本文 **§1~§9 是 Excel 那一半**（2026-10-25 已落地）、**§10 是 Word 那一半**
> （同日已落地）。落点：「文件」屏右栏
> （`frontend-agent/src/views/FilesView.vue` 的 `.fl-preview`）。

---

## 0. 先给结论（三句话）

1. **可行，且只动前端**。后端一个字节都不用改：原字节那条下载端点
   （`api/routes_agent.py:1854`）本来就有，浏览器里解析即可。工时 **2.5 ~ 4 人日**，
   其中**一半在装置**（执行级检查 + 变异 + 四处计数 + 产物入库），不在渲染。
2. **只还原「结构」，不还原「样式」**：行列**位置**（A/B/C 列标 + Excel 行号）、
   多工作表、数字与日期的**显示格式**能对上；颜色、字体、列宽行高、合并单元格、
   条件格式、图表、图片**不还原**。这条边界必须写在界面上 —— 一份"看起来像 Excel
   但不是 Excel"的预览，比一段诚实的文字更容易误导人。
3. **真正的风险不在代码，在依赖**：npm 上的 `xlsx` **永久停在 0.18.5**，带
   CVE-2023-30533（原型污染），补丁版只在 SheetJS 自家 CDN 上发。选哪个源是本稿
   §3 要拍的第一个板；不拍板就动手，等于往仓里塞一个已知高危包。

---

## 1. 现状实测（2026-10-25，逐条带锚点）

| 事实 | 锚点 | 说明 |
|---|---|---|
| 预览有**六档**（含空态与失败态） | `FilesView.vue:176-195` | `loading` / `error` / `none` / `image` / `pdf` / **其余 → markdown** |
| Excel 今天走**最后一档** | `FilesView.vue:195` | 拿服务端**解析产物的纯文本**，用 `marked` 重排 |
| 那份文本被**有损压过两次** | `utils/doc_parser.py:146-173` | ① 每行用 `" \| "` 拼平（列位置消失）；② **只取前 51 行**（`:169`） |
| 还带一个**业务特化** | `doc_parser.py:157-166` | 表头是 `q/question/问题` + `a/answer/sql/答案` 时，**改排成 Q/A 对**、其余列**整列丢掉** |
| `.xls`（97-2003）**今天没有文字预览** | `doc_parser.py:89-90` + `:149` | `_parse_xlsx` 用 openpyxl，**只认 xlsx** ⇒ `.xls` 落进 `[XLSX 解析失败]` ⇒ `status != ready` ⇒ 预览显示「没有可预览的文字」 |
| 单文件上限 20MB | `agent/attachments.py:139` | 上传侧；本次**不新增**上传限制 |
| 文本预览的截断上限 20 万字 | `attachments.py:156` / `routes_agent.py:1949` | 与本次无关（新档不读文本） |
| CSP | `middleware/security.py:31-43` | `script-src 'self' …`、`connect-src 'self'`；**没有 `worker-src`** |
| 前端产物入库、CI 有 diff 闸 | `frontend-agent/vite.config.js` + `.github/workflows/ci.yml:122-127` | `npm run build` 的产物必须一起提交 |
| 检查体系 | `checks/run_all.js:8` | **25 份 / 1449 条断言 / 802 条变异**，四处手抄同步 |

**一句话**：今天的「Excel 预览」是**给模型看的那份文本**顺手拿来显示。它连"第几列"
都不存在（`" \| "` 拼平），所以用户看到的"没格式、没位置"不是渲染差，是**数据里就没有**。

---

## 2. 落点

### 2.1 文件清单

| 文件 | 性质 | 内容 |
|---|---|---|
| `frontend-agent/src/lib/sheet.js` | **新建** | `SHEET_CAPS` 常量 + `parseSheetBuffer(buf)` → 归一化模型 + `SheetParseError`（三分类） |
| `frontend-agent/src/components/SheetPreview.vue` | **新建** | 纯展示：工作表页签 + 列表头 + 行号 + 单元格网格 + 各种"说出来的"提示 |
| `frontend-agent/src/components/DocxPreview.vue` | **新建**（§10） | 纯渲染器：`await import('docx-preview')` + `renderAsync`；取字节与失败文案都在 `FilesView` |
| `frontend-agent/src/views/FilesView.vue` | 改 | `preview()` 加一条 `xls/xlsx` 分支；模板加两档；顶部提示文案补一句；样式类挂上 |
| `src/octoever/static/css/agent.css` | 改 | `.pv-sheet*` 一组规则（复用既有 token，⚠️ 见 §6.4） |
| `frontend-agent/package.json` + `package-lock.json` | 改 | 新依赖（§3） |
| `src/octoever/static/agent-dist/` | 改 | 重新 `npm run build` 的产物，**必须一起提交** |

**后端零改动**。⇒ 本批**不需要**重启 :8000（但界面要看到变化，得先 `npm run build`
让 `agent-dist` 更新 —— 打包产物是静态文件，刷新页面即可）。

### 2.2 数据流（一条直线，没有新端点）

```
点一行 → pick(r) → preview(r)
  ext ∈ {xls, xlsx}
    → app.attachmentBlob(conv, id)        ← 复用 store 既有函数（app.js:1177）
    → await blob.arrayBuffer()
    → await import('../lib/sheet.js')     ← 🔴 动态 import，见 §2.3
    → parseSheetBuffer(buf)               ← 纯函数，抛 SheetParseError 三分支
    → pv = 'sheet' + 模型进 SheetPreview
```

三条既有纪律照旧：
- **路径只拼一处**：走 `app.attachmentBlob`（它内部复用 `attachmentUrl`），
  ⛔ 不在这一屏自己 `fetch`、⛔ 不另拼 `?inline=1`（那条内联白名单**只有 PDF**，
  见 `routes_agent.py:1896-1898`）。
- **失败提示归调用点**：`api()` 自己一字不弹；这一屏有 loading / 失败横幅。
- **`has_text` 那条路不动**：Excel 新档**不读**解析产物，所以服务端 `status != ready`
  （比如 `.xls`）**不影响**预览 —— 这是顺带修好的一个真实缺陷。

### 2.3 为什么必须**动态** import

```js
const { parseSheetBuffer, SHEET_CAPS } = await import('../lib/sheet.js')
```

三条理由，缺一条都够：
1. **首屏体积**：SheetJS 打包后是**数百 KB 级**（gzip 后仍是百 KB 级，实测后写进本稿
   §3.4）。`FilesView` 是「文件」屏的入口组件，静态 import 会让**不看 Excel 的人**
   也付这份下载。
2. **SSR 烟测**：`checks/filesview_render_smoke_check.js` 用 `vite build --ssr` 把
   `src/views/FilesView.vue` 打成 Node 可 import 的 ESM（见该文件 §②）。静态 import
   会把它一起拉进那次构建 —— 不是不能跑，而是**把一个只在浏览器里用的重库拖进
   每一次烟测**；动态 import 在 SSR 下只是一条不会被执行的语句。
3. **失败隔离**：动态 import 失败（产物没更新 / 分块 404）会落在 `preview()` 的
   `try/catch` 里 ⇒ 走 `sheetbad`，⛔ 不是整屏白页。

⚠️ 结构判据必须钉住"**动态 import 出现在 `preview()` 函数体内、且 `sheet.js` 不在
文件顶部 import 列表里**"（Ⓕ29）—— 只断言"文件里出现过 `import`"是空断言。

### 2.4 状态机（只加三档，⛔ 不合并）

现有：`'' | loading | text | image | pdf | none | error`（`FilesView.vue:276-279`）。

| 新状态 | 含义 | 为什么不能并进别的档 |
|---|---|---|
| `sheet` | 解析成功、正在显示网格 | — |
| `sheetbad` | **字节取到了，但解析不了** | 并进 `error` 会显示「读不到这份文件的内容」—— 那是**假话**，文件一直是好的，用户会去重传 |
| `sheetbig` | 超过**解析**上限，**刻意没解析** | 并进 `sheetbad` 会说"解析不了"（其实没试）；并进 `none` 会说"没有内容" |

`none` 保留原义（"这一份本来就没有可显示的内容"），Excel 分支只在
**工作簿里一个工作表都没有**时用它 —— 文案另写（§5 表）。

### 2.5 模板插入点（顺序是判据）

在 `FilesView.vue:186`（`v-else-if="pv === 'none'"`）之后、`:195` 那个 markdown
兜底**之前**插入：

```
<img  v-else-if="pv === 'image'">
<iframe v-else-if="pv === 'pdf'">
<div v-else-if="pv === 'sheetbig'">   ← 新
<div v-else-if="pv === 'sheetbad'">   ← 新，⛔ 不并进上面那条 pv === 'error'
<SheetPreview v-else-if="pv === 'sheet'" … />   ← 新
<div v-else class="pv-body pv-md">    ← 既有兜底
```

🔴 **必须在兜底之前**：兜底是 `v-else`，插到它后面就是一段**永远看不见的代码**
（本仓栽过同类：`FilesView` 的「已删除」提示写在 `load()` 之前，Ⓕ6 就是钉它的）。

`v-if="!sel"` 那段提示（`:159-163`）补一句：
「Excel 表格按**单元格**排出来（含列标与行号）；其余文档按文件里的文字重排…」

### 2.6 组件契约

```js
// SheetPreview.vue
props: { model: Object }   // parseSheetBuffer 的返回值，⛔ 组件不自己解析
```
- 组件**纯展示**：不 fetch、不 import SheetJS、不持有 blob URL（解析完字节就可以丢，
  所以**不产生** `URL.createObjectURL`，也不需要 `releaseBlob`）。
- 页签切换只换 `active` 下标，**不重新解析**。

---

## 3. 依赖选型（第一个要拍的板）

### 3.1 事实

| 包 | 来源 | 版本现状 | 许可 | 读 xls | 体积 |
|---|---|---|---|---|---|
| `xlsx`（SheetJS CE） | npm | **冻结在 0.18.5**，含 CVE-2023-30533（原型污染，< 0.19.3）与 CVE-2023-22365 / GHSA-5pgg-2g8v-p4x9（ReDoS，< 0.20.2） | Apache-2.0 | ✅ | 中 |
| `xlsx`（SheetJS CE） | **cdn.sheetjs.com** tarball | 0.20.3（补丁版**只在这里发**） | Apache-2.0 | ✅ | 中 |
| `exceljs` | npm | 活跃 | MIT | ❌（只 xlsx） | 大（含 zip/stream 依赖链） |
| `read-excel-file` | npm | 活跃 | MIT | ❌ | 小 |

来源：[CVE-2023-30533 官方通告](https://cdn.sheetjs.com/advisories/CVE-2023-30533)、
[SheetJS 仓库 issue #2831](https://github.com/SheetJS/sheetjs/issues/2831)、
[ghsa-4r6h-8v6p-xvw6](https://vulnerability.circl.lu/vuln/ghsa-4r6h-8v6p-xvw6)。

### 3.2 推荐：SheetJS 0.20.3，**用 CDN tarball 钉死**

```json
"dependencies": { "xlsx": "https://cdn.sheetjs.com/xlsx-0.20.3/xlsx-0.20.3.tgz" }
```

- `npm ci` 靠 `package-lock.json` 里的 **integrity** 校验，可复现；
- ⚠️ **代价如实记**：构建机要能访问 `cdn.sheetjs.com`（GitHub Actions 可以；
  内网/离线构建会断在这里）。这是一条**新的外部构建依赖**，不是"装个包"那么轻。
- ⚠️ 本仓**没有**任何安全扫描 CI（`.github/` 下零 `npm audit` / dependabot），
  所以 0.18.5 的 CVE **不会**让 CI 变红 —— 这正是必须由人选源、而不是"等它红"的原因。
- 版本升到 0.19+/0.20+ 有 API 变化（`XLSX.read` / `XLSX.utils`），按 §7.3 的执行级
  检查一次性验完，⛔ 不靠"看起来能跑"。

### 3.3 备选：不引入 CDN

- 用 `read-excel-file`：丢掉 `.xls`（它只认 xlsx）。本仓白名单里 **xls 是收的**
  （`attachments.py:105`）⇒ 选它就得在界面上对 `.xls` 单独说一句"这个格式不支持网格预览"，
  而这正好是本批**顺带能修好**的那个缺陷（§1 第五条）。
- 用 npm 的 `xlsx@0.18.5`：**不推荐** —— 明知有原型污染还进仓，且解析的正是
  **用户上传的不可信字节**，这是最不该省的那一处。

### 3.4 体积（**已实测**，2026-10-25）

`npm run build` 的产物把 SheetJS 打进了**独立懒分块**，首屏包**不含**它：

| 产物 | 压缩前 | gzip 后 |
|---|---|---|
| `js/sheet.XCHB6zmt.js`（SheetJS + 解析层，**只在第一次预览 Excel 时下载**） | **367.60 kB** | **123.72 kB** |
| `js/index.CZ_EF-G5.js`（首屏入口） | 402.91 kB | 149.13 kB |

凭据就是文件本身：`agent-dist/index.html` 只引用 `index.*.js`，`sheet.*.js` 只出现在
入口包里那句 `import('./sheet.…js')` ⇒ 静态检查 `step2b` 的 ⑥ 现在按**引用图**判
（每个 `.js` 必须被 `index.html` 或另一份产物提到），既挡住残留的旧哈希文件、也承认
第二条合法产物。⚠️ 改这一块时**别**把那条判据退回 `files.length === 1`。

---

## 4. 上限（刻意定死，且**每条都要在界面上说出来**）

| 常量 | 值 | 依据 |
|---|---|---|
| `SHEET_MAX_BYTES` | **10 MB** | 上传上限是 20MB，但解析是**在主线程**解 zip；20MB 的 xlsx 解开可能是数百 MB 的对象图。超过就**不解析**、直接给下载入口 |
| `SHEET_MAX_ROWS` | **200** | 解析期用 SheetJS 的 `sheetRows: 201`（多读一行用来判断"还有"）；200×40 = 8000 个单元格，一次渲染到 DOM 完全可控（本仓没有虚拟滚动） |
| `SHEET_MAX_COLS` | **40** | 40 列 = A…AN；再宽就得横向滚动到底，实际用处小于代价 |
| `SHEET_MAX_CELL_CHARS` | **300** | 单格超长会毁掉行高；截断后**完整值进 `title`**（悬浮可见），⛔ 不静默丢 |
| `SHEET_MAX_SHEETS` | **20** | 页签排得下；超出如实说「另有 N 张表没有列出来」 |
| 单次渲染单元格 | 8000（**派生**，不单独设常量） | = 200 × 40，作为"改上限时会不会撑爆"的算式写在注释里 |

两条**必须诚实**的技术约束（写进 docstring，别让下一个人以为"截断=省了全部成本"）：

1. `sheetRows` 只限制**行**：zip 解压与工作簿骨架**照样全量**做。所以 10MB 那道
   字节闸是**第一道**、也是唯一能挡住"解压炸弹"的那道。
2. `sheetRows` 生效时 SheetJS 会把 `ws['!ref']` 改成截断后的范围，原始范围留在
   `ws['!fullref']`（0.5.9 起的行为）⇒ **「共 N 行」优先读 `!fullref`**；
   万一某些格式没给，就如实写「**至少** 200 行」—— 本仓口径：不知道就说不知道。

---

## 5. 失败态（一表定死，文案即契约）

| 情形 | 状态 | 界面文案（结构判据会逐字钉） |
|---|---|---|
| 取字节非 2xx（404 / 500 / 网络） | `error`（**既有档，一字不改**） | 「读不到这份文件的内容」+ 服务端原话 |
| 字节 > 10 MB | `sheetbig` | 「这份表格约 X MB，超过在页面里解析的上限（10 MB）—— 请下载后用 Excel 打开。」 |
| **内容不是工作簿**（后缀对、内容不对，含改了后缀的 CSV） | `sheetbad` | 「文件的内容不是一个 Excel 工作簿（后缀对、内容不对）。文件本身仍可下载。」 |
| 解析抛错 · **结构坏了** | `sheetbad` | 「文件的结构读不出来（可能已损坏，或者不是真正的 Excel 文件）。文件本身仍可下载。」 |
| 解析抛错 · **有密码** | `sheetbad` | 「文件有打开密码（加密的工作簿），页面里解不开 —— 请下载后用 Excel 打开。」 |
| 解析成功但**零工作表** | `none` | 「这一份没有可以显示的内容（工作簿里没有任何工作表）。」 |
| 解析成功、当前表**全空** | `sheet` | 网格区内一行中性提示：「这张表是空的。」（⛔ 不是 `none`：工作表在，只是没内容） |
| 行/列/表数被截断 | `sheet` + 提示条 | 「只显示了前 200 行 / 40 列（共 N 行 / M 列）—— 其余请下载原件。」 |
| 正常 | `sheet` + 提示条 | 「按单元格排出来 —— 行列位置、数字与日期格式对得上；**颜色、合并单元格、图表不会还原**。要看原样请下载。」 |

三条纪律：
1. **`sheetbad` ⛔ 不并进 `error`**（§2.4）。
2. **错误分类的主判据是"字节形状"，不是异常文案。** 2026-10-25 实测推翻了初稿的假设：
   `XLSX.read()` 对**任意**字节都不抛错（乱码 ⇒ 回落到 CSV 解析器、返回一个叫
   `Sheet1` 的可读工作簿）⇒ 「不是工作簿」这一档**必须在 read 之前**用魔数闸判
   （只放 ZIP `50 4b 03 04` / OLE2 `d0 cf 11 e0` / 以 `<` 开头的 HTML 伪 Excel），
   否则一个改错后缀的文件会被**安安静静画成一张表**。抛错之后只剩两类：
   文案里含 `password` / `encrypt` ⇒ 「加密」（**尽力而为**：社区版解不开加密文件，
   0.20.3 的 `write({password})` 实测**没有真加密**，因此这一档**造不出可复现的夹具**，
   ⛔ 别把它写成"已验证"）；其余一律「结构坏了」。
3. **尾巴统一一句「文件本身仍可下载」**：解析失败不影响下载 —— 用户手里那件事
   （拿到文件）始终有一扇门。

---

## 6. 呈现细节

### 6.1 网格长什么样

```
┌ 页签： [Sheet1] [Sheet2] [Sheet3]            ← 工作表 ≤ 20
├ 提示条（一条，按情形二选一：正常 / 截断）
└ ┌───┬────┬────┬────┐
  │   │ A  │ B  │ C  │   ← 列表头（按 !ref 起点，可能从 B 起）
  ├───┼────┼────┼────┤
  │ 1 │ 姓名│ 金额│ 日期│   ← 行号 = Excel 里的真实行号
  │ 2 │ …  │ …  │ …  │
```

- **列标 + 行号**就是用户说的"位置信息"：用 `!ref` 的起点算偏移（范围从 `B3` 开始
  就从 B、3 开始标），⛔ 别一律从 A1 起标（那会在"看起来对"的同时说假话）。
- 数字 / 日期走 `sheet_to_json(ws, { header: 1, raw: false, defval: '' })`：
  `raw: false` 拿的是单元格**显示文本**（`w`）⇒ 日期按单元格格式、百分比/千分位
  都是 Excel 里看到的那个样子。⚠️ 代价：拿不到类型 ⇒ 不做数值右对齐（见 §6.4）。
- **合并单元格**：只有左上角那一格有值，其余为空 —— 这是"不还原合并"的直接后果，
  在提示条里已经说了。
- **公式**：只显示**缓存值**；没有缓存值（有些导出工具不写）就显示空。⛔ 不做重算。

### 6.2 安全（这条是红线）

- 单元格一律 **`{{ }}` 插值**渲染，`SheetPreview.vue` 里 **0 处 `v-html`**。
  上传的 xlsx 里一个 `=HYPERLINK(...)` 或 `<img onerror=…>` 字符串，必须原样显示成
  **文本**，⛔ 不能变成元素。执行级检查里有一条专门喂这种值（§7.3 ⑧）。
- 不开 `dangerouslySetInnerHTML` 同类物，不把单元格值拼进 `class` / `style`。
- CSP 不动：分块从 `/agent-dist/` 同源加载，`script-src 'self'` 已覆盖。
- ⛔ **不用 Web Worker**（v1）：CSP 里**没有 `worker-src`**，按规范回落到
  `script-src 'self'` ⇒ 同源 worker **文件**可以、`blob:` worker **不行**；
  而 Vite 的 worker 产物在 `vite build --ssr`（烟测那条链）里会多一层风险。
  代价是解析期间主线程会卡一下 —— 用 `sheetRows` + 10MB 闸把它压在可接受范围，
  并把"卡顿"登记进浏览器验证（§7.5）。

### 6.3 样式（只加一组，⛔ 不碰别处）

```css
.pv-sheet          /* flex 列，吃满 .fl-preview 剩余高度 */
.pv-sheet-tabs     /* 页签条：复用 .tk-btn 的视觉语言，选中态用 --c-accent */
.pv-sheet-note     /* 提示条：复用 .pv-note 的排版 */
.pv-sheet-wrap     /* overflow:auto；横竖都能滚 */
.pv-sheet table    /* border-collapse: separate; 细边框用 --c-border-light */
.pv-sheet thead th /* position: sticky; top: 0；底色必须 --c-surface-alt（⛔ 与卡底同色 ⇒ 滚动时表头"消失"） */
.pv-sheet .rn      /* 行号列：sticky left，同底色，右对齐，--c-text-muted */
.pv-sheet td       /* max-width 由列数决定；white-space: pre-wrap; word-break: break-word */
```

🔴 **sticky 表头的底色必须与卡片底色不同**（本仓在 TracePanel 四枚砖上栽过：
同 token ⇒ 静默看不见）。⚠️ **⛔ 不写死 hex**：深浅两套主题都要能看，
只用主题 token。

### 6.4 明确不做（免得被当成 bug 报回来）

颜色/字体/列宽/行高/边框样式/条件格式/数据条/批注/筛选/冻结窗格/图表/图片/
超链接可点/单元格编辑/公式重算/数值右对齐/排序/搜索/复制为区域 —— **全部不做**。
这些要么需要样式引擎（SheetJS CE **不解析样式**），要么是另一个产品。

---

## 7. 闸门清单（这一批的主要成本）

### 7.1 结构判据（`checks/filesview_struct_check.js`，新增 **Ⓕ26 ~ Ⓕ33**）

**已落地**：断言 Ⓕ26~Ⓕ33 与变异 F34~F39 都进了
`checks/filesview_struct_check.js`，Word 那半的 Ⓕ34~Ⓕ38 与变异 F40~F44 也在同一份里
（实跑 **101** 条全绿，两批共十一条变异逐条 `--only` 实测如期红、
逐字节还原、还原后复跑全绿）。

| 新断言 | 钉什么 | 为什么它会假绿 |
|---|---|---|
| Ⓕ26 | `preview()` 里有 `xls`/`xlsx` 分支，且在文本兜底**之前** `return` | 只 grep `xlsx` 会命中注释/白名单常量 |
| Ⓕ27 | 该分支走 `app.attachmentBlob`，**0 处**自拼 URL、**0 处** `?inline=1` | 拼错路径的表现是 404，看着像"文件被删了" |
| Ⓕ28 | 模板里 `pv === 'sheet'` / `'sheetbad'` / `'sheetbig'` 三档**各自独立**，且都在 markdown 兜底**之前** | 顺序错 = 一段永远看不见的代码 |
| Ⓕ29 | `sheet.js` 是 `await import(...)` 出现在 `preview()` **函数体内**，文件顶部 import 列表里**没有**它 | "文件里出现过 import"恒真 |
| Ⓕ30 | `SheetPreview.vue` **0 处** `v-html`；单元格用插值 | 这条是安全红线，必须单独一条 |
| Ⓕ31 | 五个上限常量存在且等于 §4 的值；`sheetRows` 比行上限**多 1** | 少这个 +1 就判不出"还有更多" |
| Ⓕ32 | 截断提示、加密/损坏提示、`sheetbig` 提示、正常提示**四条文案**逐字在源码里 | 文案是契约（用户看到的就是这几句） |
| Ⓕ33 | 顶部 `v-if="!sel"` 的提示已提到 Excel 按单元格排（含列标与行号） | 不改的话用户仍然以为"只有文字" |

**Word 那半（2026-10-25 同日落地，§10 拍板 `docx-preview`）**：

| 新断言 | 钉什么 | 为什么它会假绿 |
|---|---|---|
| Ⓕ34 | `preview()` 里有 `ext === 'docx'` 分支、排在文本兜底**之前**、走 `app.attachmentBlob`、且 **`ext === 'doc'` 不许被并进来** | `.doc`（97-2003）是 OLE2，docx-preview 只认 zip ⇒ 并进来等于让老 Word 从"能看文字"退化成"排不出来" |
| Ⓕ35 | 图标 `iDocBad` / `iDocx` 都存在且**不同形**、都在 `iPvMd` 之前；模板里有 `<DocxPreview` | 图标撞形 = 坏文件与好文件在列表里长得一样 |
| Ⓕ36 | 顶层 import **没有** `docx-preview`（必须 `await import`）、`useBase64URL: true`、有 `alive` 闸与卸载清容器 | 静态 import ⇒ 每个进这一屏的人多下 51 kB；blob URL ⇒ 切一次文件漏一批撤销不了的 URL |
| Ⓕ37 | 四句文案逐字在（两档失败标题 / 坏后缀原因 / 正常版说明） | 文案是契约：说成笼统的"解析失败"，用户分不清该重传还是该改后缀 |
| Ⓕ38 | 未选中文件时那句提示写了 Word 会**按版式**排出来 | 提示里不说，用户下一次还是先下载再看 |

### 7.2 变异（`MUTATIONS`，Excel 新增 **F34 ~ F39**、Word 新增 **F40 ~ F44**，每条配自己的红节点）

1. **F34**：把 Excel 分支挪到文本兜底之后（Ⓕ26 红）
2. **F35**：`attachmentBlob` 换成自拼 URL + `?inline=1`（Ⓕ27 红）
3. **F36**：`sheetbad` 并进 `error`（Ⓕ28 红 —— 这条是最容易"顺手合并"的一次改坏）
4. **F37**：`sheet.js` 改成顶部静态 import（Ⓕ29 红）
5. **F38**：`SheetPreview` 的单元格从 `{{ }}` 改成 `v-html`（Ⓕ30 红）
6. **F39**：删掉截断提示那句文案（Ⓕ32 红 —— 注意是**文案**，不是 `v-if`：
   把 `v-if` 改成 `false` 只让提示消失，源码里的九个字还在，Ⓕ32 照样绿）。

Word 那半（同日新增，逐条实测红 + 还原后复跑全绿）：

7. **F40**：docx 分支的 `if (ext === 'docx') {` 改成 `if (false) {`（Ⓕ34 红）
8. **F41**：条件扩成 `ext === 'docx' || ext === 'doc'`（Ⓕ34 红 —— 老 `.doc` 会被
   送进只认 zip 的解析器，"能看文字"变成"排不出来"）
9. **F42**：`DocxPreview` 里改成静态 import（两处编辑：顶层 import + 删掉 `await import`；
   Ⓕ36 红）
10. **F43**：`useBase64URL: true` 改 `false`（Ⓕ36 红 —— 图片退回 blob URL）
11. **F44**：`pv.value = 'docbad'` 改成 `'error'`（Ⓕ35 红 —— 两档失败态合并）

⚠️ 变异装置纪律：一次 `scripts/mutate.py --only F34` 级别地跑，⛔ 不整份全量；
`MUTATIONS` 里 red node 一律写**五元组**（`(name, file, [(old,new)], [red nodes])`）。

### 7.3 执行级检查（**新建** `checks/sheetpreview_smoke_check.js`）

照 `filesview_render_smoke_check.js` 的机巧（`src/` 整树复制到 `os.tmpdir()` +
**软链 `node_modules`** + `vite build --ssr`），但**不需要**桩 `fetch`——
这一层全是纯函数与纯展示：

1. 用 `require('xlsx')` **造**夹具（不是读仓库里的二进制夹具）：
   2 张表 × 3 行 × 4 列、含一个日期、一个超长格、一个 `=A1&B1` 公式；
2. `build` 出 `src/lib/sheet.js` 与 `src/components/SheetPreview.vue`；
3. 走**真解析**：`XLSX.write` → Buffer → `parseSheetBuffer` → 断言模型；
4. `createSSRApp` + `renderToString(<SheetPreview :model>)` → 断言 HTML。

| # | 断言 | 对照（防假绿） |
|---|---|---|
| ① | 两处构建都成功（`--ssr` 打 `sheet.js` 与 `SheetPreview.vue`） | 失败就整条记红，⛔ 不记"跳过" |
| ② | 真解析出 **2 张表**，第一张 `3 行 × 4 列` | — |
| ③ | 渲染出列标 `A B C D` 与行号 | — |
| ④ | 日期格渲染成**格式文本**不是序列号（实测 `2026-10-25`） | 比较值逐字，⛔ 不比"像不像日期" |
| ⑤ | 单元格值 `<img src=x onerror=1>` ⇒ 渲出来的 HTML 里是**转义文本**、⛔ 不是元素 | 这条守 §6.2；少了它，`v-html` 变异只靠静态断言 |
| ⑥ | 空工作表 ⇒ 「这张表是空的」，且**不**出现"解析不了" | 零工作表的形状单独一条（写不出 Buffer ⇒ 直接喂手拼的 workbook 对象） |
| ⑦ | 300 行夹具 ⇒ 只渲 200 行且提示里有「共 300 行」 | 再跑一份 3 行的，**不**出现提示（阳性/阴性成对） |
| ⑧ | 截断的 zip ⇒ `SheetParseError(kind=corrupt)` 且文案非空；**乱码 ⇒ `not-workbook`** | ⑧b 同时证明 **SheetJS 自己会放行**乱码（`swAllowed=true`）⇒ 魔数闸不是摆设 |
| ⑨ | 超过字节上限 ⇒ `too-large`，文案里含 `10 MB` | 与"解析失败"分开（**没试** ≠ **试了不成**） |
| ⑩ | 多表页签与行号列真的渲出来了 | 只断言"模型里有 2 张表"不够 —— 模板没接上时模型照样对 |

⚠️ **加密那一类没有执行级断言**：0.20.3 的 `write({password})` 实测**没有真加密**
（产物与未加密那份字节长度完全一致），社区版也解不开带密码的文件 ⇒ **造不出夹具**。
它只做"尽力而为"的文案分流，`sheet.js` 里已注明 ⛔ 别当成已验证。

⚠️ 这份检查是**第 26 份脚本**（实跑 **15** 条 / 6 条变异），四个计数点必须同改（§7.4）。

### 7.4 计数与产物（⛔ 别在旧数上加减）

- 断言 **1449 → 1472 → 1477**（实测：Excel 那批 `filesview_struct_check.js` 88→**96**
  + 新增 `sheetpreview_smoke_check.js` **15**；Word 那批同一份 96→**101**（Ⓕ34~Ⓕ38），
  其余 25 份没动；`run_all.js` 的 `EXPECTED` 逐份自洽、跑出来
  `26 个结构检查全绿 · 断言实测合计 1477 条`）。
  四处同步：`checks/run_all.js:8` 抬头、`run_all.js` 末尾 `EXPECTED` 表、
  `checks/README.md:8`、`.github/workflows/ci.yml:97`。
- 脚本数 **25 → 26**（同上四处里写明"二十五个"的那几处）。
- 变异 **实测 824 / 26 份**（= Excel 的 819 + Word 的 5；按
  `node checks/mutate.js --list` 抬头、**只对本 `CHECKS` 那 26 份**逐份相加；
  ⛔ 全扫 `checks/*.js` 会把三份 `*_layout_probe` 也算进来，多出 17 条；
  ⛔ 别按缩进 grep、⛔ 别在旧的 802 上做加法 —— 那个数逐批累加时已经漂了）。
- 🔴 连带修了一处**装置自身**的假红：`filesview_render_smoke_check.js` 原先逐字匹配
  `import { ref, onMounted } from 'vue'`；这一屏在 Word 那批多引入了 `shallowRef`
  ⇒ 替换当场落空 ⇒ `onServerPrefetch` 未定义 ⇒ 烟测六条一起红。判据改成
  "那条 `from 'vue'` 的 import 里**有** `onMounted` 并换掉它"，仍要求命中。
- ⚠️ 顺带改了一条**既有**判据：`step2b_struct_check.js` 的 ⑥ 原来是
  `dist/js` **只能有一个**产物，加上懒分块后它必然红；现在按**引用图**判
  （每个 `.js` 必须被 `index.html` 或另一份产物提到）—— 残留的旧哈希文件照样红
  （已手工放一份 `stale.ABC123.js` 实测变红，删掉后复绿）。
- `package.json` / `package-lock.json` / `src/octoever/static/agent-dist/` **一起提交**
  —— `ci.yml:122-127` 那条 diff 闸会逐字节比产物。
- 收尾自查：`node checks/run_all.js` 全绿 ≠ pytest；本批**不涉及 `.py`**，
  ⛔ 不跑 pytest（`css-scale-five-red-at-head` 那 5 条与本批无关，也别顺手碰）。

### 7.5 浏览器验证（登记进 `docs/pending-browser-verification.md`）

- **#281** 真实 `.xlsx`：列标/行号/日期/多表切换/横向滚动时表头贴顶
- **#282** 三份坏样本：加密 / 损坏 / >10MB —— 三种文案各自对得上
- **#283** 单元格里有 HTML 字符串 ⇒ 显示成文字（安全）
- **#284** 解析 5MB 级工作簿时主线程卡顿的实际体感（决定要不要二期上 worker）
- **#285** 深浅两套主题下 sticky 表头是否可见（§6.3 那条同色陷阱）
- **#286** 真实 `.docx`：字号/段落/图片/表格与 Word 里对得上（分页是近似的，如实登记差异）
- **#287** `.docx` 改成别的后缀 / 内容损坏 ⇒ 两档失败文案各自对得上；`.doc` 仍走文字那档
- **#288** 深色主题下页面可读性 + 长文档滚动/打印的实际观感

---

## 8. 工时与风险

| 项 | 人日 |
|---|---|
| 依赖接入（选源 + 锁文件 + 构建验证 + 体积实测） | 0.5 |
| `lib/sheet.js`（解析 / 归一 / 三分类 / 上限） | 0.5 ~ 1 |
| `SheetPreview.vue` + `agent.css` 一组规则 | 0.5 |
| `FilesView` 接线（状态机 / 三档模板 / 提示文案） | 0.5 |
| 结构判据 8 条 + 变异 6 条 + **新建执行级检查 9 条** | 1 ~ 1.5 |
| 四处计数 + `npm run build` + 产物入库 + 浏览器验证登记 | 0.5 |
| **合计** | **3.5（区间 2.5 ~ 4.5）** |

| # | 风险 | 缓解 |
|---|---|---|
| R1 | CDN 源在构建机上不可达 ⇒ `npm ci` 断 | 先在该机器上验一次；不接受就改 `read-excel-file`（丢 `.xls`） |
| R2 | 解析期间主线程卡顿（大表） | 10MB 闸 + `sheetRows`；卡顿登记 #284，worker 推二期 |
| R3 | 假绿：结构与执行两套检查都"看着对" | 每个新断言配红色变异；执行级检查必须成对阳性/阴性对照（⑤⑥⑦） |
| R4 | 产物没入库 ⇒ CI 闸红 | 收尾固定动作：`npm run build` + `git status` 看 `agent-dist` |
| R5 | 与 `FilesView` 既有四档撞车（顺序错） | Ⓕ28 钉顺序；变异 F34 是它的红节点 |
| R6 | 用户以为"预览 = Excel" | 界面文案 + 本稿 §6.4 的"不做"清单写进提示条 |

---

## 9. 明确不做

- ⛔ 不做 PDF / Word / Excel 之外的其它格式（Word 见 §10，已单独一批落地；
  `.doc` 明确留在文本预览那档）
- ⛔ 不做样式还原、合并单元格还原、图表、图片、条件格式、批注
- ⛔ 不做编辑 / 排序 / 筛选 / 搜索 / 复制为区域
- ⛔ 不做虚拟滚动、不做 Web Worker（v1）
- ⛔ 不动后端、不动上传白名单、不动 `INJECT_MAX_CHARS` / `PREVIEW_MAX_CHARS`
  （**预览是显示面，对模型看到的提示词一个字节都不变**）
- ⛔ 不改 `.csv`（它本来是文本档，按文本预览就对）
- ⛔ 不碰 `extraction.css` / `app.css` / 爬虫样式

---

## 10. Word 那一半（**已落地**：按原样渲染，2026-10-25）

用户拍板：**按原样渲染**（不是"语义 HTML 就够"）。选型与实测：

| 路线 | 效果 | 实测体积（esbuild 打包 + gzip） |
|---|---|---|
| `docx-preview@0.4.1`（Apache-2.0，唯一依赖 `jszip`） | docx → 近似**分页**的 HTML，字号/段落/图片/表格对得上 | **175,111 B / 51,166 B gzip** ✅ 选它 |
| `mammoth@1.13.0`（BSD） | docx → **语义** HTML（干净但丢样式） | 322,396 B / 100,051 B gzip |

⇒ 推翻"mammoth 更轻"的直觉：**保真度更高、体积还小一半**。
真 `npm run build` 的产物：`js/docx-preview.CoKbfm2X.js` **175.01 kB / gzip 51.31 kB**，
与入口包（405 kB）和 Excel 那块（367 kB）各自独立。

落点（与 Excel 同形，⛔ 没有新端点、没有 `.py` 改动）：

- `components/DocxPreview.vue`：**纯渲染器**，`renderAsync(buf, host, host, {…})`；
  取字节、状态机、失败文案都在 `FilesView`。
- `FilesView.preview()` 新增 `docx` 分支（在 Excel 分支之后、文本兜底之前）：
  先取 `app.attachmentBlob` → 判 ZIP 魔数（`50 4b 03 04`）→ `pv = 'docx'`；
  魔数不对 ⇒ `docbad`（"后缀对、内容不对"）。新状态 `docx` 与失败档 `docbad`，
  **五档不能合并**（`none` / `error` / `sheetbad` / `sheetbig` / `docbad`）。
- `agent.css` 只加 `.pv-docx*` 一组：把 docx-preview 自带的灰底/白纸/阴影压成
  `transparent`（选择器特异性 3 类 > 它自带的 2 类，**不用 `!important`**、
  不写死颜色 ⇒ 深浅两套主题跟着走，且不触 `test_文字色只准走_token_或白`）。

三条**刻意的**边界：

1. 🔴 `.doc`（97-2003，OLE2）**不进这一档**：docx-preview 只认 zip。并进来等于让老 Word
   从"能看文字"退化成"排不出来" ⇒ 继续走文本预览（Ⓕ34 钉着、F41 是它的红节点）。
2. `useBase64URL: true`：图片走 `data:`（CSP 的 `img-src` 已含 `data:`），
   ⛔ 不用 blob URL —— 这一屏没有任何地方能撤销它们，切一次文件漏一批。
3. 页眉/页脚/脚注/尾注**不渲染**（在侧栏里读不出来，只白占高度）；分页是**近似的**，
   界面文案如实写"要一模一样请下载"。

⚠️ **没有执行级烟测**：本仓没有 jsdom，`renderAsync` 要真 DOM ⇒ 这一半只有结构判据
（Ⓕ34~Ⓕ38）与变异（F40~F44）。渲染出来到底像不像，**只能靠浏览器** ⇒ #286~#288。
⚠️ 本批**没有 `.py` 改动**（不用重启）；改了 `.vue` / 新增 `docx-preview` 依赖
⇒ **产物已重建、必须入库**。
⚠️ 本批断言 1472→**1477**、变异 819→**824**（§7.4 有逐份实测口径）。

---

## 11. 三个岔路口（**均已拍板**）

1. **依赖来源**：SheetJS 0.20.3 走 `cdn.sheetjs.com` tarball（推荐），
   还是换 `read-excel-file`（npm 干净，但**丢 `.xls`**）？
   ⇒ 已按推荐落地（`.env`/锁文件里钉死版本）。
2. **上限**：10 MB / 200 行 / 40 列 / 20 张表 —— 够不够？（都是常量，改起来只动一处，
   但契约文案与判据要跟着改）⇒ 已按此落地（Ⓕ31 钉着）。
3. **定位**：接受「结构还原、样式不还原」并在界面上明说吗？
   ⇒ Excel 接受；Word 另行拍板走**按原样渲染**（§10，docx-preview）。
