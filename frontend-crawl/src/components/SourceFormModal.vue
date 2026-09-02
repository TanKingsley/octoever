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
        <!-- 采集流程预览：随表单实时点亮（请求 → 解析 → 抽取 → 入库 → 分页）；试抓时按真实请求逐级点亮 -->
        <div v-if="stage === 'form'" class="form-flow" aria-label="采集流程预览">
          <template v-for="(s, i) in flowStages" :key="s.key">
            <div class="form-flow-step" :class="flowState(s, i)" :title="s.hint">
              <span class="ff-dot"></span>
              <span class="ff-ic" v-html="s.icon"></span>
              <span class="ff-name">{{ s.name }}</span>
            </div>
            <div v-if="i < flowStages.length - 1" class="form-flow-arrow" aria-hidden="true">→</div>
          </template>
        </div>

        <!-- PICK 首屏（新建默认）：三种创建方式选择（快捷 / 自定义 / 简单） -->
        <div v-if="stage === 'pick'" class="pick-screen">
          <div class="pick-head">
            <div class="pick-title">选择创建方式</div>
            <p class="pick-sub muted">三种方式都能建出采集源，按你对目标站点的熟悉程度选一种</p>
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
          </div>
        </div>

        <!-- QUICK 屏（快捷模式）：归属站点 → 预设栏目一键回填 -->
        <div v-else-if="mode === 'quick'" class="quick-form">
          <div class="form-card">
            <div class="form-card-head"><span class="num">①</span><b>选择归属站点</b></div>
            <div class="form-card-body">
              <select class="form-select" v-model="form.data_source_id" @change="onQuickSite">
                <option value="">选择站点…</option>
                <option v-for="d in linkedOptions" :key="d.id" :value="d.id">{{ d.name }}（{{ d.domain }}）</option>
              </select>
              <div v-if="form.link_mode === 'linked' && selectedDs" class="lock-hint">
                <span v-html="app.icons.link" style="opacity:.7;margin-right:5px;vertical-align:-2px"></span>
                主域名由站点决定（<b>{{ selectedDs.domain }}</b>），种子 URL 须在该主域名内。
              </div>
            </div>
          </div>
          <div class="form-card" data-req="seeds">
            <div class="form-card-head"><span class="num">②</span><b>选择预设栏目</b>
              <span class="muted" style="margin-left:8px">该站点启用的入口链接，点选即回填名称 / 种子 / 类型</span>
            </div>
            <div class="form-card-body">
              <div v-if="seedLinks.length">
                <div v-for="u in seedLinks" :key="u.id" class="preset-select-card"
                     :class="{ selected: selectedUrl === u.id }" role="button" tabindex="0"
                     :aria-label="u.url" @click="pickUrl(u)" @keyup.enter="pickUrl(u)">
                  <span class="preset-select-radio"><span v-html="app.icons.check"></span></span>
                  <div class="preset-select-info">
                    <div class="preset-select-name">
                      {{ u.url_desc || URL_TYPE_LABEL[u.url_type] || u.url_type }}
                      <span v-if="urlTplInfo(u)" class="tag" :style="tplBadgeStyle(urlTplInfo(u).builtin)">{{ urlTplInfo(u).builtin ? '内置' : '模板' }}·{{ urlTplInfo(u).name }}</span>
                    </div>
                    <div class="preset-select-meta mono">{{ u.url }}</div>
                  </div>
                </div>
              </div>
              <div v-else-if="selectedDs" class="field-note" style="color:var(--c-hint);font-size:12px;margin-top:6px">
                该站点暂无启用的入口链接 —— 请先到「站点档案 → 入口链接」添加，或改用「更多设置 →」手动填写。
              </div>
              <div v-else class="field-note" style="color:var(--c-hint);font-size:12px;margin-top:6px">
                请先在上方选择归属站点；若无站点，请先到「站点档案」创建站点。
              </div>
              <div v-if="missing.seeds" class="field-note" style="color:var(--c-required);font-size:12px;margin-top:6px">
                <span v-html="app.icons.alert" style="opacity:.8;margin-right:4px;vertical-align:-2px"></span>
                请选择一个预设栏目（或改用「更多设置 →」手动填写）。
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
                  <input class="form-input" :class="{ 'req-invalid': missing.name }" v-model="form.name" placeholder="如：反诈通报-省厅网站" />
                </div>
                <div class="form-group full" data-req="seeds">
                  <label class="form-label"><span>种子 URL <span class="req">*</span>（每行一个，http/https）</span></label>
                  <div class="seed-detect-row">
                    <textarea class="form-textarea" :class="{ 'req-invalid': missing.seeds }" v-model="form.seeds" rows="2" placeholder="https://example.gov.cn/list" />
                    <button class="btn btn-sm" style="align-self:flex-start;flex:none" :disabled="detecting" @click="detect">
                      <span v-if="detecting" class="spinner"></span>
                      <span v-else v-html="app.icons.zap" style="opacity:.8"></span>
                      {{ detecting ? '识别中…' : '自动识别' }}
                    </button>
                  </div>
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
                    <select class="form-select" v-model="form.data_source_id" style="margin-top:8px">
                      <option value="">选择站点…</option>
                      <option v-for="d in linkedOptions" :key="d.id" :value="d.id">{{ d.name }}（{{ d.domain }}）</option>
                    </select>
                    <div v-if="selectedDs" class="lock-hint">
                      <span v-html="app.icons.link" style="opacity:.7;margin-right:5px;vertical-align:-2px"></span>
                      主域名由站点决定（<b>{{ selectedDs.domain }}</b>），归属后不可修改；种子 URL 须在该主域名内。
                    </div>
                    <div v-if="selectedDs && seedLinks.length" class="ds-seed-links">
                      <label v-for="u in seedLinks" :key="u.id" class="chk-row seed-link">
                        <input type="checkbox" :value="u.url" v-model="seedChecks" @change="onSeedCheck" />
                        <span class="mono" :title="u.url" style="max-width:300px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ u.url }}</span>
                        <span v-if="u.url_desc" class="muted" style="flex:none">（{{ u.url_desc }}）</span>
                      </label>
                    </div>
                    <div v-else-if="selectedDs" class="field-note" style="color:var(--c-hint);font-size:12px;margin-top:6px">
                      该站点暂无启用的入口链接 —— 请先到「站点档案 → 入口链接」添加，或手动填写种子 URL。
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
          <div v-if="sourceApproved" class="reapprove-banner">
            <span v-html="app.icons.alert"></span>
            <span>已启用采集源：普通字段修改直接生效；<span class="sens-tag">敏感字段</span>（种子 URL / 授权域名 / 输出目标 / 类型 / 归属站点）修改将重新走审批并自动停用。</span>
          </div>
          <div class="form-card wizard-page" v-show="activeStep === 0">
          <div class="form-card-head"><span class="num">①</span><b>基础</b></div>
          <div class="form-card-body">
            <div class="form-grid">
              <div class="form-group full" data-req="name">
                <label class="form-label"><span>采集源名称 <span class="req">*</span></span></label>
                <input class="form-input" :class="{ 'req-invalid': missing.name }" v-model="form.name" placeholder="如：反诈通报-省厅网站" />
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
              <div class="form-group">
                <label class="form-label">User-Agent</label>
                <input class="form-input" v-model="form.user_agent" placeholder="OctoEverDataBot/1.0" />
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
                  <select class="form-select" v-model="form.data_source_id" style="margin-top:8px">
                    <option value="">选择站点…</option>
                    <option v-for="d in linkedOptions" :key="d.id" :value="d.id">{{ d.name }}（{{ d.domain }}）</option>
                  </select>
                  <div v-if="selectedDs" class="lock-hint">
                    <span v-html="app.icons.link" style="opacity:.7;margin-right:5px;vertical-align:-2px"></span>
                    主域名由站点决定（<b>{{ selectedDs.domain }}</b>），归属后不可修改（服务端强制）；种子 URL 须在该主域名内。
                  </div>
                  <div v-if="selectedDs && seedLinks.length" class="ds-seed-links">
                    <label v-for="u in seedLinks" :key="u.id" class="chk-row seed-link">
                      <input type="checkbox" :value="u.url" v-model="seedChecks" @change="onSeedCheck" />
                      <span class="mono" :title="u.url" style="max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ u.url }}</span>
                      <span v-if="u.url_desc" class="muted" style="flex:none">（{{ u.url_desc }}）</span>
                    </label>
                  </div>
                  <div v-else-if="selectedDs" class="field-note" style="color:var(--c-hint);font-size:12px;margin-top:6px">
                    该站点暂无启用的入口链接 —— 请先到「站点档案 → 入口链接」添加，或手动填写种子 URL。
                  </div>
                </template>
              </div>
              <div class="form-group full" data-req="seeds">
                <label class="form-label"><span>种子 URL <span class="req">*</span>（每行一个，http/https）</span><span v-if="sourceApproved" class="sens-tag">敏感</span></label>
                <textarea class="form-textarea" :class="{ 'req-invalid': missing.seeds }" v-model="form.seeds" rows="2" placeholder="https://example.gov.cn/list" />
              </div>
              <div class="form-group full">
                <label class="form-label"><span>授权域名（可留空=不限域名；每行一个）</span><span v-if="sourceApproved" class="sens-tag">敏感</span></label>
                <textarea class="form-textarea" :disabled="linkLocked" v-model="form.allowed_domains" rows="2" placeholder="example.gov.cn（留空则不限）" />
                <div v-if="linkLocked" class="lock-hint" style="margin-top:6px">
                  <span v-html="app.icons.link" style="opacity:.7;margin-right:5px;vertical-align:-2px"></span>
                  主域名由归属站点决定，归属后不可修改（服务端强制）。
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

              <div class="form-group">
                <label class="form-label">限速 rate/min</label>
                <input class="form-input" type="number" v-model.number="form.fetch.rate_per_min" min="1" />
              </div>
              <div class="form-group">
                <label class="form-label">超时（秒）</label>
                <input class="form-input" type="number" v-model.number="form.fetch.timeout" min="1" />
              </div>
              <div class="form-group">
                <label class="form-label">重试次数</label>
                <input class="form-input" type="number" v-model.number="form.fetch.retry" min="0" />
              </div>
              <div class="form-group full" v-if="isEdit" style="margin-bottom:2px">
                <div class="field-note" style="color:var(--c-hint);font-size:11.5px">
                  <span v-html="app.icons.lock" style="opacity:.7;margin-right:4px;vertical-align:-2px"></span>
                  已配置的代理 / Cookies / 登录等凭据已隐藏，编辑时留空即保持不变；填入新值将覆盖。
                </div>
              </div>
              <div class="form-group">
                <label class="form-label">代理地址</label>
                <input class="form-input" v-model="form.fetch.proxy" :placeholder="isEdit ? '留空=保持不变（已配置代理已隐藏）' : 'http://host:port（留空=直连）'" />
              </div>
              <div class="form-group full">
                <label class="form-label">代理池（每行一个）</label>
                <textarea class="form-textarea" v-model="form.fetch.proxies" rows="1" :placeholder="isEdit ? '留空=保持不变（已配置代理池已隐藏）' : 'http://p1:port\nhttp://p2:port'" />
              </div>
              <div class="form-group">
                <label class="form-label">JS 渲染</label>
                <input class="form-input" v-model="form.fetch.render" placeholder="playwright（留空=不渲染）" />
              </div>
              <div class="form-group full">
                <label class="form-label">静态 Cookies（JSON 对象）</label>
                <textarea class="form-textarea" v-model="form.fetch.cookies" rows="2" :placeholder='isEdit ? "留空=保持不变（已配置 Cookies 已隐藏）" : "{\"sessionid\":\"abc123\"}"' />
              </div>
              <div class="form-group full">
                <label class="form-label">自定义请求头（JSON 对象）</label>
                <textarea class="form-textarea" v-model="form.fetch.headers" rows="2" :placeholder='isEdit ? "留空=保持不变（已配置请求头已隐藏）" : "{\"X-Api-Token\":\"abc123\"}"' />
                <div class="field-note" style="color:var(--c-hint);font-size:11.5px">Authorization / Cookie / API Key 等凭据头不回显；留空则保持已配置值不变</div>
              </div>
              <div class="form-group">
                <label class="form-label">登录地址 URL</label>
                <input class="form-input" v-model="form.fetch.login_url" :placeholder="isEdit ? '留空=保持不变（已配置登录地址已隐藏）' : 'https://…/login'" />
              </div>
              <div class="form-group full">
                <label class="form-label">登录表单字段（JSON 对象）</label>
                <textarea class="form-textarea" v-model="form.fetch.login_form" rows="2" :placeholder='isEdit ? "留空=保持不变（已配置登录表单已隐藏）" : "{\"username\":\"u\",\"password\":\"p\"}"' />
              </div>
            </div>
          </div>
        </div>

        <div class="form-card wizard-page" v-show="activeStep === 2">
          <div class="form-card-head"><span class="num">③</span><b>解析</b></div>
          <div class="form-card-body">
            <div class="form-grid">

              <div class="form-group">
                <label class="form-label">条目选择器</label>
                <input class="form-input" v-model="form.parse.selector" placeholder="CSS 或 XPath（// 开头）" />
                <div class="field-note" style="color:var(--c-hint);font-size:11.5px">如 ul.list li.item a · 或 //a[contains(@class,'item')]</div>
              </div>
              <div class="form-group">
                <label class="form-label">内容选择器</label>
                <input class="form-input" v-model="form.parse.content_selector" placeholder="CSS 或 XPath（// 开头）" />
                <div class="field-note" style="color:var(--c-hint);font-size:11.5px">如 article.main · 或 //article[@class='main']</div>
              </div>
              <div class="form-group full">
                <label class="form-label">分页选择器</label>
                <input class="form-input" v-model="form.parse.pagination" placeholder="如 a.next（留空=单页）" />
              </div>
              <template v-if="form.type === 'list_page'">
                <div class="form-group full">
                  <label class="form-label">列表数据路径 <span style="color:var(--c-hint);font-weight:400">（可选 · JSON 接口源）</span></label>
                  <input class="form-input" v-model="form.parse.data_path" placeholder="如 result.data（留空 = 接口根即数组）" />
                  <div class="field-note" style="color:var(--c-hint);font-size:11.5px">列表源若为返回条目数组的 JSON 接口：填条目数组路径 + 下方 URL 字段，即可替代条目选择器抽详情链接</div>
                </div>
                <div class="form-group full">
                  <label class="form-label">条目 URL 字段 <span style="color:var(--c-hint);font-weight:400">（可选 · 默认 url）</span></label>
                  <input class="form-input" v-model="form.parse.url_field" placeholder="url" />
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
                <div class="form-group">
                  <label class="form-label">目标表</label>
                  <input class="form-input" v-model="form.output.target_table" placeholder="留空 = 采集源ID 自动建表" />
                </div>
                <div class="form-group">
                  <label class="form-label">冲突策略</label>
                  <select class="form-select" v-model="form.output.conflict_strategy">
                    <option value="skip">跳过重复（幂等）</option>
                    <option value="overwrite">覆盖已有</option>
                    <option value="append">追加（保留重复）</option>
                  </select>
                </div>
                <div class="form-group" v-if="dsOk">
                  <label class="form-label">落库数据库（NL2SQL）</label>
                  <select class="form-select" v-model="form.output.datasource_id">
                    <option value="">空间默认库</option>
                    <option v-for="d in dss" :key="d.id" :value="d.id">{{ d.name }}</option>
                  </select>
                </div>
                <div class="form-group" v-else>
                  <label class="form-label">落库数据库 ID（NL2SQL）</label>
                  <input class="form-input" v-model="form.output.datasource_id" placeholder="ds_…（留空 = 空间默认库，自动注册可查）" />
                </div>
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
            <div class="form-grid">

              <div class="form-group">
                <label class="form-label">告警渠道</label>
                <div style="display:flex;flex-wrap:wrap;gap:4px">
                  <label v-for="c in CHANNELS" :key="c.k" class="chk-row"><input type="checkbox" :value="c.k" v-model="form.drift.channels" /> {{ c.l }}</label>
                </div>
              </div>
              <div class="form-group">
                <label class="form-label chk-row" style="justify-content:flex-start"><input type="checkbox" v-model="form.drift.enabled" /> 开启漂移监控</label>
              </div>
              <div class="form-group" v-if="form.drift.enabled">
                <label class="form-label">触发阈值（成功率 &lt; %）</label>
                <input class="form-input" type="number" v-model.number="form.drift.threshold" min="0" max="100" />
              </div>
              <div class="form-group" v-if="form.drift.enabled">
                <label class="form-label">连续次数</label>
                <input class="form-input" type="number" v-model.number="form.drift.consecutive" min="1" />
              </div>
            </div>
            <div class="form-sec-divider"></div>
            <div class="form-grid">
              <div class="form-group">
                <label class="form-label">告警渠道</label>
                <div style="display:flex;flex-wrap:wrap;gap:4px">
                  <label v-for="c in CHANNELS" :key="c.k" class="chk-row"><input type="checkbox" :value="c.k" v-model="form.alerts.channels" /> {{ c.l }}</label>
                </div>
              </div>
              <div class="form-group">
                <label class="form-label chk-row" style="justify-content:flex-start"><input type="checkbox" v-model="form.alerts.enabled" /> 定时抓取任务失败自动告警</label>
                <div class="field-note" style="color:var(--c-hint);font-size:11.5px;margin-top:4px">仅定时触发的抓取在自动重试耗尽后触发一次告警，瞬时失败不骚扰；配额/手动取消不告警。</div>
              </div>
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
            <button v-else class="btn btn-primary" :disabled="saving" @click="submit">
              <span v-if="saving" class="spinner"></span>
              {{ isEdit ? '保存修改' : '创建草稿' }}
            </button>
          </template>
        </div>
        <div class="drawer-foot-ops">
          <button v-if="mode === 'wizard' || isEdit" class="btn" :disabled="previewing" @click="preview" title="按当前表单小样本抓取，校验选择器是否命中">
            <span v-if="previewing" class="spinner"></span>
            <span v-else v-html="app.icons.eye" style="opacity:.8"></span>
            {{ previewing ? '抓取中…' : '试抓预览' }}
          </button>
          <button class="btn" @click="close">取消</button>
        </div>
      </div>
    </div>

    <!-- 试抓预览结果 -->
    <div v-if="previewResult" class="modal-overlay" v-escape="closePreview" @click.self="closePreview">
      <div class="modal-box compact" role="dialog" aria-modal="true" aria-label="试抓预览">
        <div class="modal-header">
          <span class="modal-title">试抓预览</span>
          <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="previewResult = null"><span v-html="app.icons.close"></span></button>
        </div>
        <div class="modal-body modal-scroll">
          <div class="preview-summary">
            抓取 <b>{{ previewResult.fetched }}</b> 次 · 产出 <b>{{ previewResult.count }}</b> 条
            <span v-if="previewResult.ok && previewResult.count === 0" class="preview-tip warn">
              <span v-html="app.icons.alert" style="margin-right:5px"></span>选择器未命中 —— 检查 CSS 选择器 / 授权域名 / robots.txt
            </span>
            <span v-else-if="!previewResult.ok" class="preview-tip err">
              <span v-html="app.icons.alert" style="margin-right:5px"></span>预览失败：{{ previewResult.message }}
            </span>
          </div>
          <div v-if="previewResult.items && previewResult.items.length" class="preview-list">
            <div v-for="(it, i) in previewResult.items" :key="i" class="preview-item">
              <div class="preview-title">{{ it.title || it.url }}</div>
              <div class="preview-url mono">{{ it.url }}</div>
              <div class="preview-content">{{ it.content }}</div>
            </div>
          </div>
          <div v-if="previewResult.logs && previewResult.logs.length" class="preview-logs">
            <div class="drawer-sec" style="margin-top:12px">过程日志</div>
            <div v-for="(l, i) in previewResult.logs" :key="i" class="log-line" :class="{ warn: l.startsWith('WARN') }">{{ l }}</div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, TYPE_LABEL, TYPE_DESC } from '../stores/sources.js'
