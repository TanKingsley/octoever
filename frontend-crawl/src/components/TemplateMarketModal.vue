<template>
  <div class="modal-overlay" v-escape="close" @click.self="close">
    <div class="modal-box wide" role="dialog" aria-modal="true" aria-label="模板市场">
      <div class="modal-header">
        <span class="modal-title">模板市场</span>
        <span class="muted" style="font-size:12px;margin-left:6px">预置采集源结构预设 —— 选中后回填表单，填入目标站点即可保存</span>
        <div class="spacer"></div>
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
          <div class="tpl-cat-title">{{ cat }}</div>
          <div class="tpl-grid">
            <div v-for="t in byCategory(cat)" :key="t.id" class="tpl-card" @click="useTemplate(t)">
              <div class="tpl-head">
                <b>{{ t.name }}</b>
                <span class="tag" :style="typePill(t.source.type)">{{ TYPE_LABEL[t.source.type] || t.source.type }}</span>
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
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, TYPE_LABEL } from '../stores/sources.js'
import { useUiStore } from '../stores/ui.js'

const emit = defineEmits(['close'])
const app = useAppStore()
const store = useSourceStore()
const ui = useUiStore()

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

function close() { emit('close') }
</script>
