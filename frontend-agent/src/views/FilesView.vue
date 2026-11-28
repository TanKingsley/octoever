<template>
  <div class="files-view">
    <h2 class="page-title">文件</h2>
    <!-- 🆕 2026-11-26（客户侧可用性批）：合并三段为两句，去掉「对话里上传的附件」
         这种解释性插入语（用户知道自己上传过什么）。 -->
    <p class="page-intro">
      你在这个空间里<strong>传过和导出过的</strong>文件，每一条都能<strong>下载回原样</strong>。
      <span class="tk-dim">只显示你自己的 —— 看不到别的空间或别人传的文件。</span>
    </p>

    <!-- 🔴 **不要"顺手加个上传按钮"**：附件的作用域是**会话级**（它是"这次对话挂着
         的文件"）。从这一屏上传就得先**凭空建一条线程**，而那条线程在这一屏里
         **不可见**（这一屏按用户列、不按会话）—— 用户会看到一份文件出现，
         却不知道它属于哪次对话，下次提问也不会带上它。上传的入口是对话屏。
         🆕 2026-10-07：那颗「刷新」与那句「在「对话」里上传文件…」**整条撤下**（用户
         要求）：那句话与页头那段说明、以及空态里那句「去「对话」里把一份文档拖进…」
         **三处说同一件事**。"这一屏没有上传入口"因此改由**空态那句用户可见的话**兜着。
         ⚠️ 撤下的不只是装饰：「刷新」是**读取失败之后唯一的重试出口** —— 它搬去了
         下面那张失败横幅里那颗「重试」，⛔ 别顺手一起删掉。
         ⚠️ `v-if` 里那句 `state !== 'error'`：失败时 `err` 与横幅里那句是**同一句话**，
         同时显示就是把它说两遍。横幅归读取失败，这一条归"已删除：xxx"与删除失败。 -->
    <div v-if="(note || err) && state !== 'error'" class="tk-bar">
      <span v-if="note" class="tk-note">{{ note }}</span>
      <span v-if="err" class="tk-note err">{{ err }}</span>
    </div>

    <div v-if="state === 'loading'" class="empty-fill">
      <span class="tk-spin" style="width:14px;height:14px"></span>
      <div style="margin-top:10px">正在读取文件…</div>
    </div>

    <!-- 🔴 `ok=false` ≠ 没有文件（`stores/app.js::listMyFiles` 那段）。
         两者合成一个空态的话，数据库抖一下界面就说「你还没有文件」——
         那是句**假话**，用户据此以为自己传丢了。 -->
    <div v-else-if="state === 'error'" class="chat-banner err" style="margin:0;">
      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
      <div><b>读取失败</b><br>{{ err }}</div>
      <!-- 🆕 2026-10-07：顶上那颗「刷新」撤下之后，**这里是唯一的重试出口**。
           🔴 ⛔ 别当装饰删掉：没有它，读失败之后用户能做的只剩"切走再切回来"，
           而上面那句「请稍后重试」就成了一句**没有出口**的话 —— 界面看着照样完整。 -->
      <button class="tk-btn fl-retry" @click="load()">重试</button>
    </div>

    <div v-else-if="!rows.length" class="empty-fill">
      <div class="empty-ico" v-html="Icons.folder"></div>
      <div class="eh">还没有文件</div>
      <div class="es">去「对话」里把一份文档拖进输入框上方的那一条，或者让模型
        「把结果导出成 docx」—— 两种都会出现在这里。</div>
      <button class="tk-btn primary sm empty-act" @click="app.activeTab = 'chat'">去对话</button>
    </div>

    <template v-else>
      <!-- 🔴🆕 2026-10-07：**两栏** —— 左边那一列还是原来的行列表（占 1/4），右边是预览（3/4）。
           （用户：「文件点击一下，在该页面右侧 3/4 的区域显示预览效果」。）

           ⚠️ `.fl-rows` 与它里面的每一行**刻意不重新缩进**（照 `ChatView` 里那条同类注释）：
           `filesview_render_smoke_check.js` 里那一整套变异（R6/R7/R8/R9/R10/R11/R12）
           的锚点是**逐字节**匹配这些行的 —— 改缩进它们就**找不到锚点**，
           而装置据此报的是"这条变异没红"（`false-green-test-traps` 第 33 条的同族：
           红的不是它，或者干脆不红）。⇒ 要动这一块，先去看那些锚点。

           ⚠️ 两栏靠 CSS 的 `.fl-split{display:flex}` 排（窄屏折成一栏，见 agent.css）；
           ⛔ 别为了"缩进好看"给它换一层包裹 —— 那是零收益、纯风险的一次重排。 -->
      <div class="fl-split">
      <div class="fl-rows">
        <div v-for="r in rows" :key="r.id" class="fl-row">
          <!-- 🔴🆕 2026-10-07：按**后缀**挑字形（此前写死 `Icons.doc`）—— 一份 PDF、
               一张图、一个表格在这一列上原本长得**一模一样**，而"这是个什么文件"
               正是用户扫这一列时唯一要看的东西。
               ⚠️ 映射走 `lib/filetype.js`（与对话屏的附件 chip **同一份**，⛔ 别在这一屏
               再写一张表：两处各写一份的话，将来一处加了新后缀、另一处没跟着加，
               同一种文件在两个屏上长得不一样，而两边都看着对）。 -->
          <span class="fl-ico" v-html="attIcon(r.ext)"></span>
          <!-- 🔴🆕 点击选中挂在**这一层**（名字 + 那几行说明），⛔ 不是整个 `.fl-row`：
               右边那两颗按钮（下载 / 删除）是 `.fl-main` 的**兄弟** ⇒ 点它们不会顺带
               把这一份选中。⚠️ 挂在 `.fl-row` 上则必须给按钮加 `@click.stop` ——
               而那一行的 `<a …download>下载</a>` 是冒烟检查变异 R11 的**逐字节锚点**，
               碰它 = 那条变异失效。挂这里两个问题一起没有。 -->
          <!-- 🆕 2026-11-07（全局 UI 批 4）：主从两栏的行**键盘可达** —— 键盘用户此前在这一屏
               只能 Tab 到下载/删除两颗按钮，选不中「右边预览哪一份」。
               形状照报告屏 `.rpt-tr`（`role="button"` + `tabindex="0"` + `@keydown.enter`），
               ⛔ 不新发明交互约定；焦点环见 `.fl-main:focus-visible`（`agent.css`）。 -->
          <div class="fl-main" :class="{ sel: sel && sel.id === r.id }"
               role="button" tabindex="0" @click="pick(r)"
               @keydown.enter.prevent="pick(r)">
            <!-- 🆕 2026-10-07：**哪几份是新的**。
                 侧栏角标只回答了"有没有"，回答不了"是哪一份" —— 而后者才是用户
                 点进来要的东西（一列文件名里认不出哪份是刚导出的）。
                 🔴 标记放在**名字里面、文字之前**（⛔ 不是另起一行、也不是放名字后面）：
                 · 另起一行 ⇒ `.fl-main` 是竖排的，会多出一行空档；
                 · 放名字后面 ⇒ 这个名字正好被 `text-overflow:ellipsis` 截断时，
                   标记跟着一起被吃掉 —— 而**长文件名恰恰是最需要标出来的**那种。
                 放前面则无论名字多长都看得见。
                 ⚠️ `.fl-name` 那三条（`nowrap` / `overflow` / `ellipsis`）**一个字没动**
                 —— 它们被 Ⓩ2 与变异 Z3 钉子。🆕 后缀药丸进来之后它成了 flex 子项，
                 `flex:1;min-width:0` 写在**另一条规则**里（`.fl-top .fl-name`）：
                 ⛔ 别把那两句并进 `.fl-name{}` —— 那个声明块是 Z3 的**逐字节锚点**，
                 并进去 = 那条变异找不到原文（装置报"没红"，而实际是**装置失效**）。
                 🔴 只在**这一次访问**里标：`newIds` 是进屏那一刻算的（见 `load()`），
                 水位同时被推走 ⇒ 刷新之后它们就是"看过的"了，标记也该没。 -->
            <!-- 🆕 2026-10-07：名字那一行**自己是一条 flex**，尾巴上挂后缀药丸
                 （用户：「左侧文件列表，右上角加一个文件后缀的药丸标识」）。
                 🔴 药丸与名字**必须同一条 flex**：`.fl-name` 是 `nowrap` + `ellipsis`，
                 药丸当它的**兄弟**才会被挤到右边；放进 `.fl-name` 里面就是"跟着文件名
                 一起被截掉"（那正是这一格最不该消失的时候）。
                 ⚠️ 为什么不是 `position:absolute` 钉在右上角：`.fl-main` 是 `flex:1`、
                 名字盒子一直伸到行的右沿 ⇒ 绝对定位的药丸会**压住文件名的尾巴**，
                 而右上角本来就没有空位（那一行的高度是名字撑出来的）。
                 走 flex 则是"让名字自己让位"，不用给谁加 `padding-right` 硬凑。 -->
            <div class="fl-top">
              <div class="fl-name" :title="r.filename"><span v-if="newIds.includes(r.id)" class="fl-new">新</span>{{ r.filename }}</div>
              <!-- ⚠️ 空后缀 ⇒ `v-if` **不渲染**（⛔ 不是渲染一个空药丸）：
                   服务端给的后缀是白名单校验的产物，正常总有；真缺了时一个空底色块
                   会让人以为是"这份文件有问题"。 -->
              <!-- 🆕 2026-10-07：药丸**按类型上色**（用户：「文件类型标识符号，加点颜色
                   样式啥的」）。`:class` 绑的是 `attKind(r.ext)`（`pdf`/`doc`/`sheet`/
                   `image`，认不出的回落到**空串** ⇒ 走 `.fl-ext` 那条中性底色）。
                   🔴 色族**从同一个 `attIcon` 现推**（见 `lib/filetype.js`）⇒ 药丸的颜色
                   与左边那枚字形**结构上不可能**说两件事，⛔ 别在这一屏另写一张颜色表。 -->
              <!-- 🔴🆕 2026-11-07 等高：状态改成**徽标**挂在这一行里（⛔ 不再各占一行）——
                   多一行就是行高不等（用户：「左栏每一张卡片是不是可以同等高度」）。
                   顺序：名字 | 解析失败 | 后缀药丸（药丸仍在最右，位置没变）。
                   🆕 2026-11-07（用户：「我觉得不需要这个标识」）：原先这里还有一枚
                   `.fl-detached`「已卸下」—— **整条撤下**。卸下与否在对话屏的附件条上
                   就看得见；`detached_at` 仍由服务端返回，它管的是"模型还读不读这份"，
                   ⛔ 不是这一屏要展示的东西。 -->
              <span v-if="r.status !== 'ready'" class="fl-bad"
                    :title="r.error || '这份文件没有解析成功（内容这轮用不了，但文件本身能下载）'">解析失败</span>
              <span v-if="extLabel(r)" class="fl-ext" :class="attKind(r.ext)">{{ extLabel(r) }}</span>
            </div>
            <div class="tk-dim fl-meta">
              <span>{{ sizeText(r.size_bytes) }}</span>
              <span> · {{ timeText(r.created_at) }}</span>
              <span> · 会话 {{ shortId(r.conversation_id) }}</span>
              <span v-if="r.text_chars"> · 解析出 {{ r.text_chars }} 字</span>
            </div>
            <!-- 🔴🆕 2026-11-07 等高：「解析失败」那一行**搬进**上面那条 `.fl-top`
                 当徽标（见那里）。必须跟着走的事：服务端那句 `error` **原文**仍在
                 `:title` 里 —— 悬停可读，而且烟雾测试 ⑤ 是在 HTML 里逐字找它的
                 （⛔ 不是"只画一个标记把原因丢了"）。
                 ⚠️ 再占一行 = 行高不等（这一批要消掉的正是它）。 -->
          </div>
          <a class="tk-btn" :href="app.attachmentUrl(r.conversation_id, r.id)" download>下载</a>
          <!-- 🆕 2026-11-07 分享（用户：「所有的文件，都加上一个分享的按钮，可以设定分享的时间」）。
               🔴 点开的是**页内浮层**（`Teleport` 到 body），⛔ 不弹 `prompt()` /
               ⛔ 不做成"点一下就生成链接"的两步：时长是这次分享的**条件**，必须先选。
               ⚠️ 它排在下载与删除之间：删除永远是最后一颗（危险动作贴边）。 -->
          <button class="tk-btn" :class="{ on: shareOf === r.id }" title="生成一条可指定有效期的只读链接"
                  @click="openShare(r)">分享</button>
          <!-- 🔴 武装态挂在**同一颗按钮**上（照 `ConversationList.vue` 那套），
               ⛔ 不是旧版的 `v-if`/`v-else` 换节点 + `@blur` 清态。
               旧版两个症状，方向相反：① 换节点（Vue 给 `v-if`/`v-else` 的分支各带一个
               key）会让**刚被点中的那颗**离开文档 ⇒ 焦点丢失 ⇒ `@blur` 在同一帧里把
               刚点亮的武装态清回去，屏上什么都看不见 —— 用户报的就是「点删除不生效」；
               ② macOS Safari 点按钮**不给焦点** ⇒ 反过来永远清不掉。两条都不是"浏览器
               脾气"能兜住的，⇒ 一颗按钮、只用 `:class` + 文案切换，只在**明确动作**上清态
               （点别的行 = `pick()`，列表重拉 = `load()`，删成功 = `doDelete()`）。 -->
          <button class="tk-btn danger" :class="{ armed: armed === r.id }"
                  :title="armed === r.id ? '再点一次即删除（文件本身与解析产物一起删）'
                                        : '删掉这份文件（文件本身与解析产物一起删）'"
                  @click="onDeleteClick(r)">{{ armed === r.id ? '确认删除' : '删除' }}</button>
        </div>
      </div>
      <!-- ── 右栏：预览（点左边任意一份）───────────────────────────────────
           🔴 **三种格式三条路，如实分开**（⛔ 不是"一律当文本排一遍"）：
             · **PDF** —— 浏览器自带的阅读器（`<iframe>` + **`?inline=1` 的同源 URL**）
               ⇒ **原样**；
             · **图片** —— 原字节（`<img>` + blob）⇒ **原样**；
             · 🆕 **PPT（.pptx）** —— 服务端先转成 PDF（`utils/office_render.py`），
               再挂上面那条阅读器 ⇒ **版式对得上**（动画/切换没有）；转不出来就退回文字；
             · **其余**（docx / xlsx / md / txt / csv…）—— 服务端解析出的
               **文字**，按 Markdown 重排 ⇒ **结构对得上、版式不是原样**，
               顶上一句如实说明（见脚本里那段注释）。

           🔴🔴 **PDF 挂的是 `app.attachmentInlineUrl(…)`，⛔ 不是 blob、也⛔ 不是
           `app.attachmentUrl(…)`**：裸的下载 URL 带 `Content-Disposition: attachment`
           ⇒ `<iframe>` 拿到它**不渲染、直接触发下载**；而把字节取回来变 blob 那条路
           真机上**被浏览器拒了**（Chrome：「该内容被屏蔽了。请联系网站所有者以解决
           此问题。」）—— blob 文档会继承本页 CSP，而本页 CSP 有
           `frame-ancestors 'none'` + `object-src 'none'` ⇒ 那个 PDF 自己拒绝被嵌。
           ⇒ 用**同源**的内联 URL（两条一起才行）。完整交代见 store 的
           `attachmentInlineUrl` docstring，⛔ 别再改回去。 -->
      <div class="fl-preview">
        <div v-if="!sel" class="pv-hint">
          点左边任意一份，这里显示它的内容。<br>
          PDF 与图片按原样显示；<b>Excel 表格按单元格排出来（带列标与行号，多张表可切换）</b>，
          颜色、合并单元格、图表不会还原；<b>Word（.docx）按版式排出来</b>
          （字号、段落、图片与表格对得上，分页是近似的）；<b>PowerPoint（.pptx）按幻灯片
          排出来</b>（服务端先转成 PDF，动画与切换不会保留）；其余文档按文件里的文字重排
          （标题 / 列表 / 表格对得上，字体与页边距不会一样）—— 要看原样请下载。
        </div>
        <template v-else>
          <div class="pv-head">
            <div class="pv-title" :title="sel.filename">{{ sel.filename }}</div>
            <!-- 🆕 2026-11-07 页内编辑（只有 .md / .txt，见 `canEdit`）。
                 🔴 编辑态下这两颗**替换**掉「编辑」—— 保存 / 取消就摆在刚才那颗的位置上，
                 ⛔ 不另开一行（头部的宽度是文件名 + 下载的，多一行会把标题挤没）。
                 ⚠️ 「取消」在有改动时才变红并需要第二击（`armedCancel`）；
                 没有改动时它就是普通的取消，一下即走。 -->
            <template v-if="editing">
              <button class="tk-btn" :class="{ danger: isDirty(), armed: armedCancel }"
                      @click="cancelEdit()">{{ armedCancel ? '放弃修改' : '取消' }}</button>
              <button class="tk-btn on" :disabled="saving" @click="saveEdit()">
                {{ saving ? '保存中…' : '保存' }}
              </button>
            </template>
            <button v-else-if="canEdit(sel)" class="tk-btn" @click="startEdit()">编辑</button>
            <a class="tk-btn" :href="app.attachmentUrl(sel.conversation_id, sel.id)" download>下载</a>
          </div>
          <!-- ⚠️ 时间走 `timeText`（naive 串直接用 `new Date`，⛔ 不补 `Z`），
               与左边那一列**同一个函数**：两处各写一份迟早只改一处。 -->
          <div class="tk-dim pv-meta">
            {{ sizeText(sel.size_bytes) }} · {{ timeText(sel.created_at) }} ·
            会话 {{ shortId(sel.conversation_id) }}
          </div>
          <!-- 🆕 2026-11-07 缩放条：只对 PDF 与 Word 出现（用户：「显示区域有点小，
               而且不能放大缩小」）。⚠️ 这是**独立一行**，⛔ 别塞进 `.pv-head` ——
               那一行是"文件名 + 编辑 + 下载"，多三颗按钮会把文件名挤没
               （`pv-title` 是 `flex:1` + 省略号）。 -->
          <div v-if="pv === 'pdf' || pv === 'docx'" class="pv-zoom">
            <button class="tk-btn" title="缩小" @click="bumpZoom(-1)">−</button>
            <span class="pv-zoom-pct">{{ zoomLabel }}</span>
            <button class="tk-btn" title="放大" @click="bumpZoom(1)">＋</button>
            <button class="tk-btn" :class="{ on: fitWidth }" @click="useFit()">适应宽度</button>
            <button class="tk-btn" @click="useHundred()">100%</button>
          </div>
          <!-- 🆕 2026-11-07 编辑态：整块换成源码编辑框（⛔ 富文本 —— 改的就是原文）。
               🔴 编辑态与预览是**两块互斥的整块**（下面那个 `<template v-else>`），
               ⛔ 别把 `pv === 'loading'` 直接接成这里的 `v-else-if` —— 那样 `pvNote`
               会挤进同一条链，而它是**独立的一行说明**（PDF / 图片 / 表格 / Word 那几档
               都同时有"一句话 + 内容"），一进链就只剩那句话、内容永远不渲染。 -->
          <template v-if="editing">
            <div class="pv-note">
              正在改这份文件的原文。保存会覆盖它（第一次保存前会留一份原始版本，仍可下载），
              下一次提问时模型读到的就是改后的内容。
            </div>
            <textarea class="pv-edit" v-model="draft" spellcheck="false"
                      :disabled="saving"></textarea>
            <div class="pv-edit-foot">
              <span class="tk-dim">{{ draft.length }} 字符<template v-if="isDirty()"> · 未保存</template></span>
            </div>
          </template>
          <template v-else>
          <!-- 🔴 `pvNote` 必须**独立**（`v-if`，⛔ 不进下面那条链）：它是"一句话说明"，
               与内容**并存**。进链的后果是把 `image` / `pdf` / `sheet` / `docx` 四档
               全部挡住 —— 界面只剩一行说明，而没有任何报错。 -->
          <div v-if="pvNote" class="pv-note">{{ pvNote }}</div>
          <div v-if="pv === 'loading'" class="pv-body">
            <span class="tk-spin" style="width:14px;height:14px"></span> 正在读取…
          </div>
          <!-- 🔴 读失败**独立成一档**（同这一屏上面那条"`ok=false` ≠ 没有文件"）：
               把它显示成"这份文件没有内容"就是在说假话 —— 用户会去重传一遍，
               而文件一直是好的。 -->
          <div v-else-if="pv === 'error'" class="chat-banner err" style="margin:0;">
            <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
            <div><b>读不到这份文件的内容</b><br>{{ pvErr }}</div>
          </div>
          <div v-else-if="pv === 'none'" class="pv-body">这一份没有可以显示的内容（原因见上）。</div>
          <img v-else-if="pv === 'image'" class="pv-img" :src="blobUrl" :alt="sel.filename">
          <!-- 🔴 `:key` 跟着 `pdfKey` 换 —— 只改 hash 的话浏览器**不会**让已经加载的
               PDF 重新排版（它只当中文锚点跳转）。⚠️ 换 key 会重建这个 iframe，
               代价是重新取一次文件（走缓存），这是这条路的已知成本。 -->
          <iframe v-else-if="pv === 'pdf'" :key="'pdf-' + pdfKey" class="pv-frame"
                  :title="sel.filename" :src="pdfSrc"></iframe>
          <!-- 🆕 2026-11-07：网页演示稿（.html）。
               🔴 **必须走 `srcdoc` + `sandbox`（且不带 `allow-same-origin`）**：
               ① 服务端那条同源 URL 是 `text/html` ⇒ 中间件会挂 CSP + `X-Frame-Options: DENY`，
                  同源嵌不进去（PDF 那条能嵌是因为它**不是** text/html）；
               ② `blob:` 文档继承父页 CSP，`default-src 'self'` 不匹配 `blob:`；
               ③ `sandbox` 去掉同源 ⇒ 不透明源：稿子里的内联脚本能翻页，但摸不到本站
                  的 cookie / storage / 父页 DOM。⛔ 别加 `allow-same-origin`。 -->
          <iframe v-else-if="pv === 'deck'" class="pv-frame" :title="sel.filename"
                  :srcdoc="deckHtml" sandbox="allow-scripts"></iframe>
          <!-- 🆕 2026-10-25：Excel 三档。🔴 `sheetbad` / `sheetbig` **各自独立**，
               ⛔ 不并进上面那条 `pv === 'error'`（字节取到了，说"读不到"是假话）、
               也⛔ 不并进 `none`（那是"本来就没有"）。三档都排在最后那个 `v-else`
               （文本重排）**之前** —— 排到它后面就是一段永远看不见的代码。 -->
          <div v-else-if="pv === 'sheetbig'" class="chat-banner err" style="margin:0;">
            <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
            <div><b>这份表格太大，没有在页面里解析</b><br>{{ pvErr }}</div>
          </div>
          <div v-else-if="pv === 'sheetbad'" class="chat-banner err" style="margin:0;">
            <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
            <div><b>这份表格在页面里解析不了</b><br>{{ pvErr }}</div>
          </div>
          <SheetPreview v-else-if="pv === 'sheet'" :model="sheetModel"
                        :editable="canEditCells(sel)" :on-save="saveCell" />
          <!-- 🆕 2026-10-25：Word 版式预览。`docbad` 与 `sheetbad` **各自独立**：
               一个是"排不出原样"，一个是"读不出单元格"，合起来说就是一句笼统的"解析失败"。 -->
          <div v-else-if="pv === 'docbad'" class="chat-banner err" style="margin:0;">
            <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
            <div><b>这份 Word 排不出原样</b><br>{{ pvErr }}</div>
          </div>
          <DocxPreview v-else-if="pv === 'docx'" :bytes="docBytes" :zoom="zoom"
                       :fit="fitWidth" @fit-scale="onFitScale" @zoom-step="onWheelZoom"
                       @error="onDocxError" />
          <!-- `breaks: true` 是给**纯文本**那半边的（上传件的解析产物）：markdown 默认
               把单个换行折成一个空格，纯文本那样排就成了一整坨。见脚本里那段注释。 -->
          <!-- 🆕 `v-mermaid`（2026-10-23）：导出的报告里带 Mermaid 图，预览要能直接看到，
               而不是一段 ```mermaid 代码。指令与对话屏**同一份**（`lib/mermaid.js`），
               ⚠️ 同样必须挂在 `v-html` 这一层。 -->
          <div v-else class="pv-body pv-md" v-html="renderMarkdown(pvText, { breaks: true })" v-mermaid></div>
          </template>
        </template>
      </div>
      </div>
      <p v-if="truncated" class="tk-note" style="margin-top:10px">
        只显示了最近的 {{ limit }} 条 —— 更早的文件没有列出来。
      </p>
    </template>
  </div>

  <!-- ══════════ 分享浮层 ══════════
       🆕 2026-11-07（用户：「所有的文件，都加上一个分享的按钮，可以设定分享的时间」）。
       🔴 `Teleport` 到 body：本屏是滚动容器，浮层留在里面会被裁（同审计弹窗那条）。
       🔴 点遮罩关闭，但**正在生成 / 正在撤销时不允许**（`closeShare` 自己判）——
       否则"点一下等结果"会变成"点两下、什么都没发生"。
       🔴 链接是**服务端给的相对路径**（`/fs/{sid}`），这里拼 `location.origin`：
       反代 / 子路径部署下，服务端写死的绝对地址会把内网地址印给外部收件人。 -->
  <Teleport to="body">
    <div v-if="shareRow" class="fl-share-mask" role="dialog" aria-modal="true"
         :aria-label="'分享文件：' + shareRow.filename" @click.self="closeShare()">
      <div class="fl-share">
        <div class="fl-share-head">
          <div class="fl-share-name" :title="shareRow.filename">{{ shareRow.filename }}</div>
          <button class="tk-btn" aria-label="关闭分享设置" @click="closeShare()">×</button>
        </div>

        <div v-if="shareBusy" class="tk-dim" style="padding:14px 0">正在读取分享状态…</div>

        <template v-else-if="shareLink">
          <div class="fl-share-label">链接（拿到链接的人无需登录即可预览与下载）</div>
          <div class="fl-share-link">
            <input class="fl-share-input" :value="shareUrlText" readonly
                   aria-label="分享链接" @focus="$event.target.select()" />
            <button class="tk-btn on" @click="copyShare()">{{ shareCopied ? '已复制' : '复制' }}</button>
          </div>
          <div class="tk-dim fl-share-meta">
            {{ shareLink.expires_at ? '有效期至 ' + shareLink.expires_at : '长期有效（不会自动失效）' }}
          </div>
          <div class="fl-share-actions">
            <button class="tk-btn" :class="{ danger: shareArmed }"
                    @click="onRevokeShare()">{{ shareArmed ? '确认撤销' : '撤销分享' }}</button>
          </div>
        </template>

        <template v-else>
          <div class="fl-share-label">链接有效期</div>
          <div class="fl-share-opts">
            <button v-for="o in SHARE_OPTS" :key="o.hours" class="tk-btn"
                    :class="{ on: shareHours === o.hours }"
                    @click="shareHours = o.hours">{{ o.label }}</button>
          </div>
          <p class="fl-share-hint">拿到链接的人无需登录即可预览与下载这一份文件；到期后自动失效。</p>
          <div class="fl-share-actions">
            <button class="tk-btn on" :disabled="shareBusy" @click="doCreateShare()">生成链接</button>
          </div>
        </template>

        <div v-if="shareErr" class="fl-share-err">{{ shareErr }}</div>
      </div>
    </div>
  </Teleport>
</template>

<script setup>
import { computed, ref, shallowRef, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
/* 🔴 `sizeText` **不在这里定义**：对话屏的附件 chip 显示的是同一个数，
   两处各写一份迟早只改一处 —— 而那种漂移两边**都看着对**（同 `stores/app.js`
   里「下载路径只拼一份」那条推理）。 */
import { sizeText } from '../lib/format.js'
/* 🔴 后缀 → 字形 / 色族走 `lib/filetype.js`（**与对话屏的附件 chip 同一份映射**）。
   ⛔ 别在这一屏再写一张表，也⛔ 别从 `filename` 现切后缀 —— 见 `extLabel` / `attIcon`。
   ⚠️ `attKind`（药丸的颜色档）**也从这一份里取**：颜色与字形同源 ⇒ 不说两件事。 */
import { attIcon, attKind } from '../lib/filetype.js'
/* ⚠️ `onBeforeUnmount` **单独一行 import**（⛔ 别并进上面那行 `from 'vue'` 里）：
   上面那一行是 `filesview_render_smoke_check.js` 里 R14 变异的**逐字节锚点** ——
   并进去，那条变异就找不到锚点 ⇒ 装置报"这条变异没红"，而实际是**装置失效**
   （`false-green-test-traps` 那族）。拼一行之所以看着更顺眼，正是它的诱惑所在。 */
import { onBeforeUnmount } from 'vue'
/* 🆕 2026-11-07 文件分享：复制链接走 `lib/clipboard.js`（本平台 http 内网部署下
   `navigator.clipboard` 是 `undefined` ⇒ 只写现代 API 那条会**静默失效**）。 */
import { copyText } from '../lib/clipboard.js'
/* 🔴 预览里的 markdown 走 `lib/md.js`（**全仓唯一一份**）—— 对话屏正文用的是同一个函数。
   ⛔ 别在这一屏再 `import { marked }`：那个函数里是**两道安全防线**（转义 `<` + DOMPurify），
   两处各写一份的话，少写一道的那一份**看起来完全正常**（渲染得好好的），
   直到有人把一份带 `<img onerror=…>` 的文档导出成 docx、再从这一屏点开。 */
import { renderMarkdown } from '../lib/md.js'
// Mermaid 内联渲染（与对话屏**同一份**，见 `lib/mermaid.js` 模块头）
import { vMermaid } from '../lib/mermaid.js'
/* 🆕 2026-10-25：Excel 网格预览的**展示层**。它很小、且**不 import SheetJS** ⇒ 静态
   import 没问题；真正重的是解析层 `lib/sheet.js`，那一份在 `preview()` 里**动态** import
   （首屏体积 + SSR 烟测，两条理由见那里的注释）。 */
import SheetPreview from '../components/SheetPreview.vue'
/* 🆕 2026-10-25：Word 版式预览的**展示层**。同样很小（真正的重库 `docx-preview`
   在它内部 `onMounted` 里动态 import），所以这里可以静态 import。 */
import DocxPreview from '../components/DocxPreview.vue'

const app = useAppStore()

const rows = ref([])
const state = ref('loading')
const err = ref('')
const note = ref('')
const truncated = ref(false)
const limit = ref(0)
/* 删除的**武装态**（照 `ConversationList.vue` 的拍板）：一次点击只把按钮换成
   「确认删除」，⛔ 不弹 `confirm()` —— 那里是一次会话级删除，这里删的是**一份文件**，
   误删的代价与"再传一遍"相当，一个二次确认足够。

   🔴 **⛔ 别再用 `@blur` 清态**（2026-10-28 用户报「点删除不生效」的那一版就是它）：
   按钮在武装那一刻被 `v-if`/`v-else` 换成了另一个节点 ⇒ 被点中的那颗离开文档 ⇒ 焦点
   离开 ⇒ `blur` 在**同一帧**里把武装态清回去。状态设了又清、没等浏览器画一帧，所以
   屏上**什么都没变**（不是"变了又变回来"，是根本看不见）。反过来 Safari 点按钮不给
   焦点 ⇒ 那样写也永远清不掉。⇒ 清态只挂在**明确动作**上：点别的行（`pick`）、
   列表重拉（`load`）、删成功（`doDelete`）。 */
const armed = ref('')

/** 那颗「删除」的**唯一**入口：未武装 ⇒ 武装；已武装 ⇒ 真删（照 `onTrash` 的形状）。 */
function onDeleteClick(r) {
  if (armed.value !== r.id) { armed.value = r.id; return }
  doDelete(r)
}

/* ── 分享（匿名只读链接）───────────────────────────────────────────────
   🆕 2026-11-07（用户：「所有的文件，都加上一个分享的按钮，可以设定分享的时间」）。

   🔴 三步是**三个状态**，⛔ 别合并：① 读当前状态（可能已有一条有效链接）；
   ② 没有 ⇒ 选时长、生成；③ 有 ⇒ 复制 / 撤销。合并的表现是"点开就生成一条新链接"
   —— 用户只是打开看看，服务端却多了一条记录，而屏上完全看不出发生过什么。
   ⚠️ 时长档位与 `expire_hours` 一一对应（0 = 永久）：服务端上限一年，
   这里不给"自填数字"（那要配日历/输入框，而 95% 的用法就是这几档）。 */
const SHARE_OPTS = [
  { hours: 1, label: '1 小时' },
  { hours: 24, label: '1 天' },
  { hours: 168, label: '7 天' },
  { hours: 720, label: '30 天' },
  { hours: 0, label: '永久' },
]
const shareRow = ref(null)
const shareLink = ref(null)
const shareHours = ref(24)
const shareBusy = ref(false)
const shareErr = ref('')
const shareCopied = ref(false)
const shareArmed = ref(false)
/** 浮层开着的那一行（行上那颗按钮的 `on` 态）。 */
const shareOf = computed(() => (shareRow.value ? shareRow.value.id : ''))
/** 展示用绝对地址：服务端只给相对路径（反代 / 子路径部署下不能写死 origin）。 */
const shareUrlText = computed(() => (shareLink.value ? location.origin + shareLink.value.url : ''))

/** 打开浮层：**先读**当前有没有有效链接（⛔ 不直接生成）。 */
async function openShare(r) {
  shareRow.value = r
  shareLink.value = null
  shareHours.value = 24
  shareErr.value = ''
  shareCopied.value = false
  shareArmed.value = false
  shareBusy.value = true
  try {
    shareLink.value = await app.getAttachmentShare(r.conversation_id, r.id)
  } catch (e) {
    shareErr.value = (e && e.message) || '读取分享状态失败'
  } finally {
    shareBusy.value = false
  }
}
/** 关浮层。⚠️ 生成 / 撤销进行中不许关（否则"点一下等结果"变成"点两下、什么都没发生"）。 */
function closeShare() {
  if (shareBusy.value) return
  shareRow.value = null
  shareLink.value = null
  shareErr.value = ''
  shareCopied.value = false
  shareArmed.value = false
}
async function doCreateShare() {
  if (!shareRow.value || shareBusy.value) return
  shareBusy.value = true
  shareErr.value = ''
  try {
    shareLink.value = await app.createAttachmentShare(
      shareRow.value.conversation_id, shareRow.value.id, shareHours.value)
    shareCopied.value = false
  } catch (e) {
    shareErr.value = (e && e.message) || '生成链接失败'
  } finally {
    shareBusy.value = false
  }
}
async function copyShare() {
  if (!shareLink.value) return
  shareCopied.value = await copyText(shareUrlText.value)
}
/** 撤销要**两击**（照删除那套；⛔ 不弹 `confirm()` —— 本仓只有报告屏失败浮卡一个例外）。 */
async function onRevokeShare() {
  if (!shareArmed.value) { shareArmed.value = true; return }
  if (!shareRow.value || shareBusy.value) return
  shareBusy.value = true
  shareErr.value = ''
  try {
    await app.revokeAttachmentShare(shareRow.value.conversation_id, shareRow.value.id)
    shareLink.value = null
    shareArmed.value = false
  } catch (e) {
    shareErr.value = (e && e.message) || '撤销失败'
  } finally {
    shareBusy.value = false
  }
}
/* 🆕 2026-10-07：进这一屏的那一刻**比水位新**的那几份（主区那一行上的「新」标记）。
   🔴 它只在**这一次挂载**里算一次（见 `load()` 里那个 `seen` 开关）：
   每刷一次都重算的话，删完一份触发的 `load()` 会让刚标出来的几个「新」
   **当场消失**（水位已经被推走了），而用户只是删了别的文件。 */
const newIds = ref([])
/** `newIds` 只在**本组件的这一条命**里算一次（⛔ 不是每次 `load()`）。见上面那段。 */
let seen = false

/* 🆕 2026-10-07 右栏预览（用户：「文件点击一下，在该页面右侧 3/4 的区域显示预览效果」）。

   ## 三档读法，各自如实
   · **PDF** ⇒ `<iframe>` + **`?inline=1` 的同源 URL**：浏览器自带的阅读器 ⇒ **原样**；
   · **图片** ⇒ `<img>` + blob URL ⇒ **原样**；
   · 🆕 **PPT（.pptx）** ⇒ 服务端转 PDF（`utils/office_render.py`）再走上面那条阅读器
     ⇒ **版式对得上**（动画 / 切换不保留）；转不成（没装引擎 / 文件坏了）**退回文字**，
     并把原因写在顶上 —— ⛔ 不是一块空白横幅（「没装引擎」是整台机器的事，不是这份文件坏了）；
   · **其余**（docx / xlsx / md / txt / csv…）⇒ 服务端那份**解析文字**，
     按 Markdown 重排 ⇒ **结构对得上（标题 / 列表 / 表格）、版式不是原样**。
     🔴 顶上一句如实说明 + 一个「下载」入口，⛔ 别让用户以为这就是排过版的原件
     （本仓的纪律：不发"看着像原样、其实不是"的东西）。

   🔴🔴 **PDF 那一条是踩过坑改出来的，⛔ 别再改回 blob**：第一版把字节取回来
   `URL.createObjectURL` 再挂 `<iframe>`，真机上浏览器**直接拒渲**（Chrome：
   「该内容被屏蔽了。请联系网站所有者以解决此问题。」）。根因不在端点上 ——
   **blob 文档继承创建者的 CSP**（本地 scheme 的策略容器继承），而本站 HTML 页的
   CSP 里有 `frame-ancestors 'none'` + `object-src 'none'`（`middleware/security.py`）
   ⇒ 那个 PDF 文档自己拒绝被嵌、也拒绝起阅读器插件。⚠️ 代码看着全对、断言全绿，
   只有那一片**什么都不显示**。
   ⇒ 换**同源、非 text/html** 的 URL：父页 `default-src 'self'` 允许嵌同源
   （`frame-src` 回落），中间件又**只给 text/html 加 CSP** ⇒ 响应自己没有 CSP 可继承。
   ⚠️ `inline=1` 与"同源"**两条必须一起**：前者决定浏览器渲不渲染，后者决定它允许不允许。
   ⚠️ 取字节/文字走 store（`app.attachmentInlineUrl` / `attachmentBlob` /
   `loadAttachmentText`，都复用 `attachmentUrl` 拼路径）—— ⛔ 不在这一屏自己 `fetch`：
   那是同一份 URL 的第二处拼法，且会漏掉会话过期的统一处置。

   ## 状态机：`none` / `error` / `sheetbad` / `sheetbig` / `docbad` **五档不能合并**
   `''` 没选 | `loading` 在读 | `text` 重排的文字 | `image` / `pdf` 原样
   （`pdf` 也盖住**转出来的** pptx —— 两者在右栏里长得一样，都是阅读器）
   | `sheet` Excel 单元格网格 | `docx` Word 版式预览 | `none` 这一份**本来就没有**可显示的内容
   | `error` **读失败**（字节没取到）| `sheetbad` / `docbad` **字节取到了、但解析不了**
   | `sheetbig` **超过解析上限、刻意没解析**。
   🔴 后两档并进 `error` 会说「读不到这份文件的内容」——那是**假话**，文件一直是好的，
   用户据此会去重传；并进 `none` 会说"没有内容"，而它其实只是"我们没试 / 试了不行"。
   合成一档的表现同本屏上面那条（`ok=false` ≠ 没有文件）：服务端抖一下，
   界面说"这份文件是空的"，用户据此重传一遍。
   ⚠️ `sel` 存**整行对象**（⛔ 不是 id）：预览头要用行里的名字 / 大小 / 时间。
   重拉之后由 `syncSel()` 对齐到新对象上。 */
const sel = ref(null)
const pv = ref('')
const pvText = ref('')
const pvNote = ref('')
const pvErr = ref('')
/* 🆕 2026-11-07：预览被截断（`/text` 只回前 `PREVIEW_MAX_CHARS` 字）。
   🔴 它**只有一个用处**：把页内编辑入口关掉。截断过的预览**不是完整的编辑源**，
   拿它保存就是把第 20 万字以后静默删掉（文件还在、界面说"已保存"）。 */
const pvTruncated = ref(false)
/* 🆕 2026-11-07：网页演示稿（.html）的原文 —— 走 `iframe srcdoc`（见模板那条注释）。
   ⛔ 不当 `v-html` 塞进本页（那会在**本站源**里执行稿子里的脚本）。 */
const deckHtml = ref('')

/* 🆕 2026-11-07 **页内就地改写**（只有 `.md` / `.txt`）。
   🔴 判据：这两类的解析产物**逐字节等于原文**（`doc_parser._parse_content`），
   所以"改预览 → 写回 → 重算"是无损往返。⛔ 别把这条扩到 csv / docx / xlsx：
   它们的解析产物是有损的（csv 只取前 51 行，docx/xlsx 连版式都没有），
   写回去等于用一段文字覆盖掉用户的原文件，而界面会显示"已保存"。
   服务端有一道同样的后缀闸（`REWRITABLE_EXTS`），两处都在、⛔ 别合并。 */
const editing = ref(false)
const draft = ref('')
/* 进入编辑态那一刻的文本 —— 判"脏没脏"用它，⛔ 不用 `draft !== pvText`
   （保存过程中 `pvText` 会被换成新内容，脏判据会自己变干净）。 */
const draftBase = ref('')
/** 进入编辑态那一刻行上的 `updated_at`（乐观锁，服务端对不上回 409）。 */
const baseStamp = ref('')
const saving = ref(false)
/* 「取消」的两击闸门：**只在有改动时**才需要第二下（没改过时多一下就是添堵）。 */
const armedCancel = ref(false)

function isDirty() {
  return editing.value && draft.value !== draftBase.value
}

/** 这一份能不能页内编辑。⚠️ `pv === 'text'` 是必要条件：解析失败 / 没有文字层的
 *  那几份（`none`）**没有可写的源**，编辑一个空编辑框保存下去等于清空文件。 */
function canEdit(r) {
  if (!r) return false
  const ext = String(r.ext || '').toLowerCase()
  if (ext !== 'md' && ext !== 'txt') return false
  return !pvTruncated.value && pv.value === 'text'
}

/** 行上的 `updated_at`（经 JSON 下来是 ISO 字符串；缺失 ⇒ 空串，服务端会 400）。
 *  🔴 **不在这里替它编一个"现在"**：那会让乐观锁永远对得上，等于没有。 */
function stampOf(r) {
  const v = r && r.updated_at
  return v ? String(v) : ''
}

/** 这一份能不能**按格子**改（🆕 2026-11-07）。
 *  🔴 只有 `.xlsx`：`.xls`（97-2003）是 OLE2、不是 zip，结构级写回是另一个物种
 *  （服务端 `attachments.CELL_EXTS` 也只有 `xlsx`）。⛔ 别顺手把 `xls` 放进来 ——
 *  它连预览都是靠 SheetJS 兜的，写回去没有对应的实现，只会是 400。
 *  ⚠️ 与 `canEdit`（md/txt 整份改写）是**两条不同的闸**，别合并：
 *  一条判"解析产物是不是原文"，一条判"能不能只补丁一格"。 */
function canEditCells(r) {
  if (!r) return false
  return String(r.ext || '').toLowerCase() === 'xlsx'
}

/** 🆕 2026-11-07 xlsx **改一格**：`SheetPreview` 在输入框里回车/失焦时调它。
 *
 *  🔴 只送被改的那一格；服务端只补丁 `sheetN.xml`（图表/图片/条件格式不动）。
 *  🔴 **必须换掉 `sel` 与那一行**：响应里带新的 `updated_at`，下一次改另一格时
 *  它就是乐观锁的 `base` —— 不换的话第二次保存一定 409（而用户什么都没做错）。
 *  ⚠️ 失败**往外抛**：`SheetPreview` 靠它决定"关不关输入框"。
 */
async function saveCell({ sheet, cell, value }) {
  const r = sel.value
  if (!r) throw new Error('没有选中的文件')
  const d = await app.saveAttachmentCell(
    r.conversation_id, r.id, sheet, cell, value, stampOf(r))
  const next = d && d.attachment
  if (!next) throw new Error('服务端没有回新的记录')
  const i = rows.value.findIndex(x => x.id === r.id)
  if (i >= 0) rows.value.splice(i, 1, next)
  sel.value = next
  note.value = `已保存：${(next.filename || '这份文件')} · ${sheet}!${cell}`
  return next
}

function startEdit() {
  if (!canEdit(sel.value)) return
  draft.value = pvText.value
  draftBase.value = pvText.value
  baseStamp.value = stampOf(sel.value)
  armedCancel.value = false
  editing.value = true
}

function cancelEdit() {
  if (!editing.value) return
  /* 两击**只给"有改动"用**。⚠️ 与删除那颗按钮同一个形状（`:class` + 文案切换），
     ⛔ 别改成 `@blur` 清态 —— 本文件上面 `armed` 那段长注释就是那次踩坑的现场。 */
  if (isDirty() && !armedCancel.value) { armedCancel.value = true; return }
  editing.value = false
  armedCancel.value = false
  draft.value = ''
  draftBase.value = ''
}

async function saveEdit() {
  if (!editing.value || saving.value) return
  const r = sel.value
  if (!r) return
  saving.value = true
  err.value = ''
  try {
    const d = await app.saveAttachmentText(
      r.conversation_id, r.id, draft.value, baseStamp.value)
    const next = d && d.attachment
    if (!next) throw new Error('服务端没有回新的记录')
    /* 🔴 **只替换这一行**，⛔ 不重拉整表：`load()` 会重算「新」标记（`seen` 已经推过
       水位，标出来的几个当场消失），并把选中态对齐到另一份新对象上。 */
    const i = rows.value.findIndex(x => x.id === r.id)
    if (i >= 0) rows.value.splice(i, 1, next)
    sel.value = next
    pvText.value = draft.value
    pvTruncated.value = false
    pvNote.value = '已保存 —— 下一次提问时，模型读到的就是改后的内容。'
    pv.value = 'text'
    editing.value = false
    armedCancel.value = false
    draft.value = ''
    draftBase.value = ''
    note.value = '已保存：' + (next.filename || '这份文件')
  } catch (e) {
    /* 🔴 失败**留在编辑态**：把用户刚打的字丢掉才是最坏的结果。
       服务端那句人话优先（409 = "这份在别处被改过"）。 */
    err.value = (e && e.message) || '保存失败'
  } finally {
    saving.value = false
  }
}
/* Excel 网格模型（`lib/sheet.js` 的返回值）。⛔ 组件不自己解析、这里也不缓存字节 ——
   解析完就把字节丢掉（它没有 blob URL，不需要 `releaseBlob` 那一套）。 */
const sheetModel = ref(null)
/* Word 的**原字节**：版式只能由 `docx-preview` 在真 DOM 里排，所以这一份必须留着
   （与 Excel 不同 —— 那边解析完就只剩模型）。切走时由 `clearPreview` 置空。
   🔴 `shallowRef` 不是随手写的：`ref` 会把这份 10MB 的 `Uint8Array` 包成深层响应式代理，
   逐字节读都要过一次 Proxy —— 而它从来只整体替换、从不原地改。 */
const docBytes = shallowRef(null)
/* 🔴 **图片**的原字节在页面里的临时地址（PDF 那条改走同源 URL 之后**不再需要它**）。
   ⚠️ 它必须被**撤销**：一份 20MB 的附件看十遍 = 十个 20MB 挂在内存里直到刷新。
   两处调用（`preview` 开头切一份、`onBeforeUnmount` 离开这一屏），见 `releaseBlob`。 */
const blobUrl = ref('')

/* 🆕 2026-11-07 缩放（用户：「doc、pdf 预览显示区域有点小，而且不能放大缩小」）。
   只给 **PDF 与 Word** 两档：图片按原尺寸看才有意义（拉大只会糊），表格自己就有
   表头/行号、列宽也是按内容排的。
   🔴 两种模式**分开记**：`fitWidth` 是"跟着栏宽走"（窗口一变就该重算，由
   `DocxPreview` 内部算，并把实际百分比报回来），`zoom` 是用户拍死的百分比。
   只有一个数字的话，窗口一变「适应宽度」就停在旧值上，而按钮还亮着。
   `fitPct` 是"适应宽度"此刻**真实的**百分比 —— 缩小/放大从它接着走，
   否则从 100% 起跳会比当前还小（用户按「＋」看到画面变小）。 */
const zoom = ref(100)
const fitWidth = ref(true)
const fitPct = ref(100)
/* 🔴 PDF 的缩放走**浏览器自带的阅读器**（`<iframe>` + `#zoom=` 这条 PDF Open Parameter）。
   改 hash **不会**让已经加载的文档重新排版 ⇒ 必须换 key 逼它重建（会重新取一次文件，
   走浏览器缓存）。⚠️ 这条依赖阅读器认那个参数：认的话按钮立刻生效，不认的话
   按钮点了没反应 —— 如实记在未验清单里，⛔ 别写成"已验证"。 */
