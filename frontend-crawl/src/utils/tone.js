/* 站点/采集源卡片 12 业务分类 → 水洗 tone 键（与 crawl.css [data-tone] 色板一一对应）。
   未知/空分类回落 other（缺省蓝灰）。站点档案卡直接用站点 category；
   采集源卡没有 category，按其归属站点的 category 取 tone（共享此处避免两页色板漂移）。 */
export const CAT_TONE = {
  '新闻': 'news', '媒体': 'media', '农业': 'agri', '经济': 'econ', '金融': 'fin',
  '政务': 'gov', '科技': 'tech', '教育': 'edu', '医疗': 'med',
  '行业论坛': 'forum', '电商': 'ecom', '其他': 'other',
}

/* 自定义一级名派生色相用的色板 = CAT_TONE 的取值**去掉 other**
   （other 是板岩灰的兜底色，让自定义文件夹去撞它等于白派生）；
   顺序固定 → 同名恒定落到同一色相。 */
const TONE_KEYS = ['news', 'media', 'agri', 'econ', 'fin', 'gov', 'tech', 'edu', 'med', 'forum', 'ecom']

/* 稳定字符串散列（djb2 变体；只用低 32 位，不需要密码学强度） */
function toneHash(s) {
  let h = 5381
  for (let i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) | 0
  return Math.abs(h)
}

export function categoryTone(cat) {
  const raw = String(cat || '').trim()
  if (CAT_TONE[raw]) return CAT_TONE[raw]
  // 层级分类（v0.62「政务-政务公开」）：整串查不到就退到一级段，卡面色相跟着文件夹走，
  // 否则一个文件夹里所有卡的顶部渐变带都会掉成灰扑扑的 other
  const top = raw.split(/[/-]/)[0].trim()
  if (CAT_TONE[top]) return CAT_TONE[top]
  // 自定义一级名（v0.62 起一级放开为自由文本，不再锁 12 项枚举）：按名字稳定派生一个色相，
  // 否则一整面自定义文件夹（公安/网信/…）会全是灰的，文件夹墙读起来像没上色。
  // 不同名字可能撞到同一色相，可接受 —— 重点是有色、且同名恒定。
  return top ? TONE_KEYS[toneHash(top) % TONE_KEYS.length] : 'other'
}
