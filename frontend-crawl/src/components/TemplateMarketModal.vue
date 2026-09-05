<template>
  <div class="modal-overlay" v-escape="close" @click.self="close">
    <div class="modal-box wide" role="dialog" aria-modal="true" aria-label="模板市场">
      <div class="modal-header">
        <span class="modal-title">模板市场</span>
        <span class="muted" style="font-size:12px;margin-left:6px">
          {{ store.isTemplateManager ? '内置只读 · 自定义模板可编辑/复制/删除，选中后回填建源表单' : '预置采集源结构预设 —— 选中后回填表单，填入目标站点即可保存' }}
        </span>
        <div class="spacer"></div>
        <button v-if="store.isTemplateManager" class="btn btn-primary btn-sm" @click="openNew" title="新建自定义模板">
          <span v-html="app.icons.plus"></span> 新建模板
        </button>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="close"><span v-html="app.icons.close"></span></button>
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

        <div v-for="cat in categories" :key="cat" class="tpl-cat">
          <div class="tpl-cat-title">
            {{ cat }}
            <span class="muted" style="font-weight:400;letter-spacing:0">{{ byCategory(cat).length }} 个</span>
          </div>
          <div class="tpl-grid">
            <div v-for="t in byCategory(cat)" :key="t.id" class="tpl-card" @click="useTemplate(t)">
              <div class="tpl-head">
                <b>{{ t.name }}</b>
                <span class="tag" :style="typePill(t.source.type)">{{ TYPE_LABEL[t.source.type] || t.source.type }}</span>
                <span v-if="t.builtin !== undefined" class="tag" :style="originPill(t.builtin)">{{ t.builtin ? '内置' : '自定义' }}</span>
              </div>
              <p class="tpl-desc">{{ t.description }}</p>
              <div class="tpl-meta mono" v-if="t.source.parse && t.source.parse.selector">
                条目 <code>{{ t.source.parse.selector }}</code>
              </div>
              <div class="tpl-meta mono" v-if="t.source.parse && t.source.parse.content_selector">
                正文 <code>{{ t.source.parse.content_selector }}</code>
              </div>
              <div class="tpl-hint" v-if="t.hint">
                <span v-html="app.icons.alert" style="opacity:.6;margin-right:4px;vertical-align:-2px"></span>{{ t.hint }}
              </div>
              <div class="tpl-foot">
                <div v-if="store.isTemplateManager && !t.builtin" style="display:flex;gap:6px;margin-right:auto;align-items:center">
                  <button class="btn btn-sm" title="编辑名称/说明/结构" @click.stop="openEdit(t)"><span v-html="app.icons.edit" style="opacity:.8"></span> 编辑</button>
                  <button class="btn btn-sm" title="复制一份自定义（可改后保存为另一模板）" @click.stop="dup(t)"><span v-html="app.icons.plus" style="opacity:.8"></span> 复制</button>
                  <button class="btn btn-sm hover-red" :class="{ 'arm-on': armed === t.id }" :title="armed === t.id ? '再次点击确认删除' : '删除（被采集源/入口链接引用时会被拦）'" @click.stop="del(t)"><span v-if="armed === t.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash" style="opacity:.8"></span></button>
                </div>
                <button class="btn btn-primary btn-sm" @click.stop="useTemplate(t)">
                  <span v-html="app.icons.plus"></span> 使用此模板
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
      <div class="modal-footer">
        <button class="btn btn-primary" @click="directNew"><span v-html="app.icons.plus"></span> 直接新建（不用模板）</button>
        <div class="spacer"></div>
        <button class="btn" @click="close">取消</button>
      </div>
    </div>

    <!-- 嵌套编辑器（admin）：新建/编辑自定义模板，LIFO Esc 栈保证只关最顶层 -->
    <TemplateEditModal v-if="editor !== null" :item="editor && !editor.builtin ? editor.item : null"
                       @close="closeEditor" @saved="closeEditor" />
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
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

const categories = computed(() => {
  const seen = []
  for (const t of store.templates) {
    if (!seen.includes(t.category)) seen.push(t.category)
  }
  return seen
})
function byCategory(cat) { return store.templates.filter(t => t.category === cat) }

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

/* ── 自定义模板管理（admin / super_admin，见 store.isTemplateManager）── */
const editor = ref(null)  // null=收起 | {builtin:false,item} = 编辑该用户模板 | {builtin:true} = 新建（空模板）

function openNew() { editor.value = { builtin: true } }
function openEdit(t) { editor.value = { builtin: false, item: t } }
function closeEditor() { editor.value = null }

async function dup(t) {
  try { await store.duplicateTemplate(t.id) }
  catch (e) { app.t(e.message || '复制失败', 'error') }
}

async function del(t) {
  if (!press(t.id)) return  // 两击删除：首击武装，二击才真删（无弹窗/toast）
  try { await store.removeTemplate(t.id) }
  catch (e) { /* 静默：孤儿守卫 409 拦截时模板保留（两击删除无 toast） */ }
}

function close() { emit('close') }
</script>