const pdfKey = ref(0)

const ZOOM_MIN = 50
const ZOOM_MAX = 300
const ZOOM_STEP = 25
/* Ctrl+滚轮一档 10%：滚轮一秒能来十几下，25% 会一滑就冲出边界。 */
const ZOOM_FINE = 10

/** 缩放条上显示什么：Word 的"适应宽度"是一个**模式**（没有固定数字可报），
 *  PDF 那边永远是数字。 */
const zoomLabel = computed(() => {
  if (fitWidth.value) return '适应宽度'
  return zoom.value + '%'
})

/* 🆕 2026-11-07 「渲染后预览」的后缀白名单 —— 与 `utils/office_render.py::
   RENDERABLE_EXTS` **同一份口径**（今天只有 pptx）。⚠️ 两边要一起改：
   这里多了而服务端没有 ⇒ 会得到 `unsupported`，退回文字预览（不炸，但白等一次）。 */
const RENDER_EXTS = ['pptx']

/** PDF 那条同源 URL + `#zoom=`。⛔ 别把 `inline=1` 弄丢（丢了浏览器会当下载）。
 *  🔴🔴 **默认必须是 `page-width`，⛔ 不是数字**（用户第二次问的正是这个：
 *  「文件左右两边有这么多的黑边区域，不能全屏一样展示吗」）。
 *  阅读器**什么都不给**时的默认是「整页」：A4 缩进一个宽而矮的框里居中显示，
 *  左右各留一大片阅读器自己的底色（Chrome 那圈是深灰的，深浅主题都不跟）
 *  —— 用户看到的就是"两边黑边"。`page-width` 会把纸**按宽度撑满**，
 *  左右两圈底色直接没有，只剩上下（向下滚继续看）。 */
