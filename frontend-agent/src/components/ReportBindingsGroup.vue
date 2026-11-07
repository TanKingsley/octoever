<template>
  <section data-g="binds" class="rpt-group" :class="{ flash: flashKey === 'binds' }">
    <button type="button" class="rpt-ghead" :aria-expanded="bindsOpen"
            @click="toggleGroup('binds')">
      <span class="rpt-gicon gi-binds" :class="bindsState" aria-hidden="true" v-html="Icons.crosshair"></span>
      <span class="rpt-gtitle">绑定指标槽位</span>
      <span class="rpt-gsum" :class="bindsState">{{ boundCount }}/{{ slotRows.length }} 已绑定</span>
      <span class="rpt-gchev" aria-hidden="true">▾</span>
    </button>
    <div v-show="bindsOpen" class="rpt-gbody">
      <!-- 🆕 2026-11-01（用户：「这是啥意思」）：原来这段说明尾句和下面那句
           「「写 0」不提供 —— …」说的是同一件事，且段选本身已经把两档摆在屏幕上
           ⇒ 压成一句：说明句里带上「不会当成 0」，被禁用的那一档的原因只留
           `title`（悬停时给，不占版面）。⛔ 别再往这一行后面加解释性长句。 -->
      <!-- 🆕 2026-10-30（第五轮）：空槽位在报告里写什么，是**策略**不是说明
           （用户原话：「别埋在说明文字里，做成单选 segmented」）。
           🆕 2026-11-01（用户：「上面一句话已经描述了，这是不是可以删掉了」）：
           那组单选框已删 —— 它只有一档真能选、另一档是永久禁用的，摆在屏上
           不是控件而是又一块状态牌，而说明句已经交代了后果。
           唯一剩下的那个口径仍然成立：槽位空 ⇒ 标「缺数据」，**绝不写成 0**
           （`report/builder.py` 的 `GAP_PREFIX`）。⛔ 别再加回任何"写 0"的档。 -->
      <p class="rpt-gdesc">槽位决定这份报告在本空间里取哪些数。没绑上的槽位会标「缺数据」，不会当成 0。</p>
      <!-- 🆕 2026-11-05：三颗动作按钮的闸门提示（只提示、不阻断，见 `bindGuard`）。
           ⛔ 别做成常驻红：空槽位是**合法结果**，常驻红会把「选择」说成「故障」。 -->
      <p v-if="gapNotice" class="rpt-hint rpt-bind-miss" role="status">{{ gapNotice }}</p>
      <p v-if="dictState === 'error'" class="rpt-hint warn">
        指标候选没读到（{{ dictErr }}）—— 仍可手打指标名。
      </p>

      <div v-if="slotRows.length" class="rpt-binds">
        <!-- 🔴🆕 2026-10-28：已绑定的指标是**一颗颗药丸**，输入框只当"再加一个"的草稿。
             ⛔ 别退回"把逗号串直接 `v-model` 进输入框"那一版（用户报的就是它）：
             原生 `<datalist>` 的候选**按当前输入过滤** ⇒ 框里已经有「销售额」时，
             想加第二个指标，候选里只剩它自己；而想清空候选就得清空输入框，
             清空又等于**把已绑定那个一起删了**（同一个串）。
             用户原话：「选中之后必须删除清空才能更换其他标签，无法通过逗号选中多个」。
             ⇒ 药丸承载**已绑定**，草稿框**永远是空的**（候选永远全量），
             逗号 / 分号 / 回车 / 失焦即落一颗；`form.bindings` 仍是逗号串（后端
             `_split_metrics` 逐字认它），药丸只是这份串的**显示**。 -->
        <div v-for="r in slotRows" :key="r.key" class="rpt-bind"
             :class="{ filled: _bindingNames(r.key).length,
                       need: gapWarn.includes(r.key) && !_bindingNames(r.key).length }">
          <!-- 🆕 2026-10-30（第五轮）：一行 = 清单项，⛔ 不是「标签 + 输入框」那种表单行。
               先扫**状态点**（认得出 / 半认 / 认不出），再读槽位名，右边是这一行唯一的主动作。
               ⛔ 别退回 `<label for>` 那一版：那会把"选指标"说成"填字段"。 -->
          <div class="rpt-bind-head">
            <span class="rpt-bind-dot" :class="bindingState(r.key)" aria-hidden="true"></span>
            <span class="rpt-bind-title">{{ r.heading }} · {{ r.label }}</span>
            <!-- 🆕 2026-10-31：「必选 / 可选」跟名字走。🔴 服务端没给 `required`
                 的槽位**不渲染**（⛔ 别默认成"可选"：不知道 ≠ 不是必选）。 -->
            <span v-if="typeof r.required === 'boolean'" class="rpt-bind-req"
                  :class="{ opt: !r.required }">{{ r.required ? '必选' : '可选' }}</span>
            <span v-if="bindingText(r.key)" class="rpt-bind-tag"
                  :class="bindingState(r.key)">{{ bindingText(r.key) }}</span>
            <!-- 🆕 批 3b：**计划级**输出形式。🔴 放在 ① 每一行里、不锁结构：
                 出厂模板的「模板结构」是只读的，没有这一行就永远配不出
                 「只出图」；而它只进覆盖的 `slot_outputs`，⛔ 不固化结构。 -->
            <label class="rpt-bind-out" :for="'rb-out-' + r.key">
              <span class="rpt-bind-outk">输出</span>
              <select :id="'rb-out-' + r.key" class="rpt-outsel"
                      :value="planSlotOutput(r.key)"
                      @change="setPlanSlotOutput(r.key, $event.target.value)"
                      :aria-label="r.heading + ' · ' + r.label + ' 输出形式'">
                <option value="__inherit">跟随模板（{{ inheritOutputHint(r.label) }}）</option>
                <option v-for="o in slotOutputOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
              </select>
            </label>
            <!-- 🆕 2026-11-04：**计划级**图型。🔴 与「输出」同样只进覆盖的
                 `slot_charts`、**不带 `sections`** ⇒ 不固化结构。
                 没有它，换图型只能「改成自定义结构」⇒ 计划从此不跟出厂模板。 -->
            <label class="rpt-bind-out" :for="'rb-kind-' + r.key">
              <span class="rpt-bind-outk">图型</span>
              <select :id="'rb-kind-' + r.key" class="rpt-kindsel"
                      :value="planSlotKindOf(r.key)"
                      @change="setPlanSlotKindOf(r.key, $event.target.value)"
                      :aria-label="r.heading + ' · ' + r.label + ' 图型'">
                <option value="__inherit">跟随模板（{{ inheritKindHintRow(r) }}）</option>
                <option value="auto">自动（按数据形状）</option>
                <option v-for="o in slotKindOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
              </select>
            </label>
            <!-- 🆕 2026-11-05：地图包（计划级图型是对象 `{type,map}`）。
                 ⚠️ 必须**在 label 外**：label 的 `for` 已指向图型下拉，
                 再塞一个控件进去，点地图包会先被标签转发到图型上。 -->
            <label v-if="planSlotKindOf(r.key) === 'map' && mapOptions.length"
                   class="rpt-bind-out" :for="'rb-map-' + r.key">
              <span class="rpt-bind-outk">地图包</span>
              <select :id="'rb-map-' + r.key" class="rpt-mapsel"
                      :value="planSlotMapOf(r.key)"
                      @change="setPlanSlotMapOf(r.key, $event.target.value)"
                      :aria-label="r.heading + ' · ' + r.label + ' 地图包'">
                <option v-if="!planSlotMapOf(r.key)" value="">请选择地图包</option>
                <option v-for="m in mapOptions" :key="m.key" :value="m.key">{{ m.city }}（{{ m.key }}）</option>
              </select>
            </label>
            <span v-else-if="planSlotKindOf(r.key) === 'map'" class="rpt-kindhint">
              {{ mapStateHint || '正在读取地图包…' }}
            </span>
            <button type="button" class="rpt-link rpt-bind-pick"
                    @click="focusDraft(r.key)">选择指标</button>
          </div>
          <!-- 🆕 2026-11-05：图型的数据前提（选中具体档时才出现；跟随 / 自动另有说明）。 -->
          <p v-if="slotKindHint(planSlotKindOf(r.key))" class="rpt-kindhint">{{ slotKindHint(planSlotKindOf(r.key)) }}</p>
          <div class="rpt-bind-box">
            <!-- 只在**字典读到了**（`dictState === 'ok'`）且查无此名时才标红：
                 字典没读到时是「未核对」，⛔ 不是「字典里没有」（拿没做的检查当结论）。 -->
            <!-- 🆕 批 A：药丸带上「版本 / 责任人」小字（字典列表本来就下发这两个字段）。
                 🔴 查不到 / 字典没读到 ⇒ 一个字都不加，⛔ 不写「—」冒充"没有版本"。 -->
            <span v-for="(n, i) in _bindingNames(r.key)" :key="n + '#' + i" class="rpt-chip"
                  :class="{ bad: dictState === 'ok' && !metricLookup(n) }">
              <span class="rpt-chip-name">{{ n }}</span><span v-if="metricMeta(n)" class="rpt-chip-meta">{{ metricMeta(n) }}</span><button type="button" class="rpt-chip-x" :title="'移除 ' + n"
                      @click="dropBinding(r.key, i)">×</button>
            </span>
            <!-- 🔴 有了药丸就**不再显示提示语**（用户 2026-10-28：「选中一个之后就不要
                 还显示提示文字吧」）—— 那片字挨着药丸，看着像"已经填进去的内容"。
                 ⚠️ 但草稿框**仍要占满剩下的那一行**（`flex:1`，⛔ 别按"有药丸就收窄"）：
                 原生 `<datalist>` 那个向下的小箭头画在**输入框的右端**，框一收窄，
                 箭头就跑到整格的中间去了（用户当天第二句就是这么发现的）。 -->
            <!-- 🆕 批 B2：卡式候选面板（Teleport 到 body + 视口定位）。
                 🔴 不再用原生 `datalist`：弹层交给浏览器 ⇒ 样式/深色不受控、也带不出
                 「版本 · 责任人 · 口径」。面板挂在 body 上 ⇒ 不会被滚动容器裁掉。 -->
            <!-- 🔴 输入框必须**单独**有 `@click`：按 Esc / 选完 / 点面板外关掉之后，
                 焦点仍留在输入框里 ⇒ `@focus` 不会重放，用户再点一下毫无反应
                 （用户 2026-10-31：「不顺手的地方也需要修」）。 -->
            <input :id="'rb-' + r.key" v-model="drafts[r.key]" class="rpt-in rpt-bind-draft"
                   role="combobox" aria-autocomplete="list"
                   :aria-expanded="pickKey === r.key"
                   :placeholder="_bindingNames(r.key).length
                     ? '再加一个'
                     : '未绑定 —— 点击选择指标'"
                   @focus="openPicker(r.key, $event.target)"
                   @click="openPicker(r.key, $event.target)"
                   @input="openPicker(r.key, $event.target)"
                   @keydown="onBindKey($event, r.key)"
                   @change="commitDraft(r.key)"
                   @blur="onBindBlur(r.key)" />
          </div>
          <!-- 🆕 批 3b：没有分组维度时**当场说**为什么出不了图，⛔ 别等生成后
               在报告正文里看到「没有可作横轴的分类列」。两个指标以上会走
               指标对比图（`builder._parts_chart_dataset`），所以只在 1 个时提示。
               🆕 2026-11-05：输出是「只出表」⇒ 这条提示不出现（用户没要图）；
               文案也不再劝"再绑一个指标做对比图"。 -->
          <!-- 🔴 画不出图是**问题**，不是提示 ⇒ 用警示色（用户 2026-11-05：
               「这两段提示文字是不是可以用红色显示」）。 -->
          <p v-if="chartHint(r.key)" class="rpt-hint rpt-hint-bad">{{ chartHint(r.key) }}</p>
          <!-- 🆕 2026-11-05：**按这条指标真实返回的列**补图（不动业务 SQL）。
               🔴 只有用户点了按钮才真跑一次 SQL —— 不点不花钱。 -->
          <div v-if="colPickEligible(r.key)" class="rpt-colpick">
            <button v-if="!sampleOf(r.key)" type="button" class="rpt-colpick-btn"
                    @click="fetchSlotSample(r.key)">
              取一次数据，看看能按哪一列画
            </button>
            <span v-else-if="sampleOf(r.key).state === 'loading'" class="rpt-colpick-note">
              正在取数…
            </span>
            <template v-else-if="sampleOf(r.key).state === 'error'">
              <span class="rpt-colpick-note rpt-colpick-bad">
                取不到数：{{ sampleOf(r.key).error }}
              </span>
              <!-- 🔴 失败必须留一条**再试**的路：错误态里那颗按钮被 `v-if` 挡掉了，
                   不补这颗就只剩一句红字，用户得刷新整页才能重来。 -->
              <button type="button" class="rpt-colpick-btn"
                      @click="fetchSlotSample(r.key)">再试一次</button>
            </template>
            <template v-else>
              <label class="rpt-dimpick-one" :for="'rb-cx-' + r.key">
                <span class="rpt-dimpick-k">分类列</span>
                <select :id="'rb-cx-' + r.key" class="rpt-dimsel"
                        :value="slotColPickOf(r.key, 'x')"
                        @change="setSlotColPick(r.key, 'x', $event.target.value)"
                        :aria-label="r.heading + ' · ' + r.label + ' 分类列'">
                  <option value="">不选</option>
                  <option v-for="c in sampleColsOf(r.key)" :key="c.name" :value="c.name">
                    {{ c.name }}{{ c.numeric ? '（数值）' : '' }}
                  </option>
                </select>
              </label>
              <label class="rpt-dimpick-one" :for="'rb-cy-' + r.key">
                <span class="rpt-dimpick-k">数值列</span>
                <select :id="'rb-cy-' + r.key" class="rpt-dimsel"
                        :value="slotColPickOf(r.key, 'y')"
                        @change="setSlotColPick(r.key, 'y', $event.target.value)"
                        :aria-label="r.heading + ' · ' + r.label + ' 数值列'">
                  <option value="">不选</option>
                  <option v-for="c in sampleColsOf(r.key)" :key="c.name" :value="c.name">
                    {{ c.name }}{{ c.numeric ? '' : '（分类）' }}
                  </option>
                </select>
              </label>
              <span v-if="sampleOf(r.key).note" class="rpt-colpick-note">
                {{ sampleOf(r.key).note }}
              </span>
              <span class="rpt-colpick-note">取到 {{ sampleOf(r.key).rows.length }} 行 · 只读这一次，生成报告时按计划重新取数</span>
            </template>
          </div>
          <!-- 🆕 2026-11-05：把缺的那一列**当场选好**（用户：「这个 sql 没有选择
               着色的列…前端是不是应该让其选择好呢」）。
               🔴 选项只取指标自己声明的可分组列（`group_columns`）：维度会进
               GROUP BY，⛔ 不能让人随便挑一列 —— 那就成了"按身份证号分组"。
               🔴 选完立刻走 `/reports/bindings/check` 复验（`setPlanDimOf`）。 -->
          <div v-if="dimPickEligible(r.key)" class="rpt-dimpick">
            <label v-for="i in dimSlots(r.key)" :key="'d' + i"
                   class="rpt-dimpick-one" :for="'rb-dim-' + r.key + '-' + i">
              <span class="rpt-dimpick-k">分组列{{ dimSlots(r.key) > 1 ? ' ' + i : '' }}</span>
              <select :id="'rb-dim-' + r.key + '-' + i" class="rpt-dimsel"
                      :value="planDimOf(r.key, i - 1)"
                      @change="setPlanDimOf(r.key, i - 1, $event.target.value)"
                      :aria-label="r.heading + ' · ' + r.label + ' 分组列'">
                <option value="">不分组（只出一个总数）</option>
                <option v-for="c in dimOptionsOf(r.key)" :key="c" :value="c">{{ c }}</option>
              </select>
            </label>
          </div>
          <!-- 🆕 批 A：口径摊在行下（字典 `definition`）。🔴 一个都查不到 ⇒ 整行不出，
               ⛔ 不写「口径：—」（"没填口径"和"口径是空的"不是一回事）。 -->
          <p v-if="_bindingDefs(r.key).length" class="rpt-bind-def">
            口径：{{ _bindingDefs(r.key).join('；') }}
          </p>
          <!-- 🆕 2026-11-01：已绑上的指标**跑不通这个槽位**时当场说清。
               原因就是取数时会报的那句（服务端同一份判定），⛔ 别在这里改写。 -->
          <p v-if="slotIssue(r.key)" class="rpt-hint warn rpt-bind-warn">
            这格取不到数：{{ slotIssue(r.key) }}
          </p>
        </div>
      </div>
      <p v-else class="rpt-hint">这份模板没有指标槽位。</p>

      <!-- 🔴 结果槽位**在计划里绑不了**：它引用的是「对话里刚查好的那条结果」，
           而后台定时执行时**没有上一次查询**。硬绑一个 qid = 每次跑都指向不存在的结果。
           ⇒ 如实说清，⛔ 不给一个注定落空的输入框。 -->
      <p v-if="resultRows.length" class="rpt-hint">
        还有 {{ resultRows.length }} 个<b>结果槽位</b>（{{ resultRows.join('、') }}）引用对话里的数据：
        只能在<b>对话</b>里用，计划绑不了。
      </p>
    </div>
  </section>
