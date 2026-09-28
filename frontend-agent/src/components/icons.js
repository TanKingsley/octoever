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
  // 任务屏（阶段 2）。用「清单」而不是时钟/历史：这一屏列的是**还在动**的任务，
  // 历史复盘在驾驶舱（`/admin`）——图标跟着语义走，别让两者在界面上长得一样。
  list:     I('<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><circle cx="3.5" cy="6" r="1.2" fill="currentColor" stroke="none"/><circle cx="3.5" cy="12" r="1.2" fill="currentColor" stroke="none"/><circle cx="3.5" cy="18" r="1.2" fill="currentColor" stroke="none"/>'),
  plus:     I('<path d="M12 5v14M5 12h14"/>'),
  // ── 以下为「外部工具」配置屏（⑥ 起，见 docs/mcp-skill-design.md §5）所用 ──
  // 与主仓 `static/js/icons.js` 逐字同形（那里也有 nodes/shield/trash/restore/service/save）。
  nodes:    I('<circle cx="5" cy="6" r="2"/><circle cx="19" cy="6" r="2"/><circle cx="12" cy="18" r="2"/><line x1="5" y1="8" x2="5" y2="14"/><line x1="19" y1="8" x2="19" y2="14"/><path d="M5 14a4 4 0 0 0 7 4M19 14a4 4 0 0 1-7 4"/>'),
  shield:   I('<path d="M12 2L3 7v5c0 5 3.5 9.5 9 12 5.5-2.5 9-7 9-12V7l-9-5z"/><path d="M9 12l2 2 4-4"/>'),
  trash:    I('<path d="M4 7h16M6 7v12a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V7M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>'),
  restore:  I('<path d="M3 15v4a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>'),
  service:  I('<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2"/><path d="M10 12H6M18 12h-4"/><path d="M12 10V8M12 16v-2"/>'),
  save:     I('<path d="M15 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V8l-6-5z"/><path d="M15 3v5h5M9 21v-7h6v7"/>'),
  edit:     I('<path d="M12 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-6"/><path d="M16 2.5a1.5 1.5 0 0 1 2.1 2.1L11 16l-3 .7.7-3 7.3-7.2z"/>'),
  // 「复制答案」（2026-09-27）。从主仓 `static/js/icons.js` 的 `copy` **逐字拷来**
  // —— 门户的 SQL 结果行用的是同一个形状、同一套「复制 → 已复制」交互（`app.js::copySql`）。
  copy:     I('<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h8"/>'),
  // ── 2026-09-28：等待采集那三颗键的图标（用户报障：「跳过等待，继续」画的是**上传箭头**）─
  // 🔴 图标必须与按键**干的事**对上：同一个形状出现在两颗键上 = 用户只能靠读字分辨，
  //    而这正是报障时被读错的那一步。
  // ⛔ 别再拿 `restore`（上传箭头）当"继续"：它在这张卡上已经是「恢复」的意思。
  // 从主仓 `static/js/icons.js` **逐字拷来**（本文件的既定规矩）。
  play:     I('<polygon points="5 3 19 12 5 21 5 3" fill="currentColor" stroke="none" opacity=".8"/>'),
  // ⚠️ 这里曾有过一个 `logout`（门+向外箭头），是给「结束对话」与「终止采集」**分形**用的。
  //    **用户当天拍板撤掉**：「结束对话要不还是和「终止采集」一样，都用同一个 svg 吧」
  //    ⇒ 两颗键都回到 `stop` 方块，本模块对 `logout` **零引用**，
  //    按本文件开头的规矩（「只收本模块真正用得到的」）**删掉**，⛔ 别当成"以后可能要用"留着。
  //    区分这两颗键的责任现在落在**文案 + hover 色相**上（`.tk-btn.leave` / `.tk-btn.danger`）。
  // 🔴 同一批顺出来的另一处撞脸：「暂停」与「终止 / 终止采集」原本共用 `stop` **方块**
  //    —— 又是"同一形状两颗键"。方块在采集屏是 `request_signal` 的「终止」，
  //    而暂停只是踩下刹车、之后还能「恢复」⇒ 两条不同的语义。
  //    `pause`（圆圈+两竖）同样从主仓 `static/js/icons.js` **逐字拷来**（本文件的既定规矩）。
  pause:    I('<circle cx="12" cy="12" r="9"/><line x1="9" y1="8" x2="9" y2="16"/><line x1="15" y1="8" x2="15" y2="16"/>'),
  // 折叠箭头（⑥ 能力包列表用）。与主仓 `static/js/icons.js` 的 `chevronRight` **逐字同形**：
  // 那是给 `v-html` 内联的裸 svg（不带 `I()` 的 18px 包装）—— 本屏要的就是小尺寸，
  // 于是按主仓原样拷过来，展开态用 CSS `transform:rotate(90deg)` 转成朝下。
  chevronRight: '<svg viewBox="0 0 14 14" width="10" height="10" style="flex-shrink:0"><polyline points="5 3 9 7 5 11" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  // ⚠️ **当前无引用**：它原本是「执行轨迹」那一屏（后改名「调试工作台」）的 tab 图标，
  // 2026-09-24 两屏合一后那个 tab 没了。**刻意留着** —— 图标是纯数据、零成本，
  // 而设计稿的后续步骤还要动这一屏（`docs/agent-workbench-design.md` §9 步 2/3）。
  // 从主仓 `static/js/icons.js` 的 `activity` **逐字拷来**（本文件的既定规矩）。
  activity: I('<polyline points="3 12 7 8 11 14 16 6 21 10"/><circle cx="7" cy="8" r="1.2" fill="currentColor" stroke="none"/><circle cx="11" cy="14" r="1.2" fill="currentColor" stroke="none"/><circle cx="16" cy="6" r="1.2" fill="currentColor" stroke="none"/>'),
}

export default Icons
