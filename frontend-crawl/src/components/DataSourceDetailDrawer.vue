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
            <!-- 域名范围：归属采集源实际生效的抓取范围。开着「不限制域名」时附加域是**不生效**的
                 （保留备用），这里必须直说，否则用户看见附加域列表会以为限制还在 -->
            <div class="kv"><span class="kv-k">域名范围</span>
              <span class="kv-v">
                <span v-if="ds.unrestricted_domains" class="tag ds-tag" style="background:transparent;border-color:var(--c-warning-strong);color:var(--c-warning-strong)">不限制域名</span>
                <span v-else class="mono">仅主域名{{ (ds.extra_domains || []).length ? ' + 附加域名' : '' }}</span>
              </span>
            </div>
            <!-- 附件识别：开着才自动。两种形态——正文容器里挂文档链接（需正文选择器），
                 以及详情页 URL 自身就是 PDF/Word（v0.69，认后缀、不需要选择器）。
                 未配正文选择器时只有前者不生效 —— 口径与表单里的告警一致，别让用户以为开了就一定生效，
                 也别让用户以为没配选择器就完全没用。 -->
            <div class="kv"><span class="kv-k">附件识别</span>
              <span class="kv-v">
                <span v-if="ds.auto_attachment && (ds.parse_default && ds.parse_default.content_selector || '').trim()" class="tag ds-tag">自动识别附件</span>
                <span v-else-if="ds.auto_attachment" class="tag ds-tag" style="background:transparent;border-color:var(--c-warning-strong);color:var(--c-warning-strong)" title="正文容器里的附件需先配置正文选择器（地址只写在页面 JS 里的同样靠它启动链路，只是找的时候不限容器）；详情页 URL 自身是 PDF/Word 的不受此限">自动识别（正文容器需配正文选择器）</span>
                <span v-else>—</span>
              </span>
            </div>
            <div class="kv"><span class="kv-k">业务分类</span><span class="kv-v">{{ ds.category || '其他' }}</span></div>
            <div class="kv"><span class="kv-k">主题词</span>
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
                  <input class="form-input" v-model="accessForm.user_agent" placeholder="留空则用默认真实 UA" />
                </div>
                <div class="form-group">
                  <label class="form-label">JS 渲染</label>
                  <input class="form-input" v-model="accessForm.render" placeholder="playwright（留空=不渲染）" />
                </div>
                <!-- 渲染范围：只在开了渲染时才有意义（关着时不渲染任何页，选范围没有所指）。
                     政务站常态是「列表由 JS 取数渲染、详情页是静态文章页」——详情页跟着开浏览器纯属浪费：
                     渲染开着时整轮被强制串行，而详情页量级是列表页的百倍。 -->
                <div class="form-group" v-if="(accessForm.render || '').trim()">
                  <label class="form-label">渲染范围</label>
                  <select class="form-select" v-model="accessForm.render_scope">
                    <option value="all">全部页面（列表 + 详情）</option>
                    <option value="list_only">仅列表页（详情走静态，更快）</option>
                  </select>
                  <div class="field-note" style="font-size:11.5px;color:var(--c-hint);margin-top:2px">
                    选「仅列表页」后详情页不再开浏览器，并恢复并发抓取；适用于列表动态、正文静态的站点。
                  </div>
                </div>
                <div class="form-group">
                  <label class="form-label">代理地址</label>
                  <input class="form-input" v-model="accessForm.proxy" placeholder="留空=保持不变（已配置代理已隐藏）" />
                </div>
                <div class="form-group full">
                  <label class="form-label">代理池（每行一个）</label>
                  <textarea class="form-textarea" rows="1" v-model="accessForm.proxies" placeholder="留空=保持不变（已配置代理池已隐藏）"></textarea>
                </div>
                <div class="form-group full">
                  <div class="incr-row">
                    <label class="toggle" title="老式服务端（多为旧 IIS）不支持 RFC 5746 安全重协商，新版 OpenSSL 会直接拒绝握手（报错 UNSAFE_LEGACY_RENEGOTIATION_DISABLED）。开启后仅放宽首次握手，证书与域名校验不变。">
                      <input type="checkbox" v-model="accessForm.legacy_tls" />
                      <span class="slider"></span>
                    </label>
                    <div class="incr-text">
                      <b>兼容旧版 TLS 重协商</b>
                      <div class="field-note" style="font-size:11.5px;color:var(--c-hint);margin-top:2px">
                        仅用于老式政务/企业站点（旧 IIS）。开启只放宽首次握手，证书与域名校验不变；非此类站点请保持关闭。
                      </div>
                    </div>
                  </div>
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
              <div class="kv"><span class="kv-k">限速</span><span class="kv-v mono-num" :title="accessRateTip">{{ accessRateText }}</span></div>
              <div class="kv"><span class="kv-k">超时</span><span class="kv-v">{{ accessVal('timeout') }} 秒 · 重试 {{ accessVal('retry') }} 次</span></div>
              <div class="kv"><span class="kv-k">User-Agent</span><span class="kv-v mono">{{ accessVal('user_agent') }}</span></div>
              <div class="kv"><span class="kv-k">JS 渲染</span><span class="kv-v">{{ accessRenderText }}</span></div>
              <div class="kv"><span class="kv-k">兼容旧版 TLS</span><span class="kv-v">{{ accessVal('legacy_tls') ? '开启' : '关闭' }}</span></div>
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
            <span class="hint">{{ urlColFilter ? '全部 ' + urls.length + ' · 筛出 ' + urlFiltered.length : '共 ' + urls.length }} 条入口链接</span>
            <select v-if="urls.length" class="mini-select u-col-filter" v-model="urlColFilter" title="按栏目类型筛选">
              <option value="">全部栏目类型</option>
              <option v-for="c in colPresent" :key="c" :value="c">{{ c }}</option>
            </select>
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
          <!-- 工具栏「导出」失败就地落位（工具栏是 flex 行，红条挂在它下方） -->
          <InlineErr :msg="opsErr.err" @close="opsErr.clear" />
          <!-- 入口链接改/删结果：被引用时后端会同步改写/摘除引用源的种子（告知型，中性色），
               或拒绝并说明原因（守卫拦截，红字）。两者共用一个槽位，均不 toast；
               下一次编辑动作或切页签时清空。 -->
          <div v-if="cascadeNote" class="ds-access-note"
               :class="cascadeErr ? 'ds-cascade-err' : 'ds-cascade-note'">
            <span v-html="cascadeErr ? app.icons.alert : app.icons.link"></span>{{ cascadeNote }}
          </div>
          <!-- 顶部「新增入口链接」卡（列表之上；无链接时也在此新增） -->
          <div v-if="urlEdit && !urlEdit.id" class="url-edit-card">
            <div class="url-edit-card-head">
              <b>新增入口链接</b>
              <span class="hint muted">保存后写入本站入口链接；栏目类型新值会自动并入词表建议</span>
            </div>
            <UrlLinkEditor :form="urlForm" :col-options="colTypeOptions" :templates="srcStore.templates" :missing="urlMissing"
                                      :verify-draft="urlVerifyDraft" />
            <div class="url-edit-foot">
              <button class="btn" :disabled="urlBusy" @click="cancelUrlEdit">取消</button>
              <button class="btn btn-primary" :disabled="urlBusy" @click="saveUrl">
                <span v-if="urlBusy" class="spinner"></span>保存
              </button>
            </div>
          </div>

          <div v-if="!urls.length && !(urlEdit && !urlEdit.id)" class="empty-state" style="padding:26px 0">
            <div class="icon" v-html="app.icons.link"></div>
            <h3>暂无入口链接</h3>
            <p>点「添加」逐条补，或「导入」从导出的 CSV / 文本批量还原；入口链接可作为采集源种子的候选。</p>
          </div>
          <div v-else-if="urls.length" class="ds-url-list">
            <div v-for="u in urlFiltered" :key="u.id" class="ds-url-item" :class="{ editing: isRowEditing(u) }">
              <div class="ds-url-head">
                <label class="toggle mini" :class="{ disabled: !dsStore.canWrite || isRowEditing(u) }"
                       :title="dsStore.canWrite ? (isRowEditing(u) ? '行内编辑中，暂用下方表单改启用' : (u.enabled ? '停用' : '启用')) : ''">
                  <input type="checkbox" :checked="u.enabled" :disabled="!dsStore.canWrite || isRowEditing(u)" @change="dsStore.toggleUrl(ds.id, u)" />
                  <span class="slider"></span>
                </label>
                <span class="mono u-url" :title="u.url">{{ u.url }}</span>
                <span class="muted u-time" v-if="u.created_at" :title="'创建于 ' + fmt(u.created_at)">创建于 {{ fmt(u.created_at) }}</span>
                <span class="tag u-type">{{ URL_TYPE_LABEL[u.url_type] || u.url_type }}</span>
                <span v-if="(u.col_type || '').trim()" class="tag u-col" :title="'栏目类型：' + u.col_type">{{ u.col_type }}</span>
                <!-- v0.49.1 入口链接级解析覆盖徽标：该链接带独立解析（覆盖站点默认），可一眼识别非常规模板入口 -->
                <span v-if="poSummary(u)" class="tag u-po" :title="'该链接有独立解析覆盖（覆盖站点解析默认）：' + poSummary(u)">解析覆盖</span>
                <!-- v0.88 渲染覆盖徽标（治理面）：站点关了渲染、某条链接却开浏览器 —— 不标出来，
                     事后排查「这站明明关了为什么还有浏览器在跑」会非常难。 -->
                <span v-if="fetchSummary(u)" class="tag u-fetch"
                      :title="'该链接有独立渲染覆盖（覆盖站点访问风控）：' + fetchSummary(u)">渲染覆盖</span>
              </div>
              <div class="ds-url-sub">
                <span class="muted" v-if="u.url_desc">{{ u.url_desc }}</span>
                <span class="muted" v-else>—</span>
                <div class="spacer"></div>
                <button v-if="dsStore.canWrite" class="icon-btn" :class="{ 'inactive': isRowEditing(u) }"
                        :title="isRowEditing(u) ? '正在编辑此行' : '编辑'" aria-label="编辑" :disabled="isRowEditing(u)" @click="editUrl(u)"><span v-html="app.icons.edit"></span></button>
                <button v-if="dsStore.canWrite" class="icon-btn hover-red" :class="{ 'arm-on': armed === u.id, 'inactive': isRowEditing(u) }"
                        :title="armed === u.id ? '再次点击确认删除' : '删除'" aria-label="删除" :disabled="busyUrlDel.has(u.id) || isRowEditing(u)" @click="removeUrl(u)"><span v-if="busyUrlDel.has(u.id)" class="spinner"></span><span v-else-if="armed === u.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash"></span></button>
              </div>
              <!-- v0.35 模板血缘 + 备注行（独立于描述，避免挤占操作位；两者皆无则不占行） -->
              <div v-if="urlTplInfo(u) || (u.remark || '').trim()" class="ds-url-sub" style="margin-top:2px">
                <span v-if="urlTplInfo(u)" class="tag" :style="tplBadgeStyle(urlTplInfo(u).builtin)" :title="'关联模板：' + urlTplInfo(u).name">{{ urlTplInfo(u).builtin ? '内置' : '模板' }}·{{ urlTplInfo(u).name }}</span>
                <span v-if="(u.remark || '').trim()" class="muted" style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="u.remark">{{ u.remark }}</span>
              </div>
              <!-- 行内展开编辑（取代居中弹窗）：仅被编辑的该行原地展开字段区，其余行保持可见可点 -->
              <template v-if="isRowEditing(u)">
                <div class="url-edit-sep"></div>
                <UrlLinkEditor :form="urlForm" :col-options="colTypeOptions" :templates="srcStore.templates" :missing="urlMissing"
                                      :verify-draft="urlVerifyDraft" />
                <div class="url-edit-foot">
                  <span class="muted" style="font-size:11px;margin-right:auto">正在编辑该入口链接 —— 保存后列表即更新</span>
                  <button class="btn" :disabled="urlBusy" @click="cancelUrlEdit">取消</button>
                  <button class="btn btn-primary" :disabled="urlBusy" @click="saveUrl">
                    <span v-if="urlBusy" class="spinner"></span>保存
                  </button>
                </div>
              </template>
            </div>
            <div v-if="!urlFiltered.length" class="empty-state" style="padding:20px 0">
              <div class="icon" v-html="app.icons.filter"></div>
              <p>没有「{{ urlColFilter }}」栏目类型的入口链接。</p>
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
          <textarea class="form-textarea" rows="7" v-model="importText" :class="{ 'req-invalid': !!importErrs.text }"
            data-req="ds-import-text" @input="importErrs.text = ''"
            :placeholder="imode === 'text'
              ? 'https://example.gov.cn/news/\nhttps://example.gov.cn/list/1, 列表第1页\n…（也可直接粘贴导出的 CSV 文本，同样自动全字段还原）'
              : '选择文件后自动填入；也可直接把导出的 CSV 文本粘到这里'"></textarea>
          <div v-if="importErrs.text" class="field-err">{{ importErrs.text }}</div>
          <!-- 读文件 / 提交导入失败就地落位（弹窗内，紧贴输入区：内容 → 失败原因 → 结果） -->
          <InlineErr :msg="impErr.err" @close="impErr.clear" />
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
import { ref, reactive, computed, watch, nextTick, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL } from '../stores/sources.js'
import { useDataSourceStore, URL_TYPE_LABEL } from '../stores/dataSources.js'
import { useUiStore } from '../stores/ui.js'
import { useConfirmStore } from '../stores/confirm.js'
import { statusPill } from '../utils/style.js'
import { useArmConfirm } from '../utils/arm.js'
import { useActionError } from '../utils/actionError.js'
import { saveBlob } from '../utils/download.js'
import { revealFieldError, blinkEl } from '../utils/fieldError.js'
import { DEFAULT_UA } from '../ua.js'  // 默认 UA 唯一事实源（真实浏览器 UA）
import ColTypeField from './ColTypeField.vue'  // 栏目类型自绘可编辑下拉（替换原生 datalist：可重开换选 + 已选词不入列）
import UrlLinkEditor from './UrlLinkEditor.vue'  // 入口链接字段网格（行内展开 / 顶部新增共用）
import InlineErr from './InlineErr.vue'
import { lpBlank, lpFill, lpSaveIssues } from '../utils/parseProfile.js'  // v0.50 解析覆盖编辑形态（替换本地 poBlank/poFill 镜像）
import { cascadeNoteText } from '../utils/cascadeNote.js'  // 入口链接改/删 → 级联到采集源种子的行内说明（告知型，不 toast）
import { buildVerifyDraft } from '../utils/selectorVerify.js'  // 选择器「验一下」草稿（与站点表单共用同一套规则）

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
const urlEdit = ref(null)   // 入口链接编辑态：null=关闭；{id:''}=顶部「新增」卡；{id}=该行行内展开编辑
/* v0.50 入口链接级解析覆盖（parse_override）：键面同站点解析默认（后端 _normalize_site_parse 白名单，
   含 max_pages / include_* / fields）。urlForm 持**编辑形态**（lpBlank/lpFill，顶部已 import），保存交给
   backend（saveUrl）归一。 */