const pdfSrc = computed(() => {
  if (!sel.value) return ''
  /* 🆕 2026-11-07：`.pptx` 走的是**服务端转出来的 PDF**（`…/render.pdf`），
     原生 PDF 走原字节（`…?inline=1`）。🔴 两条都是同源的（理由见 store 的
     `attachmentRenderUrl` / `attachmentInlineUrl`），换的只是"哪一份字节"。 */
  const url = RENDER_EXTS.includes(String(sel.value.ext || '').toLowerCase())
    ? app.attachmentRenderUrl(sel.value.conversation_id, sel.value.id)
    : app.attachmentInlineUrl(sel.value.conversation_id, sel.value.id)
  return url + (fitWidth.value ? '#zoom=page-width' : '#zoom=' + zoom.value)
})

/** 「适应宽度」此刻的百分比（`DocxPreview` 排完之后报上来的）——只用来做 ± 的起点。 */
function onFitScale(p) {
  fitPct.value = Number(p) || 100
}

/** 改一档缩放。`step` 分开给：按钮走 25%（`ZOOM_STEP`），Ctrl+滚轮走 10%（`ZOOM_FINE`）
 *  —— 滚轮要细，否则一次触控板捏合就跳过两档。 */
function stepZoom(dir, step) {
  // fit 态下从**真实的**适应比例起跳；PDF 那边 fitPct 恒为 100（它没有 fit 模式）。
  const base = (pv.value === 'docx' && fitWidth.value) ? fitPct.value : zoom.value
  fitWidth.value = false
  zoom.value = Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, base + dir * step))
  pdfKey.value += 1
}

