<template>
  <div class="ds-page ds-site-archive">
    <!-- 资产大盘指标行（纯前端真实数据，无伪造健康/归档）。
         层内卡片视图下会被收起 —— 但**只在收起真能多放一行时**（见 useGridPageSize 里的判据）：
         1440×900 / 1512×982 收了一样的张数，那就留着；1680×1050 / 1920×1080 / 1280×800 收起能多一行才收。 -->
    <div class="ds-metrics" v-if="!metricsHidden" aria-label="站点资产概览">
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">站点总数</div>
          <div class="ds-metric-val">{{ metrics.total }}</div>
          <div class="ds-metric-sub">台账站点</div>
        </div>
        <div class="ds-metric-badge total" v-html="app.icons.database"></div>
      </div>
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">已启用</div>
          <div class="ds-metric-val on">{{ metrics.enabled }}</div>
          <div class="ds-metric-sub">{{ pct(metrics.enabled) }} 占比</div>
        </div>
        <div class="ds-metric-badge on" v-html="app.icons.check"></div>
      </div>
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">已停用</div>
          <div class="ds-metric-val off">{{ metrics.disabled }}</div>
          <div class="ds-metric-sub">{{ pct(metrics.disabled) }} 占比</div>
        </div>
        <div class="ds-metric-badge off" v-html="app.icons.stop"></div>
      </div>
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">入口链接总数</div>
          <div class="ds-metric-val link">{{ metrics.urls }}</div>
          <div class="ds-metric-sub">候选抓取入口</div>
        </div>
        <div class="ds-metric-badge link" v-html="app.icons.link"></div>
      </div>
    </div>

    <!-- 工具栏两态（v0.80）：
         ① 常态 = 筛选 + 档位切换 + 导入/导出/词表/新建
         ② 批量态 = 勾选站点后**整行换成**批量操作（原先是一个 fixed 底部浮层，会把换页栏顶上去）
         两态**必须等高**——工具条在滚动容器内，变高不会触发分页重量，会顶出滚动条。
         高度靠 `filterTbH` 实测（只记筛选态的值），行内垫给批量态；首帧布局保持原样。
         详见 crawl.css 里 `.ds-toolbar.tb-batch` 那段注释。 -->
    <div ref="tbEl" class="ds-toolbar" :style="tbStyle"
         :class="{ 'tb-batch': !!sel.length, 'is-busy': !!sel.length && dsStore.loading }">
      <template v-if="!sel.length">
        <input class="search-input" v-model="q" placeholder="搜索名称 / 主域名 / 主题词…" />
        <select class="mini-select" v-model="cat" title="按业务分类筛选（层级分类按第一段归并）">
          <option value="">全部分类</option>
          <option v-for="c in catTops" :key="c" :value="c">{{ c }}</option>
        </select>
        <select class="mini-select" v-model="st" title="按启用状态筛选">
          <option value="">全部状态</option>
          <option value="1">已启用</option>
          <option value="0">已停用</option>
        </select>
        <div class="spacer"></div>
        <!-- 档位切换只在**进了文件夹之后**出现：根级就只有文件夹这一种看法，没有可切的东西 -->
        <div v-if="openFolder" class="ds-view-toggle" role="group" aria-label="层内视图切换">
          <button type="button" :class="{ active: innerView === 'card' }" @click="innerView = 'card'">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>
            卡片
          </button>
          <button type="button" :class="{ active: innerView === 'table' }" @click="innerView = 'table'">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>
            表格
          </button>
        </div>
        <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" @click="$emit('import')">
          <span v-html="app.icons.importFile"></span> 批量导入
        </button>
        <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" :disabled="exportBusy"
                title="导出站点台账为 CSV（盘点/归档/交接；凭据键 proxy 不导出）；勾上左边「含入口链接」则连全部站点的入口链接一起，改出 zip"
                @click="doExport">
          <span v-if="exportBusy" class="spinner"></span><span v-else v-html="app.icons.exportFile"></span> 批量导出
        </button>
        <label v-if="dsStore.canWrite" class="ds-chk"
               title="导出为 zip：站点表（与平时那份逐字节相同）+ 入口链接表（全部站点，每链接一行）+ 说明文件。不勾则仍是单个 CSV/XLSX">
          <input type="checkbox" v-model="withUrls"> 含入口链接
        </label>
        <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" title="维护「栏目类型」建议词表（打标 datalist 与跨站装配共用；改名会同步已打标入口链接）"
                @click="ui.open('coltypes')">
          <span v-html="app.icons.settings"></span> 栏目词表
        </button>
        <!-- 带出当前所在文件夹（根级为空串）→ 弹窗把业务分类预填成该文件夹名；
             根级留空不预填，逼用户自己选一个而不是闭眼吃默认的「其他」 -->
        <button v-if="dsStore.canWrite" class="btn btn-primary btn-sm" @click="$emit('new', openFolder)">
          <span v-html="app.icons.plus"></span> 新建站点
        </button>
      </template>

      <template v-else>
        <span class="tb-batch-hint">已选 <strong class="mono-num">{{ sel.length }}</strong> 个站点</span>
        <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(true)"><span v-if="batchBusy" class="spinner"></span>批量启用</button>
        <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(false)"><span v-if="batchBusy" class="spinner"></span>批量停用</button>
        <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" :disabled="exportBusy" @click="exportSelected"><span v-if="exportBusy" class="spinner"></span>导出所选</button>
        <label v-if="dsStore.canWrite" class="ds-chk"
               title="同上：勾上则导出所选这几个站点的 zip（站点表 + 这些站点的入口链接表）">
          <input type="checkbox" v-model="withUrls"> 含入口链接
        </label>
        <button v-if="dsStore.canWrite" class="btn btn-danger btn-sm" :class="{ 'arm-on': armed === 'batch' }" :disabled="batchBusy" @click="batchRemove"><span v-if="batchBusy" class="spinner"></span><span v-if="armed === 'batch'" class="arm-txt">确认删除</span><template v-else>批量删除</template></button>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-sm" @click="sel = []">取消选择</button>
      </template>
    </div>

    <!-- ── 根级：只有文件夹 ── 一墙文件夹卡，整张卡就是入口（不再是手风琴）。
         搜索/筛选在这里的作用是筛文件夹（命中 0 个站点的文件夹直接不出现），
         而不是把站点摊平 —— 根级既然只有文件夹，就不该有别的形态漏出来。 -->
    <div v-if="!openFolder" class="ds-card-view ds-folders">
      <template v-if="filtered.length">
        <div v-for="g in folderGroups" :key="g.key" class="ds-section">
          <div class="ds-folder" role="button" tabindex="0" :aria-label="`进入文件夹 ${g.key}`"
               :data-tone="categoryTone(g.key)"
               :draggable="canDragFolders" :class="{ 'is-dragging': dragKey === g.key, 'is-dragover': dragOverKey === g.key }"
               :title="folderDragHint"
               @click="onFolderClick(g.key)" @keyup.enter="enterFolder(g.key)"
               @dragstart="onFolderDragStart($event, g.key)" @dragover="onFolderDragOver($event, g.key)"
               @dragleave="onFolderDragLeave($event, g.key)" @drop="onFolderDrop($event, g.key)" @dragend="onFolderDragEnd">
            <div class="ds-folder-head">
              <span class="ds-folder-ico" aria-hidden="true">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>
                </svg>
              </span>
              <!-- 改名（v0.62）：`.ds-folder` 整张卡都是 role=button，输入框/铅笔必须把
                   click 与 enter 的**冒泡**都截住，否则按次 Enter 就顺手进层了 -->
              <template v-if="isRenaming(g.key)">
                <input class="ds-rename-input" :class="{ bad: !!renaming.err }" v-model="renaming.value"
                       :disabled="renameBusy" spellcheck="false" :aria-label="`重命名文件夹 ${g.key}`"
                       draggable="false"
                       @click.stop @keydown.stop @keyup.stop
                       @keydown.enter.prevent="commitRename" @keydown.esc.prevent="cancelRename" @blur="onRenameBlur" />
                <span v-if="renaming.err" class="ds-rename-err">{{ renaming.err }}</span>
                <span v-else class="ds-rename-hint">{{ renamePlan && renamePlan.merge ? '同名·将合并' : `将改写 ${renamePlan ? renamePlan.count : 0} 个站点` }}</span>
              </template>
              <template v-else>
                <span class="ds-folder-name">{{ g.key }}</span>
                <button v-if="dsStore.canWrite" type="button" class="ds-folder-edit" title="重命名文件夹" aria-label="重命名文件夹"
                        draggable="false"
                        @click.stop="startRename(g.key)" @keydown.stop @keyup.stop>
                  <span v-html="app.icons.edit"></span>
                </button>
                <span class="ds-folder-count">{{ g.count }} 个站点</span>
                <span class="ds-folder-go" aria-hidden="true" v-html="app.icons.chevronDown"></span>
              </template>
            </div>
            <!-- 预览：文件夹卡光有一行标题会细成一根条，露几个站名才像卡 -->
            <div class="ds-folder-peek">
              <span v-for="n in g.preview" :key="n" class="ds-peek-chip" :title="n">{{ n }}</span>
              <span v-if="g.count > g.preview.length" class="ds-peek-more">+{{ g.count - g.preview.length }}</span>
            </div>
            <!-- 折叠态小结带：站名 chip 之外再给几个合计（与站点卡的 .sc-props 同款分段带）。
                 「二级分组」**只在真有分层时才出现** —— 一级-二级（v0.62）是可选项，
                 生产库目前 13 站全是平的，无条件渲染会每张卡印一个「0」（纯噪音）。
                 带子是 flex，少一格自动铺满，卡高不变。 -->
            <div class="ds-folder-stats">
              <div class="ds-folder-stat">
                <span class="ds-fs-val mono-num">{{ g.urls }}</span>
                <span class="ds-fs-lbl">入口链接</span>
              </div>
              <div class="ds-folder-stat">
                <span class="ds-fs-val mono-num">{{ g.sources }}</span>
                <span class="ds-fs-lbl">关联源</span>
              </div>
              <div class="ds-folder-stat" v-if="g.subCount">
                <span class="ds-fs-val mono-num">{{ g.subCount }}</span>
                <span class="ds-fs-lbl">二级分组</span>
              </div>
            </div>
            <div class="ds-folder-foot">
              <span class="ds-folder-time" v-if="g.latest">最近更新 {{ fmtDay(g.latest) }}</span>
              <span class="ds-folder-more" aria-hidden="true">进入文件夹</span>
            </div>
          </div>
        </div>
      </template>

      <!-- 空态 -->
      <div v-else class="empty-state ds-empty">
        <template v-if="dsStore.dataSources.length">
          <div class="icon" v-html="app.icons.filter"></div>
          <h3>没有匹配的站点</h3>
          <p>调整上方筛选或搜索关键词试试。</p>
        </template>
        <template v-else>
          <div class="icon" v-html="app.icons.database"></div>
          <h3>还没有站点台账</h3>
          <p class="start-example">这样开始：</p>
          <ol class="start-steps">
            <li>点击工具栏「新建站点」，填名称与主域名（如 <code>example.gov.cn</code>）</li>
            <li>保存后「入口链接」页可批量导入候选 URL</li>
            <li>新建采集源时选择「归属站点」即自动约束种子域名</li>
          </ol>
        </template>
      </div>
    </div>

    <!-- ── 层内：某个文件夹的站点，可切卡片 / 表格 ── -->
    <div v-else>
      <!-- 面包屑 + 返回（等价于 Esc / Backspace）。放在 `v-if="filtered.length"` **之外**
           —— 层内被搜空时也要能退出来，否则只剩 Esc 一条路 -->
      <div class="ds-crumb">
        <button type="button" class="ds-back" title="返回文件夹列表（Esc / Backspace）" @click="exitFolder">
          <span class="ds-back-ico" v-html="app.icons.chevronDown"></span>返回
        </button>
        <span class="ds-crumb-sep">/</span>
        <!-- 层内改一级名：与根级文件夹卡同一个目标，只是入口在面包屑上 -->
        <template v-if="isRenaming(openFolder)">
          <input class="ds-rename-input" :class="{ bad: !!renaming.err }" v-model="renaming.value"
                 :disabled="renameBusy" spellcheck="false" :aria-label="`重命名文件夹 ${openFolder}`"
                 @click.stop @keydown.stop @keyup.stop
                 @keydown.enter.prevent="commitRename" @keydown.esc.prevent="cancelRename" @blur="onRenameBlur" />
          <span v-if="renaming.err" class="ds-rename-err">{{ renaming.err }}</span>
          <span v-else class="ds-rename-hint">{{ renamePlan && renamePlan.merge ? '同名·将合并' : `将改写 ${renamePlan ? renamePlan.count : 0} 个站点` }}</span>
        </template>
        <template v-else>
          <span class="ds-crumb-name">{{ openFolder }}</span>
          <button v-if="dsStore.canWrite" type="button" class="ds-folder-edit" title="重命名文件夹" aria-label="重命名文件夹"
                  @click.stop="startRename(openFolder)" @keydown.stop @keyup.stop>
            <span v-html="app.icons.edit"></span>
          </button>
        </template>
        <span class="ds-crumb-count">{{ filtered.length }} 个站点</span>
      </div>

      <div v-show="innerView === 'card'" class="ds-card-view">
      <!-- openGroup 理论上必在（filtered 已按 openFolder 收窄），仍显式判空：模板里对 undefined
           取属性不报错、取 `.length`/迭代会直接白屏，这个亏前面吃过一次 -->
      <template v-if="openGroup && openGroup.subs.length">
        <!-- 层内站点卡分页（v0.75）：遍历的是 pagedSubs（已切好页的分组），不是 openGroup.subs。
             分组标题与自己的卡永远同页 —— 分页单位就是分组。 -->
        <div v-for="(sg, si) in pagedSubs" :key="sg.key" class="ds-section">
            <!-- has-pager：有换页栏的分组改成纵向 flex，换页栏 `margin-top:auto` 兜底。
                 minHeight：**只给最后一个分组**垫到一屏高 —— sticky 只能往回拉、不能往下推，
                 内容比一屏短时换页栏会浮在卡片正下方；垫高后它自己落到容器底部。
                 垫高只改分组的高度、不改它的顶边，所以 fillH 量出来是稳的。 -->
            <div class="ds-subgroup" :class="{ 'has-pager': sg.pages > 1 }" :style="fillStyleFor(sg, si)">
              <!-- 二级分组标题：分类写成「政务-政务公开」时，第一段是文件夹、其余是这里的分组名 -->
              <div v-if="sg.key" class="ds-subgroup-title">
                <!-- 二级改名：输入框里只填第二段，一级前缀由入口带上（后端按「一级-二级」精确匹配） -->
                <template v-if="isRenaming(openFolder, sg.key)">
                  <input class="ds-rename-input" :class="{ bad: !!renaming.err }" v-model="renaming.value"
                         :disabled="renameBusy" spellcheck="false" :aria-label="`重命名分组 ${sg.key}`"
                         @click.stop @keydown.stop @keyup.stop
                         @keydown.enter.prevent="commitRename" @keydown.esc.prevent="cancelRename" @blur="onRenameBlur" />
                  <span v-if="renaming.err" class="ds-rename-err">{{ renaming.err }}</span>
                  <span v-else class="ds-rename-hint">{{ renamePlan && renamePlan.merge ? '同名·将合并' : `将改写 ${renamePlan ? renamePlan.count : 0} 个站点` }}</span>
                </template>
                <template v-else>
                  <span>{{ sg.key }}</span>
                  <button v-if="dsStore.canWrite" type="button" class="ds-folder-edit" title="重命名分组" aria-label="重命名分组"
                          @click.stop="startRename(openFolder, sg.key)" @keydown.stop @keyup.stop>
                    <span v-html="app.icons.edit"></span>
                  </button>
                </template>
                <span class="ds-subgroup-count">{{ sg.total }}</span>
              </div>
              <!-- gridAutoRows：行高由可用高反推（useGridPageSize 里的 gridPlan），让这一页正好
                   铺满、底部不留死缝。minmax(…, auto) 保证卡内内容撑不下时行自己长高，不会被压扁。 -->
              <div class="ds-card-grid" :style="rowH ? { gridAutoRows: `minmax(${rowH}px, auto)` } : null">
                <!-- 层内站点拖动（v0.68）：跨二级分组不接（dragover 不 preventDefault → 浏览器画禁止光标）。
                     卡片里的按钮/开关不必逐个 draggable="false" —— 它们都 @click.stop 且拖动是
                     从「按住卡片空白或标题」发起的，误拖的代价只是排序没动。 -->
                <div v-for="d in sg.sites" :key="d.id" class="site-card"
                     :class="{ selected: sel.includes(d.id), 'is-dragging': dragSite === d.id, 'is-dragover': dragOverSite === d.id }"
                     :data-tone="catTone(d)" :draggable="canDragSites" :title="siteDragHint"
                     role="button" tabindex="0" :aria-label="d.name" @click="onSiteClick(d.id)" @keyup.enter="ui.openDsDetail(d.id)"
                     @dragstart="onSiteDragStart($event, d.id)" @dragover="onSiteDragOver($event, d.id)"
                     @dragleave="onSiteDragLeave($event, d.id)" @drop="onSiteDrop($event, d.id)" @dragend="onSiteDragEnd">
                  <span class="sc-checkbox" :class="{ checked: sel.includes(d.id) }" role="checkbox" :aria-checked="sel.includes(d.id)"
                        :tabindex="0" @click.stop="toggleSel(d)" @keyup.enter.stop="toggleSel(d)">
                    <span v-html="app.icons.check"></span>
                  </span>
                  <div class="sc-header">
                    <div class="sc-title-group">
                      <div class="sc-title" :title="d.name">{{ d.name }}</div>
                      <div class="sc-domain">{{ d.domain }}</div>
                    </div>
                    <div class="sc-actions">
                      <button v-if="dsStore.canWrite" class="icon-btn" title="编辑" aria-label="编辑" @click.stop="ui.open('datasource', { editing: d })"><span v-html="app.icons.edit"></span></button>
                      <button class="icon-btn" title="入口链接" aria-label="入口链接" @click.stop="ui.openDsDetail(d.id, 'urls')"><span v-html="app.icons.link"></span></button>
                      <button v-if="dsStore.canWrite" class="icon-btn hover-red" :class="{ 'arm-on': armed === d.id }" :title="armed === d.id ? '再次点击确认删除' : '删除'" aria-label="删除" @click.stop="remove(d)"><span v-if="armed === d.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash"></span></button>
                    </div>
                  </div>
                  <!-- 反爬暂停告警条（v0.87）：站点被风控拦停时**卡片上直接报警**。此前只有
                       点进详情抽屉才看得到，站点在列表里「看起来一切正常」—— 这是唯一的事故信号，
                       所以放在标题正下方（第一眼位置），而不是混进底部状态行。
                       走 --c-danger 与「备注提示条」的 warning 水洗拉开层级：备注是提示，这条是事故。
                       正常站点 0/35 命中 ⇒ 绝大多数卡片根本不会多出这一段。 -->
                  <div v-if="sitePause(d)" class="sc-alert" :title="sitePauseLine(d)">
                    <span class="sc-alert-ico" aria-hidden="true">⛔</span>
                    <span class="sc-alert-tx"><b>反爬暂停中</b><span>{{ sitePauseLine(d) }}</span></span>
                  </div>
                  <!-- ══ 站点卡纵向分层（v0.87）：标题 → 标签/开关 → 资源数量 → 备注提示 → 抓取状态。
                       一层只承载一类信息，靠**垂直留白**分区、不用分割线。
                       原先的 `.sc-body` 两栏（左标签右计数）已拆掉：计数与标签挤同一行是最大的
                       阅读干扰源，现在它单独成行、靠右。`.sc-tagcol` 随之消失 —— 卡本身是 flex
                       column，两个 .sc-tags 直接挂上就是上下两行，不再需要包裹层。 ══ -->
                  <div class="sc-tags">
                    <span class="tag">{{ d.category || '其他' }}</span>
                    <!-- 启用 = 卡片直拨玻璃开关；无写权限角色保留只读 pill -->
                    <label v-if="dsStore.canWrite" class="toggle mini" :title="d.enabled ? '停用该站点' : '启用该站点'" @click.stop>
                      <input type="checkbox" :checked="d.enabled" :aria-label="d.enabled ? '停用该站点' : '启用该站点'" @change="dsStore.toggleDataSource(d)" />
                      <span class="slider"></span>
                    </label>
                    <span v-else class="tag pill-ds" :class="d.enabled ? 'on' : 'off'">{{ d.enabled ? '已启用' : '已停用' }}</span>
                    <!-- 访问风控「非默认」摘要（v0.87）：只在偏离默认时出现（渲染 2/35、
                         旧 TLS 0/35、不限速若干）。中性描边，与左侧有色的业务 chip 拉开 ——
                         这几枚是**系统标记**，不是业务属性。 -->
                    <span v-for="f in siteAccessFlags(d)" :key="f.k" class="tag sc-risk" :title="f.tip">{{ f.t }}</span>
                  </div>
                  <div v-if="d.tags && d.tags.length" class="sc-tags sc-tags-sub">
                    <span v-for="t in d.tags" :key="t" class="tag ds-tag">{{ t }}</span>
                  </div>
                  <!-- 栏目类型（v0.87）：本站入口链接打过的栏目标签（urls[].col_type），
                       从后端**已下发**的 urls 数组派生、零新请求。生产 60/64 条有值 ——
                       这是目前最能「显厚度」的一项。
                       与上一行「主题词」同形，所以加一个极小行首标区分两排 chip；
                       若都不加标，两排一模一样的蓝胶囊会读成一坨标签。 -->
                  <div class="sc-tags sc-tags-sub sc-cols">
                    <span class="sc-tags-lbl">栏目</span>
                    <template v-if="siteColTypes(d).length">
                      <span v-for="c in siteColTypes(d)" :key="c" class="tag ds-tag">{{ c }}</span>
                      <span v-if="siteColTypesMore(d)" class="tag ds-tag sc-tag-more" :title="`另有 ${siteColTypesMore(d)} 个栏目类型未展示`">+{{ siteColTypesMore(d) }}</span>
                    </template>
                    <!-- 无栏目类型时**也占一行**（2026-09-16 用户：「栏目区域固定高度」）：
                         生产 28/35 有栏目，剩下 7 个如果整行不渲染，段数就少一段、底部那段
                         富余会明显比别的卡大 —— 卡片等高但内部节奏不一致。占个「—」最省事。 -->
                    <span v-else class="sc-cols-none" title="该站点还没有入口链接，或链接都未打栏目类型">—</span>
                  </div>
                  <!-- 站点资产：单独一行、靠右。入口链接/关联源总数走后端派生计数；
                       后面的「待审批 / 已停用」细分来自已载入的源列表（取不到就只显示总数）。 -->
                  <div class="sc-counts" :title="`入口链接 ${d.url_count} 个 · 关联采集源 ${d.linked_source_count} 个`">
                    <span class="sc-count"><b>{{ d.url_count }}</b>入口链接</span>
                    <span class="sc-count"><b>{{ d.linked_source_count }}</b>关联源</span>
                    <span v-if="siteSourceState(d)?.pending" class="sc-count sc-count-warn"
                          :title="`${siteSourceState(d).pending} 个关联采集源卡在待审批`"><b>{{ siteSourceState(d).pending }}</b>待审批</span>
                    <span v-if="siteSourceState(d)?.off" class="sc-count"
                          :title="`${siteSourceState(d).off} 个关联采集源已停用`"><b>{{ siteSourceState(d).off }}</b>已停用</span>
                  </div>
                  <!-- 备注区（v0.87）：站点上「遇到过什么 / 解决了什么」，取值口是 siteIntro()
                       （简介优先，为空回落站点备注）。做成带底色 + ⚠ 的独立提示条，不裸文字混在
                       业务信息里。
                       **盒高恒定 2 行，超出内部滚动**（2026-09-16 用户定稿）—— 不是截断出省略号：
                       截断虽然高度也恒定，但内容被吃掉了；滚动既不撑高卡片又不丢字。
                       **无条件渲染**（2026-09-15 用户定稿）：空值走 siteIntroPlaceholder() 占位。
                       空值也占位 ⇒ 每张卡段数一致、space-between 分出的段距一致（全卡样式统一），
                       卡高也不再随「填没填备注」变化 —— 编辑备注只换字不改高，
                       分页实例的 deps 不含数据，不重量才是对的（见 crawl.css 该段与 useGridPageSize）。
                       title 用 `|| null` 而非空串：占位文案不该有「悬停看我一眼」的空气泡。

                       **占位与真备注只差在观感，不差在几何**（2026-09-15 用户：「原来属于空白的
                       就不要加警告 ⚠ 了，这样也方便查看」）：图标 ⚠→✎、底色橙→中性灰、文字提弱，
                       而 padding / 圆角 / 2 行定高 / 图标槽宽**逐字相同** —— 高度与段距仍完全统一，
                       一眼扫过去能直接看出哪几张卡是真有备注的。 -->
                  <div class="sc-desc" :class="{ 'is-empty': !siteIntro(d) }">
                    <span class="sc-desc-ico" aria-hidden="true">{{ siteIntro(d) ? '⚠' : '✎' }}</span>
                    <span class="sc-desc-tx" :title="siteIntro(d) || null">{{ siteIntro(d) || siteIntroPlaceholder(d) }}</span>
                  </div>
                  <div class="sc-footer">
                    <div class="sc-metric">
                      <div class="sc-metric-lbl">最近抓取</div>
                      <!-- 只留状态标签（2026-09-15 用户：「这是啥时间啊，去掉吧」）—— 那个时间
                           没有自己的标签、和右边「最近更新」摆在同一基线上，读起来分不清谁是谁。
                           时间**没丢**，移进了标签的 title（lastRunTip）。
                           ⚠ `.sc-lastrow` 这层包裹不能删：`.sc-metric` 是 column + align-items:stretch，
                           去掉后 inline-flex 的 chip 会被拉成整行宽的药丸条。
                           （别把这层当成站点卡专有 —— 采集源卡也用它，那边放的是实时运行时长。） -->
                      <div class="sc-lastrow">
                        <span class="sc-run-tag" :class="runState(d).k" :title="lastRunTip(d)">{{ runState(d).label }}</span>
                      </div>
                    </div>
                    <div class="sc-metric sc-metric-right">
                      <div class="sc-metric-lbl">最近更新</div>
                      <div class="sc-last-time">{{ fmt(d.updated_at) }}</div>
                    </div>
                  </div>
                </div>
              </div>

              <!-- 层内站点卡换页栏（v0.75）：只在「这一组装不下」时出现（装得下时它只是噪音）。
                   放在 .ds-subgroup 内、网格之后 —— 分页单位是分组，换页栏也就该跟着分组走。
                   `position:sticky` 吸在滚动容器底部（见 crawl.css .rv-data-sources .ds-pager）：
                   pageSize 是按「一屏正好放下」算的，但站点卡里标签行数不同会让卡高浮动 ~30px，
                   万一算漏一行，换页栏也不会被顶到屏幕外 —— 翻页不用先滚一下。 -->
              <div v-if="sg.pages > 1" class="pagination ds-pager">
                <span class="tp-total">共 {{ sg.total }} 个站点</span>
                <button class="tp-btn" :disabled="sg.page <= 1" @click="gotoPage(sg.key, sg.page - 1)">◀ 上一页</button>
                <span class="tp-pill">第 {{ sg.page }} 页</span>
                <span class="tp-gap">/ 共 {{ sg.pages }} 页</span>
                <button class="tp-btn" :disabled="sg.page >= sg.pages" @click="gotoPage(sg.key, sg.page + 1)">下一页 ▶</button>
                <span class="tp-goto">跳至</span>
                <input v-model.number="jumpPage" class="tp-input" @keyup.enter="gotoPage(sg.key, jumpPage)"
                       @keyup.esc="jumpPage = null" :placeholder="String(sg.page)" :aria-label="'跳到指定页'">
                <span class="tp-gap">页</span>
              </div>
            </div>
        </div>
      </template>

      <!-- 空态 -->
      <div v-else class="empty-state ds-empty">
        <template v-if="dsStore.dataSources.length">
          <div class="icon" v-html="app.icons.filter"></div>
          <h3>没有匹配的站点</h3>
          <p>调整上方筛选或搜索关键词试试。</p>
        </template>
        <template v-else>
          <div class="icon" v-html="app.icons.database"></div>
          <h3>还没有站点台账</h3>
          <p class="start-example">这样开始：</p>
          <ol class="start-steps">
            <li>点击工具栏「新建站点」，填名称与主域名（如 <code>example.gov.cn</code>）</li>
            <li>保存后「入口链接」页可批量导入候选 URL</li>
            <li>新建采集源时选择「归属站点」即自动约束种子域名</li>
          </ol>
        </template>
      </div>
    </div>

      <!-- 层内表格（v0.76b 起也分页）。分页单位是整张表不是二级分组 —— 表格是 flat 的，
           没有组标题、顺序就是 openSites 原序，没有「组」可切。
           `.ds-subgroup`/`has-pager`/minHeight 与卡片视图同一套机制：sticky 只能往回拉、
           不能往下推，内容比一屏短时换页栏会浮在屏幕中间，靠垫高分组把它顶到底部。 -->
      <div v-show="innerView === 'table'" class="ds-table-view">
      <div class="ds-subgroup" :class="{ 'has-pager': pagedRows.pages > 1 }"
           :style="pagedRows.pages > 1 && tableFillH ? { minHeight: `${tableFillH}px` } : null">
      <div class="card">
        <div class="table-wrap">
          <!-- 行高由 useGridPageSize 按**实测行区 ÷ 整页行数**算出（`--ds-row-h`），让铺满的页
               表格底边正好顶到换页栏正上方。分母是整页行数（恒 10）而不是这一页实际几行 ——
               用后者两页行高就不一样了。末页行数不足时表格就短一截，底部留白。
               只在多页时写：单页没有换页栏要贴，保持内容高。
               见 crawl.css 与 useGridPageSize.fillRowH。 -->
          <table class="src-table"
                 :style="pagedRows.pages > 1 && tableRowH ? { '--ds-row-h': tableRowH + 'px' } : null">
            <thead>
              <tr>
                <th style="width:34px"><input type="checkbox" :checked="allChecked" @change="toggleAll" /></th>
                <th>站点</th>
                <th>主域名</th>
                <th>简介</th>
                <th>业务分类</th>
                <th>主题词</th>
                <th>入口链接</th>
                <th>关联采集源</th>
                <th>启用</th>
                <th>最近抓取</th>
                <th>创建时间</th>
                <th style="width:140px">操作</th>
              </tr>
            </thead>
            <tbody>
              <!-- 顺序读 `openSites` 而不是 `filtered`：两条理由 ——
                   ① 拖动落位要按**屏幕上这一份**算，两边顺序必须是同一个东西；
                   ② `filtered` 是接口原序、会把二级分组打散，与卡片视图的分段顺序对不上。
                   层内按定义就是收窄过的（openFolder 已过滤），集合与 filtered 完全相同。 -->
              <tr v-for="d in pagedRows.items" :key="d.id" class="row-click"
                  :class="{ 'is-dragging': dragSite === d.id, 'is-dragover': dragOverSite === d.id }"
                  :draggable="canDragSites" :title="siteDragHint" @click="onSiteClick(d.id)"
                  @dragstart="onSiteDragStart($event, d.id)" @dragover="onSiteDragOver($event, d.id)"
                  @dragleave="onSiteDragLeave($event, d.id)" @drop="onSiteDrop($event, d.id)" @dragend="onSiteDragEnd">
                <td @click.stop><input type="checkbox" :value="d.id" v-model="sel" /></td>
                <td>
                  <div class="src-name">
                    <span class="nm ds-name" :title="d.name">{{ d.name }}</span>
                  </div>
                </td>
                <td class="muted dom" :title="d.domain">{{ d.domain }}</td>
                <!-- 简介/备注（v0.87）：**独立一列**，与卡片同一个字段、同一个取值口 siteIntro()。
                     🔴 必须单行：表格行高由 --ds-row-h 钉死，这一格的自然高一超过它，整行就被撑高、
                     页容量掉到 10 以下（「十条一页」就没了），表格还会溢出 .table-wrap 把换页栏顶走。 -->
                <td class="intro-cell">
                  <span v-if="siteIntro(d)" class="ds-intro" :title="siteIntro(d)">{{ siteIntro(d) }}</span>
                  <span v-else class="muted">—</span>
                </td>
                <td><span class="tag">{{ d.category || '其他' }}</span></td>
                <td>
                  <div v-if="d.tags && d.tags.length" class="ds-tags">
                    <span v-for="t in d.tags" :key="t" class="tag ds-tag">{{ t }}</span>
                  </div>
                  <span v-else class="muted">—</span>
                </td>
                <td class="mono-num">
                  <a class="ds-count-link" :title="'查看入口链接'" @click.stop="ui.openDsDetail(d.id, 'urls')">{{ d.url_count }}</a>
                </td>
                <td class="mono-num">
                  <a class="ds-count-link" :title="'查看关联采集源'" @click.stop="ui.openDsDetail(d.id, 'sources')">{{ d.linked_source_count }}</a>
                </td>
                <td @click.stop>
                  <label v-if="dsStore.canWrite" class="toggle mini" :title="d.enabled ? '停用该站点' : '启用该站点'">
                    <input type="checkbox" :checked="d.enabled" :aria-label="d.enabled ? '停用该站点' : '启用该站点'" @change="dsStore.toggleDataSource(d)" />
                    <span class="slider"></span>
                  </label>
                  <span v-else class="tag pill-ds" :class="d.enabled ? 'on' : 'off'">{{ d.enabled ? '已启用' : '已停用' }}</span>
                </td>
                <td class="muted run-cell" :class="runTone(d)" :title="lastRunTip(d)">{{ lastRunText(d) }}</td>
                <td class="muted">{{ fmt(d.created_at) }}</td>
                <td @click.stop>
                  <div class="btn-group">
                    <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" title="编辑" aria-label="编辑" @click="ui.open('datasource', { editing: d })"><span v-html="app.icons.edit"></span></button>
                    <button class="btn btn-ghost btn-sm" title="入口链接" aria-label="入口链接" @click="ui.openDsDetail(d.id, 'urls')"><span v-html="app.icons.link"></span></button>
                    <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm hover-red" :class="{ 'arm-on': armed === d.id }" :title="armed === d.id ? '再次点击确认删除' : '删除'" aria-label="删除" @click="remove(d)"><span v-if="armed === d.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash"></span></button>
                  </div>
                </td>
              </tr>
              <tr v-if="!openSites.length">
                <td colspan="12" class="empty-state empty-cell">
                  <template v-if="dsStore.dataSources.length">
                    <div class="icon" v-html="app.icons.filter"></div>
                    <h3>没有匹配的站点</h3>
                    <p>调整上方筛选或搜索关键词试试。</p>
                  </template>
                  <template v-else>
                    <div class="icon" v-html="app.icons.database"></div>
                    <h3>还没有站点台账</h3>
                    <p class="start-example">这样开始：</p>
                    <ol class="start-steps">
                      <li>点击工具栏「新建站点」，填名称与主域名（如 <code>example.gov.cn</code>）</li>
                      <li>保存后「入口链接」页可批量导入候选 URL</li>
                      <li>新建采集源时选择「归属站点」即自动约束种子域名</li>
                    </ol>
                  </template>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
        <!-- 换页栏与卡片视图同一套（.ds-pager 的吸底 + 玻璃底在 crawl.css 里共用）。
             `margin-top:auto` 由 .ds-subgroup.has-pager 给：分组被垫高一屏时它落到底部，
             没被垫时归零、间距由 .has-pager > .card 的 12px 兜住。 -->
        <div v-if="pagedRows.pages > 1" class="pagination ds-pager">
          <span class="tp-total">共 {{ openSites.length }} 个站点</span>
          <button class="tp-btn" :disabled="pagedRows.page <= 1" @click="tablePage = pagedRows.page - 1">◀ 上一页</button>
          <span class="tp-pill">第 {{ pagedRows.page }} 页</span>
          <span class="tp-gap">/ 共 {{ pagedRows.pages }} 页</span>
          <button class="tp-btn" :disabled="pagedRows.page >= pagedRows.pages" @click="tablePage = pagedRows.page + 1">下一页 ▶</button>
          <span class="tp-goto">跳至</span>
          <input v-model.number="jumpPage" class="tp-input" @keyup.enter="gotoTablePage(jumpPage)"
                 @keyup.esc="jumpPage = null" :placeholder="String(pagedRows.page)" :aria-label="'跳到指定页'">
          <span class="tp-gap">页</span>
        </div>
      </div>
      </div>
    </div>

  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onUnmounted, nextTick } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useDataSourceStore } from '../stores/dataSources.js'
