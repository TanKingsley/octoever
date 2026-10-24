<template>
  <div class="drawer-mask" v-escape="close" @click.self="close">
    <div class="drawer drawer-form" role="dialog" aria-modal="true" :aria-label="isEdit ? '编辑采集源' : '新建采集源'">
      <div class="drawer-head">
        <div class="drawer-head-l">
          <span class="modal-title">{{ isEdit ? '编辑采集源' : '新建采集源' }}</span>
          <span v-if="fromTemplate" class="tag status-pill" style="margin-left:8px;background:var(--c-accent-soft);color:var(--c-accent);border-color:transparent">模板：{{ props.template.name }}</span>
        </div>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="close"><span v-html="app.icons.close"></span></button>
      </div>
      <div class="mode-bar" v-if="!isEdit && stage === 'form' && mode !== 'quick'">
        <div class="mode-seg">
          <button class="mode-pill" :class="{ active: mode === 'simple' }" @click="mode = 'simple'">简单模式</button>
          <button class="mode-pill" :class="{ active: mode === 'wizard' }" @click="mode = 'wizard'">高级模式</button>
        </div>
        <span class="mode-hint">{{ mode === 'simple'
          ? '粘 URL → 自动识别 → 保存；类型 / XPath / cron / 配额等高级参数在「高级模式」配置'
          : '6 步完整配置：类型 / 授权域名 / 反爬 / 解析 / 调度 / 输出 / 告警' }}</span>
      </div>
      <div class="drawer-body" ref="bodyRef">
        <!-- PICK 首屏（新建默认）：三种创建方式选择（快捷 / 自定义 / 简单） -->
        <div v-if="stage === 'pick'" class="pick-screen">
          <div class="pick-head">
            <div class="pick-title">选择创建方式</div>
            <p class="pick-sub muted">四种方式都能建出采集源，按你对目标站点的熟悉程度选一种</p>
          </div>
          <div class="mode-selector">
            <div class="mode-card" :class="{ selected: mode === 'quick' }" role="button" tabindex="0"
                 @click="mode = 'quick'" @keyup.enter="mode = 'quick'">
              <div class="mode-icon" v-html="app.icons.zap"></div>
              <div class="mode-name">快捷模式</div>
              <div class="mode-desc">从站点档案选一个预设栏目，自动回填名称 / 种子 URL / 类型</div>
            </div>
            <div class="mode-card" :class="{ selected: mode === 'wizard' }" role="button" tabindex="0"
                 @click="mode = 'wizard'" @keyup.enter="mode = 'wizard'">
              <div class="mode-icon" v-html="app.icons.settings"></div>
              <div class="mode-name">自定义模式</div>
              <div class="mode-desc">6 步完整向导：类型 / 域名 / 反爬 / 解析 / 调度 / 输出 / 告警</div>
            </div>
            <div class="mode-card" :class="{ selected: mode === 'simple' }" role="button" tabindex="0"
                 @click="mode = 'simple'" @keyup.enter="mode = 'simple'">
              <div class="mode-icon" v-html="app.icons.plus"></div>
              <div class="mode-name">简单模式</div>
              <div class="mode-desc">粘一个列表页 URL → 自动识别类型与推荐模板 → 保存</div>
            </div>
            <div class="mode-card" :class="{ selected: stage === 'assemble' }" role="button" tabindex="0"
                 @click="openAssemble" @keyup.enter="openAssemble">
              <div class="mode-icon" v-html="app.icons.link"></div>
              <div class="mode-name">栏目装配</div>
              <div class="mode-desc">按栏目类型跨站装配集合源：多个站点同一主题板块合并成一个源</div>
            </div>
          </div>
        </div>

        <!-- ASSEMBLE 屏（v0.47）：按栏目类型跨站装配集合源（PICK 第 4 卡进入）
             打标体系：站点入口链接「栏目类型」= 主题向 col_type（空=未标注）。
             装配 = 全部启用站点里打同一 col_type 的启用入口链接并为种子、授权域自动并集
             → 一只「无归属 list_page」源（等效跨站 whole_site：列表页→详情，不深挖板块子树）。 -->
        <div v-else-if="stage === 'assemble'" class="assemble-form">
          <div class="pick-head">
            <div class="pick-title">按栏目类型装配集合源</div>
            <p class="pick-sub muted">把多个站点里打在同一「栏目类型」的板块合并成 <b>1 个无归属</b> 采集源 —— 以匹配的栏目链接为种子、授权域名自动并集，等效跨站 whole_site。</p>
          </div>
          <div class="form-card">
            <div class="form-card-head"><span class="num">①</span><b>选择栏目类型</b></div>
            <div class="form-card-body">
              <div class="form-group full">
                <label class="form-label"><span>栏目类型 <span class="req">*</span></span>
                  <span class="muted" style="font-weight:400">（站点入口链接需先打该标；可自填新值，暂无链接打标则无可装配）</span></label>
                <div class="assemble-type-wrap">
                  <ColTypeField v-model="assembleCol" :options="assembleSuggest"
                                placeholder="如：经济 / 通知公告 / 招标采购…" />
                </div>
                <div class="field-note" style="color:var(--c-hint);font-size:11.5px">
                  匹配范围 = <b>全部启用站点</b>中「栏目类型」为该值的<b>启用</b>入口链接（URL 跨站去重，停用行不入选）。给入口链接打标请到「站点档案 → 入口链接」编辑。
                </div>
              </div>
            </div>
          </div>
          <div class="form-card">
            <div class="form-card-head"><span class="num">②</span><b>装配预览</b>
              <span class="muted" style="margin-left:8px">生成后为一个无归属 · 列表页源，可在简单屏复核名称 / 种子 / 授权域</span>
            </div>
            <div class="form-card-body">
              <template v-if="assembleColTrim">
                <template v-if="assembleMatch.entries.length">
                  <div class="assemble-stat">
                    <span v-html="app.icons.check" style="color:var(--c-success);opacity:.9"></span>
                    将装配 <b class="qm-n">{{ assembleMatch.siteRows.length }}</b> 个站点 ·
                    <b class="qm-n">{{ assembleMatch.entries.length }}</b> 条栏目种子
                    <span class="muted"> · 授权域名并集 {{ assembleMatch.domainCount }} 个</span>
                  </div>
                  <div class="assemble-sites">
                    <div v-for="row in assembleMatch.siteRows" :key="row.ds.id" class="assemble-site-chip">
                      <b :title="row.ds.name">{{ row.ds.name }}</b>
                      <span class="mono" :title="row.ds.domain">{{ row.ds.domain }}</span>
                      <span class="assemble-chip-count">{{ row.count }} 条</span>
                    </div>
                  </div>
                  <div class="field-note" style="color:var(--c-hint);font-size:11.5px;margin-top:8px">
                    生成后采集源不含归属站点（无归属源授权域名才原样落库）；走正常 提交 → 合规 → 审批 → 抓取。
                    <template v-if="assemblePdCoverage.total">
                      · 解析默认覆盖 {{ assemblePdCoverage.withPd }}/{{ assemblePdCoverage.total }} 站
                      <template v-if="assemblePdCoverage.withPd < assemblePdCoverage.total">
                        —— 未配的 {{ assemblePdCoverage.total - assemblePdCoverage.withPd }} 站种子将落回表单解析（可在下方简单屏补 base 选择器，或去「站点档案 → 编辑 → 解析默认」为各站补齐）
                      </template>
                    </template>
                  </div>
                </template>
                <div v-else class="field-note" style="color:var(--c-warning-strong);font-size:12px;margin:2px 0 8px">
                  <span v-html="app.icons.alert" style="opacity:.8;margin-right:4px;vertical-align:-2px"></span>
                  没有启用站点里的启用入口链接打「{{ assembleColTrim }}」标 —— 先去站点档案打标，或换个栏目类型。
                </div>
              </template>
              <div v-else class="field-note" style="color:var(--c-hint);font-size:12px;margin:2px 0 8px">
                输入栏目类型后将实时列出覆盖站点与种子条数。请先在「站点档案 → 入口链接」给同主题栏目打上同一类型，再来装配。
              </div>
            </div>
          </div>
        </div>

        <!-- QUICK 屏（快捷模式）：归属站点 → 预设栏目一键回填 -->
        <div v-else-if="mode === 'quick'" class="quick-form">
          <!-- v0.50.1 台账解析继承提示（置顶 + 高亮）：快捷模式只回填名称/种子/类型/血缘，
               解析在站点台账层，运行时逐键生效。放最上面，避免用户以为「本表单没配解析 = 不解析」。 -->
          <div v-if="ledgerParseHint" class="lock-hint ledger-parse-hint">
            <span v-html="app.icons.link" class="lph-ico"></span>
            解析继承自站点台账「<b>{{ ledgerParseHint.name }}</b>」：站点解析默认 {{ ledgerParseHint.pdN }} 项<template v-if="ledgerParseHint.poN"> · 入口链接独立解析 {{ ledgerParseHint.poN }} 条</template>。
            台账层在合规检查与运行时按「入口覆盖 &gt; 站点默认 &gt; 本源级」逐键生效——本表单解析卡只是兜底，<b>留空不代表不解析</b>；要改台账去「站点档案 → 编辑 → 解析默认 / 入口链接」。
          </div>
          <div class="form-card">
            <div class="form-card-head"><span class="num">①</span><b>选择归属站点</b></div>
            <div class="form-card-body">
              <SiteSelect v-model="form.data_source_id" :options="linkedOptions" @pick="onQuickSite" />
              <div v-if="form.link_mode === 'linked' && selectedDs" class="lock-hint">
                <span v-html="app.icons.link" style="opacity:.7;margin-right:5px;vertical-align:-2px"></span>
                域名范围由站点决定：主域名 <b>{{ selectedDs.domain }}</b><template v-if="(selectedDs.extra_domains || []).length"> + 附加授权域名 {{ selectedDs.extra_domains.length }} 个</template>——预设栏目 / 种子接口请求域名须落在此范围内，跨域域名去站点档案「附加授权域名」维护。
              </div>
            </div>
          </div>
          <div class="form-card" data-req="seeds">
            <div class="form-card-head"><span class="num">②</span><b>选择预设栏目</b>
              <span class="muted" style="margin-left:8px;flex:1;min-width:0">{{ quickMulti
                ? '可勾选多个栏目，合并成一个采集源（多种子一起抓）'
                : '该站点启用的入口链接，点选即回填名称 / 种子 / 类型' }}</span>
              <span class="quick-mode-seg" role="group" aria-label="选择预设栏目方式">
                <button type="button" class="quick-mode-pill" :class="{ active: !quickMulti }" @click="setQuickMode(false)">单选</button>
                <button type="button" class="quick-mode-pill" :class="{ active: quickMulti }" @click="setQuickMode(true)">多选</button>
              </span>
            </div>
            <div class="form-card-body">
              <div v-if="quickMulti && seedLinks.length" class="quick-multi-bar">
                <span>已选 <b class="qm-n">{{ quickSelected.length }}</b> 个栏目</span>
                <span v-if="quickSelected.length" class="quick-merge-tag">
                  合并为 1 个源 · {{ quickSelected.length }} 条种子
                  <span class="tag" :style="typePill(form.type)">{{ TYPE_LABEL[form.type] || form.type }}</span>
                  <span v-if="quickTplSummary" class="tag" :style="tplBadgeStyle(quickTplSummary.builtin)">{{ quickTplSummary.text }}</span>
                </span>
                <span class="spacer"></span>
                <button type="button" class="quick-mini-btn" @click="quickSetAll(true)">全选</button>
                <button type="button" class="quick-mini-btn" :disabled="!quickSelected.length" @click="quickSetAll(false)">清空</button>
              </div>
              <div v-if="seedLinks.length">
                <div v-for="u in seedLinks" :key="u.id" class="preset-select-card"
                     :class="{ selected: quickMulti ? quickSelHas(u.id) : selectedUrl === u.id }"
                     role="button" tabindex="0" :aria-label="u.url"
                     @click="quickMulti ? quickToggle(u) : pickUrl(u)"
                     @keyup.enter="quickMulti ? quickToggle(u) : pickUrl(u)">
                  <span v-if="!quickMulti" class="preset-select-radio"><span v-html="app.icons.check"></span></span>
                  <span v-else class="preset-select-check"></span>
                  <div class="preset-select-info">
                    <div class="preset-select-name">
                      {{ u.url_desc || URL_TYPE_LABEL[u.url_type] || u.url_type }}
                      <span v-if="urlTplInfo(u)" class="tag" :style="tplBadgeStyle(urlTplInfo(u).builtin)">{{ urlTplInfo(u).builtin ? '内置' : '模板' }}·{{ urlTplInfo(u).name }}</span>
                    </div>
                    <div class="preset-select-meta mono">{{ u.url }}</div>
                  </div>
                </div>
              </div>
              <div v-else-if="selectedDs" class="field-note"
                   :style="{ color: disabledUrlCount ? 'var(--c-alert)' : 'var(--c-hint)', fontSize: '12px', marginTop: '6px' }">
                {{ seedEmptyNote(selectedDs.urls, '或改用「更多设置 →」手动填写。') }}
              </div>
              <div v-else class="field-note" style="color:var(--c-hint);font-size:12px;margin-top:6px">
                请先在上方选择归属站点；若无站点，请先到「站点档案」创建站点。
              </div>
              <div v-if="quickMulti && quickSelected.length" class="quick-notes">
                <div v-if="quickTypeNote" class="quick-note warn">{{ quickTypeNote }}</div>
                <div v-if="quickTplNote" class="quick-note warn">{{ quickTplNote }}</div>
              </div>
              <div v-if="missing.seeds" class="field-note" style="color:var(--c-required);font-size:12px;margin-top:6px">
                <span v-html="app.icons.alert" style="opacity:.8;margin-right:4px;vertical-align:-2px"></span>
                {{ quickMulti ? '请至少勾选一个预设栏目（或改用「更多设置 →」手动填写）' : '请选择一个预设栏目（或改用「更多设置 →」手动填写）' }}
              </div>
            </div>
          </div>
        </div>

        <!-- 简单模式（新建默认，E3 两级界面 / gaps doc A）：粘 URL → 自动识别 → 保存；高级参数折叠进「高级模式」 -->
        <div v-else-if="mode === 'simple'" class="simple-form">
          <div v-if="fromTemplate" class="template-banner">
            <span v-html="app.icons.settings" style="opacity:.75;margin-right:8px"></span>
            <div>
              <div><b>已载入模板：{{ props.template.name }}</b> —— 填入种子 URL 后即可保存（结构与选择器已预填，可按需修改）。</div>
              <div class="template-hint" v-if="props.template.hint">{{ props.template.hint }}</div>
            </div>
          </div>
          <div class="form-card">
            <div class="form-card-head"><span class="num">①</span><b>简单配置</b><span class="muted" style="margin-left:8px">填名称与种子 URL 即可，其余参数用默认值</span></div>
            <div class="form-card-body">
              <div class="form-grid">
                <div class="form-group full" data-req="name">
                  <label class="form-label"><span>采集源名称 <span class="req">*</span></span></label>
                  <input class="form-input" :class="{ 'req-invalid': !!missing.name }" data-req="name-ctl" v-model="form.name"
                         @input="missing.name = ''" placeholder="如：反诈通报-省厅网站" />
                  <div v-if="missing.name" class="field-err">{{ missing.name }}</div>
                </div>
                <div class="form-group full" data-req="seeds">
                  <label class="form-label"><span>种子 URL <span class="req">*</span>（每行一个，http/https）</span></label>
                  <div class="seed-detect-row">
                    <textarea class="form-textarea" :class="{ 'req-invalid': !!missing.seeds }" data-req="seeds-ctl" v-model="form.seeds" rows="2"
                              @input="missing.seeds = ''" placeholder="https://example.gov.cn/list" />
                    <button class="btn btn-sm" style="align-self:flex-start;flex:none" :disabled="detecting" @click="detect">
                      <span v-if="detecting" class="spinner"></span>
                      <span v-else v-html="app.icons.zap" style="opacity:.8"></span>
                      {{ detecting ? '识别中…' : '自动识别' }}
                    </button>
                  </div>
                  <div v-if="missing.seeds" class="field-err">{{ missing.seeds }}</div>
                  <div class="field-note" style="color:var(--c-hint);font-size:11.5px">自动识别会抓一次目标页，判定类型（列表页/单页/站点地图/API）并推荐模板；也可直接「更多设置 →」手动配置</div>
                </div>
                <div v-if="detectResult" class="form-group full">
                  <div class="detect-panel" :class="{ err: !detectResult.ok }">
                    <template v-if="detectResult.ok">
                      <span class="tag" :style="typePill(detectResult.type)">{{ TYPE_LABEL[detectResult.type] || detectResult.type }}</span>
                      <span class="mono" style="max-width:320px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="detectResult.domain">{{ detectResult.domain }}</span>
                      <span v-if="detectResult.title" class="detect-title" :title="detectResult.title">{{ detectResult.title }}</span>
                      <span v-if="detectResult.stats && detectResult.stats.links" class="muted">同域链接 {{ detectResult.stats.links }} 个</span>
                      <button v-if="detectedTemplate" class="btn btn-primary btn-sm" style="margin-left:auto" @click="applyDetectedTemplate">应用模板「{{ detectedTemplate.name }}」</button>
                      <span v-else class="muted" style="margin-left:auto">已按识别结果填类型与名称</span>
                    </template>
                    <template v-else>
                      <span v-html="app.icons.alert" style="opacity:.8;margin-right:6px"></span>{{ detectResult.message }}
                    </template>
                  </div>
                </div>
                <div class="form-group full ds-link-block">
                  <label class="form-label">归属站点 <span class="muted" style="font-weight:400">（站点台账，可选）</span></label>
                  <div class="radio-row">
                    <label class="chk-row"><input type="radio" value="" v-model="form.link_mode" /> 不归属（独立站点）</label>
                    <label class="chk-row"><input type="radio" value="linked" v-model="form.link_mode" /> 归属已有站点</label>
                  </div>
                  <template v-if="form.link_mode === 'linked'">
                    <SiteSelect v-model="form.data_source_id" :options="linkedOptions" style="margin-top:8px" />
                    <div v-if="selectedDs" class="lock-hint">
                      <span v-html="app.icons.link" style="opacity:.7;margin-right:5px;vertical-align:-2px"></span>
                      域名范围由站点决定：主域名 <b>{{ selectedDs.domain }}</b><template v-if="(selectedDs.extra_domains || []).length"> + 附加授权域名 {{ selectedDs.extra_domains.length }} 个</template>，归属后不可在本源修改（跨域域名去站点档案「附加授权域名」维护）；种子 / 接口真实请求域名须落在此范围内。
                    </div>
                    <div v-if="selectedDs && seedLinks.length" class="ds-seed-links">
                      <label v-for="u in seedLinks" :key="u.id" class="chk-row seed-link">
                        <input type="checkbox" :value="u.url" v-model="seedChecks" @change="onSeedCheck" />
                        <span class="mono" :title="u.url" style="max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ u.url }}</span>
                        <span v-if="u.url_desc" class="muted" style="flex:none">（{{ u.url_desc }}）</span>
                      </label>
                    </div>
                    <div v-else-if="selectedDs" class="field-note"
                         :style="{ color: disabledUrlCount ? 'var(--c-alert)' : 'var(--c-hint)', fontSize: '12px', marginTop: '6px' }">
                      {{ seedEmptyNote(selectedDs.urls, '或手动填写种子 URL。') }}
                    </div>
                  </template>
                </div>
                <div class="form-group full" v-if="blacklistOn && blacklistHits.length">
                  <div class="field-note" style="color:var(--c-required);font-size:12px">
                    <span v-html="app.icons.alert" style="opacity:.8;margin-right:4px;vertical-align:-2px"></span>
                    命中全局域名黑名单：{{ blacklistHits.slice(0,3).join('、') }}——无法创建。
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- 高级模式（完整向导）：step-nav + 6 步 -->
        <template v-else>
          <div class="step-nav">
            <button v-for="(s, i) in STEPS" :key="i" class="step" :class="{ active: activeStep === i }" @click="jumpTo(i)">
              <span class="step-num">{{ s.num }}</span><span class="step-name">{{ s.name }}</span>
            </button>
          </div>
          <div v-if="fromTemplate" class="template-banner">
            <span v-html="app.icons.settings" style="opacity:.75;margin-right:8px"></span>
            <div>
              <div><b>已载入模板：{{ props.template.name }}</b> —— 填入种子 URL 与授权域名后即可保存（结构与选择器已预填，可按需修改）。</div>
              <div class="template-hint" v-if="props.template.hint">{{ props.template.hint }}</div>
            </div>
          </div>
          <div v-if="sourceApproved" class="reapprove-banner" :class="{ hot: sensitiveChanged.any }">
            <span v-html="app.icons.alert"></span>
            <!-- 已改敏感字段 → 当场点名 + 转警示色：这是保存**之前**唯一能看见后果的地方
                 （保存不再弹确认，见 saveSource 注释）。改回原值即自动复原为普通过滤提示。 -->
            <span v-if="sensitiveChanged.any">已改动<span class="sens-tag">敏感字段</span>：<b>{{ sensitiveChangedText }}</b> —— 保存后将<b>重新走审批并自动停用</b>该采集源；其余字段改动仍直接生效。</span>
            <span v-else>已启用采集源：普通字段修改直接生效；<span class="sens-tag">敏感字段</span>（种子 URL / 授权域名 / 输出目标 / 类型 / 归属站点）修改将重新走审批并自动停用。</span>
          </div>
          <div class="form-card wizard-page" v-show="activeStep === 0">
          <div class="form-card-head"><span class="num">①</span><b>基础</b></div>
          <div class="form-card-body">
            <div class="form-grid">
              <div class="form-group full" data-req="name">
                <label class="form-label"><span>采集源名称 <span class="req">*</span></span></label>
                <input class="form-input" :class="{ 'req-invalid': !!missing.name }" data-req="name-ctl" v-model="form.name"
                       @input="missing.name = ''" placeholder="如：反诈通报-省厅网站" />
                <div v-if="missing.name" class="field-err">{{ missing.name }}</div>
              </div>
              <div class="form-group">
                <label class="form-label"><span>采集源类型 <span class="req">*</span></span><span v-if="sourceApproved" class="sens-tag">敏感</span></label>
                <select class="form-select" v-model="form.type">
                  <option v-for="(l,k) in TYPE_LABEL" :key="k" :value="k">{{ l }}</option>
                </select>
                <div class="type-desc">{{ TYPE_DESC[form.type] }}</div>
              </div>
              <template v-if="form.type === 'whole_site'">
                <div class="form-group">
                  <label class="form-label">最大递归深度 <span style="color:var(--c-hint);font-weight:400">1-8</span></label>
                  <input class="form-input" type="number" v-model.number="form.crawl.max_depth" min="1" max="8" />
                </div>
                <div class="form-group">
                  <label class="form-label">最大抓取页数 <span style="color:var(--c-hint);font-weight:400">1-2000</span></label>
                  <input class="form-input" type="number" v-model.number="form.crawl.max_pages" min="1" max="2000" />
                </div>
                <div class="form-group">
                  <label class="form-label">最小正文长度（字符）</label>
                  <input class="form-input" type="number" v-model.number="form.crawl.min_content_len" min="1" />
                </div>
                <div class="form-group full">
                  <div class="field-note" style="color:var(--c-hint);font-size:11.5px">整站递归安全上限：深度=BFS 层级；页数=本轮抓取预算；正文低于阈值的页面不产出但仍跟随其链接</div>
                </div>
              </template>
              <!-- 单轮抓取条数（v0.43）：列表/站点地图源逐源可设本轮从列表/站点地图发现多少详情 URL
                   就抓多少——默认/上限来自 GET /crawl/config（crawl_fetch_limit_default/ceiling，可配置）。 -->
              <template v-else-if="form.type === 'list_page' || form.type === 'sitemap'">
                <div class="form-group">
                  <label class="form-label">单轮抓取条数 <span style="color:var(--c-hint);font-weight:400">1-{{ fetchLimitMax }}</span></label>
                  <input class="form-input" type="number" v-model.number="form.fetch_limit" min="1" :max="fetchLimitMax" />
                  <div class="field-note" style="color:var(--c-hint);font-size:11.5px">本轮发现多少详情 URL 就抓多少（默认 {{ fetchLimitDefault }}）；列表页数仍按分页模板展开</div>
                </div>
              </template>
              <div class="form-group">
                <label class="form-label">User-Agent</label>
                <input class="form-input" v-model="form.user_agent" placeholder="留空则用默认真实 UA" :disabled="linkLocked" />
                <div v-if="linkLocked" class="lock-hint" style="margin-top:6px">
                  <span v-html="app.icons.link" style="opacity:.7;margin-right:5px;vertical-align:-2px"></span>
                  已归属站点：User-Agent 继承自站点档案「<b>{{ (selectedDs && selectedDs.name) || '该站点' }}</b>」，归属期间此输入不生效（去站点详情「访问风控」修改）。
                </div>
              </div>
              <div class="form-group full ds-link-block">
                <label class="form-label">
                  <span>归属站点 <span class="muted" style="font-weight:400">（站点台账）</span></span>
                  <span v-if="sourceApproved" class="sens-tag">敏感</span>
                </label>
                <div class="radio-row">
                  <label class="chk-row"><input type="radio" value="" v-model="form.link_mode" /> 不归属（独立站点，自填域名）</label>
                  <label class="chk-row"><input type="radio" value="linked" v-model="form.link_mode" /> 归属已有站点</label>
                </div>
                <template v-if="form.link_mode === 'linked'">
                  <SiteSelect v-model="form.data_source_id" :options="linkedOptions" style="margin-top:8px" />
                  <div v-if="selectedDs" class="lock-hint">
                    <span v-html="app.icons.link" style="opacity:.7;margin-right:5px;vertical-align:-2px"></span>
                    域名范围由站点决定：主域名 <b>{{ selectedDs.domain }}</b><template v-if="(selectedDs.extra_domains || []).length"> + 附加授权域名 {{ selectedDs.extra_domains.length }} 个</template>，归属后不可在本源修改（服务端强制；跨域域名去站点档案「附加授权域名」维护）；种子 / 接口真实请求域名须落在此范围内。
                  </div>
                  <div v-if="selectedDs && seedLinks.length" class="ds-seed-links">
                    <label v-for="u in seedLinks" :key="u.id" class="chk-row seed-link">
                      <input type="checkbox" :value="u.url" v-model="seedChecks" @change="onSeedCheck" />
                      <span class="mono" :title="u.url" style="max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ u.url }}</span>
                      <span v-if="u.url_desc" class="muted" style="flex:none">（{{ u.url_desc }}）</span>
                    </label>
                  </div>
                  <div v-else-if="selectedDs" class="field-note"
                       :style="{ color: disabledUrlCount ? 'var(--c-alert)' : 'var(--c-hint)', fontSize: '12px', marginTop: '6px' }">
                    {{ seedEmptyNote(selectedDs.urls, '或手动填写种子 URL。') }}
                  </div>
                </template>
              </div>
              <div class="form-group full" data-req="seeds">
                <label class="form-label"><span>种子 URL <span class="req">*</span>（每行一个，http/https）</span><span v-if="sourceApproved" class="sens-tag">敏感</span></label>
                <textarea class="form-textarea" :class="{ 'req-invalid': !!missing.seeds }" data-req="seeds-ctl" v-model="form.seeds" rows="2"
                          @input="missing.seeds = ''" placeholder="https://example.gov.cn/list" />
                <div v-if="missing.seeds" class="field-err">{{ missing.seeds }}</div>
              </div>
              <div class="form-group full">
                <label class="form-label"><span>授权域名（可留空=不限域名；每行一个）</span><span v-if="sourceApproved" class="sens-tag">敏感</span></label>
                <textarea class="form-textarea" :class="{ 'req-invalid': !!missing.allowed_domains }" :disabled="linkLocked"
                          data-req="domains-ctl" v-model="form.allowed_domains" rows="2" @input="missing.allowed_domains = ''"
                          placeholder="example.gov.cn（留空则不限）" />
                <div v-if="missing.allowed_domains" class="field-err">{{ missing.allowed_domains }}</div>
                <div v-if="linkLocked && linkedUnrestricted" class="lock-hint" style="margin-top:6px">
                  <span v-html="app.icons.link" style="opacity:.7;margin-right:5px;vertical-align:-2px"></span>
                  归属站点已开启<b>「不限制域名」</b>：本源可抓任意域名（本框留空 = 不限，属正常）。
                  要收回限制请到站点档案关闭该开关，或改用「不归属」手配。
                </div>
                <div v-else-if="linkLocked" class="lock-hint" style="margin-top:6px">
                  <span v-html="app.icons.link" style="opacity:.7;margin-right:5px;vertical-align:-2px"></span>
                  域名范围由归属站点决定（主域名 + 站点附加授权域名，本框为当前生效范围）；归属后不可在本源修改，改动请到站点档案「附加授权域名」。
                </div>
                <div v-else-if="!lst(form.allowed_domains).length" class="field-note" style="color:var(--c-required);font-size:12px;margin-top:6px">
                  <span v-html="app.icons.alert" style="opacity:.8;margin-right:4px;vertical-align:-2px"></span>
                  未设授权域名：爬取不限制域名。整站递归（whole_site）会跟随外链爬出主站，建议填写主域名。
                </div>
                <div v-if="blacklistOn && blacklistHits.length" class="field-note" style="color:var(--c-required);font-size:12px;margin-top:6px">
                  <span v-html="app.icons.alert" style="opacity:.8;margin-right:4px;vertical-align:-2px"></span>
                  命中全局域名黑名单：{{ blacklistHits.slice(0,3).join('、') }}<template v-if="blacklistHits.length>3"> 等 {{ blacklistHits.length }} 项</template>——无法创建/抓取。
                </div>
                <div v-else-if="blacklistOn" class="field-note" style="color:var(--c-hint);font-size:12px;margin-top:6px">
                  全局域名黑名单已启用（{{ _bl().length }} 个域），命中域将被拒绝。
                </div>
              </div>
              <div class="form-group">
                <label class="form-label chk-row" style="justify-content:flex-start;margin:0">
                  <input type="checkbox" v-model="form.respect_robots" /> 遵守 robots.txt
                </label>
              </div>
            </div>
          </div>
        </div>

        <div class="form-card wizard-page" v-show="activeStep === 1">
          <div class="form-card-head"><span class="num">②</span><b>抓取 &amp; 反爬</b></div>
          <div class="form-card-body">
            <div class="form-grid">

              <!-- B轮：已归属站点 → 传输字段只读继承站点档案 access（服务端剥离权威）；无归属 → §4.5 软提示 -->
              <div v-if="linkLocked" class="form-group full" style="margin-bottom:2px">
                <div class="lock-hint" style="margin:0">
                  <span v-html="app.icons.lock" style="opacity:.7;margin-right:5px;vertical-align:-2px"></span>
                  已归属站点「<b>{{ selectedDs.name }}</b>」：限速/超时/代理/渲染/TLS 兼容继承自该站点的访问风控，在此填写不生效——请到站点档案「访问风控」统一调整；下方 Cookies / 登录等会话凭据仍属本源，可正常配置。
                </div>
              </div>
              <div v-else class="form-group full" style="margin-bottom:2px">
                <div class="field-note" style="color:var(--c-hint);font-size:11.5px">
                  <span v-html="app.icons.link" style="opacity:.7;margin-right:4px;vertical-align:-2px"></span>
                  未归属站点：访问风控按本源配置；建议归属站点后统一由站点档案管理。
                </div>
              </div>

              <div class="form-group">
                <label class="form-label">限速 rate/min</label>
                <input class="form-input" type="number" min="1" :disabled="linkLocked" v-model.number="form.fetch.rate_per_min" />
              </div>
              <div class="form-group">
                <label class="form-label">超时（秒）</label>
                <input class="form-input" type="number" min="1" :disabled="linkLocked" v-model.number="form.fetch.timeout" />
              </div>
              <div class="form-group">
                <label class="form-label">重试次数</label>
                <input class="form-input" type="number" min="0" :disabled="linkLocked" v-model.number="form.fetch.retry" />
              </div>
              <div class="form-group full" v-if="isEdit && !linkLocked" style="margin-bottom:2px">
                <div class="field-note" style="color:var(--c-hint);font-size:11.5px">
                  <span v-html="app.icons.lock" style="opacity:.7;margin-right:4px;vertical-align:-2px"></span>
                  已配置的代理 / Cookies / 登录等凭据已隐藏，编辑时留空即保持不变；填入新值将覆盖。
                </div>
              </div>
              <div class="form-group">
                <label class="form-label">代理地址</label>
                <input class="form-input" v-model="form.fetch.proxy" :disabled="linkLocked" :placeholder="isEdit ? '留空=保持不变（已配置代理已隐藏）' : 'http://host:port（留空=直连）'" />
              </div>
              <div class="form-group full">
                <label class="form-label">代理池（每行一个）</label>
                <textarea class="form-textarea" v-model="form.fetch.proxies" rows="1" :disabled="linkLocked" :placeholder="isEdit ? '留空=保持不变（已配置代理池已隐藏）' : 'http://p1:port\nhttp://p2:port'" />
              </div>
              <div class="form-group">
                <label class="form-label">JS 渲染</label>
                <input class="form-input" v-model="form.fetch.render" :disabled="linkLocked" placeholder="playwright（留空=不渲染）" />
              </div>
              <!-- 渲染范围：只在开了渲染时才出现（关着渲染时没有所指）。归属站点后随站点档（linkLocked），
                   与 render 同一条权威链——站点决定的不止"开不开渲染"，还有"渲染到哪些页"。 -->
              <div class="form-group full" v-if="(form.fetch.render || '').trim()">
                <label class="form-label">渲染范围</label>
                <select class="form-select" v-model="form.fetch.render_scope" :disabled="linkLocked">
                  <option value="all">全部页面（列表 + 详情）</option>
                  <option value="list_only">仅列表页（详情走静态，更快）</option>
                </select>
                <div class="field-note" style="font-size:11.5px;color:var(--c-hint);margin-top:2px">
                  列表由 JS 取数、正文是静态文章页的站点选「仅列表页」：详情页不再开浏览器，并恢复并发抓取。
                </div>
              </div>
              <div class="form-group">
                <label class="form-label">渲染等待(s)</label>
                <input class="form-input" type="number" min="0" max="30" step="1" v-model.number="form.fetch.render_wait"
                       title="浏览器渲染（render=playwright）截帧前最多等 N 秒让 JS 异步数据灌入 DOM（有界 networkidle，页面提前空闲立即返回）；0=关闭稳定化；默认 15（坏网络/慢接口可再调大至 30）" />
              </div>
              <div class="form-group full">
                <div class="incr-row">
                  <label class="toggle" :class="{ disabled: linkLocked }"
                         :title="linkLocked ? '已归属站点：该开关随站点档案「访问风控」，此处只读' : '老式服务端（多为旧 IIS）不支持 RFC 5746 安全重协商，新版 OpenSSL 会直接拒绝握手（报错 UNSAFE_LEGACY_RENEGOTIATION_DISABLED）。开启后仅放宽首次握手，证书与域名校验不变。'">
                    <input type="checkbox" v-model="form.fetch.legacy_tls" :disabled="linkLocked" />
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
              <div class="form-group full">
                <label class="form-label">静态 Cookies（JSON 对象）</label>
                <textarea class="form-textarea" :class="{ 'req-invalid': !!missing.cookies }" data-req="cookies-ctl" v-model="form.fetch.cookies" rows="2"
                          @input="missing.cookies = ''" :placeholder='isEdit ? "留空=保持不变（已配置 Cookies 已隐藏）" : "{\"sessionid\":\"abc123\"}"' />
                <div v-if="missing.cookies" class="field-err">{{ missing.cookies }}</div>
              </div>
              <div class="form-group full">
                <label class="form-label">自定义请求头（JSON 对象）</label>
                <textarea class="form-textarea" :class="{ 'req-invalid': !!missing.headers }" data-req="headers-ctl" v-model="form.fetch.headers" rows="2"
                          @input="missing.headers = ''" :placeholder='isEdit ? "留空=保持不变（已配置请求头已隐藏）" : "{\"X-Api-Token\":\"abc123\"}"' />
                <div v-if="missing.headers" class="field-err">{{ missing.headers }}</div>
                <div class="field-note" style="color:var(--c-hint);font-size:11.5px">Authorization / Cookie / API Key 等凭据头不回显；留空则保持已配置值不变</div>
              </div>
              <div class="form-group">
                <label class="form-label">登录地址 URL</label>
                <input class="form-input" v-model="form.fetch.login_url" :placeholder="isEdit ? '留空=保持不变（已配置登录地址已隐藏）' : 'https://…/login'" />
              </div>
              <div class="form-group full">
                <label class="form-label">登录表单字段（JSON 对象）</label>
                <textarea class="form-textarea" :class="{ 'req-invalid': !!missing.login_form }" data-req="login-form-ctl" v-model="form.fetch.login_form" rows="2"
                          @input="missing.login_form = ''" :placeholder='isEdit ? "留空=保持不变（已配置登录表单已隐藏）" : "{\"username\":\"u\",\"password\":\"p\"}"' />
                <div v-if="missing.login_form" class="field-err">{{ missing.login_form }}</div>
              </div>
            </div>
          </div>
        </div>

        <div class="form-card wizard-page" v-show="activeStep === 2">
          <div class="form-card-head"><span class="num">③</span><b>解析</b></div>
          <div class="form-card-body">
            <!-- v0.50.1 站点解析规则出处（跨站装配源）：**只读说明 + 置顶高亮**，无需任何手动刷新 ——
                 运行时（runner / 合规 / 试抓预览）由 effective_source 按种子域名向站点台账实时取规则，
                 站点改了即时生效；存库的 parse_rules 只是台账读不到时的兜底副本（保存时同步为当下派生值）。 -->
            <div class="rp-block" v-if="showRulePanel">
              <div class="rp-title">
                <span v-html="app.icons.link" class="lph-ico"></span>
                站点解析规则 <span class="rp-tag">跨站装配源 · 运行时按站点台账实时派生 · 当前 {{ shownRules.length }} 条</span>
              </div>
              <div class="field-note" style="color:var(--c-hint);font-size:11.5px">
                本源无归属，解析不写死在这里：运行时按<b>种子域名</b>归属到站点，取该站「解析默认」为该域兜底，
                该站被选种子若挂了<b>入口链接独立解析</b>则只作用于<b>那一条</b>链接（URL 精确命中，不波及其它种子）；
                两者都按 URL 生效、盖过下方解析卡的源级配置。<b>站点档案改完即时生效，无需回来刷新或重建源</b>；
                下方为当下派生结果（只读），出处是「站点档案 → 编辑 → 解析默认 / 入口链接 → 独立解析」。
              </div>
              <div class="rp-list" v-if="shownRules.length">
                <div class="rp-row" v-for="(r, i) in shownRules" :key="i">
                  <span class="rp-dom mono">{{ ruleHeadOf(r) }}</span>
                  <span class="rp-sum">{{ ruleSummary(r.parse) }}</span>
                  <span v-if="r._ovr.length" class="rp-ovr"
                        :title="'运行时这几项以本条站点规则为准，下方解析卡的源级同键不生效'">
                    ⚠ 盖过源级：{{ r._ovr.join('、') }}
                  </span>
                </div>
              </div>
              <div class="field-note" style="color:var(--c-hint);font-size:11.5px" v-else>
                可归因站点都还没配解析 —— 本源种子落回下方解析卡的源级配置；去站点档案配好「解析默认」后自动生效。
              </div>
              <div class="rp-foot">
                <span class="rp-scope">可归因站点 {{ ruleSites.length }} 个（按种子域名匹配站点授权范围）</span>
              </div>
            </div>
            <!-- v0.50.1 台账解析继承提示（同快捷屏）：本卡是兜底层，站点台账逐键覆盖它 -->
            <div v-if="ledgerParseHint" class="lock-hint ledger-parse-hint">
              <span v-html="app.icons.link" class="lph-ico"></span>
              解析继承自站点台账「<b>{{ ledgerParseHint.name }}</b>」：站点解析默认 {{ ledgerParseHint.pdN }} 项<template v-if="ledgerParseHint.poN"> · 入口链接独立解析 {{ ledgerParseHint.poN }} 条</template>。
              台账层在合规检查与运行时按「入口覆盖 &gt; 站点默认 &gt; 本源级」逐键生效——本表单解析卡只是兜底，<b>留空不代表不解析</b>；要改台账去「站点档案 → 编辑 → 解析默认 / 入口链接」。
            </div>
            <div class="form-grid">

              <div class="form-group full">
                <label class="form-label">条目选择器</label>
                <input class="form-input" :class="{ 'is-bad': selLint.errors.selector }" v-model="form.parse.selector" placeholder="CSS 或 XPath（// 开头）" />
                <SelectorVerifyButton :draft="verifyDraft" field-key="selector" :value="form.parse.selector" />
                <div class="field-note" style="color:var(--c-hint);font-size:11.5px">如 ul.list li.item a · 或 //a[contains(@class,'item')]</div>
                <div v-if="selLint.errors.selector" class="sel-hint" :class="{ warn: selLint.errors.selector.ok }">{{ selLint.errors.selector.message }}</div>
              </div>
              <div class="form-group full">
                <label class="form-label">分页选择器</label>
                <input class="form-input" v-model="form.parse.pagination" placeholder="如 a.next · page/{n} · index_{n-1}.html（留空=单页）" />
                <!-- 配置期预览（v0.64）：判定走后端，前端只渲染（不自己算展开 —— 单一事实源）。
                     种子取第一条（引擎的编号模板也只对种子生效），与「最大抓取列表页」同预算口径。 -->
                <PaginationPreview :seed="lst(form.seeds)[0] || ''" :template="form.parse.pagination"
                                   :max-pages="Number(form.parse.max_pages) || null" />
                <div class="field-note" style="color:var(--c-hint);font-size:11.5px"><strong>偏移 K 怎么定</strong>：看站点<strong>第 2 页</strong> URL 里的数字 X，则 <strong>K = 2 − X</strong>（第 2 页是 <code>index_2.html</code> → 写 <code>{n}</code>；是 <code>index_1.html</code> → 写 <code>{n-1}</code>；是 <code>index_0.html</code> → 写 <code>{n-2}</code>）。种子 URL 恒算第 1 页。三种形态：① <code>page/{n}</code> 相对模板——种子是目录（<code>/</code> 结尾）时拼在其后；种子带文件名时<strong>替换文件名</strong>（如 <code>index_{n-1}.html</code> 配种子 <code>…/index.html</code> → 第 2 页 <code>index_1.html</code>）；填 <code>http://</code>/<code>https://</code> 开头的<strong>绝对 URL</strong>则整条替换；②「下一页」链接的 CSS/XPath（如 <code>a.next</code>）逐页跟随；③ JSON 列表接口的页码藏在 URL 参数里时，填该参数的 JSON 片段（如 <code>{"pageNo":{n},"pageSize":15}</code>，也可 <code>"paramJson":{"pageNo":{n},"pageSize":15}</code>）——引擎原位改写种子 URL 的 <code>paramJson</code> 值翻页，其余参数保留。页码占位 <code>{n}</code> 可带偏移 <code>{n-1}</code>（种子算第 1 页，写裸 <code>n</code> 也可）</div>
              </div>
              <div class="form-group full" v-if="form.type === 'list_page'">
                <label class="form-label">最大抓取列表页 <span style="color:var(--c-hint);font-weight:400">1-{{ listPagesMax }}</span></label>
                <input class="form-input" type="number" v-model.number="form.parse.max_pages" min="1" :max="listPagesMax" :placeholder="'默认 ' + listPagesDefault + ' · 含种子页'" />
                <div class="field-note" style="color:var(--c-hint);font-size:11.5px">单轮最多抓的列表页数（含种子页，整轮预算）；编号模板与「下一页」跟随共用此上限，到空页 / 404 自然提前停</div>
              </div>
              <!-- 内容提取配置（v0.51 合并）：此前「内容选择器」在列表区、「标题选择器」与「要不要标题/正文」
                   的开关又分居两块、中间还夹着别的配置 —— 「填了选择器却不生效」极难自查（实测踩过：用户
                   以为不勾选 = 改用自定义选择器，结果选择器整段不执行）。现把「要不要 / 怎么抽 / 留空怎么办」
                   收进同一行。
                   默认字段与自定义字段**刻意不并成一张表**：title/content 是保留名（三层静默丢弃）、
                   无类型、带回退链，且「正文」关掉会改变产出语义（每 URL 恒出一行 + 关正文 hash 去重），
                   与普通字段不是同一类东西 —— 并表等于把「字段」和「产出阶段」混为一谈。 -->
              <div class="form-group full ce-block">
                <label class="form-label">内容提取配置 <span style="color:var(--c-hint);font-weight:400">（默认字段每页固定输出 · 自定义字段按详情页 HTML 逐条抽）</span></label>

                <div class="ce-sub">默认字段</div>
                <div class="ce-head">
                  <span>启用</span><span>字段</span><span>选择器（CSS 或 XPath）</span><span>留空时</span>
                </div>
                <div class="ce-row" v-if="form.type !== 'api'">
                  <label class="ce-chk" title="取消后标题恒为空，标题选择器不再执行"><input type="checkbox" v-model="form.parse.include_title" /></label>
                  <span class="ce-name">标题</span>
                  <input class="form-input mono" :class="{ 'is-bad': selLint.errors.title_selector }" v-model="form.parse.title_selector" placeholder="留空 = 自动取 &lt;title&gt;" />
                  <span class="ce-fb">自动取 <code>&lt;title&gt;</code> → 首个 h1</span>
                  <SelectorVerifyButton class="sel-verify-row" :draft="verifyDraft" field-key="title_selector" :value="form.parse.title_selector" />
                  <!-- 跨列占满整行（.ce-row 是 4 列 grid）→ 提示紧跟本行 -->
                  <div v-if="selLint.errors.title_selector" class="sel-hint" :class="{ warn: selLint.errors.title_selector.ok }">{{ selLint.errors.title_selector.message }}</div>
                </div>
                <div class="ce-row">
                  <label class="ce-chk" title="取消后每页仍产出一条、正文留空（附件照常下载、照常交付原件）"><input type="checkbox" v-model="form.parse.include_content" /></label>
                  <span class="ce-name">正文</span>
                  <input v-if="form.type !== 'api'" class="form-input mono" :class="{ 'is-bad': selLint.errors.content_selector }" v-model="form.parse.content_selector" placeholder="留空 = 整页正文" />
                  <span v-else class="ce-na">接口返回体原文</span>
                  <span class="ce-fb" v-if="form.type !== 'api'">整页兜底（含导航 / 页脚）</span>
                  <span class="ce-fb" v-else>无选择器可配</span>
                  <SelectorVerifyButton v-if="form.type !== 'api'" class="sel-verify-row" :draft="verifyDraft" field-key="content_selector" :value="form.parse.content_selector" />
                  <div v-if="selLint.errors.content_selector" class="sel-hint" :class="{ warn: selLint.errors.content_selector.ok }">{{ selLint.errors.content_selector.message }}</div>
                </div>
                <!-- Jpage 政务模板：列表数据在页面 `<script type="text/xml">` 的内嵌 XML 里，原始 HTML 没有
                     列表 DOM，静态模式下用户看到的选择器恒 0 命中。自动 = 特征匹配后派生虚拟列表文档再交给
                     条目选择器；留「关闭」是因为自动识别一旦误判，用户否则没有任何自救手段。 -->
                <div class="ce-jpage" v-if="form.type === 'list_page'">
                  <label class="form-label">Jpage 内嵌列表
                    <span style="color:var(--c-hint);font-weight:400">（政务模板：列表在页面内嵌 XML 里）</span>
                  </label>
                  <select class="form-select" v-model="form.parse.embedded_list">
                    <option value="auto">自动识别（推荐）</option>
                    <option value="off">关闭（按原始 HTML 解析）</option>
                  </select>
                </div>
                <!-- 附件正文（v0.63）：字段体已抽到本卡下方**独立的**「附件正文」虚线块（v0.65），
                     与台账层共用 AttachmentFields.vue。原先是塞在这里的一节，与 默认字段 / 自定义字段
                     挤在同一个虚线块内 —— 它讲的是「正文从哪来」，本来就该自成一格。 -->
                <!-- v0.53 逐键「被站点接管」：优先级是「入口 > 站点 > 源级，按键无条件覆盖」，源级随时
                     可能整项不生效。此处把运行时**实际用的那个值**和它的出处摊在用户改值的正下方 ——
                     此前只显示源级自己填的值，改完不生效只能靠猜（2026-09-11 真故障的可见性根因）。
                     附件三键的徽标行随字段一起搬到了下方那块（OVR_ROW_KEYS_ATTACH）。 -->
                <template v-for="k in OVR_ROW_KEYS_MAIN" :key="k">
                  <div v-if="form.type !== 'api' && overrideKeys[k]" class="ce-ovr"
                       :class="{ strong: overrideKeys[k].changed }">
                    <span class="ce-ovr-tag">{{ PARSE_KEY_LABELS[k] }}</span>
                    <span>运行时实际用</span>
                    <template v-for="(x, i) in overrideKeys[k].values" :key="i">
                      <span v-if="i" class="ce-ovr-sep">；</span><code>{{ ovrDisplay(k, x.v) }}</code><span class="ce-ovr-from">（{{ x.from }}）</span>
                    </template>
                    <span v-if="overrideKeys[k].changed" class="ce-ovr-bad">&#12288;源级此处填的「{{ overrideKeys[k].mine || '（空）' }}」运行时<strong>不生效</strong></span>
                    <span v-else class="ce-ovr-fb">（与源级同值，当前无影响）</span>
                  </div>
                </template>
                <div v-if="overrideNote" class="ce-ovr-note">
                  ⚠ 本卡 {{ overrideNote.n }} 项被站点台账接管且与源级取值不同：{{ overrideNote.labels.join('、') }}
                  —— 运行时以站点档案为准，改上面这几行<strong>不生效</strong>（出处见各行；要改去「站点档案 → 编辑 → 解析默认 / 入口链接」）。
                </div>
                <!-- v0.54 反向说明：同域站点存在 ≠ 会被接管。无归属源未启用台账解析时明确写出「不受影响」，
                     免得用户看到站点档案里同名域配了解析，就以为自己填的源级选择器白填了。中性色，非警告。 -->
                <div v-if="ledgerIdleNote" class="ce-ledger-note">
                  站点台账里有同域站点「{{ ledgerIdleNote.join('、') }}」，但本源<strong>未</strong>启用「按站点台账解析」，
                  本表选择器<strong>不会被它覆盖</strong>（该站点并非本源的归属站点，仅域名相同）。
                </div>
                <div class="ce-note" :class="{ off: flagsOff }">{{ extractFlagNote }}</div>

                <template v-if="form.type !== 'api'">
                  <div class="ce-sub ce-sub-t">自定义字段 <span class="ce-sub-h">（可选 · 多字段完全自定义）</span></div>
                  <div class="field-note" style="color:var(--c-hint);font-size:11.5px">详情页 HTML 按 CSS/XPath 逐条抽字段；类型决定落库列：VARCHAR 限长超长截断、DECIMAL 精确小数、INT 紧凑整列，其余非法值自动置空、该行保留</div>
                  <div class="pf-head" v-if="(form.parse.fields || []).length">
                    <span>字段名</span><span>类型</span><span>抽取规则（CSS 或 XPath，// 开头）</span>
                  </div>
                  <template v-for="(f, i) in form.parse.fields" :key="i">
                    <div class="pf-row">
                      <input class="form-input" :class="{ 'is-bad': parseFieldNameIssues[i] }" v-model="f.name" placeholder="如 author / time" />
                      <div class="pf-typecell">
                        <select class="form-select pf-type" v-model="f.type" @change="onFieldTypeChange(f)"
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
                      <input class="form-input" :class="{ 'is-bad': parseFieldSelIssues[i] }" v-model="f.selector" placeholder="CSS 或 XPath（// 开头）" />
                      <button type="button" class="pf-del" title="删除该字段" @click="removeParseField(i)">×</button>
                    </div>
                    <SelectorVerifyButton class="sel-verify-row" :draft="verifyDraft" :field-key="`fields.${i}`" :value="f.selector" />
                    <div v-if="parseFieldNameIssues[i]" class="pf-rowerr">{{ parseFieldNameIssues[i] }}</div>
                    <!-- 与字段名红字**分行**：两者结论不同、级别也可能不同（名=必错，选择器=可仅为警告） -->
                    <div v-if="parseFieldSelIssues[i]" class="sel-hint" :class="{ warn: parseFieldSelIssues[i].ok }">{{ parseFieldSelIssues[i].message }}</div>
                  </template>
                  <button type="button" class="pf-add" @click="addParseField">＋ 添加字段</button>
                </template>
              </div>

              <!-- 附件正文：与上方「内容提取配置」**并列**的第二块虚线块（v0.65）。
                   刻意独立成块而非留在上一块内 —— 它讲的是「正文从哪来」（只在正文以 PDF/Word
                   发布时才生效），与「抽哪些字段」是两件事。字段体与台账层共用 AttachmentFields.vue，
                   容器类与「内容提取配置」逐字对齐，不新增 CSS。 -->
              <div class="form-group full ce-block" v-if="form.type !== 'api'">
                <label class="form-label">附件正文 <span style="color:var(--c-hint);font-weight:400">（详情页正文是 PDF/Word 文档时，下载并抽文本）</span></label>
                <!-- 附件三键的「被站点接管」徽标行随字段一起搬过来：它们说的就是这三个键运行时实际用什么，
                     摊在用户改值的正下方才有意义（判定同上方，见 OVR_ROW_KEYS_MAIN 处的注释）。 -->
                <template v-for="k in OVR_ROW_KEYS_ATTACH" :key="k">
                  <div v-if="overrideKeys[k]" class="ce-ovr"
                       :class="{ strong: overrideKeys[k].changed }">
                    <span class="ce-ovr-tag">{{ PARSE_KEY_LABELS[k] }}</span>
                    <span>运行时实际用</span>
                    <template v-for="(x, i) in overrideKeys[k].values" :key="i">
                      <span v-if="i" class="ce-ovr-sep">；</span><code>{{ ovrDisplay(k, x.v) }}</code><span class="ce-ovr-from">（{{ x.from }}）</span>
                    </template>
                    <span v-if="overrideKeys[k].changed" class="ce-ovr-bad">&#12288;源级此处填的「{{ overrideKeys[k].mine || '（空）' }}」运行时<strong>不生效</strong></span>
                    <span v-else class="ce-ovr-fb">（与源级同值，当前无影响）</span>
                  </div>
                </template>
                <AttachmentFields v-model="form.parse" :lint-error="selLint.errors.attachment_selector" :verify-draft="verifyDraft" />
              </div>

              <template v-if="form.type === 'list_page'">
                <div class="form-group full">
                  <label class="form-label">列表数据路径 <span style="color:var(--c-hint);font-weight:400">（可选 · JSON 接口源）</span></label>
                  <input class="form-input" v-model="form.parse.data_path" placeholder="如 data（留空 = 接口根即数组）" />
                  <!-- 「JSONP 的回调函数名不算路径」这句是**必须**的：占位符原先写「如 result.data」，
                       用户照抄到 `…?callback=result` 的接口上 → result 根本不是字段 → 0 命中 →
                       自动检查只报「路径/字段名可能不匹配」。2026-09-14 吉林省公安厅即此。 -->
                  <div class="field-note" style="color:var(--c-hint);font-size:11.5px">列表源若为返回 <b>条目数组</b> 的 JSON 接口：填条目数组路径 + 下方 URL 字段，即可替代条目选择器抽详情链接。接口是 <code>callback({...})</code> 这种 <b>JSONP</b> 形态的也照填，外壳自动剥掉 —— 但<b>回调函数名不算路径</b>（<code>?callback=result</code> 里的 <code>result</code> 是 URL 参数，不是响应字段）</div>
                </div>
                <div class="form-group full">
                  <label class="form-label">条目 URL 字段 <span style="color:var(--c-hint);font-weight:400">（可选 · 默认 url）</span></label>
                  <input class="form-input" v-model="form.parse.url_field" placeholder="url" />
                  <div class="field-note" style="color:var(--c-hint);font-size:11.5px">「该路径是 HTML 片段」开启时此项忽略（下方勾选）</div>
                </div>
                <div class="form-group full">
                  <label class="pf-flag-box" :title="'勾选：data_path 指向的字段内容是一段 HTML（异步 CMS 列表壳），引擎把它当 HTML、用「条目选择器」二次抽详情链接'">
                    <input type="checkbox" v-model="form.parse.html_under_json" />
                    <span class="pf-flag-name" style="font-weight:500">该路径是 HTML 片段（非数组）</span>
                  </label>
                  <div class="field-note" style="color:var(--c-hint);font-size:11.5px;margin-top:2px">勾选后：引擎把「列表数据路径」字段的内容当 HTML，用上方「条目选择器」（如 <code>li a.fl</code>）抽详情链接 —— 异步 CMS 列表接口常见：响应 <code>{"data":{"html":"…条目…"}}</code>；翻页看页码位置：直接拼在 URL 上就填 <code>?pageNo={n}</code>，藏在某个 query 参数（如 <code>paramJson</code>）里就填该参数的 JSON 片段（见下方「分页选择器」说明第③种）</div>
                </div>
                <!-- 直连 POST 列表接口（v0.67）：列表页零 <a href>（Vue/React 点击导航）、数据只能
                     POST 拿到时用。种子 URL 就是接口地址，页码放请求体里 —— 详情页照常静态抓。 -->
                <div class="form-group full">
                  <label class="form-label">请求方法 <span style="color:var(--c-hint);font-weight:400">（可选 · 默认 GET）</span></label>
                  <!-- 请求形态的「被站点接管」徽标行：与附件那组同一口径（见 OVR_ROW_KEYS_ATTACH），
                       摊在用户改值的正下方 —— 台账层声明 POST 同样按键无条件盖掉源级。 -->
                  <template v-for="k in OVR_ROW_KEYS_REQ" :key="k">
                    <div v-if="overrideKeys[k]" class="ce-ovr" :class="{ strong: overrideKeys[k].changed }">
                      <span class="ce-ovr-tag">{{ PARSE_KEY_LABELS[k] }}</span>
                      <span>运行时实际用</span>
                      <template v-for="(x, i) in overrideKeys[k].values" :key="i">
                        <span v-if="i" class="ce-ovr-sep">；</span><code>{{ ovrDisplay(k, x.v) }}</code><span class="ce-ovr-from">（{{ x.from }}）</span>
                      </template>
                      <span v-if="overrideKeys[k].changed" class="ce-ovr-bad">&#12288;源级此处填的「{{ overrideKeys[k].mine || '（空）' }}」运行时<strong>不生效</strong></span>
                      <span v-else class="ce-ovr-fb">（与源级同值，当前无影响）</span>
                    </div>
                  </template>
                  <select class="form-select" v-model="form.parse.request_method">
                    <option value="GET">GET（普通页面 / 接口）</option>
                    <option value="POST">POST 直连（接口只答 POST）</option>
                  </select>
                  <div class="field-note" style="color:var(--c-hint);font-size:11.5px">列表页<strong>渲染后仍没有任何链接</strong>、数据是页面 JS 另发一个 POST 接口拿的（政务站常见）→ 把<b>接口地址填成种子</b>、这里选 POST、请求体填接口参数</div>
                </div>
                <div class="form-group full" v-if="postDirect">
                  <label class="form-label">请求体 <span style="color:var(--c-hint);font-weight:400">（POST 必填 · JSON）</span></label>
                  <textarea class="form-input mono" :class="{ 'is-bad': missing.request_body }" data-req="request-body-ctl"
                            rows="4" spellcheck="false" v-model="form.parse.request_body"
                            placeholder='{"pageNo":{n},"pageSize":20}'></textarea>
                  <div class="field-note" style="color:var(--c-hint);font-size:11.5px">从浏览器 DevTools → Network 里那条列表请求的 <b>Payload</b> 抄过来。页码占位 <code>{n}</code>（可带偏移 <code>{n-1}</code>）写在值里即可 —— 此时<b>翻页由请求体驱动、种子 URL 恒定</b>，上方「分页选择器」留空；接口翻到底时返回空列表，引擎自动停。⚠️ 该种子会<b>强制静态</b>（渲染只发 GET，对它无效）</div>
                  <div class="field-note" style="color:var(--c-bad,#c0392b);font-size:11.5px" v-if="!form.parse.request_body.trim()">请求体为空 —— POST 打不出去，引擎会退回 GET</div>
                </div>
                <!-- 条目链接由 JS 生成（v0.85）：锚点写成 `<a href="javascript:toXxs('<hex>')">`（真 URL 由
                     页内 JS 拼），普通抽取把整条丢弃 —— 而合规只看「选择器命中几个元素」，
                     于是**审批通过、实跑产出 0 行**。两个键把真 URL 从锚点属性里取回来。 -->
                <div class="form-group full">
                  <label class="form-label">链接正则 <span style="color:var(--c-hint);font-weight:400">（可选 · 条目链接写在锚点 JS 里时用）</span></label>
                  <!-- 「被站点接管」徽标行（与附件/请求形态同口径）：台账层声明同键会按键无条件盖掉源级，
                       摊在用户改值的正下方。 -->
                  <template v-for="k in OVR_ROW_KEYS_LINKURL" :key="k">
                    <div v-if="overrideKeys[k]" class="ce-ovr" :class="{ strong: overrideKeys[k].changed }">
                      <span class="ce-ovr-tag">{{ PARSE_KEY_LABELS[k] }}</span>
                      <span>运行时实际用</span>
                      <template v-for="(x, i) in overrideKeys[k].values" :key="i">
                        <span v-if="i" class="ce-ovr-sep">；</span><code>{{ ovrDisplay(k, x.v) }}</code><span class="ce-ovr-from">（{{ x.from }}）</span>
                      </template>
                      <span v-if="overrideKeys[k].changed" class="ce-ovr-bad">&#12288;源级此处填的「{{ overrideKeys[k].mine || '（空）' }}」运行时<strong>不生效</strong></span>
                      <span v-else class="ce-ovr-fb">（与源级同值，当前无影响）</span>
                    </div>
                  </template>
                  <input class="form-input mono" v-model="form.parse.link_url_regex" placeholder="如 toXxs\('([0-9a-f]+)'\)" />
                  <div class="field-note" style="color:var(--c-hint);font-size:11.5px">在锚点的 <code>href</code> / <code>onclick</code> / <code>data-url</code> 属性值上搜一次（<b>顺序即优先级，首个命中即胜</b>），<b>恰好 1 个捕获组</b>；没命中的锚点照常按普通 href 抽 —— 同页混着两种条目也不会丢行</div>
                </div>
                <div class="form-group full">
                  <label class="form-label">链接 URL 模板 <span style="color:var(--c-hint);font-weight:400">（可选 · 与正则成对）</span></label>
                  <input class="form-input mono" v-model="form.parse.link_url_template" placeholder="如 /shga/wzXxfbGj/detail?pa={1}" />
                  <div class="field-note" style="color:var(--c-hint);font-size:11.5px">用捕获组 1 填 <code>{1}</code> 得到详情页 URL。<b>必须以 <code>/</code> 或 <code>http(s)://</code> 开头</b> —— 裸相对路径（如 <code>wzXxfbGj/detail?pa={1}</code>）会拼出重复的路径段，保存前会被拦下</div>
                  <!-- 输入框旁就地体检：判定全在后端（与引擎运行时同一份判据），前端只渲染；
                       两键都没填时整块不渲染（默认路径本就如此）。 -->
                  <LinkUrlPreview :regex="form.parse.link_url_regex" :template="form.parse.link_url_template" />
                </div>
              </template>
            </div>
          </div>
        </div>

        <div class="form-card wizard-page" v-show="activeStep === 3">
          <div class="form-card-head"><span class="num">④</span><b>调度 &amp; 入库</b></div>
          <div class="form-card-body">
            <div class="form-grid">

              <div class="form-group">
                <label class="form-label">调度类型</label>
                <select class="form-select" v-model="form.schedule.type">
                  <option value="daily">每天定时</option>
                  <option value="cron">cron 表达式</option>
                  <option value="manual">仅手动抓取</option>
                </select>
              </div>
              <div class="form-group" v-if="form.schedule.type === 'daily'">
                <label class="form-label">每天时刻（时）</label>
                <input class="form-input" type="number" v-model.number="form.schedule.hour" min="0" max="23" />
              </div>
              <div class="form-group" v-else-if="form.schedule.type === 'cron'">
                <label class="form-label">cron 表达式</label>
                <input class="form-input" v-model="form.schedule.cron" placeholder="0 8 * * *" />
                <div class="cron-preview" v-if="cronPreview" :class="{ bad: !cronPreview.ok }">
                  <span v-html="app.icons.clock" style="opacity:.6;margin-right:4px;vertical-align:-2px"></span>
                  {{ cronPreview.description }}
                  <template v-if="cronPreview.ok && cronPreview.next.length"> · 下次 {{ cronPreview.next.join('，') }}</template>
                </div>
              </div>
              <div class="form-group full" style="margin-top:-2px">
                <div class="field-note" style="color:var(--c-hint);font-size:12px">
                  <span v-html="app.icons.clock" style="opacity:.6;margin-right:4px;vertical-align:-2px"></span>
                  定时调度已启用：后端每分钟检查，daily / cron 命中即自动触发抓取并落库（任务记录在「抓取任务」可查）。
                </div>
              </div>
              <!-- 持续增量 + 监控频率（v0.34）：增量只对能「发现新 URL」的列表/站点地图源生效 -->
              <div class="form-group full" v-if="form.type === 'list_page' || form.type === 'sitemap'">
                <div class="incr-row">
                  <label class="toggle"
                         :title="form.incremental ? '已开：每轮只抓「已见基线」之外的新 URL' : '已关：每轮全量重抓列表内所有详情'">
                    <input type="checkbox" v-model="form.incremental" />
                    <span class="slider"></span>
                  </label>
                  <div class="incr-text">
                    <b>增量模式：只抓新增 URL</b>
                    <div class="field-note" style="color:var(--c-hint);font-size:11.5px">每轮仍抓列表页/解析站点地图，只对「已见基线」之外的新详情发请求；基线随运行自动累积，可在详情页重置</div>
                  </div>
                </div>
              </div>
              <!-- 正文压缩加密落库（v0.41）：正文 text 长字段落库前 zlib 压缩 + AES-256-GCM 加密 -->
              <div class="form-group full">
                <div class="incr-row">
                  <label class="toggle"
                         title="已开：content 与 text 型自定义字段落库前压缩加密，库内不存明文正文，正文不再可被 SQL 检索">
                    <input type="checkbox" v-model="form.content_crypt" />
                    <span class="slider"></span>
                  </label>
                  <div class="incr-text">
                    <b>正文压缩加密落库</b>
                    <div class="field-note" style="color:var(--c-hint);font-size:11.5px">content 与 text 型自定义字段落库前 zlib 压缩 + AES-256-GCM 加密（体积更小、库内无明文正文），<span style="color:var(--c-warn,#b8860b)">正文不再可被 SQL/NL2SQL 检索</span>；varchar/int/date 等结构化字段保持明文可查。密钥环境变量 CRAWL_CONTENT_ENCRYPTION_KEY（未配回退 jwt 派生，生产建议独立设置）</div>
                  </div>
                </div>
              </div>
              <div class="form-group full" style="margin-top:-2px">
                <label class="form-label">监控频率 <span style="color:var(--c-hint);font-weight:400">（一键设 cron 短间隔调度 · 适合增量源持续盯新增）</span></label>
                <div class="freq-chips">
                  <button v-for="f in freqPresets" :key="f.expr" type="button"
                          class="freq-chip" :class="{ active: freqActive(f) }"
                          @click="applyFreq(f.expr)">{{ f.label }}</button>
                </div>
              </div>
              <div class="form-group">
                <label class="form-label">原始数据保留（天）</label>
                <input class="form-input" type="number" v-model.number="form.raw_retention_days" min="1" />
              </div>
            </div>
          </div>
        </div>

        <div class="form-card wizard-page" v-show="activeStep === 4">
          <div class="form-card-head"><span class="num">⑤</span><b>输出配置（去向）<span v-if="sourceApproved" class="sens-tag">敏感</span></b></div>
          <div class="form-card-body">
            <div class="form-grid">

              <div class="form-group full">
                <label class="form-label"><span>产出去向 <span class="req">*</span></span></label>
                <div class="mode-seg" role="radiogroup" aria-label="产出去向">
                  <button type="button" class="mode-pill" :class="{ active: form.output.mode === 'none' }" @click="form.output.mode = 'none'">不落库</button>
                  <button type="button" class="mode-pill" :class="{ active: form.output.mode === 'db' }" @click="form.output.mode = 'db'">落库到数据库</button>
                  <button type="button" class="mode-pill" :class="{ active: form.output.mode === 'file' }" @click="form.output.mode = 'file'">输出到文件</button>
                </div>
                <div v-if="form.output.mode === 'none'" class="field-note" style="color:var(--c-hint);font-size:12px;margin-top:6px">
                  <span v-html="app.icons.clock" style="opacity:.6;margin-right:4px;vertical-align:-2px"></span>
                  每次抓取不写数据库，产出行留存快照（保留 {{ snapshotTtlText }}）；跑完后可在「抓取任务」里推送落库或导出文件，也可改回自动落库。
                </div>
              </div>

              <template v-if="form.output.mode === 'db'">
                <div class="form-group full">
                  <label class="form-label">写入目标 <span v-if="sourceApproved" class="sens-tag">敏感</span></label>
                  <div class="out-target-seg" role="radiogroup" aria-label="写入目标">
                    <button type="button" class="out-target-pill" :class="{ active: !outCustom }" @click="setOutTarget('platform')">平台数据源（NL2SQL 可查）</button>
                    <button type="button" class="out-target-pill" :class="{ active: outCustom }" @click="setOutTarget('custom')">自定义连接（只写不查）</button>
                  </div>
                </div>
                <div class="form-group">
                  <label class="form-label">目标表</label>
                  <!-- 表名会被**裸拼**进 DDL，所以这里与后端同一白名单（字母/数字/下划线）；
                       ⛔ 别放宽成"中文也行"：中文要靠反引号转义，而这条路径不做转义。 -->
                  <input class="form-input" data-req="table-ctl" v-model="form.output.target_table"
                         :class="{ 'is-bad': !!tableNameErr }"
                         :placeholder="`留空 = 自动命名 ${suggestedTable}`" />
                  <div v-if="tableNameErr" class="field-note" style="color:var(--c-danger)">
                    {{ tableNameErr }}
                    <button type="button" class="btn btn-ghost btn-sm" style="margin-left:6px"
                            @click="form.output.target_table = suggestedTable">用建议名</button>
                  </div>
                  <div v-else-if="!String(form.output.target_table || '').trim()" class="field-note"
                       style="color:var(--c-hint);font-size:11.5px">
                    保存时自动建表 <code>{{ suggestedTable }}</code>（按源 ID 生成，建源后固定不变）
                  </div>
                  <div v-else-if="tableChanged" class="field-note" style="color:var(--c-required);font-size:11.5px">
                    改表名 = 从下一趟起写<b>新表</b>，旧表数据不会搬过来；增量去重、下游联动、<code>_ext</code> 结果表也会指向新表
                  </div>
                  <div v-else class="field-note" style="color:var(--c-hint);font-size:11.5px">
                    表名建源后不宜再改：增量去重、下游联动、<code>_ext</code> 结果表都按它定位
                  </div>
                </div>
                <div class="form-group">
                  <label class="form-label">冲突策略</label>
                  <select class="form-select" v-model="form.output.conflict_strategy">
                    <option value="skip">跳过重复（幂等）</option>
                    <option value="overwrite">覆盖已有</option>
                    <option value="append">追加（保留重复）</option>
                  </select>
                </div>
                <template v-if="!outCustom">
                  <div class="form-group" v-if="dsOk">
                    <label class="form-label">落库数据库（NL2SQL）</label>
                    <select class="form-select" v-model="form.output.datasource_id">
                      <option value="__generated__">生成数据专用库（自动创建，推荐）</option>
                      <option value="">空间默认库（业务库，会混入生成表）</option>
                      <option v-for="d in selectableDss" :key="d.id" :value="d.id">{{ d.name }}</option>
                    </select>
                    <div class="field-note" style="color:var(--c-hint);font-size:11.5px">爬虫落地表、提取结果表与总表视图都写在这个库里，业务库不被写入；每个空间一个库，首次保存时自动创建并注册为数据源。</div>
                  </div>
                  <div class="form-group" v-else>
                    <label class="form-label">落库数据库 ID（NL2SQL）</label>
                    <input class="form-input" v-model="form.output.datasource_id" placeholder="ds_…（留空 = 空间默认库，自动注册可查）" />
                  </div>
                </template>
                <template v-else>
                  <div class="form-group">
                    <label class="form-label">数据库类型</label>
                    <select class="form-select" v-model="form.output.conn.db_type">
                      <option value="mysql">MySQL</option>
                      <option value="postgresql">PostgreSQL</option>
                      <option value="sqlite">SQLite</option>
                    </select>
                  </div>
                  <template v-if="form.output.conn.db_type === 'sqlite'">
                    <div class="form-group full">
                      <label class="form-label">数据库文件路径</label>
                      <input class="form-input" :class="{ 'req-invalid': !!missing.conn }" data-req="conn-db-ctl" v-model="form.output.conn.db_name"
                             @input="missing.conn = ''" placeholder="如 data/out.db（相对 = 进程工作目录；不存在会自动建库建表）" />
                      <div v-if="missing.conn" class="field-err">{{ missing.conn }}</div>
                    </div>
                  </template>
                  <template v-else>
                    <div class="form-group full">
                      <div class="conn-cols">
                        <div>
                          <label class="form-label">主机</label>
                          <input class="form-input" v-model="form.output.conn.host" placeholder="localhost" autocomplete="off" />
                        </div>
                        <div>
                          <label class="form-label">端口</label>
                          <input class="form-input" v-model="form.output.conn.port" :placeholder="form.output.conn.db_type === 'mysql' ? '3306' : '5432'" autocomplete="off" />
                        </div>
                      </div>
                    </div>
                    <div class="form-group full">
                      <label class="form-label">数据库名</label>
                      <input class="form-input" :class="{ 'req-invalid': !!missing.conn }" data-req="conn-db-ctl" v-model="form.output.conn.db_name"
                             @input="missing.conn = ''" placeholder="需已存在 / 连接账号有建库写权限" autocomplete="off" />
                      <div v-if="missing.conn" class="field-err">{{ missing.conn }}</div>
                    </div>
                    <div class="form-group">
                      <label class="form-label">用户名</label>
                      <input class="form-input" v-model="form.output.conn.user" placeholder="可空 = 无认证" autocomplete="off" />
                    </div>
                    <div class="form-group">
                      <label class="form-label">密码</label>
                      <input class="form-input" type="password" v-model="form.output.conn.pass" placeholder="留空 = 保持已存" autocomplete="new-password" />
                    </div>
                  </template>
                  <div class="form-group full">
                    <div class="conn-test-row">
                      <button type="button" class="conn-test-btn" :disabled="connTesting || !connTestReady"
                              @click="runConnTest" title="预检该连接能否连通（SELECT 1，不建库不写数据）">
                        <span v-if="connTesting" class="spinner" aria-hidden="true"></span>
                        {{ connTesting ? '测试中…' : (connTestRes && connTestRes.kind === 'ok' ? '✓ 已连通 · 再测一次' : '测试连接') }}
                      </button>
                      <div v-if="connTestRes" class="conn-test-msg" :class="connTestRes.kind" role="status">
                        <div class="conn-test-line">{{ connTestRes.text }}</div>
                        <div v-if="connTestRes.hint" class="conn-test-hint">{{ connTestRes.hint }}</div>
                      </div>
                    </div>
                  </div>
                  <div class="form-group full">
                    <div class="field-note" style="color:var(--c-hint);font-size:12px">
                      自定义连接 = 只写不查（外部交付库）：抓取产出行直接写入该库；不注册为平台数据源，NL2SQL/问数不可查，跑后「推送落库」不适用。
                    </div>
                  </div>
                </template>
              </template>

              <template v-else-if="form.output.mode === 'file'">
                <div class="form-group">
                  <label class="form-label">文件格式</label>
                  <select class="form-select" v-model="form.output.file_format">
                    <option value="csv">CSV（Excel 可直接打开）</option>
                    <option value="xlsx">Excel（.xlsx）</option>
                  </select>
                </div>
                <div class="form-group full">
                  <div class="field-note" style="color:var(--c-hint);font-size:12px">
                    <span v-html="app.icons.download" style="opacity:.6;margin-right:4px;vertical-align:-2px"></span>
                    每次抓取自动把产出行写入任务导出目录（保留 {{ snapshotTtlText }}，过期自动清理），不写数据库；跑完同样可在「抓取任务」里推送落库或重新导出。
                  </div>
                </div>
              </template>
            </div>
          </div>
        </div>

        <div class="form-card wizard-page" v-show="activeStep === 5">
          <div class="form-card-head"><span class="num">⑥</span><b>告警</b></div>
          <div class="form-card-body">
            <div class="field-note" style="color:var(--c-hint);font-size:12px;margin-bottom:8px">
              每条规则 = 「事件满足时，按所选渠道发通知」。渠道的收件人 / Webhook / 密钥在这里配不了，要先配好渠道：<b>租户级</b>渠道在门户「系统配置 → 告警渠道」（管理员维护，全租户共用），<b>个人</b>渠道在「用户中心 → 通知渠道」（只给你自己多发一份）。这里只勾选要触发的渠道；未启用或未配置的渠道会记一次投递失败，不影响其它渠道。
            </div>

            <div class="alert-rule" v-for="r in form.alerts.rules" :key="r.event">
              <div class="alert-rule-head">
                <label class="chk-row" style="justify-content:flex-start;min-width:0">
                  <input type="checkbox" v-model="r.enabled" />
                  <b class="alert-rule-name">{{ ALERT_META[r.event].label }}</b>
                </label>
                <span class="alert-rule-note">{{ ALERT_META[r.event].note }}</span>
              </div>
              <div class="alert-rule-chans" :class="{ off: !r.enabled }">
                <label v-for="c in CHANNELS" :key="c.k" class="chk-row chk-row-inline">
                  <input type="checkbox" :value="c.k" v-model="r.channels" :disabled="!r.enabled" /> {{ c.l }}
                </label>
                <span class="alert-rule-offhint" v-if="!r.enabled">（规则关闭，不发送）</span>
              </div>
            </div>

            <div class="alert-rule">
              <div class="alert-rule-head">
                <label class="chk-row" style="justify-content:flex-start;min-width:0">
                  <input type="checkbox" v-model="form.drift.enabled" />
                  <b class="alert-rule-name">漂移超阈值</b>
                </label>
                <span class="alert-rule-note">近期内容产出与基线漂移（如下架 / 改版致产出骤降），连续达阈值时通知。检测参数在本行配置。</span>
              </div>
              <div class="alert-rule-chans" :class="{ off: !form.drift.enabled }">
                <label v-for="c in CHANNELS" :key="c.k" class="chk-row chk-row-inline">
                  <input type="checkbox" :value="c.k" v-model="form.drift.channels" :disabled="!form.drift.enabled" /> {{ c.l }}
                </label>
                <template v-if="form.drift.enabled">
                  <span class="alert-rule-param">成功率低于
                    <input class="form-input" style="width:62px" type="number" v-model.number="form.drift.threshold" min="0" max="100" /> %
                  </span>
                  <span class="alert-rule-param">连续
                    <input class="form-input" style="width:56px" type="number" v-model.number="form.drift.consecutive" min="1" /> 次
                  </span>
                </template>
                <span class="alert-rule-offhint" v-else>（规则关闭，不检测不发送）</span>
              </div>
            </div>
          </div>
        </div>

        <!-- ⑦ 下游联动：本源每趟产生**真·新增行**后，自动触发「消费已落库数据」的提取任务。
             面板与采集源详情卡共用 HandoffPanel（状态文案/合批窗口话术只有一份）。 -->
        <div class="form-card wizard-page" v-show="activeStep === 6">
          <div class="form-card-head"><span class="num">⑦</span><b>下游联动</b></div>
          <div class="form-card-body">
            <!-- 联动**依赖落库**：没有真·新增行就没有事件，没有落地表也没有数据可读。
                 ⇒ 没选「落库到数据库」时整块不出现，只留一句怎么解锁（⛔ 别让用户配一堆不会生效的东西）。 -->
            <template v-if="form.output.mode === 'db'">
              <div class="field-note" style="color:var(--c-hint);font-size:12px;margin-bottom:10px">
                采集完自动喂给提取任务：每趟有<b>真·新增行</b>才触发。不配也能正常采集。
              </div>
              <HandoffPanel :source-id="isEdit ? props.source.id : ''"
                            :source-runnable="sourceBindable"
                            :source-name="form.name || ''"
                            :target-table="form.output.target_table || ''"
                            output-mode="db"
                            v-model:pending="pendingConsumers"
                            v-model:pending-create="pendingCreate" />
            </template>
            <div v-else class="handoff-gate">
              <div>本源当前<b>不落库</b>，没有数据可以交给提取。</div>
              <div class="muted">把「输出配置」改成<b>落库到数据库</b>，这里才会出现联动设置。</div>
              <button type="button" class="btn btn-primary btn-sm" @click="activeStep = 4">去 ⑤ 输出配置</button>
            </div>
          </div>
        </div>
        </template>
      </div>
      <div class="drawer-foot">
        <div class="drawer-foot-nav">
          <!-- PICK 首屏：确认创建方式 → 进入具体表单 -->
          <template v-if="stage === 'pick'">
            <button class="btn btn-primary" @click="stage = 'form'">开始配置 →</button>
          </template>
          <!-- ASSEMBLE 屏：返回重选 / 生成装配（填表后进简单屏复核） -->
          <template v-else-if="stage === 'assemble'">
            <button class="btn" @click="stage = 'pick'">← 上一步</button>
            <button class="btn btn-primary" :disabled="!assembleReady"
                    title="把匹配栏目合并为 1 个无归属列表页源 → 进简单屏复核"
                    @click="runAssemble">生成并继续 →</button>
          </template>
          <!-- QUICK 屏：上一步 / 更多设置 / 保存草稿 -->
          <template v-else-if="mode === 'quick'">
            <button class="btn" @click="stage = 'pick'">← 上一步</button>
            <button class="btn" @click="toWizard">更多设置 →</button>
            <button class="btn btn-primary" :disabled="saving" @click="submit">
              <span v-if="saving" class="spinner"></span>保存草稿
            </button>
          </template>
          <!-- 简单模式：直接保存 + 更多设置 -->
          <template v-else-if="mode === 'simple' && !isEdit">
            <button class="btn btn-primary" :disabled="saving" @click="submit">
              <span v-if="saving" class="spinner"></span>创建草稿
            </button>
            <button class="btn" @click="mode = 'wizard'">更多设置 →</button>
          </template>
          <!-- 高级模式：上一步 / 下一步 -->
          <template v-else>
            <button class="btn" :disabled="activeStep === 0" @click="prevStep">← 上一步</button>
            <button v-if="activeStep < STEPS.length - 1" class="btn btn-primary" @click="nextStep">下一步 →</button>
            <!-- 编辑态末步不再放保存钮：右侧 ops 的「保存修改」已常驻（v-if="!isEdit"） -->
            <button v-else-if="!isEdit" class="btn btn-primary" :disabled="saving" @click="submit">
              <span v-if="saving" class="spinner"></span>创建草稿
            </button>
          </template>
        </div>
        <div class="drawer-foot-ops">
          <button v-if="(mode === 'wizard' || isEdit) && hasSeeds" class="btn" @click="openDebug" title="打开调试工作台：可临时改解析规则、小样本重抓验证选择器">
            <span v-html="app.icons.eye" style="opacity:.8"></span>试抓预览
          </button>
          <!-- 编辑态保存按钮常驻：不必一路下一步到末步即可随时落盘（submit 从任意步等价末步） -->
          <button v-if="isEdit" class="btn btn-primary" :disabled="saving" @click="submit" title="保存当前所有步骤的修改（含未走到的步骤，缺失必填会自动跳转定位）">
            <span v-if="saving" class="spinner"></span>保存修改
          </button>
          <!-- 无「取消」按钮：点遮罩空白处 / ESC / 右上角 ✕ 均可关闭（@click.self + v-escape） -->
        </div>
      </div>
    </div>

    <!-- 试抓预览调试工作台（骨架：先喂现有 POST /crawl/preview 数据跑通；
         页面快照 / iframe 高亮 / 浏览器渲染随 B轮快照通道合入后点亮） -->
    <PreviewDebugPanel v-if="debugOpen" :init="debugInit" :type-label="TYPE_LABEL[form.type] || form.type"
                       :type-key="form.type" :run="runDebugPreview" @close="debugOpen = false"
                       @backfill="onPanelBackfill" />
  </div>
