<template>
  <div class="pd-mask" v-escape="onClose" @click.self="onClose">
    <div class="pd-panel" role="dialog" aria-modal="true" aria-label="试抓预览调试工作台">
      <!-- 顶栏 -->
      <div class="pd-head">
        <div class="pd-head-l">
          <span class="pd-title">试抓预览调试</span>
          <span v-if="typeLabel" class="tag status-pill pd-type" :title="'采集源类型：' + typeLabel">{{ typeLabel }}</span>
          <span class="pd-sub">小样本抓取 · 不入库 · 规则改动仅本次生效</span>
        </div>
        <div class="pd-head-r">
          <div class="pd-seg" role="tablist" aria-label="抓取模式">
            <button type="button" :class="{ active: mode === 'static' }" @click="mode = 'static'"
                    title="轻量静态：直接请求目标页解析，不执行页面 JS">轻量静态</button>
            <button type="button" :class="{ active: mode === 'browser' }" @click="mode = 'browser'"
                    title="浏览器渲染：真实浏览器执行页面 JS 后抓取再解析（动态渲染页适用）；环境未装 playwright 自动降级静态并见过程日志">浏览器渲染</button>
          </div>
          <label v-if="mode === 'browser'" class="pd-wait"
                 title="这里的「渲染等待」只控制第二步(等 JS 数据落地)，与「单页加载超时」是两笔时间，别混淆：