import { useSourceStore } from '../stores/sources.js'
import { useUiStore } from '../stores/ui.js'
import { useConfirmStore } from '../stores/confirm.js'
import { useArmConfirm } from '../utils/arm.js'
import { categoryTone } from '../utils/tone.js'
import { useGridPageSize, slicePage, TARGET_PAGE_SIZE } from '../utils/useGridPageSize.js'
import { byUpdatedDesc, latestOf, updatedKey } from '../utils/recentFirst.js'

defineEmits(['new', 'import'])
const app = useAppStore()
const dsStore = useDataSourceStore()
const srcStore = useSourceStore()
const ui = useUiStore()
const confirm = useConfirmStore()
/* 两击删除（v0.38.3）：首击武装红钮「确认删除」，二击才删；无弹窗/toast */
const { armed, press } = useArmConfirm()

const q = ref('')
const cat = ref('')
const st = ref('')
const sel = ref([])
const exportBusy = ref(false)  // 批量导出 in-flight 防双击
/* 「含入口链接」：勾上后导出改出 zip（站点表 + 跨站入口链接表）。默认关 ⇒ 不勾时输出与历史
   逐字节相同，与「批量导入」的文件对契约不受影响。两条导出路径（批量导出 / 导出所选）共用。 */
const withUrls = ref(false)