</template>

<script setup>
import { reactive, ref, computed, watch, onMounted, nextTick } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, TYPE_LABEL, TYPE_DESC } from '../stores/sources.js'
import { useDataSourceStore, URL_TYPE_LABEL } from '../stores/dataSources.js'
import PreviewDebugPanel from './PreviewDebugPanel.vue'  // 试抓预览调试工作台（骨架）
import SiteSelect from './SiteSelect.vue'  // 站点下拉自绘（替换原生 select：玻璃主题下原生弹层灰字/灰条不可控）
import ColTypeField from './ColTypeField.vue'  // 栏目类型自绘可编辑下拉（替换原生 datalist：可重开换选 + 已选词不入列）
import PaginationPreview from './PaginationPreview.vue'  // 分页模板配置期预览（v0.64）：判定在后端，列出展开后的列表页
import LinkUrlPreview from './LinkUrlPreview.vue'  // 链接正则配置期体检（v0.85）：判定同样在后端（parser.link_url_verdict 唯一实现），前端只渲染
import { revealFieldError } from '../utils/fieldError.js'  // 就地错误：字段消息写 reactive + 定位滚动 + 红闪（无 toast）
import { rejectToastMsg } from '../utils/rejectMsg.js'  // 多项未通过时 toast 只列项名（与 submitSource 同源一份，勿各写一份）
import { DEFAULT_UA } from '../ua.js'  // 默认 UA 唯一事实源（真实浏览器 UA）
import { FIELD_SPECS, parseSpec, composeSpec, seedFieldParams, fieldNameIssue, lpDeclaredCount, lpMeaningful, parseOverrideDiff, PARSE_KEY_LABELS, presetUrlsOf, seedEmptyNote, _minCharsOf, _reqMethodOf, _reqBodyOf, ATTACHMENT_MIN_CHARS_DEFAULT, ATTACHMENT_MODE_LABELS, ATTACHMENT_MODES, REQUEST_METHOD_LABELS } from '../utils/parseProfile.js'  // _minCharsOf/ATTACHMENT_MIN_CHARS_DEFAULT/ATTACHMENT_MODES：附件阈值夹紧与档位白名单（v0.63/v0.66）与后端同源一份；_reqMethodOf/_reqBodyOf：请求形态成对归一（v0.67）  // v0.50 字段类型工具集中（LedgerParseEditor 同源）；lpDeclaredCount/lpMeaningful 供台账继承提示；parseOverrideDiff/PARSE_KEY_LABELS 供「本卡被站点接管」逐键标注（v0.53）；presetUrlsOf/seedEmptyNote 供预设栏目列表与空态文案（区分「没有」与「全停用」）
import { createSelectorLinter } from '../utils/selectorLint.js'  // 选择器语法体检（行内）：判定在后端，与 LedgerParseEditor 同源同措辞
import SelectorVerifyButton from './SelectorVerifyButton.vue'  // 「验一下」：匹配级校验（显式点击，会真打目标站）
import AttachmentFields from './AttachmentFields.vue'
import HandoffPanel from './HandoffPanel.vue'  // ⑦ 下游联动：与采集源详情卡共用一份（⛔ 别在两处各写一套状态文案）  // 附件正文字段块（v0.65）：与台账层共用同一份（原先两边各一份拷贝、文案已分叉）

