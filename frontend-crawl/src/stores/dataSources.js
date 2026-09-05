/* 站点档案 store —— 站点资产台账（E1 术语收敛：UI 称「站点档案」/「站点」，不再用「数据源」）。
   此处「站点」= 台账（sds_*，主域名/分类/标签/入口链接），
   与既有 NL2SQL 落库数据源（/admin/datasources，ds_*，output.datasource_id）语义不同。
   写操作 catch + toast 浮出后端守卫文案（400 业务失败：删除保护/主域名重复/被引用等）。
   例外：删除类操作（removeDataSource/removeUrl）两击确认即反馈，成功/守卫拦截一律静默无 toast。 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useAppStore } from './app.js'

export const CATEGORIES = ['新闻', '媒体', '农业', '经济', '金融', '政务', '科技', '教育', '医疗', '行业论坛', '电商', '其他']

export const URL_TYPE_LABEL = { home: '首页', list: '列表页', detail: '详情页', topic: '专题页', api: 'API' }

export const useDataSourceStore = defineStore('dataSources', () => {
  const app = useAppStore()
  const dataSources = ref([])
  const loading = ref(false)
  const booted = ref(false)  // 首次 loadDataSources 完成标记（驾驶舱空态判定用）

  const role = localStorage.getItem('nl2sql_role') || 'viewer'
  const isSuper = computed(() => role === 'super_admin')
  const isAdmin = computed(() => ['admin', 'super_admin'].includes(role))
  const canWrite = computed(() => isAdmin.value)

  /* 站点列表（静默加载：首次无数据不打扰；驾驶舱菜单 badge 同步）。
     loading 置位让列表页刷新按钮 spinner/禁用、批量栏 .disabled 生效（A2 修复）。 */
  async function loadDataSources() {
    loading.value = true
    try {
      const r = await app.api('/api/v1/crawl/data-sources', { _silent: true })
      dataSources.value = await r.json()
    } catch { /* 静默 */ }
    finally { loading.value = false; booted.value = true }
  }

  async function loadDataSource(id) {
    const r = await app.api('/api/v1/crawl/data-sources/' + id)
    return r.json()
  }

  async function loadLinkedSources(id) {
    const r = await app.api('/api/v1/crawl/data-sources/' + id + '/sources')
    return r.json()
  }

  async function saveDataSource(payload, id = '') {
    const r = id
      ? await app.api('/api/v1/crawl/data-sources/' + id, { method: 'PUT', body: payload })
      : await app.api('/api/v1/crawl/data-sources', { method: 'POST', body: payload })
    const j = await r.json()
    app.t(id ? '站点已保存' : '站点已创建')
    await loadDataSources()
    return j
  }

  async function removeDataSource(id) {
    try {
      await app.api('/api/v1/crawl/data-sources/' + id, { method: 'DELETE' })
      await loadDataSources()
      return true
    } catch (e) {
      return false  // 两击删除：守卫拦截静默，卡片保留（无 toast，删除确认即反馈）
    }
  }

  async function toggleDataSource(ds) {
    try {
      await app.api('/api/v1/crawl/data-sources/' + ds.id, { method: 'PUT', body: { enabled: !ds.enabled } })
      app.t(ds.enabled ? '已停用站点' : '已启用站点')
      await loadDataSources()
    } catch (e) {
      app.t(e.message, 'error')
    }
  }

  /* B 轮：站点访问风控（access 块 = 已归属采集源的全站传输唯一权威）。
     proxy/proxies 置空 = 保持不变（后端空值保留），表单存空键跳过。
     返回脱敏后的更新站点（含 health 暂停态）。 */
  async function saveSiteAccess(id, access = {}) {
    try {
      const body = { ...(access || {}) }
      if (!body.proxy) delete body.proxy
      if (!body.proxies || !body.proxies.length) delete body.proxies
      const r = await app.api('/api/v1/crawl/data-sources/' + id + '/access', { method: 'PUT', body })
      const j = await r.json()
      app.t('站点访问风控已保存')
      await loadDataSources()
      return j
    } catch (e) {
      app.t(e.message, 'error')
      throw e
    }
  }

  /* B 轮：超管手动恢复被站点级反爬暂停的站点（清 access.health 暂停态，POST /data-sources/{id}/resume） */
  async function resumeSite(id) {
    try {
      const r = await app.api('/api/v1/crawl/data-sources/' + id + '/resume', { method: 'POST' })
      const j = await r.json()
      app.t('站点已恢复抓取')
      await loadDataSources()
      return j
    } catch (e) {
      app.t(e.message, 'error')
      throw e
    }
  }

  /* 批量导入站点：返回 {added, skipped, errors} 供弹窗展示失败行 */
  async function batchImportSources(text) {
    const r = await app.api('/api/v1/crawl/data-sources/batch-import', { method: 'POST', body: { text } })
    const j = await r.json()
    app.t(`批量导入完成：新增 ${j.added}，跳过 ${j.skipped}，失败 ${j.errors.length}`,
          j.errors.length ? 'warning' : 'success')
    await loadDataSources()
    return j
  }

  /* ── 入口链接 ── */

  async function saveUrl(dsId, payload, urlId = '') {
    const r = urlId
      ? await app.api(`/api/v1/crawl/data-sources/${dsId}/urls/${urlId}`, { method: 'PUT', body: payload })
      : await app.api(`/api/v1/crawl/data-sources/${dsId}/urls`, { method: 'POST', body: payload })
    const j = await r.json()
    app.t(urlId ? '入口链接已保存' : '入口链接已添加')
    await loadDataSources()
    return j
  }

  async function removeUrl(dsId, url) {
    try {
      await app.api(`/api/v1/crawl/data-sources/${dsId}/urls/${url.id}`, { method: 'DELETE' })
      await loadDataSources()
      return true
    } catch (e) {
      return false  // 两击删除：守卫拦截静默，行保留（无 toast）
    }
  }

  async function toggleUrl(dsId, url) {
    try {
      await app.api(`/api/v1/crawl/data-sources/${dsId}/urls/${url.id}`, { method: 'PUT', body: { enabled: !url.enabled } })
      app.t(url.enabled ? '已停用入口链接' : '已启用入口链接')
      await loadDataSources()
    } catch (e) {
      app.t(e.message, 'error')
    }
  }

  /* 向导保存用：按差异静默同步入口链接（对 existing 与 links 做增删改 diff）。
     links=当前表单行[{id?, url, url_desc, url_type, enabled}]；existing=原站点 urls（含 id）。
     单条失败不中断，全部完成后统一 reload；返回失败明细 [{url, reason}] 供 toast 承接。 */
  async function syncUrls(dsId, links, existing = []) {
    const failures = []
    const cur = links || []
    const byId = new Map(existing.map(u => [u.id, u]))
    const keep = new Set(cur.filter(u => u.id).map(u => u.id))

    async function call(payload, urlId = '') {
      try {
        const r = urlId
          ? await app.api(`/api/v1/crawl/data-sources/${dsId}/urls/${urlId}`, { method: 'PUT', body: payload, _silent: true })
          : await app.api(`/api/v1/crawl/data-sources/${dsId}/urls`, { method: 'POST', body: payload, _silent: true })
        return r && r.ok
      } catch (e) {
        failures.push({ url: payload.url || '', reason: e.message || '请求失败' })
        return false
      }
    }

    for (const u of cur) {
      // v0.35 模板血缘 + 备注：行对象带 template_id/remark 一并上送；归一 ||'' 防带血缘存量行被抹
      const body = { url: (u.url || '').trim(), url_desc: u.url_desc || '', url_type: u.url_type || 'list',
                     enabled: u.enabled !== false, template_id: (u.template_id || '').trim(), remark: (u.remark || '').trim() }
      if (!body.url) { failures.push({ url: '', reason: '种子 URL 为空' }); continue }
      const old = byId.get(u.id)
      if (u.id && old) {
        if (old.url !== body.url || (old.url_desc || '') !== body.url_desc || (old.url_type || '') !== body.url_type
            || !!old.enabled !== !!body.enabled || (old.template_id || '') !== body.template_id || (old.remark || '') !== body.remark) {
          await call(body, u.id)
        }
      } else {
        await call(body)
      }
    }
    for (const old of existing) {
      if (!keep.has(old.id)) {
        try {
          const r = await app.api(`/api/v1/crawl/data-sources/${dsId}/urls/${old.id}`, { method: 'DELETE', _silent: true })
          if (!r || !r.ok) failures.push({ url: old.url, reason: '删除失败' })
        } catch (e) {
          failures.push({ url: old.url, reason: e.message || '删除失败' })
        }
      }
    }

    await loadDataSources()
    return failures
  }

  /* 批量导入入口链接：返回 {added, skipped, errors} 供弹窗展示失败行 */
  async function batchImportUrls(dsId, { text, url_type, enabled }) {
    const r = await app.api(`/api/v1/crawl/data-sources/${dsId}/urls/batch`,
                            { method: 'POST', body: { text, url_type, enabled } })
    const j = await r.json()
    app.t(`链接导入完成：新增 ${j.added}，跳过 ${j.skipped}，失败 ${j.errors.length}`,
          j.errors.length ? 'warning' : 'success')
    await loadDataSources()
    return j
  }

  /* 批量导出站点台账（后端生成 CSV/XLSX → fetch→blob→下载，Bearer 鉴权；admin+）。
     与「批量导入」互为镜像。成功不 toast（文件本身即反馈）；失败 toast 并 rethrow。 */
  async function exportSites(fmt = 'csv') {
    try {
      const res = await app.api('/api/v1/crawl/data-sources/export?format=' + fmt, { _silent: true })
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = 'sites_' + new Date().toISOString().slice(0, 10) + '.' + fmt
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
      return true
    } catch (e) {
      app.t(e.message || '导出失败', 'error')
      throw e
    }
  }

  return {
    dataSources, loading, booted,
    isAdmin, isSuper, canWrite,
    loadDataSources, loadDataSource, loadLinkedSources,
    saveDataSource, removeDataSource, toggleDataSource, batchImportSources, exportSites,
    saveUrl, removeUrl, toggleUrl, batchImportUrls, syncUrls,
    saveSiteAccess, resumeSite,
  }
})