import { useDataSourceStore, URL_TYPE_LABEL } from '../stores/dataSources.js'
import { useConfirmStore } from '../stores/confirm.js'

const props = defineProps({
  source: { type: Object, default: null },
  template: { type: Object, default: null },
  createFromSite: { type: Boolean, default: false },
  siteId: { type: String, default: '' },
})
const emit = defineEmits(['close', 'saved'])

const app = useAppStore()
const store = useSourceStore()
const dsStore = useDataSourceStore()
const confirm = useConfirmStore()
const saving = ref(false)
const previewing = ref(false)
const previewResult = ref(null)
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

const _listEq = (a, b) => {
  const A = (a || []).map(x => String(x).trim().toLowerCase()).filter(Boolean).sort()
  const B = (b || []).map(x => String(x).trim().toLowerCase()).filter(Boolean).sort()
  return A.length === B.length && A.every((x, i) => x === B[i])
}
const sensitiveChanged = computed(() => {
  if (!props.source) return { seeds: false, domains: false, type: false, output: false, link: false, any: false }
  const s = props.source
  const oa = s.output || {}
  const seeds = !_listEq(s.seeds, lst(form.seeds))
  const domains = !_listEq(s.allowed_domains, lst(form.allowed_domains))
  const type = (s.type || '') !== (form.type || '')
  const oaMode = _modeOf(oa) || 'db'  // 存量源无 mode → legacy db（与表单派生同口径）
  const fmMode = form.output.mode || 'none'
  const oaFmt = oa.mode === 'file' ? (oa.file_format === 'xlsx' ? 'xlsx' : 'csv') : ''
  const fmFmt = fmMode === 'file' ? (form.output.file_format === 'xlsx' ? 'xlsx' : 'csv') : ''
  const output = (oa.target_table || '') !== (form.output.target_table || '').trim()
    || (oa.datasource_id || '') !== (form.output.datasource_id || '').trim()
    || (oa.conflict_strategy || 'skip') !== (form.output.conflict_strategy || 'skip')
    || oaMode !== fmMode  // 产出去向改向（db↔none↔file）→ 敏感重审批
    || oaFmt !== fmFmt
  const link = (s.data_source_id || '') !== (form.data_source_id || '').trim()
  return { seeds, domains, type, output, link, any: seeds || domains || type || output || link }
})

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