① 单页加载超时 = 浏览器打开页面最多等 N 秒(预览已垫到 60s 地板，goto 到不了 DOMContentLoaded 就整页超时产出 0)；
② 本输入框 渲染等待 = 页面已加载后、截帧前最多再等 N 秒让 JS 异步数据灌入 DOM(有界 networkidle，页面提前空闲立即返回；0=关闭稳定化)。
改本框不影响①(①的地板只对本次预览生效、不落库)。">
            <span class="pd-wait-l">渲染等待</span>
            <input class="form-input pd-wait-i" type="number" min="0" max="30" step="1"
                   v-model.number="renderWait" @change="renderWait = clampWait(renderWait)" />
            <span class="pd-wait-u">s</span>
          </label>
          <div v-if="staleRules" class="pd-stale" :title="staleTitle">
            <span v-html="app.icons.alert"></span>{{ staleText }}
          </div>
          <span class="pd-lamp" :class="status" role="status" :aria-label="'状态：' + stateText"
                :title="lampTitle"></span>
          <button class="btn btn-primary pd-run" :disabled="running"
                  :title="running ? '' : '手动触发 = 强制真抓一次（忽略 5min 快照缓存，直接请求目标页并重新跑引擎解析）；改选择器后要看引擎抽取结果就点这里'"
                  @click="startRun(true)">
            <span v-if="running" class="spinner"></span>
            <span v-else v-html="app.icons.refresh"></span>
            <span>{{ running ? '抓取中…' : (result ? '重新抓取' : '开始抓取') }}</span>
          </button>
          <button class="btn" @click="onClose">关闭</button>
        </div>
      </div>

      <!-- 错误横幅（必填缺失 / 后端 message / 语义校验失败） -->
      <div v-if="errText" class="pd-banner err">
        <span class="pd-banner-ic" v-html="app.icons.alert"></span>{{ errText }}
      </div>

      <!-- 主体：左舞台（可视化/快照）+ 右规则草稿 -->
      <div class="pd-main">
        <section class="pd-stage">
          <div class="pd-stage-head">
            <div class="pd-seg" role="tablist" aria-label="预览视图">
              <button type="button" :class="{ active: viewTab === 'html' }" @click="goTab('html')">HTML 快照</button>
              <button type="button" :class="{ active: viewTab === 'viz' }" @click="goTab('viz')">可视化预览</button>
            </div>
            <div v-if="result" class="pd-stage-stat">
              <span><b>{{ result.fetched }}</b> 次抓取</span><i></i><span><b>{{ result.count }}</b> 条命中</span>
              <!-- v0.88：本次**实际**有没有走浏览器（服务端 stats.render_used / render_degraded）。
                   入口链接级覆盖让「配置写的是静态、这条链接其实在渲染」成为常态 —— 不显示实际值，
                   用户只能按站点档猜，与「界面说的和实际跑的不一致」同罪。 -->
              <span v-if="result.render_used || result.render_degraded" class="pd-render"
                    :class="{ degraded: result.render_degraded, render: result.render_used && !result.render_degraded }"
                    :title="result.render_degraded
                      ? '本次请求了浏览器渲染，但环境未安装 playwright，已降级为静态抓取（JS 动态页只会拿到空壳源码）'
                      : '本次实际用浏览器加载后取帧（入口链接级渲染覆盖或站点访问风控声明）'">
                {{ result.render_degraded ? '渲染已降级' : '已渲染' }}
              </span>
              <span v-else class="pd-render" title="本次全部请求走静态抓取（httpx，不执行页面 JS）">静态</span>
              <span v-if="result.cached" class="pd-cached" title="同「租户+用户+URL+解析规则+渲染方式」5 分钟内命中快照缓存，未重抓目标页；点右上「重新抓取」可强制真抓一次">· 缓存</span>
            </div>
          </div>

          <div class="pd-stage-body">
            <!-- 可视化：引擎回传首页源码 → 沙箱 iframe 渲染 + 选择器命中高亮；未取到源码回退引擎命中 feed -->
            <div v-if="viewTab === 'viz'" class="pd-pane-wrap">
              <div v-if="htmlSnapshot" class="pd-pane">
                <div v-if="jpage" class="pd-jpage-note">
                  已识别 <b>Jpage 政务模板</b>：列表数据来自页面内嵌 XML（{{ jpage.records }} 条记录）。
                  下方渲染的是引擎<b>派生的虚拟列表 DOM</b>，非原始页面 DOM —— 条目选择器作用在它上面，
                  高亮与运行时命中严格一致。
                </div>
                <div v-if="!isHtmlBody" class="pd-pane-hint">
                  <span v-html="app.icons.eye"></span> 该源本次返回<span class="mono">{{ bodyKind }}</span>，非 HTML 页面 —— 高亮不适用，命中判定见下方「解析样例 + 过程日志」。
                </div>
                <iframe v-else ref="iframeRef" class="pd-iframe" sandbox="allow-scripts"
                        :srcdoc="htmlDoc" title="目标页实时渲染：条目选择器（琥珀描边）/ 内容选择器（绿描边）命中已高亮"></iframe>
              </div>
              <div v-else class="pd-feed">
                <div v-if="result && result.items && result.items.length" class="pd-feed-inner">
                  <div class="pd-feed-note"><span v-html="app.icons.eye"></span> 本次未取到页面源码（HTTP 失败 / 空响应体 / 非抓取页）—— 下方为引擎仍命中的条目</div>
                  <div v-for="(it, i) in result.items" :key="i" class="pd-feed-item">
                    <div class="pd-feed-t">{{ it.title || '（无标题）' }}</div>
                    <div class="pd-feed-u mono">{{ it.url }}</div>
                  </div>
                </div>
                <div v-else class="pd-empty">
                  <div class="pd-empty-ic" v-html="app.icons.eye"></div>
                  <b>{{ running ? '正在抓取…' : (result ? '未取到页面源码' : '尚未抓取') }}</b>
                  <p class="pd-empty-p muted">{{ running ? '请求目标页并跑引擎解析，稍候…' : (result ? 'HTTP 失败 / 空响应体 / 非 HTML 页时此处为空；可改规则或用「浏览器渲染」模式重抓。' : '点右上「开始抓取」后，这里将实时渲染目标页，并高亮「条目 / 内容」选择器命中区域。') }}</p>
                </div>
              </div>
            </div>
            <!-- HTML 快照：回传源码仅文本展示（不注入），过长截断加标记 -->
            <div v-else class="pd-html">
              <template v-if="htmlSnapshot">
                <pre class="pd-code pd-mono">{{ htmlView }}</pre>
              </template>
              <div v-else class="pd-empty">
                <div class="pd-empty-ic" v-html="app.icons.eye"></div>
                <b>HTML 快照未取到</b>
                <p class="pd-empty-p muted">本次预览引擎未回传首页源码（HTTP 失败 / 空响应体 / 非 HTML）；成功抓取后此处展示抓取页原始 HTML。</p>
              </div>
            </div>
          </div>
        </section>

        <aside class="pd-rules">
          <div class="pd-rules-head">
            <div class="pd-rules-head-l">
              <b>解析规则草稿</b>
              <span class="pd-rules-note">改解析不自动写回 · 点各行「回填」才写回编辑表单（保存时生效）</span>
              <span class="pd-rules-note pd-localnote">命中徽标＝<b>服务端</b>按<b>实际生效</b>的选择器在本次抓到的样本页上数的命中（条目选择器数列表页、标题/正文数详情页）；草稿与生效值不同时徽标 tooltip 会点破。本地 iframe 只负责画高亮轮廓</span>
            </div>
            <label class="chk-row pd-auto" :title="auto ? '渲染方式/渲染等待改动后自动重抓（这些变化会得到不同页面）；只改选择器等解析规则 → 命中靠本地沙箱即时核对、不自动重抓，要看引擎抽取结果点「重新抓取」' : '关闭自动：手动点「重新抓取」'">
              <input type="checkbox" v-model="auto" />自动重抓
            </label>
          </div>
          <div class="pd-rules-fields">
            <div class="pd-rf">
              <div class="pd-rf-h">
                <label class="pd-lbl">条目选择器 <span class="pd-opt">列表条目链接 / 容器</span></label>
                <span class="pd-rf-r">
                  <span v-if="hitVisible('selector')" class="pd-hitbadge" :class="hitCls('selector')" :title="hitTitle('selector')"
                        @mouseenter="focusRule('selector')" @mouseleave="blurRule">{{ hitText('selector') }}</span>
                  <button v-if="fillable('selector')" type="button" class="pd-fillbtn" title="把预览验证过的「条目选择器」写回编辑表单（点保存采集源后生效）" @click="backfill('selector')">回填</button>
                </span>
              </div>
              <input class="form-input pd-mono" v-model="draft.selector" placeholder="CSS 或 XPath（// 开头）" spellcheck="false"
                     @focus="focusRule('selector')" @blur="blurRule" @mouseenter="focusRule('selector')" @mouseleave="blurRule" />
              <div class="pd-note">列表页抽条目；single/api 源留空即按种子本身取内容</div>
            </div>
            <!-- 标题选择器（v0.52 补）：此前面板**根本没有这个输入** —— 命中徽标无从与草稿比对，
                 draftOverridden 也覆盖不到它。而 2026-09-11 湖北事故坏的正是这一个键。 -->
            <div class="pd-rf" v-if="typeKey !== 'api'">
              <div class="pd-rf-h">
                <label class="pd-lbl">标题选择器 <span class="pd-opt">详情页标题</span></label>
                <span class="pd-rf-r">
                  <span v-if="hitVisible('title_selector')" class="pd-hitbadge" :class="hitCls('title_selector')" :title="hitTitle('title_selector')">{{ hitText('title_selector') }}</span>
                  <button v-if="fillable('title_selector')" type="button" class="pd-fillbtn" title="把预览验证过的「标题选择器」写回编辑表单（点保存采集源后生效）" @click="backfill('title_selector')">回填</button>
                </span>
              </div>
              <input class="form-input pd-mono" v-model="draft.title_selector" placeholder="留空 = 自动取 <title>（CSS 或 XPath）" spellcheck="false" />
              <div class="pd-note">作用在<b>详情页</b>上（列表页数不到它）；留空则回退 <code>&lt;title&gt;</code> → 首个 h1</div>
            </div>
            <div class="pd-rf">
              <div class="pd-rf-h">
                <label class="pd-lbl">内容选择器 <span class="pd-opt">正文提取</span></label>
                <span class="pd-rf-r">
                  <span v-if="hitVisible('content_selector')" class="pd-hitbadge" :class="hitCls('content_selector')" :title="hitTitle('content_selector')"
                        @mouseenter="focusRule('content_selector')" @mouseleave="blurRule">{{ hitText('content_selector') }}</span>
                  <button v-if="fillable('content_selector')" type="button" class="pd-fillbtn" title="把预览验证过的「内容选择器」写回编辑表单（点保存采集源后生效）" @click="backfill('content_selector')">回填</button>
                </span>
              </div>
              <input class="form-input pd-mono" v-model="draft.content_selector" placeholder="CSS 或 XPath（// 开头）" spellcheck="false"
                     @focus="focusRule('content_selector')" @blur="blurRule" @mouseenter="focusRule('content_selector')" @mouseleave="blurRule" />
              <div class="pd-note">如 article.main · 或 //article[@class='main']</div>
            </div>
            <div class="pd-rf">
              <div class="pd-rf-h">
                <label class="pd-lbl">分页选择器 <span class="pd-opt">翻页链接（留空=单页）</span></label>
                <span class="pd-rf-r">
                  <button v-if="fillable('pagination')" type="button" class="pd-fillbtn" title="把预览验证过的「分页选择器」写回编辑表单（点保存采集源后生效）" @click="backfill('pagination')">回填</button>
                </span>
              </div>
              <input class="form-input pd-mono" v-model="draft.pagination" placeholder="如 a.next" spellcheck="false" />
            </div>
            <template v-if="typeKey === 'list_page'">
              <div class="pd-rf">
                <div class="pd-rf-h">
                  <label class="pd-lbl">JSON 数据路径 <span class="pd-opt">接口列表源专用</span></label>
                  <span class="pd-rf-r">
                    <button v-if="fillable('data_path')" type="button" class="pd-fillbtn" title="把预览验证过的「JSON 数据路径」写回编辑表单（点保存采集源后生效）" @click="backfill('data_path')">回填</button>
                  </span>
                </div>
                <input class="form-input pd-mono" v-model="draft.data_path" placeholder="如 data（留空=根即数组；JSONP 回调名不算路径）" spellcheck="false" />
              </div>
              <div class="pd-rf">
                <div class="pd-rf-h">
                  <label class="pd-lbl">条目 URL 字段 <span class="pd-opt">默认 url</span></label>
                  <span class="pd-rf-r">
                    <button v-if="fillable('url_field')" type="button" class="pd-fillbtn" title="把预览验证过的「条目 URL 字段」写回编辑表单（点保存采集源后生效）" @click="backfill('url_field')">回填</button>
                  </span>
                </div>
                <input class="form-input pd-mono" v-model="draft.url_field" placeholder="url" spellcheck="false" />
              </div>
              <div class="pd-rf">
                <label class="pd-lbl" title="勾选：data_path 字段内容是一段 HTML（异步 CMS 列表壳），引擎把它当 HTML、用「条目选择器」二次抽详情链接；url_field 忽略">
                  <input type="checkbox" v-model="draft.html_under_json"
                         style="width:14px;height:14px;accent-color:var(--c-accent);margin:0;cursor:pointer" />
                  <span>该路径是 HTML 片段（非数组）</span>
                </label>
                <div class="pd-note">data_path 字段内容是一段 HTML（如 <code>{"data":{"html":"…"}}</code>）：按上方「条目选择器」二次抽详情链接</div>
              </div>
              <!-- 链接正则（v0.85）：锚点是 `<a href="javascript:…">` 这类点击跳转时，普通抽取把整条丢掉。
                   两键属「解析」范畴 → 随草稿进面板、可改可试可回填。下面的「本页实测」是**服务端真跑出来的**
                   落地情况（result.link_url），与「配得对不对」（输入框旁后端 verdict）是两码事。 -->
              <div class="pd-rf">
                <div class="pd-rf-h">
                  <label class="pd-lbl">链接正则 <span class="pd-opt">条目链接写在锚点 JS 里时用</span></label>
                  <span class="pd-rf-r">
                    <button v-if="fillable('link_url_regex')" type="button" class="pd-fillbtn" title="把预览验证过的「链接正则」写回编辑表单（点保存采集源后生效）" @click="backfill('link_url_regex')">回填</button>
                  </span>
                </div>
                <input class="form-input pd-mono" v-model="draft.link_url_regex" placeholder="如 toXxs\('([0-9a-f]+)'\)" spellcheck="false" />
                <div class="pd-note">在锚点的 <code>href</code> / <code>onclick</code> / <code>data-url</code> 值上搜一次（顺序即优先级），恰好 1 个捕获组</div>
              </div>
              <div class="pd-rf">
                <div class="pd-rf-h">
                  <label class="pd-lbl">链接 URL 模板 <span class="pd-opt">与正则成对</span></label>
                  <span class="pd-rf-r">
                    <button v-if="fillable('link_url_template')" type="button" class="pd-fillbtn" title="把预览验证过的「链接 URL 模板」写回编辑表单（点保存采集源后生效）" @click="backfill('link_url_template')">回填</button>
                  </span>
                </div>
                <input class="form-input pd-mono" v-model="draft.link_url_template" placeholder="如 /shga/wzXxfbGj/detail?pa={1}" spellcheck="false" />
                <!-- 服务端实测的落地情况（仅两键配置时回传）：配得对不对看输入框旁的后端 verdict，
                     「在这页真中了几条」看这里 —— 合成一句话才是「正则配了却没用上」的全貌。 -->
                <div v-if="linkStats" class="pd-note">
                  本页实测：正则抽到 <b>{{ linkStats.by_regex }}</b> 条<template v-if="linkStats.by_fallback">，另有 {{ linkStats.by_fallback }} 条走普通 href</template>
                </div>
                <div v-if="linkStats && !linkStats.by_regex" class="pd-note" style="color:var(--c-warning-strong)">
                  正则在本页一条也没命中 —— 条目 URL 全靠普通 href，核对正则与上方「条目选择器」
                </div>
              </div>
            </template>
            <div v-if="anyFillable" class="pd-fill-actions">
              <button type="button" class="pd-fillbtn pd-fillbtn-all" @click="backfillAll"
                      :title="'把以下 ' + fillCount + ' 个已调好的选择器一并写回编辑表单：' + RULE_FIELDS.filter(fillable).join('、')">全部回填编辑页（{{ fillCount }}）</button>
              <span class="muted pd-fill-note">这些预览值尚未写回编辑表单，点此处或各行「回填」写入，保存采集源后生效</span>
            </div>
            <div class="pd-rf-tip">
              <span v-html="app.icons.eye"></span>「抓取」仅按此草稿跑一次引擎解析验证；验证 OK 后点各行「回填」把选择器写回编辑表单，保存采集源时落库。
            </div>
          </div>
        </aside>
      </div>

      <!-- 底部：解析样例 + 过程日志 -->
      <div class="pd-bottom">
        <section class="pd-result">
          <div class="pd-sec-head">
            <b>解析样例</b>
            <span class="pd-sec-sub muted">引擎按上方草稿规则实抓 · 样本上限 5</span>
          </div>
          <div class="pd-result-body">
            <!-- v0.53 服务端实际生效的解析：与右侧草稿、与可视化区的本地命中徽标**三权分立**。
                 引擎按「入口 > 站点 > 源级」逐键覆盖，草稿里填的值可能一次都没被用上（2026-09-11
                 真故障：草稿 union 本地命中 ✓，服务端按站点规则抽 0）。这里给的是服务端回传的
                 真实取值与出处，是「为什么正式跑抽不出正文」唯一可信的答案。 -->
            <div v-if="!running && usedRows.length" class="pd-used" :class="{ warn: draftOverridden.length }">
              <div class="pd-used-h">
                <b>服务端实际生效的解析</b>
                <span class="pd-used-sub muted">引擎按「入口 &gt; 站点 &gt; 源级」逐键覆盖后的值 —— 与右侧草稿可能不同</span>
              </div>
              <div v-if="draftOverridden.length" class="pd-used-warn">
                ⚠ 右侧草稿里填的<template v-for="(k, i) in draftOverridden" :key="k"><span v-if="i">、</span>{{ PARSE_KEY_LABELS[k] || k }}</template>选择器<strong>本次并没有被使用</strong>：服务端取自站点规则。
                本地命中徽标只说明草稿选择器匹配 DOM，不代表提取按它执行。
              </div>
              <div class="pd-used-list">
                <div v-for="(r, i) in usedRows" :key="i" class="pd-used-row">
                  <span class="pd-used-stage">{{ r.stage === 'list' ? '列表' : '详情' }}</span>
                  <span class="pd-used-dom mono" :title="r.url">{{ r.url }}</span>
                  <span class="pd-used-sels">
                    <code v-if="r.content_selector">正文 {{ r.content_selector }}</code>
                    <code v-if="r.title_selector">标题 {{ r.title_selector }}</code>
                    <code v-if="r.stage === 'list' && r.selector">条目 {{ r.selector }}</code>
                  </span>
                  <!-- 出处（v0.54）：归属源读后端记的 `ledger` 逐键痕迹（台账值是被静默并进 parse 的，
                       光看 source 会把站点来的值标成「源级配置」）；装配源/源级维持原口径。 -->
                  <span class="pd-used-src" :class="{ site: r.source !== 'source' }" :title="parseUsedLabel(r)">
                    {{ parseUsedLabel(r) }}
                  </span>
                  <span v-if="ledgerTags(r).length" class="pd-used-keys">
                    <span v-for="(t, i) in ledgerTags(r)" :key="t.key" class="pd-used-k"><template v-if="i"> · </template>{{ t.key }} → {{ t.label }}</span>
                  </span>
                </div>
              </div>
            </div>
            <div v-if="running" class="pd-hint"><span class="spinner"></span> 抓取中：请求目标页并跑解析，稍候…</div>
            <template v-else-if="result && result.ok">
              <div v-if="result.items && result.items.length" class="pd-list">
                <div v-for="(it, i) in result.items" :key="i" class="pd-item">
                  <div class="pd-item-t">{{ it.title || '（无标题）' }}</div>
                  <div class="pd-item-u mono">{{ it.url }}</div>
                  <div v-if="it.content" class="pd-item-c">{{ it.content }}</div>
                  <div v-if="it.fields && Object.keys(it.fields).length" class="pd-item-f">
                    <span v-for="(v, k) in it.fields" :key="k" class="pd-item-fg">{{ k }}<span class="muted">＝</span>{{ v }}</span>
                  </div>
                </div>
              </div>
              <div v-else class="pd-empty small">
                <b>0 条命中</b>
                <p class="pd-empty-p muted">{{ (result.diagnosis && result.diagnosis.message) || '检查「条目选择器」是否匹配目标页实际 DOM；若页面为 JS 动态渲染，可切右上「浏览器渲染」模式重抓（可视化区同步看高亮）。过程日志见右侧。' }}</p>
                <p v-if="result.diagnosis && result.diagnosis.suggests_render" class="pd-empty-p muted">提示：可切右上「浏览器渲染」模式重抓，对照可视化区高亮核对选择器。</p>
              </div>
            </template>
            <div v-else-if="result && !result.ok" class="pd-empty small">
              <b>预览失败</b>
              <p class="pd-empty-p muted">{{ result.message || errText || '抓取失败，见右侧过程日志' }}</p>
            </div>
            <div v-else class="pd-empty small">
              <b>{{ errText ? '预览未执行' : '尚未抓取' }}</b>
              <p class="pd-empty-p muted">{{ errText ? '请先处理上方提示后重试。' : '点右上「开始抓取」按当前表单 + 规则草稿跑一次小样本。' }}</p>
            </div>
          </div>
        </section>
        <section class="pd-logs">
          <div class="pd-sec-head"><b>过程日志</b></div>
          <div class="pd-logs-body" ref="logBox">
            <div v-if="running" class="pd-hint">日志将随抓取更新…</div>
            <div v-else-if="logLines.length" class="pd-loglist">
              <div v-for="(l, i) in logLines" :key="i" class="pd-log" :class="{ warn: l.startsWith('WARN') }">{{ l }}</div>
            </div>
            <div v-else class="pd-hint muted">暂无日志</div>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from '../stores/app.js'
