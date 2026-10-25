<template>
  <div class="drawer-mask" v-escape="close" @click.self="close">
    <div class="drawer drawer-form" role="dialog" aria-modal="true" :aria-label="isEdit ? '编辑站点' : '新建站点'">
      <div class="drawer-head">
        <div class="drawer-head-l">
          <span class="modal-title">{{ isEdit ? '编辑站点' : '新建站点' }}</span>
          <span class="muted" style="font-size:12px">站点资产台账：基础信息 + 入口链接</span>
        </div>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="close"><span v-html="app.icons.close"></span></button>
      </div>

      <!-- 两步向导 -->
      <div class="step-nav ds-wizard-nav" aria-label="创建步骤">
        <button type="button" class="step" :class="{ active: step === 1, done: step > 1 }" @click="goStep(1)">
          <span class="step-num">{{ step > 1 ? '✓' : '1' }}</span>基础信息
        </button>
        <span class="step-connector" :class="{ done: step > 1 }" aria-hidden="true"><i></i></span>
        <button type="button" class="step" :class="{ active: step === 2 }" @click="goStep(2)">
          <span class="step-num">2</span>入口链接
        </button>
      </div>

      <div class="drawer-body">
        <!-- Step1 基础信息 -->
        <div v-show="step === 1">
          <div class="form-card">
            <div class="form-card-head"><span class="num">①</span><b>基础信息</b></div>
            <div class="form-card-body">
              <div class="form-grid">
                <div class="form-group full" data-req="ds-name">
                  <label class="form-label"><span>站点名称 <span class="req">*</span></span></label>
                  <input class="form-input" :class="{ 'req-invalid': missing.name }" v-model="form.name" placeholder="如：XX 省公安厅官网" />
                </div>
                <div class="form-group full" data-req="ds-domain">
                  <label class="form-label">
                    <span>主域名 <span class="req">*</span></span>
                    <span v-if="isEdit && linkedCount" class="sens-tag" title="存在关联采集源，主域名不可修改">已被引用</span>
                  </label>
                  <input class="form-input" :class="{ 'req-invalid': missing.domain || !!guard.domain }" data-req="ds-domain-ctl"
                         :disabled="isEdit && linkedCount" v-model="form.domain" @input="guard.domain = ''"
                         placeholder="如：gov.cn 或 https://www.gov.cn/" />
                  <div v-if="guard.domain" class="field-err">{{ guard.domain }}</div>
                  <div class="form-hint" v-if="isEdit && linkedCount">该站点存在关联采集源，主域名不可修改（请先解除关联）</div>
                </div>
                <div class="form-group full">
                  <label class="form-label">
                    <span>附加授权域名 <span class="muted" style="font-weight:400">（可选，每行一个）</span></span>
                    <span v-if="isEdit && linkedCount" class="sens-tag" title="关联采集源存在也可随时增补/收回">关联中可改</span>
                  </label>
                  <textarea class="form-textarea" :class="{ 'req-invalid': !!guard.extra }" data-req="extra-domains-ctl" v-model="extraText" rows="2"
                            :disabled="form.unrestricted_domains"
                            @input="guard.extra = ''"
                            :placeholder="'如：api.' + (form.domain || '主域名') + '（JS 动态渲染 / 真实接口请求域名与主域名不一致时登记）'" />
                  <div v-if="guard.extra" class="field-err">{{ guard.extra }}</div>
                  <div v-if="form.unrestricted_domains" class="form-hint">已开启「不限制域名」，这里的附加域名不再生效（保留备用，关掉开关即恢复）。</div>
                  <div v-else class="form-hint">归属该站的采集源授权范围 = 主域名 + 这里的附加域名；种子/接口请求落在此范围即放行，运行期即时生效（改完无需重存采集源）。与主域名同受内网/黑名单防护。<b>留空 = 只授权主域名</b>（不含其它域名），要放行全部域名请用下面的开关。</div>
                </div>
                <div class="form-group full">
                  <!-- 不限制域名（v0.63）：把「空=不限」这个语义显式化成开关。
                       不能反过来让「附加域名留空」自己等于不限 —— host_in_allowed 的空=全拒 是
                       全库七处的既定前提（种子校验/越域改写拦截/归属匹配），翻转会让 deny-by-default
                       消失。这里给的是一个明说的口子：开了之后站点抓取范围变成空列表（=引擎全放行）。
                       默认关；改它即时生效、**不触发关联采集源重审批**（与附加域名同款先例）。 -->
                  <div class="incr-row">
                    <label class="toggle" :title="form.unrestricted_domains ? '已不限制：归属采集源可抓任意域名' : '限制中：仅主域名 + 附加授权域名'">
                      <input type="checkbox" v-model="form.unrestricted_domains" />
                      <span class="slider"></span>
                    </label>
                    <div class="incr-text">
                      <b>不限制域名</b>
                      <div class="field-note" style="color:var(--c-hint);font-size:11.5px">
                        开启后，归属该站的采集源可抓取<b>任意域名</b>（不再限于主域名 + 附加域名）；改完即时生效、无需重存采集源。
                      </div>
                    </div>
                  </div>
                  <div v-if="form.unrestricted_domains" class="form-hint" style="color:var(--c-warning-strong)">
                    ⚠ 不限制域名：整站递归（站点级 crawl 的 whole_site）会跟随外链爬出主站，范围与耗时都会失控；内网地址与全局域名黑名单仍然照拦。
                  </div>
                </div>
                <div class="form-group full">
                  <!-- 自动识别附件：站点级开关（默认关）。三种形态都吃它：
                       ① 正文容器里挂着一个附件链接（用 content_selector 圈定容器去找链接）；
                       ② 详情页 URL **自己**就是那份 PDF/Word（认 URL 后缀，不需要任何选择器）——
                          v0.69 起这一形态也归本开关管：「不解码乱码」恒生效，「下载落盘」要开了才有；
                       ③ 附件地址只写在 JS 里（TRS/汇岚模板的 `attachHuilanMediaArray.push({...})`，
                          DOM 是 `document.write` 现拼的）——v0.72 起引擎直接读那段数组，**整页**找，
                          不需要渲染；但它同样过 ⚠️ 那道门（选择器为空时压根不进附件链路）。
                       ⚠️ 形态①③只用 content_selector 开那道门 —— 没配正文选择器则整条链路不启动
                       （刻意不做整页兜底，否则短页面/错误页里一个文档链接就会误判）；②不受此限。
                       改它即时生效、不触发关联源重审批。 -->
                  <div class="incr-row">
                    <label class="toggle" :title="form.auto_attachment ? '已开启：自动收下正文容器里的文档附件（含地址只写在 JS 数组里的）；详情页本身就是 PDF 时也直接收原件' : '未开启：附件需在采集源里显式配 attachment_selector；详情页本身是 PDF 的也不会下载'">
                      <input type="checkbox" v-model="form.auto_attachment" />
                      <span class="slider"></span>
                    </label>
                    <div class="incr-text">
                      <b>自动识别附件</b>
                      <div class="field-note" style="color:var(--c-hint);font-size:11.5px">
                        政务站常见形态：正文容器里只挂一个 PDF/Word 链接，HTML 抽出的「正文」就是文件名。
                        开启后自动下载、抽文本并入正文，原件落盘并随导出交付；改完即时生效。
                        <b>源级自己填了「附件选择器」的以那个为准，本开关对它不生效。</b>
                        另两种形态也归本开关管：条目选择器直接选中 PDF/Word 的（详情页本身就是那份文件）
                        开启后直接收原件、正文留空，不会再把它当网页解码；附件地址**只写在页面 JS 里**的
                        （DOM 由脚本现拼，任何选择器都命中不了）也由引擎直接读那段数组收下。
                      </div>
                    </div>
                  </div>
                  <div v-if="form.auto_attachment && !(form.parse_default && form.parse_default.content_selector || '').trim()"
                       class="form-hint" style="color:var(--c-warning-strong)">
                    ⚠ 尚未配置「正文选择器」→ <b>正文容器内</b>的附件不会被识别（不生效，也不做整页兜底）。
                    地址只写在页面 JS 里的同样要配一个（它靠这道门启动，只是找的时候不受容器限制）。
                    详情页 URL 本身就是 PDF/Word 的不受此限，仍会正常收原件。
                  </div>
                  <div v-else-if="form.auto_attachment" class="form-hint">
                    附件常挂在另一个域名（对象存储 / CDN）——若附件没下载下来，把该域填进上面的<b>「附加授权域名」</b>。
                  </div>
                </div>
                <div class="form-group full">
                  <!-- 启用/停用 = 玻璃开关行（与采集源抽屉「增量模式」/详情抽屉入口链接启停同款） -->
                  <div class="incr-row">
                    <label class="toggle" :title="form.enabled ? '已启用：站点可归属新建采集源' : '已停用：新建采集源不可归属'">
                      <input type="checkbox" v-model="form.enabled" />
                      <span class="slider"></span>
                    </label>
                    <div class="incr-text">
                      <b>启用站点</b>
                      <div class="field-note" style="color:var(--c-hint);font-size:11.5px">停用后：新建采集源不可归属，已有采集源可继续执行</div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div class="form-card">
            <div class="form-card-head"><span class="num">②</span><b>业务属性</b></div>
            <div class="form-card-body">
              <div class="form-grid">
                <div class="form-group" data-req="ds-category">
                  <label class="form-label"><span>业务分类 <span class="req">*</span></span><span class="form-hint" style="font-weight:400">可用 - 分层，如 政务-政务公开</span></label>
                  <!-- 可填可选（v0.62）：文件夹视图按分类分组，写死 12 项枚举就分不出层级。
                       这里必须用 ColTypeField 而非原生 <input list>+<datalist>：datalist 只在
                       键入 / ↓ 时弹候选，**点输入框什么都不弹** → 用户点一下以为「选不到分类」。
                       同一坑该组件头注已记（三个栏目类型字段都因此换过）。 -->
                  <ColTypeField v-model="form.category" :options="catOptions" placeholder="如：政务-政务公开"
                                :class="{ 'req-invalid': missing.category }" />
                </div>
                <div class="form-group">
                  <!-- v0.62 正名：这栏是**跨业务的横向主题词**（可多个，如 反诈 / 数据要闻），
                       与「业务分类」正交 —— 不是第二个分类。旧名「标签」误导用户把分类复述一遍
                       （台账里 9 条标签全是分类的同义词，5 条逐字相同的 政务/政务公开）。
                       只改展示名与文案，落库字段仍是 tags（CSV 往返不动）。 -->
                  <label class="form-label"><span>主题词</span><span class="form-hint" style="font-weight:400">逗号分隔 · 横向主题，可多个</span></label>
                  <input class="form-input" v-model="tagsText" placeholder="如：反诈, 数据要闻, 舆情" />
                </div>
              </div>
            </div>
          </div>

          <div class="form-card">
            <div class="form-card-head">
              <span class="num">③</span><b>解析默认（正文/列表）</b>
              <span class="sens-tag" style="margin-left:8px" title="归属该站的采集源运行时按键继承；结构键跨站装配随站成规则（v0.50 起可配列表页预算/默认抓取字段/自定义字段）">站点级 · 可选</span>
            </div>
            <div class="form-card-body">
              <!-- v0.53 反向影响面提示：源侧改了不生效的那个坑，从站点侧也要看得见 ——
                   本层声明的键运行时无条件盖过归属采集源的源级同键（v0.49.1 语义倒置）。 -->
              <div v-if="linkedCount" class="lp-ovr-note">
                ⚠ 本站点有 <b>{{ linkedCount }}</b> 个关联采集源 —— 本层<b>非空</b>的解析键（正文 / 标题 / 列表选择器…）
                运行时无条件盖过它们的源级同键配置；<b>采集源那边改了也不会生效</b>，要放开请把本层对应项清空。
              </div>
              <LedgerParseEditor v-model="form.parse_default" :overrides-source="linkedCount > 0"
                                 :verify-draft="siteVerifyDraft" />
              <div class="form-hint" style="color:var(--c-hint);font-size:11.5px;margin-top:6px">
                作用：① 归属该站的采集源运行时<b>按键继承</b>——生效优先级：入口链接「独立解析覆盖」&gt; 本站此「解析默认」&gt; 采集源显式填写（采集源只对本站点与覆盖都没声明的键生效）；上方「最大抓取列表页 / 内容提取配置（默认抓取字段 · 自定义字段）」同样声明式覆盖对应键（开关未点过 = 不声明、跟随源级；勾或取消勾才落键，可「撤销本层开关声明」回到不声明）。② 跨站「栏目装配」按该站生成一条解析规则随源携带——只带结构键（正文/标题/列表），列表预算·默认抓取字段·自定义字段不装入规则快照（运行时读台账/源级）。自定义字段此层仅在源级无自写字段时补入，源级自写优先。
              </div>
            </div>
          </div>

          <div class="form-card">
            <div class="form-card-head"><span class="num">④</span><b>备注</b></div>
            <div class="form-card-body">
              <div class="form-grid">
                <div class="form-group full">
                  <label class="form-label"><span>简介</span></label>
                  <textarea class="form-textarea" rows="2" v-model="form.description" placeholder="一句话介绍该站点…"></textarea>
                </div>
                <div class="form-group full">
                  <label class="form-label"><span>站点备注</span></label>
                  <textarea class="form-textarea" rows="3" v-model="form.site_remark"
                            placeholder="运维备注：账号依赖、登录方式、更新频率等…"></textarea>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- Step2 入口链接（即建源时的「预设栏目」取材角色；保存时经 /urls 真实落库） -->
        <div v-show="step === 2">
          <div class="preset-editor">
            <div class="preset-editor-head">
              <span class="hint">维护该站点常用抓取入口，新建采集源时可作为种子 URL 快速复用（保存后生效）；「栏目类型」为可选的主题标注（跨站装配用它）</span>
              <button class="btn btn-ghost btn-sm" @click="addLink"><span v-html="app.icons.plus"></span> 新增入口链接</button>
            </div>
            <div v-if="links.length" class="preset-list">
              <div v-for="(lk, i) in links" :key="lk.key" class="preset-row">
                <span class="preset-row-idx">{{ i + 1 }}</span>
                <div class="preset-fields">
                  <div class="form-group full">
                    <!-- 字段标签/字段集与站点详情抽屉「入口链接」编辑器对齐（2026-09-08）；URL 旁徽标为只读速览（内置/自定义着色） -->
                    <label class="form-label"><span>URL <span class="req">*</span></span>
                      <span v-if="urlTplInfo(lk)" class="tag" :style="tplBadgeStyle(urlTplInfo(lk).builtin)"
                            :title="'关联模板：' + urlTplInfo(lk).name">{{ urlTplInfo(lk).builtin ? '内置' : '模板' }}·{{ urlTplInfo(lk).name }}</span>
                    </label>
                    <input class="form-input" :class="{ 'req-invalid': !!lk._err }" :data-req="'ds-seed-' + i"
                           v-model="lk.url" @input="lk._err = ''" placeholder="如 https://www.gov.cn/xxgk/tzgg（须为 http(s) 完整地址）" />
                    <div v-if="lk._err" class="field-err">{{ lk._err }}</div>
                  </div>
                  <div class="form-group">
                    <label class="form-label"><span>链接描述</span></label>
                    <input class="form-input" v-model="lk.url_desc" placeholder="如：通知公告" />
                  </div>
                  <div class="form-group">
                    <label class="form-label"><span>链接类型</span></label>
                    <select class="form-select" v-model="lk.url_type">
                      <option v-for="(label, key) in URL_TYPE_LABEL" :key="key" :value="key">{{ label }}</option>
                    </select>
                  </div>
                  <div class="form-group">
                    <label class="form-label"><span>关联模板</span>
                      <span class="form-hint" style="font-weight:400;display:inline">血缘标记，随建源下落</span>
                    </label>
                    <select class="form-select" v-model="lk.template_id">
                      <option value="">不关联</option>
                      <option v-for="t in srcStore.templates" :key="t.id" :value="t.id">{{ t.builtin ? '内置·' : '自定义·' }}{{ t.name }}</option>
                    </select>
                  </div>
                  <div class="form-group">
                    <label class="form-label"><span>备注</span></label>
                    <input class="form-input" v-model="lk.remark" maxlength="200" placeholder="如：改版后该栏目路径变化" />
                  </div>
                  <div class="form-group">
                    <label class="form-label"><span>栏目类型</span>
                      <span class="form-hint" style="font-weight:400;display:inline">可空；跨站装配据此筛选</span>
                    </label>
                    <ColTypeField v-model="lk.col_type" :options="colTypeOptions" placeholder="如：经济（可留空）" />
                  </div>
                  <div class="form-group">
                    <label class="form-label"><span>渲染方式</span>
                      <span class="form-hint" style="font-weight:400;display:inline">覆盖站点风控；仅本链接</span>
                    </label>
                    <!-- v0.88 入口链接级渲染覆盖 —— 与采集源详情抽屉 UrlLinkEditor 的 renderMode **同口径**：
                         「继承站点默认」= 不写该键；「关闭渲染」= render:''（**显式关闭**，⛔ 不是同一个东西）。
                         两处编辑面改一处必须同改另一处（见 LedgerParseEditor 抬头的漂移警告）。 -->
                    <select class="form-select" :value="renderModeOf(lk)" @change="setRenderMode(lk, $event.target.value)"
                            title="该入口链接的渲染方式：继承站点默认 / 关闭 / 全部页面（列表+详情）/ 仅列表页">
                      <option value="">继承站点默认</option>
                      <option value="off">关闭渲染（静态抓取）</option>
                      <option value="all">全部页面（列表 + 详情）</option>
                      <option value="list_only">仅列表页</option>
                    </select>
                  </div>
                  <div class="form-group">
                    <label class="chk-row"><input type="checkbox" v-model="lk.enabled" /> 启用</label>
                  </div>
                  <!-- v0.49.1 入口链接级解析覆盖（同详情抽屉编辑面；行对象带 parse_override，保存经 syncUrls 落库） -->
                  <div class="full">
                    <ParseOverrideField v-model="lk.parse_override" :seed="lk.url || ''"
                                        :verify-draft="entryVerifyDraft(lk)" />
                  </div>
                </div>
                <button class="btn btn-ghost btn-icon hover-red" title="删除入口链接" aria-label="删除入口链接" @click="removeLink(i)"><span v-html="app.icons.trash"></span></button>
              </div>
            </div>
            <div v-else class="preset-empty">
              <div class="icon" v-html="app.icons.link"></div>
              <p>暂无入口链接</p>
              <p class="muted">点击「新增入口链接」逐条补充，或跳过此步直接保存</p>
            </div>
          </div>
        </div>
      </div>

      <div class="drawer-foot">
        <!-- 抽屉内行内放弃确认（取代居中弹窗）：脏数据保护仍在，确认前不落盘；点「继续编辑」恢复 -->
        <template v-if="discardAsk">
          <span class="muted" style="font-size:11.5px">有未保存的改动，放弃将丢失已填写内容，确认放弃本次编辑？</span>
          <div class="drawer-foot-ops">
            <button class="btn" :disabled="saving" @click="discardAsk = false">继续编辑</button>
            <button class="btn btn-danger" :disabled="saving" @click="emit('close')">放弃更改</button>
          </div>
        </template>
        <template v-else>
          <div class="drawer-foot-nav">
            <span class="muted" style="font-size:11.5px">第 {{ step }} 步 / 共 2 步 · {{ step === 1 ? '填写站点基础信息' : '维护入口链接（可选）' }}</span>
          </div>
          <div class="drawer-foot-ops">
            <button class="btn" :disabled="saving" @click="close">取消</button>
            <button v-if="step === 2" class="btn" :disabled="saving" @click="prev">上一步</button>
            <button class="btn btn-primary" :disabled="saving" @click="next">
              <span v-if="saving" class="spinner"></span>{{ step === 2 ? (isEdit ? '保存' : '创建') : '下一步' }}
            </button>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, nextTick, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useDataSourceStore, CATEGORIES, URL_TYPE_LABEL } from '../stores/dataSources.js'