/* ── 工具条两态等高（v0.80）────────────────────────────────────────────────
   筛选态的高度是**内容驱动**的（flex-wrap + 层内还多一个档位切换），不能用常数
   `min-height`。这里盯住工具条、只把**筛选态**的高度记下来，切到批量态时用行内
   `--tb-h` 垫到同一值 —— 两态等高于任何分辨率都成立，换页栏因此恒不移动（工具条
   变高会顶出滚动条，而分页的 deps 里没有 `sel`，不会重量）。
   首帧布局必须保持原样，别改成 `display:contents` 占位（那样首测 gridTop 会偏小）。 */
const tbEl = ref(null)
const filterTbH = ref(0)
const tbStyle = computed(() => (sel.value.length && filterTbH.value
  ? { '--tb-h': filterTbH.value + 'px' } : null))
let tbRo = null

/* ── 资产指标（纯前端真实数据） ── */
const metrics = computed(() => {
  const arr = dsStore.dataSources
  const enabled = arr.filter(d => d.enabled).length
  const urls = arr.reduce((s, d) => s + (Number(d.url_count) || 0), 0)
  return { total: arr.length, enabled, disabled: arr.length - enabled, urls }
})
function pct(n) {
  return metrics.value.total ? Math.round(n / metrics.value.total * 100) + '%' : '—'
}