import { PARSE_KEY_LABELS, parseUsedLabel } from '../utils/parseProfile.js'  // v0.53「服务端实际生效」块的键名口径（与源表单同源）+ v0.54 出处标签

const props = defineProps({
  init: { type: Object, default: () => ({}) },   // 打开时快照的当前解析配置
  typeLabel: { type: String, default: '' },      // 采集源类型展示名
  typeKey: { type: String, default: '' },        // 采集源类型键（list_page 额外显示 JSON 路径字段）
  run: { type: Function, required: true },       // async (draft) => {ready:true,data} | {ready:false,missing?,reason?}
})
const emit = defineEmits(['close', 'backfill'])
const app = useAppStore()

/* 规则草稿：面板打开时由父 openDebug 快照当前表单 parse（编辑页 → 预览：自动填充）。
   默认仅面板内生效；验证 OK 后点各行/全部「回填」经 emit('backfill') 写回父表单 parse，保存时落库。 */
const draft = reactive({
  selector: props.init.selector || '',
  title_selector: props.init.title_selector || '',
  content_selector: props.init.content_selector || '',
  pagination: props.init.pagination || '',
  data_path: props.init.data_path || '',
  url_field: props.init.url_field || '',
  html_under_json: !!props.init.html_under_json,
  // 链接正则两键（v0.85）：与 data_path/url_field 同属「怎么从这个列表拿到条目 URL」，
  // 故随草稿进入面板、可改可试、可回填（请求形态两键刻意不带：那只影响怎么发请求）。
  link_url_regex: props.init.link_url_regex || '',
  link_url_template: props.init.link_url_template || '',
})
/* 表单基线 = 打开瞬间父表单各选择器值。草稿值非空且 ≠ 基线 → 该行出「回填」（预览调过、尚未写回）。
   回填某行后把基线同步为该值 → 按钮消失；再次改动又出现。清空不提供回填（防误清源规则）。 */
