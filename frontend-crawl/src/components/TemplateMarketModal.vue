<template>
  <div class="modal-overlay" v-escape="close" @click.self="close">
    <div class="modal-box wide" role="dialog" aria-modal="true" aria-label="模板市场">
      <div class="modal-header tpl-hd">
        <div class="tpl-hd-l">
          <div class="modal-title">模板市场</div>
          <div class="tpl-hd-s">
            {{ store.isSuper
              ? '内置为全局预设，可编辑/删除（改版对所有租户生效）；自定义模板可编辑/复制/删除'
              : store.isTemplateManager
                ? '内置全局预设仅平台超管可改 · 自定义模板可编辑/复制/删除'
                : '预置采集源结构预设 —— 点选模板回填表单，填入目标站点即可保存' }}
          </div>
        </div>
        <div class="tpl-hd-r">
          <button v-if="store.isTemplateManager" class="btn btn-primary btn-sm" @click="openNew" title="新建自定义模板">
            <span v-html="app.icons.plus"></span> 新建模板
          </button>
          <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="close"><span v-html="app.icons.close"></span></button>
        </div>
      </div>
      <div class="modal-body modal-scroll">
        <!-- G2.4 错误态与空态区分：加载失败 → 错误信息 + 重试；确实空目录才是「暂无模板」 -->
        <div v-if="store.templatesErr" class="empty-state" style="padding:30px 0">
          <div class="icon" v-html="app.icons.alert"></div>
          <h3>模板目录加载失败</h3>
          <p>{{ store.templatesErr }}</p>
          <button class="btn btn-ghost btn-sm" @click="store.loadTemplates()"><span v-html="app.icons.refresh"></span> 重试</button>
        </div>
        <div v-else-if="!store.templates.length" class="empty-state" style="padding:30px 0">
          <div class="icon" v-html="app.icons.database"></div>
          <h3>暂无模板</h3>
          <p>模板市场目录为空，可直接手动新建采集源。</p>
        </div>

        <!-- 布局均衡化：目录稀疏时不再按分类分节出半空行 → 顶部「分类 chip 筛选」+ 下方单网格流式铺满 -->
        <template v-else>
          <div class="tpl-filters">
            <button v-for="c in catList" :key="c.v || '_all'" class="tpl-chip" :class="{ active: activeCat === c.v }"
                    @click="activeCat = c.v">
              {{ c.label }}<span class="n">{{ c.n }}</span>
            </button>
          </div>
          <div v-if="!shown.length" class="empty-state" style="padding:24px 0">
            <p>该分类暂无模板。</p>
          </div>
          <div class="tpl-grid">
            <div v-for="t in shown" :key="t.id" class="tpl-card" :title="t.name + '：' + t.description" @click="useTemplate(t)">
              <div class="tpl-kicker">{{ t.category }}</div>
              <div class="tpl-head">
                <b class="tpl-name">{{ t.name }}</b>
                <span class="tpl-pills">
                  <span class="tag" :style="typePill(t.source.type)">{{ TYPE_LABEL[t.source.type] || t.source.type }}</span>
                  <span v-if="t.builtin !== undefined" class="tag" :style="originPill(t.builtin)">{{ t.builtin ? '内置' : '自定义' }}</span>
                  <span v-if="store.isSuper && t.overridden" class="tag tpl-tag-mut" title="平台超管已全局改版此预设（对所有租户生效）">已改版</span>
                </span>
              </div>
              <p class="tpl-desc">{{ t.description }}</p>
              <div class="tpl-meta mono" v-if="t.source.parse && t.source.parse.selector">
                <span class="k">条目</span><code :title="t.source.parse.selector">{{ t.source.parse.selector }}</code>
              </div>
              <div class="tpl-meta mono" v-if="t.source.parse && t.source.parse.content_selector">
                <span class="k">正文</span><code :title="t.source.parse.content_selector">{{ t.source.parse.content_selector }}</code>
              </div>
              <div class="tpl-hint" v-if="t.hint">
                <span v-html="app.icons.alert" style="opacity:.6;margin-right:4px;vertical-align:-2px"></span>{{ t.hint }}
              </div>
              <div class="tpl-foot">
                <!-- 管理者三键统一；内置全局预设：超管可编辑/删除（全局改版/隐藏），admin 置灰只读、复制可用（复制后即成自定义副本） -->
                <div v-if="store.isTemplateManager" class="tpl-ops">
                  <button class="btn btn-sm" :class="{ ro: isLocked(t) }"
                          :title="editTitle(t)"
                          @click.stop="canMutate(t) && openEdit(t)"><span v-html="app.icons.edit" style="opacity:.8"></span> 编辑</button>
                  <button class="btn btn-sm" :title="t.builtin ? '内置模板可复制成自定义副本，随后可编辑/删除' : '复制一份自定义（可改后保存为另一模板）'" @click.stop="dup(t)"><span v-html="app.icons.plus" style="opacity:.8"></span> 复制</button>
                  <button class="btn btn-sm" :class="{ 'hover-red': canMutate(t), ro: isLocked(t), 'arm-on': canMutate(t) && armed === t.id }"
                          :title="delTitle(t)"
                          @click.stop="canMutate(t) && del(t)"><span v-if="canMutate(t) && armed === t.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash" style="opacity:.8"></span></button>
                </div>
                <button class="btn btn-primary btn-sm" @click.stop="useTemplate(t)">
                  <span v-html="app.icons.plus"></span> 使用此模板
                </button>
              </div>
            </div>
          </div>
        </template>
      </div>
      <div class="modal-footer">
        <button class="btn btn-primary" @click="directNew"><span v-html="app.icons.plus"></span> 直接新建（不用模板）</button>
        <div class="spacer"></div>
        <button class="btn" @click="close">取消</button>
      </div>
    </div>

    <!-- 嵌套编辑器（admin/super）：新建（item=null）或编辑自定义/内置模板，LIFO Esc 栈保证只关最顶层 -->
    <TemplateEditModal v-if="editor !== null" :item="editor ? editor.item : null"
                       @close="closeEditor" @saved="closeEditor" />
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, TYPE_LABEL } from '../stores/sources.js'
import { useUiStore } from '../stores/ui.js'
import { useArmConfirm } from '../utils/arm.js'
import TemplateEditModal from './TemplateEditModal.vue'