function bumpZoom(dir) { stepZoom(dir, ZOOM_STEP) }

/** 🆕 2026-11-07 用户要的：**在预览区里按住 Ctrl 滚轮**缩放（macOS 的触控板捏合
 *  到浏览器里也是带 `ctrlKey` 的 wheel ⇒ 一并支持）。
 *  ⚠️ 只有 Word 这条能收到：PDF 是浏览器自带阅读器的 iframe，它内部的滚轮事件**不会**
 *  冒泡到父页面 —— 不过 Chrome/Edge 的阅读器**自己**就认 Ctrl+滚轮缩放，不用我们接。 */
function onWheelZoom(dir) { stepZoom(dir, ZOOM_FINE) }

function useFit() {
  fitWidth.value = true
  /* 🔴 PDF 那边这一句**不能省**：它没有响应式重排，只有换 key 才会拿新的
     `#zoom=page-width` 重新加载（同 `bumpZoom` 里那条）。 */
  pdfKey.value += 1
}

function useHundred() {
  fitWidth.value = false
  zoom.value = 100
  pdfKey.value += 1
}

/** 换一份文件 ⇒ 缩放回到默认（否则上一份放大的比例会被带过来，而用户没要求）。 */
function resetZoom() {
  zoom.value = 100
  fitWidth.value = true
  fitPct.value = 100
  pdfKey.value += 1
}