/* ── 业务分类：层级解析（文件夹视图的地基）─────────────────────────────
   分类值是自由文本，层级用 `-` 或 `/` 表达（如「政务-政务公开」）：第一段 = 文件夹名，
   其余 = 该文件夹内的二级分组标题。**数据模型零改动** —— category 后端本来就是自由字符串，
   此前只是被前端锁成 12 项死枚举。 */
const CAT_SEP = /[/-]/
const UNGROUPED = '其他'
function catParts(c) {
  const raw = String(c || '').trim() || UNGROUPED
  const i = raw.search(CAT_SEP)
  if (i < 0) return { top: raw, sub: '' }
  return { top: raw.slice(0, i).trim() || raw, sub: raw.slice(i + 1).trim() }
}
const byZh = (a, b) => a.localeCompare(b, 'zh')
/* 分类下拉只列**实际存在的一级分类**（空选项比不选更烦人）；「其他」恒沉底 */
const catTops = computed(() => {
  const set = new Set()
  for (const d of dsStore.dataSources) set.add(catParts(d.category).top)
  return [...set].sort((a, b) => (a === UNGROUPED ? 1 : b === UNGROUPED ? -1 : byZh(a, b)))
})

/* ── 筛选 / 分页 ── */
const filtered = computed(() => {
  let arr = dsStore.dataSources
  // 「进到文件夹里」= 只留这个一级分类的站点（不是折叠、是换层，页面里不再出现别的文件夹）
  if (openFolder.value) arr = arr.filter(d => catParts(d.category).top === openFolder.value)
  // 按**一级分类**筛选：「政务」要能筛出「政务-政务公开」（旧口径精确匹配只认整串）
  if (cat.value) arr = arr.filter(d => catParts(d.category).top === cat.value)
  if (st.value !== '') arr = arr.filter(d => (st.value === '1') === !!d.enabled)
  if (q.value) {
    const t = q.value.toLowerCase()
    arr = arr.filter(d =>
      (d.name || '').toLowerCase().includes(t)
      || (d.domain || '').toLowerCase().includes(t)
      || (d.tags || []).some(x => String(x).toLowerCase().includes(t)))
  }
  return arr
})
/* ── 两级视图（v0.62）────────────────────────────────────────────────────
   ① 根级：**只有文件夹**（一墙文件夹卡，没有卡片/列表的档位可切）
   ② 层内：该文件夹的站点，可切「卡片 / 表格」两种看法
   返回 = 面包屑「返回」钮 / Esc / Backspace。一级之下再按二级名
   （`政务-政务公开` 的「政务公开」）分子组标题。 */
