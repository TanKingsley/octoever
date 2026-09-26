// 智能提取前端的 HTML 渲染助手 —— 所有要喂给 `v-html` 的字符串都必须经过这里。
//
// 🔴 为什么必须收口成一个模块：这三个函数原先在 `TasksView.vue` 与 `ReviewDeskView.vue`
//    里**各有一份逐字相同的副本**，而两份的 bug **也逐字相同**（`syntaxHighlight` 不转义 +
//    `marked.parse` 的失败兜底转了义、成功路径没转）。谁只修一处，另一处就继续漏。
//    同一段代码抄两遍，就是给它一次漂移的机会 —— 合并成一份之后，"修一次"才真的只修一次。
//
// 🔴 原来的形状有个共同点，也是它能活到今天的原因：**每条链的"出错兜底"都调了 `escHtml`，
//    只有"成功路径"没调。** 任何来审"他们转义了吗"的人，四处都会撞见 `escHtml`。

import DOMPurify from 'dompurify'
import { marked } from 'marked'

/** HTML 文本转义。任何要拼进 `v-html` 的非静态片段都必须先过它。 */
export function escHtml(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
}

/**
 * JSON 语法高亮，产出**可直接喂 `v-html` 的安全 HTML**。
 *
 * 🔴 **先整体转义、再分词上色**，顺序不能反：
 *    `JSON.stringify` **不转义 `<`**（它只转义 `"` `\` 和控制字符），
 *    所以模型输出里的 `<img src=x onerror=...>` 会**原样**出现在产物里。
 *    反过来写（先上色、在替换回调里逐个转义 token）在今天也够用 —— 有效 JSON 里
 *    `<` 只可能落在字符串字面量内，而字符串字面量必被正则的字符串分支吃掉 ——
 *    但那要依赖"输入一定是有效 JSON"这个前提；整体先转义则**任何输入都不可能有裸 `<` 漏出去**。
 *    代价为零，所以选它。
 *
 * ⚠️ 先转义会让匹配串里带上 `&amp;` / `&lt;`，但这不影响分词与判色：
 *    字符串分支排在备选分支最前、且按 `^"` / `:$` 判色，转义不引入引号也不动尾冒号。
 */
export function syntaxHighlight(json) {
  const safe = escHtml(json)
  return safe.replace(
    /("(\\u[a-fA-F0-9]{4}|\\[^u]|[^"\\])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+\-]?\d+)?)/g,
    (m) => {
      let cls = 'number'
      if (/^"/.test(m)) cls = /:$/.test(m) ? 'key' : 'string'
      else if (/true|false/.test(m)) cls = 'boolean'
      else if (/null/.test(m)) cls = 'null'
      return '<span class="json-' + cls + '">' + m + '</span>'
    },
  )
}

/**
 * markdown → HTML，两层消毒，产出可直接喂 `v-html` 的安全 HTML。
 * 与 `frontend-agent` 的 `ChatView.vue::render()` 同一套手法，故意的。
 *
 * 🔴 **① `.replace(/</g,'&lt;')` 是零成本的主防线**，但它**拦不住 URL 型注入**：
 *    markdown 的链接语法不需要 `<` —— `[点我](javascript:alert(1))` 和
 *    `data:text/html;base64,...` 都能整段穿过 ①。所以 ② 不能省。
 * 🔴 **② `DOMPurify.sanitize`** 把这类协议从 href/src 上剥掉。
 * 🔴 **失败必须 fail-closed**：`sanitize` 抛异常时退回**纯文本**（`src`，已经过 ①），
 *    ⛔ **绝不退回 `html`** —— 那等于在"消毒器出问题时"把两层防线一起静默卸掉，
 *    而界面上完全看不出来（内容照常显示，只是不再安全）。
 */
export function renderMarkdown(raw) {
  const src = String(raw ?? '').replace(/</g, '&lt;')
  let html
  try {
    html = marked.parse(src)
  } catch (e) {
    return src.replace(/\n/g, '<br>')
  }
  try {
    return DOMPurify.sanitize(html)
  } catch (e) {
    return src.replace(/\n/g, '<br>')
  }
}