</template>

<script setup>
/* 「绑定指标槽位」—— 从 `ReportsView.vue` 拆出来的**第十四块**（拆壳，2026-11-07）。
 * 它画的是 ① 整组：组头摘要、缺数据的说明、逐槽位那一行
 * （状态点 / 槽位名 / 必选签 / 输出形式 / 图型 / 地图包 / 指标药丸与草稿框 /
 *  画图提示 / 补图控件 / 分组列 / 口径 / 取数原因），以及"结果槽位为什么绑不了"那一句。
 *
 * 🔴 搬的是**画**。`drafts`（草稿输入）/ `pickKey`（候选面板开着哪个槽位）留在父屏：
 * 弹层 `ReportMetricPicker` 还在父屏，子件只把"要开面板 / 选了 / 回车 / 失焦"回抛上去。
 * ⚠️ 十三个动作做成同名薄壳 emit，⛔ 别内联成 `$emit('x')`：
 * `reports_struct_check.js` 按表达式字面找输出/图型下拉的 `setPlanSlotOutput(r.key, …)`、
 * 草稿框的 `openPicker(r.key, $event.target)`、缺口的 `fetchSlotSample(r.key)`。
 *
 * 🔴 二十二个只读判定走**函数 props**（`_bindingNames` / `bindingDefs` / `bindingState` /
 * `bindingText` / `metricLookup` / `metricMeta` / `planSlot*` / `inherit*` / `chartHint` /
 * `colPickEligible` / `sampleOf` / `sampleColsOf` / `slotColPickOf` / `dim*` / `slotIssue`）：
 * 它们读父屏的 `form.bindings` / `metrics` / `planOutputs` / `planCharts` / `planDims` /
 * `samples` / `bindChecks` —— 拷一份进子件必然与父屏漂，"这个名字认不认得"只许有一个口径。
 * ⚠️ `_bindingNames` / `_bindingDefs` 带下划线，**不做 prop 名**（Vue 对 `$`/`_` 开头的
 * props 有保留前缀告警）⇒ prop 叫 `bindingNames` / `bindingDefs`，子件里保留同名薄壳，
 * 模板逐字不动。
 * ⚠️ `SLOT_KIND_OPTIONS` / `SLOT_OUTPUT_OPTIONS` 在子件叫 `slotKindOptions` / `slotOutputOptions`
 * （prop）；父屏那两个 `const` 名字不变 —— 结构检查要按 `const SLOT_KIND_OPTIONS = [` 抠清单。
 */