/* 目标数据源下拉：仅管理员可访问 GET /api/v1/admin/datasources；403 回退文本输入（留空=空间默认库） */
const dss = ref([])
const dsOk = ref(false)
onMounted(async () => {
  store.loadCrawlConfig()  // 全局域名黑名单等运行配置（表单实时警告）
  dsStore.loadDataSources()  // 归属站点下拉候选（静默）
  if (!store.templates.length) store.loadTemplates()  // 预设栏目模板血缘徽标兜底（首帧未加载时）
  try {
    const r = await app.api('/api/v1/admin/datasources', { _silent: true })
    const arr = await r.json()
    if (Array.isArray(arr)) { dss.value = arr; dsOk.value = true }
  } catch (e) { dsOk.value = false }
})

const CHANNELS = [
  { k: 'email', l: '邮件' }, { k: 'webhook', l: 'Webhook' },
  { k: 'feishu', l: '飞书' }, { k: 'sms', l: '短信' },
]

function txt(v) { return (v || []).join('\n') }
function lst(s) { return String(s || '').split('\n').map(x => x.trim()).filter(Boolean) }
function safeJson(s, label) {
  try {
    const v = JSON.parse(s)
    return v && typeof v === 'object' && !Array.isArray(v) ? v : null
  } catch (e) { app.t(`${label} JSON 格式错误`, 'error'); return null }
}