import { useSourceStore } from '../stores/sources.js'
import ColTypeField from './ColTypeField.vue'  // 栏目类型自绘可编辑下拉（替换原生 datalist：可重开换选 + 已选词不入列）
import ParseOverrideField from './ParseOverrideField.vue'  // v0.49.1 入口链接级解析覆盖（台账 Step2 / 详情抽屉共用）
import LedgerParseEditor from './LedgerParseEditor.vue'  // v0.50 台账层解析编辑器（卡③ 与 入口覆盖 共用内芯，含 max_pages/include/fields）
import { lpBlank, lpFill, lpClean, lpSaveIssues } from '../utils/parseProfile.js'  // v0.50 编辑形态↔规范形态转换（替换本地 pdBlank/poBlank/poFill 三镜像）
import { revealFieldError, blinkEl } from '../utils/fieldError.js'  // 就地错误：后端域名守卫(重复/形状/内网/黑名单) → 切步定位红闪（无 toast）
import { buildVerifyDraft, pickSiteSample } from '../utils/selectorVerify.js'  // 「验一下」草稿组装（与本文件同层的抽屉共用同一套判断）

const props = defineProps({
  ds: { type: Object, default: null },
  // 新建时的业务分类预填（= 从哪个文件夹点进来的；根级为空串）。编辑态忽略它。
  defaultCategory: { type: String, default: '' },
})
const emit = defineEmits(['close', 'saved'])
const app = useAppStore()
const dsStore = useDataSourceStore()
const srcStore = useSourceStore()  // v0.35 血缘徽标读模板目录