const formBase = reactive({
  selector: props.init.selector || '',
  title_selector: props.init.title_selector || '',
  content_selector: props.init.content_selector || '',
  pagination: props.init.pagination || '',
  data_path: props.init.data_path || '',
  url_field: props.init.url_field || '',
  link_url_regex: props.init.link_url_regex || '',
  link_url_template: props.init.link_url_template || '',
})
const RULE_FIELDS = ['selector', 'title_selector', 'content_selector', 'pagination', 'data_path', 'url_field',
                     'link_url_regex', 'link_url_template']
function fieldVal(k) { return String(draft[k] || '').trim() }
function fillable(k) {
  const v = fieldVal(k)
  return !!v && v !== String(formBase[k] || '').trim()
}
const fillCount = computed(() => RULE_FIELDS.filter(fillable).length)
const anyFillable = computed(() => fillCount.value > 0)
function backfill(k) {           // 单行：仅把该键写回父表单 parse
  const v = fieldVal(k)
  formBase[k] = v
  emit('backfill', { [k]: v })
}
function backfillAll() {         // 全部：把所有「可回填」键一次写回
  const patch = {}
  for (const k of RULE_FIELDS) {
    if (!fillable(k)) continue
    const v = fieldVal(k)
    formBase[k] = v
    patch[k] = v
  }
  if (Object.keys(patch).length) emit('backfill', patch)
}
/* 浏览器渲染等待秒数：随 init 快照源表单当前值（父 openDebug 写入），默认 15；仅 browser 模式随 run 下发 */
function clampWait(raw) {
  const n = Number(raw)
  return (raw === '' || raw === null || raw === undefined || !Number.isFinite(n))
    ? 15 : Math.max(0, Math.min(30, Math.round(n)))
}
const renderWait = ref(clampWait(props.init.render_wait))