/** 图片后缀兜底白名单（`kind === 'image'` 才是服务端**当场判的**权威那一半）。 */
const IMG_EXTS = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp']

function isImage(r) {
  return r.kind === 'image' || IMG_EXTS.includes(String(r.ext || '').toLowerCase())
}

/** 撤掉手上那条 blob URL。 */
function releaseBlob() {
  if (blobUrl.value) {
    URL.revokeObjectURL(blobUrl.value)
    blobUrl.value = ''
  }
}

function clearPreview() {
  releaseBlob()
  resetZoom()
  sel.value = null
  pv.value = ''
  pvText.value = ''
  pvNote.value = ''
  pvErr.value = ''
  pvTruncated.value = false
  sheetModel.value = null
  docBytes.value = null
  deckHtml.value = ''
  /* 🆕 编辑态跟着预览一起收 —— 这条是**删掉这一份 / 它被别人删掉**之后的路，
     留着一个指向已经不存在的文件的编辑框，保存只会拿到 404。 */
  editing.value = false
  armedCancel.value = false
  draft.value = ''
  draftBase.value = ''
}

/** Word 排版失败（`DocxPreview` 报上来的）⇒ `docbad`：字节**取到了**，是内容排不出来。
 *  ⛔ 不并进 `error`（那档说的是"读不到文件"，用户会去重传一份好的）。 */
