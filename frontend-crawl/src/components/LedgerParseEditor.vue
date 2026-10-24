<!-- 台账层解析编辑器（v0.50）——站点「解析默认」（DataSourceFormModal 卡③）与「入口链接独立解析」
     （ParseOverrideField 内芯）共用同一套字段：结构选择器 8 键（含 v0.85 的链接正则两键）+ html 布尔 + 列表页预算 max_pages +
     内容提取配置（默认字段两行 + 自定义字段表）。
     键模型 = 后端 _SITE_PARSE_KEYS ∪ 运行时行为键（_normalize_site_parse 口径）；v-model 绑定一个
     **编辑形态**对象（lpBlank/lpFill 产生）：文本键空串占位、html 布尔、max_pages/include **声明式**
     （未声明键 = 不参与覆盖，随源级）；fields 行编辑态 {name,selector,type,length?,precision?,scale?}，
     规范串在持久化边界由 utils/parseProfile.js lpClean compose（本组件不实时重写）。

     v0.51 视觉对齐采集源「内容提取配置」卡：内容/标题选择器从顶部结构表挪进本卡，与「要不要这个字段」
     的勾选同排（源表单是同款布局）；本层的**声明式**语义靠三处显式表达 ——
     ① 复选框 :checked 只读绑定 + @change 落键（未点过 = 不落键），留空时列写「随源级」；
     ② 卡底 note 常驻说明「本层未声明 → 跟随采集源」，已声明时改写成声明内容；
     ③ 已声明时出现「撤销声明」按钮，把键删回不声明（旧折叠面板的「收起=不声明」靠这个补回来）。
     样式：字段表/卡体复用既有 .pf-* / .ce-* / .form-*，本组件不再需要 .lp-*（旧的折叠头已删）。 -->