const isEdit = computed(() => !!(props.ds && props.ds.id))
const linkedCount = computed(() => (props.ds && props.ds.linked_source_count) || 0)

/* 业务分类建议项（v0.62）：12 项枚举只能当「常用值」使，真正可用的是 `枚举-自由二级`
   —— 文件夹视图靠 `-` 分层（政务-政务公开）。建议 = 枚举 ∪ 台账里已经在用的值，
   枚举打头，其余按中文序。只做建议不拦输入；一级段的合法性由后端 _check_category 把关。 */
const catOptions = computed(() => {
  const seen = new Set(CATEGORIES)
  const extra = []
  for (const d of dsStore.dataSources) {
    const c = String(d.category || '').trim()
    if (c && !seen.has(c)) { seen.add(c); extra.push(c) }
  }
  extra.sort((a, b) => a.localeCompare(b, 'zh'))
  return [...CATEGORIES, ...extra]
})
/* v0.50：台账层解析键模型（parse_default / urls[].parse_override）集中到 utils/parseProfile.js ——
   编辑形态 lpBlank/lpFill ↔ 规范形态 lpClean，键面与后端 _normalize_site_parse 白名单对齐
   （6 结构文本 + html_under_json + max_pages/include_title/include_content 声明式 + fields）。
   生效优先级：入口覆盖 &gt; 本站 parse_default &gt; 源级（台账两层都没声明的键才保留源值；fields 源级自写优先）。
   注意：lpBlank/lpFill 为 import 的函数——blank()/reset() 在组件初始化即调用，须保证模块顶部已 import（勿搬进本块）。 */
