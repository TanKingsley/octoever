/* 把一段文本放进剪贴板。**只有这一份实现**（本模块今天只有「复制答案」一个调用点，
 * 但照本仓的规矩先收成 `lib/`：`duration.js` 那个"五处共用"的声称被一处绕过，
 * 就是"同一件事两处实现"的既有教训）。
 *
 * 🔴 **两条路都要有，不是保险**：`navigator.clipboard` **只在安全上下文里存在**
 * —— `https://` 或 `localhost`。本平台是自托管内网部署，`http://<内网 IP>:8000`
 * 是**日常形态**，那里 `navigator.clipboard` 直接是 `undefined` ⇒ 只写现代 API 的
 * 那句会**在真实部署上静默失效**（点一下、什么都没发生、也不报错）。
 * 逐字同源：门户 `static/user.html` 的分享链接复制，那里也是这么分的两条路。
 *
 * ⚠️ 返回布尔值、**不抛**：调用方要么给一句提示、要么什么都不做，
 * 而"复制失败"这件事本身不值得让整个组件炸掉。
 *
 * @param {string} text 要复制的文本
 * @returns {Promise<boolean>} 是否成功放进剪贴板
 */
export async function copyText(text) {
  const s = String(text == null ? '' : text)
  if (!s) return false

  if (navigator.clipboard && window.isSecureContext) {
    try { await navigator.clipboard.writeText(s); return true } catch (e) {
      /* 落到下面那条路：权限被拒 / 文档失焦（`Document is not focused`）都会走到这里 */
    }
  }

  try {
    const ta = document.createElement('textarea')
    ta.value = s
    // `readonly` + 离屏定位：不加的话点一下会让页面**跳到顶部**（移动端会弹一次键盘），
    // 而用户看到的只是"屏幕抖了一下"，不会联想到这是一次复制。
    ta.setAttribute('readonly', '')
    ta.style.position = 'fixed'
    ta.style.top = '0'
    ta.style.left = '0'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    ta.setSelectionRange(0, s.length)   // iOS Safari 上 `select()` 对离屏元素不一定选中
    const ok = document.execCommand('copy')
    ta.remove()
    return ok === true
  } catch (e) {
    return false
  }
}

/** 🆕 2026-10-30：报告屏的两处复制（指标预览的 SQL / 审计详情的 spec 快照）要的是
 *  `'ok'` / `'fail'` 两个字符串（直接渲染成一句提示），而 `copyText` 返回布尔。
 *  🔴 这里**只是形态适配**，剪贴板逻辑仍然只有 `copyText` 那一份 ——
 *  ⛔ 别把上面那两条路在这里再抄一遍（抄了就成了第二个真值：一处补了 iOS 兼容、另一处没补）。
 *  ⚠️ 名字没跟着改成 `copyText`：报告屏的断言与变异逐字钉着 `writeClipboard(...)` 这个调用形态。 */
export async function writeClipboard(text) {
  return (await copyText(text)) ? 'ok' : 'fail'
}