const urlForm = ref({ url: '', url_desc: '', url_type: 'list', enabled: true, template_id: '', remark: '', col_type: '', parse_override: lpBlank() })
const urlMissing = ref('')   // URL 就地错误文案：''=无错；非空 → 输入框红框 + 就地文案 + 定位闪烁；填上即消
watch(() => urlForm.value.url, v => { if (v.trim()) urlMissing.value = '' })
const importOpen = ref(false)
const imode = ref('file')             // 导入方式：file=从文件 / text=粘贴文本（两卡显式二选一）
const importText = ref('')
const importResult = ref(null)
const importBusy = ref(false)
const importErrs = reactive({ text: '' })   // 导入文本就地错误：文案真值驱动红框/定位闪烁
const pickedFileName = ref('')        // 导入所选文件显示名（读入到文本框可编辑后再导）
const exportBusy = ref(false)          // 入口链接导出 busy
const urlBusy = ref(false)          // A5 入口链接保存 busy
const busyUrlDel = reactive(new Set())  // A5 入口链接删除 busy（按行）
const loadError = ref('')           // G2.5 台账加载失败信息（空=正常）
const linkedError = ref('')         // G2.5 关联源加载失败信息
/* 入口链接改/删的结果说明（''=无）：被引用时后端**级联同步**引用源的种子而非拒绝，
   结果由响应体 cascaded_sources 回传。属**告知型**，按本模块 no-toast 口径走行内说明；
   下一次编辑动作 / 切页签时清空，避免挂着上一轮的旧结论。
   cascadeErr=true 时同一槽位改红字承载**守卫拦截原因**（如「删除后采集源 X 将没有任何种子 URL」）——
   两击删除仍是「不弹窗不 toast、行保留」，但把后端原因就地说明：不说明的话用户点了确认却什么都没发生。 */
