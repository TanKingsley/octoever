<template>
  <div class="ds-page ds-site-archive">
    <!-- 资产大盘指标行（纯前端真实数据，无伪造健康/归档） -->
    <div class="ds-metrics" aria-label="站点资产概览">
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

    <!-- 工具栏 -->
    <div class="ds-toolbar">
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
              title="导出站点台账为 CSV（盘点/归档/交接；凭据键 proxy 不导出；入口链接内容到各站「入口链接」页单导）"
              @click="doExport">
        <span v-if="exportBusy" class="spinner"></span><span v-else v-html="app.icons.exportFile"></span> 批量导出
      </button>
      <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" title="维护「栏目类型」建议词表（打标 datalist 与跨站装配共用；改名会同步已打标入口链接）"
              @click="ui.open('coltypes')">
        <span v-html="app.icons.settings"></span> 栏目词表
      </button>
      <!-- 带出当前所在文件夹（根级为空串）→ 弹窗把业务分类预填成该文件夹名；
           根级留空不预填，逼用户自己选一个而不是闭眼吃默认的「其他」 -->
      <button v-if="dsStore.canWrite" class="btn btn-primary btn-sm" @click="$emit('new', openFolder)">
        <span v-html="app.icons.plus"></span> 新建站点
      </button>
    </div>

    <!-- ── 根级：只有文件夹 ── 一墙文件夹卡，整张卡就是入口（不再是手风琴）。
         搜索/筛选在这里的作用是筛文件夹（命中 0 个站点的文件夹直接不出现），
         而不是把站点摊平 —— 根级既然只有文件夹，就不该有别的形态漏出来。 -->
    <div v-if="!openFolder" class="ds-card-view ds-folders">
      <template v-if="filtered.length">
        <div v-for="g in folderGroups" :key="g.key" class="ds-section">
          <div class="ds-folder" role="button" tabindex="0" :aria-label="`进入文件夹 ${g.key}`"
               @click="enterFolder(g.key)" @keyup.enter="enterFolder(g.key)">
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
                       @click.stop @keydown.stop @keyup.stop
                       @keydown.enter.prevent="commitRename" @keydown.esc.prevent="cancelRename" @blur="onRenameBlur" />
                <span v-if="renaming.err" class="ds-rename-err">{{ renaming.err }}</span>
                <span v-else class="ds-rename-hint">{{ renamePlan && renamePlan.merge ? '同名·将合并' : `将改写 ${renamePlan ? renamePlan.count : 0} 个站点` }}</span>
              </template>
              <template v-else>
                <span class="ds-folder-name">{{ g.key }}</span>
                <button v-if="dsStore.canWrite" type="button" class="ds-folder-edit" title="重命名文件夹" aria-label="重命名文件夹"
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
        <div v-for="sg in openGroup.subs" :key="sg.key" class="ds-section">
            <div class="ds-subgroup">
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
                <span class="ds-subgroup-count">{{ sg.sites.length }}</span>
              </div>
              <div class="ds-card-grid">
                <div v-for="d in sg.sites" :key="d.id" class="site-card" :class="{ selected: sel.includes(d.id) }" :data-tone="catTone(d)"
                     role="button" tabindex="0" :aria-label="d.name" @click="ui.openDsDetail(d.id)" @keyup.enter="ui.openDsDetail(d.id)">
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
                  <div class="sc-tags">
                    <span class="tag">{{ d.category || '其他' }}</span>
                    <!-- 启用 = 卡片直拨玻璃开关；无写权限角色保留只读 pill -->
                    <label v-if="dsStore.canWrite" class="toggle mini" :title="d.enabled ? '停用该站点' : '启用该站点'" @click.stop>
                      <input type="checkbox" :checked="d.enabled" :aria-label="d.enabled ? '停用该站点' : '启用该站点'" @change="dsStore.toggleDataSource(d)" />
                      <span class="slider"></span>
                    </label>
                    <span v-else class="tag pill-ds" :class="d.enabled ? 'on' : 'off'">{{ d.enabled ? '已启用' : '已停用' }}</span>
                  </div>
                  <div v-if="d.tags && d.tags.length" class="sc-tags sc-tags-sub">
                    <span v-for="t in d.tags" :key="t" class="tag ds-tag">{{ t }}</span>
                  </div>
                  <div class="sc-props">
                    <div class="sc-prop">
                      <div class="sc-prop-lbl">入口链接</div>
                      <div class="sc-prop-val mono-num">{{ d.url_count }} 个</div>
                    </div>
                    <div class="sc-prop">
                      <div class="sc-prop-lbl">关联采集源</div>
                      <div class="sc-prop-val mono-num">{{ d.linked_source_count }} 个</div>
                    </div>
                  </div>
                  <div class="sc-footer">
                    <div class="sc-metric">
                      <div class="sc-metric-lbl">最近抓取</div>
                      <div class="sc-lastrow">
                        <span class="sc-run-tag" :class="runState(d).k" :title="lastRunTip(d)">{{ runState(d).label }}</span>
                        <span v-if="runState(d).when" class="sc-last-time">{{ runState(d).when }}</span>
                      </div>
                    </div>
                    <div class="sc-metric sc-metric-right">
                      <div class="sc-metric-lbl">最近更新</div>
                      <div class="sc-last-time">{{ fmt(d.updated_at) }}</div>
                    </div>
                  </div>
                </div>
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

      <!-- 层内表格：不分页 —— 进层已经收窄了范围，再翻页会把二级分组切断 -->
      <div v-show="innerView === 'table'">
      <div class="card">
        <div class="table-wrap">
          <table class="src-table">
            <thead>
              <tr>
                <th style="width:34px"><input type="checkbox" :checked="allChecked" @change="toggleAll" /></th>
                <th>站点</th>
                <th>主域名</th>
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
              <tr v-for="d in filtered" :key="d.id" class="row-click" @click="ui.openDsDetail(d.id)">
                <td @click.stop><input type="checkbox" :value="d.id" v-model="sel" /></td>
                <td>
                  <div class="src-name">
                    <span class="nm ds-name" :title="d.name">{{ d.name }}</span>
                  </div>
                </td>
                <td class="muted dom" :title="d.domain">{{ d.domain }}</td>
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
              <tr v-if="!filtered.length">
                <td colspan="11" class="empty-state empty-cell">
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
      </div>
    </div>

    <!-- 底部批量操作栏（保留真实批量启停/删除 + 防双击） -->
    <div v-if="sel.length" class="batch-bar" :class="{ disabled: dsStore.loading }">
      <span class="hint">已选 <strong class="mono-num">{{ sel.length }}</strong> 个站点</span>
      <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(true)"><span v-if="batchBusy" class="spinner"></span>批量启用</button>
      <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(false)"><span v-if="batchBusy" class="spinner"></span>批量停用</button>
      <button v-if="dsStore.canWrite" class="btn btn-ghost btn-sm" :disabled="exportBusy" @click="exportSelected"><span v-if="exportBusy" class="spinner"></span>导出所选</button>
      <button v-if="dsStore.canWrite" class="btn btn-danger btn-sm" :class="{ 'arm-on': armed === 'batch' }" :disabled="batchBusy" @click="batchRemove"><span v-if="batchBusy" class="spinner"></span><span v-if="armed === 'batch'" class="arm-txt">确认删除</span><template v-else>批量删除</template></button>
      <button class="btn btn-ghost btn-sm" @click="sel = []">取消选择</button>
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
onMounted(() => window.addEventListener('keydown', onKeydown))
onUnmounted(() => window.removeEventListener('keydown', onKeydown))
/* 分类筛选改成别的文件夹时退出：留着会和 openFolder 互相打架（筛「新闻」却站在「政务」里） */
watch(cat, v => { if (openFolder.value && v && v !== openFolder.value) openFolder.value = '' })
const folderGroups = computed(() => {
  const map = new Map()  // top → Map(sub → sites[])
  for (const d of filtered.value) {
    const { top, sub } = catParts(d.category)
    if (!map.has(top)) map.set(top, new Map())
    const subs = map.get(top)
    if (!subs.has(sub)) subs.set(sub, [])
    subs.get(sub).push(d)
  }
  return [...map.entries()]
    .sort(([a], [b]) => (a === UNGROUPED ? 1 : b === UNGROUPED ? -1 : byZh(a, b)))
    .map(([top, subs]) => {
      const ordered = [...subs.entries()]
        .sort(([a], [b]) => (a === '' ? 1 : b === '' ? -1 : byZh(a, b)))
        .map(([sub, sites]) => ({ key: sub, sites }))
      const flat = ordered.flatMap(s => s.sites)
      // 收起态预览：网格里的文件夹卡不能只有一行标题（否则是一排细条），
      // 露几个站名让它读起来像「装着东西的卡」
      // 预览取 3 个：chip 半宽两列排布，3 个 + 「+N」正好两行，收起态的卡高矮才齐
      return { key: top, count: flat.length, subs: ordered, preview: flat.slice(0, 3).map(d => d.name) }
    })
})
/* 已经在某个文件夹里时，那一层的二级分组（subs 已随 filtered 过滤过）。
   层内不分页：进层的意义就是把范围收窄，再翻页反而把二级分组切断 */