const props = defineProps({
  source: { type: Object, default: null },
  template: { type: Object, default: null },
  createFromSite: { type: Boolean, default: false },
  siteId: { type: String, default: '' },
  // v0.96：向导的**初始步**（0 起）。目前唯一调用方是告警总览的「配置告警」→ 直达 ⑥ 告警。
  // **只对编辑生效**：新建一律从 ① 开始（下面 activeStep 的初值里有 isEdit 判断）。
  initialStep: { type: Number, default: 0 },
})
const emit = defineEmits(['close', 'saved'])

const app = useAppStore()
const store = useSourceStore()
const dsStore = useDataSourceStore()
const saving = ref(false)
/* 试抓预览调试工作台：openDebug 快照当前解析配置 → 面板内以草稿规则重跑 /crawl/preview（不入库） */
const debugOpen = ref(false)
const debugInit = reactive({ selector: '', title_selector: '', content_selector: '', pagination: '', data_path: '', url_field: '', html_under_json: false, link_url_regex: '', link_url_template: '', render_wait: 15 })
const isEdit = !!props.source
const hasTemplate = !!props.template && !isEdit

/* 阶段机：pick（创建方式选择首屏）→ form（具体表单）。
   编辑 / 从模板创建 / 从站点创建 直达表单；全新新建先进 PICK 首屏选方式。 */