<template>
  <div class="lp-parse">
    <div class="form-grid">
      <div class="form-group">
        <label class="form-label"><span>条目选择器</span></label>
        <input class="form-input mono" :class="{ 'is-bad': lint.errors.selector }" v-model="m.selector" placeholder="CSS 或 XPath（// 开头）" />
        <SelectorVerifyButton v-if="verifyDraft" :draft="verifyDraft" field-key="selector" :value="m.selector" />
        <div class="form-hint" style="color:var(--c-hint);font-size:11.5px">列表页条目链接，如 <code>ul.list li.item a</code>；JSON 列表接口源请用「列表数据路径」</div>
        <div v-if="lint.errors.selector" class="sel-hint" :class="{ warn: lint.errors.selector.ok }">{{ lint.errors.selector.message }}</div>
      </div>
      <div class="form-group">
        <label class="form-label"><span>分页选择器</span></label>
        <input class="form-input mono" v-model="m.pagination" placeholder="如 a.next · page/{n} · index_{n-1}.html（留空=单页）" />
        <!-- 分页模板配置期预览（v0.64）：判定在后端，这里只渲染展开结果。
             偏移 K 口径同源表单：K = 2 −（站点第 2 页 URL 里的数字 X），种子恒算第 1 页。 -->
        <PaginationPreview :seed="seed" :template="m.pagination" :max-pages="Number(m.max_pages) || null" />
      </div>
      <div class="form-group">
        <label class="form-label"><span>列表数据路径</span></label>
        <input class="form-input mono" v-model="m.data_path" placeholder="如 data（JSON 接口源；JSONP 回调名不算路径）" />
      </div>
      <div class="form-group">
        <label class="form-label"><span>条目 URL 字段</span></label>
        <input class="form-input mono" v-model="m.url_field" placeholder="url" />
      </div>
      <!-- 条目链接由 JS 生成（v0.85）：条目锚点写成 `<a href="javascript:toXxs('<hex>')">`（真 URL 由页内 JS 拼）
           时用一条正则从锚点属性里取真 URL。本层**声明式**（留空 = 随源级，与附件/请求形态同纪律）——
           与请求形态**不同**：后端对这两键不要求配对（未配对的值照样落库，合法性由合规自检带证据驳回），
           故这里两个输入框各自留空即不声明，半声明的红字由卡上方 lpIssues 给出。
           ⚠️ 与「条目选择器」是两回事：selection 选哪些元素，这里决定从元素上怎么取 URL。 -->
      <div class="form-group">
        <label class="form-label"><span>链接正则 <span style="color:var(--c-hint);font-weight:400">（可选 · 留空 = 随源级）</span></span></label>
        <input class="form-input mono" v-model="m.link_url_regex" placeholder="如 toXxs\('([0-9a-f]+)'\)" />
        <div class="form-hint" style="color:var(--c-hint);font-size:11.5px">在锚点的 <code>href</code> / <code>onclick</code> / <code>data-url</code> 值上搜一次（顺序即优先级），<b>恰好 1 个捕获组</b>；没命中的锚点照常按普通 href 抽</div>
      </div>
      <div class="form-group">
        <label class="form-label"><span>链接 URL 模板 <span style="color:var(--c-hint);font-weight:400">（可选 · 与正则成对）</span></span></label>
        <input class="form-input mono" v-model="m.link_url_template" placeholder="如 /shga/wzXxfbGj/detail?pa={1}" />
        <div class="form-hint" style="color:var(--c-hint);font-size:11.5px">用捕获组 1 填 <code>{1}</code>；须以 <code>/</code> 或 <code>http(s)://</code> 开头（裸相对路径会拼出重复路径段）</div>
        <!-- 输入框旁就地体检（v0.85）：判定全在后端（与引擎运行时同一份判据），前端只渲染；
             两键都留空时整块不渲染（不声明本就如此）。 -->
        <LinkUrlPreview :regex="m.link_url_regex" :template="m.link_url_template" />
      </div>
      <!-- 直连 POST 列表接口（v0.67）：本层**声明式** —— 留空 = 随源级（与附件两个行为键同纪律）。
           两键在后端**成对**落键（只有方法没有体 = 不声明），故这里只在选中 POST 时才要请求体，
           半声明由卡上方 lpIssues 的红字拦下。 -->
      <div class="form-group">
        <label class="form-label"><span>请求方法 <span style="color:var(--c-hint);font-weight:400">（可选 · 留空 = 随源级）</span></span></label>
        <select class="form-select" v-model="m.request_method">
          <option value="">随源级（不声明）</option>
          <option v-for="(lab, val) in REQUEST_METHOD_LABELS" :key="val" :value="val">{{ lab }}</option>
        </select>
        <div class="form-hint" style="color:var(--c-hint);font-size:11.5px">列表数据只能 POST 拿到时声明（种子 URL 填接口地址）</div>
      </div>
      <div class="form-group full" v-if="m.request_method">
        <label class="form-label"><span>请求体</span></label>
        <textarea class="form-input mono" rows="3" spellcheck="false" v-model="m.request_body"
                  placeholder='{"pageNo":{n},"pageSize":20}'></textarea>
        <div class="form-hint" style="color:var(--c-hint);font-size:11.5px">从 DevTools → Network 那条列表请求的 <b>Payload</b> 抄来；页码占位 <code>{n}</code> 写在值里，翻页即由请求体驱动（此时「分页选择器」留空）</div>
      </div>
      <div class="form-group full">
        <label class="chk-row">
          <input type="checkbox" v-model="m.html_under_json" />
          <span>该列表数据路径是 HTML 片段（非数组，用条目选择器二次抽链）</span>
        </label>
      </div>
      <!-- 结构性缺参就地提示（v0.50.1）：勾了 html 片段却缺 data_path / selector 时，保存会被拦；
           这里说清缺哪个键，免得看成「接口坏了」 -->
      <div v-if="issues.length" class="form-group full">
        <div class="lp-warn">
          <div v-for="(t, i) in issues" :key="i">{{ t }}</div>
        </div>
      </div>
    </div>

    <div class="form-grid">
      <div class="form-group full">
        <label class="form-label">最大抓取列表页 <span style="color:var(--c-hint);font-weight:400" v-if="pagesCeiling">1-{{ pagesCeiling }}</span></label>
        <input class="form-input" type="number" min="1" :max="pagesCeiling" v-model.number="m.max_pages"
               placeholder="留空 = 随采集源（不设本层默认）" />
        <div class="form-hint" style="color:var(--c-hint);font-size:11.5px">本层声明的列表页预算会盖掉归属 list_page 源的同键（声明式：留空即不覆盖）；引擎按全局上限兜底，别处单源想特殊可在该源上自设</div>
      </div>

      <!-- 内容提取配置（v0.51，与采集源同款布局）：把「要不要 / 怎么抽 / 留空怎么办」收进同一行。
           本层是**声明式**：选择器留空 = 不覆盖该键，运行时随源级 —— 故「留空时」列写的是「随源级」，
           与源表单的「自动取 <title>」是两回事（源表单那层才是回退链的起点）。 -->
      <div class="form-group full ce-block">
        <label class="form-label">内容提取配置 <span style="color:var(--c-hint);font-weight:400">（默认字段 · 本层声明式，留空 = 不设本层默认）</span></label>

        <div class="ce-sub">默认字段</div>
        <div class="ce-head">
          <span>启用</span><span>字段</span><span>选择器（CSS 或 XPath）</span><span>留空时</span>
        </div>
        <div class="ce-row">
          <label class="ce-chk" title="点一下即声明本层立场（未点过 = 不声明，跟随采集源）；取消勾选 = 本层声明「不保留标题」">
            <input type="checkbox" :checked="lpIncludeOn(m.include_title)" @change="onFlag('include_title', $event.target.checked)" />
          </label>
          <span class="ce-name">标题</span>
          <input class="form-input mono" :class="{ 'is-bad': lint.errors.title_selector }" v-model="m.title_selector" placeholder="留空 = 不设本层默认" />
          <span v-if="overridesSource" class="ce-fb ce-fb-ovr">盖过源级（本层非空即无条件覆盖归属采集源的同键）</span>
          <span v-else class="ce-fb">随源级（源级留空才自动取 <code>&lt;title&gt;</code> → 首个 h1）</span>
          <SelectorVerifyButton v-if="verifyDraft" class="sel-verify-row" :draft="verifyDraft" field-key="title_selector" :value="m.title_selector" />
          <!-- 跨列占满整行（.ce-row 是 4 列 grid）→ 提示紧跟本行、不被挤进第 5 格 -->
          <div v-if="lint.errors.title_selector" class="sel-hint" :class="{ warn: lint.errors.title_selector.ok }">{{ lint.errors.title_selector.message }}</div>
        </div>
        <div class="ce-row">
          <label class="ce-chk" title="点一下即声明本层立场（未点过 = 不声明，跟随采集源）；取消勾选 = 本层声明「不保留正文」">
            <input type="checkbox" :checked="lpIncludeOn(m.include_content)" @change="onFlag('include_content', $event.target.checked)" />
          </label>
          <span class="ce-name">正文</span>
          <input class="form-input mono" :class="{ 'is-bad': lint.errors.content_selector }" v-model="m.content_selector" placeholder="留空 = 不设本层默认" />
          <span v-if="overridesSource" class="ce-fb ce-fb-ovr">盖过源级（本层非空即无条件覆盖归属采集源的同键）</span>
          <span v-else class="ce-fb">随源级（源级留空则整页正文兜底）</span>
          <SelectorVerifyButton v-if="verifyDraft" class="sel-verify-row" :draft="verifyDraft" field-key="content_selector" :value="m.content_selector" />
          <div v-if="lint.errors.content_selector" class="sel-hint" :class="{ warn: lint.errors.content_selector.ok }">{{ lint.errors.content_selector.message }}</div>
        </div>
        <div class="ce-note" :class="{ off: flagsOff }">{{ flagNote }}</div>
        <button v-if="declaredFlags" type="button" class="ce-reset" @click="clearFlags">撤销本层开关声明</button>

        <!-- Jpage 政务模板：列表数据在页面 `<script type="text/xml">` 的内嵌 XML 里，原始 HTML 没有
             列表 DOM，静态模式下用户看到的选择器恒 0 命中。自动 = 按特征匹配后派生虚拟列表文档再交给
             条目选择器；留「关闭」是因为自动识别一旦误判，用户否则没有任何自救手段。 -->
        <div class="ce-jpage">
          <label class="form-label">Jpage 内嵌列表
            <span style="color:var(--c-hint);font-weight:400">（政务模板：列表在页面内嵌 XML 里）</span>
          </label>
          <select class="form-select" v-model="m.embedded_list">
            <option value="auto">自动识别（推荐）</option>
            <option value="off">关闭（按原始 HTML 解析）</option>
          </select>
        </div>

        <!-- 附件正文：字段体已抽到 AttachmentFields.vue（v0.65）—— 台账层与源表单共用同一份，
             不再各留一份拷贝。这里只留小节标题（本卡内与「自定义字段」同级）与 declarative 开关
             （本层是**声明式**：选择器留空 = 不声明、随源级，两个行为键留「随源级」即不落键）。 -->
        <div>
          <div class="ce-sub ce-sub-t">附件正文
            <span class="ce-sub-h">（详情页正文是 PDF/Word 文档时，下载并抽文本）</span>
          </div>
          <AttachmentFields v-model="m" declarative :lint-error="lint.errors.attachment_selector" :verify-draft="verifyDraft" />
        </div>

        <div class="ce-sub ce-sub-t">自定义字段 <span class="ce-sub-h">（可选 · 多字段完全自定义）</span></div>
        <div class="field-note" style="color:var(--c-hint);font-size:11.5px">本层 fields 仅在归属源无自写字段时补入（源级一旦自写自定义字段即以源为准）；详情页 HTML 按 CSS/XPath 逐条抽字段，类型决定落库列</div>
        <div class="pf-head" v-if="rows.length">
          <span>字段名</span><span>类型</span><span>抽取规则（CSS 或 XPath，// 开头）</span>
        </div>
        <template v-for="(f, i) in rows" :key="i">
          <div class="pf-row">
            <input class="form-input" :class="{ 'is-bad': nameIssues[i] }" v-model="f.name" placeholder="如 author / time" />
            <div class="pf-typecell">
              <select class="form-select pf-type" v-model="f.type" @change="seedFieldParams(f)"
                      title="列类型：按此建落库列并强转（varchar 超长截断，其余非法值置空不丢行）">
                <option v-for="s in FIELD_SPECS" :key="s.value" :value="s.value">{{ s.label }}</option>
              </select>
              <input v-if="f.type === 'varchar'" class="form-input pf-param" type="number" min="1" max="1000"
                     v-model.number="f.length" title="VARCHAR 长度 1-1000（超长文本自动截断到该值）" placeholder="长度" />
              <template v-else-if="f.type === 'decimal'">
                <input class="form-input pf-param" type="number" min="1" max="65"
                       v-model.number="f.precision" title="DECIMAL 总位数 1-65" placeholder="精度" />
                <span class="pf-comma">,</span>
                <input class="form-input pf-param" type="number" min="0" max="30"
                       v-model.number="f.scale" title="DECIMAL 小数位数 0-30（≤ 精度）" placeholder="小数" />
              </template>
            </div>
            <input class="form-input" :class="{ 'is-bad': fieldSelErrs[i] }" v-model="f.selector" placeholder="CSS 或 XPath（// 开头）" />
            <button type="button" class="pf-del" title="删除该字段" @click="removeField(i)">×</button>
          </div>
          <SelectorVerifyButton v-if="verifyDraft" class="sel-verify-row" :draft="verifyDraft" :field-key="`fields.${i}`" :value="f.selector" />
          <div v-if="nameIssues[i]" class="pf-rowerr">{{ nameIssues[i] }}</div>
          <!-- 与字段名红字**分行**：两者结论不同、级别也可能不同（名=必错，选择器=可仅为警告），
               合成一行就得二选一取色。同键双错时两行都出，各自说各自的事。 -->
          <div v-if="fieldSelErrs[i]" class="sel-hint" :class="{ warn: fieldSelErrs[i].ok }">{{ fieldSelErrs[i].message }}</div>
        </template>
        <button type="button" class="pf-add" @click="addField">＋ 添加字段</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, watch } from 'vue'