const emit = defineEmits(['close'])
const app = useAppStore()
const store = useSourceStore()
const ui = useUiStore()
/* 两击删除（v0.38.3）：模板删除首击武装红钮「确认删除」，二击才删；无弹窗/toast */
const { armed, press } = useArmConfirm()

/* 布局均衡化：单网格 + 顶部分类 chip 筛选。catList 按目录首见顺序排（「全部」在前，各带计数） */
const activeCat = ref(null)  // null = 全部
const catList = computed(() => {
  const counts = new Map()
  for (const t of store.templates) counts.set(t.category, (counts.get(t.category) || 0) + 1)
  return [{ v: null, label: '全部', n: store.templates.length },
          ...[...counts.entries()].map(([cat, n]) => ({ v: cat, label: cat, n }))]
})
const shown = computed(() => activeCat.value === null ? store.templates : store.templates.filter(t => t.category === activeCat.value))
/* 目录刷新后若原选中分类已不存在 → 落回「全部」 */
watch(catList, list => { if (activeCat.value && !list.some(c => c.v === activeCat.value)) activeCat.value = null })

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
function originPill(builtin) {
  return builtin
    ? { background: 'var(--c-surface-alt)', color: 'var(--c-text-muted)', borderColor: 'transparent' }
    : { background: 'var(--c-success-light)', color: 'var(--c-success)', borderColor: 'transparent' }
}

/* 使用模板：关掉模板市场 → 打开新建表单（template 回填结构，种子/域名留空待填） */
function useTemplate(t) {
  ui.close()
  ui.open('form', { template: t })
}

/* 不用模板直接新建 → 简单模式（E3 两级界面，粘 URL → 自动识别 → 保存） */
function directNew() {
  ui.close()
  ui.open('form')
}

/* ── 模板管理（admin / super_admin，见 store.isTemplateManager）── */
/* 内置 = 平台全局预设：超管（store.isSuper）可编辑/删除（对全租户生效），admin 置灰只读、仅可复制。 */
const editor = ref(null)  // null=收起 | {item:null} = 新建（空模板） | {item:t} = 编辑该模板（内置或自定义均可）

function openNew() { editor.value = { item: null } }
function openEdit(t) { editor.value = { item: t } }
function closeEditor() { editor.value = null }

/* 卡片动作门控：admin 打内置 → 只读置灰（tooltip 见 editTitle/delTitle）；超管打内置 → 全局改版/隐藏 */
function isLocked(t) { return !!t.builtin && !store.isSuper }
function canMutate(t) { return !t.builtin || store.isSuper }

function editTitle(t) {
  if (!t.builtin) return '编辑名称/说明/结构'
  return store.isSuper
    ? '编辑全局内置预设 —— 保存后对所有租户模板市场生效'
    : '内置为全局预设，仅平台超管可改/删 —— 复制一份后即可编辑'
}
function delTitle(t) {
  if (t.builtin && !store.isSuper) return '内置为全局预设，仅平台超管可改/删'
  if (armed.value === t.id) return '再次点击确认删除（' + (t.builtin ? '全租户市场隐藏此预设' : '永久删除此模板') + '）'
  return t.builtin
    ? '删除全局内置预设（全租户市场隐藏；被采集源/入口链接引用时会被拦）'
    : '删除（被采集源/入口链接引用时会被拦）'
}

async function dup(t) {
  try { await store.duplicateTemplate(t.id) }
  catch (e) { app.t(e.message || '复制失败', 'error') }
}

async function del(t) {
  if (!press(t.id)) return  // 两击删除：首击武装，二击才真删（无弹窗/toast）
  try { await store.removeTemplate(t.id) }
  catch (e) {
    // 内置为全局操作（可能被全租户引用 409 拦），失败弹错避免「点两下没反应」；自定义卡保持原静默
    if (t.builtin) app.t(e.message || '删除失败', 'error')
  }
}

function close() { emit('close') }
</script>