const stage = ref(isEdit || hasTemplate || props.createFromSite ? 'form' : 'pick')
/* 两级界面（E3 / gaps doc A）：simple = 粘 URL → 自动识别 → 保存；wizard = 6 步完整向导。
   quick = 快捷模式（从站点预设栏目回填）；编辑保持完整向导。 */
const mode = ref(isEdit ? 'wizard' : hasTemplate ? 'simple' : props.createFromSite ? 'quick' : 'simple')

/* 已启用（approved）采集源编辑：普通字段直接生效，敏感字段触发重新审批（与后端一致） */
const sourceApproved = computed(() => !!props.source && props.source.status === 'approved')
/* ⑦ 下游联动：提取侧只列「已通过审批 + 已启用」的采集源。
   未满足时仍显示面板（让用户看到预期形态），但把深链换成一句「先审批并启用」的说明。 */
const sourceBindable = computed(() => sourceApproved.value && !!props.source.enabled)
/* 目标表名：与后端 `versioning._TABLE_IDENT_RE` 同口径（字母/数字/下划线），只做**提前拦**；
   真正拼进 DDL 的是后端，⛔ 别在这里放宽。 */
const tableNameErr = computed(() => {
  const v = String(form.output.target_table || '').trim()
  return v && !/^[A-Za-z0-9_]+$/.test(v)
    ? '表名只能用字母、数字、下划线（中文表名请改用英文）；留空则自动命名'
    : ''
})
/* 留空时的默认名预览：`crawl_<源ID后6位>`（与后端 suggest_table_name 同一口径）。
   🔴 建源时生成一次后随源固定 —— ⛔ 不是每趟重算（表名必须按源稳定）。 */
const suggestedTable = computed(() => {
  // 新建态还没有 id → xxxxxx 占位；清洗口径与后端一致（非 ASCII 字母数字一律去掉）
  const sid = String((props.source && props.source.id) || '').replace(/[^A-Za-z0-9]+/g, '').slice(-6) || 'xxxxxx'
  return `crawl_${sid}`
})
/* 已有源改表名 = 换一张表写：旧表数据不搬、下游联动/结果表的定位也跟着变 ⇒ 必须当场警示。
   🔴 空串要折算成建议名再比：清空 = 改回自动命名（不是"没填"），
      只有折算后真的换表才警示（把建议名手动敲回去不算改）。 */
const effTableName = (v) => String(v || '').trim() || suggestedTable.value
const tableChanged = computed(() => {
  const old = (props.source && props.source.output && props.source.output.target_table) || ''
  return isEdit && effTableName(old) !== effTableName(form.output.target_table)
})
/* 新建态：第 ⑦ 步先勾好的提取任务 id；源创建成功后再补做绑定（⛔ 不要求等审批）。 */
const pendingConsumers = ref([])
/* 新建源时第 ⑦ 步选的「配置 + 模型」列表：源还没有 id，任务只能在保存拿到 id 后批量建 */
const pendingCreate = ref([])
/* 输出一离开「落库到数据库」，第 ⑦ 步整块消失 ⇒ 已选的下游联动也必须清掉：
   ⛔ 不能留着在保存时再试 —— 那只会换来一串注定 400 的请求。 */
watch(() => form.output.mode, (m) => {
  if (m !== 'db') { pendingCreate.value = []; pendingConsumers.value = [] }
})

const _listEq = (a, b) => {
  const A = (a || []).map(x => String(x).trim().toLowerCase()).filter(Boolean).sort()
  const B = (b || []).map(x => String(x).trim().toLowerCase()).filter(Boolean).sort()
  return A.length === B.length && A.every((x, i) => x === B[i])
}
const sensitiveChanged = computed(() => {
  if (!props.source) return { seeds: false, domains: false, type: false, output: false, link: false, robots: false, any: false }
  const s = props.source
  const oa = s.output || {}
  const seeds = !_listEq(s.seeds, lst(form.seeds))
  const domains = !_listEq(s.allowed_domains, lst(form.allowed_domains))
  const type = (s.type || '') !== (form.type || '')
  const oaMode = _modeOf(oa) || 'db'  // 存量源无 mode → legacy db（与表单派生同口径）
  const fmMode = form.output.mode || 'none'
  const oaFmt = oa.mode === 'file' ? (oa.file_format === 'xlsx' ? 'xlsx' : 'csv') : ''
  const fmFmt = fmMode === 'file' ? (form.output.file_format === 'xlsx' ? 'xlsx' : 'csv') : ''
  // 空表名 = 自动命名：折算成建议名再比（与后端 `_sensitive_changed` 同口径），
  // 否则「清空/敲回建议名」会被误报成换了落库目标。
  const output = effTableName(oa.target_table) !== effTableName(form.output.target_table)
    || (oa.datasource_id || '') !== (form.output.datasource_id || '').trim()
    || (oa.conflict_strategy || 'skip') !== (form.output.conflict_strategy || 'skip')
    || oaMode !== fmMode  // 产出去向改向（db↔none↔file）→ 敏感重审批
    || oaFmt !== fmFmt
    || _connKey(oa.conn) !== _connKey(form.output.conn)  // 自定义连接目标改（去 pass）→ 敏感重审批
  const link = (s.data_source_id || '') !== (form.data_source_id || '').trim()
  // 「遵守 robots.txt」（2026-09-18 起敏感）：它同时是**审批侧合规闸的开关**（关掉 = 提交时跳过
  // robots 检查），所以改它要重审批。存量源可能没有这个键 → 按缺省 true 归一化再比（后端
  // routes._sensitive_changed 里那个 respect_robots 分支同口径），否则每次保存都会被误判成改动。
  const robots = (s.respect_robots !== false) !== (form.respect_robots !== false)
  return { seeds, domains, type, output, link, robots,
           any: seeds || domains || type || output || link || robots }
})
/* 改动的敏感字段中文名（顶部横幅点名用）——原在保存前弹窗里拼，弹窗去掉后挪到这里。 */
const sensitiveChangedText = computed(() => {
  const sc = sensitiveChanged.value
  return [sc.seeds ? '种子 URL' : '', sc.domains ? '授权域名' : '',
          sc.type ? '类型' : '', sc.output ? '输出目标' : '', sc.link ? '归属站点' : '',
          sc.robots ? '遵守 robots' : '']
    .filter(Boolean).join('、')
})

/* 自定义连接目标规范键（去 pass）：与后端 routes._conn_key 同口径，判断「写哪」是否变；改口令不敏感。
   c = output.conn 对象（源侧可能无 conn → undefined；form 侧恒为对象）。 */
function _connKey(c) {
  if (!c || typeof c !== 'object') return ''
  const t = String(c.db_type || '').trim().toLowerCase()
  if (!CONN_TYPES.includes(t)) return ''
  return [t, String(c.host || '').trim(), String(c.port || '').trim(),
          String(c.user || '').trim(), String(c.db_name || '').trim()].join('|')
}

/* 输出「写入目标」当前是否自定义连接（conn.db_type 命中白名单）；平台数据源 = !outCustom。 */
const outCustom = computed(() => {
  const c = form.output.conn || {}
  return CONN_TYPES.includes(String(c.db_type || '').trim().toLowerCase())
})
function setOutTarget(t) {  // t: 'platform' | 'custom'
  if (!form.output.conn) form.output.conn = connBlank()
  if (t === 'platform') {
    form.output.conn.db_type = ''  // 显式清空：后端 _merge_output 依 db_type 落白名单外 → 清存量 conn
  } else if (!CONN_TYPES.includes(String(form.output.conn.db_type || '').trim().toLowerCase())) {
    form.output.conn.db_type = 'mysql'
  }
}

/* ── 「测试连接」：自定义连接连通性预检（POST /sources/test-connection，editor+，只 SELECT 1 不改库）。
   pass 空 = 编辑态 API 脱敏回显未改动 → 后端按 source_id 回填存量口令真连；结果内联提示，不落库。 */
const connTesting = ref(false)
const connTestRes = ref(null)  // { kind:'busy'|'ok'|'err', text, hint? }
const connTestReady = computed(() => form.output.mode === 'db' && outCustom.value
  && !!String((form.output.conn || {}).db_name || '').trim())  // 与 submit 校验同口径
/* 连接表单任一键 / 产出去向变 → 清掉上次结果（防改完仍挂旧成功/旧报错误导） */
watch(() => {
  const c = form.output.conn || {}
  return [form.output.mode, c.db_type, c.host, c.port, c.user, c.pass, c.db_name].join('\x01')
}, () => { if (!connTesting.value) connTestRes.value = null })
/* 规范化连接 payload：db_type 命中白名单才给 6 键 trim 对象，否则 null。buildPayload 与 runConnTest
   共用 —— 「保存」与「测试」保证测的是同一份连接（新源 source_id 空 → 后端不兜底存量口令）。 */
