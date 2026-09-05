<template>
  <div class="drawer-mask" v-escape="close" @click.self="close">
    <aside class="drawer ds-drawer right" role="dialog" aria-modal="true" :aria-label="ds ? ds.name : '站点详情'">
      <div class="drawer-head">
        <div class="drawer-head-l">
          <b>{{ ds ? ds.name : '站点' }}</b>
          <span v-if="ds" class="tag pill-ds" :class="ds.enabled ? 'on' : 'off'">{{ ds.enabled ? '已启用' : '已停用' }}</span>
        </div>
        <button class="btn btn-ghost btn-icon" @click="close" title="关闭" aria-label="关闭"><span v-html="app.icons.close"></span></button>
      </div>

      <div style="padding:10px 18px 0">
        <div class="tabs">
          <button class="tab" :class="{ active: tab === 'info' }" @click="tab = 'info'">基础信息</button>
          <button class="tab" :class="{ active: tab === 'urls' }" @click="tab = 'urls'">
            入口链接 <span class="count">{{ ds ? ds.url_count : urls.length }}</span>
          </button>
          <button class="tab" :class="{ active: tab === 'sources' }" @click="tab = 'sources'">
            关联采集源 <span class="count">{{ ds ? ds.linked_source_count : linked.length }}</span>
          </button>
        </div>
      </div>

      <div class="drawer-body">
        <!-- ── Tab1 基础信息 ── -->
        <template v-if="tab === 'info'">
          <div v-if="!ds">
            <!-- G2.5 加载失败 → 错误态 + 重试（不再死挂「加载中…」） -->
            <div v-if="loadError" class="empty-state" style="padding:30px 0">
              <div class="icon" v-html="app.icons.alert"></div>
              <h3>台账加载失败</h3>
              <p>{{ loadError }}</p>
              <button class="btn btn-ghost btn-sm" @click="load"><span v-html="app.icons.refresh"></span> 重试</button>
            </div>
            <div v-else class="empty-state" style="padding:30px 0">加载中…</div>
          </div>
          <template v-else>
            <div class="drawer-sec">台账</div>
            <div class="kv"><span class="kv-k">名称</span><span class="kv-v"><b>{{ ds.name }}</b></span></div>
            <div class="kv"><span class="kv-k">主域名</span><span class="kv-v mono">{{ ds.domain }}</span></div>
            <div class="kv"><span class="kv-k">附加授权域名</span>
              <span class="kv-v">
                <span v-if="(ds.extra_domains || []).length" class="ds-tags">
                  <span v-for="d in ds.extra_domains" :key="d" class="tag ds-tag">{{ d }}</span>
                </span>
                <span v-else>—</span>
              </span>
            </div>
            <div class="kv"><span class="kv-k">业务分类</span><span class="kv-v">{{ ds.category || '其他' }}</span></div>
            <div class="kv"><span class="kv-k">标签</span>
              <span class="kv-v">
                <span v-if="ds.tags && ds.tags.length" class="ds-tags">
                  <span v-for="t in ds.tags" :key="t" class="tag ds-tag">{{ t }}</span>
                </span>
                <span v-else>—</span>
              </span>
            </div>
            <div class="kv"><span class="kv-k">启用状态</span><span class="kv-v">{{ ds.enabled ? '已启用' : '已停用' }}</span></div>

            <!-- B轮 站点级访问风控（access 块 = 已归属采集源的全站传输唯一权威，含反爬暂停态） -->
            <div class="drawer-sec">访问风控 <span class="muted" style="text-transform:none;letter-spacing:0;font-weight:400;font-size:10.5px">· 已归属采集源的传输权威</span></div>
            <!-- 站点级反爬暂停横幅：health.paused 且未到期 → 显示；到期即隐（服务端惰性恢复同口径） -->
            <div v-if="sitePaused" class="ds-access-pause">
              <span v-html="app.icons.alert"></span>
              <div class="ds-access-pause-tx">
                <b>本站点已因反爬自动暂停</b>（{{ sitePauseReason }}，连续 {{ sitePauseConsecutive }} 次）——其下全部已归属采集源暂停抓取，冷却至 {{ sitePauseUntil }} 自动恢复。
              </div>
              <button v-if="dsStore.isSuper" class="btn btn-ghost btn-sm" style="flex-shrink:0" :disabled="busyResumeSite"
                      title="清站点级反爬暂停、冷却期立即解除（超管）" @click="resumeSiteNow">
                <span v-if="busyResumeSite" class="spinner"></span><span v-else v-html="app.icons.play"></span> 恢复抓取
              </button>
            </div>
            <div v-if="dsStore.canWrite" class="ds-access-form">
              <div class="form-grid ds-access-grid">
                <div class="form-group">
                  <label class="form-label">限速 rate/min</label>
                  <input class="form-input" type="number" min="0" v-model.number="accessForm.rate_per_min" />
                </div>
                <div class="form-group">
                  <label class="form-label">超时（秒）</label>
                  <input class="form-input" type="number" min="1" v-model.number="accessForm.timeout" />
                </div>
                <div class="form-group">
                  <label class="form-label">重试次数</label>
                  <input class="form-input" type="number" min="0" v-model.number="accessForm.retry" />
                </div>
                <div class="form-group">
                  <label class="form-label">User-Agent</label>
                  <input class="form-input" v-model="accessForm.user_agent" placeholder="OctoEverDataBot/1.0" />
                </div>
                <div class="form-group">
                  <label class="form-label">JS 渲染</label>
                  <input class="form-input" v-model="accessForm.render" placeholder="playwright（留空=不渲染）" />
                </div>
                <div class="form-group">
                  <label class="form-label">代理地址</label>
                  <input class="form-input" v-model="accessForm.proxy" placeholder="留空=保持不变（已配置代理已隐藏）" />
                </div>
                <div class="form-group full">
                  <label class="form-label">代理池（每行一个）</label>
                  <textarea class="form-textarea" rows="1" v-model="accessForm.proxies" placeholder="留空=保持不变（已配置代理池已隐藏）"></textarea>
                </div>
              </div>
              <div class="ds-access-ops">
                <span class="hint" style="font-size:11px">此档应用于该站点全部已归属采集源的抓取；会话凭据仍留在各采集源。</span>
                <div class="spacer"></div>
                <button class="btn btn-ghost btn-sm" :disabled="accessSaving" @click="resetAccessForm">还原</button>
                <button class="btn btn-primary btn-sm" :disabled="accessSaving" @click="saveAccess">
                  <span v-if="accessSaving" class="spinner"></span>保存访问风控
                </button>
              </div>
            </div>
            <div v-else class="ds-access-read">
              <div class="kv"><span class="kv-k">限速</span><span class="kv-v mono-num">{{ accessVal('rate_per_min') }} /分</span></div>
              <div class="kv"><span class="kv-k">超时</span><span class="kv-v">{{ accessVal('timeout') }} 秒 · 重试 {{ accessVal('retry') }} 次</span></div>
              <div class="kv"><span class="kv-k">User-Agent</span><span class="kv-v mono">{{ accessVal('user_agent') }}</span></div>
              <div class="kv"><span class="kv-k">JS 渲染</span><span class="kv-v">{{ accessVal('render') || '关闭' }}</span></div>
              <div class="kv"><span class="kv-k">代理</span><span class="kv-v muted">已配置值脱敏隐藏（编辑站点档案可改）</span></div>
              <div class="kv"><span class="kv-k">上次修改</span><span class="kv-v">{{ accessLastTouch }}</span></div>
            </div>
            <div v-if="!((ds.linked_source_count) || 0)" class="ds-access-note">
              <span v-html="app.icons.lock"></span> 尚无关联采集源 —— 本站访问风控暂不生效；采集源「归属站点」并审批通过后即按此档抓取。
            </div>
            <div class="drawer-sec">备注</div>
            <div class="kv"><span class="kv-k">简介</span><span class="kv-v">{{ ds.description || '—' }}</span></div>
            <div class="kv"><span class="kv-k">站点备注</span><span class="kv-v">{{ ds.site_remark || '—' }}</span></div>
            <div class="drawer-sec">审计</div>
            <div class="kv"><span class="kv-k">创建人</span><span class="kv-v">{{ ds.created_by || '—' }}</span></div>
            <div class="kv"><span class="kv-k">创建时间</span><span class="kv-v">{{ fmt(ds.created_at) }}</span></div>
            <div class="kv"><span class="kv-k">最近更新</span><span class="kv-v">{{ fmt(ds.updated_at) }}</span></div>
          </template>
        </template>

        <!-- ── Tab2 入口链接 ── -->
        <template v-else-if="tab === 'urls'">
          <div class="drawer-ops">
            <span class="hint">共 {{ urls.length }} 条入口链接</span>
            <div class="spacer"></div>
            <button class="btn btn-ghost btn-sm" :disabled="exportBusy || !urls.length" title="导出为 CSV 备份文件（可到本站/他站「导入」还原）" @click="exportUrls">
              <span v-if="exportBusy" class="spinner"></span><span v-else v-html="app.icons.exportFile"></span> 导出
            </button>
            <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" title="从 CSV 文件或文本导入（支持导出的 CSV 全字段还原）" @click="openImport">
              <span v-html="app.icons.importFile"></span> 导入
            </button>
            <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" title="添加链接" @click="openAddUrl">
              <span v-html="app.icons.plus"></span> 添加
            </button>
          </div>
          <div v-if="!urls.length" class="empty-state" style="padding:26px 0">
            <div class="icon" v-html="app.icons.link"></div>
            <h3>暂无入口链接</h3>
            <p>点「添加」逐条补，或「导入」从导出的 CSV / 文本批量还原；入口链接可作为采集源种子的候选。</p>
          </div>
          <div v-else class="ds-url-list">
            <div v-for="u in urls" :key="u.id" class="ds-url-item">
              <div class="ds-url-head">
                <label class="toggle mini" :class="{ disabled: !dsStore.canWrite }" :title="dsStore.canWrite ? (u.enabled ? '停用' : '启用') : ''">
                  <input type="checkbox" :checked="u.enabled" :disabled="!dsStore.canWrite" @change="dsStore.toggleUrl(ds.id, u)" />
                  <span class="slider"></span>
                </label>
                <span class="mono u-url" :title="u.url">{{ u.url }}</span>
                <span class="muted u-time" v-if="u.created_at" :title="'创建于 ' + fmt(u.created_at)">创建于 {{ fmt(u.created_at) }}</span>
                <span class="tag u-type">{{ URL_TYPE_LABEL[u.url_type] || u.url_type }}</span>
              </div>
              <div class="ds-url-sub">
                <span class="muted" v-if="u.url_desc">{{ u.url_desc }}</span>
                <span class="muted" v-else>—</span>
                <div class="spacer"></div>
                <button v-if="dsStore.canWrite" class="icon-btn" title="编辑" aria-label="编辑" @click="editUrl(u)"><span v-html="app.icons.edit"></span></button>
                <button v-if="dsStore.canWrite" class="icon-btn hover-red" :class="{ 'arm-on': armed === u.id }" :title="armed === u.id ? '再次点击确认删除' : '删除'" aria-label="删除" :disabled="busyUrlDel.has(u.id)" @click="removeUrl(u)"><span v-if="busyUrlDel.has(u.id)" class="spinner"></span><span v-else-if="armed === u.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash"></span></button>
              </div>
              <!-- v0.35 模板血缘 + 备注行（独立于描述，避免挤占操作位；两者皆无则不占行） -->
              <div v-if="urlTplInfo(u) || (u.remark || '').trim()" class="ds-url-sub" style="margin-top:2px">
                <span v-if="urlTplInfo(u)" class="tag" :style="tplBadgeStyle(urlTplInfo(u).builtin)" :title="'关联模板：' + urlTplInfo(u).name">{{ urlTplInfo(u).builtin ? '内置' : '模板' }}·{{ urlTplInfo(u).name }}</span>
                <span v-if="(u.remark || '').trim()" class="muted" style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="u.remark">{{ u.remark }}</span>
              </div>
            </div>
          </div>
        </template>

        <!-- ── Tab3 关联采集源 ── -->
        <template v-else>
          <div class="drawer-ops"><span class="hint">共 {{ linked.length }} 个采集源归属该站点</span></div>
          <!-- G2.5 关联源加载失败 → 错误态 + 重试（不显示「暂无关联」假空态） -->
          <div v-if="linkedError" class="empty-state" style="padding:26px 0">
            <div class="icon" v-html="app.icons.alert"></div>
            <h3>关联采集源加载失败</h3>
            <p>{{ linkedError }}</p>
            <button class="btn btn-ghost btn-sm" @click="load"><span v-html="app.icons.refresh"></span> 重试</button>
          </div>
          <div v-else-if="!linked.length" class="empty-state" style="padding:26px 0">
            <div class="icon" v-html="app.icons.database"></div>
            <h3>暂无关联采集源</h3>
            <p>新建/编辑采集源时选择「归属站点」即可建立关联。</p>
          </div>
          <div v-else class="ds-src-list">
            <div v-for="s in linked" :key="s.id" class="ds-src-item">
              <div class="ds-src-head">
                <b class="nm" :title="s.name">{{ s.name }}</b>
                <span class="tag status-pill" :style="statusPill(s.status)">{{ STATUS_LABEL[s.status] }}</span>
              </div>
              <div class="ds-src-sub">
                <span class="muted">{{ TYPE_LABEL[s.type] || s.type }}</span>
                <span class="muted">{{ s.enabled ? '已启用' : '已停用' }}</span>
                <span class="muted" :title="lastRunTip(s)">最近抓取 {{ lastRunTime(s) }}</span>
                <div class="spacer"></div>
                <button class="btn btn-ghost btn-sm" title="编辑采集源" @click="editSource(s)"><span v-html="app.icons.edit"></span> 编辑</button>
              </div>
              <!-- B轮 关联源只读提示：传输配置继承自本站点访问风控（无归属源才自持源级 fetch 传输） -->
              <div class="ds-src-inherit" title="该采集源的限速/超时/代理等传输配置继承自本站点「访问风控」；会话凭据仍留在采集源内">
                <span v-html="app.icons.link"></span> 传输配置继承自本站点访问风控
              </div>
            </div>
          </div>
        </template>
      </div>

      <div class="drawer-foot">
        <span class="muted" style="font-size:11.5px" v-if="ds">创建于 {{ fmt(ds.created_at) }}</span>
        <div class="drawer-foot-ops">
          <button v-if="dsStore.canWrite" class="btn btn-primary btn-sm" @click="editDs"><span v-html="app.icons.edit"></span> 编辑台账</button>
        </div>
      </div>
    </aside>

    <!-- 嵌套：添加 / 编辑入口链接（v-escape 须传函数：指令值在渲染期即求值，写成赋值会刚打开就自关） -->
    <div v-if="urlModal" class="modal-overlay" v-escape="closeUrlModal" @click.self="closeUrlModal" style="z-index:95">
      <div class="modal-box" style="width:min(480px,92vw)" role="dialog" aria-modal="true" :aria-label="urlModal.id ? '编辑入口链接' : '添加入口链接'">
        <div class="modal-header">
          <span class="modal-title">{{ urlModal.id ? '编辑入口链接' : '添加入口链接' }}</span>
          <div class="spacer"></div>
          <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="urlModal = false"><span v-html="app.icons.close"></span></button>
        </div>
        <div class="modal-body">
          <div class="form-grid">
            <div class="form-group full">
              <label class="form-label"><span>URL <span class="req">*</span></span></label>
              <input class="form-input mono" :class="{ 'req-invalid': urlMissing }" data-req="ds-url" v-model="urlForm.url" placeholder="https://…" />
            </div>
            <div class="form-group">
              <label class="form-label"><span>链接描述</span></label>
              <input class="form-input" v-model="urlForm.url_desc" placeholder="如：新闻列表页" />
            </div>
            <div class="form-group">
              <label class="form-label"><span>链接类型</span></label>
              <select class="form-select" v-model="urlForm.url_type">
                <option v-for="(l, k) in URL_TYPE_LABEL" :key="k" :value="k">{{ l }}</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label"><span>关联模板</span>
                <span class="form-hint" style="font-weight:400;display:inline">血缘标记，随建源下落</span>
              </label>
              <select class="form-select" v-model="urlForm.template_id">
                <option value="">不关联</option>
                <option v-for="t in srcStore.templates" :key="t.id" :value="t.id">{{ t.builtin ? '内置·' : '自定义·' }}{{ t.name }}</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label"><span>备注</span></label>
              <input class="form-input" v-model="urlForm.remark" maxlength="200" placeholder="如：改版后该栏目路径变化" />
            </div>
            <div class="form-group full">
              <label class="chk-row"><input type="checkbox" v-model="urlForm.enabled" /> 启用</label>
            </div>
          </div>
        </div>
        <div class="modal-footer">
          <button class="btn" :disabled="urlBusy" @click="urlModal = false">取消</button>
          <button class="btn btn-primary" :disabled="urlBusy" @click="saveUrl">
            <span v-if="urlBusy" class="spinner"></span>保存
          </button>
        </div>
      </div>
    </div>

    <!-- 嵌套：导入入口链接（v-escape 须传函数，同上方注释） -->
    <div v-if="importOpen" class="modal-overlay" v-escape="closeImportOverlay" @click.self="closeImportOverlay" style="z-index:95">
      <div class="modal-box" style="width:min(620px,92vw)" role="dialog" aria-modal="true" aria-label="导入入口链接">
        <div class="modal-header">
          <span class="modal-title">导入入口链接</span>
          <span class="muted" style="font-size:11.5px;margin-left:8px">空行 / # 注释行跳过</span>
          <div class="spacer"></div>
          <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="importOpen = false"><span v-html="app.icons.close"></span></button>
        </div>
        <div class="modal-body">
          <!-- 两种导入方式显式二选一（可随时切换；内容都汇到下方编辑区） -->
          <div class="import-modes">
            <button type="button" class="import-mode" :class="{ on: imode === 'file' }" :aria-pressed="imode === 'file'" @click="imode = 'file'">
              <span class="import-mode-ic" v-html="app.icons.importFile"></span>
              <span class="import-mode-tx">
                <b>从文件导入</b>
                <small>选「导出」生成的 CSV 备份，按表头全字段还原（类型 / 启用 / 备注 / 模板）</small>
              </span>
              <span v-if="imode === 'file'" class="import-mode-check" v-html="app.icons.check"></span>
            </button>
            <button type="button" class="import-mode" :class="{ on: imode === 'text' }" :aria-pressed="imode === 'text'" @click="imode = 'text'">
              <span class="import-mode-ic" v-html="app.icons.text"></span>
              <span class="import-mode-tx">
                <b>粘贴文本快速添加</b>
                <small>每行一个 URL（, 后可带描述）；类型默认「列表」、默认启用</small>
              </span>
              <span v-if="imode === 'text'" class="import-mode-check" v-html="app.icons.check"></span>
            </button>
          </div>

          <!-- 文件模式：点选文件即读入下方编辑区（可改后再导） -->
          <label v-if="imode === 'file'" class="import-drop" :class="{ has: !!pickedFileName }">
            <span class="import-drop-ic" v-html="app.icons.importFile"></span>
            <span class="import-drop-tx">
              <b>{{ pickedFileName ? '重新选择文件' : '点击选择导出的 CSV / TXT 文件' }}</b>
              <small v-if="pickedFileName" :title="pickedFileName">已选 {{ pickedFileName }} · 已读入下方编辑区，可修改后再导入</small>
              <small v-else>支持 .csv / .txt · 读入后自动填入，可编辑后再导入</small>
            </span>
            <input type="file" accept=".csv,.txt,text/csv,text/plain" @change="onPickImportFile" />
          </label>

          <!-- 文本编辑区（文件读入与手粘都汇到这里；表头 CSV / 每行 URL 由后端自动识别） -->
          <textarea class="form-textarea" rows="7" v-model="importText"
            :placeholder="imode === 'text'
              ? 'https://example.gov.cn/news/\nhttps://example.gov.cn/list/1, 列表第1页\n…（也可直接粘贴导出的 CSV 文本，同样自动全字段还原）'
              : '选择文件后自动填入；也可直接把导出的 CSV 文本粘到这里'"></textarea>
          <div v-if="importResult" class="import-result">
            <div class="kv"><span class="kv-k">新增</span><span class="kv-v mono-num">{{ importResult.added }}</span></div>
            <div class="kv"><span class="kv-k">跳过</span><span class="kv-v mono-num">{{ importResult.skipped }}</span></div>
            <div class="kv"><span class="kv-k">失败</span><span class="kv-v mono-num">{{ importResult.errors.length }}</span></div>
            <ul v-if="importResult.errors.length" class="import-errors">
              <li v-for="e in importResult.errors" :key="e.line">第 {{ e.line }} 行：{{ e.reason }}</li>
            </ul>
          </div>
        </div>
        <div class="modal-footer">
          <button class="btn" @click="importOpen = false">取消</button>
          <button class="btn btn-primary" :disabled="importBusy" @click="runImport">
            <span v-if="importBusy" class="spinner"></span>
            导入
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL } from '../stores/sources.js'
import { useDataSourceStore, URL_TYPE_LABEL } from '../stores/dataSources.js'
import { useUiStore } from '../stores/ui.js'
import { useConfirmStore } from '../stores/confirm.js'
import { statusPill } from '../utils/style.js'
import { useArmConfirm } from '../utils/arm.js'