import { Icons } from '../components/icons.js'

const props = defineProps({
  /** 折叠态（父屏 `openGroups.binds`）。 */
  bindsOpen: { type: Boolean, default: false },
  /** 从右栏点「绑定指标」组时整组闪一下（`'binds' | ''`）。 */
  flashKey: { type: String, default: '' },
  /** 组序号点与摘要药丸的状态（`'done' | 'idle'`）。 */
  bindsState: { type: String, default: 'idle' },
  /** 已绑定的槽位数。 */
  boundCount: { type: Number, default: 0 },
  /** 槽位清单（`{ key, heading, label, required }`，键与后端同形 `章节.槽位`）。 */
  slotRows: { type: Array, default: () => [] },
  /** 必选槽位还空着时那句页内说明（空串 = 不说）。 */
  gapNotice: { type: String, default: '' },
  /** 正在呼吸红的槽位键（`bindGuard` 那一轮提示）。 */
  gapWarn: { type: Array, default: () => [] },
  /** 指标字典三态（`loading | ok | error`）。 */
  dictState: { type: String, default: 'loading' },
  /** 字典读失败的原因。 */
  dictErr: { type: String, default: '' },
  /** 每个槽位的草稿输入（父屏 `reactive`）。⚠️ 只改键，⛔ 别整个替换。 */
  drafts: { type: Object, required: true },
  /** 哪个槽位开着候选面板（与父屏 `ReportMetricPicker` 共用）。 */
  pickKey: { type: String, default: '' },
  /** 已装的地图包（父屏 `mapOptions`）。 */
  mapOptions: { type: Array, default: () => [] },
  /** 地图包还没读到时的那句提示。 */
  mapStateHint: { type: String, default: '' },
  /** 结果槽位（只用来解释"这里绑不了"）。 */
  resultRows: { type: Array, default: () => [] },
  /** 输出形式下拉的选项（父屏 `const SLOT_OUTPUT_OPTIONS`）。 */
  slotOutputOptions: { type: Array, default: () => [] },
  /** 图型下拉的选项（父屏 `const SLOT_KIND_OPTIONS`）。 */
  slotKindOptions: { type: Array, default: () => [] },
  /** 这个槽位已绑定的指标名（拆逗号串）。 */
  bindingNames: { type: Function, required: true },
  /** 这些指标在字典里的口径。 */
  bindingDefs: { type: Function, required: true },
  /** 状态点三档（`known | partial | unchecked | unknown`）。 */
  bindingState: { type: Function, required: true },
  /** 状态点旁边那句（"已核对" / "字典里没有" …）。 */
  bindingText: { type: Function, required: true },
  /** 字典里按名字/别名找指标。 */
  metricLookup: { type: Function, required: true },
  /** 药丸上「版本 · 责任人」那行小字。 */
  metricMeta: { type: Function, required: true },
  /** 这个槽位（按 `章节.槽位` 键）生效的输出形式。 */
  planSlotOutput: { type: Function, required: true },
  /** 这个槽位生效的图型（跟随模板时回落模板声明）。 */
  planSlotKindOf: { type: Function, required: true },
  /** 这个槽位生效的地图包键。 */
  planSlotMapOf: { type: Function, required: true },
  /** 「跟随模板」时模板给这个槽位声明的输出形式。 */
  inheritOutputHint: { type: Function, required: true },
  /** 「跟随模板」时模板给这个槽位声明的图型。 */
  inheritKindHintRow: { type: Function, required: true },
  /** 图型的数据前提提示（`KIND_DIM_NEEDS`）。 */
  slotKindHint: { type: Function, required: true },
  /** 已绑上的指标跑不通这个槽位的原因（服务端同一份判定）。 */
  slotIssue: { type: Function, required: true },
  /** 画不出图的原因（空串 = 不提示）。 */
  chartHint: { type: Function, required: true },
  /** 能不能在这里"取一次数、按列补图"。 */
  colPickEligible: { type: Function, required: true },
  /** 这个槽位取到的那次样例（`{ state, rows, note } | null`）。 */
  sampleOf: { type: Function, required: true },
  /** 样例里可选的列。 */
  sampleColsOf: { type: Function, required: true },
  /** 这个槽位当前选的分类列 / 数值列。 */
  slotColPickOf: { type: Function, required: true },
  /** 能不能当场补分组列。 */
  dimPickEligible: { type: Function, required: true },
  /** 这个槽位要几列分组（热力图两轴）。 */
  dimSlots: { type: Function, required: true },
  /** 可选的维度列（指标自己声明的 `group_columns`）。 */
  dimOptionsOf: { type: Function, required: true },
  /** 这个槽位当前的分组列。 */
  planDimOf: { type: Function, required: true },
})