function connPayload() {
  const c = form.output.conn || {}
  if (!CONN_TYPES.includes(String(c.db_type || '').trim().toLowerCase())) return null
  return { db_type: String(c.db_type).trim().toLowerCase(),
           host: String(c.host || '').trim(), port: String(c.port || '').trim(),
           user: String(c.user || '').trim(), pass: String(c.pass || '').trim(),
           db_name: String(c.db_name || '').trim() }
}
async function runConnTest() {
  const cp = connPayload()
  if (!cp) return
  if (!String(cp.db_name || '').trim()) {
    connTestRes.value = { kind: 'err', text: cp.db_type === 'sqlite' ? '请先填写数据库文件路径' : '请先填写数据库名' }
    return
  }
  connTesting.value = true
  connTestRes.value = { kind: 'busy', text: '正在测试连接…' }
  try {
    const r = await app.api('/api/v1/crawl/sources/test-connection', {
      method: 'POST', _silent: true,
      body: { source_id: props.source ? props.source.id : '', conn: cp },
    })
    const j = await r.json()
    connTestRes.value = (j && j.ok)
      ? { kind: 'ok', text: j.message || '连接成功', hint: (j && j.hint) || '' }
      : { kind: 'err', text: (j && (j.error || j.message)) || '连接失败', hint: (j && j.hint) || '' }
  } catch (e) {
    connTestRes.value = { kind: 'err', text: e.message || '连接测试请求失败' }
  } finally { connTesting.value = false }
}