const props = defineProps({ id: { type: String, default: '' }, initialTab: { type: String, default: 'info' } })
const emit = defineEmits(['close'])
const app = useAppStore()
const dsStore = useDataSourceStore()
const srcStore = useSourceStore()
const ui = useUiStore()
const confirm = useConfirmStore()
/* 两击删除（v0.38.3）：入口链接行删除首击武装红钮「确认删除」，二击才删；无弹窗/toast */
const { armed, press } = useArmConfirm()

const tab = ref('info')
const dsDetail = ref(null)   // 跨视图打开时按 id 拉的副本（不污染 dsStore.dataSources）
const linked = ref([])
const urlModal = ref(false)
const urlForm = ref({ url: '', url_desc: '', url_type: 'list', enabled: true, template_id: '', remark: '' })
const urlMissing = ref(false)  // 必填 URL 空 → 输入框红框（无 toast）；填上即消
watch(() => urlForm.value.url, v => { if (v.trim()) urlMissing.value = false })
const importOpen = ref(false)
const imode = ref('file')             // 导入方式：file=从文件 / text=粘贴文本（两卡显式二选一）
const importText = ref('')
const importResult = ref(null)
const importBusy = ref(false)
const pickedFileName = ref('')        // 导入所选文件显示名（读入到文本框可编辑后再导）
const exportBusy = ref(false)          // 入口链接导出 busy
const urlBusy = ref(false)          // A5 入口链接保存 busy
const busyUrlDel = reactive(new Set())  // A5 入口链接删除 busy（按行）
const loadError = ref('')           // G2.5 台账加载失败信息（空=正常）
const linkedError = ref('')         // G2.5 关联源加载失败信息