const form = ref(blank())
const tagsText = ref('')
const extraText = ref('')      // 附加授权域名（每行一个 ↔ form.extra_domains 数组双向同步）
const links = ref([])          // 预设栏目（入口链接）：{ key, id?, url, url_desc, url_type, enabled, parse_override }
const step = ref(1)
const saving = ref(false)      // A5 防双击：保存中禁用提交按钮
const dirty = ref(false)
const discardAsk = ref(false)  // 抽屉内行内「放弃确认」：脏数据下点关闭 → 先升此态，脚注变确认条；须点「放弃更改」才关闭
const hydrated = ref(false)    // 首次回填完成前不判定 dirty（避免打开即弹「放弃编辑」）
const missing = ref({ name: false, domain: false, category: false })  // 必填红框：与采集源表单同款（无 toast）
const guard = reactive({ domain: '', extra: '' })                     // 后端守卫就地错误：主域名/附加授权域名（文案真值驱动红框+闪烁）
let linkSeq = 0

/* 新建站点的空表单。业务分类预填规则（v0.62）：从文件夹里点「新建站点」→ 预填该文件夹名
   （用户多半就是想往这个夹子里放）；从根级点 → **留空**，逼用户自己挑一个，而不是闭眼吃默认值。
   留空的代价是「下一步」会被必填闸拦一次 —— 这是有意的（默认「其他」才是真坑）。 */