/* 抓取模式：轻量静态（直接请求解析）| 浏览器渲染（真实浏览器执行 JS 后抓取，动态渲染页适用）
   browser 时父 run 会置 force_render='playwright'（调试期覆盖本次抓取；环境未装 playwright 自动降级静态） */
const mode = ref('static')
const viewTab = ref('html')  // html HTML 快照（首屏默认=实际抓到的字节） | viz 可视化预览（近似重渲染+命中高亮）
/* 页签是否被用户手动切过：手动过就不再自动跳 viz（尊重用户此刻想看的视图）。
   未手动且这次抓回 HTML + 有命中规则 → 自动落 viz，让「抓完即静态匹配高亮」一屏可见，
   而不是让用户停在 HTML 源码文本上以为高亮没生效 / 要重新抓取。 */
const tabManual = ref(false)
function goTab(t) { tabManual.value = true; viewTab.value = t }
const running = ref(false)
const status = ref('idle')   // idle | running | done | fail
const result = ref(null)     // /crawl/preview 响应 {ok, fetched, count, items, html, html_url, logs, message}
const errText = ref('')

const stateText = computed(() =>
  status.value === 'running' ? '抓取中' :
  status.value === 'done' ? '成功' :
  status.value === 'fail' ? '失败' : '待抓取')
/* 信号灯悬停说明：本体只显示色灯（灰=待抓取 黄=运行中闪烁 绿=成功 红=失败） */
const lampTitle = computed(() =>
  status.value === 'running'
    ? '运行中（黄灯闪烁）：正在请求/渲染目标页，可看右侧「过程日志」'
    : status.value === 'done'
      ? '成功（绿灯）：本次结果对应当前抓取方式与规则；切模式/改规则后会变灰（渲染变化自动重抓；解析变化待手动「重新抓取」）'
      : status.value === 'fail'
        ? '失败（红灯）：见右侧错误横幅与过程日志'
        : '待抓取（灰灯）：尚无有效结果或已过期')
const logLines = computed(() => (result.value && result.value.logs) || [])

/* ── P2：HTML 快照通道 + 可视化高亮（引擎回传首页源码 → 沙箱 iframe 渲染）
   安全模型：srcdoc + sandbox="allow-scripts"（无 allow-same-origin → opaque origin，
   宿主 localStorage/cookie 不可达）；页面脚本/内嵌对象经 sanitize 剥除，仅注入本高亮监听脚本。 */
const iframeRef = ref(null)
const focusKey = ref('')   // 反链联动：当前聚焦规则组，其余组降透明

/* 命中徽标 = **服务端**在该样本页上的真实命中数（v0.52；来自 payload.selector_hits）。
   iframe 现在只管**画高亮轮廓**，不再供数：它的计数是本地拿草稿数 DOM —— 与运行时的 lxml 是
   **两套引擎**，且它只能数列表页（title/content 选择器作用在**详情页**上，那份 body 根本不在
   iframe 里）。2026-09-11 湖北事故正是「本地绿 ✓、服务端 0 命中」这个形态。 */
const selHits = computed(() => {
  const m = {}
  for (const h of ((result.value && result.value.selector_hits) || [])) {
    if (h && h.key) m[h.key] = h
  }
  return m
})
const hitInfo = key => selHits.value[key] || null

/* 链接正则在**本页**的落地情况（v0.85）：服务端实测（`result.link_url`，仅两键配置时才回传）——
   与输入框旁那份「配置对不对」的后端 verdict 是两回事：一个答语法，一个答在这一页真中了几条。
   ⚠️ 草稿改动**不影响**它（它是上次抓取按生效值数出来的），要看新正则得点「重新抓取」。 */
const linkStats = computed(() => {
  const s = result.value && result.value.link_url
  return (s && typeof s === 'object') ? s : null
})

