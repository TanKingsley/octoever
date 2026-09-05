/* 站点/采集源卡片 12 业务分类 → 水洗 tone 键（与 crawl.css [data-tone] 色板一一对应）。
   未知/空分类回落 other（缺省蓝灰）。站点档案卡直接用站点 category；
   采集源卡没有 category，按其归属站点的 category 取 tone（共享此处避免两页色板漂移）。 */
export const CAT_TONE = {
  '新闻': 'news', '媒体': 'media', '农业': 'agri', '经济': 'econ', '金融': 'fin',
  '政务': 'gov', '科技': 'tech', '教育': 'edu', '医疗': 'med',
  '行业论坛': 'forum', '电商': 'ecom', '其他': 'other',
}

export function categoryTone(cat) {
  return CAT_TONE[String((cat || '')).trim()] || 'other'
}