const ds = computed(() => dsStore.dataSources.find(d => d.id === props.id) || dsDetail.value || null)
const urls = computed(() => (ds.value && ds.value.urls) || [])

watch(() => props.initialTab, v => { if (v) tab.value = v }, { immediate: true })

async function load() {
  loadError.value = ''
  linkedError.value = ''
  if (!srcStore.templates.length) srcStore.loadTemplates()  // v0.35 血缘下拉/徽标数据兜底（静默）
  if (!ds.value) {  // 跨视图打开：列表可能无此 DS → 按 id 拉；失败进错误态（不假「加载中」）
    try { dsDetail.value = await dsStore.loadDataSource(props.id) }
    catch (e) { dsDetail.value = null; loadError.value = e.message || '站点加载失败' }
  }
  if (tab.value === 'sources') {
    try { linked.value = await dsStore.loadLinkedSources(props.id) }
    catch (e) { linked.value = []; linkedError.value = e.message || '关联采集源加载失败' }
  }
}
watch(tab, load)
onMounted(load)

function close() { emit('close') }
function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }

/* ── B轮 站点级访问风控（access 块 = 已归属采集源的全站传输权威） ── */
const ACCESS_FALLBACK = { rate_per_min: 30, timeout: 15, retry: 2, proxy: '', proxies: [], render: '', user_agent: 'OctoEverDataBot/1.0' }
const accessObj = computed(() => (ds.value && ds.value.access && typeof ds.value.access === 'object') ? ds.value.access : {})
const accessHealth = computed(() =>
  (accessObj.value.health && typeof accessObj.value.health === 'object') ? accessObj.value.health : {})