/* Jpage 内嵌列表（政务模板）：服务端从页面 `<script type="text/xml">` 的 XML 派生出虚拟列表文档。
   渲染与高亮都必须走**派生文档** —— 管线渲染前会剥掉所有 <script>（见 sanitizeHtml），原始页在面板里
   必然是一片空白列表区，用户配的条目选择器在原始页上也永远高亮不到。 */
const jpage = computed(() => {
  const j = result.value && result.value.jpage
  return (j && j.html) ? j : null
})
const htmlSnapshot = computed(() => !!((jpage.value && jpage.value.html) || (result.value && result.value.html) || '').length)
const isHtmlBody = computed(() => /^\s*</.test((jpage.value && jpage.value.html) || (result.value && result.value.html) || ''))
const bodyKind = computed(() => {
  const t = ((result.value && result.value.html) || '').trim()
  if (!t) return '空响应体'
  if (t[0] === '{' || t[0] === '[') return 'JSON'
  if (t[0] === '<') return 'HTML'
  return '纯文本'
})
/* 高亮组仅条目/内容选择器（pagination 是 {n} URL 模板，非 DOM 选择器 → 不高亮）；颜色与右侧命中徽标语义一致 */
const RULE_GROUPS = [
  { key: 'selector', color: '#d97706', label: '条目选择器' },
  { key: 'content_selector', color: '#059669', label: '内容选择器' },
]
const htmlStageReady = computed(() => htmlSnapshot.value && isHtmlBody.value && viewTab.value === 'viz')
/* 存在任一命中规则（条目/内容选择器）→ 抓完可自动切可视化预览展示高亮 */
const anyRule = computed(() => RULE_GROUPS.some(g => !!(draft[g.key] || '').trim()))

const HTML_VIEW_MAX = 500000
const htmlView = computed(() => {
  const h = (result.value && result.value.html) || ''
  return h.length > HTML_VIEW_MAX ? `${h.slice(0, HTML_VIEW_MAX)}\n\n…（源码过长，仅展示前 ${HTML_VIEW_MAX} 字符）` : h
})

/* 注入 iframe 的监听脚本：收 {type:'HL', groups:[{key,sel,color}], focus} → CSS/XPath 各查一遍，
   描 2px 色环 + 半透明底色，focus 非本组降透明；回传 {type:'HLC', counts}。
   注意：脚本字符串与前后注释内都不得出现 HTML 脚本结束标签序列——宿主按 HTML 扫 <script> 块，
   遇到即截断解析（本注释原含字面量导致整段 script 被腰斩、块注释不闭合）；经 textContent 注入则安全。 */
const INJECT_HL_SCRIPT = `(function () {
  'use strict';
  var painted = [];
  function isXPath(s) { return /^xpath:/i.test(s) || s.indexOf('//') === 0 || s.indexOf('(//') === 0 || s.indexOf('./') === 0; }
  function plainSel(s) { return /^xpath:/i.test(s) ? s.replace(/^xpath:/i, '') : s; }
  function hexRgba(h, a) {
    var m = /^#([0-9a-f]{6})$/i.exec(h);
    if (!m) return h;
    var n = parseInt(m[1], 16);
    return 'rgba(' + ((n >> 16) & 255) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',' + a + ')';
  }
  function findNodes(sel) {
    var out = [], i, n, s = plainSel(sel).trim();
    if (!s) return out;
    try {
      if (isXPath(sel)) {
        var snap = document.evaluate(s, document, null, XPathResult.ORDERED_NODE_SNAPSHOT_TYPE, null);
        for (i = 0; i < snap.snapshotLength; i++) { n = snap.snapshotItem(i); if (n && n.nodeType === 1) out.push(n); }
      } else {
        var list = document.querySelectorAll(s);
        for (i = 0; i < list.length; i++) out.push(list[i]);
      }
    } catch (e) { return out; }
    return out;
  }
  function clearPaint() {
    for (var i = 0; i < painted.length; i++) {
      var n = painted[i];
      n.style.outline = ''; n.style.outlineOffset = ''; n.style.backgroundColor = ''; n.style.opacity = '';
    }
    painted = [];
  }
  function paint(msg) {
    clearPaint();
    var groups = (msg && msg.groups) || [], focus = (msg && msg.focus) || '';
    for (var g = 0; g < groups.length; g++) {
      var key = groups[g].key, color = groups[g].color || '#d97706', dim = focus && focus !== key;
      var el = findNodes(groups[g].sel);
      for (var i = 0; i < el.length; i++) {
        var n = el[i];
        n.style.outline = dim ? '' : '2px solid ' + color;
        n.style.outlineOffset = dim ? '' : '1px';
        n.style.backgroundColor = dim ? '' : hexRgba(color, 0.13);
        n.style.opacity = dim ? '0.28' : '';
        painted.push(n);
      }
    }
  }
  window.addEventListener('message', function (ev) {
    if (ev.data && ev.data.type === 'HL') paint(ev.data);
  });
  function ready() { try { window.parent.postMessage({ type: 'PD_READY' }, '*'); } catch (e) {} }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', ready); else ready();
})();`

/* sanitize：剥页面脚本/内嵌/弹窗属性 + javascript: 链接，返回可序列化 DOM（保留页内样式/CSS 以忠实渲染） */
function sanitizeHtml(raw) {
  const doc = new DOMParser().parseFromString(raw, 'text/html')
  doc.querySelectorAll('script, iframe, frame, object, embed').forEach(n => n.remove())
  for (const el of doc.querySelectorAll('*')) {
    for (const attr of [...el.attributes]) {
      const name = attr.name.toLowerCase()
      if (name.startsWith('on')) el.removeAttribute(attr.name)
      else if (/^javascript:/i.test((attr.value || '').trim())) el.removeAttribute(attr.name)
    }
  }
  return doc
}

function buildSandboxDoc(html, url) {
  const doc = sanitizeHtml(html)
  const head = doc.head || doc.documentElement
  /* srcdoc 无真实地址 → 相对资源解析不到：缺 <base> 且 html_url 为 http(s) 时补一枚（先置首位） */
  if (!head.querySelector('base') && /^https?:\/\//i.test(url || '')) {
    const b = doc.createElement('base')
    b.setAttribute('href', url)
    head.insertBefore(b, head.firstChild)
  }
  const sc = doc.createElement('script')
  sc.textContent = INJECT_HL_SCRIPT
  head.appendChild(sc)
  return '<!DOCTYPE html>' + doc.documentElement.outerHTML
}