function blank() {
  return { name: '', domain: '', category: props.defaultCategory || '',
           tags: [], extra_domains: [], unrestricted_domains: false,
           auto_attachment: false,
           description: '', site_remark: '', enabled: true,
           parse_default: lpBlank() }
}

function reset() {
  const d = props.ds
  if (d && d.id) {
    form.value = {
      name: d.name || '', domain: d.domain || '', category: d.category || '其他',
      tags: (d.tags || []).slice(), extra_domains: (d.extra_domains || []).slice(),
      unrestricted_domains: !!d.unrestricted_domains,
      auto_attachment: !!d.auto_attachment,
      description: d.description || '',
      site_remark: d.site_remark || '', enabled: !!d.enabled,
      parse_default: lpFill(d.parse_default),
    }
    tagsText.value = form.value.tags.join(', ')
    extraText.value = form.value.extra_domains.join('\n')
    links.value = (d.urls || []).map(u => ({
      key: 'lk_' + (++linkSeq), id: u.id, url: u.url || '', url_desc: u.url_desc || '',
      url_type: u.url_type || 'list', enabled: u.enabled !== false,
      template_id: (u.template_id || '').trim(), remark: (u.remark || '').trim(),  // v0.35 双键回填防抹除
      col_type: (u.col_type || '').trim(),  // v0.47 栏目类型回填防抹除
      parse_override: lpFill(u.parse_override),  // v0.49.1 解析覆盖回填（无 → 空白形态=不覆盖）
      /* v0.88 渲染覆盖回填：原样带上（含 render:''），⛔ 不能归一成空对象 —— 那会把「显式关闭」抹成「继承」 */
      fetch_override: (u.fetch_override && typeof u.fetch_override === 'object') ? { ...u.fetch_override } : {},
      _err: '',  // 行内就地错误（非空 → 该行 URL 红框 + 就地文案）
    }))
  } else {
    form.value = blank()
    tagsText.value = ''
    extraText.value = ''
    links.value = []
  }
  missing.value = { name: false, domain: false, category: false }
  step.value = 1
}
watch(() => props.ds, () => {
  reset()
  nextTick(() => { hydrated.value = true })
}, { immediate: true })