/* 产出去向 mode 归一：仅认 db/none/file，其余（含存量无 mode）→ ''，由调用方按 legacy db 派生。
   （与后端 source_store._normalize_output「缺省/非法 ⇒ db」对应：前端存量源渲染为落库。） */
function _modeOf(out) {
  const m = String((out && out.mode) || '').trim().toLowerCase()
  return m === 'db' || m === 'none' || m === 'file' ? m : ''
}

function blank() {
  return {
    name: '', type: 'list_page', seeds: '', allowed_domains: '',
    template_id: '',  // v0.35 解析模板血缘（模板市场/预设栏目下落，纯引用不触发重审批）
    data_source_id: '', link_mode: '',  // 归属站点（站点台账）：'' = 不归属 | 'linked' = 归属
    respect_robots: true, user_agent: 'OctoEverDataBot/1.0',
    incremental: false,  // 持续增量（v0.34）：列表/站点地图源只抓「已见基线」之外的新 URL
    fetch: { rate_per_min: 30, timeout: 15, retry: 2, proxy: '', proxies: '', cookies: '', headers: '', render: '', login_url: '', login_form: '' },
    parse: { selector: '', content_selector: '', pagination: '', data_path: '', url_field: '' },
    schedule: { type: 'daily', cron: '', hour: 8 },
    output: { datasource_id: '', target_table: '', conflict_strategy: 'skip', mode: 'none', file_format: 'csv' },
    raw_retention_days: 7,
    drift: { enabled: false, threshold: 50, consecutive: 3, channels: [] },
    alerts: { enabled: false, channels: [] },  // 采集任务失败告警（定时抓取终局失败）
    crawl: { max_depth: 4, max_pages: 500, min_content_len: 300 },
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
  form.fetch = { ...b.fetch, ...(s.fetch || {}) }
  form.parse = { ...b.parse, ...(s.parse || {}) }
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
  form.alerts = { ...b.alerts, ...(s.alerts || {}) }
  form.crawl = { ...b.crawl, ...(s.crawl || {}) }
  // 模板不含真实 URL：由用户填入目标站点。已填种子/域名（先粘 URL 再应用模板）则保留不覆盖
  form.seeds = lst(form.seeds).length ? form.seeds : ''
  form.allowed_domains = lst(form.allowed_domains).length ? form.allowed_domains : ''
}

const fromTemplate = computed(() => !!props.template && !isEdit)

/* ── 简单模式自动识别（E3 / gaps doc A+B）：POST /crawl/detect 抓一次目标页 → 类型/标题/推荐模板 ── */
const detecting = ref(false)
const detectResult = ref(null)
async function detect() {
  const urls = lst(form.seeds)
  if (!urls.length) { app.t('请先填写种子 URL', 'warning'); return }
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
  app.t(`已应用模板「${t.name}」，结构与选择器已预填`)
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
const seedLinks = computed(() => (selectedDs.value ? (selectedDs.value.urls || []).filter(u => u.enabled) : []))
const linkLocked = computed(() => form.link_mode === 'linked' && !!selectedDs.value)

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
    rate_per_min: f.rate_per_min ?? 30, timeout: f.timeout ?? 15, retry: f.retry ?? 2,
    proxy: f.proxy || '', proxies: txt(f.proxies),
    cookies: f.cookies && Object.keys(f.cookies).length ? JSON.stringify(f.cookies, null, 2) : '',
    headers: f.headers && Object.keys(f.headers).length ? JSON.stringify(f.headers, null, 2) : '',
    render: f.render || '',
    login_url: (f.login && f.login.url) || '',
    login_form: f.login && f.login.form && Object.keys(f.login.form).length ? JSON.stringify(f.login.form, null, 2) : '',
  }
  form.parse = { selector: p.selector || '', content_selector: p.content_selector || '', pagination: p.pagination || '',
                 data_path: p.data_path || '', url_field: p.url_field || '' }
  form.schedule = { type: sc.type || 'daily', cron: sc.cron || '', hour: sc.hour ?? 8 }
  form.incremental = s.incremental === true  // 存量源缺省 = false（v0.34 兼容：存量源不进增量）
  const out = s.output || {}
  /* 存量源无 mode → legacy db（渲染为落库，改动不触发无谓重审批）；none/file 源照显其配置 */
  form.output = { datasource_id: out.datasource_id || '', target_table: out.target_table || '', conflict_strategy: out.conflict_strategy || 'skip',
                  mode: _modeOf(out) || 'db', file_format: (out.mode === 'file' && out.file_format === 'xlsx') ? 'xlsx' : 'csv' }
  form.raw_retention_days = s.raw_retention_days ?? 7
  form.drift = { enabled: !!d.enabled, threshold: d.threshold ?? 50, consecutive: d.consecutive ?? 3, channels: d.channels || [] }
  form.alerts = { enabled: !!al.enabled, channels: al.channels || [] }
  form.crawl = { max_depth: c.max_depth ?? 4, max_pages: c.max_pages ?? 500, min_content_len: c.min_content_len ?? 300 }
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
  form.link_mode = 'linked'   // data_source_id watch 随之强制 allowed_domains = 该站点主域名
  selectedUrl.value = null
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
      form.allowed_domains = ds.domain
      preselectApplied = true
    }
  }
})