import { useSourceStore } from '../stores/sources.js'
import { useAppStore } from '../stores/app.js'
import { createSelectorLinter } from '../utils/selectorLint.js'
import SelectorVerifyButton from './SelectorVerifyButton.vue'  // 「验一下」：显式点击的匹配级校验（草稿由父级组装）
import PaginationPreview from './PaginationPreview.vue'  // 分页模板配置期预览（v0.64）：判定在后端
import AttachmentFields from './AttachmentFields.vue'  // 附件正文字段块（v0.65）：与采集源表单共用同一份，含 declarative 声明式语义
import LinkUrlPreview from './LinkUrlPreview.vue'  // 链接正则配置期体检（v0.85）：判定同样在后端，前端只渲染
import { FIELD_SPECS, FIELD_MAX, fieldNameIssue, lpBlank, lpIncludeOn, lpIssues, seedFieldParams, REQUEST_METHOD_LABELS } from '../utils/parseProfile.js'  // _minCharsOf 已随附件块移入 AttachmentFields

const props = defineProps({
  modelValue: { type: Object, default: () => lpBlank() },  // 编辑形态对象（父级 lpBlank/lpFill 保证键完整）
  /* true = 本层声明会**盖过**归属采集源的源级同键（本站已有关联采集源时由父级传入）。
     只改「留空时」列的措辞：默认写「随源级」（不声明就跟随），有关联源时写「盖过源级」——
     后者才是实际语义：本层一旦非空，源级那行改了也不生效（v0.49.1 按键无条件覆盖）。 */
  overridesSource: { type: Boolean, default: false },
  /* 分页预览锚点（v0.64）：本层编辑器被「入口链接独立解析」复用时，父级把该链接的 URL 传进来 ——
     分页模板只有配上具体种子 URL 才有意义（河南那套 `index_{n-1}.html` 正配在入口链接覆盖里）。
     站点「解析默认」没有单一 seed，留空 → 预览自隐。 */
  seed: { type: String, default: '' },
  /* 「验一下」（匹配级）的源草稿组装函数（可选）：父级拿得到种子/抓取条件时传；null = 四个按钮全自隐。
     本组件**不自己组装草稿** —— 台账层只有一个 parse 片段，而 `/verify-selectors` 要完整源形状
     （type/seeds/fetch…），拼错形状会静默抓错页。组装归父级，与 AttachmentFields 的 verifyDraft 同一条链。 */
  verifyDraft: { type: Function, default: null },
})
const emit = defineEmits(['update:modelValue'])