const cascadeNote = ref('')
const cascadeErr = ref(false)
function setCascadeNote(text, err = false) { cascadeNote.value = text || ''; cascadeErr.value = !!text && err }
function clearCascadeNote() { cascadeNote.value = ''; cascadeErr.value = false }
/* 抽屉内的动作失败就地落位（v0.56）：导出（入口链接工具栏）· 导入（导入弹窗内的读取/提交）。
   入口链接「保存」失败复用上面的 cascadeNote 红字槽位（该槽位本就为「后端拒绝并说明原因」而设）；
   「恢复抓取」失败由 dsStore.resumeSite 统一弹全局提示（store 自吞并重抛，此处不再复读一遍）。 */
const opsErr = useActionError()
const impErr = useActionError()

const ds = computed(() => dsStore.dataSources.find(d => d.id === props.id) || dsDetail.value || null)
const urls = computed(() => (ds.value && ds.value.urls) || [])

/* 选择器「验一下」（匹配级）：样本页 = **正在编辑的这条入口链接**（含刚敲还没保存的 URL —— 探测不落库，
   这正是它比「先存再抓」有用的地方）。规则与站点表单共用 buildVerifyDraft。 */
function urlVerifyDraft() {
  const d = ds.value
  return buildVerifyDraft({
    name: d && d.name,
    domain: d && d.domain,
    extraDomains: d && d.extra_domains,
    unrestrictedDomains: !!(d && d.unrestricted_domains),
    entry: urlForm.value,
    parse: urlForm.value.parse_override,
  })
}