/* 切归属模式 / 换站点 → 强制主域名 = 该源域名，并对齐勾选 */
watch([() => form.link_mode, () => form.data_source_id], ([mode, id]) => {
  if (mode !== 'linked') { form.data_source_id = ''; return }
  const ds = dsStore.dataSources.find(d => d.id === id)
  if (!ds) return
  form.allowed_domains = ds.domain  // 与后端 _resolve_data_source_link 同语义（服务端再次兜底）
  syncChecks()
})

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

/* ── 采集流程预览：五段管线随表单实时点亮（请求 → 解析 → 抽取 → 入库 → 分页）──
   试抓时按真实请求逐级点亮；结果 ok → 全绿，失败 → 回退为按完成度着色（真实错误在结果弹窗）。 */
const flowRun = ref(false)   // 试抓动画进行中
const flowPass = ref(null)   // null=未跑 | true=上次试抓成功 | false=失败
const flowStep = ref(0)      // 动画当前点亮到第几段
let flowTimer = null
const flowStages = computed(() => {
  const seedsOk = !!lst(form.seeds).length
  const selOk = !!form.parse.selector.trim()
  const pageOk = !!form.parse.pagination.trim()
  return [
    { key: 'fetch', icon: app.icons.play, name: '请求页面', ready: seedsOk,
      hint: seedsOk ? '已配置种子 URL' : '待填种子 URL' },
    { key: 'parse', icon: app.icons.filter, name: '解析列表',
      ready: selOk || !!form.parse.data_path.trim(),
      hint: selOk ? '已配条目选择器' : form.parse.data_path.trim() ? '已配 JSON 数据路径' : '待配条目选择器' },
    { key: 'extract', icon: app.icons.settings, name: '抽取字段', ready: selOk,
      hint: selOk ? '按选择器抽取字段' : '待配解析规则' },
    { key: 'store', icon: app.icons.database,
      name: form.output.mode === 'db' ? '写入目标库'
        : form.output.mode === 'file' ? '输出文件' : '留存快照', ready: true,
      hint: form.output.mode === 'db'
        ? (form.output.target_table.trim() ? '落库到 ' + form.output.target_table.trim() : '留空 = 按采集源自动建表')
        : (form.output.mode === 'file' ? '每跑自动落盘 ' + (form.output.file_format === 'xlsx' ? 'xlsx' : 'csv') + ' 文件'
                                       : '跑后可推送落库或导出文件') },
    { key: 'loop', icon: app.icons.refresh, name: '分页回环', ready: pageOk, off: !pageOk,
      hint: pageOk ? '已配分页选择器' : '未分页（单页抓取）' },
  ]
})
function flowState(s, i) {
  if (flowRun.value) {
    if (s.off) return 'off'
    if (!s.ready) return 'wait'
    if (i < flowStep.value) return 'ok'
    if (i === flowStep.value) return 'run'
    return 'ready'
  }
  if (flowPass.value === true) return s.off ? 'off' : 'ok'
  if (s.off) return 'off'
  return s.ready ? 'ready' : 'wait'
}
/* 试抓结束后再改表单 → 回到按完成度点亮，不保留上次成功态 */
watch(form, () => { if (flowPass.value !== null) flowPass.value = null }, { deep: true })
onBeforeUnmount(() => { clearInterval(flowTimer); flowTimer = null })