/* 主题词输入「逗号分隔」↔ 数组双向同步（落库字段仍叫 tags） */
watch(tagsText, v => {
  form.value.tags = v.split(/[,，]/).map(s => s.trim()).filter(Boolean)
})

/* 附加授权域名「每行一个」↔ 数组双向同步（归一化去重/剔主域交后端做，前端只分拆去空） */
watch(extraText, v => {
  form.value.extra_domains = (v || '').split(/\n+/).map(s => s.trim()).filter(Boolean)
})

/* 表单/链接任一变化即标记未保存（回填期除外） */
watch([form, links], () => { if (hydrated.value) dirty.value = true }, { deep: true })

function addLink() {
  links.value.push({ key: 'lk_' + (++linkSeq), id: '', url: '', url_desc: '', url_type: 'list', enabled: true, template_id: '', remark: '', col_type: '', parse_override: lpBlank(), fetch_override: {}, _err: '' })
}

/* v0.88 入口链接级渲染覆盖（与采集源详情抽屉 UrlLinkEditor.renderMode 同口径）。
   三种有效形态：继承（不写键）/ 关（render:''）/ 开（playwright + render_scope）。
   🔴 判据是**键存不存在**（'render' in f），不是真值 —— 否则「关闭」会被当成「继承」存不进去。 */