const openFolder = ref('')      // '' = 根级文件夹墙；否则 = 正在里面的那个一级分类名
const innerView = ref('card')   // 层内看法：'card' | 'table'（跨文件夹保持，进去不用重选）
function enterFolder(k) {
  openFolder.value = k
  toTop()
}
function exitFolder() {
  openFolder.value = ''
  toTop()
}
/* 换层后回到顶部：列表长时从文件夹深处退出来还停在半空会很懵 */
function toTop() {
  const el = document.querySelector('.main-body')
  if (el && el.scrollTo) el.scrollTo({ top: 0, behavior: 'auto' })
  else window.scrollTo({ top: 0 })
}
/* 键盘返回：抽屉/弹窗开着时让它们先吃 Esc（否则一按同时关两层）；输入框里不劫持退格 */
function onKeydown(e) {
  if (!openFolder.value) return
  if (ui.modal || ui.dsDetailId) return
  if (renaming.value) return   // 层内改文件夹名时 Esc 归输入框（取消改名），别顺手退出文件夹
  const t = e.target
  if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
  if (e.key === 'Escape' || e.key === 'Backspace') {
    e.preventDefault()   // Backspace 别顺手把整个页面回退了
    exitFolder()
  }
}
onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  /* 工具条两态等高：只记筛选态的高度（见 filterTbH 上方注释） */
  if (!tbEl.value || typeof ResizeObserver === 'undefined') return
  tbRo = new ResizeObserver(els => {
    if (sel.value.length) return
    const h = els[0] && els[0].borderBoxSize && els[0].borderBoxSize[0]
      ? els[0].borderBoxSize[0].blockSize : tbEl.value.offsetHeight
    if (h) filterTbH.value = Math.round(h)
  })
  tbRo.observe(tbEl.value)
})
onUnmounted(() => {
  window.removeEventListener('keydown', onKeydown)
  if (tbRo) { tbRo.disconnect(); tbRo = null }
})
/* 分类筛选改成别的文件夹时退出：留着会和 openFolder 互相打架（筛「新闻」却站在「政务」里） */
watch(cat, v => { if (openFolder.value && v && v !== openFolder.value) openFolder.value = '' })
/* 折叠态文件夹卡只显示到「日」（与 UsageView 同口径的 10 位切片），不引格式化库 */
function fmtDay(s) { return s ? String(s).slice(0, 10) : '' }

/* ── 两级拖动排序（v0.68）────────────────────────────────────────────────
   ① 根级 = **文件夹之间**：文件夹不是实体（只是对 `category` 一级段的派生分组），
      顺序挂不到任何站点行上 → 单独存「一级分类名有序名单」：/crawl/data-sources/folder-order。
   ② 层内 = **文件夹内的站点**：站点是实体，但顺序也**不做成行上的字段**（那要动
      data_sources 表 + 牵连导出/CSV 往返），按文件夹存一份 id 有序名单：/site-order。

   ⚠️ 两级都**只在没有筛选、没在改名**时允许拖。列表都是按 `filtered` 派生的，筛选会把
   一部分项藏起来；那时能拖的只有可见的几个，回写就会把藏起来的从名单里挤掉。
   与其做「位置插值」（用户看到的和存下的对不上），不如把「这时不能拖」显式化：
   属性直接不挂 + 光标变回默认。改名的输入框里更不该触发拖（已单独 draggable="false"）。

   ⚠️ `cat` 只有在**不同于当前所在的文件夹**时才算「筛选」：站在「政务」里筛「政务」是
   恒真条件（还能走到是因为 watch 只在 v !== openFolder 时退层），不该因此拦掉拖动。 */
const filterBlocksDrag = computed(() =>
  !!q.value || st.value !== '' || (!!cat.value && cat.value !== openFolder.value))
const canDragFolders = computed(() =>
  dsStore.canWrite && !openFolder.value && !filterBlocksDrag.value && !renaming.value)
const canDragSites = computed(() =>
  dsStore.canWrite && !!openFolder.value && !filterBlocksDrag.value && !renaming.value)
/* 悬停提示：能拖就说能拖；筛选把东西藏起来时说明**为什么**不能拖（否则用户只会觉得「拖不动」） */
function dragHint(ok) {
  if (!dsStore.canWrite) return ''
  if (ok) return '拖动可调整顺序'
  return filterBlocksDrag.value ? '清空搜索与筛选后即可拖动排序' : ''
}
const folderDragHint = computed(() => dragHint(canDragFolders.value))
const siteDragHint = computed(() => (openFolder.value ? dragHint(canDragSites.value) : ''))

const dragKey = ref('')       // 正被拖的文件夹名（空 = 没在拖）
const dragOverKey = ref('')   // 当前悬停的落点，只为画一条插入提示线

/* 名单里排过的按名单序；没排过的（新文件夹 / 还没拖过）垫后，仍按拼音、「其他」沉底。
   名单里**可能留着已消失的文件夹名**（站点改名/删空）—— 它们不在墙里，自然轮不到排序。 */
const folderRank = computed(() => {
  const m = new Map()
  dsStore.folderOrder.forEach((k, i) => m.set(k, i))
  return m
})

let dragJustEnded = false   // 拖动收尾的这一次 click 要吃掉（见 onFolderClick）
function onFolderClick(k) {
  // 拖动结束浏览器**通常**不会再发 click；真发了就吃掉这一次，别顺手进层。
  if (dragJustEnded) { dragJustEnded = false; return }
  enterFolder(k)
}
function onFolderDragStart(e, key) {
  if (!canDragFolders.value) return
  dragKey.value = key
  e.dataTransfer.effectAllowed = 'move'
  // Firefox 必须 setData 才会真正启动拖拽（值本身不用）
  e.dataTransfer.setData('text/plain', key)
}
function onFolderDragOver(e, key) {
  if (!dragKey.value || dragKey.value === key) return
  e.preventDefault()                       // 不 preventDefault 就不会触发 drop
  e.dataTransfer.dropEffect = 'move'
  dragOverKey.value = key
}
function onFolderDragLeave(e, key) {
  if (dragOverKey.value !== key) return
  // dragleave 会从**子元素**冒泡上来（卡身 → 头部 → 标题），不加这层判断，
  // 指针只是从卡面移到卡里的小字上，落点环就闪一下。
  const to = e.relatedTarget
  if (to && e.currentTarget.contains(to)) return
  dragOverKey.value = ''
}
function onFolderDrop(e, key) {
  e.preventDefault()
  const from = dragKey.value
  dragKey.value = ''
  dragOverKey.value = ''
  if (!from || from === key) return
  const keys = folderGroups.value.map(g => g.key)
  const i = keys.indexOf(from)
  const j = keys.indexOf(key)
  if (i < 0 || j < 0) return
  keys.splice(i, 1)
  keys.splice(j, 0, from)                  // 落点是「插到目标那一格的位置」（非交换）
  commitFolderOrder(keys)
}
function onFolderDragEnd() {
  dragKey.value = ''
  dragOverKey.value = ''
  dragJustEnded = true
  // click（若浏览器还发）在 dragend 之后同步派发完，下一轮事件循环再放行正常点击
  setTimeout(() => { dragJustEnded = false }, 0)
}
/* 乐观落位：先排好画面，再回写。失败把顺序退回拖动前的那一份 —— 页面上不能留一个
   只存在于本地的假顺序（下次刷新就跳回去，用户会以为没生效）。
   ⚠️ 这里回写的是**当前墙上的全量**名单（canDragFolders 已排除筛选态），后端是整表替换。 */
async function commitFolderOrder(keys) {
  const prev = dsStore.folderOrder
  dsStore.folderOrder = keys
  try {
    await dsStore.saveFolderOrder(keys)
  } catch (e) {
    dsStore.folderOrder = prev
    app.t(e && e.message ? e.message : '顺序保存失败', 'error')
  }
}

/* ── 层内：文件夹里的站点拖动（v0.68）──────────────────────────────────
   与文件夹同一套写法，两处差别值得记：

   ① **不能跨二级分组拖**。分组是按 `category` 归的（`政务-公开` 的「公开」），拖到别的组里
      只能是「顺手把分类改了」—— 一个拖拽动作悄悄改数据，代价太大。故 `dragover` 在跨组时
      **刻意不 `preventDefault`**：浏览器自己就会画出「禁止」光标，也根本不会触发 drop。
      （生产库目前 13 站全是平的、没有二级分组，这条今天不产生任何可见差异。）

   ② **卡片视图和表格视图共用一份顺序**。表格以前直接渲染 `filtered`（= 接口原序，二级分组
      会被打散），卡片视图是按分组分段渲染的 —— 两个视图各排各的会出现「同一批站点两种顺序」。
      现在两边都读 `openSites`（分组分段 + 段内按名单序），拖动落位改的也是**这一份全量**。 */
const dragSite = ref('')       // 正被拖的数据源 id
const dragOverSite = ref('')   // 当前悬停的落点 id
/* 站点 id → 二级分组名：跨组判定用。走 Map 而不是每个 dragover 现算（dragover 触发很密） */
const siteSub = computed(() => {
  const m = new Map()
  for (const d of dsStore.dataSources) m.set(d.id, catParts(d.category).sub)
  return m
})
const _sameSub = (a, b) => (siteSub.value.get(a) || '') === (siteSub.value.get(b) || '')

/* 提交与索引计算都基于 `openSites`（定义在下方 `openGroup` 之后 —— computed 惰性求值，
   这里只是函数体里的引用，不构成提前求值）。两个视图读同一份，顺序才天然一致。 */

function onSiteClick(id) {
  if (dragJustEnded) { dragJustEnded = false; return }   // 同上：别让拖动收尾那一下打开详情
  ui.openDsDetail(id)
}
function onSiteDragStart(e, id) {
  if (!canDragSites.value) return
  dragSite.value = id
  e.dataTransfer.effectAllowed = 'move'
  e.dataTransfer.setData('text/plain', id)
}
function onSiteDragOver(e, id) {
  if (!dragSite.value || dragSite.value === id) return
  if (!_sameSub(dragSite.value, id)) return   // 跨二级分组：不 preventDefault = 不接这一落
  e.preventDefault()
  e.dataTransfer.dropEffect = 'move'
  dragOverSite.value = id
}
function onSiteDragLeave(e, id) {
  if (dragOverSite.value !== id) return
  const to = e.relatedTarget
  if (to && e.currentTarget.contains(to)) return
  dragOverSite.value = ''
}
function onSiteDrop(e, id) {
  e.preventDefault()
  const from = dragSite.value
  dragSite.value = ''
  dragOverSite.value = ''
  if (!from || from === id || !_sameSub(from, id)) return
  const ids = openSites.value.map(x => x.id)
  const i = ids.indexOf(from)
  const j = ids.indexOf(id)
  if (i < 0 || j < 0) return
  ids.splice(i, 1)
  ids.splice(j, 0, from)            // 与文件夹同一口径：插到目标那一格（非交换）
  commitSiteOrder(ids)
}
function onSiteDragEnd() {
  dragSite.value = ''
  dragOverSite.value = ''
  dragJustEnded = true
  setTimeout(() => { dragJustEnded = false }, 0)
}
/* 乐观落位，失败退回。写的是**当前文件夹**的全量 id 名单（后端只替换这一个键）。 */
async function commitSiteOrder(ids) {
  const folder = openFolder.value
  const prev = dsStore.siteOrder
  dsStore.siteOrder = { ...prev, [folder]: ids }
  try {
    await dsStore.saveSiteOrder(folder, ids)
  } catch (e) {
    dsStore.siteOrder = prev
    app.t(e && e.message ? e.message : '顺序保存失败', 'error')
  }
}