const emit = defineEmits([
  'toggle-group', 'open-picker', 'bind-keydown', 'commit-draft', 'bind-blur',
  'focus-draft', 'drop-binding', 'fetch-sample', 'set-col-pick', 'set-plan-dim',
  'set-slot-output', 'set-slot-kind', 'set-slot-map',
])

/* ⚠️ 这两个带下划线的名字只在本组件里存在（prop 名去掉了下划线）——
   模板逐字保留父屏的写法，⛔ 别把它改成 `props.bindingNames(...)`。 */
function _bindingNames(key) { return props.bindingNames(key) }
function _bindingDefs(key) { return props.bindingDefs(key) }

function toggleGroup(k) { emit('toggle-group', k) }
function openPicker(key, el) { emit('open-picker', key, el) }
function onBindKey(ev, key) { emit('bind-keydown', ev, key) }
function commitDraft(key) { emit('commit-draft', key) }
function onBindBlur(key) { emit('bind-blur', key) }
function focusDraft(key) { emit('focus-draft', key) }
function dropBinding(key, i) { emit('drop-binding', key, i) }
function fetchSlotSample(key) { emit('fetch-sample', key) }
function setSlotColPick(key, field, col) { emit('set-col-pick', key, field, col) }
function setPlanDimOf(key, i, col) { emit('set-plan-dim', key, i, col) }
function setPlanSlotOutput(key, v) { emit('set-slot-output', key, v) }
function setPlanSlotKindOf(key, v) { emit('set-slot-kind', key, v) }
function setPlanSlotMapOf(key, v) { emit('set-slot-map', key, v) }
</script>
