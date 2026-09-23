/* ===== OctoEver Icons — 细线风格 18px =====
   与 frontend-extraction / frontend-crawl / static/js/icons.js 同一套画法（逐字同形），
   但**只收本模块真正用得到的那几个** —— 抄全量只会让以后「改了主仓图标」的人
   以为这里也会跟着变。新增图标时从主仓 icons.js 原样拷过来，别自己画。 */
const I = d => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" style="width:18px;height:18px;vertical-align:middle;flex-shrink:0">${d}</svg>`

export const Icons = {
  brain:    I('<path d="M9.5 2A2.5 2.5 0 0 0 7 4.5v1.2A6 6 0 0 0 3 11c0 2 1 3.8 2.5 4.9V17a2 2 0 0 0 2 2h2"/><path d="M14.5 2A2.5 2.5 0 0 1 17 4.5v1.2A6 6 0 0 1 21 11c0 2-1 3.8-2.5 4.9V17a2 2 0 0 1-2 2h-2"/><path d="M12 2v0"/><line x1="9" y1="21" x2="15" y2="21"/>'),
  tool:     I('<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.8-3.8a6 6 0 0 1-7.9 7.9l-6.9 6.9a2.1 2.1 0 0 1-3-3l6.9-6.9a6 6 0 0 1 7.9-7.9l-3.8 3.8z"/>'),
  send:     I('<path d="M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z"/>'),
  stop:     I('<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none"/>'),
  check:    I('<polyline points="20 6 9 17 4 12"/>'),
  close:    I('<path d="M18 6L6 18M6 6l12 12"/>'),
  alert:    I('<circle cx="12" cy="12" r="9"/><line x1="12" y1="8" x2="12" y2="13"/><circle cx="12" cy="16" r=".5" fill="currentColor" stroke="none"/>'),
  lock:     I('<rect x="3" y="11" width="18" height="10" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>'),
  database: I('<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14c0 1.7 4 3 9 3s9-1.3 9-3V5"/><path d="M3 12c0 1.7 4 3 9 3s9-1.3 9-3"/>'),
  doc:      I('<path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z"/><polyline points="14 2 14 8 20 8"/>'),
  folder:   I('<path d="M3 6a2 2 0 0 1 2-2h4l2 3h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6z"/>'),
  refresh:  I('<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>'),
  history:  I('<circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15 15"/>'),
  plus:     I('<path d="M12 5v14M5 12h14"/>'),
}

export default Icons