/* v0.47 栏目类型（col_type）：全局建议词 = 后端词表 dsStore.colTypeVocab（有序、可集中管理）
   + 本站已标注值（词表未载入 / 词条被删时兜底，保证打标自由文本仍可选中）——编辑下拉 / 列表筛选用 */
const colTypeOptions = computed(() => {
  const s = new Set(dsStore.colTypeVocab)
  for (const u of urls.value) { const c = (u.col_type || '').trim(); if (c) s.add(c) }
  return [...s]
})
const colPresent = computed(() => [...new Set(urls.value.map(u => (u.col_type || '').trim()).filter(Boolean))])  // 本站实际出现的栏目类型（筛选下拉）
const urlColFilter = ref('')   // ''=全部
watch(() => props.id, () => { urlColFilter.value = '' })
const urlFiltered = computed(() => {
  const f = (urlColFilter.value || '').trim()
  if (!f) return urls.value
  return urls.value.filter(u => (u.col_type || '').trim() === f)
})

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
watch(tab, () => { clearCascadeNote(); opsErr.clear(); load() })
onMounted(load)

function close() { emit('close') }
function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }

/* ── B轮 站点级访问风控（access 块 = 已归属采集源的全站传输权威） ── */
const ACCESS_FALLBACK = { timeout: 15, retry: 2, proxy: '', proxies: [], render: '', render_scope: 'all', legacy_tls: false, user_agent: DEFAULT_UA }
/* 站点 access 限速默认：来自 GET /crawl/config（crawl_rate_per_min_default，config 键集中，
   与后端 default_access 同源）；config 未加载时回退 120。 */
