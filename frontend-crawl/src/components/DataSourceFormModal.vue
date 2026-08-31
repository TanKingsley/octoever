<template>
  <div class="modal-overlay" v-escape="close" @click.self="close">
    <div class="modal-box compact" role="dialog" aria-modal="true" aria-label="{{ isEdit ? '编辑站点' : '新建站点' }}">
      <div class="modal-header">
        <span class="modal-title">{{ isEdit ? '编辑站点' : '新建站点' }}</span>
        <span class="muted" style="font-size:12px;margin-left:6px">站点资产台账：主域名 + 业务元数据 + 入口链接</span>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="close"><span v-html="app.icons.close"></span></button>
      </div>
      <div class="modal-body modal-scroll">
        <div class="form-card">
          <div class="form-card-head"><span class="num">①</span><b>基础信息</b></div>
          <div class="form-card-body">
            <div class="form-grid">
              <div class="form-group full">
                <label class="form-label"><span>站点名称 <span class="req">*</span></span></label>
                <input class="form-input" v-model="form.name" placeholder="如：XX 省公安厅官网" />
              </div>
              <div class="form-group full">
                <label class="form-label">
                  <span>主域名 <span class="req">*</span></span>
                  <span v-if="isEdit && linkedCount" class="sens-tag" title="存在关联采集源，主域名不可修改">已被引用</span>
                </label>
                <input class="form-input" :disabled="isEdit && linkedCount" v-model="form.domain"
                       placeholder="如：gov.cn 或 https://www.gov.cn/" />
                <div class="form-hint" v-if="isEdit && linkedCount">该站点存在关联采集源，主域名不可修改（请先解除关联）</div>
              </div>
              <div class="form-group full">
                <label class="chk-row"><input type="checkbox" v-model="form.enabled" />
                  启用 <span class="form-hint" style="display:inline;margin-left:8px">停用后：新建采集源不可归属，已有采集源可继续执行</span>
                </label>
              </div>
            </div>
          </div>
        </div>

        <div class="form-card">
          <div class="form-card-head"><span class="num">②</span><b>业务属性</b></div>
          <div class="form-card-body">
            <div class="form-grid">
              <div class="form-group">
                <label class="form-label"><span>业务分类 <span class="req">*</span></span></label>
                <select class="form-select" v-model="form.category">
                  <option v-for="c in CATEGORIES" :key="c" :value="c">{{ c }}</option>
                </select>
              </div>
              <div class="form-group">
                <label class="form-label"><span>标签</span><span class="form-hint" style="font-weight:400">逗号分隔</span></label>
                <input class="form-input" v-model="tagsText" placeholder="如：反诈, 政务公开, 数据要闻" />
              </div>
            </div>
          </div>
        </div>

        <div class="form-card">
          <div class="form-card-head"><span class="num">③</span><b>备注</b></div>
          <div class="form-card-body">
            <div class="form-grid">
              <div class="form-group full">
                <label class="form-label"><span>简介</span></label>
                <textarea class="form-textarea" rows="2" v-model="form.description" placeholder="一句话介绍该站点…"></textarea>
              </div>
              <div class="form-group full">
                <label class="form-label"><span>站点备注</span></label>
                <textarea class="form-textarea" rows="3" v-model="form.site_remark"
                          placeholder="运维备注：账号依赖、登录方式、更新频率等…"></textarea>
              </div>
            </div>
          </div>
        </div>
      </div>
      <div class="modal-footer">
        <div class="spacer"></div>
        <button class="btn" :disabled="saving" @click="close">取消</button>
        <button class="btn btn-primary" :disabled="saving" @click="submit">
          <span v-if="saving" class="spinner"></span>{{ isEdit ? '保存' : '创建' }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useDataSourceStore, CATEGORIES } from '../stores/dataSources.js'

const props = defineProps({ ds: { type: Object, default: null } })
const emit = defineEmits(['close', 'saved'])
const app = useAppStore()
const dsStore = useDataSourceStore()

const isEdit = computed(() => !!(props.ds && props.ds.id))
const linkedCount = computed(() => (props.ds && props.ds.linked_source_count) || 0)
const form = ref(blank())
const tagsText = ref('')
const saving = ref(false)  // A5 防双击：保存中禁用提交按钮，防重复创建

function blank() {
  return { name: '', domain: '', category: '其他', tags: [], description: '', site_remark: '', enabled: true }
}

function reset() {
  const d = props.ds
  if (d && d.id) {
    form.value = {
      name: d.name || '', domain: d.domain || '', category: d.category || '其他',
      tags: (d.tags || []).slice(), description: d.description || '',
      site_remark: d.site_remark || '', enabled: !!d.enabled,
    }
    tagsText.value = form.value.tags.join(', ')
  } else {
    form.value = blank()
    tagsText.value = ''
  }
}
watch(() => props.ds, () => reset(), { immediate: true })

/* 标签输入「逗号分隔」↔ 数组双向同步（中英文逗号都认） */
watch(tagsText, v => {
  form.value.tags = v.split(/[,，]/).map(s => s.trim()).filter(Boolean)
})

function close() { emit('close') }

async function submit() {
  if (!form.value.name.trim()) { app.t('站点名称不能为空', 'error'); return }
  if (!form.value.domain.trim()) { app.t('主域名不能为空', 'error'); return }
  saving.value = true
  try {
    await dsStore.saveDataSource({ ...form.value }, isEdit.value ? props.ds.id : '')
    emit('saved')
  } catch (e) { app.t(e.message, 'error') }
  finally { saving.value = false }
}
</script>