const srcStore = useSourceStore()
/* list_page 列表页预算上限（全局配置 crawl_list_pages_ceiling；config 未加载兜底 200，同源表单口径） */
const pagesCeiling = computed(() => {
  const v = Number(srcStore.crawlConfig && srcStore.crawlConfig.list_pages_ceiling)
  return (Number.isFinite(v) && v >= 1) ? Math.floor(v) : 200
})

/* m 直接代理父级编辑形态对象：成员 v-model 走属性赋值（改的是父级 parse_default/parse_override 的键）；
   兜底（非对象）时返回临时空白对象避免模板崩溃。
   注意：template 里 `m.x` 会自动解包，但 **脚本里必须写 `m.value.x`** —— ComputedRef 本身没有 fields/
   include_* 等属性，漏写 .value 会把值挂到 ref 对象上（真数据不落、不响应、要别的重渲染才“看起来”出现）。 */
const m = computed({
  get: () => (props.modelValue && typeof props.modelValue === 'object') ? props.modelValue : lpBlank(),
  set: v => emit('update:modelValue', v),
})

/* 自定义字段行（编辑态）。父级对象必带 fields 数组（lpBlank/lpFill）；缺则就地补空数组兜底。 */
const rows = computed(() => {
  const o = m.value
  if (!Array.isArray(o.fields)) o.fields = []
  return o.fields
})
function addField() {
  if (rows.value.length >= FIELD_MAX) return  // 上限由后端强校验；此处仅护栏
  rows.value.push({ name: '', selector: '', type: 'text' })
}
function removeField(i) { rows.value.splice(i, 1) }

