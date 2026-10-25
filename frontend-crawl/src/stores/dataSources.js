/* 站点档案 store —— 站点资产台账（E1 术语收敛：UI 称「站点档案」/「站点」，不再用「数据源」）。
   此处「站点」= 台账（sds_*，主域名/分类/主题词/入口链接），
   与既有 NL2SQL 落库数据源（/admin/datasources，ds_*，output.datasource_id）语义不同。
   写操作：成功一律静默（界面自证：弹窗关闭=已保存、开关翻转=已启停、导入结果面板=已导入）；
   catch + error toast 只承接后端守卫失败文案（400 业务失败：删除保护/主域名重复/越域改写等）。
   删除类操作（removeDataSource/removeUrl）两击确认即反馈，成功/守卫拦截一律静默无 toast。
   注：入口链接的改/删**不再**因「被采集源引用」被守卫拦截 —— 后端改为级联同步引用源的种子，
   结果经响应的 `cascaded_sources` 回传，由调用方（站点档案抽屉）以**行内中性说明**呈现（仍不 toast）。 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useAppStore } from './app.js'
import { lpClean, lpSaveIssues } from '../utils/parseProfile.js'  // v0.50 解析配置编辑形态 → 规范形态（parse_override 写前归一，取代本地 poClean 镜像）
import { saveBlob } from '../utils/download.js'  // 下载统一走它：文件名读服务端 Content-Disposition

export const CATEGORIES = ['新闻', '媒体', '农业', '经济', '金融', '政务', '科技', '教育', '医疗', '行业论坛', '电商', '其他']

export const URL_TYPE_LABEL = { home: '首页', list: '列表页', detail: '详情页', topic: '专题页', api: 'API' }

export const useDataSourceStore = defineStore('dataSources', () => {
  const app = useAppStore()
  const dataSources = ref([])
  const loading = ref(false)
  const booted = ref(false)  // 首次 loadDataSources 完成标记（驾驶舱空态判定用）
  /* v0.47+ 栏目类型（col_type）建议词 = 后端词表（/crawl/col-types，每租户持久化，缺键铺默认种子）。
     打标 datalist / 跨站装配建议读它；链接上自填新值写 URL 后由后端自动并入（此处 saveUrl 后无需单独处理）。 */
  const colTypeVocab = ref([])
  const colTypeVocabLoaded = ref(false)
  /* v0.68 文件夹墙顺序（一级分类名有序名单，租户级持久化）。
     文件夹是对 category 一级段的**派生分组**、不是实体，顺序挂不到站点行上，故单独存一份名单。
     空数组 = 没自定义过（前端全走默认拼音序），不是错误态。 */
  const folderOrder = ref([])
  /* v0.68 文件夹**内**的站点顺序：`{一级分类名: [数据源 id, ...]}`。
     站点虽是实体，但顺序不做成行上的字段（那要动 data_sources 表 + 牵连导出/CSV 往返），
     按文件夹存一份 id 有序名单是纯新增。站点换文件夹后旧 id 自动失效（渲染侧按「命中才排」）。 */
  const siteOrder = ref({})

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

  /* 栏目类型词表：读（viewer）/ 整表保存（admin PUT）/ 改名同步打标（admin POST rename）。
     rename 后端会把已打 old 标的入口链接一并改为 new（单次原子写），返回 { renamed, items }。 */
  async function loadColTypeVocab() {
    try {
      const r = await app.api('/api/v1/crawl/col-types', { _silent: true })
      const j = await r.json()
      colTypeVocab.value = Array.isArray(j && j.items) ? j.items : []
    } catch { /* 静默：无词表也能自由打标 */ }
    finally { colTypeVocabLoaded.value = true }
  }
  async function saveColTypeVocab(items) {
    const r = await app.api('/api/v1/crawl/col-types', { method: 'PUT', body: { items: items || [] } })
    const j = await r.json()
    colTypeVocab.value = Array.isArray(j && j.items) ? j.items : []
    return j
  }
  /* 文件夹顺序：读（viewer，静默——拿不到就用默认序）/ 整表保存（admin）。
     保存写的是**当前真实文件夹全量**名单（见 view 的 commitFolderOrder）⇒ 名单自愈。 */
  async function loadFolderOrder() {
    try {
      const r = await app.api('/api/v1/crawl/data-sources/folder-order', { _silent: true })
      const j = await r.json()
      folderOrder.value = Array.isArray(j && j.items) ? j.items : []
    } catch { /* 静默：拿不到顺序只影响排序，不该拦住整页 */ }
  }
  async function saveFolderOrder(items) {
    const r = await app.api('/api/v1/crawl/data-sources/folder-order',
                             { method: 'PUT', body: { items: items || [] } })
    const j = await r.json()
    folderOrder.value = Array.isArray(j && j.items) ? j.items : []
    return j
  }

  /* 文件夹内站点顺序：读（viewer，静默）/ 保存**某一个文件夹**（admin，后端只替换那一个键）。 */
  async function loadSiteOrder() {
    try {
      const r = await app.api('/api/v1/crawl/data-sources/site-order', { _silent: true })
      const j = await r.json()
      const f = j && j.folders
      siteOrder.value = (f && typeof f === 'object' && !Array.isArray(f)) ? f : {}
    } catch { /* 静默：拿不到顺序只影响排序，不该拦住整页 */ }
  }
  async function saveSiteOrder(folder, items) {
    const r = await app.api('/api/v1/crawl/data-sources/site-order',
                             { method: 'PUT', body: { folder, items: items || [] } })
    const j = await r.json()
    const f = j && j.folders
    siteOrder.value = (f && typeof f === 'object' && !Array.isArray(f)) ? f : {}
    return j
  }

  async function renameColTypeVocab(oldVal, newVal) {
    const r = await app.api('/api/v1/crawl/col-types/rename',
                             { method: 'POST', body: { old: oldVal, new: newVal } })
    const j = await r.json()
    colTypeVocab.value = Array.isArray(j && j.items) ? j.items : []
    return j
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
    await loadDataSources()
    return j
  }

  /* 「文件夹」改名（v0.62）：文件夹是对 category 的派生分组，改名 = 批量改写命中站点的 category。
     oldKey/newKey 都是文件夹键（一级名，或 `一级-二级`）；返回被改写的站点数。
     与其余写动作一致：不做乐观补丁，写完全量重载。不吞异常 —— 调用方要据此停在编辑态报错。 */
  async function renameCategory(oldKey, newKey) {
    const r = await app.api('/api/v1/crawl/data-sources/rename-category', {
      method: 'POST', body: { old: oldKey, new: newKey },
    })
    const j = await r.json()
    await loadDataSources()
    return j.renamed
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
    await loadDataSources()
    return j
  }

  /* ── 入口链接 ── */

  async function saveUrl(dsId, payload, urlId = '') {
    const r = urlId
      ? await app.api(`/api/v1/crawl/data-sources/${dsId}/urls/${urlId}`, { method: 'PUT', body: payload })
      : await app.api(`/api/v1/crawl/data-sources/${dsId}/urls`, { method: 'POST', body: payload })
    const j = await r.json()
    await loadDataSources()
    return j
  }

  /* 删入口链接。成功返回响应体 {status, id, cascaded_sources}（供调用方做级联行内说明）；
     守卫拦截返回 {error}（**不 toast**，两击删除的「行保留」约定不变，但把后端原因交回调用方
     就地说明 —— 级联摘空/其它 400 的文案正是用户唯一能据以行动的信息，静默丢掉等于让用户
     连点两次确认后什么都发生不了、也不知道为什么）。 */
  async function removeUrl(dsId, url) {
    try {
      const r = await app.api(`/api/v1/crawl/data-sources/${dsId}/urls/${url.id}`, { method: 'DELETE' })
      const j = await r.json()
      await loadDataSources()
      return j
    } catch (e) {
      return { error: e.message || '删除失败' }
    }
  }

  async function toggleUrl(dsId, url) {
    try {
      await app.api(`/api/v1/crawl/data-sources/${dsId}/urls/${url.id}`, { method: 'PUT', body: { enabled: !url.enabled } })
      await loadDataSources()
    } catch (e) {
      app.t(e.message, 'error')
    }
  }

  /* 向导保存用：按差异静默同步入口链接（对 existing 与 links 做增删改 diff）。
     links=当前表单行[{id?, url, url_desc, url_type, enabled}]；existing=原站点 urls（含 id）。
     单条失败不中断，全部完成后统一 reload；返回失败明细 [{url, reason}] 供 toast 承接。 */
  /* v0.88 入口链接级渲染覆盖的**前端白名单**（与后端 `_normalize_url_fetch` 逐键同口径）。
     🔴 `render:''` 是合法值（显式关闭）⇒ 只按键归一，⛔ 不剔空串 —— 与 parse 的 lpClean 相反。 */
  function fetchClean(v) {
    const f = (v && typeof v === 'object') ? v : {}
    const out = {}
    if ('render' in f) {
      const r = String(f.render || '').trim().toLowerCase()
      if (r === '' || r === 'playwright') out.render = r
    }
    if ('render_scope' in f) {
      const s = String(f.render_scope || '').trim().toLowerCase()
      if (s === 'all' || s === 'list_only') out.render_scope = s
    }
    return out
  }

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
      // col_type 栏目类型同口径（空串可清除）
      // v0.50 parse_override：行对象可带（台账 Step2 / 详情抽屉共用）；lpClean 剔空归一（含 max_pages/
      // include_*/fields 类型化）→ 空白对象照发，后端 update 空=清除、add 空=不落键；变化判定对归一后
      // 形态做 diff（空白不误触发）。
      const body = { url: (u.url || '').trim(), url_desc: u.url_desc || '', url_type: u.url_type || 'list',
                     enabled: u.enabled !== false, template_id: (u.template_id || '').trim(), remark: (u.remark || '').trim(),
                     col_type: (u.col_type || '').trim(), parse_override: lpClean(u.parse_override),
                     /* v0.88：空对象=清除（后端 update 弹键 / add 不落键），与「继承站点默认」等价 */
                     fetch_override: fetchClean(u.fetch_override) }
      if (!body.url) { failures.push({ url: '', reason: '种子 URL 为空' }); continue }
      // v0.50.1 解析结构自检兜底（调用方一般已前置拦；这里保证任何入口都不把缺参覆盖写进库）
      const it = lpSaveIssues(u.parse_override)
      if (it.length) { failures.push({ url: body.url, reason: it[0] }); continue }
      const old = byId.get(u.id)
      if (u.id && old) {
        if (old.url !== body.url || (old.url_desc || '') !== body.url_desc || (old.url_type || '') !== body.url_type
            || !!old.enabled !== !!body.enabled || (old.template_id || '') !== body.template_id || (old.remark || '') !== body.remark
            || (old.col_type || '') !== body.col_type
            || JSON.stringify(lpClean(old.parse_override)) !== JSON.stringify(body.parse_override)
            || JSON.stringify(fetchClean(old.fetch_override)) !== JSON.stringify(body.fetch_override)) {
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
    await loadDataSources()
    return j
  }

  /* 批量导出站点档案归档包（后端生成 zip → fetch→blob→下载，Bearer 鉴权；admin+）。
     2026-10-08 起**恒定出 zip**（后端 with_urls 默认 1）：sites.csv（站点主体）+ entry_links.csv
     （全部站点的入口链接，每链接一行 + site_name/site_domain 两列归属）+ README.txt。
     ⇒ 产出的 zip 直接回喂本页「批量导入」（importArchive）即可站点 + 入口链接一次还原，
       这就是它与「批量导入」互为镜像的那份文件对。
     成功不 toast（文件本身即反馈）；失败 toast 并 rethrow。
     ids 可给勾选子集（默认空 = 整表，即备份/交接镜像）。 */
  async function exportSites(fmt = 'csv', ids = []) {
    try {
      const q = ids && ids.length ? '&ids=' + ids.join(',') : ''
      const res = await app.api('/api/v1/crawl/data-sources/export?format=' + fmt + q, { _silent: true })
      await saveBlob(res, 'sites_' + new Date().toISOString().slice(0, 10) + '.zip')
      return true
    } catch (e) {
      app.t(e.message || '导出失败', 'error')
      throw e
    }
  }

  /* 回导「站点档案归档包」（zip）：站点 + 入口链接一次导入（POST .../import-archive）。
     语义由后端保证 = **只新增不覆盖**（同主域名的站点行跳过并计入 skipped，但它的入口链接
     照常并进去），前端只负责把结果如实报出来（added/skipped/errors + urls_added/urls_skipped）。
     ⚠️ 走 FormData（字段名 `file`，与后端 `File()` 形参同名）：`api()` 对 FormData **刻意跳过**
     Content-Type —— 手写一个会把 multipart 的 boundary 弄丢。 */
  async function importArchive(file) {
    const form = new FormData()
    form.append('file', file)
    const r = await app.api('/api/v1/crawl/data-sources/import-archive', { method: 'POST', body: form })
    const j = await r.json()
    await loadDataSources()
    return j
  }

  return {
    dataSources, loading, booted,
    colTypeVocab, colTypeVocabLoaded, folderOrder, siteOrder,
    isAdmin, isSuper, canWrite,
    loadDataSources, loadDataSource, loadLinkedSources,
    saveDataSource, removeDataSource, toggleDataSource, renameCategory, batchImportSources,
    exportSites, importArchive,
    saveUrl, removeUrl, toggleUrl, batchImportUrls, syncUrls,
    saveSiteAccess, resumeSite,
    loadColTypeVocab, saveColTypeVocab, renameColTypeVocab,
    loadFolderOrder, saveFolderOrder, loadSiteOrder, saveSiteOrder,
  }
})