const folderGroups = computed(() => {
  const map = new Map()  // top → Map(sub → sites[])
  const latestByTop = new Map()  // top → 该文件夹内最新一条的 updatedKey（文件夹默认序的排序键）
  for (const d of filtered.value) {
    const { top, sub } = catParts(d.category)
    if (!map.has(top)) map.set(top, new Map())
    const subs = map.get(top)
    if (!subs.has(sub)) subs.set(sub, [])
    subs.get(sub).push(d)
    const k = updatedKey(d)
    if (k > (latestByTop.get(top) || '')) latestByTop.set(top, k)
  }
  return [...map.entries()]
    .sort(([a], [b]) => {
      // ① 拖过的按名单序（手动永远优先）；② 两边都没上过名单才落回**默认序**
      const ra = folderRank.value.get(a)
      const rb = folderRank.value.get(b)
      if (ra !== undefined && rb !== undefined) return ra - rb
      if (ra !== undefined) return -1
      if (rb !== undefined) return 1
      // 「其他」恒沉底（既有刻意规则）。这个默认序下没有漏洞：新建站点的「业务分类」是**必填闸**
      // （DataSourceFormModal 的 blank() 注释明写「留空逼用户自己挑，默认『其他』才是真坑」），
      // 从文件夹里点新建还会预填该文件夹名 —— 新站点不会静默掉进「其他」。
      if (a === UNGROUPED) return 1
      if (b === UNGROUPED) return -1
      // 默认序 = **最近动过的文件夹浮到最前**（v0.86）：新建一个分类下的站点，那个文件夹会冒到顶，
      // 不用满墙找。排序键与文件夹卡上显示的「最近更新」同源（都走 latestOf/updatedKey）。
      const la = latestByTop.get(a) || ''
      const lb = latestByTop.get(b) || ''
      if (la !== lb) return la < lb ? 1 : -1
      return byZh(a, b)   // 都没时间戳 / 完全同刻 → 落回拼音，保证顺序确定
    })
    .map(([top, subs]) => {
      // 站点顺序名单是**按文件夹分开的**，故在这里按 top 取自己那一份 —— 用全局 Map 会让
      // 「换过文件夹的站点」带着上一个文件夹的名次串味（每个文件夹的名次都从 0 开始）。
      const srank = new Map()
      ;(dsStore.siteOrder[top] || []).forEach((id, i) => srank.set(id, i))
      const ordered = [...subs.entries()]
        .sort(([a], [b]) => (a === '' ? 1 : b === '' ? -1 : byZh(a, b)))
        .map(([sub, sites]) => ({ key: sub, sites: [...sites].sort((a, b) => {
          // 上过名单的按名单序（手动优先）；**没上过名单的（新建的）插到它们前面**，
          // 未上名单项之间按最近操作时间倒序 —— 即「拖过的文件夹保持你排的顺序，
          // 但新建的站点仍排最前」（v0.86 用户拍板）。
          // ⚠️ 「最前」= **它所属二级分组内的最前**，不是整个文件夹的最前：站点归哪个二级分组由
          // category 决定，为了排序把它挪出分组等于一个新建动作顺手改了数据（与「跨二级分组不接」同一红线）。
          const ra = srank.get(a.id)
          const rb = srank.get(b.id)
          if (ra !== undefined && rb !== undefined) return ra - rb
          if (ra !== undefined) return 1
          if (rb !== undefined) return -1
          return byUpdatedDesc(a, b)
        }) }))
      const flat = ordered.flatMap(s => s.sites)
      // 收起态预览：网格里的文件夹卡不能只有一行标题（否则是一排细条），
      // 露几个站名让它读起来像「装着东西的卡」
      // 预览取 3 个：chip 半宽两列排布，3 个 + 「+N」正好两行，收起态的卡高矮才齐
      // 折叠态小结带（v0.68）：根级刻意零 API 调用，故这三项全部由**已在内存的站点行**聚合，
      // 不新增任何请求（url_count / linked_source_count 由列表接口直接下发）。
      // ⚠️ 这里是「逐字段重建对象」：新增字段**必须同时补进模板**，漏一个模板读到 undefined
      // 就可能 .length/.slice 抛错，把整个文件夹墙打成白屏（preview 曾经被漏过一次）。
      const urls = flat.reduce((n, d) => n + (Number(d.url_count) || 0), 0)
      const sources = flat.reduce((n, d) => n + (Number(d.linked_source_count) || 0), 0)
      // 「最近更新」聚合与上面的文件夹排序键**必须同源**（同一个 updatedKey/归一化口径），
      // 否则会出现「卡上显示 10:00 的却排在显示 09:00 的后面」。
      const latest = latestOf(flat)
      return {
        key: top, count: flat.length, subs: ordered,
        subCount: ordered.filter(s => s.key).length,   // 二级分组数（'' = 未分层，不计）
        preview: flat.slice(0, 3).map(d => d.name),
        urls, sources, latest,
      }
    })
})
/* 已经在某个文件夹里时，那一层的二级分组（subs 已随 filtered 过滤过）。
   （v0.75 起层内**卡片视图**有分页，但分页单位就是这里的一个个分组 —— 见下方 `pagedSubs`。
   原先「层内不分页」的顾虑是「翻页会把二级分组切断」，按组切页就不存在这个问题。） */
const openGroup = computed(() =>
  openFolder.value ? folderGroups.value.find(g => g.key === openFolder.value) || null : null)

/* 层内的站点，**拍平后的唯一顺序**：分组分段（二级名） + 段内按自定义名单序。
   三个用处共用它，顺序才不会有第二份说法：
   ① 表格视图的 `v-for`（以前直接渲染 `filtered`，那是接口原序、还会把二级分组打散）；
   ② 拖动落位的索引计算（拖的必须是「屏幕上这一份」）；
   ③ 懒加载目标 —— 文件夹墙上只有站名 chip、没有「最近抓取」，根级一个接口都不打，
      进了层才拉这一层的全部站点。 */
const openSites = computed(() =>
  openGroup.value ? openGroup.value.subs.flatMap(s => s.sites) : [])

/* ── 层内站点卡分页（v0.75 / 2026-09-14 改「按容量铺满」）─────────────────
   进层之后站点一多就得滚着找；这里按**实测容器**算行高、**一页铺满该屏幕放得下的张数**，
   换页栏吸在视口底部，正常情况整页不出现滚动条。测量逻辑全在 utils/useGridPageSize.js。

   **不传 `target`（= 0）= 每页张数就等于容量**。原先和表格一样固定 10 条，代价是两处留白：
   10 不是列数的整倍数时末行空着（1680 四列 = 4+4+2 空 2 格），且 5 列时 10 张只占 2 行、
   行高被 MAX_STRETCH 卡在 226px，可用 863px 只用掉 468px。用户 2026-09-14 拍板
   「首要的应该是页面铺满」，于是改回容量口径（表格侧仍是 10，两个实例互不影响）。

   🔴 仍然成立：**行高只由屏幕尺寸决定，不逐页重算** —— 同一屏幕尺寸下第 1 页和第 2 页的卡
   必须一样高（用户 2026-09-14 明确要求）。末页没铺满就空着，不靠拉伸去填。

   分页单位是**二级分组**，不是整层 —— 上面那句「层内不分页：再翻页会把二级分组切断」
   说的正是这个：整层切页会让某个分组的卡片断在两页里。按组各切各的，组标题永远跟着自己的卡。
   生产库目前全是平的（`subCount=0`，只有键为 '' 的一个组），所以底下就一个换页栏；
   将来真分了二级，每个够长的组各有一个，互不干扰。

   `rowH` / `hideMetrics` / `fillH` 也来自这里：`rowH` 写进 `.ds-card-grid` 的 `grid-auto-rows`
   定住行高，`hideMetrics` 只有「收起指标行真能多放一行」时才为真，
   `fillH` 是**最后一个分组**的 min-height（见下）。 */
const { pageSize, rowH, fillH, hideMetrics } = useGridPageSize({
  /* 缺省 target 0 = 按容量铺满（见上），这里刻意不传 */
  enabled: () => !!openFolder.value && innerView.value === 'card',
  deps: () => [openFolder.value, innerView.value],
  /* 两个视图靠 v-show 同时挂在 DOM 里，选择器必须**按视图收窄** ——
     否则切到表格时，卡片那一套量到的还是表格里的元素（或者反过来）。 */
  selector: '.ds-card-view .ds-card-grid',
  subgroupSelector: '.ds-card-view .ds-subgroup',
})

/* ── 层内表格分页（v0.76b / v0.79 定条数）────────────────────────────────
   表格也分页，换页栏同样永远贴在屏幕下方。行高实测（不写死）：同一张表
   1280×800 是 84px、1440×900 是 63px、1680×1050 是 47px —— 主题词那列一挤就折行。
   **每页固定 10 行**（容量不足 10 行时退让成容量；卡片侧不设目标、铺满为止，见上）；行高按**整页行数**把行撑到填满行区
   （`tableRowH` → `--ds-row-h`），这样整页铺满的页表格底边正好贴着换页栏。
   ⚠️ 分母必须是整页行数而不是「这一页实际几行」：用后者会算出第 1 页 69px、第 2 页 78px，
   同一屏幕尺寸下两页行高不一致（用户明确否掉）。末页只有 7 行时**就短一截**，底部留白，
   不靠把行拉高去填。

   分页单位是**整张表**（扁平），不像卡片视图那样按二级分组切：表格本来就没有分组
   标题、顺序是 openSites 的原序，没有「组」可切。两个视图的翻页互不影响。 */
const { pageSize: tablePageSize, rowH: tableRowH, fillH: tableFillH } = useGridPageSize({
  target: TARGET_PAGE_SIZE,
  enabled: () => !!openFolder.value && innerView.value === 'table',
  deps: () => [openFolder.value, innerView.value],
  selector: '.ds-table-view .src-table',
  /* 只数真实数据行：空态那行是 colspan 提示行，把它当条目量出来的行高是假的 */
  itemSelector: 'tbody tr.row-click',
  subgroupSelector: '.ds-table-view .ds-subgroup',
  table: true,
})

/* 把**最后一个**分组的结尾垫到滚动容器底部，换页栏才真的贴屏幕下方。
   为什么需要它：`position:sticky; bottom:0` 只能在内容溢出时把换页栏**拉回**视口内，
   内容比一屏短时它一动也不能动（sticky 不会往下推）—— 末尾只剩一两张卡时换页栏
   就浮在卡片正下方、悬在屏幕中间。
   为什么只垫最后一个：每个分组都垫的话，多分组时每组各占满一屏、中间全是空白。
   为什么绑在「有换页栏」上：没换页栏的分组垫高只剩一片空白，没有任何东西要顶到底部去。 */