const htmlDoc = computed(() => {
  if (!(htmlSnapshot.value && isHtmlBody.value)) return ''
  // Jpage 派生文档优先：选择器作用在它上面，高亮必须与之一致
  if (jpage.value) return buildSandboxDoc(jpage.value.html, jpage.value.url || result.value.html_url)
  return buildSandboxDoc(result.value.html, result.value.html_url)
})

/* 子帧消息：只剩 PD_READY（iframe 载完 → 请求一次高亮）。
   子帧不再回传命中数 —— 徽标改吃服务端 selector_hits（本地计数会与运行时判据打架，见 selHits）。 */
function onStageMessage(ev) {
  const fw = iframeRef.value && iframeRef.value.contentWindow
  if (!fw || ev.source !== fw) return
  const d = ev.data
  if (d && typeof d === 'object' && d.type === 'PD_READY') sendHighlight()
}

function sendHighlight() {
  const fw = iframeRef.value && iframeRef.value.contentWindow
  if (!fw || !htmlStageReady.value) return
  fw.postMessage({
    type: 'HL',
    groups: RULE_GROUPS.filter(g => (draft[g.key] || '').trim()).map(g => ({ key: g.key, sel: (draft[g.key] || '').trim(), color: g.color })),
    focus: focusKey.value,
  }, '*')
}

/* 反链联动：规则输入 hover/focus → 只高亮本组（其余降透明），blur/leave 恢复全组 */
function focusRule(key) {
  if (!htmlStageReady.value) return
  focusKey.value = key
  sendHighlight()
}
function blurRule() {
  if (!htmlStageReady.value) return
  focusKey.value = ''
  sendHighlight()
}

/* 有生效值或有问题才出徽标 —— 没配置又没毛病的键不出，免噪声 */
function hitVisible(key) {
  const h = hitInfo(key)
  return !!(h && (h.selector || h.error))
}
/* 四态：命中（色环）· 0 命中（灰）· **无法核对**（红：语法错误 / 未抓到样本页 / 字段未跑）。
   「无法核对」必须与「0 命中」在视觉上分开 —— 前者是"选择器写错了"，后者是"页面里没有"，
   两者给用户的下一步动作完全相反。 */
function hitCls(key) {
  const h = hitInfo(key)
  if (!h) return ''
  if (typeof h.count !== 'number') return 'err'
  return h.count > 0 ? (key === 'selector' ? 'hot-sel' : 'hot-con') : 'zero'
}
function hitText(key) {
  const h = hitInfo(key)
  if (!h) return ''
  return typeof h.count === 'number' ? `${h.count} 命中` : '无法核对'
}
/* 措辞必须点明「**服务端**在**哪张样本页**上数的」——用户问的永远是"我的配置到底生效没有"。
   此前写「在实时页面命中 N 处」（本地 DOM 计数），会被读成"配置生效了"：2026-09-11 那次
   「我明明测试是可以的啊」就是这么来的 —— 草稿本地绿 ✓，正式 run 按站点规则抽 0。 */
function hitTitle(key) {
  const h = hitInfo(key)
  if (!h) return ''
  const page = h.page === 'detail' ? '详情页' : '列表页'
  const lines = typeof h.count === 'number'
    ? [`${h.label}在服务端本次抓到的${page}样本页上命中 ${h.count} 处。`]
    : [`${h.label}无法核对：${h.error || '未知原因'}。`]
  lines.push(`生效值：${h.selector || '（空）'}${h.source ? `（来自 ${h.source}）` : ''}`)
  if (h.url) lines.push(`样本页：${h.url}`)
  if (h.used) {
    lines.push(`注意：这里用的是**上面那个生效值**，不是你草稿里的「${h.draft}」`
      + (typeof h.draft_count === 'number' ? `；你的草稿在同一张样本页上命中 ${h.draft_count} 处` : ''))
  } else if (!h.selector) {
    lines.push('未配置选择器 → 走回退链（标题取 <title> → 首个 h1；正文整页兜底）')
  }
  if (h.count === 0) lines.push('0 命中：检查选择器是否匹配页面实际 DOM（JS 动态渲染未落地也会如此）')
  if (h.error && h.count !== null) lines.push('提示：标题 / 正文选择器作用在详情页上，不是在列表页')
  return lines.join('\n').replace(/\*\*/g, '')
}

/* 服务端本次实际生效的解析（engine._note_parse_used → routes payload.parse_used）。 */
const usedRows = computed(() => {
  const r = result.value
  return (r && Array.isArray(r.parse_used)) ? r.parse_used : []
})
/* 归属源（v0.54）：后端把「台账值并进 base parse」的逐键痕迹放在 `row.ledger.keys`。
   **只在同一行的键出处不一致时**才逐键展开 —— 全都来自站点解析默认时，行级标签已经说清楚了，
   再列一遍只是噪声（与「不改行为就不打扰」同口径）。 */
const ledgerTags = (row) => {
  const keys = (row && row.ledger && row.ledger.keys) || null
  if (!keys) return []
  const kinds = new Set(Object.values(keys))
  if (kinds.size < 2) return []
  return Object.entries(keys).map(([k, kind]) => ({
    key: PARSE_KEY_LABELS[k] || k,
    label: kind === 'override' ? '入口链接独立解析' : '解析默认',
  }))
}
/* 草稿里填了、但**服务端一次都没用上**的选择器键 —— 只在「当前结果与草稿仍对齐」时判定，
   避免拿旧结果误报（parseStale 见下方 parseKey 段）。这正是那次故障的形态：草稿 union 本地命中 ✓，
   服务端却按站点规则抽 0，两边都「有道理」而用户无从分辨。 */
const draftOverridden = computed(() => {
  if (parseStale.value) return []
  const out = []
  for (const k of ['content_selector', 'title_selector', 'selector']) {
    const mine = String(draft[k] || '').trim()
    if (!mine) continue
    const theirs = usedRows.value.map(r => String(r[k] || '').trim()).filter(Boolean)
    if (theirs.length && !theirs.includes(mine)) out.push(k)
  }
  return out
})

onMounted(() => window.addEventListener('message', onStageMessage))
onBeforeUnmount(() => window.removeEventListener('message', onStageMessage))