/* 站点级暂停判定：health.paused 且 paused_until 未到期 → 暂停中（到期即隐，服务端惰性恢复同口径） */
const sitePaused = computed(() => {
  const h = accessHealth.value
  if (!h.paused) return false
  const until = h.paused_until ? new Date(String(h.paused_until).replace(' ', 'T')) : null
  return !!(until && !isNaN(until.getTime()) && until.getTime() > Date.now())
})
const sitePauseReason = computed(() => accessHealth.value.reason || '连续 403/429')
const sitePauseUntil = computed(() => (accessHealth.value.paused_until || '').slice(5, 16).replace('T', ' '))
const sitePauseConsecutive = computed(() => accessHealth.value.consecutive_blocks || 0)
function accessVal(k) {
  const v = accessObj.value[k]
  return (v === undefined || v === null || v === '') ? ACCESS_FALLBACK[k] : v
}
const accessLastTouch = computed(() => {
  const a = accessObj.value
  if (!a || (!a.updated_by && !a.updated_at)) return '—'
  return (a.updated_by || '—') + ' · ' + (a.updated_at ? fmt(a.updated_at) : '—')
})
/* 编辑表单：数值/UA 回显，proxy/proxies 脱敏 → 恒空，留空=保持不变 */
const accessForm = ref(null)
function resetAccessForm() {
  const a = accessObj.value
  accessForm.value = {
    rate_per_min: (a.rate_per_min !== undefined && a.rate_per_min !== null) ? a.rate_per_min : ACCESS_FALLBACK.rate_per_min,
    timeout: (a.timeout !== undefined && a.timeout !== null) ? a.timeout : ACCESS_FALLBACK.timeout,
    retry: (a.retry !== undefined && a.retry !== null) ? a.retry : ACCESS_FALLBACK.retry,
    proxy: '',       // 脱敏回显恒空：留空=后端保留存量代理
    proxies: '',     // 同上（文本域每行一个）
    render: a.render || '',
    user_agent: a.user_agent || '',
  }
}
const accessSaving = ref(false)
const busyResumeSite = ref(false)
async function saveAccess() {
  const f = accessForm.value
  if (!f) return
  accessSaving.value = true
  try {
    const body = {
      rate_per_min: f.rate_per_min,
      timeout: f.timeout,
      retry: f.retry,
      render: (f.render || '').trim(),
      user_agent: (f.user_agent || '').trim(),
    }
    const px = (f.proxy || '').trim()
    if (px) body.proxy = px
    const plist = (f.proxies || '').split('\n').map(x => x.trim()).filter(Boolean)
    if (plist.length) body.proxies = plist
    await dsStore.saveSiteAccess(props.id, body)
  } catch (e) { /* store 已 toast 后端守卫文案 */ }
  finally { accessSaving.value = false }
}
async function resumeSiteNow() {
  const nm = (ds.value && ds.value.name) || '该站点'
  if (!(await confirm.ask({ title: '恢复站点抓取', message: `确定立即恢复站点「${nm}」？站点级反爬暂停冷却期将立即解除，可能再次触发反爬拦截。`, confirmText: '恢复抓取' }))) return
  busyResumeSite.value = true
  try { await dsStore.resumeSite(props.id) }
  catch (e) { app.t(e.message, 'error') }
  finally { busyResumeSite.value = false }
}
/* ds 切换 / 服务端 updated_at 变化 → 重置本地表单（open 时 ds 可能晚到，须等就绪再取） */
watch(() => props.id + '|' + accessObj.value.updated_at, resetAccessForm, { immediate: true })