function _accessRateDefault() {
  const v = Number(srcStore.crawlConfig.rate_per_min_default)
  return (Number.isFinite(v) && v >= 0) ? Math.floor(v) : 120
}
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
  if (v === undefined || v === null || v === '') return k === 'rate_per_min' ? _accessRateDefault() : ACCESS_FALLBACK[k]
  return v
}
/* JS 渲染只读展示：只有开了渲染时「范围」才有意义 —— 关着时显示「关闭」而不是「关闭 · 仅列表页」。
   存量站点 access 里没有 render_scope 键 → 落 all（与后端 norm_render_scope 同口径）。 */
const accessRenderText = computed(() => {
  if (!(accessVal('render') || '').trim()) return '关闭'
  return accessVal('render_scope') === 'list_only' ? '已开启 · 仅列表页' : '已开启 · 全部页面'
})
/* 限速只读展示：0 = 不限速（**合法配置值**，非缺失）→ 显示 `—` 而不是「0 次/分」，
   否则会被读成「限速 0 次/分」这种自相矛盾的数字。hover 说明真实语义。 */
const accessRateText = computed(() => {
  const v = accessVal('rate_per_min')
  return v ? `${v} 次/分` : '—'
})
const accessRateTip = computed(() => {
  const v = accessVal('rate_per_min')
  return v ? `约 ${Math.max(1, Math.round(60 / v))} 秒/次` : '站点未配置节流（不限速，直连）'
})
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
    rate_per_min: (a.rate_per_min !== undefined && a.rate_per_min !== null) ? a.rate_per_min : _accessRateDefault(),
    timeout: (a.timeout !== undefined && a.timeout !== null) ? a.timeout : ACCESS_FALLBACK.timeout,
    retry: (a.retry !== undefined && a.retry !== null) ? a.retry : ACCESS_FALLBACK.retry,
    proxy: '',       // 脱敏回显恒空：留空=后端保留存量代理
    proxies: '',     // 同上（文本域每行一个）
    render: a.render || '',
    render_scope: a.render_scope === 'list_only' ? 'list_only' : 'all',
    legacy_tls: !!a.legacy_tls,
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
      // 渲染范围随渲染开关：关着渲染时后端不看它，但仍落 all（免得"关过再开"残留 list_only）
      render_scope: (f.render || '').trim() && f.render_scope === 'list_only' ? 'list_only' : 'all',
      legacy_tls: !!f.legacy_tls,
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
  /* 失败提示归 store.resumeSite（它自吞异常+弹全局提示后再 rethrow）——此处再弹一遍会是同一条
     提示的重复投递（旧全局 toast 会因此叠两条一模一样的）。 */
  catch (e) { /* store 已提示 */ }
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