/* 默认字段开关（**声明式**，与源表单的真开关不同一处）：未点过的键**不落键** = 本层不声明、运行时随源级；
   点过才把真布尔写进 include_*（true 与 false 都落，两者都是立场）。视觉按 lpIncludeOn 显示
   （未声明也显已勾，与源级缺省即抓一致）。declaredFlags 同时驱动卡底 note 与「撤销声明」按钮。 */
const declaredFlags = computed(() => {
  const o = m.value
  return typeof o.include_title === 'boolean' || typeof o.include_content === 'boolean'
})
const flagsOff = computed(() => m.value.include_title === false || m.value.include_content === false)
const flagNote = computed(() => {
  const o = m.value
  const off = [], on = []
  for (const [k, label] of [['include_title', '标题'], ['include_content', '正文']]) {
    if (typeof o[k] !== 'boolean') continue
    ;(o[k] ? on : off).push(label)
  }
  if (!off.length && !on.length) {
    return '标题 / 正文开关本层未声明 —— 运行时跟随采集源自身勾选；勾或取消勾即声明本层立场。'
  }
  const decl = []
  if (on.length) decl.push(`保留「${on.join('」「')}」`)
  if (off.length) decl.push(`不保留「${off.join('」「')}」`)
  let s = `本层已声明：${decl.join(' · ')} —— 无条件盖过归属源的同类开关。`
  if (off.includes('正文')) s += ' 不保留正文时每页仍产出一行、正文留空（附件照常下载）。'
  return s
})
function onFlag(key, val) { m.value[key] = val }  // 仅真布尔落键（val true/false）
/* 撤销本层声明：删键回到「不声明」（旧折叠面板「收起 = 不声明」的等价物）。 */
function clearFlags() {
  delete m.value.include_title
  delete m.value.include_content
}