const openGroup = computed(() =>
  openFolder.value ? folderGroups.value.find(g => g.key === openFolder.value) || null : null)

/* 懒加载目标：文件夹墙上只有站名 chip、没有「最近抓取」，根级一个接口都不打；
   进了层才拉这一层的全部站点 */
const enrichTargets = computed(() =>
  openGroup.value ? openGroup.value.subs.flatMap(s => s.sites) : [])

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

/* 批量导出（后端生成整表 CSV，admin+；失败 toast 已由 store 承接，此处只复位 busy） */
async function doExport() {
  exportBusy.value = true
  try { await dsStore.exportSites('csv') } catch { /* 已在 store 内 toast */ }
  finally { exportBusy.value = false }
}

/* 导出所选站点（勾选 → 底部批量栏，复用整表导出端点 + ids 子集；admin+） */
async function exportSelected() {
  if (!sel.value.length) return
  exportBusy.value = true
  try { await dsStore.exportSites('csv', sel.value) } catch { /* 已在 store 内 toast */ }
  finally { exportBusy.value = false }
}

/* ── 最近抓取：站点 → 关联采集源 → 全局 runs 缓存 join（真实 best-effort，无新接口） ── */
const sourcesCache = ref({})   // dsId → linked sources 数组
const enrichState = ref({})    // dsId → true 加载中 | false 已结束
const RUN_LABEL = { success: '成功', error: '失败', running: '运行中', cancelled: '已取消', paused: '已暂停', partial: '部分采集', empty: '未采集到' }