function closeImportOverlay() { importOpen.value = false }  // v-escape 值在渲染期即求值，传函数才安全
/* 行徽标摘要：覆盖里已声明的块（非空文本 / html=True / max_pages 预算 / include 声明 / fields 条数）；
   空 = 无覆盖（不显示徽标）。编辑形态与后端归一形态都能读（same keys）。 */
function poSummary(u) {
  if (!u || !u.parse_override || typeof u.parse_override !== 'object') return ''
  const s = u.parse_override
  const p = []
  if (String(s.content_selector || '').trim()) p.push('正文')
  if (String(s.title_selector || '').trim()) p.push('标题')
  if (String(s.selector || '').trim()) p.push('条目')
  if (String(s.pagination || '').trim()) p.push('分页')
  if (String(s.data_path || '').trim()) p.push('数据路径')
  if (String(s.url_field || '').trim()) p.push('URL字段')
  if (s.html_under_json) p.push('JSON-HTML')
  const mp = s.max_pages
  if (mp !== undefined && mp !== null && mp !== '' && Number(mp) >= 1) p.push('预算' + Math.trunc(Number(mp)))
  const inc = []
  if (typeof s.include_title === 'boolean') inc.push('标题' + (s.include_title ? '✓' : '✗'))
  if (typeof s.include_content === 'boolean') inc.push('正文' + (s.include_content ? '✓' : '✗'))
  if (inc.length) p.push('抓取' + inc.join('/'))
  const nf = (Array.isArray(s.fields) ? s.fields : []).filter(f => f && String(f.name || '').trim()).length
  if (nf) p.push('自定义字段' + nf)
  return p.join('、')
}