function onDocxError(msg) {
  docBytes.value = null
  const raw = String(msg || '').trim()
  pv.value = 'docbad'
  pvErr.value = '这份 Word 在页面里解析不了（'
    + (raw ? raw.slice(0, 120) : '可能已损坏，或者不是真正的 .docx')
    + '）。文件本身仍可下载。'
}

/** 重拉之后把选中态对齐到**新的那一行对象**上（`rows` 每次 `load()` 都是新对象，
 *  不对齐的话预览头上那个文件名会停在重拉之前的快照上）。
 *  🔴 顺手处理"选中的那一份被删了"：收掉预览 —— ⛔ 别留着一份**已经不存在的**
 *  文件的内容显示在那儿，而用户刚点的是「确认删除」。 */
function syncSel() {
  if (!sel.value) return
  const cur = rows.value.find(x => x.id === sel.value.id)
  if (cur) sel.value = cur
  else clearPreview()
}

/** 点一行 ⇒ 选中并预览。
 *  ⚠️ 再点同一份**不重来**（图片那条要重新取一次字节、文字那条要重新发一次请求，
 *  而重来没有任何新信息），除非上一次是**失败** —— 那时用户点它就是在"重试"，
 *  ⛔ 别把那一下也吞掉。 */
async function pick(r) {
  /* 🆕 2026-11-07：编辑态下点别的行 = **丢掉正在改的内容**。
     ⛔ 不做"自动放弃"：用户只是随手点了旁边一行，丢掉的可能是一整段修改；
     拦一下并说清楚要动哪颗按钮（保存 / 取消）成本低得多。 */
  if (editing.value) {
    note.value = '正在编辑这一份 —— 先「保存」或取消，再切换文件'
    return
  }
  /* 点别的行 = 放弃武装（武装态**只跟一行**；留着它，用户下一次点「删除」会落在
     另一份文件上 —— `ConversationList` 那条"第二次点删掉的是隔壁那张"同族）。 */
  armed.value = ''
  if (sel.value && sel.value.id === r.id && pv.value !== 'error') return
  sel.value = r
  await preview(r)
}