/* ── 入口链接 ── */
/* v0.35 模板血缘展示（行徽标 + 下拉均读 srcStore 目录）；builtin 字段由后端合并目录统一打标 */
function urlTplInfo(u) { return (u && u.template_id) ? srcStore.templateInfo(u.template_id) : null }
function tplBadgeStyle(builtin) {
  return builtin
    ? { background: 'var(--c-accent-soft)', color: 'var(--c-accent)', borderColor: 'transparent' }
    : { background: 'var(--c-success-light)', color: 'var(--c-success)', borderColor: 'transparent' }
}

function closeUrlModal() { urlModal.value = false; urlMissing.value = false }      // 供嵌套弹窗 v-escape/@click.self（指令值不能传赋值式）
function closeImportOverlay() { importOpen.value = false }  // 同上：v-escape 值在渲染期即求值，传函数才安全
function openAddUrl() {
  urlForm.value = { url: '', url_desc: '', url_type: 'list', enabled: true, template_id: '', remark: '' }
  urlMissing.value = false
  urlModal.value = {}
}
function editUrl(u) {
  urlForm.value = { url: u.url || '', url_desc: u.url_desc || '', url_type: u.url_type || 'list', enabled: !!u.enabled,
                     template_id: (u.template_id || '').trim(), remark: (u.remark || '').trim() }
  urlMissing.value = false
  urlModal.value = { id: u.id }
}
async function saveUrl() {
  const u = urlForm.value.url.trim()
  if (!u) {
    urlMissing.value = true
    const el = document.querySelector('[data-req="ds-url"]')
    if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'center' }); el.focus() }
    return
  }
  if (!/^https?:\/\//i.test(u)) { app.t('入口链接必须为 http(s)', 'error'); return }
  urlBusy.value = true
  try {
    await dsStore.saveUrl(props.id, { ...urlForm.value }, urlModal.value.id || '')
    urlModal.value = false
  } catch (e) { app.t(e.message, 'error') }
  finally { urlBusy.value = false }
}
async function removeUrl(u) {
  if (!press(u.id)) return  // 两击删除：首击武装，二击才真删（无弹窗/toast）
  busyUrlDel.add(u.id)
  try {
    await dsStore.removeUrl(props.id, u)
  } catch (e) {
    /* 静默：守卫拦截行保留（removeUrl 已自吞失败返回 false，此兜底无 toast） */
  } finally { busyUrlDel.delete(u.id) }
}
async function exportUrls() {
  if (!ds.value || !urls.value.length) return
  exportBusy.value = true
  try {
    const r = await app.api(`/api/v1/crawl/data-sources/${ds.value.id}/urls/export`, { _silent: true })
    const blob = await r.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `data-source_${ds.value.id}_urls.csv`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
    app.t('已导出入口链接 CSV', 'success')
  } catch (e) {
    app.t(e.message || '导出失败', 'error')
  } finally { exportBusy.value = false }
}
function openImport() {
  importText.value = ''
  importResult.value = null
  pickedFileName.value = ''
  imode.value = 'file'
  importOpen.value = true
}
function onPickImportFile(e) {
  const file = e.target && e.target.files && e.target.files[0]
  e.target.value = ''   // 允许重复选同一文件
  if (!file) return
  pickedFileName.value = file.name
  importResult.value = null
  const reader = new FileReader()
  reader.onload = () => { importText.value = String(reader.result || '') }
  reader.onerror = () => { pickedFileName.value = ''; app.t('读取文件失败', 'error') }
  reader.readAsText(file, 'utf-8')   // 表头 BOM 由后端 lstrip 处理
}
async function runImport() {
  if (!importText.value.trim()) { app.t('请先填写导入内容', 'error'); return }
  importBusy.value = true
  try {
    importResult.value = await dsStore.batchImportUrls(props.id, { text: importText.value, url_type: 'list', enabled: true })
  } catch (e) { app.t(e.message, 'error') }
  finally { importBusy.value = false }
}

/* ── 关联采集源：最近抓取时间取 crawl_runs 最新一条 ── */
const runBySource = computed(() => {
  const m = {}
  for (const r of srcStore.runs) if (!m[r.source_id]) m[r.source_id] = r
  return m
})
function lastRun(s) { return runBySource.value[s.id] || null }
function lastRunTime(s) { const r = lastRun(s); return r ? fmt(r.finished_at) : '—' }
function lastRunTip(s) {
  const r = lastRun(s)
  return r ? `trigger=${r.trigger} 抓取 ${r.fetched} 产出 ${r.produced}` : '暂无抓取记录'
}
function editSource(s) {
  // 用 store.sources 的活对象编辑；先关站点详情抽屉再开采集源表单
  // （两者同为 z-index:80 的 drawer-mask，详情抽屉后挂载会盖住表单 —— 必须显式关闭）
  const live = srcStore.sources.find(x => x.id === s.id) || s
  emit('close')
  ui.open('form', { editing: live })
}
function editDs() {
  emit('close')
  ui.open('datasource', { editing: ds.value })
}
</script>