/* 结构性缺参（html 片段模式缺 data_path/selector）——就地提示；保存入口另有 lpIssues 拦截（shared util） */
const issues = computed(() => lpIssues(m.value))

/* 逐行字段名自检（保留名 / 重名）：就地红字。**不并进上面的 issues 块** —— 那会把同一句话
   在卡里显示两遍；保存拦截由 lpSaveIssues 统一兜（含这里的检查）。 */
const nameIssues = computed(() => rows.value.map((f, i) => fieldNameIssue(f.name, i, rows.value)))

/* 选择器**语法**体检（行内）：判定在后端 `/crawl/validate-selectors`，前端只渲染文案 ——
   运行时判定就是后端 lxml 那一套，前端另写一份必然漂移（同「保留字段名后端下发、前端不镜像」）。
   取不到后端 → 整体不提示（见 selectorLint 的降级口径）。语法合法但匹配不上的判不出来，那走试抓。 */
const app = useAppStore()
const lint = createSelectorLinter(app.api)
/* 键用 `fields.<i>` 与三处结构键并列；后端只当**不透明键**回传（不解析语义），故下标即可 */
function lintMap() {
  const o = m.value
  const map = { selector: o.selector, title_selector: o.title_selector, content_selector: o.content_selector,
                attachment_selector: o.attachment_selector }
  const fs = Array.isArray(o.fields) ? o.fields : []
  fs.forEach((f, i) => { map[`fields.${i}`] = f && f.selector })
  return map
}
const fieldSelErrs = computed(() => rows.value.map((f, i) => lint.errors[`fields.${i}`]))
/* 值序列化后比对：lintMap() 每次返回新对象，按引用比会恒判「变了」→ 每渲染都发请求。
   immediate：打开时若已带坏选择器（存量配置）立刻给提示；父级**挂载前**就填好值也覆盖得到
   （挂载后才填的那种本就触发 watch）。全空时 payload 为空 → 连请求都不发，故无额外开销。 */
watch(() => JSON.stringify(lintMap()), () => lint.schedule(lintMap()), { immediate: true })
</script>