function renderModeOf(lk) {
  const f = lk && lk.fetch_override
  if (!f || typeof f !== 'object' || !('render' in f)) return ''
  if (!f.render) return 'off'
  return f.render_scope === 'list_only' ? 'list_only' : 'all'
}
function setRenderMode(lk, v) {
  if (!v) lk.fetch_override = {}
  else if (v === 'off') lk.fetch_override = { render: '' }
  else lk.fetch_override = { render: 'playwright', render_scope: v }
}
function removeLink(i) { links.value.splice(i, 1) }

/* ── 选择器「验一下」（匹配级，v0.1xx）────────────────────────────────────────────
   台账层编辑器（站点「解析默认」/ 入口链接「独立解析覆盖」）本身只有一个 parse 片段，而
   `/crawl/verify-selectors` 要完整源形状（type/seeds/…）。站点层是唯一知道「拿哪条入口链接当
   样本页」的一层 ⇒ 草稿在这里组装，规则（类型映射 / 无样本即 null / api 不给按钮）收在
   utils/selectorVerify.js::buildVerifyDraft，与抽屉那份共用同一套判断。 */
const _verifyCtx = () => ({
  name: form.value.name,
  domain: form.value.domain,
  extraDomains: form.value.extra_domains,
  unrestrictedDomains: form.value.unrestricted_domains,
})

/* 站点「解析默认」：样本页 = pickSiteSample 选出的那条启用入口 */
const siteVerifyDraft = () =>
  buildVerifyDraft({ ..._verifyCtx(), entry: pickSiteSample(links.value), parse: form.value.parse_default })

/* 入口链接「独立解析覆盖」：样本页 = 这一条链接自己 */
const entryVerifyDraft = lk => () =>
  buildVerifyDraft({ ..._verifyCtx(), entry: lk, parse: lk.parse_override })

/* v0.47+ 栏目类型（col_type）建议：后端词表 dsStore.colTypeVocab + 本预设已标值
   （词表未载入 / 词条被删时，编辑存量行仍能选中原值）——ColTypeField 自绘下拉仅建议，可自填新值 */
const colTypeOptions = computed(() => {
  const s = new Set(dsStore.colTypeVocab)
  for (const lk of links.value) { const c = (lk.col_type || '').trim(); if (c) s.add(c) }
  return [...s]
})

/* v0.35 只读血缘徽标：查模板目录（缺失时后端下拉也有同名兜底）；目录加载完成后响应式自动补显 */
function urlTplInfo(u) { return (u && u.template_id) ? srcStore.templateInfo(u.template_id) : null }
function tplBadgeStyle(builtin) {
  return builtin
    ? { marginLeft: '8px', background: 'var(--c-accent-soft)', color: 'var(--c-accent)', borderColor: 'transparent' }
    : { marginLeft: '8px', background: 'var(--c-success-light)', color: 'var(--c-success)', borderColor: 'transparent' }
}
onMounted(() => { if (!srcStore.templates.length) srcStore.loadTemplates() })

function validateStep1() {
  missing.value.name = !form.value.name.trim()
  missing.value.domain = !form.value.domain.trim()
  missing.value.category = !form.value.category
  const order = [['name', 'ds-name'], ['domain', 'ds-domain'], ['category', 'ds-category']]
  const hit = order.find(([k]) => missing.value[k])
  if (!hit) return true
  focusReq(hit[1])
  return false
}
/* 入口链接行级校验（URL 必填且须为 http(s) 完整地址，与后端 /urls 校验同口径，防「站点已存、链接没生效」半成功）。
   逐行写就地文案（红框由 lk._err 真值驱动），标完聚焦首行并闪烁；全合法才放行。 */