function fillStyleFor(sg, si) {
  const last = si === pagedSubs.value.length - 1
  return last && sg.pages > 1 && fillH.value ? { minHeight: `${fillH.value}px` } : null
}
/* 收起指标行只对**层内卡片视图**成立（那里才有网格、才有网格顶边的测算）。
   根级文件夹墙、表格视图下 `hideMetrics` 可能还留着上次的值 —— 一律显式展开，
   不然「从 1920 的层内退回根级，指标行不见了」这种怪事就会出现。 */
const metricsHidden = computed(() =>
  hideMetrics.value && !!openFolder.value && innerView.value === 'card')
/* 页码按二级分组名存（未分层时键是空串）。**越界不在这里修** —— slicePage 读的时候就钳回末页，
   所以窗口缩小、筛选后站点变少时，残留的旧页码也不会切出空页。 */
const pages = ref({})
const jumpPage = ref(null)
/* 表格视图只有一个页码（扁平分页），与卡片视图各记各的。 */
const tablePage = ref(1)
/* 换文件夹 / 改筛选 → 页码归零。不归零的话，从 40 个站的文件夹翻到第 5 页，再进只有 3 个站的
   文件夹，页码还停在 5（虽然会被 slicePage 钳回第 1 页，但输入框里留着个 5 很怪）。 */
watch([openFolder, q, cat, st], () => { pages.value = {}; tablePage.value = 1 })

/* 表格那一页的行。切的是 openSites 的**切片**，但拖动落位仍按全量算（onSiteDrop 用的是
   openSites 的 indexOf）—— 同页内拖动与落位索引都对，另一页的行没渲染所以跨页拖不过去，
   与卡片视图是同一个已知边界。 */
const pagedRows = computed(() =>
  /* `even: true` 只有表格用：容量被屏幕压到 10 行以下时避免「末页孤零零一行」。
     卡片侧**不能**加 —— 均分会让首页反而空出格子，与「铺满」相反。 */
  slicePage(openSites.value, tablePage.value, tablePageSize.value, { even: true }))

const pagedSubs = computed(() => {
  const subs = openGroup.value ? openGroup.value.subs : []
  return subs.map(sg => {
    const s = slicePage(sg.sites, pages.value[sg.key] || 1, pageSize.value)
    return { key: sg.key, sites: s.items, page: s.page, pages: s.pages, total: sg.sites.length }
  })
})

function gotoPage(key, n) {
  pages.value = { ...pages.value, [key]: Math.max(1, Math.floor(Number(n)) || 1) }
  jumpPage.value = null
  pullTopIntoView('.ds-card-view .ds-card-grid')
}
/* 表格只有一个页码（整表扁平切页），跳页就是把 tablePage 设过去 —— 越界值 slicePage
   读的时候会钳回，这里再钳一次只是让输入框里立刻显示成合法值。 */
function gotoTablePage(n) {
  tablePage.value = Math.max(1, Math.floor(Number(n)) || 1)
  jumpPage.value = null
  pullTopIntoView('.ds-table-view .src-table')
}
/* 换页后把列表顶边拉回滚动容器顶部 —— 只有「算漏了一行、用户正滚在半空」时才会有实际动作，
   量准的情况下这一句是空操作。留一手是为了页面尺寸变化后不至于翻完页还停在半截。 */
function pullTopIntoView(sel) {
  nextTick(() => {
    const el = document.querySelector(sel)
    const sc = document.querySelector('.main-body')
    if (!el || !sc || !sc.scrollTo) return
    const dy = el.getBoundingClientRect().top - sc.getBoundingClientRect().top
    if (dy < -2) sc.scrollTo({ top: sc.scrollTop + dy - 8, behavior: 'auto' })
  })
}

/* ── 文件夹改名（v0.62）─────────────────────────────────────────────────
   文件夹不是实体，是对 category 的派生分组，所以改名 = 批量改写该文件夹下所有站点的 category。
   三处入口：根级文件夹卡 / 层内面包屑（都改一级）、层内二级分组标题（改二级）。
   行内编辑，不弹居中窗 —— 与「入口链接编辑」当初的改法一致。 */
const renaming = ref(null)   // null | { top, sub, value, err }（sub==='' = 正在改一级名）
const renameBusy = ref(false)

/* 改名的作用面是**全量站点**，不是当前筛选结果 —— 结构性操作不该被筛选悄悄缩水。
   folderGroups 是从 filtered 算的，拿它的 g.count 做计数/撞名判断会少算甚至漏判合并。 */
const allCatIndex = computed(() => {
  const tops = new Set()
  const full = new Set()
  const counts = new Map()
  for (const d of dsStore.dataSources) {
    const { top, sub } = catParts(d.category)
    tops.add(top)
    const key = sub ? `${top}-${sub}` : top
    full.add(key)
    counts.set(key, (counts.get(key) || 0) + 1)
  }
  return { tops, full, counts }
})
/* 当前编辑态的旧键 / 新键 / 将改写条数 / 是否会与既有文件夹合并 */
const renamePlan = computed(() => {
  const r = renaming.value
  if (!r) return null
  const oldKey = r.sub ? `${r.top}-${r.sub}` : r.top
  const val = (r.value || '').trim()
  const newKey = r.sub ? `${r.top}-${val}` : val
  const clash = r.sub
    ? allCatIndex.value.full.has(newKey)
    : allCatIndex.value.tops.has(val)
  return {
    oldKey, newKey, val,
    count: allCatIndex.value.counts.get(oldKey) || 0,
    merge: !!val && val !== (r.sub || r.top) && clash,
  }
})

function isRenaming(top, sub = '') {
  return !!renaming.value && renaming.value.top === top && renaming.value.sub === sub
}
function focusRenameEl() {
  nextTick(() => {
    const el = document.querySelector('.ds-rename-input')
    if (el) { el.focus(); el.select() }
  })
}
function startRename(top, sub = '') {
  renaming.value = { top, sub, value: sub || top, err: '' }
  focusRenameEl()
}
function cancelRename() { renaming.value = null }
/* blur = 取消（blur 提交会误伤）。唯一的例外是「提交中」——撞名确认弹窗会抢焦点、
   触发 blur，那时把编辑态抹掉的话，弹窗回来 commitRename 就没有 r 可写了。 */
function onRenameBlur() {
  if (!renameBusy.value) cancelRename()
}

async function commitRename() {
  const r = renaming.value
  const p = renamePlan.value
  if (!r || !p || renameBusy.value) return
  const val = p.val
  if (!val) { r.err = '名称不能为空'; return }
  if (/[/-]/.test(val)) {   // 只填一段，层级由入口决定（二级入口自带一级前缀）
    r.err = r.sub ? '二级名不能包含 - 或 /' : '一级名不能包含 - 或 /'
    return
  }
  // 先置位再 await：撞名弹窗会抢焦点触发 blur，见 onRenameBlur
  renameBusy.value = true
  try {
    if (p.merge) {
      const ok = await confirm.ask({
        title: '合并文件夹',
        message: `「${p.newKey}」已存在，改完两个文件夹会合并（共 ${p.count + (allCatIndex.value.counts.get(p.newKey) || 0)} 个站点）。继续？`,
        confirmText: '合并',
      })
      if (!ok) { focusRenameEl(); return }   // 弹窗关掉后焦点没回来，手动还回输入框
    }
    await dsStore.renameCategory(p.oldKey, p.newKey)
    /* 一级改名后视图要跟着走，否则会停在一个数据里已不存在的文件夹里（层内直接空掉） */
    if (!r.sub) {
      if (cat.value === r.top) cat.value = p.newKey
      if (openFolder.value === r.top) openFolder.value = p.newKey
    }
    renaming.value = null
  } catch (e) {
    r.err = e.message || '改名失败'   // 停在编辑态报错，别让用户以为改成功了
  } finally {
    renameBusy.value = false
  }
}

const allChecked = computed(() => filtered.value.length > 0 && sel.value.length === filtered.value.length)
function toggleAll(e) {
  sel.value = e.target.checked ? filtered.value.map(d => d.id) : []
}
function toggleSel(d) {
  const i = sel.value.indexOf(d.id)
  if (i >= 0) sel.value.splice(i, 1)
  else sel.value.push(d.id)
}

function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }

/* 批量导出（后端生成整表 CSV，admin+；失败 toast 已由 store 承接，此处只复位 busy）
   withUrls 共享给「导出所选」：同一个勾，两条导出路径语义一致（勾了就都带入口链接）。 */
async function doExport() {
  exportBusy.value = true
  try { await dsStore.exportSites('csv', [], withUrls.value) } catch { /* 已在 store 内 toast */ }
  finally { exportBusy.value = false }
}

/* 导出所选站点（勾选 → 底部批量栏，复用整表导出端点 + ids 子集；admin+） */
async function exportSelected() {
  if (!sel.value.length) return
  exportBusy.value = true
  try { await dsStore.exportSites('csv', sel.value, withUrls.value) } catch { /* 已在 store 内 toast */ }
  finally { exportBusy.value = false }
}

/* ── 最近抓取：站点 → 关联采集源 → 全局 runs 缓存 join（真实 best-effort，无新接口） ── */
const sourcesCache = ref({})   // dsId → linked sources 数组
const enrichState = ref({})    // dsId → true 加载中 | false 已结束
const RUN_LABEL = { success: '成功', error: '失败', running: '运行中', cancelled: '已取消', paused: '已暂停', partial: '部分采集', empty: '未采集到' }

function enrichCurrent() {
  for (const d of openSites.value) {
    if (!(d.linked_source_count > 0)) { enrichState.value = { ...enrichState.value, [d.id]: false }; continue }
    if (enrichState.value[d.id] != null) continue
    enrichState.value = { ...enrichState.value, [d.id]: true }
    dsStore.loadLinkedSources(d.id)
      .then(list => { sourcesCache.value[d.id] = list || [] })
      .catch(() => { sourcesCache.value[d.id] = [] })
      .finally(() => { enrichState.value = { ...enrichState.value, [d.id]: false } })
  }
}
watch(
  () => openSites.value.map(d => d.id).join(','),
  () => { enrichCurrent() },
  { immediate: true }
)