/* 自动重抓（防抖）：仅「抓取签名」变化（渲染方式/渲染等待 —— 会得到不同 HTML/页面字节）才自动重抓；
   只改解析选择器 → 纯本地验证：命中徽标/高亮基于当前快照的沙箱 iframe 即时计数，不重抓目标页
   （引擎「解析样例」不随选择器变，要看抽取内容需手动点「重新抓取」跑一次）。必填缺失时父 run
   在发请求前即返回，故自动触发零网络开销；running 中不叠加调度 */
const auto = ref(true)
let autoTimer = null
const appliedFetch = ref('')          // 当前显示结果所对应的抓取签名（渲染方式+渲染等待）
const appliedParse = ref('')          // 当前显示结果所对应的解析规则
const logBox = ref(null)
function fetchKey() {
  /* 抓取签名：决定「抓到的页面字节」是否可能变化。改它会使旧 HTML/结果过期 → 应重抓。
     （此前 mode/render_wait 不进失效键 → 切模式仍显示上次静态成功且不发新请求——调试误导根因） */
  return mode.value + '¦' + renderWait.value
}
function parseKey() {
  /* 解析规则：只影响如何从同一份快照里取数/命中 → 变时不重抓，靠本地 iframe 即时核命中 */
  return [draft.selector, draft.title_selector, draft.content_selector, draft.pagination,
          draft.data_path, draft.url_field, draft.link_url_regex, draft.link_url_template]
    .map(s => (s || '').trim()).join('¦') + '¦' + (draft.html_under_json ? '1' : '0')
}
const fetchStale = computed(() => !!(appliedFetch.value && appliedFetch.value !== fetchKey()))
const parseStale = computed(() => !!(appliedParse.value && appliedParse.value !== parseKey()))
const staleRules = computed(() => fetchStale.value || parseStale.value)
const staleText = computed(() => {
  if (fetchStale.value) return auto.value ? '待重抓' : '已过期'
  return '解析规则已改'
})
const staleTitle = computed(() => {
  if (fetchStale.value) return auto.value
    ? '渲染方式/渲染等待已改动（将得到不同页面），稍后自动重抓…'
    : '渲染方式/渲染等待已改动，结果已过期：点「重新抓取」更新'
  return '选择器等解析规则已改：命中徽标/高亮已基于当前快照本地即时更新（无需重抓）；引擎「解析样例」仍为上次抓取结果，点「重新抓取」重跑抽取验证'
})
/* 抓取签名变 → 灰灯 + auto 时防抖重抓（旧 HTML 已不代表当前配置） */
watch(fetchKey, () => {
  if (running.value) return  // 运行中不打断：结束后 finally 检测到签名变 → 自动补发对齐
  if (fetchStale.value) status.value = 'idle'  // 避免残留旧绿/旧红误导
  if (!auto.value || !fetchStale.value) return // 非自动或签名没实质变化（如切走又切回）→ 不调度
  clearTimeout(autoTimer)
  autoTimer = setTimeout(() => { if (!running.value) startRun() }, 1200)
})
/* 只改解析规则 → 灰灯但不重抓（B：本地 iframe 即时计数才是验证手段；引擎样例待手动） */
watch(parseKey, () => {
  if (running.value) return
  if (parseStale.value) status.value = 'idle'
})
/* P2 联动：规则改动即原地重绘高亮（同「改即即抓」直觉，不重抓先看当前快照）。
   徽标**不在这里刷新** —— 它反映的是服务端上次抓取时按生效值数的命中，草稿改动不影响它
   （草稿≠生效时另有 used/draft_count 在 tooltip 里说明）。 */
watch(() => [(draft.selector || '').trim(), (draft.content_selector || '').trim()], () => {
  if (!running.value && htmlStageReady.value) sendHighlight()
})
watch(logLines, () => {
  if (logBox.value) logBox.value.scrollTop = logBox.value.scrollHeight
}, { flush: 'post' })

async function startRun(forceFetch = false) {
  if (running.value) return
  running.value = true
  status.value = 'running'
  appliedFetch.value = fetchKey()   // 结果将与当前抓取签名 + 解析规则对齐
  appliedParse.value = parseKey()
  errText.value = ''
  try {
    /* forceFetch（手动点「重新抓取」/「开始抓取」）= 强制真抓：后端忽略 5min 快照读取、真打目标页。
       自动重抓（仅渲染方式/渲染等待变）与首次 onMounted 走默认 false → 命中快照仍复用。no_cache 不进缓存 key。 */
    const r = await props.run({ ...draft, mode: mode.value, render_wait: renderWait.value, no_cache: forceFetch })
    if (!r || !r.ready) {
      result.value = null
      if (r && r.missing && r.missing.length) {
        errText.value = `必填未填：${r.missing.join('、')}。请关闭面板，在表单红框处补齐后重试。`
      } else {
        errText.value = ((r && r.status === 429) ? '访问受限：' : '') + ((r && r.reason) || '预览未执行')
      }
      status.value = 'fail'
    } else {
      result.value = (r.data && r.data) || null
      status.value = (r.data && r.data.ok) ? 'done' : 'fail'
      if (!r.data || !r.data.ok) errText.value = (r.data && r.data.message) || '抓取失败（见右侧过程日志）'
      /* 抓取成功 + 回传 HTML + 有命中规则 + 用户没手动切过页签 → 自动落「可视化预览」：
         让静态匹配高亮在抓完这一下就可见（此前默认停 HTML 源码文本页，看不到任何描边）。 */
      if (r.data && r.data.ok && !tabManual.value && /^\s*</.test((r.data.html || '')) && anyRule.value) {
        viewTab.value = 'viz'
      }
    }
  } catch (e) {
    status.value = 'fail'
    errText.value = e.message || '抓取失败'
  } finally {
    running.value = false
    /* 运行期间签名/规则被改 → 结束后对齐：
       仅「抓取签名」漂移（渲染方式/渲染等待会换 HTML）才自动补发；
       只改了解析规则 → 灰灯不重抓（命中已本地即时算，引擎解析样例等手动「重新抓取」） */
    if (appliedFetch.value !== fetchKey()) {
      if (auto.value) {
        clearTimeout(autoTimer)
        autoTimer = setTimeout(() => { if (!running.value) startRun() }, 400)
      } else {
        status.value = 'idle'
      }
    } else if (appliedParse.value !== parseKey()) {
      status.value = 'idle'
    }
  }
}

function onClose() { emit('close') }

/* 打开即按当前配置自动跑一次（延续旧「试抓预览」点击即抓的直觉） */
onMounted(startRun)
</script>