/* v0.88 渲染覆盖摘要（行徽标）：空串 = 没声明（继承站点档，不显示徽标）。
   🔴 判据必须是**键在不在**：`render:''` 是显式关闭，`if (!f.render)` 会把它当成"没声明"
   ⇒ 徽标消失、治理面再也看不出这条链接在跑静态。 */
function fetchSummary(u) {
  const f = u && u.fetch_override
  if (!f || typeof f !== 'object' || !('render' in f)) return ''
  if (!f.render) return '关闭渲染'
  return f.render_scope === 'list_only' ? '渲染·仅列表页' : '渲染·全部页面'
}

/* ── 行内/顶部直接编辑（2026-09-08 取代居中弹窗）── */
const isRowEditing = u => !!(urlEdit.value && urlEdit.value.id && u && urlEdit.value.id === u.id)
function cancelUrlEdit() { urlEdit.value = null; urlMissing.value = '' }
function openAddUrl() {
  urlForm.value = { url: '', url_desc: '', url_type: 'list', enabled: true, template_id: '', remark: '', col_type: '', parse_override: lpBlank(), fetch_override: {} }
  urlMissing.value = ''
  clearCascadeNote()
  urlEdit.value = { id: '' }          // 顶部新增卡
  nextTick(() => scrollEditIntoView())
}
function editUrl(u) {
  urlForm.value = { url: u.url || '', url_desc: u.url_desc || '', url_type: u.url_type || 'list', enabled: !!u.enabled,
                     template_id: (u.template_id || '').trim(), remark: (u.remark || '').trim(),
                     col_type: (u.col_type || '').trim(), parse_override: lpFill(u.parse_override),
                     /* 渲染覆盖（v0.88）：空对象 = 继承站点档。⛔ 别省成 undefined —— 下拉的
                        getter 读 undefined 与 {} 等价，但保存时显式空对象才是"清除覆盖"的写法。 */
                     fetch_override: (u.fetch_override && typeof u.fetch_override === 'object') ? { ...u.fetch_override } : {} }
  urlMissing.value = ''
  clearCascadeNote()
  urlEdit.value = { id: u.id }        // 该行下方展开
  nextTick(() => scrollEditIntoView())
}
function scrollEditIntoView() {
  // 编辑区可能位于列表深处：把展开处滚进抽屉可视区（编辑器卡片上不浮层，须确保可见）
  const card = document.querySelector('.ds-url-item.editing .url-edit-foot, .url-edit-card')
  if (card) card.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
}
/* URL 就地错误：写文案 + 定位到该输入框居中 + 红闪（无 toast） */
function setUrlError(message) {
  urlMissing.value = message
  const el = document.querySelector('[data-req="ds-url"]')
  if (!el) return
  el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  if (el.focus) { try { el.focus({ preventScroll: true }) } catch { el.focus() } }
  blinkEl(el)
}
/* v0.50.1 解析自检（与 DataSourceFormModal.submit 同 lpSaveIssues 口径）：错误本身在编辑器里
   已内联红字（结构缺参在 .lp-warn、字段名在 .pf-rowerr），这里把那段红字滚进视野并复用就地错误位
   说明「为什么没保存」；都找不到则退回 URL 框。 */
