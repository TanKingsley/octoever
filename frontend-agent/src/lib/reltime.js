/* 「多久以前」的人话 —— 会话列表那一行右侧的 `3 天前`。

   🔴 **为什么落 `lib/` 而不是写进 `ConversationList.vue`**：这是**第二次**实现同一件事
   （第一次是 `views/ExtView.vue::probedAt`，那份是**局部函数**）。本仓 `lib/` 的既有
   分法就是放这类小组件无关的纯函数（`duration.js` / `statfmt.js` / `usage.js`）。
   ⚠️ **本批刻意不去动 ExtView 那一份** —— 那是另一个屏，把它改成 import 就得重验那个屏
   （回执胶囊、四条 tooltip 都压在那段上）。⇒ 如实记着：**这个 SPA 里现在有两份实现**，
   不是没发现，是**没动**。

   口径与 `probedAt` 一致（刚刚 / N 分钟前 / N 小时前 / 今天 HH:MM / 昨天 HH:MM / M月D日 HH:MM）。

   ⚠️ **用的是本机时钟**：`updated_at` 由服务端写、由浏览器渲染，两者是同一个平台的
   同一台机器（SPA 由后端自己发）⇒ 正常部署里就是同一个时钟。
   ⚠️ 这份只负责**表述**。⛔ 别在这里判「有没有超期」——
   30 天 TTL 是服务端的事（`agent/retention.py`），前端算一遍就是**两份定义**。 */

/** ISO 串（后端 `datetime.isoformat()`，**无时区**）⇒ 相对时间人话。
    ⚠️ 带时间分量且不带偏移的 ISO 串，ES 规范规定按**本地时间**解析 —— 正好是我们要的
    （后端存的就是本地朴素时间）。⛔ 别给它补 `Z`：那会把显示时间整体挪 8 小时。 */
export function relTime(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  const t = d.getTime()
  // 解析不出来（空串 / 非 ISO 的脏值）⇒ 返回空串，⛔ 别回落 `Invalid Date` 渲染出来。
  if (!Number.isFinite(t)) return ''

  const secs = Math.max(0, Math.floor((Date.now() - t) / 1000))
  if (secs < 60) return '刚刚'
  if (secs < 3600) return Math.floor(secs / 60) + ' 分钟前'
  if (secs < 86400) return Math.floor(secs / 3600) + ' 小时前'

  const hm = String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0')
  const sameDay = (a, b) => a.getFullYear() === b.getFullYear()
    && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
  const now = new Date()
  if (sameDay(d, now)) return hm
  if (sameDay(d, new Date(now.getTime() - 86400000))) return '昨天 ' + hm
  return (d.getMonth() + 1) + '月' + d.getDate() + '日 ' + hm
}