function close() {
  clearInterval(flowTimer); flowTimer = null
  emit('close')
}

function closePreview() { previewResult.value = null }  // 供预览弹窗 v-escape（值在渲染期即求值，不能写成赋值式）

/* 真向导：一页一步 —— 顶部步骤条导航 + 上一步/下一步，仅当前步骤可见 */
const STEPS = [
  { num: '①', name: '采集基本信息' },
  { num: '②', name: '抓取&反爬' },
  { num: '③', name: '解析' },
  { num: '④', name: '调度&入库' },
  { num: '⑤', name: '输出配置' },
  { num: '⑥', name: '告警' },
]
const bodyRef = ref(null)
const activeStep = ref(0)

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

/* 必填字段：红星 → 未填时输入框标红 + 跳到所在步骤并滚动定位 */
const missing = ref({ name: false, seeds: false })
function markRequired() {
  missing.value.name = !form.name.trim()
  missing.value.seeds = !lst(form.seeds).length
  const keys = ['name', 'seeds'].filter(k => missing.value[k])
  if (!keys.length) return true
  const el = document.querySelector(`[data-req="${keys[0]}"]`)
  if (el) {
    const page = el.closest('.wizard-page')
    if (page && bodyRef.value) {
      const idx = Array.from(bodyRef.value.querySelectorAll('.wizard-page')).indexOf(page)
      if (idx >= 0) activeStep.value = idx  // 必填字段所在的向导步骤
    }
    nextTick(() => el.scrollIntoView({ behavior: 'smooth', block: 'center' }))
  }
  return false
}
/* 填上即消除对应高亮 */
watch(() => form.name, v => { if (v.trim()) missing.value.name = false })
watch(() => form.seeds, v => { if (lst(v).length) missing.value.seeds = false })