function parseBlocked(message) {
  urlMissing.value = message
  const el = document.querySelector('.ds-url-item.editing .lp-warn, .url-edit-card .lp-warn, .ds-url-item.editing .pf-rowerr, .url-edit-card .pf-rowerr')
                  || document.querySelector('[data-req="ds-url"]')
  if (!el) return
  el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  blinkEl(el)
}
async function saveUrl() {
  const u = urlForm.value.url.trim()
  if (!u) { setUrlError('请输入入口链接'); return }
  if (!/^https?:\/\//i.test(u)) { setUrlError('入口链接必须为 http(s) 地址'); return }
  const bad = lpSaveIssues(urlForm.value.parse_override)
  if (bad.length) { parseBlocked(bad[0]); return }
  urlBusy.value = true
  try {
    const j = await dsStore.saveUrl(props.id, { ...urlForm.value }, (urlEdit.value && urlEdit.value.id) || '')
    cancelUrlEdit()
    setCascadeNote(cascadeNoteText(j && j.cascaded_sources, 'rewrite'))
  } catch (e) { setCascadeNote(e.message || '保存入口链接失败', true) }   // 越域改写 / 撞车等守卫文案由后端原样抛，落到下方红字槽位
  finally { urlBusy.value = false }
}
async function removeUrl(u) {
  if (!press(u.id)) return  // 两击删除：首击武装，二击才真删（无弹窗/toast）
  busyUrlDel.add(u.id)
  try {
    const j = await dsStore.removeUrl(props.id, u)
    // 守卫拦截（{error}）→ 行保留 + 就地红字说明为什么没删；成功 → 中性说明级联摘除了哪些源的种子
    if (j && j.error) setCascadeNote(j.error, true)
    else setCascadeNote(cascadeNoteText(j && j.cascaded_sources, 'remove'))
  } catch (e) {
    /* 兜底静默：removeUrl 已自吞异常，此分支正常不可达 */
  } finally { busyUrlDel.delete(u.id) }
}
async function exportUrls() {
  if (!ds.value || !urls.value.length) return
  exportBusy.value = true
  try {
    const r = await app.api(`/api/v1/crawl/data-sources/${ds.value.id}/urls/export`, { _silent: true })
    await saveBlob(r, `data-source_${ds.value.id}_urls.csv`)
  } catch (e) {
    opsErr.set(e, '导出入口链接失败')
  } finally { exportBusy.value = false }
}
function openImport() {
  importText.value = ''
  importResult.value = null
  pickedFileName.value = ''
  imode.value = 'file'
  importErrs.text = ''
  impErr.clear()          // 重开弹窗不带上一轮的旧失败原因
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
  reader.onerror = () => { pickedFileName.value = ''; impErr.set(null, '读取文件失败') }
  reader.readAsText(file, 'utf-8')   // 表头 BOM 由后端 lstrip 处理
}
async function runImport() {
  if (!importText.value.trim()) {
    revealFieldError(importErrs, 'text', '请先填写导入内容', '[data-req="ds-import-text"]')
    return
  }
  importBusy.value = true
  try {
    importResult.value = await dsStore.batchImportUrls(props.id, { text: importText.value, url_type: 'list', enabled: true })
  } catch (e) { impErr.set(e, '导入失败') }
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
