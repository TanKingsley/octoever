/* ===== 爬虫采集页图标 —— 细线风格 18px（抽自 frontend-extraction icons.js 的所需子集） ===== */
const I = d => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" style="width:18px;height:18px;vertical-align:middle;flex-shrink:0">${d}</svg>`

export const Icons = {
  sun:      I('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'),
  moon:     I('<path d="M20 12.8A8 8 0 1 1 11.2 4a6 6 0 0 0 8.8 8.8z"/>'),
  plus:     I('<path d="M12 5v14M5 12h14"/>'),
  plusCircle: I('<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>'),  /* 主操作「直接新建」：外圈 + 十字，比裸 + 更有按钮感 */
  edit:     I('<path d="M12 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-6"/><path d="M16 2.5a1.5 1.5 0 0 1 2.1 2.1L11 16l-3 .7.7-3 7.3-7.2z"/>'),
  trash:    I('<path d="M4 7h16M6 7v12a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V7M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>'),
  copy:     I('<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/>'),  /* 双矩形=复制采集源（与源表单「从模板创建」的 plus 区分开；Feather copy 同源） */
  check:    I('<polyline points="20 6 9 17 4 12"/>'),
  close:    I('<path d="M18 6L6 18M6 6l12 12"/>'),
  play:     I('<polygon points="5 3 19 12 5 21 5 3" fill="currentColor" stroke="none" opacity=".8"/>'),
  stop:     I('<rect x="5" y="5" width="14" height="14" rx="2" fill="currentColor" stroke="none" opacity=".9"/>'),
  pause:    I('<rect x="7" y="5" width="3.5" height="14" rx="1.2" fill="currentColor" stroke="none" opacity=".9"/><rect x="13.5" y="5" width="3.5" height="14" rx="1.2" fill="currentColor" stroke="none" opacity=".9"/>'),  /* 任务暂停：双竖条（与 stop 实心方块成对） */
  refresh:  I('<path d="M21 2v6h-6M3 22v-6h6"/><path d="M3.5 9a9 9 0 0 1 14.8-3.4L21 8M20.5 15a9 9 0 0 1-14.8 3.4L3 16"/>'),
  send:     I('<path d="M22 2L11 13"/><path d="M22 2l-7 20-4-9-9-4 20-7z"/>'),  /* 提交审核/重新提交审核动作：纸飞机=发给审核方（区别于批准/成功/选中的对勾语义） */
  reload:   I('<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>'),  /* 「刷新」按钮专用：单箭头顺时针环 = 只读重取（Feather rotate-cw 同源）。与下面的双箭头 refresh 分家——那个留给「重试/重新抓取/恢复/重置」等**会改变状态**的动作，两者语义不同，别混用。 */
  clock:    I('<circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15 15"/>'),
  history:  I('<circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15 15"/>'),
  database: I('<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14c0 1.7 4 3 9 3s9-1.3 9-3V5"/><path d="M3 12c0 1.7 4 3 9 3s9-1.3 9-3"/>'),
  eye:      I('<circle cx="12" cy="12" r="3"/><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/>'),
  download: I('<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/>'),  /* 完整托盘：原 path 缺左侧竖壁导致渲染不全 */
  importFile: I('<path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9l-7-7z"/><path d="M13 2v7h7"/><path d="M9 15l3 3 3-3"/><path d="M12 10v8"/>'),  /* 导入：文件 + 向内(下)箭头 —— 与 exportFile(向上) 成对 */
  exportFile: I('<path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9l-7-7z"/><path d="M13 2v7h7"/><path d="M9 12l3-3 3 3"/><path d="M12 9v8"/>'),  /* 导出：文件 + 向外(上)箭头 —— 与 importFile(向下) 成对 */
  text:     I('<line x1="17" y1="10" x2="3" y2="10"/><line x1="21" y1="6" x2="3" y2="6"/><line x1="21" y1="14" x2="3" y2="14"/><line x1="17" y1="18" x2="3" y2="18"/>'),  /* 多行文本（入口链接「粘贴文本快速添加」方式标识） */
  filter:   I('<polygon points="22 3 2 3 10 12.5 10 19 14 22 14 12.5 22 3"/>'),
  settings: I('<circle cx="12" cy="12" r="2.5"/><path d="M12 1.5v2M12 20.5v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42M1.5 12h2M20.5 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42"/>'),
  link:     I('<path d="M10 13a4 4 0 0 0 6 .5l2.5-2.5a4 4 0 0 0-5.6-5.6L11.5 7M14 11a4 4 0 0 0-6-.5L5.5 13a4 4 0 0 0 5.6 5.6L12.5 17"/>'),
  shield:   I('<path d="M12 2L3 7v5c0 5 3.5 9.5 9 12 5.5-2.5 9-7 9-12V7l-9-5z"/><path d="M9 12l2 2 4-4"/>'),
  user:     I('<circle cx="12" cy="8" r="4"/><path d="M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1"/>'),
  dashboard:I('<rect x="3" y="3" width="7" height="8" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="11" width="7" height="10" rx="1"/>'),
  metrics:  I('<rect x="2" y="4" width="8" height="7" rx="1.5"/><rect x="14" y="7" width="8" height="10" rx="1.5"/><path d="M6 11v3M18 10v4"/><circle cx="6" cy="14" r=".7" fill="currentColor" stroke="none"/><circle cx="18" cy="14" r=".7" fill="currentColor" stroke="none"/>'),
  zap:      I('<polygon points="12.5 2 4 13 11 13 10 22 20 10 13 10"/>'),
  alert:    I('<circle cx="12" cy="12" r="9"/><line x1="12" y1="8" x2="12" y2="13"/><circle cx="12" cy="16" r=".5" fill="currentColor" stroke="none"/>'),  /* 失败（圆 + !）：提示队列 error 用，也是各就地失败条的 ⚠ 同族 */
  warn:     I('<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><line x1="12" y1="9" x2="12" y2="14"/><circle cx="12" cy="17" r=".6" fill="currentColor" stroke="none"/>'),  /* 部分成功（三角 + !）：提示队列 warning 用 —— 与 error 的圆形分开，形状本身即可分辨 */
  info:     I('<circle cx="12" cy="12" r="9"/><line x1="12" y1="11" x2="12" y2="16"/><circle cx="12" cy="8" r=".6" fill="currentColor" stroke="none"/>'),  /* 告知（圆 + i，与 alert 同一外廓） */
  octopus:  I('<circle cx="12" cy="8" r="4"/><path d="M8 12c-2 2-2 6 0 8"/><path d="M10 12c-1 3-1 5 0 7"/><path d="M12 12v8"/><path d="M14 12c1 3 1 5 0 7"/><path d="M16 12c2 2 2 6 0 8"/><circle cx="10.5" cy="7" r="1" fill="currentColor" stroke="none"/><circle cx="13.5" cy="7" r="1" fill="currentColor" stroke="none"/>'),
  lock:     I('<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>'),
  /* v0.96 随告警子页补的两个键（形状与 frontend-alerts / frontend-extraction 的同名图标一致）。
     ⚠️ `icons.js` 是**查表**：键名写错不报错，只会渲染成一个空的 <span> —— 静默失败。 */
  star:     I('<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>'),
  search:   I('<circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/>'),
  chevronDown: '<svg viewBox="0 0 14 14" width="10" height="10" style="flex-shrink:0"><polyline points="3 5 7 9 11 5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
}