/* SSRF 前端拦截（与后端 crawl/security.py 对齐）：内网 IP / 私有网段 / 内网惯用主机名 */
const INTERNAL_SUFFIXES = ['.local', '.localhost', '.internal', '.intranet', '.lan', '.corp', '.home', '.localdomain']
function _extractHost(v) {
  const s = String(v || '').trim()
  if (!s) return null
  const m = s.match(/^[a-z][a-z0-9+.-]*:\/\/(?:[^/@\s]+@)?(\[[^\]]*\]|[^/:?#\s]+)/i)
  const host = (m ? m[1] : s.split(':')[0].trim()).replace(/^\[|\]$/g, '').toLowerCase()
  return host || null
}
function _ipInternal(host) {
  if (/^\d+\.\d+\.\d+\.\d+$/.test(host)) {
    const p = host.split('.').map(Number)
    if (p.length !== 4 || p.some(x => x < 0 || x > 255)) return false
    const [a, b] = p
    if (a === 0 || a === 10 || a === 127) return true
    if (a === 169 && b === 254) return true
    if (a === 172 && b >= 16 && b <= 31) return true
    if (a === 192 && b === 168) return true
    if (a === 100 && b >= 64 && b <= 127) return true
    if (a >= 224) return true  // 组播 / 保留 / 广播
    return false
  }
  if (host.includes(':')) {  // IPv6：环回 / 链路本地 / ULA / 组播 / 未指定
    if (host === '::' || host === '::1') return true
    if (host.startsWith('fe80:') || host.startsWith('fc') || host.startsWith('fd')
      || /^ff0[0-9a-f]:/.test(host)) return true
    return false
  }
  return false
}
function _isInternalTarget(v) {
  const host = _extractHost(v)
  if (!host) return false
  if (host.includes(':') || /^\d+\.\d+\.\d+\.\d+$/.test(host)) return _ipInternal(host)
  return host === 'localhost' || INTERNAL_SUFFIXES.some(sfx => host.endsWith(sfx))
}
function _internalBad(values) {
  return values.filter(_isInternalTarget)
}

/* 全局域名黑名单：条目归一化（小写、去 www. / *. 前缀），host 等于或属于其子域即命中（与后端 security 同语义） */
function _bl() { return store.crawlConfig.domain_blacklist || [] }

/* list_page/sitemap「单轮抓取条数」默认与上限：来自 GET /crawl/config（crawl_fetch_limit_default/
   crawl_fetch_limit_ceiling，配置文件/环境变量可改）；config 未加载时回退 2000（与后端默认一致）。 */
function _fetchLimitDefault() {
  const v = Number(store.crawlConfig.fetch_limit_default)
  return (Number.isFinite(v) && v >= 1) ? Math.floor(v) : 2000
}
const fetchLimitMax = computed(() => {
  const v = Number(store.crawlConfig.fetch_limit_ceiling)
  return (Number.isFinite(v) && v >= 1) ? Math.floor(v) : 2000
})
const fetchLimitDefault = computed(() => _fetchLimitDefault())
function _fetchLimitOf(raw) {
  const v = Number(raw)
  return (Number.isFinite(v) && v >= 1) ? Math.min(fetchLimitMax.value, Math.floor(v)) : _fetchLimitDefault()
}
/* list_page「最大抓取列表页」默认与上限：来自 GET /crawl/config（crawl_list_pages_default/ceiling，
   配置文件/环境变量可改）；config 未加载时回退 50/200（与后端默认一致）。 */
function _listPagesDefault() {
  const v = Number(store.crawlConfig.list_pages_default)
  return (Number.isFinite(v) && v >= 1) ? Math.floor(v) : 50
}
const listPagesMax = computed(() => {
  const v = Number(store.crawlConfig.list_pages_ceiling)
  return (Number.isFinite(v) && v >= 1) ? Math.floor(v) : 200
})
const listPagesDefault = computed(() => _listPagesDefault())
function _listPagesOf(raw) {
  const v = Number(raw)
  return (Number.isFinite(v) && v >= 1) ? Math.min(listPagesMax.value, Math.floor(v)) : _listPagesDefault()
}
/* 抓取限速默认（次/分钟）：来自 GET /crawl/config（crawl_rate_per_min_default，config 键集中，
   新建源表单/编辑回填/站点继承共用）；config 未加载时回退 120（与后端默认一致）。
   0 = 不限速（合法，buildPayload 用 _rateOrDefault 保 0，勿 `|| 30` 吞 0）。 */
function _rateDefault() {
  const v = Number(store.crawlConfig.rate_per_min_default)
  return (Number.isFinite(v) && v >= 0) ? Math.floor(v) : 120
}
function _rateOrDefault(raw) {
  const n = Number(raw)
  return (Number.isFinite(n) && n >= 0) ? Math.floor(n) : _rateDefault()
}
function _isBlacklisted(v) {
  const host = _extractHost(v)
  if (!host) return false
  const h = host.toLowerCase().replace(/^www\./, '')
  return _bl().some(e => h === e || h.endsWith('.' + e))
}
function _blacklistedBad(values) {
  return values.filter(_isBlacklisted)
}
const blacklistHits = computed(() => _blacklistedBad([...lst(form.seeds), ...lst(form.allowed_domains)]))
const blacklistOn = computed(() => _bl().length > 0)
/* 有种子 URL（可抓目标）才显示「试抓预览」：新建自定义模式 URL 未填时不应出现
   （与简单/快速入口对新建一致——没目标无从预览；编辑态源必有 URL，正常常驻） */
const hasSeeds = computed(() => lst(form.seeds).length > 0)

/* 目标数据源下拉：仅管理员可访问 GET /api/v1/admin/datasources；403 回退文本输入（留空=空间默认库） */
const dss = ref([])
const dsOk = ref(false)
/* 平台自动创建的两条数据源（后端派生标记）在落库下拉里藏掉 —— 上面已有等价的内置选项，
   露出来就是同一个库各出现两次：`is_generated`=哨兵「生成数据专用库」、
   `is_space_default`=业务库（空间默认）。查询侧（NL2SQL）两者仍照常可选。 */
const selectableDss = computed(() => dss.value.filter(d => !d.is_generated && !d.is_space_default))
function applyDss(arr) {
  dss.value = arr
  dsOk.value = true
  /* 存量源记的可能正是这两条的**数据源 id**（搬迁后 / 落库自动注册后），不是内置选项值：
     归一回内置选项，否则下拉对不上任何选项，一保存就把落库目标改成了别的库。
     两者语义上都等于内置选项（生成库=哨兵解析到同一个 id；业务库=空间默认库的快照）。 */
  const cur = (form.output.datasource_id || '').trim()
  if (!cur) return
  const gen = arr.find(d => d.is_generated)
  const biz = arr.find(d => d.is_space_default)
  if (gen && cur === gen.id) form.output.datasource_id = '__generated__'
  else if (biz && cur === biz.id) form.output.datasource_id = ''
}
onMounted(async () => {
  store.loadCrawlConfig()  // 全局域名黑名单等运行配置（表单实时警告）
  if (!dsStore.dataSources.length) dsStore.loadDataSources()  // 归属站点候选：仅在空时拉（站点档案侧 CRUD 已刷新 store）
  if (!store.templates.length) store.loadTemplates()  // 预设栏目模板血缘徽标兜底（首帧未加载时）
  try {
    const r = await app.api('/api/v1/admin/datasources', { _silent: true })
    const arr = await r.json()
    if (Array.isArray(arr)) applyDss(arr)
  } catch (e) { dsOk.value = false }
})

const CHANNELS = [
  { k: 'email', l: '邮件' }, { k: 'wecom', l: '企微' }, { k: 'webhook', l: 'Webhook' },
  { k: 'feishu', l: '飞书' }, { k: 'sms', l: '短信' },
]

/* 事件规则目录（alerts.rules）：固定三类、每事件至多一条。与后端
   source_store._ALERT_EVENT_TYPES / crawl/alerts_rules.py 的 event 值一一对应；
   漂移（form.drift）是独立监控块，仅在本页作为第 4 条规则行展示。 */
const ALERT_ORDER = ['task_failed', 'anticrawl_pause', 'quality']
const ALERT_META = {
  task_failed: { label: '定时任务终局失败', note: '仅定时触发的抓取在自动重试耗尽后触发一次；瞬时失败、配额 / 手动取消不告警。' },
  anticrawl_pause: { label: '反爬自动暂停', note: '连续 403 / 429 判为反爬拦截、自动暂停冷却时通知（站点级暂停按站点口径）。' },
  quality: { label: '内容质量连续异常', note: '连续抓空 / 高去重率 / 低正文等质量信号达平台级阈值时通知（阈值在平台内容质量配置）。' },
}

/* 把后端回显的 alerts 块归一到表单规则形态（始终固定事件序三行）：
   - 已落 rules（非空）→ 逐条 sanitize，缺该 event 的行补为「关」（规则模式权威，不回退旧键）；
   - 存量（无 rules）→ 按 alerts.enabled/channels 派生三行同开关同渠道（保存后自然落新格式）。
   返回 {enabled: 任一开, channels: 开启行的渠道并集, rules: 三行}。 */
function alertsFromRaw(raw) {
  const a = (raw && typeof raw === 'object') ? raw : {}
  const hasRules = Array.isArray(a.rules) && a.rules.length > 0
  const byEv = {}
  if (hasRules) {
    for (const r of a.rules) {
      if (!r || typeof r !== 'object') continue
      const ev = String(r.event || '').trim()
      if (!ALERT_ORDER.includes(ev) || byEv[ev]) continue
      byEv[ev] = {
        id: String(r.id || `alert_${ev}`).trim() || `alert_${ev}`,
        event: ev,
        enabled: r.enabled === true,
        channels: Array.isArray(r.channels) ? r.channels.map(String).filter(Boolean) : [],
      }
    }
  }
  const legacyOn = a.enabled === true
  const legacyChans = Array.isArray(a.channels) ? a.channels.map(String).filter(Boolean) : []
  const rules = ALERT_ORDER.map(ev => byEv[ev] || {
    id: `alert_${ev}`, event: ev,
    enabled: hasRules ? false : legacyOn,
    channels: hasRules ? [] : legacyChans.slice(),
  })
  const onRows = rules.filter(r => r.enabled)
  return {
    enabled: onRows.length > 0,
    channels: Array.from(new Set(onRows.flatMap(r => r.channels))),
    rules,
  }
}

function txt(v) { return (v || []).join('\n') }
function lst(s) { return String(s || '').split('\n').map(x => x.trim()).filter(Boolean) }
/* JSON 文本解析：失败 → 就地定位到对应输入框（key = missing/FIELD_SEL 键）并返回 null */
function safeJson(s, key, label) {
  try {
    const v = JSON.parse(s)
    return v && typeof v === 'object' && !Array.isArray(v) ? v : null
  } catch (e) { fieldError(key, `${label} JSON 格式错误`); return null }
}

/* 产出去向 mode 归一：仅认 db/none/file，其余（含存量无 mode）→ ''，由调用方按 legacy db 派生。
   （与后端 source_store._normalize_output「缺省/非法 ⇒ db」对应：前端存量源渲染为落库。） */
function _modeOf(out) {
  const m = String((out && out.mode) || '').trim().toLowerCase()
  return m === 'db' || m === 'none' || m === 'file' ? m : ''
}

/* 输出配置「自定义连接」= 内联第三方库直写（只写不查，外部交付库）。与后端 source_store
   _OUTPUT_CONN_TYPES/_normalize_output_conn 同口径：conn.db_type 命中白名单才视为自定义连接，
   否则 output 走平台数据源 datasource_id（原逻辑）。conn 各键均字符串，pass=DB 口令（API 脱敏空回显）。 */
const CONN_TYPES = ['mysql', 'postgresql', 'sqlite']
function connBlank() {
  return { db_type: '', host: '', port: '', user: '', pass: '', db_name: '' }
}
/* 旧源/API 回显（output.conn 缺失或 db_type 不在白名单）→ 空连接对象（=平台数据源模式）；
   白名单 → 6 键回填编辑态。pass 由 API 恒置空，交由写侧「空值保留」保住存量。 */
function _connFrom(c) {
  const b = connBlank()
  if (!c || typeof c !== 'object') return b
  if (!CONN_TYPES.includes(String(c.db_type || '').trim().toLowerCase())) return b
  b.db_type = String(c.db_type || '').trim().toLowerCase()
  b.host = String(c.host || '').trim()
  b.port = String(c.port || '').trim()
  b.user = String(c.user || '').trim()
  b.pass = String(c.pass || '').trim()
  b.db_name = String(c.db_name || '').trim()
  return b
}
function blank() {
  return {
    name: '', type: 'list_page', seeds: '', allowed_domains: '',
    template_id: '',  // v0.35 解析模板血缘（模板市场/预设栏目下落，纯引用不触发重审批）
    data_source_id: '', link_mode: '',  // 归属站点（站点台账）：'' = 不归属 | 'linked' = 归属
    respect_robots: true, user_agent: DEFAULT_UA,
    incremental: false,  // 持续增量（v0.34）：列表/站点地图源只抓「已见基线」之外的新 URL
    fetch_limit: _fetchLimitDefault(),  // 单轮抓取条数（列表/站点地图源逐源可设；默认/上限见 GET /crawl/config）
    content_crypt: false,  // 正文压缩加密落库（v0.41）：content/text 字段落库前 zlib+AES-256-GCM，库内无明文正文
    fetch: { rate_per_min: _rateDefault(), timeout: 15, retry: 2, proxy: '', proxies: '', cookies: '', headers: '', render: '', render_scope: 'all', render_wait: 15, legacy_tls: false, login_url: '', login_form: '' },
    parse: { selector: '', content_selector: '', pagination: '', data_path: '', url_field: '',
             html_under_json: false, embedded_list: 'auto', title_selector: '',
             /* 附件正文（v0.63）：选择器空 = 关闭（默认关，存量源零影响）；这两个是 fallback 判定参数 */
             attachment_selector: '', attachment_mode: 'fallback', attachment_min_chars: 200,
             /* 直连 POST 列表接口（v0.67）：种子 URL 就是接口地址，页码可放在请求体里。
                源级用 **GET/POST 二值**（与后端 _normalize_parse 同口径），缺省 GET = 零存量影响 */
             request_method: 'GET', request_body: '',
             /* 条目链接写在锚点 JS 里（v0.85）：正则 + 模板成对，源级两者都空 = 功能关闭（零存量影响） */
             link_url_regex: '', link_url_template: '',
             include_title: true, include_content: true, max_pages: _listPagesDefault(), fields: [] },
    parse_rules: [],  // 跨站装配源携带的「站点解析快照」（v0.49）：无归属 list_page 按 URL host 逐站选规则
    parse_from_ledger: false,  // v0.54：无归属源是否按种子域名接管站点台账解析。仅装配屏置 true；手配源缺省 false = 台账完全不参与
    schedule: { type: 'manual', cron: '', hour: 8 },  // 新建默认仅手动抓取：不自动定时，用户显式选每天/cron 才排程
    /* 新建源默认落「生成数据专用库」：生成表不再混进业务库（存量源保持原值，⛔ 不静默迁移）。
       `__generated__` 是哨兵值，后端首次落库时建库并注册数据源，见 utils/generated_data.py。 */
    output: { datasource_id: '__generated__', target_table: '', conflict_strategy: 'skip', mode: 'none', file_format: 'csv', conn: connBlank() },
    raw_retention_days: 7,
    drift: { enabled: false, threshold: 50, consecutive: 3, channels: [] },
    alerts: alertsFromRaw(null),  // 事件规则表（三类各一行，全关；漂移行在 form.drift）
    crawl: { max_depth: 4, max_pages: 500, min_content_len: 300 },
  }
}

/* 自定义字段列类型工具（FIELD_SPECS 选项表 / parseSpec·composeSpec 规范串 ↔ 编辑态 / seedFieldParams
   切参缺省补值）v0.50 起集中在 utils/parseProfile.js（台账 LedgerParseEditor 同源，消第四份漂移）。
   本卡只是别名保留模板既有 @change 名。上限 24 与后端 _normalize_fields 一致。 */
const onFieldTypeChange = seedFieldParams  // 切到参数化类型时补缺省值（varchar→255、decimal→(10,2)）

function addParseField() {
  if (form.parse.fields.length >= 24) { app.t('自定义字段最多 24 个', 'error'); return }
  form.parse.fields.push({ name: '', selector: '', type: 'text' })
}
function removeParseField(i) {
  form.parse.fields.splice(i, 1)
}
/* 逐行字段名自检（系统保留名 / 重名）——就地红字。名字清单由后端配置下发（parseProfile 装载），
   此处只查；保存拦截在 buildPayload（同口径）。 */
const parseFieldNameIssues = computed(() =>
  (form.parse.fields || []).map((f, i) => fieldNameIssue(f.name, i, form.parse.fields)))

/* 选择器**语法**体检（行内）：判定在后端 `/crawl/validate-selectors`，前端只渲染文案 ——
   运行时判定就是后端 lxml 那一套，前端 querySelector 是另一套引擎，两套判据必然漂移。
   取不到后端 → 整体不提示。语法合法但匹配不上的判不出来，那走试抓。 */
const selLint = createSelectorLinter(app.api)
/* 键用 `fields.<i>` 与三处结构键并列；后端只当**不透明键**回传（不解析语义），故下标即可 */
function selLintMap() {
  const p = form.parse || {}
  const map = { selector: p.selector, title_selector: p.title_selector, content_selector: p.content_selector,
                attachment_selector: p.attachment_selector }
  const fs = Array.isArray(p.fields) ? p.fields : []
  fs.forEach((f, i) => { map[`fields.${i}`] = f && f.selector })
  return map
}
const parseFieldSelIssues = computed(() =>
  (form.parse.fields || []).map((f, i) => selLint.errors[`fields.${i}`]))
/* 值序列化后比对：selLintMap() 每次返回新对象，按引用比会恒判「变了」→ 每渲染都发请求。
   immediate：编辑已有源时打开即带值（挂载前填好），不加则要等用户动一下才出提示。
   全空时 payload 为空 → 连请求都不发。 */
watch(() => JSON.stringify(selLintMap()), () => selLint.schedule(selLintMap()), { immediate: true })

/* 「验一下」的源草稿（实打目标站，显式点击才调）。与 `buildPayload()` 刻意分开：
   后者会跑必填/SSRF 校验并就地闪错误 —— 点一下「验一下」不该被整张表单的必填项绑架。
   这里只带**影响抓取结果**的字段；没有种子 = 没有样本页可验，返回 null（按钮自隐）。 */
function verifyDraft() {
  const seeds = lst(form.seeds)
  if (!seeds.length) return null
  const loginUrl = form.fetch.login_url.trim()
  let loginForm = {}
  if (loginUrl && form.fetch.login_form.trim()) {
    try { loginForm = JSON.parse(form.fetch.login_form) } catch (e) { loginForm = {} }
  }
  return {
    type: form.type,
    seeds,
    allowed_domains: lst(form.allowed_domains),
    data_source_id: (form.data_source_id || '').trim(),
    link_mode: form.link_mode || '',
    respect_robots: form.respect_robots,
    user_agent: form.user_agent.trim() || DEFAULT_UA,
    fetch: {
      timeout: Number(form.fetch.timeout) || 15,
      retry: Number(form.fetch.retry) || 0,
      proxy: form.fetch.proxy.trim(),
      proxies: lst(form.fetch.proxies),
      cookies: form.fetch.cookies || '',
      headers: form.fetch.headers || '',
      render: form.fetch.render.trim(),
      render_scope: form.fetch.render_scope || 'all',
      render_wait: form.fetch.render_wait,
      legacy_tls: !!form.fetch.legacy_tls,
      login: loginUrl ? { url: loginUrl, form: loginForm } : {},
    },
    parse: form.parse,
  }
}

/* 从模板载入：合并模板结构预设到表单（种子/域名留空待用户填入真实目标） */
function applyTemplate(t) {
  const s = t.source || {}
  const b = blank()
  form.template_id = t.id || ''  // 模板血缘（保存后 cs 落该引用，删除守卫扫描它）
  form.name = t.name || ''
  form.type = s.type || b.type
  form.respect_robots = s.respect_robots ?? b.respect_robots
  form.user_agent = s.user_agent || b.user_agent
  form.incremental = s.incremental === true  // 模板可带增量预设；缺省关
  form.content_crypt = s.content_crypt === true  // 模板可带正文压缩加密预设；缺省关
  form.fetch = { ...b.fetch, ...(s.fetch || {}) }
  form.parse = { ...b.parse, ...(s.parse || {}) }
  /* 模板字段类型缺省/旧四 token → parseSpec 归一到编辑态（text 兜底），与后端归一一致 */
  if (!Array.isArray(form.parse.fields)) form.parse.fields = []
  form.parse.fields = form.parse.fields.map(f => {
    const { type, length, precision, scale } = parseSpec(f && f.type)
    return { name: String((f && f.name) || '').trim(), selector: String((f && f.selector) || '').trim(), type, length, precision, scale }
  }).filter(f => f.name || f.selector)  // 存量空行剔除，避免白占一行
  form.schedule = { ...b.schedule, ...(s.schedule || {}) }
  form.output = { ...b.output, ...(s.output || {}) }
  /* 模板 = 存量落库意图的预置（冲突策略/目标表面向 db），无显式 mode → 派生 db（legacy 语义不变）；
     纯新建默认 none 只在 blank()（无模板）成立，避免模板工作流「静默不再落库」的意外。 */
  if (!_modeOf(s.output || {})) {
    form.output.mode = 'db'
    form.output.file_format = ''
  }
  form.raw_retention_days = s.raw_retention_days ?? b.raw_retention_days
  form.drift = { ...b.drift, ...(s.drift || {}) }
  form.alerts = alertsFromRaw(s.alerts)  // 模板 alerts（旧 enabled/channels 形态或 rules）→ 规则表
  form.crawl = { ...b.crawl, ...(s.crawl || {}) }
  form.fetch_limit = _fetchLimitOf(s.fetch_limit)  // 模板可带单轮抓取条数预设；缺省回全局默认
  // 模板不含真实 URL：由用户填入目标站点。已填种子/域名（先粘 URL 再应用模板）则保留不覆盖
  form.seeds = lst(form.seeds).length ? form.seeds : ''
  form.allowed_domains = lst(form.allowed_domains).length ? form.allowed_domains : ''
}

const fromTemplate = computed(() => !!props.template && !isEdit)

/* 「正文」开关提示随源类型变化：整站/API 关正文有各自后果需讲清 */
const contentFlagNote = computed(() => {
  const t = form.type
  if (t === 'whole_site') return '正文用于甄别内容页；取消后不再按正文长度过滤，每个抓到的站内页都会产出一行（含导航页）'
  if (t === 'api') return '正文即接口返回体原文（API 无可配字段）；取消后每页仅 URL 行'
  return '整页 / 内容选择器文本；取消后每页仍产出一行、正文不保存'
})

/* 「内容提取配置」卡脚下那行说明：**优先报「已关闭」**（对应字段恒为空、其选择器整段不执行 —— 这是
   最难自查的一类配置错误，表现与「选择器写错」完全一致），没关才回落到类型相关的正文副作用说明。
   与后端判定同口径 = 只认字面 false（parse.get(k, True) is not False）。 */
const extractFlagNote = computed(() => {
  const off = []
  if (form.type !== 'api' && form.parse.include_title === false) off.push('标题')
  if (form.parse.include_content === false) off.push('正文')
  if (off.length) {
    // v0.70：附件与正文**解绑** —— 关正文不再等于「不下附件」。这句必须跟着「已关闭」一起出现，
    // 否则想「只要文件」的用户会顺手把正文关掉，然后奇怪为什么一个原件都没下（正是解绑前的坑）。
    const attach = form.parse.include_content === false
      ? '附件不受影响：配了「附件选择器」（或站点开了「自动识别附件」）的仍会下载原件、随导出交付。'
      : ''
    return `已关闭「${off.join('」「')}」——对应字段将恒为空、其选择器不再执行（每页仍产出一行）。${attach}`
  }
  return contentFlagNote.value
})
const flagsOff = computed(() =>
  (form.type !== 'api' && form.parse.include_title === false) || form.parse.include_content === false)

/* ── 简单模式自动识别（E3 / gaps doc A+B）：POST /crawl/detect 抓一次目标页 → 类型/标题/推荐模板 ── */
const detecting = ref(false)
const detectResult = ref(null)
async function detect() {
  const urls = lst(form.seeds)
  if (!urls.length) { fieldError('seeds', '请先填写种子 URL'); return }
  detecting.value = true
  detectResult.value = null
  try {
    const r = await app.api('/api/v1/crawl/detect', { method: 'POST', body: { url: urls[0] } })
    detectResult.value = await r.json()
    const dr = detectResult.value
    if (dr && dr.ok) {
      if (!form.name.trim() && dr.title) form.name = dr.title.slice(0, 50)  // 标题自动命名
      if (!fromTemplate.value && dr.type) form.type = dr.type  // 无模板时类型取识别结果；有模板以模板为准
    }
  } catch (e) {
    detectResult.value = { ok: false, message: e.message || '识别失败' }
  } finally { detecting.value = false }
}
const detectedTemplate = computed(() => {
  const dr = detectResult.value
  if (!dr || !dr.ok || !dr.template_id) return null
  return store.templates.find(t => t.id === dr.template_id) || null
})
function applyDetectedTemplate() {
  const t = detectedTemplate.value
  if (!t) return
  applyTemplate(t)  // 保留已填种子/域名（applyTemplate 已改为不覆盖非空）
}
function typePill(type) {
  const colors = {
    list_page: ['var(--c-accent-soft)', 'var(--c-accent)'],
    single_page: ['var(--c-info-light)', 'var(--c-info)'],
    sitemap: ['var(--c-success-light)', 'var(--c-success)'],
    api: ['var(--c-warning-light)', 'var(--c-warning-strong)'],
  }
  const [bg, fg] = colors[type] || ['var(--c-surface-alt)', 'var(--c-text-secondary)']
  return { background: bg, color: fg, borderColor: 'transparent' }
}

const form = reactive(blank())

/* none/file 去向的留存说明文案：快照保留天数（crawl_config 快照 TTL，0=永久） */
const snapshotTtlText = computed(() => {
  const ttl = Number(store.crawlConfig.snapshot_ttl_days) || 0
  return ttl > 0 ? `约 ${ttl} 天` : '永久保留'
})
const seedChecks = ref([])  // 勾选中的入口链接 URL（↔ form.seeds 双向）；须在 isEdit 预填调用 syncChecks 前声明

/* ── 归属站点联动：下拉选项 / 勾选入口链接 ↔ 种子 URL 双向同步 ──
   - 归属某站点 → 服务端强制 allowed_domains = 该源主域名（前端只读提示 + 兜底）；
   - 勾选列表 = 该站点启用的入口链接，勾选即并入 seeds；手改种子时反同步勾选。
   注意：selectedDs/seedLinks 必须声明在下方 isEdit 预填的 syncChecks() 调用之前——
   syncChecks 在 setup 期同步执行并读 seedLinks.value，声明在后会触发 TDZ 崩溃，弹窗挂载失败。 */
const linkedOptions = computed(() =>
  dsStore.dataSources.filter(d => d.enabled || d.id === form.data_source_id))  // 启用 + 当前归属（已停用也可见）
const selectedDs = computed(() => dsStore.dataSources.find(d => d.id === form.data_source_id) || null)
const seedLinks = computed(() => presetUrlsOf(selectedDs.value && selectedDs.value.urls))
/* 「有链接但全被停用」数（= 总数 − 启用数）：空态文案与配色据此区分「真·没有」与「有但停用」 */
const disabledUrlCount = computed(() => {
  const urls = (selectedDs.value && selectedDs.value.urls) || []
  return urls.length - seedLinks.value.length
})
const linkLocked = computed(() => form.link_mode === 'linked' && !!selectedDs.value)
/* v0.50.1 归属站点「台账解析」继承提示：台账层（站点解析默认 + 入口链接独立解析）在合规检查与运行时
   按「入口覆盖 > 站点默认 > 本源级 parse」逐键生效——本表单解析卡是**兜底最低优先级**，留空 ≠ 不解析。
   快捷模式（只填名称/种子/类型/血缘）尤其容易被读成「选了站点却没代入解析」，故两屏都提示。
   该站台账一层都没配 → 返回 null 不出提示（不添噪）。 */
const ledgerParseHint = computed(() => {
  if (form.link_mode !== 'linked') return null
  const ds = selectedDs.value
  if (!ds) return null
  const pdN = lpDeclaredCount(ds.parse_default)
  const poN = (ds.urls || []).filter(u => lpMeaningful(u.parse_override)).length
  if (!pdN && !poN) return null
  return { name: ds.name || ds.domain || '该站点', pdN, poN }
})
/* 站点授权域名范围文本 = 主域名 + 附加授权域名（extra_domains，JS/API 真实请求扩展域）。
   已归属源的 allowed_domains 与后端 site_authorized_domains 同口径：站点改附加域后
   新建/同步即带新范围，运行期也由服务端按站点实时范围放行。 */
const scopeDomainText = ds => txt([(ds && ds.domain) || '', ...((ds && ds.extra_domains) || [])].filter(Boolean))

/* 站点**抓取授权范围**文本（后端 security.site_fetch_scope 的只读镜像）：站点开「不限制域名」
   → 空串（= 不限，引擎侧空 allowed_domains 全放行）。只用于「归属后本框会是什么」的展示与预填。
   ⚠️ 与 scopeDomainText 的分工不可混：那个是**归属域名集**，还要拿去建 parse_rules 的 domains
   （:1719）与种子域名匹配（:1852/:1886）——让它跟着开关变空，那些解析规则会静默失配成死规则。 */
const scopeFetchText = ds => ((ds && ds.unrestricted_domains) ? '' : scopeDomainText(ds))
/* 归属站点是否开着「不限制域名」（只读站点行下发值，前端不镜像判定规则） */
const linkedUnrestricted = computed(() => linkLocked.value && !!(selectedDs.value && selectedDs.value.unrestricted_domains))

/* 装配带解析：站点 parse_default → 源 parse_rules 规则快照（v0.49→v0.50）。
   parse_default 自 v0.50 可带运行时行为键（max_pages / include_* / fields），但装配快照**只**取结构 +
   html 白名单（下方 PD_TEXT_KEYS + html_under_json，与后端 _normalize_parse_rules 剥三键双保险）——
   max_pages/include 多站路径引擎读 base 本就无效、fields 一贯源级自写，故不进规则（结构性不变）。
   无 parse_default 的站不产规则 → 该站种子落回表单 base parse。 */
const PD_TEXT_KEYS = ['content_selector', 'title_selector', 'selector', 'pagination', 'data_path', 'url_field', 'attachment_selector',
                      // link_url_regex / link_url_template（v0.85）：结构性键（后端 _SITE_PARSE_KEYS 同族），
                      // 站点解析默认会随域名规则下发。漏在这里 → 本表单派生的规则快照把两键静默丢掉，
                      // 装配源那侧就再也拿不到正则（「配了却不生效」的镜像位点坑）。
                      'link_url_regex', 'link_url_template']
function hasParseDefault(ds) {
  const pd = (ds && typeof ds.parse_default === 'object' && ds.parse_default) || {}
  if (pd.html_under_json === true) return true
  return PD_TEXT_KEYS.some(k => String(pd[k] || '').trim())
}
/* v0.49.1 override 规范化指纹（剔空后的键集合，与后端 _normalize_site_parse 口径一致）——判“是否同一种覆盖” */
function poKey(o) {
  const p = {}
  if (o && typeof o === 'object') {
    for (const k of PD_TEXT_KEYS) { const v = String(o[k] || '').trim(); if (v) p[k] = v }
    if (o.html_under_json === true) p.html_under_json = true
  }
  return JSON.stringify(p)
}
/* 台账层 parse 归一（白名单键 + html_under_json 真布尔 + 行为键）——与后端 source_store._normalize_site_parse
   同口径的可编辑子集。URL 规则**保留行为键**（v0.58：max_pages/include_* 随入口链接 override），
   域名规则在落库时由后端剥掉它们，前端此处不预剥（serializeParseRules 只吃 domains+结构键）。 */
const PO_BEHAVIOR_KEYS = ['max_pages', 'include_title', 'include_content', 'attachment_mode', 'attachment_min_chars']
function normPo(o) {
  const parse = {}
  for (const k of PD_TEXT_KEYS) { const v = String(o[k] || '').trim(); if (v) parse[k] = v }
  if (o.html_under_json === true) parse.html_under_json = true
  // Jpage 内嵌列表：结构键（与 html_under_json 同类，随域名/入口链接规则一并落库）
  if (String(o.embedded_list || '') === 'off') parse.embedded_list = 'off'
  for (const k of PO_BEHAVIOR_KEYS) if (o[k] !== undefined && o[k] !== null && o[k] !== '') parse[k] = o[k]
  return parse
}
/* 站点解析默认的规范化快照（**不含**任何入口链接 override）——域名规则的底。
   override 自 v0.58 起**不再摊平进整源**，而是按 URL 精确分流成 URL 规则（见 urlOverrideRows），
   否则同域名的其它栏目种子会被这条 override 污染（湖北 gat.hubei.gov.cn 事故的成因）。 */
function baseSiteParse(ds) {
  const pd = (ds && typeof ds.parse_default === 'object' && ds.parse_default) || {}
  return normPo(pd)
}
/* 本条源被选种子中带 parse_override 的 → URL 规则素材 `[{url, parse}]`（入口链接独立解析，v0.58）。
   与后端 access._url_override_rules 同口径：按 URL trim 后精确相等命中，每条种子至多一条。 */
function urlOverrideRows(ds, chosenUrls) {
  const out = []
  const urlRows = (ds && Array.isArray(ds.urls)) ? ds.urls : []
  for (const url of chosenUrls) {
    const su = String(url || '').trim()
    if (!su) continue
    for (const row of urlRows) {
      if (String((row && row.url) || '').trim() !== su) continue
      const po = (row && row.parse_override && typeof row.parse_override === 'object') ? row.parse_override : null
      if (po && poKey(po) !== '{}') out.push({ url: su, parse: normPo(po) })
      break  // 该种子只判一次
    }
  }
  return out
}
function ruleDomains(r) {
  if (Array.isArray(r && r.domains)) return r.domains.map(x => String(x || '').trim()).filter(Boolean)
  return lst((r && r.domains) || '')
}
function ruleUrls(r) {
  if (Array.isArray(r && r.urls)) return r.urls.map(x => String(x || '').trim()).filter(Boolean)
  return lst((r && r.urls) || '')
}
/* parse_rules → 可落库形态（空规则剔除——与后端 _normalize_parse_rules 同口径，本地先净一道）：
   **URL 规则** `{urls, parse}` 保留行为键（入口链接级，天然单 URL）；**域名规则** `{domains, parse}`
   只带结构键（多站路径读各源 base，行为键剥除——与后端一致）。 */
function serializeParseRules(rules) {
  if (!Array.isArray(rules)) return []
  const out = []
  for (const r of rules) {
    const src = (r && typeof r.parse === 'object' && r.parse) || {}
    const urls = ruleUrls(r)
    if (urls.length) {
      const parse = normPo(src)          // URL 规则：含行为键
      if (Object.keys(parse).length) out.push({ urls, parse })
      continue
    }
    const parse = {}
    for (const k of PD_TEXT_KEYS) {
      const v = String(src[k] || '').trim()
      if (v) parse[k] = v
    }
    if (src.html_under_json === true) parse.html_under_json = true
    const domains = ruleDomains(r)
    if (domains.length && Object.keys(parse).length) out.push({ domains, parse })
  }
  return out
}

/* ── 装配源「站点解析规则」面板（v0.50.1）──────────────────────────────────────────
   parse_rules 是**装配那一刻**的站点台账快照，引擎不回查库（engine._rules_of 明写「运行确定性 +
   试抓自包含」）—— 站点后来改了「解析默认 / 入口链接独立解析」，规则不会自动跟进。此前这块在界面上
   既看不见也刷不了，只能重建源（丢 id / 历史 / 落库表）。下面按「本源种子域名 → 归属站点」重放一遍
   rulesFromSites（站点解析默认 → 域名规则；入口链接 override → URL 规则）派生规则，覆盖 form.parse_rules
   （保存即生效；纯前端，不动引擎）。 */
function bareD(s) {
  let v = String(s || '').trim().toLowerCase()
  if (!v) return ''
  v = v.replace(/^[a-z][a-z0-9+.-]*:\/\//, '').split('/')[0].split('?')[0]  // 去 scheme / path / query
  return v.replace(/:\d+$/, '').replace(/\.$/, '')                          // 去端口 / 尾点
}
function siteDomains(ds) {
  return [(ds && ds.domain) || '', ...((ds && ds.extra_domains) || [])].map(bareD).filter(Boolean)
}
function hostInSite(host, ds) {
  if (!host) return false
  return siteDomains(ds).some(d => host === d || host.endsWith('.' + d))  // 子域同判（与后端 host_in_allowed 同口径）
}
/* 本源种子能归因到的站点（各带命中的种子）——「刷新解析规则」的重放作用域 */
const ruleSites = computed(() => {
  const seeds = lst(form.seeds)
  const out = []
  if (!seeds.length) return out
  for (const ds of dsStore.dataSources) {
    const chosen = seeds.filter(u => hostInSite(bareD(u), ds))
    if (chosen.length) out.push({ ds, chosen })
  }
  return out
})
/* 面板显示条件：**无归属 + 已打标**的 list_page 源（= 跨站装配源）且种子能被站点台账解释。
   归属源不显示 —— 它走 effective_source 实时继承站点台账，本就不需要快照（也没有规则）；
   未打标的手配源也不显示 —— 后端 effective_source 对它们恒清 parse_rules，台账完全不参与
   （v0.54：接管是显式标记专属，见 parse_from_ledger）。 */
const showRulePanel = computed(() => form.type === 'list_page' && !form.data_source_id
  && form.parse_from_ledger
  && (form.parse_rules.length > 0 || ruleSites.value.length > 0))
/* 反向提示（v0.54）：无归属源有同域台账站点、却**未**启用台账解析 —— 说明「域名相同≠会被接管」，
   免得用户看到站点档案里同域站配了解析就以为源级填了也没用。刻意中性（非警告色）：不受影响，
   不需要据此改变行为。 */
const ledgerIdleNote = computed(() => {
  if (form.type !== 'list_page' || form.data_source_id || form.parse_from_ledger) return null
  const names = ruleSites.value.map(({ ds }) => ds.name || ds.domain).filter(Boolean)
  if (!names.length) return null
  return names
})
/* 站点 → 规则（与后端 access._apply_ledger_rules 同口径）：先按被选种子发 **URL 规则**（入口链接
   独立解析，v0.58，带行为键），再发该站 **域名规则**（parse_default，仅结构键）。 */
function rulesFromSites(sites) {
  const out = []
  for (const { ds, chosen } of sites) {
    for (const { url, parse } of urlOverrideRows(ds, chosen)) out.push({ urls: [url], parse })
    const parse = baseSiteParse(ds)
    if (Object.keys(parse).length) out.push({ domains: lst(scopeDomainText(ds)), parse })
  }
  return serializeParseRules(out)
}
/* 按**当前**站点台账实时派生的规则（与后端 access._apply_ledger_rules 同口径）——这就是运行时
   实际生效的那份（运行/合规/试抓预览都走 effective_source，站点改了即时生效，无需任何手动刷新）。
   派生不出（站点都没配解析）→ 空数组，运行时回落存储快照/源级解析卡。 */
const derivedRules = computed(() => rulesFromSites(ruleSites.value))
/* 该条站点规则相对源级 parse 盖掉了哪些键（值真的不同才列）——装配源排障的关键一行：
   同一键各站取值不同时，只看键名根本不知道谁在生效（2026-09-11 那次「源级改了不生效」就卡在这）。 */
function ruleOverrideLabels(parse) {
  const d = parseOverrideDiff(form.parse, parse)
  return Object.keys(d).filter(k => d[k].changed).map(k => PARSE_KEY_LABELS[k] || k)
}
/* 面板展示用：实时派生优先；派生为空时显示存库快照（运行时同样会用它兜底）。
   逐行预挂 `_ovr`（被本规则盖过源级的键名），免得模板里对同一行重复算两遍。 */
const shownRules = computed(() => {
  const rows = derivedRules.value.length ? derivedRules.value : form.parse_rules
  return (Array.isArray(rows) ? rows : []).map(r => ({ ...r, _ovr: ruleOverrideLabels(r.parse) }))
})
/* 规则行头：URL 规则（v0.58）标「入口链接 · <url>」，域名规则标域名（多域 join）。 */
function ruleHeadOf(r) {
  const urls = ruleUrls(r)
  if (urls.length) return `入口链接 · ${urls.join(' · ')}`
  const doms = ruleDomains(r)
  return doms.length ? doms.join(' · ') : '（无域名）'
}
/* 规则解析摘要（只读徽标，同详情抽屉 poSummary 口径；空对象 = 该条会落回源级兜底，前端会剔除）。

   **必须带值**：旧实现只打键名（「正文 · 标题」），装配源跨站时同一键各站取值不同 —— 等于没有信息，
   用户看不出站点规则到底把正文抽成了什么，也就发现不了它盖掉了自己填的源级选择器。 */
function ruleSummary(parse) {
  const p = (parse && typeof parse === 'object') ? parse : {}
  const out = []
  const put = (label, v) => out.push(`${label} ${_clip(v)}`)
  if (p.selector) put('条目', p.selector)
  if (p.data_path) put('路径', p.data_path)
  if (p.html_under_json === true) out.push('HTML 片段')
  if (p.pagination) out.push('分页')
  if (p.content_selector) put('正文', p.content_selector)
  if (p.title_selector) put('标题', p.title_selector)
  if (p.url_field) put('URL 字段', p.url_field)
  return out.length ? out.join(' · ') : '（无结构键）'
}
/* 摘要里的选择器截断：union 选择器动辄上百字符会把整行撑爆；完整值走外层 title 悬浮 */
function _clip(v) {
  const s = String(v || '')
  return s.length > 44 ? s.slice(0, 44) + '…' : s
}

/* ── 逐键「被上层接管」视图（v0.53）：源表单解析卡与装配面板共用 ────────────────────────
   优先级自 v0.49.1 起是「入口 > 站点 > 源级，**按键无条件覆盖**」—— 源级这一层随时可能整项被
   盖掉，而本卡此前把它显示成正常的已配置状态，用户改完不生效只能靠猜。两种源形态各取上层：

   - 归属源：上层 = 该站点 parse_default（**全部**种子）；另有本条源选中的种子 URL 的入口 parse_override
     ——自 v0.58 起 override 是 **URL 规则**，只作用于那**一条**链接，故逐链接单列出处（不再摊平整源）；
   - 无归属装配源：上层 = 按种子域名实时派生的各站规则（derivedRules 已按 access._apply_ledger_rules
     口径实现），同一键可能多站各声明一份（域名规则）、或某条入口链接单独声明一份（URL 规则）分流生效。

   返回 `{ key: { values:[{v,from}], mine, changed } }`；只含被声明的键，空 = 本卡没被接管。 */
/* 「POST 直连」是否选中（源级 = GET/POST 二值，这里只判 POST）——只控制请求体输入框显隐。
   请求体本身**照旧留在 form.parse 里**：切回 GET 再切回来时用户填的内容还在（不因显隐丢草稿）。 */
const postDirect = computed(() => form.parse.request_method === 'POST')

const overrideKeys = computed(() => {
  const out = {}
  const ds = selectedDs.value
  if (form.link_mode === 'linked' && ds) {
    const nm = ds.name || ds.domain || '该站点'
    // 站点默认（域名规则）：作用于本条源的**全部**种子
    const pd = baseSiteParse(ds)
    for (const [k, d] of Object.entries(parseOverrideDiff(form.parse, pd))) {
      out[k] = { values: [{ v: d.theirs, from: `站点「${nm}」解析默认` }], mine: d.mine, changed: d.changed }
    }
    // 入口链接独立解析（URL 规则，v0.58）：**只作用于那一条种子**，故逐链接单列出处——
    // 不再把 override 摊平整源（否则会谎称源级这键在本源全局不生效）
    for (const { url, parse } of urlOverrideRows(ds, lst(form.seeds))) {
      for (const [k, d] of Object.entries(parseOverrideDiff(form.parse, parse))) {
        const e = out[k] || (out[k] = { values: [], mine: d.mine, changed: false })
        const from = `站点「${nm}」入口链接独立解析（仅 ${url}）`
        if (!e.values.some(x => x.v === d.theirs && x.from === from)) e.values.push({ v: d.theirs, from })
        if (d.changed) e.changed = true
      }
    }
    return out
  }
  // 无归属分支只在**已打标**时才有「被接管」可言（v0.54）；未打标 → 本卡不受任何站点影响，空视图。
  if (!form.parse_from_ledger) return out
  for (const r of derivedRules.value) {
    const urls = ruleUrls(r)
    const dom = urls.length ? urls.join(' · ') : (ruleDomains(r).join(' · ') || '站点规则')
    const tail = urls.length ? '（入口链接独立解析，非本源归属）' : '（非本源归属，仅域名相同）'
    for (const [k, d] of Object.entries(parseOverrideDiff(form.parse, r.parse))) {
      const e = out[k] || (out[k] = { values: [], mine: d.mine, changed: false })
      if (!e.values.some(x => x.v === d.theirs)) e.values.push({ v: d.theirs, from: `站点规则 ${dom}${tail}` })
      if (d.changed) e.changed = true
    }
  }
  return out
})
/* 解析卡顶部汇总（只在**有取值差异**时出）：逐行徽标已标，这里给「一共几项、改了白改」的总账。
   全部同值时不出 —— 与「不需要 toast」同口径：用户不需要据此改变行为就不打扰。 */
const overrideNote = computed(() => {
  const changed = Object.keys(overrideKeys.value).filter(k => overrideKeys.value[k].changed)
  if (!changed.length) return null
  return { n: changed.length, labels: changed.map(k => PARSE_KEY_LABELS[k] || k) }
})
/* 覆盖行取值的人话化（v0.64）：附件「取材方式」的取值是内部枚举（见 ATTACHMENT_MODE_LABELS），原样码出来
   用户对不上号；选择器类**保持原文**（那正是用户要找、要改的东西）。 */
function ovrDisplay(k, v) {
  if (k === 'attachment_mode') return ATTACHMENT_MODE_LABELS[String(v)] || String(v)
  if (k === 'request_method') return REQUEST_METHOD_LABELS[String(v)] || String(v)
  return v
}
/* 会被台账层逐个盖掉的键 → 逐行标注。附件那两个**行为键** v0.64 补进来：它们同样按键无条件
   覆盖源级，此前不在列表里 → 「本卡这项运行时用的是什么」整段不可见（与选择器同一条透明化诉求）。
   v0.65 起拆成两组：附件三键的**字段体**已搬进下方独立的「附件正文」虚线块，徽标自然要跟着走 ——
   否则用户改的字段在一块、说它不生效的提示在上一块。⚠️ overrideKeys / overrideNote 遍历的是
   parseOverrideDiff 的**返回键集**，与这里的划分无关，拆数组不影响「本卡被 N 项接管」总账。 */
const OVR_ROW_KEYS_MAIN = ['title_selector', 'content_selector']
const OVR_ROW_KEYS_ATTACH = ['attachment_selector', 'attachment_mode', 'attachment_min_chars']
// v0.67 请求形态两键：徽标跟着字段走（与附件同理由），落在「列表接口」区的 POST 块内
const OVR_ROW_KEYS_REQ = ['request_method', 'request_body']
// v0.85 链接正则两键：徽标跟着字段走（同理由），落在列表接口区新增的「链接正则」块内
const OVR_ROW_KEYS_LINKURL = ['link_url_regex', 'link_url_template']

/* ── ASSEMBLE 屏（v0.47）：按栏目类型跨站装配集合源（PICK 第 4 卡） ──
   打标体系 = 入口链接 col_type（主题向，与页面结构 url_type 正交）。装配 = 把全部启用站点里
   打同一 col_type 的启用入口链接并为种子、授权域名 = 各归属站点范围并集 → 一只
   「无归属 list_page」源（等效跨站 whole_site：列表页→详情，不深挖板块子树）。
   注意：装配必须无归属 —— 归属会被 _resolve_data_source_link / effective_source 强覆盖成单站范围。 */
const assembleCol = ref('')                       // 装配筛选的栏目类型（可自由输入新值）
const assembleColTrim = computed(() => assembleCol.value.trim())
const assembleReady = computed(() => assembleMatch.value.entries.length > 0)
const assembleMatch = computed(() => {
  const key = assembleColTrim.value
  if (!key) return { entries: [], siteRows: [], domainCount: 0 }
  const lower = key.toLowerCase()
  const seen = new Set()          // URL 跨站去重
  const entries = []              // [{url, ds}]
  const siteMap = new Map()       // ds.id → {ds, count}
  const domainSet = new Set()
  for (const ds of dsStore.dataSources) {
    if (!ds.enabled) continue                       // 范围 = 全部启用站点
    for (const u of (ds.urls || [])) {
      if (u.enabled === false) continue             // 排除停用行
      if (String(u.col_type || '').trim().toLowerCase() !== lower) continue
      const url = (u.url || '').trim()
      if (!url || seen.has(url)) continue            // 空 / 已并入 → 跳过
      seen.add(url)
      entries.push({ url, ds })
      const row = siteMap.get(ds.id) || { ds, count: 0 }
      row.count++
      siteMap.set(ds.id, row)
      for (const line of lst(scopeDomainText(ds))) domainSet.add(line)
    }
  }
  return { entries, siteRows: [...siteMap.values()], domainCount: domainSet.size }
})
/* v0.49 装配解析覆盖统计：多少匹配站点已配解析默认（parse_default）会随站携带成规则；
   未配的站种子落回表单 base parse（等同 v0.47 装配行为，需在简单屏自填或回源配）。 */
const assemblePdCoverage = computed(() => {
  const rows = assembleMatch.value.siteRows || []
  return { withPd: rows.filter(r => hasParseDefault(r.ds)).length, total: rows.length }
})

/* 输入建议词 = 后端词表（含已策展未使用的词）+ 全启用站点实标值去重（下拉仅建议，可自填新值） */
const assembleSuggest = computed(() => {
  const set = new Set(dsStore.colTypeVocab)
  for (const ds of dsStore.dataSources) {
    if (!ds.enabled) continue
    for (const u of (ds.urls || [])) {
      const c = String(u.col_type || '').trim()
      if (c) set.add(c)
    }
  }
  return [...set]
})

function openAssemble() { stage.value = 'assemble' }  // 第 4 卡直达装配屏

/* 生成动作：把匹配结果填成无归属 list_page 源 → 简单屏复核（用户可再编辑/转高级/保存草稿） */
function runAssemble() {
  const m = assembleMatch.value
  const colType = assembleColTrim.value
  if (!m.entries.length) return   // 所选栏目类型无可装配的入口（装配屏空态已明示）→ 静默
  const domains = []
  for (const { ds } of m.siteRows) {
    for (const line of lst(scopeDomainText(ds))) {
      if (!domains.includes(line)) domains.push(line)
    }
  }
  form.name = `「${colType}」栏目 · ${m.siteRows.length} 站 ${m.entries.length} 栏目`
  form.link_mode = ''                    // 无归属：allowed_domains 原样落库（归属会被站点范围强覆盖）
  form.data_source_id = ''
  form.parse_from_ledger = true          // v0.54 装配屏是「按站点台账解析」的**唯一**置位入口（手配源默认不接管）
  form.type = 'list_page'
  form.template_id = ''
  form.seeds = txt(m.entries.map(e => e.url))
  form.allowed_domains = txt(domains)
  /* v0.49 装配带解析：每站携带其 parse_default 快照成一条**域名规则**；v0.58 该站被选种子若带
     url 级解析覆盖（parse_override），则该条种子单独成一条 **URL 规则**（入口链接独立解析，带行为键），
     引擎按 URL 精确分流——不再把 override 摊平进整站（否则同域名的其它栏目种子会被污染）。
     无解析的站落回表单 base parse（行为同 v0.47）。 */
  form.parse_rules = rulesFromSites(
    m.siteRows.map(({ ds }) => ({ ds, chosen: m.entries.filter(e => e.ds && e.ds.id === ds.id).map(e => e.url) })))
  stage.value = 'form'
  mode.value = 'simple'
  missing.value = { name: '', seeds: '', allowed_domains: '', cookies: '', headers: '', login_form: '', conn: '' }
}

if (fromTemplate.value) {
  applyTemplate(props.template)
}
if (isEdit) {
  const s = props.source
  const f = s.fetch || {}, p = s.parse || {}, sc = s.schedule || {}, d = s.drift || {}, c = s.crawl || {}, al = s.alerts || {}
  form.name = s.name || ''
  form.type = s.type || 'list_page'
  form.seeds = txt(s.seeds)
  form.allowed_domains = txt(s.allowed_domains)
  form.respect_robots = s.respect_robots !== false
  form.user_agent = s.user_agent || ''
  form.fetch = {
    rate_per_min: f.rate_per_min ?? _rateDefault(), timeout: f.timeout ?? 15, retry: f.retry ?? 2,
    proxy: f.proxy || '', proxies: txt(f.proxies),
    cookies: f.cookies && Object.keys(f.cookies).length ? JSON.stringify(f.cookies, null, 2) : '',
    headers: f.headers && Object.keys(f.headers).length ? JSON.stringify(f.headers, null, 2) : '',
    render: f.render || '',
    render_scope: f.render_scope === 'list_only' ? 'list_only' : 'all',
    render_wait: f.render_wait ?? 15,
    legacy_tls: !!f.legacy_tls,
    login_url: (f.login && f.login.url) || '',
    login_form: f.login && f.login.form && Object.keys(f.login.form).length ? JSON.stringify(f.login.form, null, 2) : '',
  }
  form.parse = { selector: p.selector || '', content_selector: p.content_selector || '', pagination: p.pagination || '',
                 data_path: p.data_path || '', url_field: p.url_field || '', html_under_json: p.html_under_json === true,
                 title_selector: p.title_selector || '',
                 /* 附件正文（v0.63）：选择器缺省即关；模式只认 ATTACHMENT_MODES（与后端白名单同源，
                    不写成二值三元 —— 新档位会被静默压回 fallback）；阈值 0 是**合法值**
                    （恒用附件），存量缺键回落 200 —— 不可写 `|| 200` 吞掉 0 */
                 attachment_selector: p.attachment_selector || '',
                 attachment_mode: ATTACHMENT_MODES.includes(String(p.attachment_mode || ''))
                   ? String(p.attachment_mode) : 'fallback',
                 attachment_min_chars: _minCharsOf(p.attachment_min_chars) ?? ATTACHMENT_MIN_CHARS_DEFAULT,
                 /* Jpage 内嵌列表：只有显式 off 才是非默认，其余一律回显 auto（与后端 normalize 同口径） */
                 embedded_list: p.embedded_list === 'off' ? 'off' : 'auto',
                 /* 直连 POST 列表接口（v0.67）：源级是 **GET/POST 二值**（后端 _normalize_parse
                    恒写值，缺键 = GET）—— 与台账层的「空串 = 不声明」**不是同一形态**，故这里
                    回显的是字面 GET/POST 而不是 ''。请求体原样回显（不 trim）。 */
                 request_method: p.request_method === 'POST' ? 'POST' : 'GET',
                 request_body: p.request_method === 'POST' ? String(p.request_body || '') : '',
                 /* 链接正则（v0.85）：源级是「两键各自独立文本」，未配对的值照样落库
                    （后端 _link_url_pair 只做类型收口、不丢弃；配对与否由合规自检带证据驳回） */
                 link_url_regex: String(p.link_url_regex || ''), link_url_template: String(p.link_url_template || ''),
                 /* 最大抓取列表页回显（存量缺省 → 全局默认，保存即固化）；非 list_page 不下发 */
                 max_pages: _listPagesOf(p.max_pages),
                 /* 默认抓取开关：存量缺键/undefined 均视为开（!== false），编辑回显才不失真 */
                 include_title: p.include_title !== false, include_content: p.include_content !== false,
                 fields: Array.isArray(p.fields)
                   ? p.fields.map(f => {
                       const { type, length, precision, scale } = parseSpec(f && f.type)
                       return { name: String((f && f.name) || '').trim(), selector: String((f && f.selector) || '').trim(),
                                type, length, precision, scale }
                     }).filter(f => f.name || f.selector)  // 存量空行剔除，避免白占一行
                   : [] }
  /* 跨站装配源已带规则（parse_rules）→ 回显，编辑/预览/保存不丢（引擎按 URL 归属逐站选解析） */
  form.parse_rules = Array.isArray(s.parse_rules) ? s.parse_rules : []
  form.schedule = { type: sc.type || 'manual', cron: sc.cron || '', hour: sc.hour ?? 8 }  // 缺省回落仅手动（同新建默认）
  form.incremental = s.incremental === true  // 存量源缺省 = false（v0.34 兼容：存量源不进增量）
  form.content_crypt = s.content_crypt === true  // 存量源缺省 = false（v0.41：正文压缩加密默认关）
  form.parse_from_ledger = s.parse_from_ledger === true  // 存量源缺省 = false（v0.54：台账接管须显式打标，由回填脚本给真装配源补）
  const out = s.output || {}
  /* 存量源无 mode → legacy db（渲染为落库，改动不触发无谓重审批）；none/file 源照显其配置 */
  form.output = { datasource_id: out.datasource_id || '', target_table: out.target_table || '', conflict_strategy: out.conflict_strategy || 'skip',
                  mode: _modeOf(out) || 'db', file_format: (out.mode === 'file' && out.file_format === 'xlsx') ? 'xlsx' : 'csv',
                  conn: _connFrom(out.conn) }  // 自定义连接回显（白名单外/缺失 → 空 = 平台数据源）
  form.raw_retention_days = s.raw_retention_days ?? 7
  form.drift = { enabled: !!d.enabled, threshold: d.threshold ?? 50, consecutive: d.consecutive ?? 3, channels: d.channels || [] }
  form.alerts = alertsFromRaw(al)  // 规则表回填：已落 rules 照显，存量 alerts 派生三行
  form.crawl = { max_depth: c.max_depth ?? 4, max_pages: c.max_pages ?? 500, min_content_len: c.min_content_len ?? 300 }
  form.fetch_limit = _fetchLimitOf(s.fetch_limit)  // 单轮抓取条数回显（存量缺省 → 全局默认，保存即固化）
  form.data_source_id = (s.data_source_id || '').trim()  // 编辑预填归属站点
  form.link_mode = form.data_source_id ? 'linked' : ''
  form.template_id = (s.template_id || '').trim()  // 编辑回显模板血缘（纯引用键）
  syncChecks()  // 只读对齐勾选（不覆盖既有 seeds，lastSeedSource 防重填）
}

/* 反同步：手改种子（或链接列表变化）→ 对齐勾选状态（只读不改 seeds） */
function syncChecks() {
  const seeds = new Set(lst(form.seeds))
  seedChecks.value = seedLinks.value.map(u => u.url).filter(u => seeds.has(u))
}
watch(() => form.seeds, syncChecks)
watch(seedLinks, syncChecks)

/* 勾选入口链接 → 并入种子：保留手填的非链接种子，勾选链接按原顺序追加 */
function onSeedCheck() {
  const linkUrls = new Set(seedLinks.value.map(u => u.url))
  const base = lst(form.seeds).filter(s => !linkUrls.has(s))
  const checked = new Set(seedChecks.value)
  const links = seedLinks.value.map(u => u.url).filter(u => checked.has(u))
  form.seeds = txt([...base, ...links])
}

/* ── QUICK 屏（快捷模式）：归属站点 → 预设栏目一键回填 ── */
const selectedUrl = ref(null)
function onQuickSite() {
  form.link_mode = 'linked'   // 归属就位；同 tick 把主域名/勾选同步到位（独立于 watcher，杜绝跨 tick 竞态）
  const ds = dsStore.dataSources.find(d => d.id === form.data_source_id)
  if (ds) {
    form.allowed_domains = scopeFetchText(ds)   // 站点不限制域名 → 空 = 不限（与后端强置值一致）
    syncChecks()
  }
  selectedUrl.value = null
  /* 多选态换站点 → 清空勾选与已合并的种子/名称/模板（归零重来；单选态保持既有行为不动） */
  if (quickMulti.value) { quickSelIds.value = []; recomputeQuick() }
}
function mapUrlType(t) {
  if (t === 'detail') return 'single_page'
  if (t === 'api') return 'api'
  return 'list_page'   // home / list / topic → 列表页
}
/* 预设栏目模板血缘（v0.35）：入口链接带 template_id → 建源时血缘下落（url 行徽标读取） */
function urlTplInfo(u) { return (u && u.template_id) ? store.templateInfo(u.template_id) : null }
function tplBadgeStyle(builtin) {
  return builtin
    ? { marginLeft: '6px', background: 'var(--c-accent-soft)', color: 'var(--c-accent)', borderColor: 'transparent' }
    : { marginLeft: '6px', background: 'var(--c-success-light)', color: 'var(--c-success)', borderColor: 'transparent' }
}

function pickUrl(u) {
  const ds = selectedDs.value
  form.link_mode = 'linked'
  form.data_source_id = ds ? ds.id : form.data_source_id
  form.name = `${(ds && ds.name) || '站点'}·${u.url_desc || URL_TYPE_LABEL[u.url_type] || u.url_type}`
  form.seeds = u.url
  form.type = mapUrlType(u.url_type)
  form.template_id = (u.template_id || '').trim()  // 血缘下落；预设无模板则清空（不留陈旧引用）
  selectedUrl.value = u.id
}

/* ── QUICK 栏目多选：勾选多个预设栏目 → 合并成一个采集源（多种子一起抓）──
   单选/多选由②卡头分段切换（从站点创建默认多选）；多选态每勾/取消一次立即把
   选中栏目 URL 并入 form.seeds（与保存/更多设置/试抓预览同源），并推导名称/类型/模板血缘。 */
const quickMulti = ref(!!props.createFromSite)   // 从站点创建默认多选；PICK→快捷模式仍单选（不动旧流程）
const quickSelIds = ref([])                      // 多选态勾选的入口链接 id（保序）
const quickSelected = computed(() => seedLinks.value.filter(u => quickSelIds.value.includes(u.id)))
const quickSelHas = id => quickSelIds.value.includes(id)
/* 异构类型提示：勾选栏目映射出不同采集类型时，源类型取首条映射，其余靠提示（可在更多设置改） */
const quickTypeNote = computed(() => {
  const sel = quickSelected.value
  if (!sel.length) return ''
  const d = [...new Set(sel.map(u => mapUrlType(u.url_type)))]
  if (d.length <= 1) return ''
  return `所选栏目类型不一致（${d.map(t => TYPE_LABEL[t] || t).join(' / ')}）—— 已按「${TYPE_LABEL[form.type] || form.type}」合并`
})
/* 模板血缘提示：全部勾选栏目带同一非空模板才绑定；否则清空并说明（不静默丢/绑） */
const quickTplNote = computed(() => {
  const sel = quickSelected.value
  if (!sel.length) return ''
  const ids = [...new Set(sel.map(u => (u.template_id || '').trim()).filter(Boolean))]
  if (ids.length === 1 && sel.every(u => (u.template_id || '').trim() === ids[0])) return ''
  return sel.some(u => (u.template_id || '').trim())
    ? '所选栏目模板不一致或部分无模板 —— 未绑定模板血缘（可去模板市场选一个回填）'
    : ''
})
const quickTplSummary = computed(() => {
  if (!form.template_id) return null
  const t = store.templateInfo(form.template_id)
  return t ? { text: `${t.builtin ? '内置' : '模板'}·${t.name}`, builtin: t.builtin } : null
})

function setQuickMode(multi) {
  if (quickMulti.value === multi) return
  quickMulti.value = multi
  if (multi) {
    /* 进入多选：把当前（单选已回填的）种子里的链接带进勾选，保持已有结果不丢 */
    const cur = new Set(lst(form.seeds))
    quickSelIds.value = seedLinks.value.filter(u => cur.has(u.url)).map(u => u.id)
    selectedUrl.value = null
    recomputeQuick()
  } else {
    /* 退出多选：合并结果保留；仅当只剩一条时给单选态一个高亮对应 */
    selectedUrl.value = quickSelected.value.length === 1 ? quickSelected.value[0].id : null
    quickSelIds.value = []
  }
}
function quickToggle(u) {
  const i = quickSelIds.value.indexOf(u.id)
  if (i >= 0) quickSelIds.value.splice(i, 1)
  else quickSelIds.value.push(u.id)
  recomputeQuick()
}
function quickSetAll(on) {
  quickSelIds.value = on ? seedLinks.value.map(u => u.id) : []
  recomputeQuick()
}
/* 勾选集 → 合并字段：seeds=选中 URL（保栏目列表序）；类型同构取该型 / 异构取首条映射；
   模板仅当全部同一非空模板才绑定；名称 1 条沿用「站点·栏目」，多条合并计数。 */
function recomputeQuick() {
  const sel = quickSelected.value
  const ds = selectedDs.value
  form.seeds = txt(sel.map(u => u.url))
  if (!sel.length) { form.name = ''; form.template_id = ''; return }   // 全清 → 回空态
  form.type = mapUrlType(sel[0].url_type)                              // 异构时提示见 quickTypeNote
  const tplIds = [...new Set(sel.map(u => (u.template_id || '').trim()).filter(Boolean))]
  form.template_id = (tplIds.length === 1 && sel.every(u => (u.template_id || '').trim() === tplIds[0])) ? tplIds[0] : ''
  const lbl = u => u.url_desc || URL_TYPE_LABEL[u.url_type] || u.url_type
  form.name = sel.length === 1
    ? `${(ds && ds.name) || '站点'}·${lbl(sel[0])}`
    : `${(ds && ds.name) || '站点'}·${lbl(sel[0])} 等 ${sel.length} 个栏目`
}
/* 更多设置：保留 QUICK 已回填的名称/种子/类型，进入完整向导继续配 */
function toWizard() {
  mode.value = 'wizard'
  activeStep.value = 0
}

/* 从站点创建（QUICK）：props.siteId 预选归属站点（站点数据异步加载后应用一次） */
let preselectApplied = false
watch(() => dsStore.dataSources, list => {
  if (props.createFromSite && !preselectApplied && props.siteId) {
    const ds = list.find(d => d.id === props.siteId)
    if (ds) {
      form.data_source_id = props.siteId
      form.link_mode = 'linked'
      form.allowed_domains = scopeFetchText(ds)
      preselectApplied = true
    }
  }
})

/* 换站点（linked 态）→ 强制主域名 = 该源域名，并对齐勾选。
   注意：此 watcher 不再负责在 mode!=linked 时清空 data_source_id——
   首次选站点时若更新恰跨 tick（先落 id、后置 link_mode=linked），清空分支会把刚选的 id 抹掉，
   表现为「第一次永远选不到，第二次才有」。清空职责下放给下方 link_mode-only watcher，
   仅在用户显式切回「不归属」时执行（选站点路径天然同/紧邻 tick，不再误伤）。 */
watch([() => form.link_mode, () => form.data_source_id], ([mode, id]) => {
  if (mode !== 'linked') return
  const ds = dsStore.dataSources.find(d => d.id === id)
  if (!ds) return
  form.allowed_domains = scopeFetchText(ds)  // 与后端 _resolve_data_source_link 同语义（服务端再次兜底）
  syncChecks()
})
/* 显式切「不归属」→ 清空归属站点（下次再切回「归属」不留陈旧预选） */
watch(() => form.link_mode, (mode) => {
  if (mode !== 'linked') form.data_source_id = ''
})

/* B轮：已归属 → 传输展示行同步站点档案 access（源级 fetch 传输已被服务端剥离，此处仅让禁用行显示真实生效值）。
   只覆盖 rate/timeout/retry/render/render_scope/UA（proxy/proxies 脱敏置空 + cookies/登录属源级保持不动）；
   创建/更新时后端会再次剥离传输键，此同步不污染落库。 */
function applyInheritedTransport() {
  const ds = dsStore.dataSources.find(d => d.id === form.data_source_id)
  const ac = ds && ds.access && typeof ds.access === 'object' ? ds.access : null
  if (!ac) return
  form.fetch.rate_per_min = ac.rate_per_min ?? _rateDefault()
  form.fetch.timeout = ac.timeout ?? 15
  form.fetch.retry = ac.retry ?? 2
  form.fetch.render = ac.render || ''
  form.fetch.render_scope = ac.render_scope === 'list_only' ? 'list_only' : 'all'  // 渲染范围随站点（同 render）
  form.fetch.legacy_tls = !!ac.legacy_tls  // 非凭据，站点档原值回显即可（禁用态只读展示）
  form.fetch.proxy = ''        // access 代理脱敏 → 展示空（禁用态）+ 占位符说明已隐藏
  form.fetch.proxies = ''
  if (ac.user_agent) form.user_agent = ac.user_agent  // UA 随站点（有效覆盖优先；新源 UA 行亦可能为空串）
}
/* 归属就绪（含换站点 / 列表迟到加载）→ 同步一次；非已归属不覆盖用户编辑 */
watch([() => linkLocked.value, () => form.data_source_id], () => {
  if (linkLocked.value) applyInheritedTransport()
}, { immediate: true })

/* cron 表达式实时预览（与后端调度同语义：GET /crawl/cron/describe，防抖 300ms） */
const cronPreview = ref(null)   // {ok, description, next:[]}
let cronTimer = null
async function fetchCronPreview() {
  const expr = (form.schedule.cron || '').trim()
  if (!expr) { cronPreview.value = null; return }
  try {
    const r = await app.api('/api/v1/crawl/cron/describe?expr=' + encodeURIComponent(expr))
    cronPreview.value = await r.json()
  } catch { cronPreview.value = null }
}
watch(() => form.schedule.cron, () => {
  clearTimeout(cronTimer)
  cronTimer = setTimeout(fetchCronPreview, 300)
}, { immediate: false })

/* ── 监控频率快捷项（v0.34）：点选即切 cron 调度 ──
   分钟步进写 cron 第 1 位（星号斜杠 N）；N≥60 折算小时位步进（0 时 斜杠 M 分 0 秒 0）。
   后端调度每分钟 tick + cron_match 已支持 minute 位置步进，无需额外后端改动。 */
const freqPresets = [
  { label: '每 5 分钟', expr: '*/5 * * * *' },
  { label: '每 15 分钟', expr: '*/15 * * * *' },
  { label: '每 30 分钟', expr: '*/30 * * * *' },
  { label: '每 1 小时', expr: '0 * * * *' },
  { label: '每 2 小时', expr: '0 */2 * * *' },
  { label: '每 6 小时', expr: '0 */6 * * *' },
  { label: '每 24 小时', expr: '0 0 * * *' },
]
function applyFreq(expr) {
  form.schedule.type = 'cron'
  form.schedule.cron = expr
}
function freqActive(f) {
  return form.schedule.type === 'cron' && form.schedule.cron.trim() === f.expr
}

function close() { emit('close') }

/* ── 试抓预览调试工作台（PreviewDebugPanel）：打开前快照当前解析配置到面板草稿 ── */
function openDebug() {
  const p = form.parse || {}
  debugInit.selector = p.selector || ''
  debugInit.title_selector = p.title_selector || ''
  debugInit.content_selector = p.content_selector || ''
  debugInit.pagination = p.pagination || ''
  debugInit.data_path = p.data_path || ''
  debugInit.url_field = p.url_field || ''
  debugInit.html_under_json = !!(p && p.html_under_json)
  /* 链接正则带进面板：它是**解析**的一部分（决定条目 URL 怎么来），面板里能看到「正则在这页中了几条」
     —— 与请求形态（只影响怎么发请求）不同，后者刻意不带。 */
  debugInit.link_url_regex = p.link_url_regex || ''
  debugInit.link_url_template = p.link_url_template || ''
  // 面板渲染等待初值 = 源表单当前值（表单可配 0..30；快照进面板便于浏览器模式即时调）
  const fw = Number(form.fetch.render_wait)
  debugInit.render_wait = Number.isFinite(fw) ? Math.max(0, Math.min(30, fw)) : 15
  debugOpen.value = true
}
function previewMissing() {
  const miss = []
  if (!String(form.name || '').trim()) miss.push('采集源名称')
  if (!lst(form.seeds).length) miss.push('种子 URL')
  return miss
}
/* 面板内抓取（draft = 面板草稿规则）：必填缺失 → 面板内提示 + 表单侧同款红框（关面板可见）；
   其余语义错误（内网/黑名单/JSON）沿用 buildPayload 的 toast。返回 {ready,data} | {ready:false,...}。 */
async function runDebugPreview(draft) {
  const miss = previewMissing()
  if (miss.length) {
    missing.value.name = String(form.name || '').trim() ? '' : '请填写采集源名称'
    missing.value.seeds = lst(form.seeds).length ? '' : '请至少填写一个种子 URL'
    return { ready: false, missing: miss }
  }
  const payload = buildPayload()
  if (!payload) return { ready: false, reason: '配置未通过前端校验（内网目标/黑名单/JSON 解析等），原因已弹提示' }
  payload.parse = Object.assign({}, payload.parse, {
    selector: String(draft.selector || '').trim(),
    title_selector: String(draft.title_selector || '').trim(),
    content_selector: String(draft.content_selector || '').trim(),
    pagination: String(draft.pagination || '').trim(),
    data_path: String(draft.data_path || '').trim(),
    url_field: String(draft.url_field || '').trim(),
    html_under_json: !!draft.html_under_json,
    /* 链接正则两键随草稿（v0.85）：面板可改可试 —— 引擎按它们抽条目链接，属「解析」范畴 */
    link_url_regex: String(draft.link_url_regex || '').trim(),
    link_url_template: String(draft.link_url_template || '').trim(),
    /* 请求形态不参与面板草稿（面板只试「解析」，不试「怎么发请求」）——沿用表单值，
       否则试抓会用 GET 去打一个只答 POST 的接口，恒 0 命中，用户以为选择器写错了。
       buildPayload 已按「成对」归一，这里原样带过来即可（见那边注释）。 */
    request_method: payload.parse.request_method,
    request_body: payload.parse.request_body,
  })
  /* 手动「重新抓取」= 强制真抓（no_cache=true → 后端忽略 5min 快照读取、真打目标页，仍写快照）；
     自动重抓（规则/模式变）走 no_cache=false → 命中快照仍复用。no_cache 不参与后端缓存 key。 */
  payload.no_cache = !!draft.no_cache
  /* 浏览器渲染模式：调试期临时覆盖本次预览渲染方式（后端 effective_source 合并后强制写 fetch.render=playwright，
     仅本次 preview，不改站点 access 配置）；空/非 playwright 即清除让后端按默认走。
     面板「渲染等待」控件一并仅本次生效：覆盖 req.fetch.render_wait（0=关闭稳定化；空/非法回退默认 15）。 */
  if (draft.mode === 'browser') {
    payload.force_render = 'playwright'
    const w = Number(draft.render_wait)
    payload.fetch = Object.assign({}, payload.fetch, {
      render_wait: (draft.render_wait === '' || draft.render_wait == null || !Number.isFinite(w))
        ? 15 : Math.max(0, Math.min(30, w)),
    })
  } else {
    delete payload.force_render
  }
  try {
    const r = await app.api('/api/v1/crawl/preview?fetch_limit=5', { method: 'POST', body: payload })
    return { ready: true, data: await r.json() }
  } catch (e) {
    return { ready: false, status: e.status || 0, reason: e.message || '网络错误：预览未执行' }
  }
}

/* 面板回填（预览 → 编辑表单）：用户点面板选择器行「回填」/「全部回填」→ 把已验证的选择器写回本表单
   parse（面板为覆盖层，表单在其后不可编辑；关面板后即可见并点「保存」落库）。仅写 parse 里的选择器键，不碰其余。 */
function onPanelBackfill(patch) {
  const p = (patch || {})
  const keys = Object.keys(p)
  if (!keys.length) return
  if (!form.parse || typeof form.parse !== 'object') form.parse = {}  // 兜底：form 模型恒为对象，近乎不可达
  for (const k of keys) {
    if (k in form.parse) form.parse[k] = String(p[k] || '').trim()
  }
}

/* 真向导：一页一步 —— 顶部步骤条导航 + 上一步/下一步，仅当前步骤可见 */
const STEPS = [
  { num: '①', name: '采集基本信息' },
  { num: '②', name: '抓取&反爬' },
  { num: '③', name: '解析' },
  { num: '④', name: '调度&入库' },
  { num: '⑤', name: '输出配置' },
  { num: '⑥', name: '告警' },
  { num: '⑦', name: '下游联动' },
]
const bodyRef = ref(null)
/* 初值只在**第一次**求值 —— 弹窗是 `v-if` 挂载的（App.vue），每次打开都是新实例，
   所以直接读 props 就够，不需要 watch。夹紧是因为 props 是从 URL/外部来的数。 */
const activeStep = ref(isEdit ? Math.min(Math.max(0, props.initialStep | 0), STEPS.length - 1) : 0)

function jumpTo(i) {
  activeStep.value = Math.min(STEPS.length - 1, Math.max(0, i))
}
function nextStep() {
  if (activeStep.value < STEPS.length - 1) activeStep.value++
}
function prevStep() {
  if (activeStep.value > 0) activeStep.value--
}
/* 切步重置滚动位置，避免上一页滚动残留影响当前页 */
watch(activeStep, () => {
  if (bodyRef.value) bodyRef.value.scrollTop = 0
})

/* 就地错误（v0.47.2）：每字段一条消息串——空串=正常；非空 → 该字段红框(.req-invalid)+ 字段旁 .field-err + 定位闪烁。
   必填(name/seeds)未填 / SSRF(seeds/allowed_domains) / 黑名单 / JSON(cookies/headers/login_form) / 自定义连接(conn) 命中都写这里。 */
const missing = ref({ name: '', seeds: '', allowed_domains: '', cookies: '', headers: '', login_form: '', conn: '', parse_fields: '', request_body: '' })
/* 就地错误统一入口：写消息 + 跳到所在向导步 + 定位/聚焦/红闪（无 toast）。跨字段复用。 */
function fieldError(key, message) {
  missing.value[key] = message
  const sel = FIELD_SEL[key] || `[data-req="${key}"]`
  const el = document.querySelector(sel)
  if (!el) return   // 目标不在当前模式 DOM（如 quick 无 textarea）→ 只留消息，进入对应屏即见
  const page = el.closest('.wizard-page')
  let hop = false
  if (page && bodyRef.value) {
    const idx = Array.from(bodyRef.value.querySelectorAll('.wizard-page')).indexOf(page)
    if (idx >= 0 && activeStep.value !== idx) { activeStep.value = idx; hop = true }  // 切到目标所在向导步
  }
  const reveal = () => revealFieldError(missing.value, key, message, sel)
  if (hop) nextTick(reveal)   // v-show 切步在渲染后才可定位
  else reveal()
}
/* 就地错误 → 控件选择器（data-req 挂在输入/文本域本身上，闪烁即命中输入框而非整组） */
const FIELD_SEL = {
  name: '[data-req="name-ctl"]',
  seeds: '[data-req="seeds-ctl"]',
  allowed_domains: '[data-req="domains-ctl"]',
  cookies: '[data-req="cookies-ctl"]',
  headers: '[data-req="headers-ctl"]',
  login_form: '[data-req="login-form-ctl"]',
  conn: '[data-req="conn-db-ctl"]',
  target_table: '[data-req="table-ctl"]',
  // 自定义字段名红字行（动态行，无 data-req）；闪现第一处问题行
  parse_fields: '.pf-rowerr',
  request_body: '[data-req="request-body-ctl"]',
}
/* 必填字段：红星 → 未填时输入框标红 + 跳到所在步骤并滚动定位 */
function markRequired() {
  missing.value.name = form.name.trim() ? '' : '请填写采集源名称'
  const noSeeds = !lst(form.seeds).length
  missing.value.seeds = noSeeds
    ? (mode.value === 'quick'
      ? (quickMulti.value ? '请至少勾选一个预设栏目（或改用「更多设置 →」手动填写）' : '请选择一个预设栏目（或改用「更多设置 →」手动填写）')
      : '请至少填写一个种子 URL')
    : ''
  const keys = ['name', 'seeds'].filter(k => missing.value[k])
  if (!keys.length) return true
  fieldError(keys[0], missing.value[keys[0]])
  return false
}
/* 填上即消除对应高亮（其余字段在控件模板上 @input 清错，统一走就地机制） */
watch(() => form.name, v => { if (v.trim()) missing.value.name = '' })
watch(() => form.seeds, v => { if (lst(v).length) missing.value.seeds = '' })
watch(() => form.parse.request_body, v => { if (String(v || '').trim()) missing.value.request_body = '' })

/* 校验 + 组装 payload（保存 / 试抓预览共用）；失败返回 null（已 toast 原因） */
function buildPayload() {
  if (!markRequired()) return null

  /* SSRF 前端拦截：新建全量校验；编辑仅校验确实改动的字段（既存内网测试源改普通字段不受影响）。
     C5：后端 crawl_allow_internal_targets=True（自托管合法内网采集）时前端镜像放行，与后端口径一致；
     开关未加载（crawlConfig 空）时按默认 False 拦，与后端默认一致。 */
  if (!store.crawlConfig.allow_internal_targets && (!props.source || sensitiveChanged.value.seeds)) {
    const bad = _internalBad(lst(form.seeds))
    if (bad.length) { fieldError('seeds', '种子 URL 指向内网/私有网段（SSRF 防护已启用）：' + bad.slice(0, 3).join('、')); return null }
  }
  if (!store.crawlConfig.allow_internal_targets && (!props.source || sensitiveChanged.value.domains)) {
    const bad = _internalBad(lst(form.allowed_domains))
    if (bad.length) { fieldError('allowed_domains', '授权域名指向内网/私有网段（SSRF 防护已启用）：' + bad.slice(0, 3).join('、')); return null }
  }

  /* 全局域名黑名单前端拦截（与后端 security 同语义）：命中即拒绝；有命中先落在种子字段就地提示 */
  /* 自定义字段名自检（系统保留名 / 重名）：后端保存时对这类名字**静默丢弃**（字段各自落独立列，
     撞 url/content/title 会覆盖语义列）——在这里拦下，并滚到第一处就地红字。清单由后端配置下发。 */
  const badFieldName = parseFieldNameIssues.value.find(x => x)
  if (badFieldName) { fieldError('parse_fields', badFieldName); return null }

  /* 直连 POST 请求体**必填**（v0.67）：只有方法没有体 → 后端按「没声明」折成 GET，引擎静默发
     GET —— 用户以为配了 POST 却抓不到任何东西，且没有任何报错。在保存前就地拦下。 */
  if (form.parse.request_method === 'POST' && !String(form.parse.request_body || '').trim()) {
    fieldError('request_body', '选了「POST 直连」但请求体为空 —— 请求体是 POST 的必填项（页码占位如 {"pageNo":{n}} 填在这里），留空会退回 GET')
    return null
  }

  const blSeeds = _blacklistedBad(lst(form.seeds))
  const blDomains = _blacklistedBad(lst(form.allowed_domains))
  const badBl = [...blSeeds, ...blDomains]
  if (badBl.length) {
    fieldError(blSeeds.length ? 'seeds' : 'allowed_domains', '采集目标命中全局域名黑名单：' + badBl.slice(0, 3).join('、'))
    return null
  }

  const cookies = form.fetch.cookies.trim() ? safeJson(form.fetch.cookies, 'cookies', 'Cookies') : {}
  if (cookies === null) return null
  const headers = form.fetch.headers.trim() ? safeJson(form.fetch.headers, 'headers', '请求头') : {}
  if (headers === null) return null
  const loginForm = form.fetch.login_form.trim() ? safeJson(form.fetch.login_form, 'login_form', '登录表单') : {}
  if (loginForm === null) return null

  /* 跨站装配源按 URL host 归属的站点解析规则（v0.49）：运行/合规/试抓由 effective_source 按种子域名
     向站点台账**实时**取（v0.50.1），存库这份只是台账读不到时的兜底副本 —— 保存时同步为当下派生值，
     避免库里留着过期快照（派生不出则保留表单现值，不静默清空）。
     v0.54：接管是**显式标记专属** —— 无归属且未打标的手配源恒下发空数组，与后端 effective_source
     运行期口径一致；顺带清掉库里残留的旧「域名命中」快照（留着只会在排障时误导，见 access.py）。
     归属源保持原样：非空才下发（空规则省略键），不打扰既有无规则源（store 是按 key patch）。 */
  const ownsLedger = !form.data_source_id && !form.parse_from_ledger  // 手配源：台账完全不参与
  const parseRulesOut = ownsLedger
    ? []
    : (showRulePanel.value && derivedRules.value.length)
      ? derivedRules.value
      : serializeParseRules(form.parse_rules)
  const sendRules = !form.data_source_id || parseRulesOut.length > 0

  return {
    ...(sendRules ? { parse_rules: parseRulesOut } : {}),
    parse_from_ledger: !!form.parse_from_ledger,  // v0.54：无归属源的台账接管开关（归属源下无意义，后端不读）
    name: form.name.trim(),
    type: form.type,
    /* 持续增量仅对「发现新 URL」的列表/站点地图源生效（引擎白名单）；其余类型强制 false
       （single_page/api 种子即内容、whole_site BFS 语义不适用，防用户误开） */
    incremental: (form.type === 'list_page' || form.type === 'sitemap') ? !!form.incremental : false,
    content_crypt: !!form.content_crypt,  // 正文压缩加密落库（v0.41）：content/text 字段落库前压密
    /* 单轮抓取条数：仅「发现新 URL」的列表/站点地图源可设（表单字段同条件显隐，引擎/runner 读它）；
       其余类型不下发（undefined 键 JSON 化即丢弃），整站产出仍吃全局默认、受 max_pages 预算主导 */
    fetch_limit: (form.type === 'list_page' || form.type === 'sitemap') ? _fetchLimitOf(form.fetch_limit) : undefined,
    seeds: lst(form.seeds),
    allowed_domains: lst(form.allowed_domains),
    data_source_id: (form.data_source_id || '').trim(),  // 归属站点（站点台账，sds_*；后端强约束）
    template_id: (form.template_id || '').trim(),  // 解析模板血缘（v0.35，空串=无血缘）
    respect_robots: form.respect_robots,
    user_agent: form.user_agent.trim() || DEFAULT_UA,
    fetch: {
      rate_per_min: _rateOrDefault(form.fetch.rate_per_min),  // 0=不限速合法；空/非法回 config 默认 120
      timeout: Number(form.fetch.timeout) || 15,
      retry: Number(form.fetch.retry) || 0,
      proxy: form.fetch.proxy.trim(),
      proxies: lst(form.fetch.proxies),
      cookies,
      headers,
      render: form.fetch.render.trim(),
      // 渲染范围：未开渲染时恒 all（免得"关过再开"残留 list_only；归属源该键会被服务端剥离）
      render_scope: form.fetch.render.trim() && form.fetch.render_scope === 'list_only' ? 'list_only' : 'all',
      // 0 需原样保留（= 关闭稳定化）；空/非法回退默认 15
      render_wait: (form.fetch.render_wait === '' || form.fetch.render_wait == null) ? 15
        : Math.max(0, Math.min(30, Number(form.fetch.render_wait) || 0)),
      // 老式 TLS 兼容（归属源该键会被服务端剥离、由站点档覆盖回来，此处照常下发不报错）
      legacy_tls: !!form.fetch.legacy_tls,
      login: form.fetch.login_url.trim() ? { url: form.fetch.login_url.trim(), form: loginForm } : {},
    },
    parse: {
      selector: form.parse.selector.trim(),
      content_selector: form.parse.content_selector.trim(),
      pagination: form.parse.pagination.trim(),
      /* 最大抓取列表页（v0.48）：仅 list_page 下发——engine 每轮「含种子页的列表页预算」，
         缺省/非法 → 后端按全局默认 50、钳到上限（crawl_list_pages_default/ceiling） */
      max_pages: form.type === 'list_page' ? _listPagesOf(form.parse.max_pages) : undefined,
      data_path: form.parse.data_path.trim(),
      url_field: form.parse.url_field.trim(),
      /* html_under_json（异步 CMS 列表壳）：data_path 落点是 HTML 字符串 → 引擎按条目选择器二次抽链 */
      html_under_json: form.parse.html_under_json === true,
      /* Jpage 内嵌列表：仅 'off' 是非默认值（auto 是缺省，落库等于没写） */
      embedded_list: form.parse.embedded_list === 'off' ? 'off' : 'auto',
      title_selector: (form.parse.title_selector || '').trim(),
      /* 附件正文（v0.63）：选择器留空即落空串 = 特性关闭（后端同口径）；模式只认 ATTACHMENT_MODES
         （同源白名单，勿写成二值三元），阈值**显式下发**——0 是合法值（恒用附件），不可用 `|| 200` 吞掉 */
      attachment_selector: (form.parse.attachment_selector || '').trim(),
      attachment_mode: ATTACHMENT_MODES.includes(String(form.parse.attachment_mode || ''))
        ? String(form.parse.attachment_mode) : 'fallback',
      attachment_min_chars: _minCharsOf(form.parse.attachment_min_chars) ?? ATTACHMENT_MIN_CHARS_DEFAULT,
      /* 直连 POST 列表接口（v0.67）：两键**成对**才下发 —— 后端 _normalize_parse 只认成对的 POST
         （半个声明折成 GET），前端若照发，落库值与提交值不一致、源表单的「这次改了什么」会来回翻。
         请求体原样下发（**不 trim**：JSON 缩进/换行是用户的，改字节可能被接口拒）；
         `_reqMethodOf` 与 lp* 同源（GET/垃圾值一律折叠），勿另写一份大小写比较。 */
      request_method: (_reqMethodOf(form.parse.request_method) && _reqBodyOf(form.parse.request_body))
        ? 'POST' : 'GET',
      request_body: _reqMethodOf(form.parse.request_method) ? _reqBodyOf(form.parse.request_body) : '',
      /* 链接正则 + 模板（v0.85）：**各自独立下发**、不按成对折（与请求形态刻意相反）—— 后端
         `_link_url_pair` 不丢弃未配对的值（静默丢掉用户刚写的正则是本仓点名过的失败形态），
         合法性交给合规配置自检带证据驳回。trim 同其余文本键。 */
      link_url_regex: (form.parse.link_url_regex || '').trim(),
      link_url_template: (form.parse.link_url_template || '').trim(),
      /* 默认抓取开关：字面 false 才关，undefined/缺省视为开（后端 normalize 同口径） */
      include_title: form.parse.include_title !== false,
      include_content: form.parse.include_content !== false,
      /* 自定义字段：名称+选择器双非空才下发（后端同口径归一）；type 由编辑态 compose 成规范串
         （如 varchar(100)/decimal(10,2)/int），引擎逐条抽取、后端 parse_coltype 再归一、按类型建类型化落库列 */
      fields: (form.parse.fields || [])
        .filter(f => String((f && f.name) || '').trim() && String((f && f.selector) || '').trim())
        .map(f => ({ name: String(f.name).trim(), selector: String(f.selector).trim(),
                     type: composeSpec(f) })),
    },
    schedule: { type: form.schedule.type, cron: form.schedule.cron.trim(), hour: Number(form.schedule.hour) || 8 },
    output: {
      datasource_id: (form.output.datasource_id || '').trim(),
      target_table: (form.output.target_table || '').trim(),
      conflict_strategy: form.output.conflict_strategy || 'skip',
      /* 产出去向：db/none/file 显式下发（store 层缺省/非法 ⇒ db，前端仍自管新源默认 none）；
         file 才带 file_format，其余置空（与后端 normalize 一致） */
      mode: (form.output.mode === 'db' || form.output.mode === 'none' || form.output.mode === 'file')
        ? form.output.mode : 'none',
      file_format: form.output.mode === 'file' ? (form.output.file_format === 'xlsx' ? 'xlsx' : 'csv') : '',
      /* 自定义连接（只写不查外部库）：connPayload() 白名单命中才给 6 键（trim 对象），否则 null → {}
         （= 走 datasource_id）。pass 空值 = 保持已存（写侧 _merge_output 空值保留）；与 runConnTest 同一构造。 */
      conn: connPayload() || {},
    },
    raw_retention_days: Number(form.raw_retention_days) || 7,
    drift: form.drift,
    alerts: alertsFromRaw(form.alerts),  // 保存时同步派生 enabled/channels（rules 权威）
    crawl: {
      max_depth: Math.min(8, Math.max(1, Number(form.crawl.max_depth) || 4)),
      max_pages: Math.min(2000, Math.max(1, Number(form.crawl.max_pages) || 500)),
      min_content_len: Math.max(1, Number(form.crawl.min_content_len) || 300),
    },
  }
}

async function submit() {
  const payload = buildPayload()
  if (!payload) return

  /* 自定义连接（mode=db 且 outCustom）：库名/文件路径必填（host/user/port 可空走默认/匿名），
     防「保存后抓取时才报连接缺参」。 */
  if (form.output.mode === 'db' && outCustom.value) {
    const cn = form.output.conn || {}
    if (!String(cn.db_name || '').trim()) {
      fieldError('conn', cn.db_type === 'sqlite' ? '请填写数据库文件路径（自定义连接）' : '请填写数据库名（自定义连接）')
      return
    }
  }

  /* 目标表名非法 → 当场拦截并跳到 ⑤ 输出配置（后端同口径 400；
     这里先拦是别让用户填完 6 步才在保存时被拒）。 */
  if (form.output.mode === 'db' && tableNameErr.value) {
    fieldError('target_table', tableNameErr.value)
    return
  }

  /* 已启用采集源改敏感字段 → **不再弹确认**：后果由表单顶部 .reapprove-banner 常驻说明，
     改动时该横幅会当场点名改了什么并转为警示色（保存前一眼可见），再叠一层弹窗只是
     重复它已经说过的话，还把每次保存都拦一下。保存后后端照旧重新走审批并自动停用。 */

  /* 「生成数据专用库」= 首次使用时后端建库 + 注册数据源。在这里先探一次（幂等），
     把「账号没有 CREATE DATABASE 权限」这类问题**在保存前**报出来 —— 否则源已经建好、
     人要等第一趟抓取才在 run 里看到失败。非管理员（dsOk=false）跳过预探，运行时仍会创建。 */
  if (form.output.mode === 'db' && !outCustom.value && dsOk.value
      && (form.output.datasource_id || '').trim() === '__generated__') {
    try {
      await app.api('/api/v1/admin/datasources/generated', { method: 'POST', _silent: true })
      // 新数据源已注册 → 刷新下拉（不刷会让人以为没生效）；刷新失败不影响保存本身
      try {
        const r = await app.api('/api/v1/admin/datasources', { _silent: true })
        const arr = await r.json()
        if (Array.isArray(arr)) applyDss(arr)
      } catch { /* 下拉刷新失败：保命不管 */ }
    } catch (e) {
      app.t(`生成数据专用库创建失败：${e.message || '未知原因'}`, 'error')
      return
    }
  }

  saving.value = true
  try {
    const res = await store.saveSource(payload, props.source ? props.source.id : '')
    /* 新建时第 ⑦ 步配好的下游联动：源一拿到 id 就补做。
       ⚠️ 任何一步失败**不回滚源**（源是主产物）：如实报出来，回详情页「下游联动」可重试。 */
    const newId = res && res.id
    if (!isEdit && newId) {
      const failed = []
      // ① 用「配置 + 模型」新建的任务（可多个；逐个建，一个失败不挡其余）
      if (pendingCreate.value.length) {
        for (const pc of pendingCreate.value) {
          try {
            await store.createLandingTask({
              sourceId: newId, configId: pc.config_id, modelId: pc.model_id,
              // 表名留空时后端会生成默认名；任务必须指向**同一张**表 ⇒ 用保存回吐的实际表名
              name: pc.name,
              targetTable: (res.output && res.output.target_table) || form.output.target_table || '',
            })
          } catch (e) {
            failed.push(`新建「${pc.name}」失败（${e.message || '未知原因'}）`)
          }
        }
        pendingCreate.value = []
      }
      // ② 第 ⑦ 步勾选的已有任务
      if (pendingConsumers.value.length) {
        const ids = pendingConsumers.value.slice()
        for (const tid of ids) {
          try { await store.bindConsumer(newId, tid) }
          catch (e) { failed.push(`接入 ${tid} 失败（${e.message || '未知原因'}）`) }
        }
        pendingConsumers.value = []
      }
      // 成功静默（保存成功本来就会关抽屉）；只有「没全部生效」才弹 error —— 那是要人去重试的。
      if (failed.length) {
        app.t(`采集源已创建，但下游联动未全部生效：${failed.join('；')}。可在详情页「下游联动」重试`, 'error')
      }
    }
    /* 成功静默（抽屉关闭=已保存）；敏感重审自动检查未通过才 error 提示 */
    if (sourceApproved.value && sensitiveChanged.value.any && res && res.status === 'rejected') {
      app.t(rejectToastMsg(res, '已保存：敏感字段已更新，但自动检查未通过'), 'error')
    }
    emit('saved')
  } catch (e) {
    app.t(e.message || '保存失败，请检查网络或配置后重试', 'error')
  } finally { saving.value = false }
}

/* 试抓预览已迁移到 PreviewDebugPanel 调试工作台（openDebug + runDebugPreview）；原 previewResult 弹窗流程已移除 */
</script>