function validateSeedRows() {
  let firstBad = -1
  links.value.forEach((lk, i) => {
    const u = (lk.url || '').trim()
    let msg = ''
    if (!u) msg = '请填写入口链接 URL'
    else if (!/^https?:\/\//i.test(u)) msg = '入口链接必须为 http(s) 完整地址，如 https://www.gov.cn/xxgk/tzgg'
    lk._err = msg
    if (msg && firstBad < 0) firstBad = i
  })
  if (firstBad < 0) return true
  focusReq('ds-seed-' + firstBad)
  const el = document.querySelector(`[data-req="ds-seed-${firstBad}"]`)
  if (el) blinkEl(el)
  return false
}
function focusReq(dataReq) {
  const el = document.querySelector(`[data-req="${dataReq}"]`)
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
}
/* 后端守卫错误 → 就地：主域名/附加域名都在 step1 基础信息，先切回 step1 再定位红闪（v-show 切步后需 nextTick） */
function revealGuard(kind, message, sel) {
  const changedStep = step.value !== 1
  if (changedStep) step.value = 1
  const fire = () => revealFieldError(guard, kind, message, sel)
  if (changedStep) nextTick(fire)
  else fire()
}
function guardMainDomain(message) { revealGuard('domain', message, '[data-req="ds-domain-ctl"]') }
function guardExtraDomains(message) { revealGuard('extra', message, '[data-req="extra-domains-ctl"]') }
/* 填上即消除对应高亮（与采集源表单 missing 清除同款） */
watch(() => form.value.name, v => { if (v.trim()) missing.value.name = false })
watch(() => form.value.domain, v => { if (v.trim()) missing.value.domain = false })
watch(() => form.value.category, v => { if (v) missing.value.category = false })

function goStep(n) {
  if (discardAsk.value) return  // 放弃确认条升起时锁定步骤切换（继续编辑/确认态收起后才可切）
  if (n === 2 && step.value === 1 && !validateStep1()) return
  step.value = n
}
function prev() { if (step.value > 1) step.value-- }
function next() {
  if (step.value === 1) { if (validateStep1()) step.value = 2 }
  else submit()
}

/* 放弃编辑 = 抽屉内行内确认（取代居中弹窗，脏数据保护仍在）：
   脏数据时点 取消/×/Esc/遮罩 → 升起确认条；确认态下再触发关闭动作（Esc/遮罩/×）
   视为「收起确认、继续编辑」，必须点脚注「放弃更改」才真正关闭。 */
function close() {
  if (discardAsk.value) { discardAsk.value = false; return }
  if (dirty.value) { discardAsk.value = true; return }
  emit('close')
}

/* v0.50.1 解析结构自检：台账两层（站点解析默认 / 入口链接独立解析）在提交前统一过 lpSaveIssues——
   html 片段模式缺 data_path/selector 这种配置，后端归一照收、要到合规检查才报「未返回可用条目」；
   自定义字段用系统保留名 / 重名则**静默丢弃**（配了却不落库）。都在保存处拦下并说清哪条
   （就地红字提示见 LedgerParseEditor）。返回首条问题文案，通过返回 ''。 */
function parseIssues() {
  const pd = lpSaveIssues(form.value.parse_default)
  if (pd.length) return `站点解析默认：${pd[0]}`
  for (const lk of links.value) {
    const it = lpSaveIssues(lk.parse_override)
    if (it.length) return `入口链接 ${lk.url || '（未填）'}：${it[0]}`
  }
  return ''
}

async function submit() {
  if (!validateStep1()) return
  if (!validateSeedRows()) return
  const bad = parseIssues()
  if (bad) { app.t(bad, 'warning'); return }
  saving.value = true
  try {
    const payload = { ...form.value }
    payload.parse_default = lpClean(form.value.parse_default)  // v0.50 编辑形态 → 规范形态（剔空/类型化；后端 _normalize_site_parse 同口径兜底）
    const existing = isEdit.value ? (props.ds.urls || []) : []
    const saved = await dsStore.saveDataSource(payload, isEdit.value ? props.ds.id : '')
    const id = saved && saved.id ? saved.id : props.ds.id
    const failures = await dsStore.syncUrls(id, links.value, existing)
    if (failures.length) {
      app.t(`站点已保存，${failures.length} 条入口链接未生效（${failures[0].reason}）`, 'warning')
    }
    emit('saved')
  } catch (e) {
    /* 主域名/附加授权域名守卫错误（后端 400：重复/被引用/形状/内网/黑名单）→ 切回基础信息就地红闪，不弹 toast */
    const m = String((e && e.message) || '')
    if (/^(主域名|数据源主域名)|不能修改主域名/.test(m)) { guardMainDomain(m); return }
    if (/^附加授权域名/.test(m)) { guardExtraDomains(m); return }
    app.t(m || '保存失败', 'error')
  }
  finally { saving.value = false }
}
</script>