/* 站点最近一次运行 = 其关联采集源 runs 中 finished_at 最大者 */
function lastRun(d) {
  if (!(d.linked_source_count > 0)) return null
  const list = sourcesCache.value[d.id]
  if (!list) return null
  let best = null
  for (const s of list) {
    for (const r of srcStore.runs) {
      if (r.source_id !== s.id) continue
      if (!best || (r.finished_at || '') > (best.finished_at || '')) best = r
    }
  }
  return best
}
function lastRunText(d) {
  const state = enrichState.value[d.id]
  const r = lastRun(d)
  if (state === true) return '加载中…'
  if (!r) return '暂无抓取'
  return `${RUN_LABEL[r.status] || '未知'} · ${fmt(r.finished_at || r.started_at)}`
}
function lastRunTip(d) {
  const r = lastRun(d)
  if (!r) return '关联采集源暂无运行记录'
  // 时间**前缀**在这里：卡片底部已不再并列显示抓取时间（2026-09-15 移除），
  // 只剩这一个出口 —— 别删，删了时间就彻底没地方看了。（表格单元格也读它。）
  return `${fmt(r.finished_at || r.started_at)} · trigger=${r.trigger} 抓取 ${r.fetched} 产出 ${r.produced}`
}
function runTone(d) {
  const r = lastRun(d)
  if (!r) return ''
  return 'run-' + (r.status || '')
}
/* 分类色板 tone：走共享 utils/tone.js（站点/采集源两页同源，未知/空分类回落 other） */
function catTone(d) { return categoryTone(d.category) }

/* 站点卡片与表格上展示的那段自由文本（v0.87）：**简介优先，为空回落站点备注**。
   只有一个出口 —— 卡片与表格必须同源，否则同一站点两处显示不同的东西。
   空/纯空白 → 空串，模板据此 v-if 挡掉，顺带杜绝 `title=""` 的「空气泡」。 */
function siteIntro(d) {
  return String(d.description || '').trim() || String(d.site_remark || '').trim()
}

/* 简介/备注为空时的占位文案（2026-09-15 用户定稿：**每张卡都渲染这一段**，
   空值也不留空带 —— 全卡样式统一，段数一致、space-between 分出的段距才一致）。
   按站点 id 做**确定性**挑选：同一个站点每次渲染都是同一句。
   别用 Math.random()—— 每次重渲染换一句会让文字闪、也会让重量测高抖动。 */
const INTRO_PLACEHOLDERS = [
  '还没写过备注 —— 站点目前太顺了，顺到无话可说 🍃',
  '空白区。踩过的坑都还在脑子里，脑子还没同步过来 🧠',
  '暂无备注 —— 好消息是没坑可记，坏消息是下次还得再踩一遍 🕳️',
  '这里干干净净，说明这站点还没把人逼疯 🙂',
  '还没备注过。等它哪天出幺蛾子，这儿就有内容了 🫧',
  '一片空白 —— 空白本身也是一种记录 📄',
  '备注栏空空如也，像刚打扫过的机房 🧹',
  '暂无备注。这站点安静得让人有点不放心 🤔',
  '还没写。反正写了也没人看，除了三个月后的你 👻',
  '空白。祝你和这个站点永远不需要在这儿写点什么 🙏',
  '没有备注 —— 要么太简单，要么太痛苦，懒得写 😮💨',
  '这里空着。留给未来的坑，和未来的你 ⏳',
  '暂无备注。好消息是没踩过坑，坏消息是可能只是还没踩到 🍀',
  '还没动笔。等第一次被反爬拦下来，这儿就热闹了 🚧',
  '空白一片。备注这种东西，都是出事之后才想起来的 🚨',
  '暂未备注 —— 站点安分守己，暂时无槽可吐 😶',
  '空的。写备注的最佳时机是踩坑那天，其次是现在 📝',
  '还没写备注。别问，问就是一切正常 ✅',
]
function siteIntroPlaceholder(d) {
  let h = 0
  const s = String(d.id || d.domain || d.name || '')
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0
  return INTRO_PLACEHOLDERS[h % INTRO_PLACEHOLDERS.length]
}

/* ══ 站点卡信息增补（v0.87）══ 全部零新请求，数据来源两处：
   ① `d.urls` —— 后端 list() 原样深拷贝了整份入口链接数组（前端此前只用了 url_count）；
   ② `srcStore.sources` —— App.vue 启动即 loadAll()，`loadSources` **无分页**（按租户全量），
      所以按 data_source_id 过滤本站源，与后端算 linked_source_count 的口径一致。 */

/* 本站入口链接打过的「栏目类型」（urls[].col_type 去重，保留首次出现序）。
   口径与详情抽屉的 colPresent 同源。上限 3 枚 + 「+N」兜底 —— 单站最多见过 4 种，
   但入口链接可以很多，不设上限会把整行撑破。 */
const COL_TYPE_MAX = 3
function siteColTypes(d) {
  const seen = []
  for (const u of (d.urls || [])) {
    const c = String(u.col_type || '').trim()
    if (c && !seen.includes(c)) seen.push(c)
  }
  return seen.slice(0, COL_TYPE_MAX)
}
function siteColTypesMore(d) {
  const n = new Set((d.urls || []).map(u => String(u.col_type || '').trim()).filter(Boolean)).size
  return Math.max(0, n - COL_TYPE_MAX)
}

/* 站点 id → 关联源状态细分。**一次性按 data_source_id 分桶**，别让每张卡 × 每个数字
   都去 filter 一遍全局源列表。只看两件值得上卡的事：卡在审批 / 被停用。 */
const sourceStateBySite = computed(() => {
  const m = {}
  for (const s of srcStore.sources) {
    const k = s.data_source_id
    if (!k) continue
    const e = m[k] || (m[k] = { pending: 0, off: 0 })
    if (s.status === 'pending_approval') e.pending++
    if (!s.enabled) e.off++
  }
  return m
})
/* 细分只在**源列表确实载入且确有值得一说的事**时给 —— 总数以 linked_source_count 为准
   （后端算的），细分是另一条路来的，硬凑会让「3 关联源」和后面的细分对不上。 */
function siteSourceState(d) {
  if (!(d.linked_source_count > 0)) return null
  const e = sourceStateBySite.value[d.id]
  return (e && (e.pending || e.off)) ? e : null
}

/* 站点访问风控的「**非默认**摘要」：只在偏离默认时才出 chip。
   全出会变噪音 —— 生产 35 个站点里 rate/timeout/retry/UA 100% 有值且几乎全是默认值。
   能区分站点的只有三件事：
   - `render` 非空 = 真开了浏览器渲染。⚠ **别用 render_scope 判**：生产 26 个存量站点
     带着悬空的 render_scope='all' 而 render 为空，那是「没开」（详见 renderer/fetcher）；
   - `legacy_tls` = 兼容老式 TLS 服务端（老 IIS 一类）；
   - `rate_per_min === 0` = 显式不限速。0 是**合法配置值不是缺失**，别用 `!v` 判。
   代理不在其列：列表响应里 access.proxy/proxies 已被 _redact_ds_for_api 置空。 */
function siteAccessFlags(d) {
  const a = (d.access && typeof d.access === 'object') ? d.access : {}
  const out = []
  if (String(a.render || '').trim()) {
    const listOnly = a.render_scope === 'list_only'
    out.push({ k: 'render', t: listOnly ? '渲染·列表页' : '渲染·全部',
      tip: `用无头浏览器渲染抓取：${listOnly ? '仅列表页（详情页回落直连）' : '列表页 + 详情页'}` })
  }
  if (a.legacy_tls) out.push({ k: 'tls', t: '旧版 TLS', tip: '兼容老式 TLS 服务端（不支持 RFC 5746 重协商的站，多为老 IIS）' })
  if (Number(a.rate_per_min) === 0) out.push({ k: 'unlimited', t: '不限速', tip: '站点未配置节流（rate_per_min=0），直连不等待' })
  return out
}

/* 站点级反爬暂停（真正的事故信号）。判据与详情抽屉 sitePaused / 后端 site_health_paused
   **同口径**：`health.paused` 且 `paused_until` 未到期才算。只看 paused 会把「已到期、
   只是还没被每日惰性清扫扫到」的站点误报成暂停中。未暂停返回 null。 */
function sitePause(d) {
  const h = (d.access && d.access.health && typeof d.access.health === 'object') ? d.access.health : {}
  if (!h.paused) return null
  const raw = String(h.paused_until || '')
  const until = raw ? new Date(raw.replace(' ', 'T')) : null
  if (!(until && !isNaN(until.getTime()) && until.getTime() > Date.now())) return null
  const blocks = Number(h.consecutive_blocks) || 0
  const when = raw.slice(5, 16).replace('T', ' ')
  return {
    line: `${h.reason || '连续被反爬拦截'}${blocks ? ` · 连续 ${blocks} 次` : ''}${when ? ` · 暂停至 ${when}` : ''}`,
  }
}
function sitePauseLine(d) {
  const p = sitePause(d)
  return p ? p.line : ''
}

/* 卡片「最近抓取」状态标签：绿=正常 / 紫=运行中 / 橙=异常 / 灰=未抓取·已终止
   （仅小标签着色；卡面统一磨砂白 + data-tone 分类轻点缀：顶部渐变带与分类 chip） */
function runState(d) {
  const st = enrichState.value[d.id]
  if (st === true) return { k: 'busy', label: '检测中…' }
  const r = lastRun(d)
  if (!r) return { k: 'none', label: '未抓取' }
  // partial/empty 必须显式列出：漏掉会走 `|| ['none','—']` 静默显示成「—」，看不出抓了什么
  const M = { success: ['ok', '正常'], running: ['running', '运行中'], error: ['err', '异常'], cancelled: ['cancelled', '已终止'], paused: ['paused', '已暂停'], partial: ['partial', '部分采集'], empty: ['empty', '未采集到'] }
  const pair = M[r.status] || ['none', '—']
  return { k: pair[0], label: pair[1] }
}

async function remove(d) {
  if (!press(d.id)) return  // 两击删除：首击武装，二击才真删（无弹窗/toast）
  await dsStore.removeDataSource(d.id)
}

/* A5 防双击：批量启停 / 删除共用 in-flight guard（批量循环多个请求，双击即双跑） */
const batchBusy = ref(false)

async function batchToggle(on) {
  const targets = sel.value.slice()
  if (!(await confirm.ask({ title: on ? '批量启用' : '批量停用', message: `${on ? '启用' : '停用'}已选 ${targets.length} 个站点？`, confirmText: on ? '启用' : '停用' }))) return
  batchBusy.value = true
  try {
    for (const id of targets) {
      const d = dsStore.dataSources.find(x => x.id === id)
      if (d && d.enabled !== on) await dsStore.toggleDataSource(d)
    }
  } finally {
    sel.value = []
    batchBusy.value = false
  }
}
async function batchRemove() {
  if (!press('batch')) return  // 两击删除：首击武装「确认删除」，二击执行（无弹窗/toast）
  const targets = sel.value.slice()
  batchBusy.value = true
  try {
    for (const id of targets) await dsStore.removeDataSource(id)
  } finally {
    sel.value = []
    batchBusy.value = false
  }
}
</script>