/** 这份 `.html` 是不是**我们生成的演示稿**（`doc_export._write_html_deck`）。
 *  🔴 判据是**稿子自己带的标记** `<meta name="octoever-deck" content="1">`；
 *  标记之前生成的旧稿子（服务器上已经存着的那批）没有它，退回认
 *  `<main class="deck">` + `class="slide"` 两件（它们与翻页脚本同源，一起出现）。
 *  ⛔ 别只凭后缀就承诺"能翻页"：`.html` 还有另一条路 —— 模型把**一整份 HTML 文档**
 *  写进正文时，`export()` 是**逐字节原样保存**的，那份文档里没有我们的翻页脚本。
 *  2026-11-08 用户当场指出：「网页演示稿：先点一下稿子，再用方向键 / PageDown 翻页。
 *  但实际不可用啊」。⚠️ 同一条判据在 `static/fileshare.html::isDeckHtml` 有一份副本
 *  （匿名分享页是手写页面、不共享代码），改一处必须同改另一处。 */
function isDeckHtml(text) {
  const s = String(text || '')
  return /<meta[^>]+name=["']octoever-deck["']/i.test(s)
    || (/class=["']deck["']/.test(s) && /class=["']slide(?: cover)?["']/.test(s))
}

/** 取内容。三种格式三条路（见本段抬头），⛔ 别把"读字节"与"读文字"合成一条。 */
async function preview(r) {
  releaseBlob()
  resetZoom()
  pvText.value = ''
  pvNote.value = ''
  pvErr.value = ''
  pvTruncated.value = false
  sheetModel.value = null
  deckHtml.value = ''
  const ext = String(r.ext || '').toLowerCase()

  /* 🆕 2026-11-07：网页演示稿（.html）。**取字节 → `srcdoc`**，⛔ 不挂同源 URL
     （服务端是 `text/html` ⇒ CSP + `X-Frame-Options: DENY` 同源也嵌不进去，理由见模板）。
     稿子由 `doc_export._write_html_deck` 生成：一页一张幻灯片、方向键翻页。
     ⚠️ 这里当页面执行的是**稿子自己的**内联脚本（在 sandbox 的不透明源里），
     ⛔ 不是本站代码 —— 所以既不能 `v-html` 塞进本页，也不能加 `allow-same-origin`。
     🔴 这一段必须排在 `if (ext === 'pdf')` **之前**：`filesview_struct_check` 用
     「pdf ⇒ isImage」这段切片证明"PDF 不取字节"，切片里混进一个 `attachmentBlob` 就是假红。 */
  if (ext === 'html') {
    pv.value = 'loading'
    try {
      const blob = await app.attachmentBlob(r.conversation_id, r.id)
      deckHtml.value = await blob.text()
      /* 🔴 文案跟着**内容**分档（判据见 `isDeckHtml`）：没有翻页脚本的那份文档上
         写着"用方向键翻页"，就是一句我们做不到的承诺。 */
      pvNote.value = isDeckHtml(deckHtml.value)
        ? '网页演示稿：一页一张幻灯片（先点一下稿子，再用方向键 / PageDown 翻页）。'
        : '网页文件：按原样显示（这份文件没有自带翻页脚本，直接滚动看）。'
      pv.value = 'deck'
    } catch (e) {
      pv.value = 'error'
      pvErr.value = (e && e.message) || '读取失败'
    }
    return
  }

  if (ext === 'pdf') {
    /* 🔴🔴 PDF **不取字节**：`<iframe>` 直接挂 `?inline=1` 的那条**同源** URL。
       取回来变 blob 再挂那条路**真机上被浏览器拒了**（Chrome：「该内容被屏蔽了」）——
       blob 文档会继承创建它的那个文档的 CSP，而本站 HTML 页的 CSP 里有
       `frame-ancestors 'none'` + `object-src 'none'` ⇒ 那个 PDF 文档自己拒绝被嵌。
       完整交代写在 store 的 `attachmentInlineUrl` docstring 里（⛔ 别再改回 blob）。
       ⚠️ 代价**如实记在这一行**：这一档因此没有"读失败"那一态（没有请求可 catch），
       「行在、文件不在」落到浏览器阅读器自己的错误页 —— 可见，但不是本屏那条横幅。 */
    pvNote.value = '原样显示（这是浏览器自带的 PDF 阅读器）。'
    pv.value = 'pdf'
    return
  }

  /* 🆕 2026-11-07 用户：「目前生成的 ppt 可以渲染之后预览吗」。之前 `.pptx` 落在
     末尾那条通用分支，看到的是 `_parse_pptx` 逐页抠出来的文字（版式 / 位置 / 图片全丢，
     像一份大纲）。现在服务端先转成 PDF（`utils/office_render.py`），右栏复用**已经通了**
     的 PDF 阅读器那条链（`pv = 'pdf'`）。⚠️ 转换件缓存在 `{id}.render.pdf`，第二次点开
     不会再等。
     🔴 两件事必须按这个顺序：**先 prepare 拿结论、再挂 iframe** —— iframe 自己分不出
     "没装引擎"与"文件坏了"，只会显示阅读器那句"文件已损坏"。
     🔴 转不出来时**退回文字预览**（⛔ 不是一块空白横幅）：那份文字再弱也比没有强，
     而"服务器没装转换引擎"是整台机器的事，说清楚之后用户还能看文字、下载原件。 */
  if (RENDER_EXTS.includes(ext)) {
    pv.value = 'loading'
    let d = null
    try {
      d = await app.prepareAttachmentRender(r.conversation_id, r.id)
    } catch (e) {
      // 取结论这一步本身就失败了（404 / 500 / 网络）⇒ 这才是 `error`。
      pv.value = 'error'
      pvErr.value = (e && e.message) || '读取失败'
      return
    }
    if (d && d.ok) {
      /* ⚠️ 这句**如实**说"转成 PDF 再显示"：幻灯片里会动的元素（动画、切换、
         视频）在 PDF 里都没有，而用户看到的是"预览"两个字，不会自己想到这一层。 */
      pvNote.value = '按幻灯片原样显示（服务端先把这份演示文稿转成 PDF；动画与切换不会保留）。'
      pv.value = 'pdf'
      return
    }
    const why = String((d && d.message) || '这份文件转成 PDF 失败。')
    await loadTextPreview(r, why + ' 下面按文件里的文字显示（版式不会保留）—— 要原样请下载。')
    return
  }

  if (isImage(r)) {
    pv.value = 'loading'
    try {
      /* 🔴 走 store 的 `attachmentBlob`（它内部复用 `attachmentUrl` 拼路径）。
         ⚠️ 图片**不受** PDF 那个 CSP 限制：`<img>` 归 `img-src` 管，本站那条明确写了
         `blob:`。⇒ 照旧取字节（也就照旧要撤销）。 */
      blobUrl.value = URL.createObjectURL(await app.attachmentBlob(r.conversation_id, r.id))
      pvNote.value = '原图 —— 与下载下来的一模一样。'
      pv.value = 'image'
    } catch (e) {
      pv.value = 'error'
      pvErr.value = (e && e.message) || '读取失败'
    }
    return
  }

  /* 🆕 2026-10-25（用户：「预览只能看到文字，没有格式、位置等信息」）：Excel 走**网格**，
     ⛔ 不走下面那条文本重排 —— 那份文本是**给模型看的**，被有损压过两次
     （`utils/doc_parser.py`：每行 `" | "` 拼平 ⇒ 列位置没了；只取前 51 行），
     Q&A 表头的还会被改排成问答对。⇒ 界面上要的"格式、位置"在那一份里**根本不存在**。
     ⚠️ 解析层**动态 import**：SheetJS 是数百 KB 级。静态 import 会让**不看 Excel 的人**
     也付这份下载；`filesview_render_smoke_check.js` 的 `vite build --ssr` 也会把这只
     重库拖进每一次构建。
     🔴 `.xls`（97-2003）也在这里：服务端 openpyxl **只认 xlsx** ⇒ 它今天连文字预览都
     没有（`status != ready`）。网格这一档读的是**原字节**，顺手把它修好了。 */
  if (ext === 'xls' || ext === 'xlsx') {
    pv.value = 'loading'
    try {
      const blob = await app.attachmentBlob(r.conversation_id, r.id)
      const bytes = new Uint8Array(await blob.arrayBuffer())
      const mod = await import('../lib/sheet.js')
      const model = mod.parseSheetBuffer(bytes)
      if (!model.sheets.length) {
        /* 工作簿里**一张表都没有**：这是"本来就没有"，⛔ 不是解析失败（同 `has_text` 那条口径）。 */
        pvNote.value = '这一份没有可以显示的内容（工作簿里没有任何工作表）。'
        pv.value = 'none'
        return
      }
      sheetModel.value = model
      pvNote.value = '按单元格排出来 —— 行列位置、数字与日期格式对得上；'
        + '颜色、合并单元格、图表不会还原。要看原样请下载。'
        + (String(r.ext || '').toLowerCase() === 'xlsx'
          ? ' 单击任意一格可以直接改（只改这一格，图表 / 图片 / 条件格式不动）。'
          : '')
      pv.value = 'sheet'
    } catch (e) {
      if (e && e.name === 'SheetParseError') {
        /* 🔴 分两档：`too-large` 是**没试**，其余是**试了不成** —— 两句话说的事不一样。 */
        pv.value = e.kind === 'too-large' ? 'sheetbig' : 'sheetbad'
        pvErr.value = e.message || '解析不了这份表格'
      } else {
        // 取字节那一步失败（404 / 500 / 网络）⇒ 这才是 `error`。
        pv.value = 'error'
        pvErr.value = (e && e.message) || '读取失败'
      }
    }
    return
  }

  /* 🆕 2026-10-25：Word 走**版式预览**。服务端那份文本（`utils/doc_parser.py::_parse_docx`）
     按正文顺序取段落、表格压成 `"a | b"` 的行 —— **标题层级、项目符号、字号全丢**，
     而模型要的正是那份纯文字。界面要的"格式"只能读**原字节**重排。
     ⚠️ `.doc`（97-2003）**刻意不在这里**：`docx-preview` 只认 OOXML，旧二进制格式仍走
     下面服务端那份文本（它由 LibreOffice 降级解析）—— 硬接的话 .doc 会整类失败。
     🔴 先判 ZIP 魔数：`.docx` 就是一个 zip。改错后缀 / 损坏的文件在**下载 51 kB 的库之前**
     就拦下，而且能说清是哪一种不对。 */
  if (ext === 'docx') {
    pv.value = 'loading'
    try {
      const blob = await app.attachmentBlob(r.conversation_id, r.id)
      const bytes = new Uint8Array(await blob.arrayBuffer())
      if (!(bytes.length >= 4 && bytes[0] === 0x50 && bytes[1] === 0x4b
        && bytes[2] === 0x03 && bytes[3] === 0x04)) {
        pv.value = 'docbad'
        pvErr.value = '文件的内容不是一个 Word 文档（.docx 是 zip 包；后缀对、内容不对）。'
          + '文件本身仍可下载。'
        return
      }
      docBytes.value = bytes
      pvNote.value = '按 Word 里的版式排出来 —— 字号、段落、图片与表格对得上；'
        + '分页是近似的，和 Word 里一模一样的排版不会还原。要看原样请下载。'
      pv.value = 'docx'
    } catch (e) {
      // 取字节那一步失败（404 / 500 / 网络）⇒ 这才是 `error`；排版失败由组件报上来走 `docbad`。
      pv.value = 'error'
      pvErr.value = (e && e.message) || '读取失败'
    }
    return
  }

  await loadTextPreview(r)
}

/** 服务端那份**解析产物文字**的重排预览（`.parsed.txt`）。
 *
 *  ⚠️ 它是 `preview()` 的**兜底档**（md / txt / csv / doc / pptx 转不成 PDF 时……），
 *  ⛔ 不要把它和"读字节"合成一条（见 `preview` 抬头）。
 *  `prefix` 只给 `.pptx` 那条转失败的路用：先说清"为什么不是原样"，再说这一份是什么。
 */
async function loadTextPreview(r, prefix = '') {
  pv.value = 'loading'
  try {
    const d = await app.loadAttachmentText(r.conversation_id, r.id)
    /* 🔴 `has_text === false` 是**正常状态**（图片没有文字层 / 扫描件 / 解析失败），
       ⛔ 不是"读失败"：读失败走非 2xx ⇒ 下面那个 `catch`。 */
    if (!d.has_text) {
      pvNote.value = prefix + noTextNote(r)
      pv.value = 'none'
      return
    }
    pvText.value = d.text || ''
    /* 🔴 截断标记要**留着**：页内编辑的入口靠它关上（见 `canEdit`）。 */
    pvTruncated.value = !!d.truncated
    /* ⚠️ 排版用的是 `marked` 的 `breaks: true`（模板里那个调用点）：上传件的解析产物是
       **纯文本**，而 markdown 默认把单个换行折成一个空格 ⇒ 那样排出来是一整坨。
       导出物本来就是 markdown（模型写的原文），`breaks` 对它几乎没有影响。 */
    pvNote.value = prefix + (d.truncated
      ? `内容太长，只显示了前 ${pvText.value.length} 字（共 ${d.chars} 字）—— 完整内容请下载原件。`
      : '按文件里的文字重排显示 —— 标题 / 列表 / 表格与原文件对得上，字体与页边距不会一样。要看原样请下载。')
    pv.value = 'text'
  } catch (e) {
    pv.value = 'error'
    pvErr.value = (e && e.message) || '读取失败'
  }
}

/** 「这一份没有可显示的文字」的**原因**。
 *  🔴 服务端给的那句原话优先（同左边那一列 `.fl-bad` 的理由）：只说一句"没有内容"，
 *  用户唯一能做的就是再传一遍，然后一样失败 —— 那些话是"扫描件读不出文字"这类
 *  **可处置**的原因。 */
function noTextNote(r) {
  if (r.status !== 'ready') {
    return r.error || '这份文件没有解析成功，所以没有可预览的文字（文件本身能下载）。'
  }
  return '这份文件里没有可显示的文字（图片、扫描件或空文档）—— 请下载原件看。'
}

/* 🔴 离开这一屏要**撤掉**手上那条 blob URL：组件被 `v-if` 摘掉时，
   那条 URL 指着的那份字节会一直挂在页面里（20MB 级的附件看几次就是几次）。
   ⚠️ 写成 `() => releaseBlob()`（⛔ 不是 `onBeforeUnmount(releaseBlob)`）：
   前者在正文里一眼看得见"卸载时干什么"，也不依赖别人记得 `releaseBlob` 不该被改签名。 */
onBeforeUnmount(() => releaseBlob())

/** 收 `{attachments, count, limit, truncated, ok}` —— 见 `stores/app.js::listMyFiles`。 */
async function load() {
  state.value = 'loading'; err.value = ''; note.value = ''
  /* 重拉之后旧 id 的武装态就悬空了（那一行可能已经不在了）⇒ 一并清掉。 */
  armed.value = ''
  try {
    const d = await app.listMyFiles()
    if (!d.ok) {
      /* 🔴 这里**不是** `rows = d.attachments` 就完事：`ok=false` 是读失败，
         把它当成空列表就是那句「你还没有文件」的假话。 */
      state.value = 'error'
      err.value = '服务端读不到文件列表（不是"你没有文件"）。请稍后重试。'
      return
    }
    rows.value = d.attachments || []
    truncated.value = !!d.truncated
    limit.value = d.limit || 0
    /* 🆕 选中态对齐到重拉后的**新行对象**上（含"选中那份被删了 ⇒ 收掉预览"）。
       ⚠️ 它插在 `newFileIds()` **之前**不动那条顺序判据（Ⓕ12 判的是
       `赋值 < 算名单 < 推水位` 这个先后，⛔ 不是"紧挨着"）。 */
    syncSel()
    /* 🆕 2026-10-07：进屏即"已读" —— 侧栏那颗角标就是在这儿清零的。
       🔴 **顺序反了就是空名单**：`newFileIds()` 要在 `markFilesSeen()` **之前**调
       （后者把水位推到最新，之后这份名单永远是空的）—— 反了的表现是
       「点了角标进来，一份都没标出来」，而角标**确实**清掉了，所以看着像标错了。
       🔴 只在**第一次**成功的 `load()` 里做：`load()` 同时服务于「刷新」按钮与
       删完重拉，每次都做的话，删掉一份别的文件会让手上的「新」标记全掉
       （水位已经推走、名单重算为空）。
       ⚠️ 走 `ok === false` 那一支时**什么也不做**（它在上面 `return` 掉了）：
       读失败等于**这一屏什么都没给用户看**，这时推水位 = 把没看过的文件
       当成看过了 —— 角标再也回不来，而用户确实没看见它们。 */
    if (!seen) {
      seen = true
      newIds.value = app.newFileIds(rows.value)
      app.markFilesSeen(rows.value)
    }
    state.value = 'ok'
  } catch (e) {
    state.value = 'error'
    err.value = (e && e.message) || '加载失败'
  }
}

async function doDelete(r) {
  armed.value = ''
  try {
    await app.deleteAttachment(r.conversation_id, r.id)
    /* 🔴 删完**重拉**而不是本地 `filter` 掉：本地删掉的话，"服务端其实没删成"
       （那条端点回 404 我们就当成功）在这一屏上永远看不出来 —— 刷新一下它又回来了。
       ⚠️ 那句提示必须写在 `await load()` **之后**：`load()` 开头会把 `note` 清空
       （它同时服务于"刷新"按钮），写在前面就是一行**永远看不见**的代码。 */
    await load()
    note.value = '已删除：' + r.filename
  } catch (e) {
    err.value = '删除失败：' + ((e && e.message) || e)
  }
}

function shortId(v) {
  return v ? String(v).slice(0, 6) : '—'
}

/** 后缀药丸上那几个字（大写）。空后缀 ⇒ **空串** ⇒ 模板用 `v-if` 不渲染这一格。
 *
 *  🔴 取**服务端给的那个后缀**（`r.ext`，白名单校验的产物），⛔ **不从 `filename` 现切**：
 *  `filename` 是显示串、用户能随便改，两处口径一旦不一致，药丸上写的和左边图标挑的
 *  就**不是同一件事**了 —— 而两个都在同一行上，用户只会觉得界面在瞎说。
 *  ⚠️ 大写是显示约定（`pdf` → `PDF`）；映射那头比的是**小写**，两处各转各的，
 *  ⛔ 别在这里转完再指望 `attIcon` 认（它自己 `toLowerCase()`，重复一次无害但没必要）。 */
function extLabel(r) {
  return String(r.ext || '').toUpperCase()
}

/** ⚠️ 服务端回的是 **naive** 时间串（无时区后缀）。`new Date()` 对无后缀的串按**本地时区**
 *  解析（ES 规范：date-time 形式缺时区 ⇒ 本地），而库里存的正是 `datetime.now()` 的本地值
 *  ⇒ 两边口径一致，⛔ 别给它补 `Z`（补了就是凭空加 8 小时）。 */
function timeText(v) {
  if (!v) return '—'
  const d = new Date(v)
  if (isNaN(d.getTime())) return String(v)
  const p = n => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

onMounted(load)
</script>
