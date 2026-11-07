import { marked } from 'marked'
import DOMPurify from 'dompurify'

/* ── markdown 渲染（**全仓唯一一份**）──────────────────────────────────────
   它渲染的是「模型读了不可信文档后写出来的话」：agent 的上下文里一定有 KB 文档
   （analyst 就能上传），**而且从 v0.115 起还可能有平台外接入的工具的返回值**；
   CSP 带着 `unsafe-inline` ⇒ 这里出来的 HTML 一律当作**外部输入**对待。

   两道，缺一不可，它们拦的不是同一类东西：

   ① `replace(/</g,'&lt;')` —— 把源文本里的 `<` 全转成 `&lt;`，**根除原始标签注入**
      （`<img src=x onerror=…>` 会变成一段无害的文本），markdown 语法一位不受影响
      （行首的 `>` 引用不受累 —— 只动 `<`）。
   ② `DOMPurify.sanitize` —— 🔴 **① 拦不住 URL 型注入**：markdown 的链接语法不需要 `<`，
      而 `marked` 原样透传 href ⇒ `[点我](javascript:alert(1))` 会渲染出一个**真的**
      `<a href="javascript:…">`，点一下就执行。`data:text/html;base64,…` 同理。
      DOMPurify 会把这类协议从 href/src 上剥掉。

   两道都留：①是零成本的主防线，②是①的补集。

   🔴🆕 2026-10-07：**提到 `lib/` 下成了唯一一份**，对话屏（`ChatView.vue`）与
   「文件」屏的预览（`FilesView.vue`）共用。各写一份的代价在这一道函数上比别处更贵：
   漂移掉的那一半是**安全防线**，而少写一道的那一份**看起来完全正常**（渲染得好好的，
   图标、表格、代码块一个不少），直到有人把一份带 `<img onerror>` 的文档导出成 docx、
   再从「文件」屏点开 —— 那一步在对话屏是被①挡住的，在这一屏没人挡。

   ⚠️ `opts` 原样透传给 `marked.parse`（第二个参数）。目前唯一的用法是
   `{breaks:true}`（「文件」屏预览解析出来的**纯文本**时要它，见那边注释）——
   ⛔ **别把它改成对 `marked` 做全局 `use()`**：那是全局配置，会把对话屏那份一起改掉。
*/
/* 🆕 2026-11-07：**结果缓存**。
   对话屏的模板是 `v-html="render(m.answer)"` 写在 `v-for` 里 ⇒ 每来一个 SSE 增量
   （流式时一秒几十次），整条线程的每条助手消息都会重跑一次 `marked.parse` +
   `DOMPurify.sanitize`（恢复线程最多 200 轮），而其中**只有最后一条在变**。
   ⇒ 键必须同时含**原文**与 **`opts`**：`FilesView` 传 `{breaks:true}`、对话屏不传，
   只按原文做键会把两边的 HTML **串味**，而屏上看着都"渲染得好好的"。
   ⚠️ 缓存的是**消毒后**的 HTML —— 它已经是纯字符串，再 sanitize 一遍结果不变；
   ⛔ 别改成缓存 `marked.parse` 的中间结果（那才是安全防线所在）。
   容量按插入序淘汰（Map 天然记序），200 条足够覆盖一屏，也不会把整段历史钉在内存里。 */
const _mdCache = new Map()
const _MD_CACHE_MAX = 200

export function renderMarkdown(raw, opts) {
  const key = String(raw || '') + '\u0000' + (opts ? JSON.stringify(opts) : '')
  const hit = _mdCache.get(key)
  if (hit !== undefined) {
    /* 命中挪到队尾 = 新鲜度；否则滚过去的旧消息会先被淘汰，而它在屏幕上还在。 */
    _mdCache.delete(key); _mdCache.set(key, hit)
    return hit
  }
  const out = _renderMarkdown(String(raw || ''), opts)
  if (_mdCache.size >= _MD_CACHE_MAX) _mdCache.delete(_mdCache.keys().next().value)
  _mdCache.set(key, out)
  return out
}

function _renderMarkdown(raw, opts) {
  const src = String(raw || '').replace(/</g, '&lt;')
  let html
  try { html = marked.parse(src, opts) } catch (e) {
    html = src.replace(/\n/g, '<br>')
  }
  // 🔴 消毒器自身出问题时**回落到纯文本**，不回落成 `html` ——
  // 后者是 fail-open：sanitize 一旦不可用（依赖导入形态变了、被 tree-shake 掉），
  // 整条防线就静默消失，而界面看起来一切正常。
  try { return DOMPurify.sanitize(html) } catch (e) {
    return src.replace(/\n/g, '<br>')
  }
}