/* 校验 + 组装 payload（保存 / 试抓预览共用）；失败返回 null（已 toast 原因） */
function buildPayload() {
  if (!markRequired()) return null

  /* SSRF 前端拦截：新建全量校验；编辑仅校验确实改动的字段（既存内网测试源改普通字段不受影响）。
     C5：后端 crawl_allow_internal_targets=True（自托管合法内网采集）时前端镜像放行，与后端口径一致；
     开关未加载（crawlConfig 空）时按默认 False 拦，与后端默认一致。 */
  if (!store.crawlConfig.allow_internal_targets && (!props.source || sensitiveChanged.value.seeds)) {
    const bad = _internalBad(lst(form.seeds))
    if (bad.length) { app.t('种子 URL 指向内网/私有网段（SSRF 防护已启用）：' + bad.slice(0, 3).join('、'), 'error'); return null }
  }
  if (!store.crawlConfig.allow_internal_targets && (!props.source || sensitiveChanged.value.domains)) {
    const bad = _internalBad(lst(form.allowed_domains))
    if (bad.length) { app.t('授权域名指向内网/私有网段（SSRF 防护已启用）：' + bad.slice(0, 3).join('、'), 'error'); return null }
  }

  /* 全局域名黑名单前端拦截（与后端 security 同语义）：命中即拒绝 */
  const badBl = _blacklistedBad([...lst(form.seeds), ...lst(form.allowed_domains)])
  if (badBl.length) { app.t('采集目标命中全局域名黑名单：' + badBl.slice(0, 3).join('、'), 'error'); return null }

  const cookies = form.fetch.cookies.trim() ? safeJson(form.fetch.cookies, 'Cookies') : {}
  if (cookies === null) return null
  const headers = form.fetch.headers.trim() ? safeJson(form.fetch.headers, '请求头') : {}
  if (headers === null) return null
  const loginForm = form.fetch.login_form.trim() ? safeJson(form.fetch.login_form, '登录表单') : {}
  if (loginForm === null) return null

  return {
    name: form.name.trim(),
    type: form.type,
    /* 持续增量仅对「发现新 URL」的列表/站点地图源生效（引擎白名单）；其余类型强制 false
       （single_page/api 种子即内容、whole_site BFS 语义不适用，防用户误开） */
    incremental: (form.type === 'list_page' || form.type === 'sitemap') ? !!form.incremental : false,
    seeds: lst(form.seeds),
    allowed_domains: lst(form.allowed_domains),
    data_source_id: (form.data_source_id || '').trim(),  // 归属站点（站点台账，sds_*；后端强约束）
    template_id: (form.template_id || '').trim(),  // 解析模板血缘（v0.35，空串=无血缘）
    respect_robots: form.respect_robots,
    user_agent: form.user_agent.trim() || 'OctoEverDataBot/1.0',
    fetch: {
      rate_per_min: Number(form.fetch.rate_per_min) || 30,
      timeout: Number(form.fetch.timeout) || 15,
      retry: Number(form.fetch.retry) || 0,
      proxy: form.fetch.proxy.trim(),
      proxies: lst(form.fetch.proxies),
      cookies,
      headers,
      render: form.fetch.render.trim(),
      login: form.fetch.login_url.trim() ? { url: form.fetch.login_url.trim(), form: loginForm } : {},
    },
    parse: {
      selector: form.parse.selector.trim(),
      content_selector: form.parse.content_selector.trim(),
      pagination: form.parse.pagination.trim(),
      data_path: form.parse.data_path.trim(),
      url_field: form.parse.url_field.trim(),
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
    },
    raw_retention_days: Number(form.raw_retention_days) || 7,
    drift: form.drift,
    alerts: form.alerts,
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

  /* 已启用采集源改敏感字段 → 先说明后果再保存（保存后后端会重新走审批并停用） */
  const sc = sensitiveChanged.value
  if (sourceApproved.value && sc.any) {
    const changed = [
      sc.seeds ? '种子 URL' : '', sc.domains ? '授权域名' : '',
      sc.type ? '类型' : '', sc.output ? '输出目标' : '', sc.link ? '归属站点' : '',
    ].filter(Boolean).join('、')
    if (!(await confirm.ask({ title: '修改敏感字段', message: `修改敏感字段（${changed}）后将重新走审批并自动停用该采集源，确认保存？`, confirmText: '确认保存' }))) return
  }

  saving.value = true
  try {
    const res = await store.saveSource(payload, props.source ? props.source.id : '')
    if (sourceApproved.value && sensitiveChanged.value.any) {
      if (res && res.status === 'pending_approval') app.t('已保存：敏感字段已更新，采集源已提交重新审批（当前停用）')
      else if (res && res.status === 'rejected') app.t('已保存：敏感字段已更新，但自动检查未通过：' + (res.reject_reason || ''), 'error')
      else app.t('已保存：敏感字段已更新，等待重新审批')
    } else {
      app.t(props.source ? '采集源已更新' : '采集源已创建（草稿）')
    }
    emit('saved')
  } catch (e) {
    app.t(e.message || '保存失败，请检查网络或配置后重试', 'error')
  } finally { saving.value = false }
}

/* 试抓预览：小样本跑一次抓取（不落库），看选择器是否命中、授权域名/robots 是否放行；
   同时驱动顶部流程条按真实请求逐级点亮（ok → 全绿，失败 → 回退完成度着色）。 */
async function preview() {
  const payload = buildPayload()
  if (!payload) return
  previewing.value = true
  flowPass.value = null
  flowStep.value = 0
  flowRun.value = true
  clearInterval(flowTimer)
  flowTimer = setInterval(() => { if (flowStep.value < 5) flowStep.value++ }, 300)
  try {
    const r = await app.api('/api/v1/crawl/preview?fetch_limit=5', { method: 'POST', body: payload })
    previewResult.value = await r.json()
    flowPass.value = !!(previewResult.value && previewResult.value.ok)
  } catch (e) {
    app.t(e.message, 'error')
    flowPass.value = false
  } finally {
    clearInterval(flowTimer); flowTimer = null
    flowRun.value = false
    previewing.value = false
  }
}
</script>