function enrichCurrent() {
  for (const d of enrichTargets.value) {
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
  () => enrichTargets.value.map(d => d.id).join(','),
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
  return r ? `trigger=${r.trigger} 抓取 ${r.fetched} 产出 ${r.produced}` : '关联采集源暂无运行记录'
}
function runTone(d) {
  const r = lastRun(d)
  if (!r) return ''
  return 'run-' + (r.status || '')
}
/* 分类色板 tone：走共享 utils/tone.js（站点/采集源两页同源，未知/空分类回落 other） */
function catTone(d) { return categoryTone(d.category) }

/* 卡片「最近抓取」状态标签：绿=正常 / 紫=运行中 / 橙=异常 / 灰=未抓取·已终止
   （仅小标签着色；卡面统一磨砂白 + data-tone 分类轻点缀：顶部渐变带与分类 chip） */
function runState(d) {
  const st = enrichState.value[d.id]
  if (st === true) return { k: 'busy', label: '检测中…', when: '' }
  const r = lastRun(d)
  if (!r) return { k: 'none', label: '未抓取', when: '' }
  // partial/empty 必须显式列出：漏掉会走 `|| ['none','—']` 静默显示成「—」，看不出抓了什么
  const M = { success: ['ok', '正常'], running: ['running', '运行中'], error: ['err', '异常'], cancelled: ['cancelled', '已终止'], paused: ['paused', '已暂停'], partial: ['partial', '部分采集'], empty: ['empty', '未采集到'] }
  const pair = M[r.status] || ['none', '—']
  return { k: pair[0], label: pair[1], when: fmt(r.finished_at || r.started_at) }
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
